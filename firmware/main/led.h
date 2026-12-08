#pragma once

#include <stdint.h>
#include "esp_err.h"

typedef enum {
    LED_BOOTING = 0,
    LED_PROVISIONING,
    LED_WIFI_CONNECTING,
    LED_GATEWAY_CONNECTING,
    LED_IDLE,
    LED_LISTENING,
    LED_FOLLOW_UP,          // listening for a follow-up after a reply
    LED_THINKING,
    LED_SPEAKING,
    LED_MUTED,
    LED_ERROR,
    LED_FACTORY_RESET,      // touch held past the warning time
    LED_HOLD_ARMED,         // touch held 1.5 s: release to toggle mute
    LED_RESET_ARMED,        // touch held 10 s: release now to erase
    LED_VOLUME,             // a volume pad is in use: volume as an arc
    LED_STATE_COUNT
} led_state_t;

// The 12-LED ring (board_pins.h: LED_RING_COUNT, LED_RING_ANGLES_DEG).
// Starts the LED task; it polls app_state_led_state() every 20 ms, draws that
// state's animation, applies the brightness, then scales the frame down so its
// estimated current stays under the cap (CONFIG_CHAT_NODE_LED_MAX_MA, lower
// while the amp is on).
esp_err_t led_init(void);
void led_set_brightness(uint8_t brightness);
uint8_t led_brightness(void);
// Estimated LED current of the last frame and the cap in force, mA.
void led_current(uint32_t *ma, uint32_t *cap_ma);
