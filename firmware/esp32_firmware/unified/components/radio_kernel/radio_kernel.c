/*
 * FlipperGotchi Radio OS — R3 Radio Resource Kernel implementation.
 * Zero heap allocation: static bounded task table + FIFO index ring.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "radio_kernel.h"

#include <string.h>
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "radio_hal.h"

static SemaphoreHandle_t s_rk_lock;
static StaticSemaphore_t s_rk_lock_buf;
static uint32_t s_boot_id;
static rk_exec_fn_t s_exec_fn;
static void *s_exec_ctx;

static uint32_t s_next_task_id = 1U;
static uint32_t s_next_seq = 1U;
static rk_task_record_t s_tasks[RK_MAX_TASKS];
static uint32_t s_task_count;
static uint32_t s_task_head;

static uint8_t s_fifo[RK_MAX_TASKS];
static uint32_t s_fifo_head;
static uint32_t s_fifo_tail;
static uint32_t s_fifo_len;
static rk_stats_t s_stats;

static void ensure_lock(void)
{
    if (s_rk_lock == NULL) {
        s_rk_lock = xSemaphoreCreateMutexStatic(&s_rk_lock_buf);
    }
}

void rk_init(uint32_t boot_id, rk_exec_fn_t exec_fn, void *ctx)
{
    ensure_lock();
    xSemaphoreTake(s_rk_lock, portMAX_DELAY);
    s_boot_id = boot_id;
    s_exec_fn = exec_fn;
    s_exec_ctx = ctx;
    s_next_task_id = 1U;
    s_next_seq = 1U;
    s_task_count = 0U;
    s_task_head = 0U;
    s_fifo_head = 0U;
    s_fifo_tail = 0U;
    s_fifo_len = 0U;
    memset(s_tasks, 0, sizeof(s_tasks));
    memset(&s_stats, 0, sizeof(s_stats));
    xSemaphoreGive(s_rk_lock);
}

const char *rk_type_name(rk_task_type_t type)
{
    switch (type) {
    case RK_TASK_WIFI_RX:   return "wifi_rx";
    case RK_TASK_SDR_RX:    return "sdr_rx";
    case RK_TASK_SDR_SPEC:  return "sdr_spec";
    case RK_TASK_SDR_POWER: return "sdr_power";
    case RK_TASK_FAKE_VEC:  return "fake_vec";
    case RK_TASK_BLE_RX:    return "ble_rx";
    case RK_TASK_LTE_RX:    return "lte_rx";
    case RK_TASK_NR_RX:     return "nr_rx";
    default:                return "unknown";
    }
}

const char *rk_state_name(rk_task_state_t state)
{
    switch (state) {
    case RK_STATE_SUBMITTED: return "SUBMITTED";
    case RK_STATE_WAITING:   return "WAITING";
    case RK_STATE_RUNNING:   return "RUNNING";
    case RK_STATE_COMPLETED: return "COMPLETED";
    case RK_STATE_FAILED:    return "FAILED";
    case RK_STATE_CANCELED:  return "CANCELED";
    default:                 return "UNKNOWN";
    }
}

bool rk_parse_type(const char *name, rk_task_type_t *out)
{
    if (name == NULL || out == NULL) {
        return false;
    }
    if (strcmp(name, "wifi_rx") == 0) {
        *out = RK_TASK_WIFI_RX;
        return true;
    }
    if (strcmp(name, "sdr_rx") == 0) {
        *out = RK_TASK_SDR_RX;
        return true;
    }
    if (strcmp(name, "sdr_spec") == 0) {
        *out = RK_TASK_SDR_SPEC;
        return true;
    }
    if (strcmp(name, "sdr_power") == 0) {
        *out = RK_TASK_SDR_POWER;
        return true;
    }
    if (strcmp(name, "fake_vec") == 0) {
        *out = RK_TASK_FAKE_VEC;
        return true;
    }
    if (strcmp(name, "ble_rx") == 0) {
        *out = RK_TASK_BLE_RX;
        return true;
    }
    if (strcmp(name, "lte_rx") == 0) {
        *out = RK_TASK_LTE_RX;
        return true;
    }
    if (strcmp(name, "nr_rx") == 0) {
        *out = RK_TASK_NR_RX;
        return true;
    }
    return false;
}

static bool spec_valid(const rk_task_spec_t *spec)
{
    if (spec == NULL) {
        return false;
    }
    switch (spec->type) {
    case RK_TASK_WIFI_RX:
        return (spec->channel >= 1U && spec->channel <= 14U) &&
               (spec->duration_ms >= 100U && spec->duration_ms <= 30000U);
    case RK_TASK_SDR_RX:
        return (spec->freq_mhz >= 1842U && spec->freq_mhz <= 2700U) &&
               (spec->samples >= 256U && spec->samples <= 16380U) &&
               (spec->rate_msps == 80U || spec->rate_msps == 40U || spec->rate_msps == 16U) &&
               (spec->gain_code >= -1 && spec->gain_code <= 82);
    case RK_TASK_SDR_SPEC:
    case RK_TASK_SDR_POWER:
        return (spec->freq_mhz >= 1842U && spec->freq_mhz <= 2700U) &&
               (spec->rate_msps == 80U || spec->rate_msps == 40U || spec->rate_msps == 16U) &&
               (spec->duration_ms >= 100U && spec->duration_ms <= 10000U) &&
               (spec->gain_code >= -1 && spec->gain_code <= 82);
    case RK_TASK_FAKE_VEC:
        return true;
    case RK_TASK_BLE_RX:
        return (spec->duration_ms >= 100U && spec->duration_ms <= 15000U);
    case RK_TASK_LTE_RX:
    case RK_TASK_NR_RX:
        return (spec->freq_mhz >= 1842U && spec->freq_mhz <= 2700U) &&
               (spec->gain_code >= -1 && spec->gain_code <= 82);
    default:
        return false;
    }
}

static bool is_rf_task(rk_task_type_t t)
{
    return (t != RK_TASK_FAKE_VEC);
}

static bool is_terminal(rk_task_state_t st)
{
    return (st == RK_STATE_COMPLETED || st == RK_STATE_FAILED || st == RK_STATE_CANCELED);
}

esp_err_t rk_submit(const rk_task_spec_t *spec, uint32_t *task_id_out)
{
    ensure_lock();
    if (!spec_valid(spec)) {
        xSemaphoreTake(s_rk_lock, portMAX_DELAY);
        s_stats.rejected++;
        xSemaphoreGive(s_rk_lock);
        return ESP_ERR_INVALID_ARG;
    }

    xSemaphoreTake(s_rk_lock, portMAX_DELAY);
    if (s_fifo_len >= RK_MAX_TASKS) {
        s_stats.rejected++;
        xSemaphoreGive(s_rk_lock);
        return ESP_ERR_NO_MEM;
    }

    uint32_t seq = (spec->seq != 0U) ? spec->seq : s_next_seq++;
    /* Reject duplicate active (non-terminal) sequence numbers within same session. */
    if (spec->seq != 0U) {
        for (uint32_t i = 0U; i < s_task_count; i++) {
            if (!is_terminal(s_tasks[i].state) &&
                s_tasks[i].session_id == spec->session_id &&
                s_tasks[i].seq == seq) {
                s_stats.rejected++;
                xSemaphoreGive(s_rk_lock);
                return ESP_ERR_INVALID_STATE;
            }
        }
    }

    uint32_t slot = s_task_head;
    s_task_head = (s_task_head + 1U) % RK_MAX_TASKS;
    if (s_task_count < RK_MAX_TASKS) {
        s_task_count++;
    }

    rk_task_record_t *rec = &s_tasks[slot];
    memset(rec, 0, sizeof(*rec));
    rec->task_id = s_next_task_id++;
    rec->session_id = spec->session_id;
    rec->boot_id = s_boot_id;
    rec->seq = seq;
    rec->type = spec->type;
    rec->state = RK_STATE_WAITING;
    rec->submitted_us = esp_timer_get_time();
    rec->deadline_ms = spec->deadline_ms;
    rec->spec = *spec;
    rec->spec.seq = seq;

    s_fifo[s_fifo_head] = (uint8_t)slot;
    s_fifo_head = (s_fifo_head + 1U) % RK_MAX_TASKS;
    s_fifo_len++;
    s_stats.admitted++;
    s_stats.queue_depth = s_fifo_len;
    if (s_fifo_len > s_stats.queue_peak) {
        s_stats.queue_peak = s_fifo_len;
    }
    uint32_t tid = rec->task_id;
    xSemaphoreGive(s_rk_lock);

    if (task_id_out != NULL) {
        *task_id_out = tid;
    }
    return ESP_OK;
}

