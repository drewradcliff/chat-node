// LED ring: 12 x SK6812MINI-E on one RMT channel. Each state has a colour and
// an animation; animations that move use the real angle of each LED
// (LED_RING_ANGLES_DEG in board_pins.h, clockwise from the USB socket), since
// the spacing is not uniform (36 degrees across the socket, 30 elsewhere).
//
// Power: every frame is scaled so its estimated current stays under
// CONFIG_CHAT_NODE_LED_MAX_MA (CONFIG_CHAT_NODE_LED_MAX_MA_PLAYING while the
// amp is on). Estimate: each colour channel at 255 draws
// CONFIG_CHAT_NODE_LED_MA_PER_CHANNEL (12 mA: 12 LEDs at full white ~430 mA).
// The LEDs' own idle current (not controllable) is not counted.
#include <math.h>
#include <string.h>
#include <stdatomic.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "led_strip.h"
#include "sdkconfig.h"
#include "board_pins.h"
#include "app_state.h"
#include "audio_out.h"
#include "led.h"

static const char *TAG = "led";

#define FRAME_MS    20

typedef enum {
    ANIM_OFF,
    ANIM_SOLID,
    ANIM_BLINK,         // whole ring on/off
    ANIM_BREATHE,       // whole ring, smooth
    ANIM_SPIN,          // one comet going round
    ANIM_SPIN2,         // two comets, opposite
    ANIM_LEVEL,         // whole ring follows the playback level
    ANIM_ARC,           // volume as an arc
} led_anim_t;

typedef struct {
    uint8_t r, g, b;
    led_anim_t anim;
    uint16_t period_ms;
} led_style_t;

#if CONFIG_CHAT_NODE_LED_IDLE_GLOW
#define IDLE_STYLE { 0, 40, 0, ANIM_SOLID, 0 }         // faint green glow
#else
#define IDLE_STYLE { 0, 0, 0, ANIM_OFF, 0 }            // dark when ready and idle
#endif

// The one table to edit for colours and animations.
static const led_style_t LED_TABLE[LED_STATE_COUNT] = {
    [LED_BOOTING]            = { 255, 255, 255, ANIM_SOLID,   0    },  // white
    [LED_PROVISIONING]       = { 255, 100,   0, ANIM_BLINK,   1000 },  // orange slow blink
    [LED_WIFI_CONNECTING]    = {   0,   0, 255, ANIM_SPIN,    1200 },  // blue comet
    [LED_GATEWAY_CONNECTING] = { 255, 200,   0, ANIM_SPIN,    1200 },  // yellow comet
    [LED_IDLE]               = IDLE_STYLE,
    [LED_LISTENING]          = {   0,  60, 255, ANIM_SOLID,   0    },  // blue ring
    [LED_FOLLOW_UP]          = {   0,  60, 255, ANIM_BREATHE, 2000 },  // blue, slow breathing
    [LED_THINKING]           = { 160,   0, 255, ANIM_SPIN2,   1000 },  // purple, two comets
    [LED_SPEAKING]           = {   0, 220, 200, ANIM_LEVEL,   0    },  // cyan, follows the voice
    [LED_MUTED]              = { 255,   0,   0, ANIM_SOLID,   0    },  // red ring
    [LED_ERROR]              = { 255,   0,   0, ANIM_BLINK,   250  },  // red fast blink
    [LED_FACTORY_RESET]      = { 255, 255, 255, ANIM_BLINK,   150  },  // white strobe
    [LED_HOLD_ARMED]         = { 255, 255, 255, ANIM_SOLID,   0    },  // white: release to toggle mute
    [LED_RESET_ARMED]        = { 255,   0,   0, ANIM_BLINK,   100  },  // red strobe: release to erase
    [LED_VOLUME]             = { 255, 255, 255, ANIM_ARC,     0    },  // white arc
};

static const uint16_t ANGLE[LED_RING_COUNT] = LED_RING_ANGLES_DEG;
_Static_assert(sizeof(ANGLE) / sizeof(ANGLE[0]) == LED_RING_COUNT, "one angle per LED");

static led_strip_handle_t s_strip;
static atomic_uint s_brightness = CONFIG_CHAT_NODE_LED_BRIGHTNESS;
static _Atomic uint32_t s_ma, s_cap_ma;

void led_set_brightness(uint8_t b) { atomic_store(&s_brightness, b); }
uint8_t led_brightness(void) { return (uint8_t)atomic_load(&s_brightness); }

void led_current(uint32_t *ma, uint32_t *cap_ma)
{
    *ma = atomic_load(&s_ma);
    *cap_ma = atomic_load(&s_cap_ma);
}

static float phase_of(uint32_t t_ms, uint16_t period)
{
    return period ? (float)(t_ms % period) / (float)period : 0.0f;
}

// Comet brightness of an LED at `angle` with its head at `head` (degrees),
// tail `tail` degrees long, trailing anticlockwise.
static float comet(float head, float angle, float tail)
{
    float d = fmodf(head - angle + 720.0f, 360.0f);
    if (d >= tail) return 0.0f;
    float v = 1.0f - d / tail;
    return v * v;
}

