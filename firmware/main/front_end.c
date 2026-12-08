// esp-sr 2.x AFE wrapper. API as in esp-sr's include/esp32s3/esp_afe_config.h,
// esp_afe_sr_iface.h and esp_afe_sr_models.h (v2.6.2), following the
// "AFE API Usage" section of esp-sr's docs/en/audio_front_end/README.rst.
// NOT compiled or run yet.
#include <math.h>
#include <string.h>
#include <stdlib.h>
#include <stdatomic.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_afe_config.h"
#include "esp_afe_sr_iface.h"
#include "esp_afe_sr_models.h"
#include "esp_wn_models.h"
#include "esp_nsn_models.h"
#include "esp_vadn_models.h"
#include "model_path.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
#include "sdkconfig.h"
#include "audio_common.h"
#include "audio_in.h"
#include "pcm_capture.h"
#include "front_end.h"

static const char *TAG = "front_end";

static const esp_afe_sr_iface_t *s_afe;
static esp_afe_sr_data_t *s_data;
static front_end_wake_cb_t s_wake_cb;
static srmodel_list_t *s_models;
static char *s_wake_model;
static char *s_wake_word;

static int s_feed_chunk, s_fetch_chunk, s_feed_ch;
static int16_t *s_feed_buf;         // interleaved mic, ref
static int s_feed_fill;             // samples per channel in s_feed_buf

static atomic_bool s_ready;
static atomic_bool s_wake_want = true;
static atomic_bool s_thresh_dirty;
static _Atomic int32_t s_thresh_e4;     // threshold x 10000; <= 0: model default
static atomic_bool s_speech;
static _Atomic uint32_t s_last_speech_ms;
static _Atomic uint32_t s_rms, s_peak, s_wakes, s_fetch_err;
static atomic_int s_wake_ch;
static _Atomic uint32_t s_rb_free_e2;    // ringbuff_free_pct x 100
static pcm_capture_t s_cap;

static inline uint32_t now_ms(void) { return (uint32_t)(esp_timer_get_time() / 1000); }

bool front_end_ready(void) { return atomic_load(&s_ready); }
void front_end_set_wake_enabled(bool on) { atomic_store(&s_wake_want, on); }
bool front_end_wake_enabled(void) { return atomic_load(&s_wake_want) && atomic_load(&s_ready); }
const char *front_end_wake_word(void) { return atomic_load(&s_ready) ? s_wake_word : NULL; }
const char *front_end_wake_model(void) { return atomic_load(&s_ready) ? s_wake_model : NULL; }
bool front_end_speech(void) { return atomic_load(&s_speech); }
uint32_t front_end_last_speech_ms(void) { return atomic_load(&s_last_speech_ms); }

void front_end_set_wake_threshold(float t)
{
    atomic_store(&s_thresh_e4, (int32_t)(t * 10000.0f));
    atomic_store(&s_thresh_dirty, true);
}

void front_end_level(uint32_t *rms, uint32_t *peak)
{
    *rms = atomic_load(&s_rms);
    *peak = atomic_load(&s_peak);
}

void front_end_stats(front_end_stats_t *out)
{
    out->wake_detections = atomic_load(&s_wakes);
    out->fetch_errors = atomic_load(&s_fetch_err);
    out->ringbuf_free_pct = (float)atomic_load(&s_rb_free_e2) / 100.0f;
    out->feed_chunk = s_feed_chunk;
    out->last_wake_channel = atomic_load(&s_wake_ch);
    out->fetch_chunk = s_fetch_chunk;
}

bool front_end_capture_start(int16_t *buf, size_t n) { return pcm_capture_start(&s_cap, buf, NULL, n); }
bool front_end_capture_wait(TickType_t timeout) { return pcm_capture_wait(&s_cap, timeout); }

void front_end_feed(const int16_t *mic0, const int16_t *mic1, const int16_t *ref, size_t n)
{
    if (!atomic_load(&s_ready)) {
        return;
    }
    // Re-block the 20 ms (320-sample) blocks into the AFE's chunk size and
    // interleave in the input-format order: "MMR" (MK1, MK2, reference) or
    // "MR" (MK1, reference).
    for (size_t i = 0; i < n; i++) {
        int16_t *f = &s_feed_buf[s_feed_fill * s_feed_ch];
        f[0] = mic0[i];
        if (s_feed_ch == 3) {
            f[1] = mic1 ? mic1[i] : mic0[i];
            f[2] = ref[i];
        } else {
            f[1] = ref[i];
        }
        if (++s_feed_fill == s_feed_chunk) {
            s_afe->feed(s_data, s_feed_buf);    // runs the AEC in this (audio_in) task
            s_feed_fill = 0;
        }
    }
}

