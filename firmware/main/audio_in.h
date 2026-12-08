// Microphone capture. Owns I2S0 (PDM RX), the "audio_in" task and the uplink
// message buffer that the WebSocket sender drains.
//
// The task always runs (the T3902s sleep when their clock stops): every 20 ms
// it reads 960 stereo frames at 48 kHz (MK1 and MK2 share the clock and data
// line), high-passes and decimates each mic to 320 samples at 16 kHz, fetches
// the matching echo reference (aec_ref) and feeds mics + reference to the
// audio front end (front_end). The front end's echo-cancelled output comes back
// through audio_in_send_uplink(). Without a working front end the plain mic
// signal goes there instead.
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "freertos/FreeRTOS.h"
#include "freertos/message_buffer.h"
#include "esp_err.h"
#include "audio_common.h"

// One message in the uplink buffer. Only epoch + the used part of pcm is stored.
typedef struct {
    uint32_t epoch;
    int16_t pcm[AUDIO_UPLINK_FRAME];
} mic_frame_t;

esp_err_t audio_in_init(void);
MessageBufferHandle_t audio_in_frames(void);

// Queues one 16 kHz uplink frame if app_state allows mic audio to leave right
// now (link ready, not muted, conversation state); otherwise drops it. Never
// blocks.
void audio_in_send_uplink(const int16_t *pcm, size_t n);

void audio_in_set_gain_shift(uint8_t shift);
uint8_t audio_in_gain_shift(void);

// Level of the most recent 20 ms of raw mic (before the AEC), 16-bit scale.
// mic: 0 = MK1 (right), 1 = MK2 (left); both are measured even in the
// one-microphone build.
void audio_in_level(int mic, uint32_t *rms, uint32_t *peak);
uint32_t audio_in_dropped_frames(void);

// Local recordings at 16 kHz of MK1 (nothing is sent). `ref` (optional)
// receives the aligned echo reference for the same samples. Start, then wait.
bool audio_in_capture_start(int16_t *mic, int16_t *ref, size_t samples);
bool audio_in_capture_wait(TickType_t timeout);
