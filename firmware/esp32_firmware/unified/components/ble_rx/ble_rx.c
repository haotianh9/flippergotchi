/*
 * FlipperGotchi Radio OS — R5b passive observer-only BLE 5.0 scanner +
 * gated non-connectable BLE test beacon + RC1-2 hardened NimBLE lifecycle.
 * Never logs or retains peer MAC addresses or advertisement payloads.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "ble_rx.h"

#include <string.h>
#include "esp_log.h"
#include "esp_timer.h"
#include "fg_fault_diag.h"
#include "fg_tx_gate.h"
#include "fg_tx_power.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

#if defined(CONFIG_FG_ENABLE_BLE_RX) && CONFIG_FG_ENABLE_BLE_RX

#include "esp_bt.h"
#include "host/ble_gap.h"
#include "host/ble_hs.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"

#define BLE_RX_HASH_SLOTS      64U
#define BLE_TEARDOWN_SETTLE_MS 500U
#define BLE_VHCI_WAIT_MS       500U

typedef struct {
    portMUX_TYPE mux;
    uint32_t adv_count;
    uint32_t uniq_count;
    uint32_t hashes[BLE_RX_HASH_SLOTS];
    int32_t rssi_min;
    int32_t rssi_max;
    int64_t rssi_sum;
    uint32_t rssi_count;
} ble_rx_accum_t;

static ble_rx_accum_t *s_ble = NULL;
static SemaphoreHandle_t volatile s_ble_sync_sem = NULL;
static SemaphoreHandle_t volatile s_ble_host_exit_sem = NULL;
static volatile int s_ble_reset_reason = 0;
static volatile bool s_ble_disc_done = false;
uint8_t fg_ble_own_addr_type = 0U;

static uint32_t hash_addr(const uint8_t addr[6])
{
    uint32_t h = 2166136261U;
    for (int i = 0; i < 6; i++) {
        h ^= addr[i];
        h *= 16777619U;
    }
    return (h == 0U) ? 1U : h;
}

static void record_adv(const uint8_t addr[6], int8_t rssi)
{
    ble_rx_accum_t *ble = s_ble;
    if (ble == NULL) {
        return;
    }
    uint32_t h = hash_addr(addr);
    portENTER_CRITICAL(&ble->mux);
    ble->adv_count++;
    for (uint32_t i = 0U; i < BLE_RX_HASH_SLOTS; i++) {
        if (ble->hashes[i] == h) break;
        if (ble->hashes[i] == 0U) {
            ble->hashes[i] = h;
            ble->uniq_count++;
            break;
        }
    }
    if (rssi < ble->rssi_min) ble->rssi_min = rssi;
    if (rssi > ble->rssi_max) ble->rssi_max = rssi;
    ble->rssi_sum += rssi;
    ble->rssi_count++;
    portEXIT_CRITICAL(&ble->mux);
}

static int gap_event_cb(struct ble_gap_event *event, void *arg)
{
    (void)arg;
    if (event->type == BLE_GAP_EVENT_DISC) {
        record_adv(event->disc.addr.val, event->disc.rssi);
    } else if (event->type == BLE_GAP_EVENT_DISC_COMPLETE) {
        s_ble_disc_done = true;
    }
    return 0;
}

void fg_ble_on_reset_cb(int reason)
{
    s_ble_reset_reason = reason;
}

int fg_ble_get_reset_reason(void)
{
    return s_ble_reset_reason;
}

void fg_ble_on_sync_cb(void)
{
    (void)ble_hs_id_infer_auto(0, &fg_ble_own_addr_type);
    SemaphoreHandle_t sem = s_ble_sync_sem;
    if (sem != NULL) {
        xSemaphoreGive(sem);
    }
}

void fg_ble_host_task(void *param)
{
    (void)param;
    nimble_port_run();
    /*
     * Signal host-task exit right before nimble_port_freertos_deinit() because
     * ESP-IDF's nimble_port_freertos_deinit() -> esp_nimble_disable() calls
     * vTaskDelete(host_task_h) on itself and never returns. Because nimble_host
     * runs on Core 0 at priority (configMAX_PRIORITIES - 4) = 21 while app_main
     * runs on Core 0 at priority 1, xSemaphoreGive() cannot preempt nimble_host
     * before host_task_h is cleared and vTaskDelete(self) switches it out.
     */
    SemaphoreHandle_t exit_sem = s_ble_host_exit_sem;
    s_ble_host_exit_sem = NULL;
    if (exit_sem != NULL) {
        xSemaphoreGive(exit_sem);
    }
    nimble_port_freertos_deinit();
}

