// Audio front end: Espressif esp-sr AFE with two mic channels and one playback
// reference channel ("MMR": AEC -> BSS -> VAD -> WakeNet), or one mic ("MR":
// AEC -> (NS) -> VAD -> WakeNet) with CONFIG_CHAT_NODE_MICS_1. Owns the AFE
// instance and the "afe" fetch task.
//
// audio_in feeds 16 kHz mic + reference blocks (front_end_feed, in the audio_in
// task); the fetch task takes the echo-cancelled output, reports wake words and
// voice activity, and hands 20 ms uplink frames to audio_in_send_uplink() (which
// applies the mute / state gating).
//
// If the AFE can't start (no "model" partition, models missing, out of memory)
// the device keeps working without wake word or echo cancellation: audio_in
// then sends the plain mic signal, and touch still starts a conversation.
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "freertos/FreeRTOS.h"
#include "esp_err.h"

// Called from the fetch task when the wake word is detected. Must not block.
typedef void (*front_end_wake_cb_t)(void);

esp_err_t front_end_init(front_end_wake_cb_t cb);
bool front_end_ready(void);

// audio_in task only: n samples of MK1, MK2 (NULL in the one-mic build) and
// the aligned reference, all at 16 kHz.
void front_end_feed(const int16_t *mic0, const int16_t *mic1, const int16_t *ref, size_t n);

// Wake word detection on/off (off while muted). Applied in the fetch task.
void front_end_set_wake_enabled(bool on);
bool front_end_wake_enabled(void);
// Detection threshold 0.4-0.9999 (esp-sr's range); <= 0 restores the model default.
void front_end_set_wake_threshold(float threshold);
const char *front_end_wake_word(void);      // e.g. "Jarvis"; NULL if unavailable
const char *front_end_wake_model(void);     // e.g. "wn9_jarvis_tts"

// Voice activity on the AFE output.
bool front_end_speech(void);
uint32_t front_end_last_speech_ms(void);    // esp_timer ms of the last speech frame, 0 = never

void front_end_level(uint32_t *rms, uint32_t *peak);   // AFE output, last fetch block

typedef struct {
    uint32_t wake_detections;
    uint32_t fetch_errors;
    float ringbuf_free_pct;     // last reported by esp-sr
    int feed_chunk;             // samples per channel per feed
    int last_wake_channel;      // AFE output channel that heard the last wake word
    int fetch_chunk;
} front_end_stats_t;
void front_end_stats(front_end_stats_t *out);

// Records `n` samples of the AFE output (local only, for `aec cal`).
bool front_end_capture_start(int16_t *buf, size_t n);
bool front_end_capture_wait(TickType_t timeout);