esp_err_t rk_run_next(rk_task_record_t *out_rec)
{
    ensure_lock();
    xSemaphoreTake(s_rk_lock, portMAX_DELAY);
    if (s_fifo_len == 0U) {
        xSemaphoreGive(s_rk_lock);
        return ESP_ERR_NOT_FOUND;
    }

    uint8_t slot = s_fifo[s_fifo_tail];
    s_fifo_tail = (s_fifo_tail + 1U) % RK_MAX_TASKS;
    s_fifo_len--;
    s_stats.queue_depth = s_fifo_len;

    rk_task_record_t *rec = &s_tasks[slot];
    if (rec->state == RK_STATE_CANCELED) {
        if (out_rec != NULL) {
            *out_rec = *rec;
        }
        xSemaphoreGive(s_rk_lock);
        return ESP_ERR_INVALID_STATE;
    }

    if (is_rf_task(rec->type)) {
        radio_hal_status_t hs;
        radio_hal_get_status(&hs);
        if (hs.owner != RADIO_OWNER_IDLE) {
            rec->state = RK_STATE_FAILED;
            rec->err = ESP_ERR_INVALID_STATE;
            rec->finished_us = esp_timer_get_time();
            s_stats.failed++;
            if (out_rec != NULL) {
                *out_rec = *rec;
            }
            xSemaphoreGive(s_rk_lock);
            return ESP_ERR_INVALID_STATE;
        }
    }

    rec->state = RK_STATE_RUNNING;
    rec->started_us = esp_timer_get_time();
    rk_task_record_t snap = *rec;
    rk_exec_fn_t fn = s_exec_fn;
    void *ctx = s_exec_ctx;
    xSemaphoreGive(s_rk_lock);

    uint32_t obs_id = 0U;
    esp_err_t err = ESP_ERR_NOT_SUPPORTED;
    if (snap.deadline_ms > 0U &&
        (snap.started_us - snap.submitted_us) > (int64_t)snap.deadline_ms * 1000LL) {
        err = ESP_ERR_TIMEOUT;
    } else if (fn != NULL) {
        err = fn(&snap, &obs_id, ctx);
    }

    int64_t finish_us = esp_timer_get_time();
    bool missed = (snap.deadline_ms > 0U) &&
                  ((finish_us - snap.submitted_us) > (int64_t)snap.deadline_ms * 1000LL);
    bool restore_fail = false;
    if (is_rf_task(snap.type)) {
        radio_hal_status_t post;
        radio_hal_get_status(&post);
        if (post.owner != RADIO_OWNER_IDLE) {
            restore_fail = true;
        }
    }

    xSemaphoreTake(s_rk_lock, portMAX_DELAY);
    rec = &s_tasks[slot];
    rec->obs_id = obs_id;
    rec->err = (int32_t)err;
    rec->finished_us = finish_us;
    rec->deadline_missed = missed;
    if (missed) {
        s_stats.deadline_misses++;
    }
    if (restore_fail) {
        s_stats.restoration_failures++;
    }
    if (err == ESP_OK && !restore_fail) {
        rec->state = RK_STATE_COMPLETED;
        s_stats.completed++;
    } else {
        rec->state = RK_STATE_FAILED;
        s_stats.failed++;
    }
    if (out_rec != NULL) {
        *out_rec = *rec;
    }
    xSemaphoreGive(s_rk_lock);
    return err;
}

