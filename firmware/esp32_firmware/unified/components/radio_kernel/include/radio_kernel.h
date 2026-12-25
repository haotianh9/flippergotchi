/*
 * FlipperGotchi Radio OS — R3 Radio Resource Kernel interface.
 * Static bounded task table & FIFO queue with versioned IDs, admission
 * control via radio_hal, cancellation, deadline tracking, and teardown audit.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_RADIO_KERNEL_H_
#define FG_UNIFIED_RADIO_KERNEL_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

#define RK_MAX_TASKS 16U

typedef enum {
    RK_TASK_WIFI_RX   = 1,
    RK_TASK_SDR_RX    = 2,
    RK_TASK_SDR_SPEC  = 3,
    RK_TASK_SDR_POWER = 4,
    RK_TASK_FAKE_VEC  = 5,
    RK_TASK_BLE_RX    = 6,
    RK_TASK_LTE_RX    = 7,
    RK_TASK_NR_RX     = 8,
} rk_task_type_t;

typedef enum {
    RK_STATE_SUBMITTED = 0,
    RK_STATE_WAITING   = 1,
    RK_STATE_RUNNING   = 2,
    RK_STATE_COMPLETED = 3,
    RK_STATE_FAILED    = 4,
    RK_STATE_CANCELED  = 5,
} rk_task_state_t;

typedef struct {
    rk_task_type_t type;
    uint32_t session_id;
    uint32_t seq;
    uint32_t deadline_ms;
    uint32_t channel;
    uint32_t duration_ms;
    uint32_t freq_mhz;
    uint32_t samples;
    uint32_t rate_msps;
    int32_t gain_code;
} rk_task_spec_t;

typedef struct {
    uint32_t task_id;
    uint32_t session_id;
    uint32_t boot_id;
    uint32_t seq;
    rk_task_type_t type;
    rk_task_state_t state;
    uint32_t obs_id;
    int32_t err;
    int64_t submitted_us;
    int64_t started_us;
    int64_t finished_us;
    uint32_t deadline_ms;
    bool deadline_missed;
    rk_task_spec_t spec;
} rk_task_record_t;

typedef struct {
    uint32_t admitted;
    uint32_t rejected;
    uint32_t completed;
    uint32_t failed;
    uint32_t canceled;
    uint32_t deadline_misses;
    uint32_t restoration_failures;
    uint32_t queue_depth;
    uint32_t queue_peak;
} rk_stats_t;

typedef struct {
    bool ok;
    bool complete_ok;
    bool dup_rejected;
    bool invalid_rejected;
    bool cancel_ok;
    bool deadline_miss_ok;
    bool busy_rejected;
} rk_selftest_t;

/* Callback executing one admitted task; returns ESP_OK on success and fills *obs_id_out. */
typedef esp_err_t (*rk_exec_fn_t)(const rk_task_record_t *task, uint32_t *obs_id_out, void *ctx);

void rk_init(uint32_t boot_id, rk_exec_fn_t exec_fn, void *ctx);
const char *rk_type_name(rk_task_type_t type);
const char *rk_state_name(rk_task_state_t state);
bool rk_parse_type(const char *name, rk_task_type_t *out);

/* Submit task into bounded FIFO queue; validates params & rejects duplicate active seq. */
esp_err_t rk_submit(const rk_task_spec_t *spec, uint32_t *task_id_out);

/* Execute the next WAITING task synchronously via registered backend + radio_hal audit. */
esp_err_t rk_run_next(rk_task_record_t *out_rec);

/* Cancel a SUBMITTED/WAITING task cleanly. */
esp_err_t rk_cancel(uint32_t task_id);

bool rk_get_task(uint32_t task_id, rk_task_record_t *out);
size_t rk_list_tasks(rk_task_record_t *out, size_t max_out);
void rk_get_stats(rk_stats_t *out);

/* Deterministic kernel state-machine, admission, cancel & deadline selftest. */
bool rk_selftest(rk_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_RADIO_KERNEL_H_ */
