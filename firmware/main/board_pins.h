// Every GPIO used by chat-node lives here; no other file names a pin number.
// Module: ESP32-S3-WROOM-1-N16R8. Pin map is final as of the routed PCB.
//
// Reserved, never use:
//   GPIO0      BOOT strapping button (chip's internal pull-up only, no external
//              resistor); firmware leaves it alone
//   GPIO19/20  native USB D-/D+: the only console and programming port
//   GPIO35-37  octal PSRAM
// UART0 (GPIO43/44) is not brought out on this board.
// Spare, unconnected: GPIO9, GPIO10, GPIO12, GPIO13, GPIO15, GPIO17, GPIO18.
// (GPIO15 carried the old Kailh Choc key switch, removed from the board on
// 2026-12-06; nothing drives or reads it now.)
#pragma once

#include "driver/gpio.h"
#include "driver/i2s_types.h"

// Microphone: TDK T3902 (PDM), clock and data only. PDM receive exists only on
// I2S0 of the ESP32-S3, so the mic must stay on this port.
// SELECT is tied to GND: the mic drives DATA while the clock is low ("DATA1",
// which TDK calls the right channel). If `miclevel` reads silence or noise at
// first bring-up, change MIC_PDM_SLOT to I2S_PDM_SLOT_LEFT: vendors and the
// ESP-IDF do not all name the two clock halves the same way.
#define MIC_I2S_PORT        I2S_NUM_0
#define PIN_MIC_SCK         GPIO_NUM_11     // PDM clock
#define PIN_MIC_SD          GPIO_NUM_14     // PDM data
#define MIC_PDM_SLOT        I2S_PDM_SLOT_RIGHT

// Amplifier: MAX98357A, I2S1 TX only, no MCLK.
#define AMP_I2S_PORT        I2S_NUM_1
#define PIN_AMP_DIN         GPIO_NUM_5
#define PIN_AMP_BCLK        GPIO_NUM_6
#define PIN_AMP_LRCLK       GPIO_NUM_7
// High = amp on (left channel). Low/Hi-Z = shutdown (100k pull-down inside the
// amp keeps it off through boot).
#define PIN_AMP_SD_MODE     GPIO_NUM_4

// Touch pad: 11 mm round copper pad on the back of the PCB, pressed against the
// inside of the 2.0 mm plastic lid, solid ground plane on the other layer
// behind it. ESP32-S3 touch channel 8 is GPIO8 (TOUCH_PAD_NUM8_GPIO_NUM == 8 in
// soc/touch_sensor_channel.h; touch.c checks it). The touch driver owns the
// pin; no gpio_config. A plain number, so this header doesn't pull the touch
// driver into every file.
#define TOUCH_PAD_CHANNEL   8               // touch_pad_t TOUCH_PAD_NUM8
#define PIN_TOUCH           GPIO_NUM_8

// Status LED: SK6812MINI-E through a non-inverting 74AHCT1G125 buffer.
#define PIN_LED_DATA        GPIO_NUM_16
