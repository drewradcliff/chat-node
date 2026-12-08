#pragma once

#include <stdint.h>
#include "sdkconfig.h"

// Microphones fed to the audio front end: 2 (MK1 + MK2, default) or 1 (MK1
// only, CONFIG_CHAT_NODE_MICS_1). Both are always captured; index 0 = MK1.
#if CONFIG_CHAT_NODE_MICS_1
#define AUDIO_MIC_COUNT         1
#else
#define AUDIO_MIC_COUNT         2
#endif

#define AUDIO_FRAME_MS          20
// The mic always runs at 48 kHz (PDM clock 3.072 MHz, inside the T3902's
// standard mode) and is decimated by 3 to 16 kHz, the only rate esp-sr's audio
// front end (AEC, NS, VAD, WakeNet) accepts.
#define AUDIO_MIC_RATE          48000
// Uplink (device -> gateway) is always the AFE output: 16 kHz mono.
#define AUDIO_UPLINK_RATE       16000
#define AUDIO_UPLINK_FRAME      (AUDIO_UPLINK_RATE * AUDIO_FRAME_MS / 1000)    // 320 samples
// Downlink (playback) rates the gateway may choose; they must divide 48000 so
// the echo reference can be resampled to 16 kHz with integer factors.
#define AUDIO_MAX_RATE          48000
#define AUDIO_MAX_FRAME_SAMPLES (AUDIO_MAX_RATE * AUDIO_FRAME_MS / 1000)

static inline uint32_t audio_frame_samples(uint32_t rate)
{
    return rate * AUDIO_FRAME_MS / 1000;
}
