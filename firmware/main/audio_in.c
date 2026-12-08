#include <math.h>
#include <string.h>
#include <stdatomic.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "driver/i2s_pdm.h"
#include "esp_check.h"
#include "esp_log.h"
#include "esp_heap_caps.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
#include "sdkconfig.h"
#include "board_pins.h"
#include "app_state.h"
#include "aec_ref.h"
#include "front_end.h"
#include "pcm_capture.h"
#include "audio_in.h"

static const char *TAG = "audio_in";

#define MIC_FRAME       (AUDIO_MIC_RATE * AUDIO_FRAME_MS / 1000)   // 960 frames at 48 kHz
#define DECIM           (AUDIO_MIC_RATE / AUDIO_UPLINK_RATE)       // 3
#define NTAPS           47
#define RX_DMA_FRAMES   240     // 5 ms per descriptor; MIC_FRAME is a whole number of them
#define RX_DMA_DESC     6
// The decimator's output is centred (NTAPS-1)/2 input samples before the end
// of its window; the last output's window ends at the last input sample.
#define FIR_DELAY_US    ((int64_t)((NTAPS - 1) / 2) * 1000000 / AUDIO_MIC_RATE)
// A read that took at least this long was waiting for the DMA (not catching up).
#define WAITED_US       1000
// The T3902 starts within 20 ms of the clock; the ESP32's PDM filter also needs
// time to settle, so the first 100 ms are dropped.
#define WARMUP_FRAMES   (100 / AUDIO_FRAME_MS)
#define MB_FRAMES       (CONFIG_CHAT_NODE_MIC_QUEUE_MS / AUDIO_FRAME_MS)
#define MB_BYTES        (MB_FRAMES * (sizeof(mic_frame_t) + sizeof(size_t)))

_Static_assert(MIC_FRAME % RX_DMA_FRAMES == 0, "a 20 ms read must end on a DMA descriptor boundary");
_Static_assert(AUDIO_MIC_RATE % AUDIO_UPLINK_RATE == 0, "integer decimation");

static i2s_chan_handle_t s_rx;
static MessageBufferHandle_t s_mb;
static StaticMessageBuffer_t s_mb_struct;
// Writers: the afe task, or audio_in itself when there is no front end
// (front_end_init runs first, so only one of them ever writes). The mutex is
// belt and braces: FreeRTOS message buffers allow one writer at a time.
static SemaphoreHandle_t s_send_lock;
static mic_frame_t s_msg;

// Hot-path buffers: static, never allocated per frame.
#define MIC_HW_CH       2       // both mics are always captured (stereo PDM)
static int16_t s_raw[MIC_FRAME * MIC_HW_CH];
static float s_fir[MIC_HW_CH][NTAPS - 1 + MIC_FRAME];
static float s_taps[NTAPS];
static int16_t s_mic16[MIC_HW_CH][AUDIO_UPLINK_FRAME];    // [0] = MK1, [1] = MK2
static int16_t s_ref16[AUDIO_UPLINK_FRAME];

static _Atomic uint32_t s_gain_shift = CONFIG_CHAT_NODE_MIC_GAIN_SHIFT;
static _Atomic uint32_t s_rms[MIC_HW_CH], s_peak[MIC_HW_CH], s_dropped;
static pcm_capture_t s_cap;

MessageBufferHandle_t audio_in_frames(void) { return s_mb; }
void audio_in_set_gain_shift(uint8_t shift) { atomic_store(&s_gain_shift, shift > 8 ? 8 : shift); }
uint8_t audio_in_gain_shift(void) { return (uint8_t)atomic_load(&s_gain_shift); }
uint32_t audio_in_dropped_frames(void) { return atomic_load(&s_dropped); }
bool audio_in_capture_start(int16_t *mic, int16_t *ref, size_t n) { return pcm_capture_start(&s_cap, mic, ref, n); }
bool audio_in_capture_wait(TickType_t timeout) { return pcm_capture_wait(&s_cap, timeout); }