static void fetch_task(void *arg)
{
    static int16_t frame[AUDIO_UPLINK_FRAME];
    int frame_fill = 0;
    bool wake_on = false;
    bool first = true;

    ESP_ERROR_CHECK(esp_task_wdt_add(NULL));
    for (;;) {
        esp_task_wdt_reset();

        bool want = atomic_load(&s_wake_want) && s_wake_model != NULL;
        if (want != wake_on || first) {
            first = false;
            wake_on = want;
            if (s_wake_model) {
                if (wake_on) s_afe->enable_wakenet(s_data);
                else s_afe->disable_wakenet(s_data);
            }
            ESP_LOGI(TAG, "wake word %s", wake_on ? "on" : "off");
        }
        if (atomic_exchange(&s_thresh_dirty, false)) {
            int32_t t = atomic_load(&s_thresh_e4);
            if (!s_wake_model) {
                // no WakeNet loaded
            } else if (t <= 0) {
                s_afe->reset_wakenet_threshold(s_data, 1);
            } else {
                s_afe->set_wakenet_threshold(s_data, 1, (float)t / 10000.0f);
            }
        }

        afe_fetch_result_t *res = s_afe->fetch_with_delay(s_data, pdMS_TO_TICKS(500));
        if (!res || res->ret_value == ESP_FAIL || !res->data) {
            atomic_fetch_add(&s_fetch_err, 1);
            continue;
        }
        atomic_store(&s_rb_free_e2, (uint32_t)(res->ringbuff_free_pct * 100.0f));

        bool speech = res->vad_state == VAD_SPEECH;
        atomic_store(&s_speech, speech);
        if (speech) {
            atomic_store(&s_last_speech_ms, now_ms());
        }
        if (res->wakeup_state == WAKENET_DETECTED && wake_on) {
            atomic_fetch_add(&s_wakes, 1);
            atomic_store(&s_wake_ch, res->trigger_channel_id);
            ESP_LOGI(TAG, "wake word \"%s\" (model %d, word %d, channel %d)", s_wake_word ? s_wake_word : "?",
                     res->wakenet_model_index, res->wake_word_index, res->trigger_channel_id);
            if (s_wake_cb) s_wake_cb();
        }

        const int n = res->data_size / (int)sizeof(int16_t);
        uint32_t peak = 0;
        uint64_t sumsq = 0;
        for (int i = 0; i < n; i++) {
            int32_t s = res->data[i];
            uint32_t mag = (uint32_t)(s < 0 ? -s : s);
            if (mag > peak) peak = mag;
            sumsq += (uint64_t)((int64_t)s * s);
        }
        if (n > 0) {
            atomic_store(&s_peak, peak);
            atomic_store(&s_rms, (uint32_t)sqrtf((float)(sumsq / (uint64_t)n)));
        }
        pcm_capture_feed(&s_cap, res->data, NULL, (size_t)n);

        // Uplink in 20 ms frames, as the protocol has always sent.
        for (int i = 0; i < n; i++) {
            frame[frame_fill++] = res->data[i];
            if (frame_fill == AUDIO_UPLINK_FRAME) {
                audio_in_send_uplink(frame, AUDIO_UPLINK_FRAME);
                frame_fill = 0;
            }
        }
    }
}

static char *pick_wakenet(void)
{
    const char *want = CONFIG_CHAT_NODE_WAKENET_MODEL;
    for (int i = 0; i < s_models->num; i++) {
        if (strcmp(s_models->model_name[i], want) == 0) {
            return s_models->model_name[i];
        }
    }
    char *any = esp_srmodel_filter(s_models, ESP_WN_PREFIX, NULL);
    if (any) {
        ESP_LOGW(TAG, "wake word model %s not in the model partition; using %s", want, any);
    }
    return any;
}