esp_err_t rk_cancel(uint32_t task_id)
{
    if (task_id == 0U) {
        return ESP_ERR_INVALID_ARG;
    }
    ensure_lock();
    xSemaphoreTake(s_rk_lock, portMAX_DELAY);
    for (uint32_t i = 0U; i < s_task_count; i++) {
        if (s_tasks[i].task_id == task_id) {
            if (s_tasks[i].state == RK_STATE_SUBMITTED || s_tasks[i].state == RK_STATE_WAITING) {
                s_tasks[i].state = RK_STATE_CANCELED;
                s_tasks[i].finished_us = esp_timer_get_time();
                s_stats.canceled++;
                xSemaphoreGive(s_rk_lock);
                return ESP_OK;
            }
            xSemaphoreGive(s_rk_lock);
            return ESP_ERR_INVALID_STATE;
        }
    }
    xSemaphoreGive(s_rk_lock);
    return ESP_ERR_NOT_FOUND;
}

bool rk_get_task(uint32_t task_id, rk_task_record_t *out)
{
    if (task_id == 0U || out == NULL) {
        return false;
    }
    ensure_lock();
    bool found = false;
    xSemaphoreTake(s_rk_lock, portMAX_DELAY);
    for (uint32_t i = 0U; i < s_task_count; i++) {
        if (s_tasks[i].task_id == task_id) {
            *out = s_tasks[i];
            found = true;
            break;
        }
    }
    xSemaphoreGive(s_rk_lock);
    return found;
}