bool fg_ble_wait_vhci_ready(uint32_t timeout_ms)
{
    int64_t deadline = esp_timer_get_time() + (int64_t)timeout_ms * 1000LL;
    for (;;) {
        fg_wdt_feed();
        if (esp_bt_controller_get_status() != ESP_BT_CONTROLLER_STATUS_ENABLED) {
            return true;
        }
        if (esp_vhci_host_check_send_available()) {
            return true;
        }
        if (esp_timer_get_time() >= deadline) {
            return false;
        }
        vTaskDelay(pdMS_TO_TICKS(5));
    }
}

bool fg_ble_host_start_and_sync(StaticSemaphore_t *sync_buf,
                                StaticSemaphore_t *exit_buf,
                                SemaphoreHandle_t *exit_sem_out,
                                uint32_t sync_timeout_ms)
{
    SemaphoreHandle_t sync_sem = xSemaphoreCreateBinaryStatic(sync_buf);
    SemaphoreHandle_t exit_sem = xSemaphoreCreateBinaryStatic(exit_buf);
    if (exit_sem_out != NULL) {
        *exit_sem_out = exit_sem;
    }
    s_ble_reset_reason = 0;
    s_ble_sync_sem = sync_sem;
    s_ble_host_exit_sem = exit_sem;
    ble_hs_cfg.reset_cb = fg_ble_on_reset_cb;
    ble_hs_cfg.sync_cb = fg_ble_on_sync_cb;
    nimble_port_freertos_init(fg_ble_host_task);

    bool synced = (fg_fault_wait_sem_bounded(sync_sem, sync_timeout_ms, NULL) == ESP_OK);
    s_ble_sync_sem = NULL;
    return synced && (ble_hs_synced() != 0) && (s_ble_reset_reason == 0);
}

esp_err_t fg_ble_cancel_disc_bounded(uint32_t timeout_ms, fg_svc_id_t svc, uint32_t lease_id)
{
    fg_fault_set_stage(svc, FG_STAGE_BLE_DISC_CANCEL, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, fg_tx_gate_is_armed());
    if (!ble_hs_synced() || s_ble_reset_reason != 0) {
        ESP_LOGW("ble_rx", "disc cancel rejected: host unsynced/reset=%d", s_ble_reset_reason);
        return ESP_ERR_INVALID_STATE;
    }
    if (ble_gap_disc_active()) {
        int rc = ble_gap_disc_cancel();
        if (rc != 0 && rc != BLE_HS_EALREADY) {
            ESP_LOGW("ble_rx", "ble_gap_disc_cancel rc=%d", rc);
            return (rc == BLE_HS_ETIMEOUT || rc == BLE_HS_ETIMEOUT_HCI)
                       ? ESP_ERR_TIMEOUT
                       : ESP_FAIL;
        }
    }
    int64_t deadline = esp_timer_get_time() + (int64_t)timeout_ms * 1000LL;
    while (ble_gap_disc_active()) {
        fg_wdt_feed();
        if (!ble_hs_synced() || s_ble_reset_reason != 0) {
            return ESP_ERR_INVALID_STATE;
        }
        if (esp_timer_get_time() >= deadline) {
            ESP_LOGW("ble_rx", "ble_gap_disc_active settle timeout");
            return ESP_ERR_TIMEOUT;
        }
        vTaskDelay(pdMS_TO_TICKS(5));
    }
    if (!fg_ble_wait_vhci_ready(BLE_VHCI_WAIT_MS)) {
        ESP_LOGW("ble_rx", "vhci not ready after disc cancel");
        return ESP_ERR_TIMEOUT;
    }
    return ESP_OK;
}

