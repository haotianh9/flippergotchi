/*
 * FlipperGotchi Radio OS — RC1-2 bounded TWDT supervision, RTC_NOINIT_ATTR
 * fault-stage diagnostics, fail-closed rf_uncertain lockout, and zero-RF
 * fault-injection selftest.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_FAULT_DIAG_H_
#define FG_UNIFIED_FAULT_DIAG_H_

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "radio_hal.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    FG_SVC_IDLE = 0,
    FG_SVC_WIFI_RX,
    FG_SVC_WIFI_CSI,
    FG_SVC_WIFI_ACTIVE,
    FG_SVC_WIFI_JOIN,
    FG_SVC_WIFI_AP,
    FG_SVC_ESPNOW,
    FG_SVC_BLE_RX,
    FG_SVC_BLE_ADV,
    FG_SVC_BLE_GATT_SRV,
    FG_SVC_BLE_GATT_CLI,
    FG_SVC_SDR_RX,
    FG_SVC_SDR_TX,
    FG_SVC_CELL_LTE,
    FG_SVC_CELL_NR,
    FG_SVC_SCHED,
    FG_SVC_SELFTEST,
    FG_SVC_COUNT
} fg_svc_id_t;

typedef enum {
    FG_STAGE_IDLE = 0,
    FG_STAGE_WIFI_INIT,
    FG_STAGE_WIFI_START,
    FG_STAGE_WIFI_RUN,
    FG_STAGE_WIFI_STOP,
    FG_STAGE_WIFI_DEINIT,
    FG_STAGE_CSI_OPEN,
    FG_STAGE_CSI_START,
    FG_STAGE_CSI_DWELL,
    FG_STAGE_CSI_STOP,
    FG_STAGE_CSI_CLOSE,
    FG_STAGE_STA_DHCP,
    FG_STAGE_STA_TCP,
    FG_STAGE_STA_EXCH,
    FG_STAGE_BLE_INIT,
    FG_STAGE_BLE_SYNC,
    FG_STAGE_BLE_RUN,
    FG_STAGE_BLE_DISC_CANCEL,
    FG_STAGE_BLE_ADV_STOP,
    FG_STAGE_BLE_CONN_CANCEL,
    FG_STAGE_BLE_TERM,
    FG_STAGE_BLE_STOP,
    FG_STAGE_BLE_DEINIT,
    FG_STAGE_GATT_SRV,
    FG_STAGE_GATT_CLI,
    FG_STAGE_GATT_CLI_SCAN,
    FG_STAGE_SDR_RUN,
    FG_STAGE_SDR_TX,
    FG_STAGE_CELL_SCAN,
    FG_STAGE_SCHED_STEP,
    FG_STAGE_SELFTEST,
    FG_STAGE_COUNT
} fg_stage_id_t;

typedef struct {
    const char *service;
    const char *stage;
    bool rf_uncertain;
    uint32_t teardown_faults;
    uint32_t extra_fault_count;
    bool prev_fault_valid;
    const char *prev_fault_svc;
    const char *prev_fault_stage;
    uint32_t prev_fault_uptime_ms;
    uint32_t prev_fault_lease;
    uint32_t stage_ts_ms;
    uint8_t  rom_rst0;
    uint8_t  rom_rst1;
    uint32_t prev_panic_seen;
    uint8_t  prev_panic_core;
    uint8_t  prev_panic_exception;
    uint8_t  prev_panic_pseudo;
    uint8_t  prev_panic_abort;
    uint32_t prev_panic_exccause;
    uint32_t prev_panic_pc;
    uint32_t prev_panic_excvaddr;
    uint32_t prev_panic_a0;
    uint32_t prev_panic_a1;
    uint32_t prev_panic_epc1;
    uint32_t prev_panic_other_pc;
    uint32_t prev_panic_tcb;
    uint32_t prev_panic_tcb_top;
    uint32_t prev_panic_tcb_stack;
    uint32_t prev_panic_tcb_end;
    uint32_t prev_panic_tcb_prio;
    uint32_t prev_panic_tcb_core;
    uint32_t prev_panic_tcb_w4c;
    uint32_t prev_panic_tcb_prev;
    uint32_t prev_panic_task_pc;
    uint32_t prev_panic_task_a0;
    uint32_t prev_panic_task_a1;
    uint32_t prev_panic_p2_pc;
    uint32_t prev_panic_p2_exc;
    uint32_t prev_panic_p2_vaddr;
    char     prev_panic_tcb_name[16];
} fg_fault_diag_status_t;

typedef struct {
    bool ok;
    bool wdt_ok;
    bool teardown_lockout_ok;
    bool tx_disarmed_ok;
    bool admission_blocked_ok;
    bool bounded_timeout_ok;
    bool rtc_diag_ok;
    bool restore_ok;
    bool rf_uncertain;
    bool tx_armed;
    radio_owner_t rf_owner;
    radio_guard_status_t guard;
} fg_fault_selftest_t;

/* Initialize RTC_NOINIT_ATTR stage diagnostics and capture post-crash fault context. */
void fg_fault_diag_init(uint32_t boot_id, esp_reset_reason_t reset_reason);

/* Subscribe current command task (app_main) to ESP-IDF TWDT and feed safely. */
esp_err_t fg_wdt_subscribe_self(void);
bool fg_wdt_is_subscribed(void);
void fg_wdt_feed(void);

const char *fg_fault_svc_name(fg_svc_id_t svc);
const char *fg_fault_stage_name(fg_stage_id_t stage);

/* Update active service/stage progress in CRC32-guarded RTC_NOINIT_ATTR storage. */
void fg_fault_set_stage(fg_svc_id_t svc, fg_stage_id_t stage, uint32_t lease_id,
                        uint8_t rf_owner, bool tx_armed);
void fg_fault_set_idle(void);

/* Fail-closed uncertain RF lockout on any cancel/stop/deinit error or timeout. */
void fg_fault_mark_rf_uncertain(fg_svc_id_t svc, fg_stage_id_t stage,
                                uint32_t lease_id, const char *detail,
                                bool increment_extra_fault);
bool fg_fault_is_rf_uncertain(void);
esp_err_t fg_fault_check_rf_admission(const char **step_out);

/* Bounded semaphore wait feeding TWDT in short slices (never portMAX_DELAY). */
esp_err_t fg_fault_wait_sem_bounded(SemaphoreHandle_t sem, uint32_t timeout_ms,
                                    const char **step_out);

void fg_fault_get_status(fg_fault_diag_status_t *out);

/* Zero-RF fault-injection selftest (safe across public_unified, private_lab, rx_only). */
bool fg_fault_selftest(fg_fault_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_FAULT_DIAG_H_ */
