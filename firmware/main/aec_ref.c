#include <math.h>
#include <string.h>
#include <stdlib.h>
#include <stdatomic.h>
#include "freertos/FreeRTOS.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "sdkconfig.h"
#include "aec_ref.h"

static const char *TAG = "aec_ref";

#define RING_LEN        16384u      // 1.02 s at 16 kHz; power of two
#define RING_MASK       (RING_LEN - 1u)
#define NTAPS           47          // same low-pass as the mic decimator
#define MAX_IN_48K      960         // one 20 ms frame in the 48 kHz domain
#define EST_N           31          // estimates per median
#define RELOCK_SAMPLES  8           // 0.5 ms

// ---- shared between the two audio tasks (both on core 1) ---------------------
static int16_t *s_ring;
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static uint32_t s_rw;               // reference samples written (free-running)
static int64_t s_t_last_us;         // when ring sample s_rw-1 leaves the speaker
static bool s_have_time;
static uint32_t s_gen;
static _Atomic int32_t s_trim_us = CONFIG_CHAT_NODE_AEC_REF_DELAY_US;

// ---- producer state (audio_out task only) -------------------------------------
static float s_taps[NTAPS];
static float s_hist[NTAPS - 1 + MAX_IN_48K];
static uint32_t s_last_rate;
static int16_t s_out[MAX_IN_48K / 3];

// ---- consumer state (audio_in task only) --------------------------------------
static uint32_t s_mic;              // mic samples consumed (free-running)
static int32_t s_est[EST_N];
static int s_est_n;
static bool s_locked;
static int32_t s_offset;
static int32_t s_pending;           // a differing median waiting for confirmation
static bool s_has_pending;
static uint32_t s_seen_gen;
static _Atomic uint32_t s_relocks, s_gaps;
static atomic_bool s_stat_locked;
static _Atomic int32_t s_stat_offset;

void aec_ref_set_trim_us(int32_t us) { atomic_store(&s_trim_us, us); }
int32_t aec_ref_trim_us(void) { return atomic_load(&s_trim_us); }

void aec_ref_stats(aec_ref_stats_t *out)
{
    out->locked = atomic_load(&s_stat_locked);
    out->offset = atomic_load(&s_stat_offset);
    out->relocks = atomic_load(&s_relocks);
    out->gaps = atomic_load(&s_gaps);
    taskENTER_CRITICAL(&s_mux);
    out->generation = s_gen;
    taskEXIT_CRITICAL(&s_mux);
}

esp_err_t aec_ref_init(void)
{
    s_ring = heap_caps_calloc(RING_LEN, sizeof(int16_t), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!s_ring) {
        return ESP_ERR_NO_MEM;
    }
    // Windowed-sinc low-pass at 7.2 kHz for the 48 kHz domain (90 % of 8 kHz).
    const float wc = 0.9f / 3.0f;
    const int m = (NTAPS - 1) / 2;
    float sum = 0;
    for (int n = 0; n < NTAPS; n++) {
        int k = n - m;
        float x = (float)M_PI * wc * (float)k;
        float sinc = (k == 0) ? 1.0f : sinf(x) / x;
        float win = 0.54f - 0.46f * cosf(2.0f * (float)M_PI * (float)n / (float)(NTAPS - 1));
        s_taps[n] = wc * sinc * win;
        sum += s_taps[n];
    }
    for (int n = 0; n < NTAPS; n++) {
        s_taps[n] /= sum;
    }
    return ESP_OK;
}

void aec_ref_discontinuity(void)
{
    taskENTER_CRITICAL(&s_mux);
    s_gen++;
    s_have_time = false;
    taskEXIT_CRITICAL(&s_mux);
}

// Converts one frame to 16 kHz into s_out. Returns the number of samples and
// the resampler's group delay at the last output sample, in microseconds.
static size_t resample(const int16_t *pcm, size_t n, uint32_t rate, uint32_t *delay_us)
{
    if (rate != s_last_rate) {
        memset(s_hist, 0, sizeof(s_hist));
        s_last_rate = rate;
    }
    if (rate == AEC_REF_RATE) {
        if (n > sizeof(s_out) / sizeof(s_out[0])) n = sizeof(s_out) / sizeof(s_out[0]);
        memcpy(s_out, pcm, n * sizeof(int16_t));
        *delay_us = 0;
        return n;
    }
    // Into the 48 kHz domain: 48 kHz as is, 24 kHz zero-stuffed x2 (gain 2).
    const int up = (rate == 24000) ? 2 : 1;
    size_t n48 = n * (size_t)up;
    if (n48 > MAX_IN_48K) n48 = MAX_IN_48K;
    float *x = &s_hist[NTAPS - 1];
    for (size_t i = 0; i < n48; i++) {
        x[i] = (i % (size_t)up == 0) ? (float)pcm[i / (size_t)up] * (float)up : 0.0f;
    }
    const size_t out_n = n48 / 3;
    for (size_t k = 0; k < out_n; k++) {
        const float *src = &s_hist[k * 3 + 2];     // window ends at input 3k+2
        float acc = 0;
        for (int j = 0; j < NTAPS; j++) {
            acc += s_taps[j] * src[j];
        }
        int32_t v = (int32_t)lrintf(acc);
        s_out[k] = (int16_t)(v > 32767 ? 32767 : v < -32768 ? -32768 : v);
    }
    memmove(s_hist, &s_hist[n48], (NTAPS - 1) * sizeof(float));
    // The last output's window is centred (NTAPS-1)/2 input samples before the
    // last input sample.
    *delay_us = (uint32_t)((NTAPS - 1) / 2) * 1000000u / 48000u;
    return out_n;
}