esp_err_t fg_ble_host_stop_and_deinit(SemaphoreHandle_t exit_sem, bool synced_ok,
                                      fg_svc_id_t svc, uint32_t lease_id)
{
    bool host_healthy = synced_ok && (ble_hs_synced() != 0) && (s_ble_reset_reason == 0) &&
                        !ble_gap_disc_active();
    bool vhci_ok = fg_ble_wait_vhci_ready(BLE_VHCI_WAIT_MS);
    bool teardown_fault = false;
    esp_err_t td_err = ESP_OK;

    if (exit_sem != NULL) {
        fg_fault_set_stage(svc, FG_STAGE_BLE_STOP, lease_id,
                           (uint8_t)RADIO_OWNER_BLE_RX, fg_tx_gate_is_armed());
        if (host_healthy && vhci_ok) {
            /* Do NOT feed TWDT inside nimble_port_stop(): any SDK deadlock must trip TWDT. */
            int stop_rc = nimble_port_stop();
            uint32_t wait_ms = (stop_rc == 0) ? 3000U : 200U;
            bool exited = (fg_fault_wait_sem_bounded(exit_sem, wait_ms, NULL) == ESP_OK);
            s_ble_host_exit_sem = NULL;
            s_ble_sync_sem = NULL;
            if (stop_rc != 0 || !exited) {
                teardown_fault = true;
                td_err = !exited ? ESP_ERR_TIMEOUT : ESP_FAIL;
                ESP_LOGW("ble_rx", "nimble_port_stop fault: rc=%d exited=%d", stop_rc, exited ? 1 : 0);
                if (!exited) {
                    nimble_port_freertos_deinit();
                }
            }
        } else {
            /* Host unsynced or VHCI busy: avoid indefinite wait inside nimble_port_stop()
             * and esp_nimble_hci_deinit(vhci_send_sem, portMAX_DELAY); lock out RF fail-closed. */
            teardown_fault = true;
            td_err = !vhci_ok ? ESP_ERR_TIMEOUT : ESP_ERR_INVALID_STATE;
            fg_fault_mark_rf_uncertain(svc, FG_STAGE_BLE_STOP, lease_id,
                                       !vhci_ok ? "vhci_busy_pre_stop" : "ble_unsynced_pre_stop",
                                       false);
            s_ble_host_exit_sem = NULL;
            s_ble_sync_sem = NULL;
            nimble_port_freertos_deinit();
        }
        /* Yield so IDLE0 runs prvCheckTasksWaitingTermination() to reap nimble_host TCB/stack. */
        vTaskDelay(pdMS_TO_TICKS(5));
    } else {
        s_ble_host_exit_sem = NULL;
        s_ble_sync_sem = NULL;
    }

    ble_hs_cfg.sync_cb = NULL;
    ble_hs_cfg.reset_cb = NULL;

    bool vhci_pre_deinit = !teardown_fault && fg_ble_wait_vhci_ready(BLE_VHCI_WAIT_MS);
    fg_fault_set_stage(svc, FG_STAGE_BLE_DEINIT, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, fg_tx_gate_is_armed());

    if (!teardown_fault && vhci_pre_deinit) {
        /* Do NOT feed TWDT inside nimble_port_deinit(): any VHCI/controller deadlock must trip TWDT. */
        esp_err_t derr = nimble_port_deinit();
        if (derr != ESP_OK) {
            teardown_fault = true;
            td_err = derr;
            ESP_LOGW("ble_rx", "nimble_port_deinit failed: %d", (int)derr);
        }
    } else {
        teardown_fault = true;
        if (td_err == ESP_OK) {
            td_err = ESP_ERR_TIMEOUT;
        }
        /* Silence BT controller hardware directly without risking vhci_send_sem portMAX_DELAY. */
        if (esp_bt_controller_get_status() == ESP_BT_CONTROLLER_STATUS_ENABLED) {
            (void)esp_bt_controller_disable();
        }
        if (esp_bt_controller_get_status() == ESP_BT_CONTROLLER_STATUS_INITED) {
            (void)esp_bt_controller_deinit();
        }
    }

    /* Yield so IDLE0 reaps btController TCB/stack torn down inside deinit. */
    vTaskDelay(pdMS_TO_TICKS(5));

    if (teardown_fault) {
        if (!fg_fault_is_rf_uncertain()) {
            fg_fault_mark_rf_uncertain(svc, FG_STAGE_BLE_DEINIT, lease_id, "ble_teardown_fault", false);
        }
        return (td_err != ESP_OK) ? td_err : ESP_FAIL;
    }
    return ESP_OK;
}

