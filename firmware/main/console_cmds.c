#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_console.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_app_desc.h"
#include "app.h"
#include "app_state.h"
#include "audio_common.h"
#include "audio_in.h"
#include "audio_out.h"
#include "aec_ref.h"
#include "conversation.h"
#include "front_end.h"
#include "touch.h"
#include "led.h"
#include "net.h"
#include "protocol.h"
#include "storage.h"
#include "ws_client.h"
#include "console_cmds.h"

static const char *TAG = "console";

static bool parse_on_off(const char *s, bool *out)
{
    if (strcmp(s, "on") == 0 || strcmp(s, "1") == 0) { *out = true; return true; }
    if (strcmp(s, "off") == 0 || strcmp(s, "0") == 0) { *out = false; return true; }
    return false;
}

static bool token_ok(const char *t)
{
    if (!*t) return false;
    for (; *t; t++) {
        if (!isgraph((unsigned char)*t)) return false;   // no spaces, CR or LF (header injection)
    }
    return true;
}

// ---- provisioning ----------------------------------------------------------

static int cmd_wifi(int argc, char **argv)
{
    if (argc == 4 && strcmp(argv[1], "set") == 0) {
        esp_err_t err = storage_set_wifi(argv[2], argv[3]);
        if (err != ESP_OK) {
            printf("error: %s (SSID 1-32 chars, password up to 64)\n", esp_err_to_name(err));
            return 1;
        }
        printf("Wi-Fi credentials saved; connecting.\n");
        net_wifi_start();
        return 0;
    }
    if (argc == 3 && strcmp(argv[1], "set") == 0) {
        printf("for an open network use: wifi set \"%s\" \"\"\n", argv[2]);
        return 1;
    }
    printf("usage: wifi set <ssid> <password>   (quote values with spaces)\n");
    return 1;
}

static int read_pem_from_console(void)
{
    const size_t cap = STORAGE_CERT_MAX;
    char *pem = calloc(1, cap);
    char line[160];
    size_t len = 0;
    bool seen_begin = false;
    if (!pem) {
        printf("out of memory\n");
        return 1;
    }
    printf("Paste the PEM certificate (gateway cert or its CA), then an empty line:\n");
    while (fgets(line, sizeof(line), stdin)) {
        size_t l = strcspn(line, "\r\n");
        line[l] = '\0';
        if (l == 0) {
            if (seen_begin) break;
            continue;
        }
        if (strstr(line, "-----BEGIN")) seen_begin = true;
        if (len + l + 2 >= cap) {
            printf("certificate too large (max %u bytes)\n", (unsigned)cap);
            free(pem);
            return 1;
        }
        memcpy(pem + len, line, l);
        len += l;
        pem[len++] = '\n';
    }
    pem[len] = '\0';
    if (!strstr(pem, "-----BEGIN CERTIFICATE-----") || !strstr(pem, "-----END CERTIFICATE-----")) {
        printf("that does not look like a PEM certificate; nothing saved\n");
        free(pem);
        return 1;
    }
    esp_err_t err = storage_set_cert(pem);
    free(pem);
    if (err != ESP_OK) {
        printf("save failed: %s\n", esp_err_to_name(err));
        return 1;
    }
    printf("certificate saved (%u bytes); reconnecting.\n", (unsigned)len);
    ws_client_reconfigure();
    return 0;
}

