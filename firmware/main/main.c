#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_app_desc.h"
#include "sdkconfig.h"
#include "app.h"
#include "app_state.h"
#include "audio_in.h"
#include "audio_out.h"
#include "aec_ref.h"
#include "conversation.h"
#include "front_end.h"
#include "console_cmds.h"
#include "led.h"
#include "net.h"
#include "protocol.h"
#include "storage.h"
#include "touch.h"
#include "ws_client.h"

static const char *TAG = "main";

void app_set_mic_muted(bool muted, const char *source)
{
    app_state_set_muted(muted);     // first: stops audio leaving at once
    ESP_LOGI(TAG, "mic %s (%s)", muted ? "MUTED" : "unmuted", source);
    protocol_send_mic_mute(muted, source);
    conversation_mute_changed(muted);   // wake word off/on, ends a listening turn
    storage_set_muted(muted);
}

void app_factory_reset(void)
{
    storage_factory_reset();
    vTaskDelay(pdMS_TO_TICKS(200));
    esp_restart();
}

void app_set_volume(int level, const char *source, bool save)
{
    if (level < 0) level = 0;
    if (level > 100) level = 100;
    // Keeps the gateway's speaker mute (volume message "muted") as it is.
    audio_out_set_volume((uint8_t)level, audio_out_speaker_muted());
    protocol_send_volume((uint8_t)level, source);
    if (save) {
        storage_set_volume((uint8_t)level);
    }
}

static void on_volume_pad(touch_pad_id_t pad, touch_event_t ev)
{
    if (ev == TOUCH_EV_VOL_STEP) {
        int step = (pad == TOUCH_PAD_VOL_UP) ? CONFIG_CHAT_NODE_VOLUME_STEP : -CONFIG_CHAT_NODE_VOLUME_STEP;
        int now = audio_out_volume();
        int next = now + step;
        if (next < 0) next = 0;
        if (next > 100) next = 100;
        app_state_show_volume();        // the arc shows even at the end stops
        if (next != now) {
            app_set_volume(next, "touch", false);   // NVS is written on release, not per step
        }
    } else if (ev == TOUCH_EV_VOL_RELEASE) {
        app_state_show_volume();
        if (storage_get_volume(CONFIG_CHAT_NODE_DEFAULT_VOLUME) != audio_out_volume()) {
            storage_set_volume(audio_out_volume());
        }
    }
}

static void on_touch(touch_pad_id_t pad, touch_event_t ev, uint32_t duration_ms)
{
    ESP_LOGI(TAG, "touch %s %s %u ms", touch_pad_name(pad), touch_event_name(ev), (unsigned)duration_ms);
    if (pad != TOUCH_PAD_CENTRE) {
        on_volume_pad(pad, ev);
        return;
    }
    switch (ev) {
    case TOUCH_EV_DOWN:
    case TOUCH_EV_VOL_STEP:
    case TOUCH_EV_VOL_RELEASE:
        break;
    case TOUCH_EV_TAP:
        conversation_tap();
        break;
    case TOUCH_EV_HOLD_ARMED:
        app_state_set_touch_hint(TOUCH_HINT_HOLD_ARMED);
        break;
    case TOUCH_EV_HOLD:
        app_state_set_touch_hint(TOUCH_HINT_NONE);
        app_set_mic_muted(!app_state_muted(), "touch");
        break;
    case TOUCH_EV_RESET_WARNING:
        ESP_LOGW(TAG, "keep touching to factory-reset stored credentials (release at 10-15 s to confirm)");
        app_state_set_touch_hint(TOUCH_HINT_RESET_WARNING);
        break;
    case TOUCH_EV_RESET_ARMED:
        ESP_LOGW(TAG, "release NOW to erase stored credentials");
        app_state_set_touch_hint(TOUCH_HINT_RESET_ARMED);
        break;
    case TOUCH_EV_RESET_CANCEL:
    case TOUCH_EV_STUCK:
        app_state_set_touch_hint(TOUCH_HINT_NONE);
        break;
    case TOUCH_EV_FACTORY_RESET:
        app_factory_reset();
        break;
    }
}

static void on_playback_done(void)
{
    conversation_playback_done();   // audio task: only queues an event
}

static void on_wake_word(void)
{
    conversation_wake_word();       // afe task: only queues an event
}

void app_main(void)
{
    const bool brownout = esp_reset_reason() == ESP_RST_BROWNOUT;
    ESP_LOGI(TAG, "chat-node %s, reset reason: %s", esp_app_get_description()->version, protocol_reset_reason());

    ESP_ERROR_CHECK(storage_init());
#if CONFIG_CHAT_NODE_FULL_DUPLEX
    const bool full_duplex = true;
#else
    const bool full_duplex = false;     // bool Kconfig symbols are undefined when "n"
#endif
    app_state_init(storage_get_muted(), full_duplex, CONFIG_CHAT_NODE_SAMPLE_RATE);
    ESP_LOGI(TAG, "device id %s", storage_device_id());

    // The echo-reference ring must exist before audio_out starts pushing.
    ESP_ERROR_CHECK(aec_ref_init());
    aec_ref_set_trim_us(storage_get_tuning(STORAGE_KEY_AEC_DELAY, CONFIG_CHAT_NODE_AEC_REF_DELAY_US));
    // Amp pin is driven low inside audio_out_init before anything else plays.
    ESP_ERROR_CHECK(audio_out_init(brownout));
    audio_out_set_volume(storage_get_volume(CONFIG_CHAT_NODE_DEFAULT_VOLUME), false);
    audio_out_set_done_cb(on_playback_done);

    if (led_init() != ESP_OK) {
        ESP_LOGE(TAG, "LED unavailable, continuing without it");
    }
    // The front end comes up before audio_in so audio_in knows from its first
    // block whether to feed the AFE or send the plain mic. Without it (no model
    // partition, out of memory) the device runs on: touch still works.
    esp_err_t fe = front_end_init(on_wake_word);
    if (fe != ESP_OK) {
        ESP_LOGE(TAG, "audio front end unavailable (%s): no wake word, no echo cancellation",
                 esp_err_to_name(fe));
    }
    ESP_ERROR_CHECK(audio_in_init());
    ESP_ERROR_CHECK(conversation_init());
    if (touch_init(on_touch) != ESP_OK) {
        ESP_LOGE(TAG, "touch pad unavailable");    // keep running: wake word and console still work
    }
    ESP_ERROR_CHECK(net_init());
    ESP_ERROR_CHECK(ws_client_start());
    if (console_start() != ESP_OK) {
        ESP_LOGE(TAG, "console unavailable");   // keep running: the device still works
    }

    if (net_wifi_start() == ESP_ERR_NOT_FOUND) {
        ESP_LOGW(TAG, "provisioning needed: type `help` on this console");
    }
    if (brownout) {
        ESP_LOGW(TAG, "previous reset was a brown-out: check the USB supply (needs 5 V / 500 mA+)");
    }
}