void aec_ref_push(const int16_t *pcm, size_t n, uint32_t rate, int64_t write_return_us, uint32_t queue_us)
{
    if (!s_ring) return;
    uint32_t delay_us = 0;
    size_t m = resample(pcm, n, rate, &delay_us);
    uint32_t w = s_rw;      // only this task writes s_rw
    for (size_t i = 0; i < m; i++) {
        s_ring[(w + i) & RING_MASK] = s_out[i];
    }
    taskENTER_CRITICAL(&s_mux);
    s_rw = w + (uint32_t)m;
    // The write returned as a DMA descriptor came free; the frame's last
    // sample leaves the I2S port one full queue later.
    s_t_last_us = write_return_us + (int64_t)queue_us - (int64_t)delay_us;
    s_have_time = true;
    taskEXIT_CRITICAL(&s_mux);
}

static int cmp_i32(const void *a, const void *b)
{
    int32_t x = *(const int32_t *)a, y = *(const int32_t *)b;
    return (x > y) - (x < y);
}

void aec_ref_fill(int16_t *out, size_t n, int64_t capture_end_us, bool waited)
{
    taskENTER_CRITICAL(&s_mux);
    uint32_t rw = s_rw;
    int64_t t_last = s_t_last_us;
    bool have_time = s_have_time;
    uint32_t gen = s_gen;
    taskEXIT_CRITICAL(&s_mux);

    s_mic += (uint32_t)n;
    const uint32_t mic_last = s_mic - 1u;

    if (!s_ring) {
        memset(out, 0, n * sizeof(int16_t));
        return;
    }
    if (gen != s_seen_gen) {
        s_seen_gen = gen;
        s_locked = false;
        s_est_n = 0;
        s_has_pending = false;
    }

    if (waited && have_time) {
        // Index of the reference sample leaving the speaker at capture_end_us.
        int64_t ahead = (t_last - capture_end_us) * AEC_REF_RATE / 1000000;
        uint32_t ref_at_capture = (rw - 1u) - (uint32_t)ahead;
        int32_t est = (int32_t)(ref_at_capture - mic_last);
        if (!s_locked && s_est_n == 0) {
            s_offset = est;     // usable at once while the median builds up
        }
        s_est[s_est_n++] = est;
        if (s_est_n == EST_N) {
            qsort(s_est, EST_N, sizeof(int32_t), cmp_i32);
            int32_t med = s_est[EST_N / 2];
            s_est_n = 0;
            if (!s_locked) {
                s_offset = med;
                s_locked = true;
                ESP_LOGI(TAG, "locked: offset %ld samples", (long)med);
            } else if (abs(med - s_offset) > RELOCK_SAMPLES) {
                if (s_has_pending && abs(med - s_pending) <= RELOCK_SAMPLES) {
                    ESP_LOGW(TAG, "re-lock: offset %ld -> %ld samples", (long)s_offset, (long)med);
                    s_offset = med;
                    s_has_pending = false;
                    atomic_fetch_add(&s_relocks, 1);
                } else {
                    s_pending = med;
                    s_has_pending = true;
                }
            } else {
                s_has_pending = false;
            }
        }
    }
    atomic_store(&s_stat_locked, s_locked);
    atomic_store(&s_stat_offset, s_offset);

    const int32_t trim = (int32_t)((int64_t)atomic_load(&s_trim_us) * AEC_REF_RATE / 1000000);
    uint32_t first = (s_mic - (uint32_t)n) + (uint32_t)s_offset - (uint32_t)trim;
    uint32_t gaps = 0;
    for (size_t i = 0; i < n; i++) {
        uint32_t idx = first + (uint32_t)i;
        int32_t behind = (int32_t)(rw - idx);       // > 0: already written
        if (behind > 0 && behind < (int32_t)(RING_LEN - 1024u)) {
            out[i] = s_ring[idx & RING_MASK];
        } else {
            out[i] = 0;
            gaps++;
        }
    }
    if (gaps && have_time) {
        atomic_fetch_add(&s_gaps, gaps);
    }
}
