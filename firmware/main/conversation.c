#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "sdkconfig.h"
#include "app_state.h"
#include "audio_out.h"
#include "front_end.h"
#include "protocol.h"
#include "conversation.h"

static const char *TAG = "conv";

#define TICK_MS     50

typedef enum { EV_WAKE_WORD, EV_TAP, EV_PLAYBACK_DONE, EV_MUTE, EV_GW_STATE } ev_type_t;

typedef struct {
    ev_type_t type;
    conv_state_t state;
    bool flag;          // EV_MUTE: muted; EV_GW_STATE: has_turn
    uint32_t turn;
} conv_ev_t;

typedef enum { ORIGIN_WAKE, ORIGIN_FOLLOW_UP, ORIGIN_GATEWAY } origin_t;

static QueueHandle_t s_q;
static uint32_t s_listen_since;
static origin_t s_origin;

static inline uint32_t now_ms(void) { return (uint32_t)(esp_timer_get_time() / 1000); }

static void post(const conv_ev_t *ev)
{
    if (!s_q || xQueueSend(s_q, ev, 0) != pdTRUE) {
        ESP_LOGW(TAG, "event queue full, event %d dropped", (int)ev->type);
    }
}

void conversation_wake_word(void)     { conv_ev_t e = { .type = EV_WAKE_WORD }; post(&e); }
void conversation_tap(void)           { conv_ev_t e = { .type = EV_TAP }; post(&e); }
void conversation_playback_done(void) { conv_ev_t e = { .type = EV_PLAYBACK_DONE }; post(&e); }
void conversation_mute_changed(bool m) { conv_ev_t e = { .type = EV_MUTE, .flag = m }; post(&e); }

void conversation_gateway_state(conv_state_t s, bool has_turn, uint32_t turn)
{
    conv_ev_t e = { .type = EV_GW_STATE, .state = s, .flag = has_turn, .turn = turn };
    post(&e);
}

static void enter_listening(origin_t origin)
{
    s_origin = origin;
    s_listen_since = now_ms();
    app_state_set_conv(CONV_LISTENING);
    app_state_set_follow_up(origin == ORIGIN_FOLLOW_UP);
}

static void go_idle(void)
{
    app_state_set_conv(CONV_IDLE);
}

static bool link_ready(void)
{
    if (app_state_link() != LINK_READY) {
        ESP_LOGW(TAG, "not connected to the gateway: ignored");
        return false;
    }
    return true;
}

// Local interrupt while thinking/speaking. listen: continue straight into a
// new user turn (wake word) or stop (tap).
static void interrupt(const char *source, bool listen)
{
    uint32_t played = audio_out_interrupt();    // first: silence at once
    uint32_t turn = app_state_next_turn();
    listen = listen && !app_state_muted();
    protocol_send_interrupt(source, listen ? "listening" : "idle", played, turn);
    if (listen) {
        enter_listening(ORIGIN_WAKE);
    } else {
        go_idle();
    }
    ESP_LOGI(TAG, "interrupt (%s) after %u ms of playback -> %s", source, (unsigned)played,
             listen ? "listening" : "idle");
}

static void wake(const char *source)
{
    uint32_t turn = app_state_next_turn();
    // The message is queued before the state changes, so the gateway gets
    // `wake` before the first audio frame of the turn.
    protocol_send_wake(source, turn);
    enter_listening(ORIGIN_WAKE);
    ESP_LOGI(TAG, "wake (%s), turn %u", source, (unsigned)turn);
}

static void end_listening(const char *reason)
{
    uint32_t turn = app_state_next_turn();
    go_idle();
    protocol_send_listen_end(reason, turn);
    ESP_LOGI(TAG, "listening ended locally: %s", reason);
}

static void on_wake_word(void)
{
    if (app_state_muted() || !link_ready()) {
        return;
    }
    switch (app_state_conv()) {
    case CONV_IDLE:
    case CONV_ERROR:
        wake("wake_word");
        break;
    case CONV_THINKING:
    case CONV_SPEAKING:
        interrupt("wake_word", true);
        break;
    case CONV_LISTENING:
        if (s_origin == ORIGIN_FOLLOW_UP) {
            // Wake word inside the follow-up window: same as speaking, keep going.
            s_origin = ORIGIN_WAKE;
            app_state_set_follow_up(false);
        }
        break;
    }
}

