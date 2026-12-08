// Software echo reference for the AEC.
//
// The board has no hardware loopback of the speaker signal, so the reference
// channel is rebuilt from the samples audio_out hands to I2S1: each 20 ms frame
// (after volume, ceiling and fades, i.e. exactly what the amp receives) is
// resampled to 16 kHz and appended to a ring buffer here. audio_in, after each
// 20 ms mic block, asks for the 320 reference samples that were coming out of
// the speaker while that block was being captured.
//
// Alignment, without hardware timestamps:
//   * Both I2S ports are clocked from the same chip clock (the default I2S clock
//     source, derived from the one 40 MHz crystal), so the two sample streams
//     cannot drift apart over time: once the offset between the mic sample count
//     and the reference sample count is known, it stays valid.
//   * The offset is estimated from when the blocking I2S calls return: an
//     i2s_channel_write() that had to wait returns right after a TX DMA
//     descriptor finished, so the last sample written plays one full DMA queue
//     later; an i2s_channel_read() that had to wait returns right after an RX
//     descriptor filled. Each such pair gives one estimate; the median of 31 is
//     locked in. Estimates keep being made, and a different median twice in a
//     row (more than 1 ms off) re-locks and is counted.
//   * Anything that breaks the TX stream's continuity (a playback sample-rate
//     change, a failed write) bumps a generation counter and forces a re-lock.
//   * What the estimate can't see (the PDM filter in the chip, the amp's digital
//     filter, sound travelling 1-2 cm) is a fixed trim: CONFIG_CHAT_NODE_AEC_REF_DELAY_US,
//     or the value saved with `aec delay`. Measure it with `aec cal`.
//
// UNTESTED: the DMA-queue model is from the ESP-IDF I2S driver's documented
// behaviour; `aec cal` is how to check it on hardware.
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

#define AEC_REF_RATE        16000

esp_err_t aec_ref_init(void);

// Producer (audio_out task). `pcm` is one frame at `rate` (16000, 24000 or
// 48000) as handed to I2S1. Call after i2s_channel_write() returns;
// `queue_us` is the TX DMA queue length in time at this rate.
void aec_ref_push(const int16_t *pcm, size_t n, uint32_t rate, int64_t write_return_us, uint32_t queue_us);
// The TX stream restarted or skipped (rate change, write error).
void aec_ref_discontinuity(void);

// Consumer (audio_in task). Fills `n` reference samples at 16 kHz matching the
// mic block of `n` samples whose last sample was captured at `capture_end_us`.
// `waited`: the I2S read blocked, so capture_end_us is a usable timestamp.
void aec_ref_fill(int16_t *out, size_t n, int64_t capture_end_us, bool waited);

void aec_ref_set_trim_us(int32_t us);
int32_t aec_ref_trim_us(void);

typedef struct {
    bool locked;
    int32_t offset;         // ref index - mic index, samples (before the trim)
    uint32_t relocks;       // re-locks after the first lock
    uint32_t gaps;          // reference samples not available (filled with zeros)
    uint32_t generation;    // TX continuity breaks seen
} aec_ref_stats_t;

void aec_ref_stats(aec_ref_stats_t *out);