bool ble_rx_is_enabled(void)
{
    return true;
}

esp_err_t ble_rx_run(uint32_t duration_ms, ble_rx_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->enabled = true;
    out->duration_ms = duration_ms;
    out->step = "validate";

    if (duration_ms < 100U || duration_ms > 15000U) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (fg_fault_is_rf_uncertain()) {
        out->step = "rf_uncertain";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    uint32_t lease_id = 0U;
    esp_err_t err = radio_hal_acquire(RADIO_OWNER_BLE_RX, &lease_id, "UBLE");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->err = err;
        return err;
    }
    out->lease_id = lease_id;

    ble_rx_accum_t accum;
    memset(&accum, 0, sizeof(accum));
    portMUX_INITIALIZE(&accum.mux);
    accum.rssi_min = 127;
    accum.rssi_max = -128;
    s_ble = &accum;
    s_ble_disc_done = false;

    fg_fault_set_stage(FG_SVC_BLE_RX, FG_STAGE_BLE_INIT, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, false);
    esp_err_t res = nimble_port_init();
    if (res != ESP_OK) {
        s_ble = NULL;
        out->guard = radio_hal_check_guard(true);
        out->step = "nimble_init";
        out->err = res;
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        fg_fault_set_idle();
        return res;
    }

    StaticSemaphore_t sync_buf;
    StaticSemaphore_t exit_buf;
    SemaphoreHandle_t host_exit_sem = NULL;
    fg_fault_set_stage(FG_SVC_BLE_RX, FG_STAGE_BLE_SYNC, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, false);
    bool synced = fg_ble_host_start_and_sync(&sync_buf, &exit_buf, &host_exit_sem, 3000U);
    if (!synced) {
        (void)fg_ble_host_stop_and_deinit(host_exit_sem, false, FG_SVC_BLE_RX, lease_id);
        s_ble = NULL;
        out->guard = radio_hal_check_guard(true);
        out->step = "ble_sync_timeout";
        out->err = ESP_ERR_TIMEOUT;
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        fg_fault_set_idle();
        return out->err;
    }

    struct ble_gap_disc_params params = {0};
    params.passive = 1; /* Strictly passive observer: no SCAN_REQ TX */
    params.filter_duplicates = 0;
    params.itvl = 0x50;
    params.window = 0x30;

    fg_fault_set_stage(FG_SVC_BLE_RX, FG_STAGE_BLE_RUN, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, false);
    int64_t t0 = esp_timer_get_time();
    int rc = ble_gap_disc(fg_ble_own_addr_type, (int32_t)duration_ms, &params, gap_event_cb, NULL);
    if (rc != 0) {
        (void)fg_ble_host_stop_and_deinit(host_exit_sem, true, FG_SVC_BLE_RX, lease_id);
        s_ble = NULL;
        out->guard = radio_hal_check_guard(true);
        out->step = "ble_gap_disc";
        out->err = ESP_FAIL;
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        fg_fault_set_idle();
        return out->err;
    }

    /* Bounded dwell polling loop: feeds TWDT and observes natural DISC_COMPLETE
     * without racing a redundant ble_gap_disc_cancel() against NimBLE's timer. */
    int64_t deadline = t0 + (int64_t)(duration_ms + 100U) * 1000LL;
    while (!s_ble_disc_done && esp_timer_get_time() < deadline) {
        fg_wdt_feed();
        if (!ble_hs_synced() || s_ble_reset_reason != 0) {
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }

    esp_err_t first_err = ESP_OK;
    const char *first_step = "ok";

    esp_err_t cancel_err = fg_ble_cancel_disc_bounded(BLE_TEARDOWN_SETTLE_MS, FG_SVC_BLE_RX, lease_id);
    out->capture_us = esp_timer_get_time() - t0;
    if (cancel_err != ESP_OK) {
        fg_fault_mark_rf_uncertain(FG_SVC_BLE_RX, FG_STAGE_BLE_DISC_CANCEL, lease_id,
                                   "ble_disc_cancel_fail", false);
        first_err = cancel_err;
        first_step = "ble_disc_cancel";
    }

    esp_err_t td_err = fg_ble_host_stop_and_deinit(host_exit_sem, (cancel_err == ESP_OK),
                                                   FG_SVC_BLE_RX, lease_id);
    s_ble = NULL;
    if (td_err != ESP_OK && first_err == ESP_OK) {
        first_err = td_err;
        first_step = "ble_teardown";
    }

    out->adv_count = accum.adv_count;
    out->unique_addr_count = accum.uniq_count;
    out->rssi_min = (accum.rssi_count > 0U) ? accum.rssi_min : 0;
    out->rssi_max = (accum.rssi_count > 0U) ? accum.rssi_max : 0;
    out->rssi_sum = accum.rssi_sum;
    out->rssi_count = accum.rssi_count;

    out->guard = radio_hal_check_guard(true);
    out->step = first_step;
    out->err = first_err;
    out->ok = (first_err == ESP_OK);
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, out->ok, first_step);
    fg_fault_set_idle();
    return first_err;
}