// Brightness 0..1 of each LED for this frame.
static void draw(const led_style_t *st, uint32_t t, float *lvl, float *level_env)
{
    const float ph = phase_of(t, st->period_ms);
    for (int i = 0; i < LED_RING_COUNT; i++) {
        const float a = (float)ANGLE[i];
        float v = 0;
        switch (st->anim) {
        case ANIM_OFF:     v = 0; break;
        case ANIM_SOLID:   v = 1; break;
        case ANIM_BLINK:   v = ph < 0.5f ? 1.0f : 0.0f; break;
        case ANIM_BREATHE: {
            float b = 0.5f - 0.5f * cosf(2.0f * (float)M_PI * ph);
            v = 0.05f + 0.95f * b * b;      // squared: looks more even to the eye
            break;
        }
        case ANIM_SPIN:    v = comet(360.0f * ph, a, 120.0f); break;
        case ANIM_SPIN2:   v = fmaxf(comet(360.0f * ph, a, 70.0f), comet(360.0f * ph + 180.0f, a, 70.0f)); break;
        case ANIM_LEVEL:   v = 0.15f + 0.85f * *level_env; break;
        case ANIM_ARC: {
            // From the front (180 degrees, opposite the USB socket) clockwise;
            // a full ring is volume 100. Unlit LEDs glow faintly as a scale.
            const float span = 3.6f * (float)audio_out_volume();
            const float off = fmodf(a - 180.0f + 360.0f, 360.0f);
            float lit = (span - off) / 30.0f;       // fades in over one LED step
            v = lit >= 1.0f ? 1.0f : (lit <= 0.0f ? 0.0f : lit);
            if (v < 0.06f) v = 0.06f;
            break;
        }
        }
        lvl[i] = v;
    }
}

static void led_task(void *arg)
{
    static uint8_t rgb[LED_RING_COUNT][3], last[LED_RING_COUNT][3];
    float lvl[LED_RING_COUNT];
    float env = 0;
    bool first = true;
    TickType_t wake = xTaskGetTickCount();
    for (;;) {
        const led_style_t *st = &LED_TABLE[app_state_led_state()];
        const uint32_t t = (uint32_t)(esp_timer_get_time() / 1000);

        // Playback envelope for ANIM_LEVEL: -40..0 dBFS peak -> 0..1, fast
        // attack, ~300 ms release.
        uint32_t pk = audio_out_peak();
        float target = pk ? (20.0f * log10f((float)pk / 32768.0f) + 40.0f) / 40.0f : 0.0f;
        target = target < 0 ? 0 : (target > 1 ? 1 : target);
        env = target > env ? target : env + (target - env) * ((float)FRAME_MS / 300.0f);

        draw(st, t, lvl, &env);

        const float k = (float)atomic_load(&s_brightness) / 255.0f;
        uint32_t sum = 0;       // sum of channel values, 0..255 each
        for (int i = 0; i < LED_RING_COUNT; i++) {
            rgb[i][0] = (uint8_t)((float)st->r * lvl[i] * k);
            rgb[i][1] = (uint8_t)((float)st->g * lvl[i] * k);
            rgb[i][2] = (uint8_t)((float)st->b * lvl[i] * k);
            sum += (uint32_t)rgb[i][0] + rgb[i][1] + rgb[i][2];
        }
        // Current cap: the amp and the LEDs share a 500 mA USB port.
        const uint32_t cap = audio_out_amp_on() ? CONFIG_CHAT_NODE_LED_MAX_MA_PLAYING : CONFIG_CHAT_NODE_LED_MAX_MA;
        uint32_t ma = sum * CONFIG_CHAT_NODE_LED_MA_PER_CHANNEL / 255u;
        if (ma > cap) {
            const float s = (float)cap / (float)ma;
            for (int i = 0; i < LED_RING_COUNT; i++) {
                for (int c = 0; c < 3; c++) {
                    rgb[i][c] = (uint8_t)((float)rgb[i][c] * s);
                }
            }
            ma = cap;
        }
        atomic_store(&s_ma, ma);
        atomic_store(&s_cap_ma, cap);

        if (first || memcmp(rgb, last, sizeof(rgb)) != 0) {
            first = false;
            // Colour order (GRB) is handled by led_strip's pixel format.
            for (int i = 0; i < LED_RING_COUNT; i++) {
                led_strip_set_pixel(s_strip, (uint32_t)i, rgb[i][0], rgb[i][1], rgb[i][2]);
            }
            led_strip_refresh(s_strip);
            memcpy(last, rgb, sizeof(rgb));
        }
        vTaskDelayUntil(&wake, pdMS_TO_TICKS(FRAME_MS));
    }
}

esp_err_t led_init(void)
{
    led_strip_config_t strip_cfg = {
        .strip_gpio_num = PIN_LED_DATA,
        .max_leds = LED_RING_COUNT,
        .led_pixel_format = LED_PIXEL_FORMAT_GRB,
        .led_model = LED_MODEL_SK6812,
        .flags.invert_out = false,  // the 74AHCT1G125 buffer does not invert
    };
    led_strip_rmt_config_t rmt_cfg = {
        .clk_src = RMT_CLK_SRC_DEFAULT,
        .resolution_hz = 10 * 1000 * 1000,
        .flags.with_dma = false,    // 12 LEDs: the RMT driver refills its memory block by interrupt
    };
    esp_err_t err = led_strip_new_rmt_device(&strip_cfg, &rmt_cfg, &s_strip);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "led_strip init failed: %s", esp_err_to_name(err));
        return err;
    }
    led_strip_clear(s_strip);
    xTaskCreatePinnedToCore(led_task, "led", 3072, NULL, 3, NULL, 0);
    return ESP_OK;
}