void audio_in_level(int mic, uint32_t *rms, uint32_t *peak)
{
    if (mic < 0 || mic >= MIC_HW_CH) mic = 0;
    *rms = atomic_load(&s_rms[mic]);
    *peak = atomic_load(&s_peak[mic]);
}

void audio_in_send_uplink(const int16_t *pcm, size_t n)
{
    // Privacy gate: idle, muted or no gateway -> the frame is dropped here.
    if (!s_mb || !app_state_mic_should_stream()) {
        return;
    }
    if (n > AUDIO_UPLINK_FRAME) n = AUDIO_UPLINK_FRAME;
    size_t len = sizeof(uint32_t) + n * sizeof(int16_t);
    size_t sent = 0;
    if (xSemaphoreTake(s_send_lock, 0) == pdTRUE) {
        s_msg.epoch = app_state_mic_epoch();
        memcpy(s_msg.pcm, pcm, n * sizeof(int16_t));
        sent = xMessageBufferSend(s_mb, &s_msg, len, 0);    // never waits
        xSemaphoreGive(s_send_lock);
    }
    if (sent != len) {
        atomic_fetch_add(&s_dropped, 1);   // the network is behind: drop, don't wait
    }
}

// Windowed-sinc low-pass for decimation by 3, cutoff at 90 % of 8 kHz.
static void design_taps(void)
{
    const float wc = 0.9f / (float)DECIM;     // relative to input Nyquist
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
}

static esp_err_t rx_init(void)
{
    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(MIC_I2S_PORT, I2S_ROLE_MASTER);
    chan_cfg.dma_desc_num = RX_DMA_DESC;
    chan_cfg.dma_frame_num = RX_DMA_FRAMES;
    ESP_RETURN_ON_ERROR(i2s_new_channel(&chan_cfg, NULL, &s_rx), TAG, "new channel");

    // PDM receive with the chip's own PDM-to-PCM filter: 16-bit mono samples.
    // Down-sampling by 64 (I2S_PDM_DSR_8S) makes the mic clock
    // 64 x 48 kHz = 3.072 MHz, inside the T3902's standard mode (1.0-3.3 MHz).
    // I2S_PDM_DSR_16S would double it and push the mic out of range.
    // Clock source: the I2S default (same as I2S1, so mic and amp share one
    // crystal; see aec_ref.h).
    i2s_pdm_rx_config_t pdm_cfg = {
        .clk_cfg = I2S_PDM_RX_CLK_DEFAULT_CONFIG(AUDIO_MIC_RATE),
        // Stereo: MK1 and MK2 on the two halves of the one clock. Captured
        // in both builds; the one-microphone build just doesn't feed MK2 on.
        .slot_cfg = I2S_PDM_RX_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO),
        .gpio_cfg = {
            .clk = PIN_MIC_SCK,
            .din = PIN_MIC_SD,
            .invert_flags = { .clk_inv = false },
        },
    };
    pdm_cfg.clk_cfg.dn_sample_mode = I2S_PDM_DSR_8S;
    pdm_cfg.slot_cfg.slot_mask = I2S_PDM_SLOT_BOTH;
    ESP_RETURN_ON_ERROR(i2s_channel_init_pdm_rx_mode(s_rx, &pdm_cfg), TAG, "init pdm rx");
    return i2s_channel_enable(s_rx);
}