static int cmd_gateway(int argc, char **argv)
{
    if (argc == 4 && strcmp(argv[1], "set") == 0) {
        const char *url = argv[2], *token = argv[3];
        if (strncmp(url, "wss://", 6) != 0 && strncmp(url, "ws://", 5) != 0) {
            printf("URL must start with wss:// (or ws:// with `gateway insecure on`)\n");
            return 1;
        }
        if (!token_ok(token)) {
            printf("token must be printable with no spaces\n");
            return 1;
        }
        if (storage_set_gateway(url, token) != ESP_OK) {
            printf("save failed (URL < %d chars, token < %d chars)\n", STORAGE_URL_MAX, STORAGE_TOKEN_MAX);
            return 1;
        }
        printf("gateway saved; reconnecting.\n");
        if (strncmp(url, "ws://", 5) == 0) {
            printf("note: ws:// is refused unless `gateway insecure on` is set.\n");
        }
        ws_client_reconfigure();
        return 0;
    }
    if (argc >= 2 && strcmp(argv[1], "cert") == 0) {
        if (argc == 3 && strcmp(argv[2], "clear") == 0) {
            storage_set_cert(NULL);
            printf("certificate removed; reconnecting.\n");
            ws_client_reconfigure();
            return 0;
        }
        return read_pem_from_console();
    }
    bool on;
    if (argc == 3 && strcmp(argv[1], "insecure") == 0 && parse_on_off(argv[2], &on)) {
        storage_set_insecure(on);
        printf("ws:// is now %s.\n", on ? "ALLOWED (development only)" : "refused");
        ws_client_reconfigure();
        return 0;
    }
    printf("usage:\n  gateway set <wss://host:port/path> <token>\n  gateway cert        (paste PEM)\n"
           "  gateway cert clear\n  gateway insecure on|off\n");
    return 1;
}

