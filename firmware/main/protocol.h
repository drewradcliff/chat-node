// JSON control messages (see PROTOCOL.md). Outbound helpers build a message
// and hand it to ws_client_send_json(); they never block.
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define PROTOCOL_VERSION 2

// Called from the WebSocket task with one complete text frame.
void protocol_handle_text(const char *txt, size_t len);

void protocol_send_hello(void);
// source: "wake_word" | "touch". turn: app_state_turn() after the transition.
void protocol_send_wake(const char *source, uint32_t turn);
// then: "listening" | "idle"; played_ms: how much of the reply was heard.
void protocol_send_interrupt(const char *source, const char *then, uint32_t played_ms, uint32_t turn);
void protocol_send_cancel(const char *source, uint32_t turn);
// reason: "no_speech" | "silence" | "max_length" | "muted"
void protocol_send_listen_end(const char *reason, uint32_t turn);
void protocol_send_mic_mute(bool muted, const char *source);
// The speaker volume was changed on the device. source: "touch" | "console".
void protocol_send_volume(uint8_t level, const char *source);
void protocol_send_playback_done(bool follow_up, uint32_t turn);
void protocol_send_ping(void);
void protocol_send_error(const char *code, const char *message);

const char *protocol_reset_reason(void);
