// Every GPIO used by chat-node lives here; no other file names a pin number.
// The board's fixed geometry (microphone and LED positions) is here too.
// Module: ESP32-S3-WROOM-1U-N16R8 (external antenna; same chip and memory as the
// -1 version, nothing differs for firmware). Round board; pin map final as
// routed (2026-12-07).
//
// Reserved, never use:
//   GPIO0      BOOT strapping button (chip's internal pull-up only, no external
//              resistor); firmware leaves it alone
//   GPIO19/20  native USB D-/D+: the only console and programming port
//   GPIO35-37  octal PSRAM
// Everything not named below is unconnected. UART0 (GPIO43/44) is not brought out.
#pragma once

#include "driver/gpio.h"
#include "driver/i2s_types.h"

// ---- Microphones: two TDK T3902 (PDM) sharing ONE clock and ONE data line ----
// PDM receive exists only on I2S0 of the ESP32-S3.
//   MK1: SELECT low  -> drives DATA while the clock is low.  ESP-IDF calls this
//        I2S_PDM_SLOT_LEFT ("the PDM device whose 'select' pin is pulled down").
//   MK2: SELECT high -> drives DATA while the clock is high: I2S_PDM_SLOT_RIGHT.
// Seen from above, USB socket at the back: MK1 is on the RIGHT, MK2 on the LEFT,
// 49 mm apart. In stereo mode the S3 puts the right slot first in the buffer
// (ESP-IDF v5.3 I2S guide, PDM RX table), so samples arrive MK2, MK1, MK2, ...
// If `miclevel` shows the two swapped at bring-up (scratch next to one mic),
// swap the two buffer indices below.
#define MIC_I2S_PORT        I2S_NUM_0
#define PIN_MIC_SCK         GPIO_NUM_5      // PDM clock, both mics
#define PIN_MIC_SD          GPIO_NUM_4      // PDM data, both mics
#define MIC_STEREO_IDX_MK1  1               // position in each stereo sample pair
#define MIC_STEREO_IDX_MK2  0
#define MIC_SINGLE_SLOT     I2S_PDM_SLOT_LEFT   // the one-microphone build uses MK1
#define MIC_SPACING_MM      49

// ---- Amplifier: MAX98357A, I2S1 TX only, no MCLK ----
#define AMP_I2S_PORT        I2S_NUM_1
#define PIN_AMP_LRCLK       GPIO_NUM_38
#define PIN_AMP_BCLK        GPIO_NUM_39
#define PIN_AMP_DIN         GPIO_NUM_40
// High = amp on (left channel). Low/Hi-Z = shutdown (100k pull-down inside the
// amp keeps it off through boot).
#define PIN_AMP_SD_MODE     GPIO_NUM_41

// ---- Touch pads: bare copper under 2.4 mm of black nylon ----
// ESP32-S3 touch channel n is GPIOn for n = 1..14 (soc/touch_sensor_channel.h;
// touch.c checks it). The touch driver owns these pins; no gpio_config. Plain
// numbers, so this header doesn't pull the touch driver into every file.
// The left mic's data line and a 3.3 V trace run under the volume pads on the
// other layer, and I2S lines pass 1 mm from the pad edges: see README.
#define TOUCH_CH_CENTRE     12              // wake / stop / hold: mute / long hold: reset
#define PIN_TOUCH_CENTRE    GPIO_NUM_12
#define TOUCH_CH_VOL_DOWN   8               // left pad
#define PIN_TOUCH_VOL_DOWN  GPIO_NUM_8
#define TOUCH_CH_VOL_UP     1               // right pad
#define PIN_TOUCH_VOL_UP    GPIO_NUM_1

// ---- LED ring: 12 x SK6812MINI-E in one chain, through a non-inverting
// 74AHCT1G125 buffer, on a 56 mm circle ----
#define PIN_LED_DATA        GPIO_NUM_16
#define LED_RING_COUNT      12
// Angle of each LED, in chain order, in degrees clockwise from the USB socket
// (12 o'clock), seen from above. The only copy of this table.
#define LED_RING_ANGLES_DEG { 18, 45, 75, 105, 135, 165, 195, 225, 255, 285, 315, 342 }