esp_err_t front_end_init(front_end_wake_cb_t cb)
{
    s_wake_cb = cb;
    if (!pcm_capture_init(&s_cap)) {
        return ESP_ERR_NO_MEM;
    }
    s_models = esp_srmodel_init("model");
    if (!s_models || s_models->num == 0) {
        ESP_LOGE(TAG, "no esp-sr models: is the \"model\" partition flashed (idf.py flash)?");
        return ESP_ERR_NOT_FOUND;
    }
    for (int i = 0; i < s_models->num; i++) {
        ESP_LOGI(TAG, "model in flash: %s", s_models->model_name[i]);
    }

#if CONFIG_CHAT_NODE_AFE_TYPE_FD
    // Full-duplex type: linear AEC plus non-linear echo suppression, meant for
    // talking over playback (esp-sr >= 2.4.3). Its pipeline includes WakeNet.
    const afe_type_t type = AFE_TYPE_FD;
#else
    const afe_type_t type = AFE_TYPE_SR;    // linear AEC only
#endif
#if CONFIG_CHAT_NODE_AFE_HIGH_PERF
    const afe_mode_t mode = AFE_MODE_HIGH_PERF;
#else
    const afe_mode_t mode = AFE_MODE_LOW_COST;
#endif
#if AUDIO_MIC_COUNT == 2
    // MK1, MK2, playback reference. esp-sr's documented 2-mic pipeline:
    // AEC (per mic) -> SE (BSS, blind source separation) -> VAD -> WakeNet on
    // both separated channels.
    static const char *const FORMAT = "MMR";
#else
    static const char *const FORMAT = "MR";
#endif
    afe_config_t *cfg = afe_config_init(FORMAT, s_models, type, mode);
    if (!cfg) {
        return ESP_FAIL;
    }
    // Wake word: the model chosen in menuconfig (chat-node -> Wake word). The
    // name is copied so it stays valid whatever afe_config_free() frees.
    char *wn = pick_wakenet();
    if (wn) {
        s_wake_model = wn;
        s_wake_word = esp_srmodel_get_wake_words(s_models, wn);
    }
    cfg->wakenet_init = wn != NULL;
    cfg->wakenet_model_name = wn ? strdup(wn) : NULL;
    cfg->wakenet_model_name_2 = NULL;
    // WakeNet runs on every channel the front end outputs to it: two after
    // BSS, one otherwise.
    cfg->wakenet_mode = (AUDIO_MIC_COUNT == 2) ? DET_MODE_2CH_95 : DET_MODE_95;

    cfg->aec_init = true;
    cfg->se_init = AUDIO_MIC_COUNT == 2;    // BSS needs two mics
    cfg->vad_init = true;
    cfg->vad_min_speech_ms = 128;
    cfg->vad_min_noise_ms = 600;
#if CONFIG_CHAT_NODE_AFE_NS && AUDIO_MIC_COUNT == 1
    // With two mics esp-sr's afe_config_check() gives BSS priority over NS
    // (esp_afe_config.h), so NS is only asked for in the one-mic build.
    // Espressif's published single-mic SR/FD pipelines have no NS stage, only
    // the VC type does; afe_config_check() may drop this again. The pipeline
    // printed below shows what actually runs.
    cfg->ns_init = true;
    if (!cfg->ns_model_name) {
        char *ns = esp_srmodel_filter(s_models, ESP_NSNET_PREFIX, NULL);
        cfg->ns_model_name = ns ? strdup(ns) : NULL;
        cfg->afe_ns_mode = ns ? AFE_NS_MODE_NET : AFE_NS_MODE_WEBRTC;
    }
#else
    cfg->ns_init = false;
#endif
    cfg->agc_init = false;          // the gateway's speech model prefers unprocessed levels
    // The SE (BSS) task esp-sr creates itself (2 mics only): on core 0, so the
    // two-mic load is split between the cores (feed on core 1 in audio_in,
    // fetch on core 1 in "afe", BSS on core 0).
    cfg->afe_perferred_core = CONFIG_CHAT_NODE_AFE_SE_CORE;
    cfg->afe_perferred_priority = 16;
    cfg->memory_alloc_mode = AFE_MEMORY_ALLOC_MORE_PSRAM;
    cfg->afe_linear_gain = 1.0f;
    cfg = afe_config_check(cfg);
    afe_config_print(cfg);

    s_afe = esp_afe_handle_from_config(cfg);
    s_data = s_afe ? s_afe->create_from_config(cfg) : NULL;
    afe_config_free(cfg);
    if (!s_data) {
        ESP_LOGE(TAG, "AFE create failed");
        return ESP_FAIL;
    }
    s_afe->print_pipeline(s_data);

    s_feed_chunk = s_afe->get_feed_chunksize(s_data);
    s_fetch_chunk = s_afe->get_fetch_chunksize(s_data);
    s_feed_ch = s_afe->get_feed_channel_num(s_data);
    if (s_feed_ch != AUDIO_MIC_COUNT + 1 || s_afe->get_samp_rate(s_data) != AUDIO_UPLINK_RATE) {
        ESP_LOGE(TAG, "unexpected AFE format: %d channels, %d Hz", s_feed_ch, s_afe->get_samp_rate(s_data));
        return ESP_ERR_INVALID_STATE;
    }
    s_feed_buf = heap_caps_malloc((size_t)s_feed_chunk * (size_t)s_feed_ch * sizeof(int16_t),
                                  MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    if (!s_feed_buf) {
        return ESP_ERR_NO_MEM;
    }
    ESP_LOGI(TAG, "AFE ready (%s): feed %d x %d ch, fetch %d samples, wake word %s (%s)", FORMAT, s_feed_chunk, s_feed_ch,
             s_fetch_chunk, s_wake_word ? s_wake_word : "none", s_wake_model ? s_wake_model : "-");

    atomic_store(&s_ready, true);
    if (xTaskCreatePinnedToCore(fetch_task, "afe", 6144, NULL, 17, NULL, 1) != pdPASS) {
        atomic_store(&s_ready, false);
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}
