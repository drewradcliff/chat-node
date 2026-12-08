// Capacitive touch pads. Uses the legacy touch driver (driver/touch_pad.h):
// in ESP-IDF v5.3 the newer esp_driver_touch_sens component only implements
// touch hardware version 3 (ESP32-P4); the S3 (version 2) still needs the
// legacy driver.
//
// Signal chain, every 10 ms, per pad:
//   hardware: timer-driven FSM scanning the three channels, denoise channel
//             (TOUCH0, internal), IIR smoothing
//   firmware: median of 5 -> own baseline -> strength = (reading - baseline) /
//             threshold delta -> arbitration between pads -> hysteresis ->
//             debounce -> gesture timing
//
// On the S2/S3 the count RISES when a finger adds capacitance (the original
// ESP32 is the other way round).
//
// Baseline (per pad): follows the reading slowly upward (temperature,
// humidity) and fast downward (a finger lifted, water drying), but only while
// that pad is untouched and its reading stays below half its touch delta, so a
// slow approach can't drag it up. A touch lasting CONFIG_CHAT_NODE_TOUCH_STUCK_MS
// (wet lid, phone left on top) is not a finger: the reading becomes the new
// baseline.
//
// Arbitration: only the strongest pad (strength relative to its own
// threshold) may count as touched; the pad already touched gets a 1.5x bonus
// so a finger rolling towards a neighbour doesn't flip pads. While the centre
// pad is touched, the volume pads are ignored.
//
// Noise: the Class-D amp, I2S lines 1 mm from the pad edges, and the left
// mic's data line and a 3.3 V trace under the volume pads. The median filter
// removes single-sample spikes, hysteresis stops chatter at the edge, and
// CONFIG_CHAT_NODE_TOUCH_DEBOUNCE_MS must pass before a change counts.
// UNTESTED on the real pads: expect to tune the thresholds (`touch` command).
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

_Static_assert(TOUCH_CH_CENTRE == TOUCH_PAD_NUM12 && TOUCH_PAD_NUM12_GPIO_NUM == PIN_TOUCH_CENTRE,
               "board_pins.h: touch channel 12 is GPIO12");
_Static_assert(TOUCH_CH_VOL_DOWN == TOUCH_PAD_NUM8 && TOUCH_PAD_NUM8_GPIO_NUM == PIN_TOUCH_VOL_DOWN,
               "board_pins.h: touch channel 8 is GPIO8");
_Static_assert(TOUCH_CH_VOL_UP == TOUCH_PAD_NUM1 && TOUCH_PAD_NUM1_GPIO_NUM == PIN_TOUCH_VOL_UP,
               "board_pins.h: touch channel 1 is GPIO1");

#define PERIOD_MS       10
#define MEDIAN_N        5
#define WARMUP_MS       400         // let the hardware filter settle before the first baseline
#define DOWN_TRACK_K    0.125f      // per sample: ~80 ms time constant downward
#define HYST_FRACTION   0.6f        // release at 60 % of the touch delta
#define HOLD_BONUS      1.5f        // arbitration bonus for the pad already touched
#define NOISE_WINDOW    100         // samples (1 s) for the peak-to-peak noise figure

static const touch_pad_t CHANNEL[TOUCH_PAD_COUNT] = {
    [TOUCH_PAD_CENTRE] = (touch_pad_t)TOUCH_CH_CENTRE,
    [TOUCH_PAD_VOL_DOWN] = (touch_pad_t)TOUCH_CH_VOL_DOWN,
    [TOUCH_PAD_VOL_UP] = (touch_pad_t)TOUCH_CH_VOL_UP,
};
static const char *const PAD_NAMES[TOUCH_PAD_COUNT] = { "centre", "vol-", "vol+" };
static const char *const THRESH_KEYS[TOUCH_PAD_COUNT] = {
    STORAGE_KEY_TOUCH_THRESH_CENTRE, STORAGE_KEY_TOUCH_THRESH_VOL_DOWN, STORAGE_KEY_TOUCH_THRESH_VOL_UP,
};

typedef enum { G_NONE, G_TOUCHED, G_HOLD_ARMED, G_WARNED, G_RESET_ARMED, G_DEAD } gesture_t;

