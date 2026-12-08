// Shared device state. Every field is atomic so any task may read it without
// locks. The conversation state is written only by the conversation task
// (conversation.c), which applies the gateway's `state` messages and the
// device's own local transitions (wake, interrupt, cancel, follow-up, local
// timeouts). The device owns mic mute.
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "led.h"

typedef enum {
    LINK_BOOTING = 0,
    LINK_NEEDS_PROVISIONING,
    LINK_WIFI_CONNECTING,
    LINK_GATEWAY_CONNECTING,
    LINK_READY,             // socket open and the gateway has sent "welcome"
} link_state_t;

typedef enum {
    CONV_IDLE = 0,
    CONV_LISTENING,
    CONV_THINKING,
    CONV_SPEAKING,
    CONV_ERROR,
} conv_state_t;

typedef enum {
    TOUCH_HINT_NONE = 0,
    TOUCH_HINT_HOLD_ARMED,      // release now toggles mute
    TOUCH_HINT_RESET_WARNING,   // keep holding to factory-reset
    TOUCH_HINT_RESET_ARMED,     // release now erases credentials
} touch_hint_t;

void app_state_init(bool muted, bool full_duplex, uint32_t sample_rate);

void app_state_set_link(link_state_t s);
link_state_t app_state_link(void);

void app_state_set_conv(conv_state_t s);
conv_state_t app_state_conv(void);
// Listening for a follow-up after a reply (LED breathes blue instead of solid).
void app_state_set_follow_up(bool on);
bool app_state_follow_up(void);

// Turn counter: bumped on every local transition the gateway has not seen yet
// (wake, interrupt, cancel, local end of listening). Sent with those messages;
// gateway `state` / `audio_start` messages carrying an older turn are stale.
uint32_t app_state_turn(void);
uint32_t app_state_next_turn(void);

// Error shown on the LED (auth failure, gateway "error" message) until cleared.
void app_state_set_fault(bool fault);
bool app_state_fault(void);

// Muting bumps the mic epoch so frames already queued are discarded too.
void app_state_set_muted(bool muted);
bool app_state_muted(void);
uint32_t app_state_mic_epoch(void);

// Full duplex = open-mic barge-in: the echo-cancelled mic keeps streaming
// while thinking/speaking so the gateway can detect the user talking over the
// reply. Local interrupts (touch, wake word) work either way.
void app_state_set_full_duplex(bool on);
bool app_state_full_duplex(void);

// Downlink (playback) sample rate. The uplink is always AUDIO_UPLINK_RATE.
bool app_state_rate_supported(uint32_t rate);
void app_state_set_sample_rate(uint32_t rate);
uint32_t app_state_sample_rate(void);

// Follow-up listening window after playback, ms (0 = off).
void app_state_set_follow_up_ms(uint32_t ms);
uint32_t app_state_follow_up_ms(void);

void app_state_set_touch_hint(touch_hint_t h);
// A volume pad was used: show the volume arc on the ring for a moment.
void app_state_show_volume(void);

// True when captured mic audio may be sent to the gateway right now.
bool app_state_mic_should_stream(void);

led_state_t app_state_led_state(void);

const char *app_state_conv_name(conv_state_t s);
bool app_state_conv_from_name(const char *name, conv_state_t *out);
const char *app_state_link_name(link_state_t s);