#if defined(CONFIG_FG_LAB_TX_ENABLE) && CONFIG_FG_LAB_TX_ENABLE

esp_err_t fg_ble_stop_adv_bounded(uint32_t timeout_ms, fg_svc_id_t svc, uint32_t lease_id)
{
    fg_fault_set_stage(svc, FG_STAGE_BLE_ADV_STOP, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, fg_tx_gate_is_armed());
    if (!ble_hs_synced() || s_ble_reset_reason != 0) {
        ESP_LOGW("ble_rx", "adv stop rejected: host unsynced/reset=%d", s_ble_reset_reason);
        return ESP_ERR_INVALID_STATE;
    }
    if (ble_gap_adv_active()) {
        int rc = ble_gap_adv_stop();
        if (rc != 0 && rc != BLE_HS_EALREADY) {
            ESP_LOGW("ble_rx", "ble_gap_adv_stop rc=%d", rc);
            return (rc == BLE_HS_ETIMEOUT || rc == BLE_HS_ETIMEOUT_HCI)
                       ? ESP_ERR_TIMEOUT
                       : ESP_FAIL;
        }
    }
    int64_t deadline = esp_timer_get_time() + (int64_t)timeout_ms * 1000LL;
    while (ble_gap_adv_active()) {
        fg_wdt_feed();
        if (!ble_hs_synced() || s_ble_reset_reason != 0) {
            return ESP_ERR_INVALID_STATE;
        }
        if (esp_timer_get_time() >= deadline) {
            ESP_LOGW("ble_rx", "ble_gap_adv_active settle timeout");
            return ESP_ERR_TIMEOUT;
        }
        vTaskDelay(pdMS_TO_TICKS(5));
    }
    if (!fg_ble_wait_vhci_ready(BLE_VHCI_WAIT_MS)) {
        ESP_LOGW("ble_rx", "vhci not ready after adv stop");
        return ESP_ERR_TIMEOUT;
    }
    return ESP_OK;
}

