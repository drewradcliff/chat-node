// Capacitive touch pad. Uses the legacy touch driver (driver/touch_pad.h):
// in ESP-IDF v5.3 the newer esp_driver_touch_sens component only implements
// touch hardware version 3 (ESP32-P4); the S3 (version 2) still needs the
// legacy driver.
//
// Signal chain, every 10 ms:
//   hardware: timer-driven FSM, denoise channel (TOUCH0, internal), IIR smoothing
//   firmware: median of 5 -> baseline tracking -> threshold with hysteresis
//             -> debounce -> gesture timing
//
// On the S2/S3 the count RISES when a finger adds capacitance (the original
// ESP32 is the other way round).
//
// Baseline: follows the reading slowly upward (temperature, humidity) and fast
// downward (a finger lifted, water drying), but only while untouched and only
// while the reading stays below half the touch delta, so a slow approach can't
// drag it up. A touch that lasts CONFIG_CHAT_NODE_TOUCH_STUCK_MS (wet lid, phone
// left on top) is not a finger: the reading becomes the new baseline.
//
// Noise: the Class-D amp and speaker leads are under the board. The median
// filter removes single-sample spikes, hysteresis stops chatter at the edge,
// and CONFIG_CHAT_NODE_TOUCH_DEBOUNCE_MS must pass before a change counts.
// UNTESTED on the real pad: expect to tune the threshold (`touch` command).
#include <string.h>
#include <stdatomic.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/touch_pad.h"
#include "soc/touch_sensor_channel.h"
#include "esp_check.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "sdkconfig.h"
#include "board_pins.h"
#include "storage.h"
#include "touch.h"

static const char *TAG = "touch";

#define TOUCH_CH        ((touch_pad_t)TOUCH_PAD_CHANNEL)
_Static_assert(TOUCH_PAD_CHANNEL == TOUCH_PAD_NUM8 && TOUCH_PAD_NUM8_GPIO_NUM == PIN_TOUCH,
               "board_pins.h: touch channel 8 is GPIO8 on the ESP32-S3");

#define PERIOD_MS       10
#define MEDIAN_N        5
#define WARMUP_MS       400         // let the hardware filter settle before the first baseline
#define DOWN_TRACK_K    0.125f      // per sample: ~80 ms time constant downward
#define HYST_FRACTION   0.6f        // release at 60 % of the touch delta
#define NOISE_WINDOW    100         // samples (1 s) for the peak-to-peak noise figure

static touch_cb_t s_cb;
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static touch_reading_t s_reading;
static _Atomic uint32_t s_permille;
static atomic_bool s_rebaseline_req;

static inline uint32_t now_ms(void) { return (uint32_t)(esp_timer_get_time() / 1000); }

static const char *const EV_NAMES[] = {
    [TOUCH_EV_DOWN] = "down", [TOUCH_EV_TAP] = "tap", [TOUCH_EV_HOLD_ARMED] = "hold_armed",
    [TOUCH_EV_HOLD] = "hold", [TOUCH_EV_RESET_WARNING] = "reset_warning",
    [TOUCH_EV_RESET_ARMED] = "reset_armed", [TOUCH_EV_RESET_CANCEL] = "reset_cancel",
    [TOUCH_EV_FACTORY_RESET] = "factory_reset", [TOUCH_EV_STUCK] = "stuck",
};

const char *touch_event_name(touch_event_t ev)
{
    return ((unsigned)ev < sizeof(EV_NAMES) / sizeof(EV_NAMES[0])) ? EV_NAMES[ev] : "?";
}

void touch_get_reading(touch_reading_t *out)
{
    taskENTER_CRITICAL(&s_mux);
    *out = s_reading;
    taskEXIT_CRITICAL(&s_mux);
}

void touch_set_threshold_permille(uint32_t pm)
{
    if (pm < 2) pm = 2;
    if (pm > 500) pm = 500;
    atomic_store(&s_permille, pm);
}

uint32_t touch_threshold_permille(void) { return atomic_load(&s_permille); }
void touch_rebaseline(void) { atomic_store(&s_rebaseline_req, true); }

static uint32_t median5(const uint32_t *v)
{
    uint32_t a[MEDIAN_N];
    memcpy(a, v, sizeof(a));
    for (int i = 1; i < MEDIAN_N; i++) {            // insertion sort, 5 items
        uint32_t x = a[i];
        int j = i - 1;
        while (j >= 0 && a[j] > x) { a[j + 1] = a[j]; j--; }
        a[j + 1] = x;
    }
    return a[MEDIAN_N / 2];
}