static void on_tap(void)
{
    if (!link_ready()) {
        return;
    }
    switch (app_state_conv()) {
    case CONV_IDLE:
    case CONV_ERROR:
        if (app_state_muted()) {
            ESP_LOGI(TAG, "tap ignored: mic is muted (hold 1.5 s to unmute)");
            return;
        }
        wake("touch");
        break;
    case CONV_LISTENING:
    case CONV_THINKING: {
        audio_out_interrupt();      // a reply already on its way must not start
        uint32_t turn = app_state_next_turn();
        go_idle();
        protocol_send_cancel("touch", turn);
        ESP_LOGI(TAG, "cancelled by touch");
        break;
    }
    case CONV_SPEAKING:
        interrupt("touch", false);
        break;
    }
}

static void on_playback_done(void)
{
    bool follow = app_state_conv() == CONV_SPEAKING && app_state_follow_up_ms() > 0 &&
                  !app_state_muted() && app_state_link() == LINK_READY;
    protocol_send_playback_done(follow, app_state_turn());
    if (follow) {
        enter_listening(ORIGIN_FOLLOW_UP);
    }
}

static void on_gateway_state(const conv_ev_t *ev)
{
    uint32_t cur = app_state_turn();
    if (ev->flag && (int32_t)(ev->turn - cur) < 0) {
        ESP_LOGI(TAG, "stale state %s (turn %u < %u) ignored", app_state_conv_name(ev->state),
                 (unsigned)ev->turn, (unsigned)cur);
        return;
    }
    if (ev->state == CONV_LISTENING) {
        // Already listening (after a wake, interrupt or follow-up): this is the
        // gateway's confirmation; the local windows keep running unchanged.
        if (app_state_conv() != CONV_LISTENING) {
            enter_listening(ORIGIN_GATEWAY);
        }
    } else {
        app_state_set_conv(ev->state);
    }
}

static void tick(void)
{
    if (app_state_conv() != CONV_LISTENING) {
        return;
    }
    const uint32_t now = now_ms();
    const uint32_t listened = now - s_listen_since;
    if (listened >= CONFIG_CHAT_NODE_MAX_LISTEN_MS) {
        end_listening("max_length");
        return;
    }
    if (!front_end_ready()) {
        return;     // no VAD: only the length limit applies
    }
    // No-speech window: follow_up_ms after a reply, NO_SPEECH_MS otherwise.
    const uint32_t no_speech_ms = (s_origin == ORIGIN_FOLLOW_UP) ? app_state_follow_up_ms()
                                                                 : CONFIG_CHAT_NODE_NO_SPEECH_MS;
    const uint32_t last = front_end_last_speech_ms();
    const bool spoke = last != 0 && (int32_t)(last - s_listen_since) >= 0;
    if (!spoke) {
        if (listened >= no_speech_ms) {
            end_listening("no_speech");
        }
    } else if (now - last >= CONFIG_CHAT_NODE_END_SILENCE_FALLBACK_MS) {
        // The gateway should have ended the turn on its own VAD long ago.
        end_listening("silence");
    }
}

static void conv_task(void *arg)
{
    conv_ev_t ev;
    for (;;) {
        if (xQueueReceive(s_q, &ev, pdMS_TO_TICKS(TICK_MS)) == pdTRUE) {
            switch (ev.type) {
            case EV_WAKE_WORD:     on_wake_word(); break;
            case EV_TAP:           on_tap(); break;
            case EV_PLAYBACK_DONE: on_playback_done(); break;
            case EV_GW_STATE:      on_gateway_state(&ev); break;
            case EV_MUTE:
                front_end_set_wake_enabled(!ev.flag);
                if (ev.flag && app_state_conv() == CONV_LISTENING) {
                    end_listening("muted");
                }
                break;
            }
        }
        tick();
    }
}

esp_err_t conversation_init(void)
{
    s_q = xQueueCreate(16, sizeof(conv_ev_t));
    if (!s_q) {
        return ESP_ERR_NO_MEM;
    }
    front_end_set_wake_enabled(!app_state_muted());
    if (xTaskCreatePinnedToCore(conv_task, "conv", 4096, NULL, 9, NULL, 0) != pdPASS) {
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}