size_t rk_list_tasks(rk_task_record_t *out, size_t max_out)
{
    if (out == NULL || max_out == 0U) {
        return 0U;
    }
    ensure_lock();
    xSemaphoreTake(s_rk_lock, portMAX_DELAY);
    size_t n = (s_task_count < max_out) ? (size_t)s_task_count : max_out;
    uint32_t start = (s_task_count < RK_MAX_TASKS) ? 0U : s_task_head;
    for (size_t i = 0U; i < n; i++) {
        uint32_t idx = (start + (uint32_t)(s_task_count - n + i)) % RK_MAX_TASKS;
        out[i] = s_tasks[idx];
    }
    xSemaphoreGive(s_rk_lock);
    return n;
}

void rk_get_stats(rk_stats_t *out)
{
    if (out == NULL) {
        return;
    }
    ensure_lock();
    xSemaphoreTake(s_rk_lock, portMAX_DELAY);
    *out = s_stats;
    xSemaphoreGive(s_rk_lock);
}

static esp_err_t selftest_exec(const rk_task_record_t *task, uint32_t *obs_id_out, void *ctx)
{
    (void)ctx;
    if (obs_id_out != NULL) {
        *obs_id_out = 900U + task->task_id;
    }
    if (task->deadline_ms == 1U) {
        vTaskDelay(pdMS_TO_TICKS(5));
    }
    return ESP_OK;
}