static int cmd_status(int argc, char **argv)
{
    wifi_creds_t wifi;
    gateway_cfg_t gw;
    char ip[20];
    bool have_wifi = storage_get_wifi(&wifi);
    bool have_gw = storage_get_gateway(&gw);
    net_ip_str(ip, sizeof(ip));

    printf("firmware      %s\n", esp_app_get_description()->version);
    printf("device id     %s\n", storage_device_id());
    printf("uptime        %u s, last reset: %s\n", (unsigned)(esp_timer_get_time() / 1000000), protocol_reset_reason());
    printf("link          %s\n", app_state_link_name(app_state_link()));
    printf("conversation  %s%s\n", app_state_conv_name(app_state_conv()), app_state_fault() ? " (fault)" : "");
    printf("mic           %s, gain shift %u, dropped frames %u\n", app_state_muted() ? "MUTED" : "live",
           audio_in_gain_shift(), (unsigned)audio_in_dropped_frames());
    printf("speaker       volume %u%s, ceiling %d dBFS, amp %s\n", audio_out_volume(),
           audio_out_speaker_muted() ? " (muted by gateway)" : "", audio_out_ceiling_db(),
           audio_out_amp_on() ? "on" : "off");
    printf("playback      jitter %u ms, buffered %u ms, underruns %u, overflow %u B\n",
           (unsigned)audio_out_jitter_ms(), (unsigned)audio_out_buffered_ms(),
           (unsigned)audio_out_underruns(), (unsigned)audio_out_overflow_bytes());
    printf("audio         playback %u Hz, uplink %u Hz, barge-in (full duplex) %s, follow-up %u ms, turn %u\n",
           (unsigned)app_state_sample_rate(), (unsigned)AUDIO_UPLINK_RATE,
           app_state_full_duplex() ? "on" : "off", (unsigned)app_state_follow_up_ms(), (unsigned)app_state_turn());
    if (front_end_ready()) {
        front_end_stats_t fs;
        aec_ref_stats_t rs;
        front_end_stats(&fs);
        aec_ref_stats(&rs);
        printf("front end     %d mic(s) + reference, last wake on AFE channel %d\n", AUDIO_MIC_COUNT,
               fs.last_wake_channel);
        printf("front end     wake word %s (%s) %s, detections %u, fetch errors %u, ringbuf free %.0f%%\n",
               front_end_wake_word() ? front_end_wake_word() : "none",
               front_end_wake_model() ? front_end_wake_model() : "-",
               front_end_wake_enabled() ? "on" : "off (muted)", (unsigned)fs.wake_detections,
               (unsigned)fs.fetch_errors, (double)(fs.ringbuf_free_pct * 100.0f));
        printf("aec reference %s, offset %ld samples, trim %ld us, re-locks %u, gaps %u, tx breaks %u\n",
               rs.locked ? "locked" : "NOT locked", (long)rs.offset, (long)aec_ref_trim_us(),
               (unsigned)rs.relocks, (unsigned)rs.gaps, (unsigned)rs.generation);
    } else {
        printf("front end     NOT running: no wake word, no AEC (is the model partition flashed?)\n");
    }
    for (int p = 0; p < TOUCH_PAD_COUNT; p++) {
        touch_reading_t tr;
        touch_get_reading((touch_pad_id_t)p, &tr);
        uint32_t pm = touch_threshold_permille((touch_pad_id_t)p);
        printf("touch %-7s %s, reading %u, baseline %u, threshold %u (+%u.%u%%), noise %u.%u%%\n",
               touch_pad_name((touch_pad_id_t)p), tr.touched ? "TOUCHED" : "released", (unsigned)tr.filtered,
               (unsigned)tr.baseline, (unsigned)tr.threshold, (unsigned)(pm / 10), (unsigned)(pm % 10),
               (unsigned)(tr.noise_pm / 10), (unsigned)(tr.noise_pm % 10));
    }
    uint32_t led_ma, led_cap;
    led_current(&led_ma, &led_cap);
    printf("led ring      brightness %u, about %u mA (cap %u mA now)\n", led_brightness(),
           (unsigned)led_ma, (unsigned)led_cap);
    printf("wifi          %s, ip %s, rssi %d\n", have_wifi ? wifi.ssid : "(not set)", ip, net_wifi_rssi());
    printf("gateway       %s, token %s, cert %s, ws:// %s, socket %s\n",
           have_gw ? gw.url : "(not set)", have_gw && gw.token[0] ? "set" : "not set",
           storage_has_cert() ? "pinned" : "none", have_gw && gw.allow_insecure ? "allowed" : "refused",
           ws_client_connected() ? "open" : "closed");
    printf("heap          internal %u B free, psram %u B free\n",
           (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
           (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
    return 0;
}

static int cmd_factory_reset(int argc, char **argv)
{
    if (argc != 2 || strcmp(argv[1], "yes") != 0) {
        printf("erases Wi-Fi, gateway, token, certificate and settings. Run `factory-reset yes`.\n");
        return 1;
    }
    app_factory_reset();
    return 0;
}

static int cmd_volume(int argc, char **argv)
{
    if (argc == 2) {
        int v = atoi(argv[1]);
        if (v < 0 || v > 100) {
            printf("volume is 0-100\n");
            return 1;
        }
        app_set_volume(v, "console", true);
    }
    printf("volume %u\n", audio_out_volume());
    return 0;
}

static int cmd_mute(int argc, char **argv)
{
    bool on;
    if (argc == 2 && parse_on_off(argv[1], &on)) {
        app_set_mic_muted(on, "console");
    }
    printf("mic %s\n", app_state_muted() ? "MUTED" : "live");
    return 0;
}

static int cmd_duplex(int argc, char **argv)
{
    bool on;
    if (argc == 2 && parse_on_off(argv[1], &on)) {
        app_state_set_full_duplex(on);
    }
    printf("open-mic barge-in (full duplex) %s (not persisted; the gateway can also set it)\n",
           app_state_full_duplex() ? "on" : "off");
    return 0;
}

static int cmd_tap(int argc, char **argv)
{
    printf("simulated tap\n");
    conversation_tap();
    return 0;
}

// ---- touch pad bring-up ----------------------------------------------------

static bool parse_pad(const char *s, touch_pad_id_t *out)
{
    if (strcmp(s, "centre") == 0 || strcmp(s, "c") == 0) { *out = TOUCH_PAD_CENTRE; return true; }
    if (strcmp(s, "vol-") == 0 || strcmp(s, "down") == 0) { *out = TOUCH_PAD_VOL_DOWN; return true; }
    if (strcmp(s, "vol+") == 0 || strcmp(s, "up") == 0) { *out = TOUCH_PAD_VOL_UP; return true; }
    return false;
}

static const char *const TOUCH_KEYS[TOUCH_PAD_COUNT] = {
    STORAGE_KEY_TOUCH_THRESH_CENTRE, STORAGE_KEY_TOUCH_THRESH_VOL_DOWN, STORAGE_KEY_TOUCH_THRESH_VOL_UP,
};

static int cmd_touch(int argc, char **argv)
{
    touch_pad_id_t pad;
    if (argc >= 4 && strcmp(argv[1], "thresh") == 0) {
        if (!parse_pad(argv[2], &pad)) {
            printf("pad: centre | vol- | vol+\n");
            return 1;
        }
        if (strcmp(argv[3], "default") == 0) {
            storage_erase_tuning(TOUCH_KEYS[pad]);
            touch_set_threshold_permille(pad, pad == TOUCH_PAD_CENTRE ? CONFIG_CHAT_NODE_TOUCH_THRESHOLD_PERMILLE
                                                                      : CONFIG_CHAT_NODE_TOUCH_VOL_THRESHOLD_PERMILLE);
        } else {
            int pm = atoi(argv[3]);
            if (pm < 2 || pm > 500) {
                printf("threshold is in per mille of the baseline, 2-500\n");
                return 1;
            }
            touch_set_threshold_permille(pad, (uint32_t)pm);
            if (argc == 5 && strcmp(argv[4], "save") == 0) {
                storage_set_tuning(TOUCH_KEYS[pad], pm);
                printf("saved\n");
            }
        }
        printf("%s threshold +%u per mille of baseline\n", touch_pad_name(pad), (unsigned)touch_threshold_permille(pad));
        return 0;
    }
    if (argc == 2 && strcmp(argv[1], "rebaseline") == 0) {
        touch_rebaseline();
        printf("baselines will be taken from the next readings: don't touch the lid\n");
        return 0;
    }
    int secs = 10;
    bool one = false;
    if (argc >= 2 && parse_pad(argv[1], &pad)) {
        one = true;
        if (argc == 3) secs = atoi(argv[2]);
    } else if (argc == 2) {
        secs = atoi(argv[1]);
    }
    if (secs < 1 || secs > 120) secs = 10;
    if (one) {
        printf("%s readings for %d s, 10 per second: raw, hw-smoothed, filtered, baseline, on/off\n"
               "thresholds, change from baseline (per mille), 1 s noise p-p (per mille)\n", touch_pad_name(pad), secs);
    } else {
        printf("all pads for %d s, 10 per second: change from baseline / 1 s noise p-p, per mille;\n"
               "* = touched. `touch <centre|vol-|vol+> [s]` for one pad in detail.\n", secs);
    }
    for (int i = 0; i < secs * 10; i++) {
        if (one) {
            touch_reading_t r;
            touch_get_reading(pad, &r);
            int32_t d_pm = r.baseline ? (int32_t)(((int64_t)r.filtered - (int64_t)r.baseline) * 1000 / (int64_t)r.baseline) : 0;
            printf("raw %7u smooth %7u filt %7u base %7u on %7u off %7u  d %+5ld  noise %3u  %s\n",
                   (unsigned)r.raw, (unsigned)r.smooth, (unsigned)r.filtered, (unsigned)r.baseline,
                   (unsigned)r.threshold, (unsigned)r.release, (long)d_pm, (unsigned)r.noise_pm,
                   r.touched ? "TOUCHED" : "");
        } else {
            for (int p = 0; p < TOUCH_PAD_COUNT; p++) {
                touch_reading_t r;
                touch_get_reading((touch_pad_id_t)p, &r);
                int32_t d_pm = r.baseline ? (int32_t)(((int64_t)r.filtered - (int64_t)r.baseline) * 1000 / (int64_t)r.baseline) : 0;
                printf("%-6s %+5ld/%3u %c   ", touch_pad_name((touch_pad_id_t)p), (long)d_pm,
                       (unsigned)r.noise_pm, r.touched ? '*' : ' ');
            }
            printf("\n");
        }
        vTaskDelay(pdMS_TO_TICKS(100));
    }
    return 0;
}

// ---- wake word ---------------------------------------------------------------

static int cmd_wake(int argc, char **argv)
{
    if (!front_end_ready()) {
        printf("audio front end not running: no wake word\n");
        return 1;
    }
    if (argc == 3 && strcmp(argv[1], "threshold") == 0) {
        if (strcmp(argv[2], "default") == 0) {
            front_end_set_wake_threshold(0);
            printf("threshold back to the model's default\n");
        } else {
            float t = strtof(argv[2], NULL);
            if (t < 0.4f || t > 0.9999f) {
                printf("threshold 0.4-0.9999 (higher = fewer false wakes, more misses)\n");
                return 1;
            }
            front_end_set_wake_threshold(t);
            printf("threshold %.4f (not saved)\n", (double)t);
        }
        return 0;
    }
    front_end_stats_t fs;
    front_end_stats(&fs);
    printf("wake word \"%s\" (%s), %s, %u detections since boot\n",
           front_end_wake_word() ? front_end_wake_word() : "none",
           front_end_wake_model() ? front_end_wake_model() : "-",
           front_end_wake_enabled() ? "listening for it" : "off (mic muted)", (unsigned)fs.wake_detections);
    return 0;
}

// ---- echo canceller reference: delay trim and calibration -------------------

static uint32_t xorshift(uint32_t *s)
{
    uint32_t x = *s;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    return *s = x;
}

static double pcm_rms_db(const int16_t *x, size_t n)
{
    double acc = 0;
    for (size_t i = 0; i < n; i++) acc += (double)x[i] * (double)x[i];
    double r = sqrt(acc / (double)(n ? n : 1));
    return r > 0 ? 20.0 * log10(r / 32768.0) : -96.0;
}

// Plays a 1.5 s white-noise burst, records the raw mic, the aligned reference
// and the AFE output, and reports (1) the lag between mic and reference by
// cross-correlation and (2) how far the AFE brought the echo down.
static int aec_cal(void)
{
    if (app_state_conv() != CONV_IDLE) {
        printf("run this while idle (no conversation in progress)\n");
        return 1;
    }
    const uint32_t rate = app_state_sample_rate();
    const size_t n = AUDIO_UPLINK_RATE * 2;                 // 2 s at 16 kHz
    const size_t noise_from = AUDIO_UPLINK_RATE / 5;        // burst starts ~200 ms in
    int16_t *mic = heap_caps_malloc(n * sizeof(int16_t), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    int16_t *ref = heap_caps_malloc(n * sizeof(int16_t), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    int16_t *out = heap_caps_malloc(n * sizeof(int16_t), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    int16_t *buf = heap_caps_malloc(AUDIO_MAX_FRAME_SAMPLES * sizeof(int16_t), MALLOC_CAP_8BIT);
    int ret = 1;
    if (!mic || !ref || !out || !buf) {
        printf("out of memory\n");
        goto done;
    }
    printf("playing 1.5 s of white noise at volume %u: keep the room quiet\n", audio_out_volume());
    bool have_out = front_end_ready() && front_end_capture_start(out, n);
    if (!audio_in_capture_start(mic, ref, n)) {
        printf("capture busy\n");
        goto done;
    }
    vTaskDelay(pdMS_TO_TICKS(200));
    uint32_t seed = 0x2545F491u;
    const uint32_t fs = audio_frame_samples(rate);
    audio_out_start();
    for (uint32_t pos = 0; pos < rate * 3u / 2u; pos += fs) {
        for (uint32_t i = 0; i < fs; i++) {
            buf[i] = (int16_t)((int32_t)(xorshift(&seed) & 0x3FFF) - 0x2000);    // about -15 dBFS rms
        }
        audio_out_write(buf, fs * sizeof(int16_t), portMAX_DELAY);
    }
    audio_out_end();
    if (!audio_in_capture_wait(pdMS_TO_TICKS(4000))) {
        printf("capture timed out\n");
        goto done;
    }
    if (have_out && !front_end_capture_wait(pdMS_TO_TICKS(1000))) {
        have_out = false;
    }

    // Cross-correlation over +-30 ms on the second half of the burst.
    const int max_lag = AUDIO_UPLINK_RATE * 30 / 1000;
    const size_t c0 = noise_from + AUDIO_UPLINK_RATE / 2, c1 = c0 + AUDIO_UPLINK_RATE / 2;
    double best = -1, e_mic = 0, e_ref = 0;
    int best_lag = 0;
    for (size_t i = c0; i < c1; i++) {
        e_mic += (double)mic[i] * mic[i];
        e_ref += (double)ref[i] * ref[i];
    }
    if (e_ref <= 0) {
        printf("the reference was silent: is audio_out running and aec_ref locked? (`aec`)\n");
        goto done;
    }
    for (int lag = -max_lag; lag <= max_lag; lag++) {
        double acc = 0;
        for (size_t i = c0; i < c1; i++) {
            acc += (double)mic[i] * (double)ref[(size_t)((int)i - lag)];
        }
        double c = fabs(acc);
        if (c > best) { best = c; best_lag = lag; }
    }
    const double corr = best / sqrt(e_mic * e_ref);
    const int32_t lag_us = best_lag * 1000000 / AUDIO_UPLINK_RATE;
    printf("mic level during the burst %.1f dBFS, reference %.1f dBFS\n",
           pcm_rms_db(mic + c0, c1 - c0), pcm_rms_db(ref + c0, c1 - c0));
    printf("echo arrives %ld us (%d samples) after the aligned reference, correlation %.2f\n",
           (long)lag_us, best_lag, corr);
    if (corr < 0.2) {
        printf("weak correlation: raise the volume, check the speaker and the mic, and run again\n");
    } else {
        // Aim for the reference leading the echo by ~0.5 ms: the AEC's filter
        // is causal, so a reference that arrives late cannot be cancelled.
        int32_t suggest = aec_ref_trim_us() + lag_us - 500;
        printf("current trim %ld us; suggested: `aec delay %ld save`\n", (long)aec_ref_trim_us(), (long)suggest);
        if (best_lag < 0) {
            printf("NOTE: the reference currently arrives AFTER the echo; the AEC cannot cancel that\n");
        }
    }
    if (have_out) {
        double in_db = pcm_rms_db(mic + c0, c1 - c0), out_db = pcm_rms_db(out + c0, c1 - c0);
        printf("AFE output %.1f dBFS: echo reduced by about %.1f dB over the last 0.5 s of the burst\n",
               out_db, in_db - out_db);
    }
    ret = 0;
done:
    free(mic);
    free(ref);
    free(out);
    free(buf);
    return ret;
}

static int cmd_aec(int argc, char **argv)
{
    if (argc == 2 && strcmp(argv[1], "cal") == 0) {
        return aec_cal();
    }
    if (argc >= 3 && strcmp(argv[1], "delay") == 0) {
        if (strcmp(argv[2], "default") == 0) {
            storage_erase_tuning(STORAGE_KEY_AEC_DELAY);
            aec_ref_set_trim_us(CONFIG_CHAT_NODE_AEC_REF_DELAY_US);
        } else {
            int us = atoi(argv[2]);
            if (us < -20000 || us > 50000) {
                printf("trim -20000..50000 us\n");
                return 1;
            }
            aec_ref_set_trim_us(us);
            if (argc == 4 && strcmp(argv[3], "save") == 0) {
                storage_set_tuning(STORAGE_KEY_AEC_DELAY, us);
                printf("saved\n");
            }
        }
        printf("reference delay trim %ld us\n", (long)aec_ref_trim_us());
        return 0;
    }
    aec_ref_stats_t rs;
    aec_ref_stats(&rs);
    printf("reference %s, offset %ld samples, trim %ld us, re-locks %u, gaps %u, tx breaks %u\n",
           rs.locked ? "locked" : "NOT locked", (long)rs.offset, (long)aec_ref_trim_us(),
           (unsigned)rs.relocks, (unsigned)rs.gaps, (unsigned)rs.generation);
    return 0;
}

static int cmd_reboot(int argc, char **argv)
{
    printf("rebooting\n");
    fflush(stdout);
    vTaskDelay(pdMS_TO_TICKS(100));
    esp_restart();
    return 0;
}

// ---- bring-up tests (local only, no network) -------------------------------

static int cmd_tone(int argc, char **argv)
{
    if (argc != 3) {
        printf("usage: tone <hz> <ms>\n");
        return 1;
    }
    int hz = atoi(argv[1]), ms = atoi(argv[2]);
    const uint32_t rate = app_state_sample_rate();
    if (hz < 20 || hz > (int)rate / 2 || ms < 10 || ms > 10000) {
        printf("hz 20..%u, ms 10..10000\n", (unsigned)(rate / 2));
        return 1;
    }
    static int16_t buf[AUDIO_MAX_FRAME_SAMPLES];
    const uint32_t fs = audio_frame_samples(rate);
    const uint32_t total = rate * (uint32_t)ms / 1000u;
    const uint32_t ramp = rate / 200u;   // 5 ms in/out
    const float step = 2.0f * (float)M_PI * (float)hz / (float)rate;
    float phase = 0;
    audio_out_start();
    for (uint32_t pos = 0; pos < total; pos += fs) {
        uint32_t n = (total - pos) < fs ? (total - pos) : fs;
        for (uint32_t i = 0; i < n; i++) {
            uint32_t k = pos + i;
            float env = 1.0f;
            if (k < ramp) env = (float)k / (float)ramp;
            else if (total - k < ramp) env = (float)(total - k) / (float)ramp;
            buf[i] = (int16_t)(16384.0f * env * sinf(phase));   // -6 dBFS before volume
            phase += step;
            if (phase > 2.0f * (float)M_PI) phase -= 2.0f * (float)M_PI;
        }
        audio_out_write(buf, n * sizeof(int16_t), portMAX_DELAY);
    }
    audio_out_end();
    printf("tone %d Hz for %d ms at volume %u\n", hz, ms, audio_out_volume());
    return 0;
}

static float to_db(uint32_t v) { return v ? 20.0f * log10f((float)v / 32768.0f) : -96.0f; }

static int cmd_miclevel(int argc, char **argv)
{
    int secs = argc == 2 ? atoi(argv[1]) : 5;
    if (secs < 1 || secs > 60) secs = 5;
    printf("mic level for %d s (%s; local only). MK1 = right mic, MK2 = left mic (USB socket at the back),\n"
           "raw at 16 kHz, RMS/peak dBFS; afe: front-end output after AEC/BSS\n", secs,
           app_state_muted() ? "muted for the network" : "live");
    for (int i = 0; i < secs * 10; i++) {
        uint32_t r1, p1, r2, p2, arms = 0, apeak = 0;
        audio_in_level(0, &r1, &p1);
        audio_in_level(1, &r2, &p2);
        front_end_level(&arms, &apeak);
        int bars = (int)((to_db(r1 > r2 ? r1 : r2) + 80.0f) / 2.0f);
        if (bars < 0) bars = 0;
        if (bars > 30) bars = 30;
        printf("MK1 %6.1f/%6.1f  MK2 %6.1f/%6.1f  |%.*s%*s|  afe %6.1f %s\n",
               (double)to_db(r1), (double)to_db(p1), (double)to_db(r2), (double)to_db(p2),
               bars, "##############################", 30 - bars, "", (double)to_db(arms),
               front_end_speech() ? "speech" : "");
        vTaskDelay(pdMS_TO_TICKS(100));
    }
    return 0;
}

static int cmd_loopback(int argc, char **argv)
{
    int secs = argc == 2 ? atoi(argv[1]) : 0;
    if (secs < 1 || secs > 10) {
        printf("usage: loopback <seconds 1-10>\n");
        return 1;
    }
    // Recorded at the 16 kHz mic rate, played at the playback rate by linear
    // interpolation (good enough to judge level, pitch and crackle).
    const size_t samples = (size_t)AUDIO_UPLINK_RATE * (size_t)secs;
    int16_t *rec = heap_caps_malloc(samples * sizeof(int16_t), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    static int16_t out[AUDIO_MAX_FRAME_SAMPLES];
    if (!rec) {
        printf("out of memory\n");
        return 1;
    }
    printf("recording %d s... speak now\n", secs);
    if (!audio_in_capture_start(rec, NULL, samples) ||
        !audio_in_capture_wait(pdMS_TO_TICKS(secs * 1000 + 2000))) {
        printf("capture failed\n");
        free(rec);
        return 1;
    }
    printf("playing back\n");
    const uint32_t rate = app_state_sample_rate();
    const size_t total = samples * rate / AUDIO_UPLINK_RATE;
    const uint32_t fs = audio_frame_samples(rate);
    audio_out_start();
    for (size_t pos = 0; pos < total; pos += fs) {
        size_t n = (total - pos) < fs ? (total - pos) : fs;
        for (size_t i = 0; i < n; i++) {
            uint64_t num = (uint64_t)(pos + i) * AUDIO_UPLINK_RATE;    // position in 16 kHz samples, x rate
            size_t k = (size_t)(num / rate);
            float frac = (float)(num % rate) / (float)rate;
            int16_t a = rec[k], b = (k + 1 < samples) ? rec[k + 1] : rec[k];
            out[i] = (int16_t)((float)a + ((float)b - (float)a) * frac);
        }
        audio_out_write(out, n * sizeof(int16_t), portMAX_DELAY);
    }
    audio_out_end();
    free(rec);      // the ring buffer holds its own copy
    vTaskDelay(pdMS_TO_TICKS(secs * 1000 + 200));
    printf("done\n");
    return 0;
}

// ----------------------------------------------------------------------------

static void reg(const char *cmd, const char *help, const char *hint, esp_console_cmd_func_t fn)
{
    const esp_console_cmd_t c = { .command = cmd, .help = help, .hint = hint, .func = fn };
    ESP_ERROR_CHECK(esp_console_cmd_register(&c));
}

esp_err_t console_start(void)
{
    esp_console_repl_t *repl = NULL;
    esp_console_repl_config_t repl_cfg = ESP_CONSOLE_REPL_CONFIG_DEFAULT();
    repl_cfg.prompt = "chat-node>";
    repl_cfg.max_cmdline_length = 1024;
    repl_cfg.task_stack_size = 8192;
    esp_console_dev_usb_serial_jtag_config_t hw_cfg = ESP_CONSOLE_DEV_USB_SERIAL_JTAG_CONFIG_DEFAULT();
    esp_err_t err = esp_console_new_repl_usb_serial_jtag(&hw_cfg, &repl_cfg, &repl);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "console init failed: %s", esp_err_to_name(err));
        return err;
    }

    reg("wifi", "Store Wi-Fi credentials and connect", "set <ssid> <password>", cmd_wifi);
    reg("gateway", "Gateway URL/token, pinned certificate, ws:// permission",
        "set <url> <token> | cert [clear] | insecure on|off", cmd_gateway);
    reg("status", "Show device, network and audio status", NULL, cmd_status);
    reg("factory-reset", "Erase stored credentials and settings, reboot", "yes", cmd_factory_reset);
    reg("volume", "Show or set speaker volume (0-100, saved)", "[0-100]", cmd_volume);
    reg("mute", "Show or set local mic mute", "[on|off]", cmd_mute);
    reg("duplex", "Show or set open-mic barge-in (echo-cancelled mic streams while speaking)", "[on|off]", cmd_duplex);
    reg("tap", "Simulate a tap on the touch pad", NULL, cmd_tap);
    reg("touch", "Touch pad readings for tuning; per-pad threshold; new baselines",
        "[centre|vol-|vol+] [seconds] | thresh <pad> <per-mille>|default [save] | rebaseline", cmd_touch);
    reg("wake", "Wake word status; detection threshold", "[threshold <0.4-0.9999>|default]", cmd_wake);
    reg("aec", "Echo reference status; delay trim; calibration (plays noise)",
        "[delay <us>|default [save] | cal]", cmd_aec);
    reg("reboot", "Restart the device", NULL, cmd_reboot);
    reg("tone", "Speaker test: play a sine tone", "<hz> <ms>", cmd_tone);
    reg("miclevel", "Print both mics' RMS/peak and the AFE output every 100 ms", "[seconds]", cmd_miclevel);
    reg("loopback", "Record, then play back locally (no network)", "<seconds>", cmd_loopback);

    return esp_console_start_repl(repl);
}