#if defined(CONFIG_BT_NIMBLE_ROLE_CENTRAL) && CONFIG_BT_NIMBLE_ROLE_CENTRAL
esp_err_t fg_ble_cancel_conn_bounded(uint32_t timeout_ms, fg_svc_id_t svc, uint32_t lease_id)
{
    fg_fault_set_stage(svc, FG_STAGE_BLE_CONN_CANCEL, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, fg_tx_gate_is_armed());
    if (!ble_hs_synced() || s_ble_reset_reason != 0) {
        return ESP_ERR_INVALID_STATE;
    }
    if (ble_gap_conn_active()) {
        int rc = ble_gap_conn_cancel();
        if (rc != 0 && rc != BLE_HS_EALREADY) {
            ESP_LOGW("ble_rx", "ble_gap_conn_cancel rc=%d", rc);
            return (rc == BLE_HS_ETIMEOUT || rc == BLE_HS_ETIMEOUT_HCI)
                       ? ESP_ERR_TIMEOUT
                       : ESP_FAIL;
        }
    }
    int64_t deadline = esp_timer_get_time() + (int64_t)timeout_ms * 1000LL;
    while (ble_gap_conn_active()) {
        fg_wdt_feed();
        if (!ble_hs_synced() || s_ble_reset_reason != 0) {
            return ESP_ERR_INVALID_STATE;
        }
        if (esp_timer_get_time() >= deadline) {
            ESP_LOGW("ble_rx", "ble_gap_conn_active settle timeout");
            return ESP_ERR_TIMEOUT;
        }
        vTaskDelay(pdMS_TO_TICKS(5));
    }
    if (!fg_ble_wait_vhci_ready(BLE_VHCI_WAIT_MS)) {
        return ESP_ERR_TIMEOUT;
    }
    return ESP_OK;
}
#endif

#if (defined(CONFIG_BT_NIMBLE_ROLE_CENTRAL) && CONFIG_BT_NIMBLE_ROLE_CENTRAL) || \
    (defined(CONFIG_BT_NIMBLE_ROLE_PERIPHERAL) && CONFIG_BT_NIMBLE_ROLE_PERIPHERAL)
esp_err_t fg_ble_terminate_conn_bounded(uint16_t conn_handle, uint8_t reason,
                                        volatile bool *disconnected_flag,
                                        uint32_t timeout_ms, fg_svc_id_t svc,
                                        uint32_t lease_id)
{
    if (conn_handle == BLE_HS_CONN_HANDLE_NONE) {
        return ESP_OK;
    }
    fg_fault_set_stage(svc, FG_STAGE_BLE_TERM, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, fg_tx_gate_is_armed());
    if (!ble_hs_synced() || s_ble_reset_reason != 0) {
        return ESP_ERR_INVALID_STATE;
    }
    struct ble_gap_conn_desc desc;
    if (ble_gap_conn_find(conn_handle, &desc) != 0) {
        return ESP_OK;
    }
    int rc = ble_gap_terminate(conn_handle, reason);
    if (rc != 0 && rc != BLE_HS_ENOTCONN && rc != BLE_HS_EALREADY) {
        ESP_LOGW("ble_rx", "ble_gap_terminate rc=%d", rc);
        return (rc == BLE_HS_ETIMEOUT || rc == BLE_HS_ETIMEOUT_HCI)
                   ? ESP_ERR_TIMEOUT
                   : ESP_FAIL;
    }
    int64_t deadline = esp_timer_get_time() + (int64_t)timeout_ms * 1000LL;
    for (;;) {
        fg_wdt_feed();
        if ((disconnected_flag != NULL && *disconnected_flag) ||
            ble_gap_conn_find(conn_handle, &desc) != 0) {
            break;
        }
        if (!ble_hs_synced() || s_ble_reset_reason != 0) {
            return ESP_ERR_INVALID_STATE;
        }
        if (esp_timer_get_time() >= deadline) {
            ESP_LOGW("ble_rx", "ble_gap_terminate settle timeout");
            return ESP_ERR_TIMEOUT;
        }
        vTaskDelay(pdMS_TO_TICKS(10));
    }
    if (!fg_ble_wait_vhci_ready(BLE_VHCI_WAIT_MS)) {
        return ESP_ERR_TIMEOUT;
    }
    return ESP_OK;
}
#endif

