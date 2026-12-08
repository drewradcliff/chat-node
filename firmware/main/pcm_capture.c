#include <string.h>
#include "pcm_capture.h"

bool pcm_capture_init(pcm_capture_t *c)
{
    memset(c, 0, sizeof(*c));
    portMUX_INITIALIZE(&c->mux);
    c->done = xSemaphoreCreateBinary();
    return c->done != NULL;
}

void pcm_capture_feed(pcm_capture_t *c, const int16_t *a, const int16_t *b, size_t n)
{
    bool done = false;
    taskENTER_CRITICAL(&c->mux);
    if (c->a) {
        size_t take = c->len - c->pos;
        if (take > n) take = n;
        memcpy(c->a + c->pos, a, take * sizeof(int16_t));
        if (c->b) {
            if (b) memcpy(c->b + c->pos, b, take * sizeof(int16_t));
            else memset(c->b + c->pos, 0, take * sizeof(int16_t));
        }
        c->pos += take;
        if (c->pos >= c->len) {
            c->a = c->b = NULL;
            done = true;
        }
    }
    taskEXIT_CRITICAL(&c->mux);
    if (done) {
        xSemaphoreGive(c->done);
    }
}

bool pcm_capture_start(pcm_capture_t *c, int16_t *a, int16_t *b, size_t n)
{
    taskENTER_CRITICAL(&c->mux);
    bool busy = c->a != NULL;
    taskEXIT_CRITICAL(&c->mux);
    if (busy) {
        return false;
    }
    xSemaphoreTake(c->done, 0);         // clear a stale give
    taskENTER_CRITICAL(&c->mux);
    busy = c->a != NULL;
    if (!busy) {
        c->a = a;
        c->b = b;
        c->len = n;
        c->pos = 0;
    }
    taskEXIT_CRITICAL(&c->mux);
    return !busy;
}

bool pcm_capture_wait(pcm_capture_t *c, TickType_t timeout)
{
    if (xSemaphoreTake(c->done, timeout) == pdTRUE) {
        return true;
    }
    taskENTER_CRITICAL(&c->mux);
    c->a = c->b = NULL;
    taskEXIT_CRITICAL(&c->mux);
    return false;
}