typedef struct {
    uint32_t hist[MEDIAN_N];
    int hist_n, hist_i;
    uint32_t raw, smooth, f;
    float baseline;
    float strength;             // (f - baseline) / delta; >= 1 means over the threshold
    bool touched;               // debounced
    bool raw_last;
    uint32_t raw_since;
    uint32_t press_at;
    uint32_t next_repeat;
    gesture_t g;
    uint32_t nmin, nmax, noise_pm;
    int nwin;
} pad_t;

static touch_cb_t s_cb;
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static touch_reading_t s_reading[TOUCH_PAD_COUNT];
static _Atomic uint32_t s_permille[TOUCH_PAD_COUNT];
static atomic_bool s_rebaseline_req;

static inline uint32_t now_ms(void) { return (uint32_t)(esp_timer_get_time() / 1000); }

static const char *const EV_NAMES[] = {
    [TOUCH_EV_DOWN] = "down", [TOUCH_EV_TAP] = "tap", [TOUCH_EV_HOLD_ARMED] = "hold_armed",
    [TOUCH_EV_HOLD] = "hold", [TOUCH_EV_RESET_WARNING] = "reset_warning",
    [TOUCH_EV_RESET_ARMED] = "reset_armed", [TOUCH_EV_RESET_CANCEL] = "reset_cancel",
    [TOUCH_EV_FACTORY_RESET] = "factory_reset", [TOUCH_EV_VOL_STEP] = "vol_step",
    [TOUCH_EV_VOL_RELEASE] = "vol_release", [TOUCH_EV_STUCK] = "stuck",
};

const char *touch_event_name(touch_event_t ev)
{
    return ((unsigned)ev < sizeof(EV_NAMES) / sizeof(EV_NAMES[0])) ? EV_NAMES[ev] : "?";
}

const char *touch_pad_name(touch_pad_id_t pad)
{
    return ((unsigned)pad < TOUCH_PAD_COUNT) ? PAD_NAMES[pad] : "?";
}

void touch_get_reading(touch_pad_id_t pad, touch_reading_t *out)
{
    if ((unsigned)pad >= TOUCH_PAD_COUNT) pad = TOUCH_PAD_CENTRE;
    taskENTER_CRITICAL(&s_mux);
    *out = s_reading[pad];
    taskEXIT_CRITICAL(&s_mux);
}

void touch_set_threshold_permille(touch_pad_id_t pad, uint32_t pm)
{
    if ((unsigned)pad >= TOUCH_PAD_COUNT) return;
    if (pm < 2) pm = 2;
    if (pm > 500) pm = 500;
    atomic_store(&s_permille[pad], pm);
}

uint32_t touch_threshold_permille(touch_pad_id_t pad)
{
    return ((unsigned)pad < TOUCH_PAD_COUNT) ? atomic_load(&s_permille[pad]) : 0;
}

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

// Debounced touch state of pad `id` changed.
static void on_edge(touch_pad_id_t id, pad_t *p, uint32_t now)
{
    if (p->touched) {
        p->press_at = now - CONFIG_CHAT_NODE_TOUCH_DEBOUNCE_MS;
        p->g = G_TOUCHED;
        s_cb(id, TOUCH_EV_DOWN, 0);
        if (id != TOUCH_PAD_CENTRE) {
            s_cb(id, TOUCH_EV_VOL_STEP, 0);     // a tap is one step, at once
            p->next_repeat = now + CONFIG_CHAT_NODE_VOLUME_REPEAT_DELAY_MS;
        }
        return;
    }
    const uint32_t held = now - p->press_at;
    if (id != TOUCH_PAD_CENTRE) {
        s_cb(id, TOUCH_EV_VOL_RELEASE, held);
    } else {
        switch (p->g) {
        case G_TOUCHED:
            if (held <= CONFIG_CHAT_NODE_TOUCH_TAP_MAX_MS) {
                s_cb(id, TOUCH_EV_TAP, held);
            } else {
                ESP_LOGI(TAG, "touch of %u ms ignored (between tap and hold)", (unsigned)held);
            }
            break;
        case G_HOLD_ARMED:  s_cb(id, TOUCH_EV_HOLD, held); break;
        case G_WARNED:      s_cb(id, TOUCH_EV_RESET_CANCEL, held); break;
        case G_RESET_ARMED: s_cb(id, TOUCH_EV_FACTORY_RESET, held); break;
        default: break;
        }
    }
    p->g = G_NONE;
}