bool rk_selftest(rk_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    ensure_lock();

    /* Save live kernel state so selftest leaves zero residue. */
    rk_task_record_t saved_tasks[RK_MAX_TASKS];
    uint8_t saved_fifo[RK_MAX_TASKS];
    rk_stats_t saved_stats;
    uint32_t s_id, s_sq, s_tc, s_th, s_fh, s_ft, s_fl, s_bt;
    rk_exec_fn_t s_fn;
    void *s_ctx;

    xSemaphoreTake(s_rk_lock, portMAX_DELAY);
    memcpy(saved_tasks, s_tasks, sizeof(s_tasks));
    memcpy(saved_fifo, s_fifo, sizeof(s_fifo));
    saved_stats = s_stats;
    s_id = s_next_task_id; s_sq = s_next_seq;
    s_tc = s_task_count; s_th = s_task_head;
    s_fh = s_fifo_head; s_ft = s_fifo_tail; s_fl = s_fifo_len;
    s_bt = s_boot_id; s_fn = s_exec_fn; s_ctx = s_exec_ctx;
    xSemaphoreGive(s_rk_lock);

    rk_init(0x5A5A0001U, selftest_exec, NULL);

    /* 1. Invalid task rejected. */
    rk_task_spec_t bad = {.type = RK_TASK_WIFI_RX, .channel = 99U, .duration_ms = 500U};
    out->invalid_rejected = (rk_submit(&bad, NULL) == ESP_ERR_INVALID_ARG);

    /* 2. Submit valid fake_vec + duplicate active seq rejected. */
    rk_task_spec_t good = {.type = RK_TASK_FAKE_VEC, .session_id = 7U, .seq = 42U};
    uint32_t tid1 = 0U;
    bool sub1 = (rk_submit(&good, &tid1) == ESP_OK);
    out->dup_rejected = (rk_submit(&good, NULL) == ESP_ERR_INVALID_STATE);

    rk_task_record_t rec;
    out->complete_ok = sub1 && (rk_run_next(&rec) == ESP_OK) &&
                       (rec.state == RK_STATE_COMPLETED) && (rec.obs_id == 900U + tid1);

    /* 3. Cancel while WAITING. */
    rk_task_spec_t cspec = {.type = RK_TASK_FAKE_VEC, .session_id = 7U, .seq = 43U};
    uint32_t tid2 = 0U;
    bool csub = (rk_submit(&cspec, &tid2) == ESP_OK);
    out->cancel_ok = csub && (rk_cancel(tid2) == ESP_OK) &&
                     rk_get_task(tid2, &rec) && (rec.state == RK_STATE_CANCELED);
    (void)rk_run_next(&rec); /* drains canceled entry */

    /* 4. Deadline miss accounted. */
    rk_task_spec_t dspec = {.type = RK_TASK_FAKE_VEC, .session_id = 7U, .seq = 44U, .deadline_ms = 1U};
    (void)rk_submit(&dspec, NULL);
    (void)rk_run_next(&rec);
    out->deadline_miss_ok = rec.deadline_missed;

    /* 5. RF task rejected when radio_hal owner != IDLE. */
    uint32_t lid = 0U;
    if (radio_hal_acquire(RADIO_OWNER_WIFI_RX, &lid, "rk_st_busy") == ESP_OK) {
        rk_task_spec_t rf = {.type = RK_TASK_SDR_RX, .freq_mhz = 2437U, .samples = 256U,
                             .rate_msps = 80U, .gain_code = -1};
        (void)rk_submit(&rf, NULL);
        esp_err_t rerr = rk_run_next(&rec);
        out->busy_rejected = (rerr == ESP_ERR_INVALID_STATE) && (rec.state == RK_STATE_FAILED);
        (void)radio_hal_release(RADIO_OWNER_WIFI_RX, true, "rk_st_done");
    }

    out->ok = out->invalid_rejected && out->dup_rejected && out->complete_ok &&
              out->cancel_ok && out->deadline_miss_ok && out->busy_rejected;

    /* Restore live kernel state. */
    xSemaphoreTake(s_rk_lock, portMAX_DELAY);
    memcpy(s_tasks, saved_tasks, sizeof(s_tasks));
    memcpy(s_fifo, saved_fifo, sizeof(s_fifo));
    s_stats = saved_stats;
    s_next_task_id = s_id; s_next_seq = s_sq;
    s_task_count = s_tc; s_task_head = s_th;
    s_fifo_head = s_fh; s_fifo_tail = s_ft; s_fifo_len = s_fl;
    s_boot_id = s_bt; s_exec_fn = s_fn; s_exec_ctx = s_ctx;
    xSemaphoreGive(s_rk_lock);
    return out->ok;
}