typedef enum { G_NONE, G_TOUCHED, G_HOLD_ARMED, G_WARNED, G_RESET_ARMED, G_DEAD } gesture_t;

static void touch_task(void *arg)
{
    uint32_t hist[MEDIAN_N] = {0};
    int hist_n = 0, hist_i = 0;
    float baseline = 0;
    bool have_baseline = false;
    bool touched = false;           // debounced
    uint32_t raw_since = now_ms();
    bool raw_last = false;
    uint32_t press_at = 0;
    gesture_t g = G_NONE;
    uint32_t nmin = UINT32_MAX, nmax = 0, noise_pm = 0;
    int nwin = 0;
    const uint32_t start = now_ms();
    TickType_t wake = xTaskGetTickCount();

    for (;;) {
        vTaskDelayUntil(&wake, pdMS_TO_TICKS(PERIOD_MS));
        const uint32_t now = now_ms();

        uint32_t raw = 0, smooth = 0;
        if (touch_pad_read_raw_data(TOUCH_CH, &raw) != ESP_OK ||
            touch_pad_filter_read_smooth(TOUCH_CH, &smooth) != ESP_OK || smooth == 0) {
            continue;   // no measurement yet
        }
        hist[hist_i] = smooth;
        hist_i = (hist_i + 1) % MEDIAN_N;
        if (hist_n < MEDIAN_N) hist_n++;
        if (hist_n < MEDIAN_N || now - start < WARMUP_MS) {
            continue;
        }
        const uint32_t f = median5(hist);

        if (!have_baseline || atomic_exchange(&s_rebaseline_req, false)) {
            baseline = (float)f;
            have_baseline = true;
            touched = raw_last = false;
            g = G_NONE;
            ESP_LOGI(TAG, "baseline %u", (unsigned)f);
        }

        const float delta = baseline * (float)atomic_load(&s_permille) / 1000.0f;
        const float on = baseline + delta;
        const float off = baseline + delta * HYST_FRACTION;
        const bool raw_touch = touched ? ((float)f > off) : ((float)f > on);

        // Baseline tracking, only while untouched and clearly below the delta.
        if (!touched && !raw_touch) {
            if ((float)f < baseline) {
                baseline += ((float)f - baseline) * DOWN_TRACK_K;
            } else if ((float)f < baseline + delta * 0.5f) {
                const float k = (float)PERIOD_MS / (float)(CONFIG_CHAT_NODE_TOUCH_BASELINE_TAU_S * 1000);
                baseline += ((float)f - baseline) * k;
            }
            // Peak-to-peak noise over 1 s, as a fraction of the baseline: the
            // threshold should sit well above it (see README, touch tuning).
            if (f < nmin) nmin = f;
            if (f > nmax) nmax = f;
            if (++nwin >= NOISE_WINDOW) {
                noise_pm = baseline > 0 ? (uint32_t)((float)(nmax - nmin) * 1000.0f / baseline) : 0;
                nmin = UINT32_MAX;
                nmax = 0;
                nwin = 0;
            }
        }

        // Debounce.
        if (raw_touch != raw_last) {
            raw_last = raw_touch;
            raw_since = now;
        }
        if (raw_touch != touched && now - raw_since >= CONFIG_CHAT_NODE_TOUCH_DEBOUNCE_MS) {
            touched = raw_touch;
            if (touched) {
                press_at = now - CONFIG_CHAT_NODE_TOUCH_DEBOUNCE_MS;
                g = G_TOUCHED;
                s_cb(TOUCH_EV_DOWN, 0);
            } else {
                uint32_t held = now - press_at;
                switch (g) {
                case G_TOUCHED:
                    if (held <= CONFIG_CHAT_NODE_TOUCH_TAP_MAX_MS) {
                        s_cb(TOUCH_EV_TAP, held);
                    } else {
                        ESP_LOGI(TAG, "touch of %u ms ignored (between tap and hold)", (unsigned)held);
                    }
                    break;
                case G_HOLD_ARMED:  s_cb(TOUCH_EV_HOLD, held); break;
                case G_WARNED:      s_cb(TOUCH_EV_RESET_CANCEL, held); break;
                case G_RESET_ARMED: s_cb(TOUCH_EV_FACTORY_RESET, held); break;
                default: break;
                }
                g = G_NONE;
            }
        }

        // Gesture timing while touched.
        if (touched) {
            uint32_t held = now - press_at;
            if (g == G_TOUCHED && held >= CONFIG_CHAT_NODE_TOUCH_HOLD_MS) {
                g = G_HOLD_ARMED;
                s_cb(TOUCH_EV_HOLD_ARMED, held);
            }
            if (g == G_HOLD_ARMED && held >= CONFIG_CHAT_NODE_RESET_WARNING_MS) {
                g = G_WARNED;
                s_cb(TOUCH_EV_RESET_WARNING, held);
            }
            if (g == G_WARNED && held >= CONFIG_CHAT_NODE_FACTORY_RESET_MS) {
                g = G_RESET_ARMED;
                s_cb(TOUCH_EV_RESET_ARMED, held);
            }
            if (g == G_RESET_ARMED &&
                held >= CONFIG_CHAT_NODE_FACTORY_RESET_MS + CONFIG_CHAT_NODE_FACTORY_RESET_WINDOW_MS) {
                g = G_DEAD;     // never released: not a person
                s_cb(TOUCH_EV_RESET_CANCEL, held);
            }
            if (held >= CONFIG_CHAT_NODE_TOUCH_STUCK_MS) {
                ESP_LOGW(TAG, "touched for %u s: wet lid or object on it? taking a new baseline",
                         (unsigned)(held / 1000));
                if (g == G_WARNED || g == G_RESET_ARMED) {
                    s_cb(TOUCH_EV_RESET_CANCEL, held);
                }
                baseline = (float)f;
                touched = raw_last = false;
                g = G_NONE;
                s_cb(TOUCH_EV_STUCK, held);
            }
        }

        taskENTER_CRITICAL(&s_mux);
        s_reading.raw = raw;
        s_reading.smooth = smooth;
        s_reading.filtered = f;
        s_reading.baseline = (uint32_t)baseline;
        s_reading.threshold = (uint32_t)(baseline + delta);
        s_reading.release = (uint32_t)(baseline + delta * HYST_FRACTION);
        s_reading.noise_pm = noise_pm;
        s_reading.touched = touched;
        taskEXIT_CRITICAL(&s_mux);
    }
}