// Gesture timing while a pad stays touched.
static void while_touched(touch_pad_id_t id, pad_t *p, uint32_t now)
{
    const uint32_t held = now - p->press_at;
    if (held >= CONFIG_CHAT_NODE_TOUCH_STUCK_MS) {
        ESP_LOGW(TAG, "%s touched for %u s: wet lid or object on it? taking a new baseline",
                 PAD_NAMES[id], (unsigned)(held / 1000));
        if (p->g == G_WARNED || p->g == G_RESET_ARMED) {
            s_cb(id, TOUCH_EV_RESET_CANCEL, held);
        }
        if (id != TOUCH_PAD_CENTRE) {
            s_cb(id, TOUCH_EV_VOL_RELEASE, held);
        }
        p->baseline = (float)p->f;
        p->touched = p->raw_last = false;
        p->g = G_NONE;
        s_cb(id, TOUCH_EV_STUCK, held);
        return;
    }
    if (id != TOUCH_PAD_CENTRE) {
        if ((int32_t)(now - p->next_repeat) >= 0) {
            s_cb(id, TOUCH_EV_VOL_STEP, held);
            p->next_repeat = now + CONFIG_CHAT_NODE_VOLUME_REPEAT_MS;
        }
        return;
    }
    if (p->g == G_TOUCHED && held >= CONFIG_CHAT_NODE_TOUCH_HOLD_MS) {
        p->g = G_HOLD_ARMED;
        s_cb(id, TOUCH_EV_HOLD_ARMED, held);
    }
    if (p->g == G_HOLD_ARMED && held >= CONFIG_CHAT_NODE_RESET_WARNING_MS) {
        p->g = G_WARNED;
        s_cb(id, TOUCH_EV_RESET_WARNING, held);
    }
    if (p->g == G_WARNED && held >= CONFIG_CHAT_NODE_FACTORY_RESET_MS) {
        p->g = G_RESET_ARMED;
        s_cb(id, TOUCH_EV_RESET_ARMED, held);
    }
    if (p->g == G_RESET_ARMED &&
        held >= CONFIG_CHAT_NODE_FACTORY_RESET_MS + CONFIG_CHAT_NODE_FACTORY_RESET_WINDOW_MS) {
        p->g = G_DEAD;     // never released: not a person
        s_cb(id, TOUCH_EV_RESET_CANCEL, held);
    }
}

