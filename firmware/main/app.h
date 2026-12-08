// Device-level actions shared by the touch handler and the console.
#pragma once

#include <stdbool.h>

// Mutes/unmutes the mic locally (immediate), persists it, tells the gateway.
void app_set_mic_muted(bool muted, const char *source);
// Sets the speaker volume (0-100) and tells the gateway (`volume` message);
// save: also write it to NVS now.
void app_set_volume(int level, const char *source, bool save);
// Erases stored credentials and settings, then reboots. Does not return.
void app_factory_reset(void);