esp_err_t ble_lab_adv_run(uint32_t duration_ms, ble_lab_adv_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->enabled = true;
    out->duration_ms = duration_ms;
    out->step = "validate";
    out->stop_reason = "fault";

    if (duration_ms < 100U || duration_ms > 5000U) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (fg_fault_is_rf_uncertain()) {
        out->step = "rf_uncertain";
        out->stop_reason = "rf_uncertain";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }
    fg_tx_gate_clear_cancel();
    if (!fg_tx_gate_check(FG_TX_SCOPE_BLE_ADV)) {
        out->step = "tx_gate";
        out->stop_reason = "tx_gate";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    uint32_t lease_id = 0U;
    esp_err_t err = radio_hal_acquire(RADIO_OWNER_BLE_RX, &lease_id, "UBLE_ADV");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->stop_reason = "fault";
        out->err = err;
        return err;
    }
    out->lease_id = lease_id;

    fg_fault_set_stage(FG_SVC_BLE_ADV, FG_STAGE_BLE_INIT, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, true);
    esp_err_t res = nimble_port_init();
    if (res != ESP_OK) {
        out->step = "nimble_init";
        out->stop_reason = "fault";
        out->err = res;
        fg_tx_gate_disarm("fault");
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        fg_fault_set_idle();
        return res;
    }

    StaticSemaphore_t sync_buf;
    StaticSemaphore_t exit_buf;
    SemaphoreHandle_t host_exit_sem = NULL;
    fg_fault_set_stage(FG_SVC_BLE_ADV, FG_STAGE_BLE_SYNC, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, true);
    if (!fg_ble_host_start_and_sync(&sync_buf, &exit_buf, &host_exit_sem, 3000U)) {
        (void)fg_ble_host_stop_and_deinit(host_exit_sem, false, FG_SVC_BLE_ADV, lease_id);
        out->guard = radio_hal_check_guard(true);
        out->step = "ble_sync_timeout";
        out->stop_reason = "timeout";
        out->err = ESP_ERR_TIMEOUT;
        fg_tx_gate_disarm("fault");
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        fg_fault_set_idle();
        return out->err;
    }

    int8_t actual_pwr = 0;
    esp_err_t perr = fg_tx_power_apply_ble(&actual_pwr);
    if (perr != ESP_OK) {
        (void)fg_ble_host_stop_and_deinit(host_exit_sem, true, FG_SVC_BLE_ADV, lease_id);
        out->guard = radio_hal_check_guard(true);
        out->step = "tx_power";
        out->stop_reason = "tx_power_fault";
        out->err = perr;
        fg_tx_gate_disarm("tx_power_fault");
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        fg_fault_set_idle();
        return out->err;
    }
    out->ble_pwr_dbm = actual_pwr;

    const char *gate_reason = NULL;
    if (!fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_ADV, &gate_reason)) {
        (void)fg_ble_host_stop_and_deinit(host_exit_sem, true, FG_SVC_BLE_ADV, lease_id);
        out->guard = radio_hal_check_guard(true);
        out->step = "tx_gate";
        out->stop_reason = gate_reason ? gate_reason : "tx_gate";
        out->err = ESP_ERR_INVALID_STATE;
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        fg_fault_set_idle();
        return out->err;
    }

    static const char k_name[] = "FG-LAB-TX";
    struct ble_hs_adv_fields fields;
    memset(&fields, 0, sizeof(fields));
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    fields.name = (const uint8_t *)k_name;
    fields.name_len = (uint8_t)(sizeof(k_name) - 1U);
    fields.name_is_complete = 1;

    int rc = ble_gap_adv_set_fields(&fields);
    if (rc != 0) {
        (void)fg_ble_host_stop_and_deinit(host_exit_sem, true, FG_SVC_BLE_ADV, lease_id);
        out->guard = radio_hal_check_guard(true);
        out->step = "adv_set_fields";
        out->stop_reason = "fault";
        out->err = ESP_FAIL;
        fg_tx_gate_disarm("fault");
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        fg_fault_set_idle();
        return out->err;
    }

    struct ble_gap_adv_params adv_params;
    memset(&adv_params, 0, sizeof(adv_params));
    adv_params.conn_mode = BLE_GAP_CONN_MODE_NON;
    adv_params.disc_mode = BLE_GAP_DISC_MODE_GEN;

    fg_fault_set_stage(FG_SVC_BLE_ADV, FG_STAGE_BLE_RUN, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, true);
    int64_t t0 = esp_timer_get_time();
    rc = ble_gap_adv_start(fg_ble_own_addr_type, NULL, (int32_t)duration_ms,
                           &adv_params, NULL, NULL);
    if (rc != 0) {
        (void)fg_ble_host_stop_and_deinit(host_exit_sem, true, FG_SVC_BLE_ADV, lease_id);
        out->guard = radio_hal_check_guard(true);
        out->step = "adv_start";
        out->stop_reason = "fault";
        out->err = ESP_FAIL;
        fg_tx_gate_disarm("fault");
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        fg_fault_set_idle();
        return out->err;
    }

    /* Continuously verify TX authorization, lease expiry, and cancel requests. */
    const char *stop_reason = "completed";
    const char *final_step = "ok";
    esp_err_t final_err = ESP_OK;
    int64_t deadline_us = t0 + (int64_t)duration_ms * 1000LL;
    while (esp_timer_get_time() < deadline_us) {
        fg_wdt_feed();
        if (!ble_hs_synced() || s_ble_reset_reason != 0) {
            stop_reason = "fault";
            final_step = "ble_reset";
            final_err = ESP_ERR_INVALID_STATE;
            break;
        }
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_ADV, &gate_reason)) {
            stop_reason = gate_reason ? gate_reason : "disarmed";
            final_step = stop_reason;
            final_err = ESP_ERR_INVALID_STATE;
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(25));
    }

    esp_err_t adv_stop_err = fg_ble_stop_adv_bounded(BLE_TEARDOWN_SETTLE_MS, FG_SVC_BLE_ADV, lease_id);
    out->elapsed_us = esp_timer_get_time() - t0;
    if (adv_stop_err != ESP_OK) {
        fg_fault_mark_rf_uncertain(FG_SVC_BLE_ADV, FG_STAGE_BLE_ADV_STOP, lease_id,
                                   "adv_stop_fail", false);
        if (final_err == ESP_OK) {
            final_err = adv_stop_err;
            final_step = "adv_stop";
            stop_reason = "fault";
        }
    }

    esp_err_t td_err = fg_ble_host_stop_and_deinit(host_exit_sem, (adv_stop_err == ESP_OK),
                                                   FG_SVC_BLE_ADV, lease_id);
    if (td_err != ESP_OK && final_err == ESP_OK) {
        final_err = td_err;
        final_step = "ble_teardown";
        stop_reason = "fault";
    }

    out->guard = radio_hal_check_guard(true);
    out->step = final_step;
    out->stop_reason = stop_reason;
    out->err = final_err;
    out->ok = (final_err == ESP_OK);
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, out->ok, final_step);
    fg_fault_set_idle();
    return final_err;
}

#else

esp_err_t ble_lab_adv_run(uint32_t duration_ms, ble_lab_adv_result_t *out)
{
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->enabled = true;
        out->duration_ms = duration_ms;
        out->step = "tx_disabled";
        out->stop_reason = "build_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

#endif /* CONFIG_FG_LAB_TX_ENABLE */

#else

bool ble_rx_is_enabled(void)
{
    return false;
}

esp_err_t ble_rx_run(uint32_t duration_ms, ble_rx_result_t *out)
{
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->enabled = false;
        out->duration_ms = duration_ms;
        out->step = "ble_disabled_mem_guard";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

esp_err_t ble_lab_adv_run(uint32_t duration_ms, ble_lab_adv_result_t *out)
{
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->enabled = false;
        out->duration_ms = duration_ms;
        out->step = "ble_disabled_mem_guard";
        out->stop_reason = "build_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

#endif
