// Three capacitive touch pads (board_pins.h): centre, volume down (left),
// volume up (right). A polling task (10 ms) filters each reading, tracks a
// baseline per pad, decides which pad is touched, debounces and reports
// gestures.
//
// Centre pad (unchanged behaviour):
//   tap        touch shorter than CONFIG_CHAT_NODE_TOUCH_TAP_MAX_MS, on release
//   hold       released after CONFIG_CHAT_NODE_TOUCH_HOLD_MS but before the
//              factory-reset warning: mic mute toggle (on release, so an
//              object left on the lid never toggles anything)
//   reset      held past CONFIG_CHAT_NODE_FACTORY_RESET_MS, then released
//              within CONFIG_CHAT_NODE_FACTORY_RESET_WINDOW_MS
// Volume pads:
//   one step on touch, then repeated steps while held
//   (CONFIG_CHAT_NODE_VOLUME_REPEAT_DELAY_MS, then every _REPEAT_MS)
// All pads:
//   stuck      "touched" for CONFIG_CHAT_NODE_TOUCH_STUCK_MS (wet lid, object
//              on it): that pad's baseline is taken again, no gesture fires
//
// Only one pad counts as touched at a time: the one with the strongest
// reading relative to its own threshold (a finger between two pads raises
// both). While the centre pad is touched the volume pads are ignored.
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

typedef enum {
    TOUCH_PAD_CENTRE = 0,
    TOUCH_PAD_VOL_DOWN,         // left
    TOUCH_PAD_VOL_UP,           // right
    TOUCH_PAD_COUNT
} touch_pad_id_t;

typedef enum {
    TOUCH_EV_DOWN,              // debounced touch start (informational)
    TOUCH_EV_TAP,               // centre: duration_ms = how long it was touched
    TOUCH_EV_HOLD_ARMED,        // centre: still touched at HOLD_MS: release now toggles mute
    TOUCH_EV_HOLD,              // centre: released while armed: toggle mute
    TOUCH_EV_RESET_WARNING,     // centre: still touched at RESET_WARNING_MS
    TOUCH_EV_RESET_ARMED,       // centre: still touched at FACTORY_RESET_MS: release now erases
    TOUCH_EV_RESET_CANCEL,      // centre: released before RESET_MS, or never released in the window
    TOUCH_EV_FACTORY_RESET,     // centre: released inside the reset window
    TOUCH_EV_VOL_STEP,          // volume pad: one step (on touch, then repeats while held)
    TOUCH_EV_VOL_RELEASE,       // volume pad: released (save the level now)
    TOUCH_EV_STUCK,             // any pad touched too long: re-baselined, gesture dropped
} touch_event_t;

// Called from the touch task. Must not block for long.
typedef void (*touch_cb_t)(touch_pad_id_t pad, touch_event_t ev, uint32_t duration_ms);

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

void touch_get_reading(touch_pad_id_t pad, touch_reading_t *out);
const char *touch_event_name(touch_event_t ev);
const char *touch_pad_name(touch_pad_id_t pad);     // "centre", "vol-", "vol+"

// Threshold = baseline * (1 + permille/1000). Applied at once (not saved here).
void touch_set_threshold_permille(touch_pad_id_t pad, uint32_t permille);
uint32_t touch_threshold_permille(touch_pad_id_t pad);
// Take the current readings as the new untouched baselines (all pads).
void touch_rebaseline(void);
