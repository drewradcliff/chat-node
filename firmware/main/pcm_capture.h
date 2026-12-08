// One-shot local recording of one or two sample streams fed by an audio task,
// for console bring-up tools (loopback, AEC calibration). Nothing captured here
// is ever sent anywhere.
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

typedef struct {
    portMUX_TYPE mux;
    int16_t *a, *b;         // b may be NULL (single stream)
    size_t len, pos;
    SemaphoreHandle_t done;
} pcm_capture_t;

bool pcm_capture_init(pcm_capture_t *c);
// Called by the audio task with n samples of each stream (b may be NULL).
void pcm_capture_feed(pcm_capture_t *c, const int16_t *a, const int16_t *b, size_t n);
// Arms a capture; false if one is already running.
bool pcm_capture_start(pcm_capture_t *c, int16_t *a, int16_t *b, size_t n);
// Waits for the armed capture; on timeout it is cancelled and false returned.
bool pcm_capture_wait(pcm_capture_t *c, TickType_t timeout);
