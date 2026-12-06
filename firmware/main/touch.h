// Capacitive touch pad on TOUCH_PAD_CHANNEL (board_pins.h), replacing the old
// key switch. A polling task (10 ms) filters the reading, tracks the baseline,
// debounces and reports gestures:
//
//   tap        touch shorter than CONFIG_CHAT_NODE_TOUCH_TAP_MAX_MS, on release
//   hold       released after CONFIG_CHAT_NODE_TOUCH_HOLD_MS but before the
//              factory-reset warning: mic mute toggle (fired on release, so an
//              object left on the lid never toggles anything)
//   reset      held past CONFIG_CHAT_NODE_FACTORY_RESET_MS, then released
//              within CONFIG_CHAT_NODE_FACTORY_RESET_WINDOW_MS (see touch.c)
//   stuck      "touched" for CONFIG_CHAT_NODE_TOUCH_STUCK_MS (wet lid, object
//              on it): the baseline is taken again and no gesture fires
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

typedef enum {
    TOUCH_EV_DOWN,              // debounced touch start (informational)
    TOUCH_EV_TAP,               // duration_ms = how long it was touched
    TOUCH_EV_HOLD_ARMED,        // still touched at HOLD_MS: release now toggles mute
    TOUCH_EV_HOLD,              // released while armed: toggle mute
    TOUCH_EV_RESET_WARNING,     // still touched at RESET_WARNING_MS
    TOUCH_EV_RESET_ARMED,       // still touched at FACTORY_RESET_MS: release now erases
    TOUCH_EV_RESET_CANCEL,      // released before RESET_MS, or never released in the window
    TOUCH_EV_FACTORY_RESET,     // released inside the reset window
    TOUCH_EV_STUCK,             // touched too long: re-baselined, gesture dropped
} touch_event_t;

// Called from the touch task. Must not block for long.
typedef void (*touch_cb_t)(touch_event_t ev, uint32_t duration_ms);

esp_err_t touch_init(touch_cb_t cb);

typedef struct {
    uint32_t raw;           // hardware raw count (larger = more capacitance on the S3)
    uint32_t smooth;        // hardware IIR-smoothed count
    uint32_t filtered;      // after the firmware median filter
    uint32_t baseline;      // firmware baseline
    uint32_t threshold;     // touch-on level (baseline + delta)
    uint32_t release;       // touch-off level (hysteresis)
    uint32_t noise_pm;      // recent peak-to-peak noise, per mille of baseline
    bool touched;
} touch_reading_t;

void touch_get_reading(touch_reading_t *out);
const char *touch_event_name(touch_event_t ev);

// Threshold = baseline * (1 + permille/1000). Applied at once (not saved here).
void touch_set_threshold_permille(uint32_t permille);
uint32_t touch_threshold_permille(void);
// Take the current reading as the new untouched baseline.
void touch_rebaseline(void);