static void touch_task(void *arg)
{
    static pad_t pads[TOUCH_PAD_COUNT];
    bool have_baseline = false;
    const uint32_t start = now_ms();
    TickType_t wake = xTaskGetTickCount();
    for (int i = 0; i < TOUCH_PAD_COUNT; i++) {
        pads[i].nmin = UINT32_MAX;
    }

    for (;;) {
        vTaskDelayUntil(&wake, pdMS_TO_TICKS(PERIOD_MS));
        const uint32_t now = now_ms();

        // 1. Read and median-filter every pad.
        bool all_ok = true;
        for (int i = 0; i < TOUCH_PAD_COUNT; i++) {
            pad_t *p = &pads[i];
            if (touch_pad_read_raw_data(CHANNEL[i], &p->raw) != ESP_OK ||
                touch_pad_filter_read_smooth(CHANNEL[i], &p->smooth) != ESP_OK || p->smooth == 0) {
                all_ok = false;     // no measurement yet
                continue;
            }
            p->hist[p->hist_i] = p->smooth;
            p->hist_i = (p->hist_i + 1) % MEDIAN_N;
            if (p->hist_n < MEDIAN_N) p->hist_n++;
            if (p->hist_n < MEDIAN_N) all_ok = false;
        }
        if (!all_ok || now - start < WARMUP_MS) {
            continue;
        }
        const bool rebase = !have_baseline || atomic_exchange(&s_rebaseline_req, false);
        for (int i = 0; i < TOUCH_PAD_COUNT; i++) {
            pad_t *p = &pads[i];
            p->f = median5(p->hist);
            if (rebase) {
                p->baseline = (float)p->f;
                p->touched = p->raw_last = false;
                p->g = G_NONE;
                ESP_LOGI(TAG, "%s baseline %u", PAD_NAMES[i], (unsigned)p->f);
            }
        }
        have_baseline = true;

        // 2. Strength of each pad against its own threshold.
        for (int i = 0; i < TOUCH_PAD_COUNT; i++) {
            pad_t *p = &pads[i];
            float delta = p->baseline * (float)atomic_load(&s_permille[i]) / 1000.0f;
            if (delta < 1.0f) delta = 1.0f;
            p->strength = ((float)p->f - p->baseline) / delta;
        }

        // 3. Which pad may count as touched: the strongest over its threshold
        //    (hysteresis for the pad already touched); none of the volume pads
        //    while the centre pad is held.
        int winner = -1;
        float best = 0;
        for (int i = 0; i < TOUCH_PAD_COUNT; i++) {
            pad_t *p = &pads[i];
            if (i != TOUCH_PAD_CENTRE && pads[TOUCH_PAD_CENTRE].touched) continue;
            float level = p->touched ? HYST_FRACTION : 1.0f;
            if (p->strength <= level) continue;
            float score = p->strength * (p->touched ? HOLD_BONUS : 1.0f);
            if (winner < 0 || score > best) {
                winner = i;
                best = score;
            }
        }

        // 4. Baselines, debounce and gestures per pad.
        for (int i = 0; i < TOUCH_PAD_COUNT; i++) {
            pad_t *p = &pads[i];
            const bool raw_touch = (i == winner);
            if (!p->touched && p->strength < 1.0f) {
                if ((float)p->f < p->baseline) {
                    p->baseline += ((float)p->f - p->baseline) * DOWN_TRACK_K;
                } else if (p->strength < 0.5f) {
                    const float k = (float)PERIOD_MS / (float)(CONFIG_CHAT_NODE_TOUCH_BASELINE_TAU_S * 1000);
                    p->baseline += ((float)p->f - p->baseline) * k;
                }
                // Peak-to-peak noise over 1 s, as a fraction of the baseline:
                // the threshold should sit well above it (README, touch tuning).
                if (p->f < p->nmin) p->nmin = p->f;
                if (p->f > p->nmax) p->nmax = p->f;
                if (++p->nwin >= NOISE_WINDOW) {
                    p->noise_pm = p->baseline > 0
                                ? (uint32_t)((float)(p->nmax - p->nmin) * 1000.0f / p->baseline) : 0;
                    p->nmin = UINT32_MAX;
                    p->nmax = 0;
                    p->nwin = 0;
                }
            }
            if (raw_touch != p->raw_last) {
                p->raw_last = raw_touch;
                p->raw_since = now;
            }
            if (raw_touch != p->touched && now - p->raw_since >= CONFIG_CHAT_NODE_TOUCH_DEBOUNCE_MS) {
                p->touched = raw_touch;
                on_edge((touch_pad_id_t)i, p, now);
            }
            if (p->touched) {
                while_touched((touch_pad_id_t)i, p, now);
            }

            const float delta = p->baseline * (float)atomic_load(&s_permille[i]) / 1000.0f;
            taskENTER_CRITICAL(&s_mux);
            s_reading[i].raw = p->raw;
            s_reading[i].smooth = p->smooth;
            s_reading[i].filtered = p->f;
            s_reading[i].baseline = (uint32_t)p->baseline;
            s_reading[i].threshold = (uint32_t)(p->baseline + delta);
            s_reading[i].release = (uint32_t)(p->baseline + delta * HYST_FRACTION);
            s_reading[i].noise_pm = p->noise_pm;
            s_reading[i].touched = p->touched;
            taskEXIT_CRITICAL(&s_mux);
        }
    }
}

esp_err_t touch_init(touch_cb_t cb)
{
    s_cb = cb;
    for (int i = 0; i < TOUCH_PAD_COUNT; i++) {
        int32_t def = (i == TOUCH_PAD_CENTRE) ? CONFIG_CHAT_NODE_TOUCH_THRESHOLD_PERMILLE
                                              : CONFIG_CHAT_NODE_TOUCH_VOL_THRESHOLD_PERMILLE;
        touch_set_threshold_permille((touch_pad_id_t)i, (uint32_t)storage_get_tuning(THRESH_KEYS[i], def));
    }

    ESP_RETURN_ON_ERROR(touch_pad_init(), TAG, "init");
    for (int i = 0; i < TOUCH_PAD_COUNT; i++) {
        ESP_RETURN_ON_ERROR(touch_pad_config(CHANNEL[i]), TAG, "config %s", PAD_NAMES[i]);
    }
    // Measurement timing and reference voltages: the driver's defaults, as in
    // ESP-IDF's touch_pad_read example for the S2/S3. The FSM scans the three
    // channels in turn.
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
        .mode = TOUCH_PAD_FILTER_IIR_16,    // hardware benchmark (unused by the firmware)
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