esp_err_t touch_init(touch_cb_t cb)
{
    s_cb = cb;
    touch_set_threshold_permille((uint32_t)storage_get_tuning(STORAGE_KEY_TOUCH_THRESH,
                                                              CONFIG_CHAT_NODE_TOUCH_THRESHOLD_PERMILLE));

    ESP_RETURN_ON_ERROR(touch_pad_init(), TAG, "init");
    ESP_RETURN_ON_ERROR(touch_pad_config(TOUCH_CH), TAG, "config");
    // Measurement timing and reference voltages: the driver's defaults, as in
    // ESP-IDF's touch_pad_read example for the S2/S3.
    touch_pad_set_charge_discharge_times(TOUCH_PAD_MEASURE_CYCLE_DEFAULT);
    touch_pad_set_measurement_interval(TOUCH_PAD_SLEEP_CYCLE_DEFAULT);
    touch_pad_set_voltage(TOUCH_PAD_HIGH_VOLTAGE_THRESHOLD, TOUCH_PAD_LOW_VOLTAGE_THRESHOLD,
                          TOUCH_PAD_ATTEN_VOLTAGE_THRESHOLD);

    // The denoise channel (internal TOUCH0) subtracts common-mode noise, such
    // as supply ripple from the Class-D amp.
    touch_pad_denoise_t denoise = {
        .grade = TOUCH_PAD_DENOISE_BIT4,
        .cap_level = TOUCH_PAD_DENOISE_CAP_L4,
    };
    ESP_RETURN_ON_ERROR(touch_pad_denoise_set_config(&denoise), TAG, "denoise cfg");
    ESP_RETURN_ON_ERROR(touch_pad_denoise_enable(), TAG, "denoise");

    touch_filter_config_t filter = {
        .mode = TOUCH_PAD_FILTER_IIR_16,    // hardware benchmark (only shown by `touch`)
        .debounce_cnt = 1,
        .noise_thr = 0,
        .jitter_step = 4,
        .smh_lvl = TOUCH_PAD_SMOOTH_IIR_2,  // the "smooth" value the firmware reads
    };
    ESP_RETURN_ON_ERROR(touch_pad_filter_set_config(&filter), TAG, "filter cfg");
    ESP_RETURN_ON_ERROR(touch_pad_filter_enable(), TAG, "filter");

    ESP_RETURN_ON_ERROR(touch_pad_set_fsm_mode(TOUCH_FSM_MODE_TIMER), TAG, "fsm mode");
    ESP_RETURN_ON_ERROR(touch_pad_fsm_start(), TAG, "fsm start");

    if (xTaskCreatePinnedToCore(touch_task, "touch", 4096, NULL, 8, NULL, 0) != pdPASS) {
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}