static void audio_in_task(void *arg)
{
    ESP_ERROR_CHECK(esp_task_wdt_add(NULL));

    // One-pole DC blocker per mic: y = x - x1 + a*y1, a = 1 - 2*pi*fc/fs.
    const float a = 1.0f - 2.0f * (float)M_PI * (float)CONFIG_CHAT_NODE_MIC_HPF_HZ / (float)AUDIO_MIC_RATE;
    float x1[MIC_HW_CH] = {0}, y1[MIC_HW_CH] = {0};
    static const int stereo_idx[MIC_HW_CH] = { MIC_STEREO_IDX_MK1, MIC_STEREO_IDX_MK2 };
    int warmup = WARMUP_FRAMES;

    for (;;) {
        esp_task_wdt_reset();

        size_t got = 0;
        const int64_t t0 = esp_timer_get_time();
        esp_err_t err = i2s_channel_read(s_rx, s_raw, sizeof(s_raw), &got, pdMS_TO_TICKS(200));
        const int64_t t1 = esp_timer_get_time();
        if (err != ESP_OK || got != sizeof(s_raw)) {
            ESP_LOGW(TAG, "i2s read: %s (%u bytes)", esp_err_to_name(err), (unsigned)got);
            continue;
        }
        if (warmup > 0) {
            warmup--;
            continue;
        }

        const float scale = (float)(1u << atomic_load(&s_gain_shift)) / 256.0f;
        for (int ch = 0; ch < MIC_HW_CH; ch++) {
            float *fir = s_fir[ch];
            const int16_t *in = &s_raw[stereo_idx[ch]];
            for (int i = 0; i < MIC_FRAME; i++) {
                float x = (float)in[i * MIC_HW_CH] * 256.0f;    // 16-bit PCM, lifted to the 24-bit scale used below
                float y = x - x1[ch] + a * y1[ch];
                x1[ch] = x;
                y1[ch] = y;
                fir[NTAPS - 1 + i] = y;
            }
            uint32_t peak = 0;
            uint64_t sumsq = 0;
            for (int k = 0; k < AUDIO_UPLINK_FRAME; k++) {
                const float *src = &fir[k * DECIM + (DECIM - 1)];   // window ends at input 3k+2
                float acc = 0;
                for (int j = 0; j < NTAPS; j++) {
                    acc += s_taps[j] * src[j];
                }
                int32_t v = (int32_t)lrintf(acc * scale);
                if (v > 32767) v = 32767;
                if (v < -32768) v = -32768;
                s_mic16[ch][k] = (int16_t)v;
                uint32_t mag = (uint32_t)(v < 0 ? -v : v);
                if (mag > peak) peak = mag;
                sumsq += (uint64_t)((int64_t)v * v);
            }
            memmove(fir, &fir[MIC_FRAME], (NTAPS - 1) * sizeof(float));
            atomic_store(&s_peak[ch], peak);
            atomic_store(&s_rms[ch], (uint32_t)sqrtf((float)(sumsq / (uint64_t)AUDIO_UPLINK_FRAME)));
        }

        // The read returned as the RX descriptor holding the block's last
        // sample filled, if it had to wait for it.
        aec_ref_fill(s_ref16, AUDIO_UPLINK_FRAME, t1 - FIR_DELAY_US, (t1 - t0) >= WAITED_US);
        pcm_capture_feed(&s_cap, s_mic16[0], s_ref16, AUDIO_UPLINK_FRAME);

        if (front_end_ready()) {
            front_end_feed(s_mic16[0], AUDIO_MIC_COUNT == 2 ? s_mic16[1] : NULL, s_ref16, AUDIO_UPLINK_FRAME);
        } else {
            audio_in_send_uplink(s_mic16[0], AUDIO_UPLINK_FRAME);   // no AFE: plain MK1
        }
    }
}

esp_err_t audio_in_init(void)
{
    uint8_t *storage = heap_caps_malloc(MB_BYTES + 1, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!storage) {
        return ESP_ERR_NO_MEM;
    }
    s_mb = xMessageBufferCreateStatic(MB_BYTES, storage, &s_mb_struct);
    s_send_lock = xSemaphoreCreateMutex();
    if (!s_mb || !s_send_lock || !pcm_capture_init(&s_cap)) {
        return ESP_ERR_NO_MEM;
    }
    design_taps();
    ESP_RETURN_ON_ERROR(rx_init(), TAG, "rx init");
    // 8 KB stack: front_end_feed() runs esp-sr's AEC in this task.
    if (xTaskCreatePinnedToCore(audio_in_task, "audio_in", 8192, NULL, 18, NULL, 1) != pdPASS) {
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}
