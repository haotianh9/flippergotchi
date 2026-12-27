/*
 * FlipperGotchi Radio OS — R5b passive observer-only BLE 5.0 scanner +
 * gated non-connectable BLE test beacon.
 * Never logs or retains peer MAC addresses or advertisement payloads.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "ble_rx.h"

#include <string.h>
#include "esp_timer.h"
#include "fg_tx_gate.h"
#include "fg_tx_power.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

#if defined(CONFIG_FG_ENABLE_BLE_RX) && CONFIG_FG_ENABLE_BLE_RX

#include "host/ble_gap.h"
#include "host/ble_hs.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"

#define BLE_RX_HASH_SLOTS 64U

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
    }
    return 0;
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
    s_ble_sync_sem = sync_sem;
    s_ble_host_exit_sem = exit_sem;
    ble_hs_cfg.sync_cb = fg_ble_on_sync_cb;
    nimble_port_freertos_init(fg_ble_host_task);

    bool synced = (xSemaphoreTake(sync_sem, pdMS_TO_TICKS(sync_timeout_ms)) == pdTRUE);
    s_ble_sync_sem = NULL;
    return synced;
}

void fg_ble_host_stop_and_deinit(SemaphoreHandle_t exit_sem)
{
    if (exit_sem != NULL) {
        int stop_rc = nimble_port_stop();
        TickType_t wait_ticks = (stop_rc == 0) ? pdMS_TO_TICKS(3000) : pdMS_TO_TICKS(200);
        bool exited = (xSemaphoreTake(exit_sem, wait_ticks) == pdTRUE);
        s_ble_host_exit_sem = NULL;
        s_ble_sync_sem = NULL;
        if (!exited) {
            /* Fallback if nimble_port_stop() failed or timed out so nimble_port_deinit()
             * never tears down eventq/mempools while the host task is still live. */
            nimble_port_freertos_deinit();
        }
        /* Yield so IDLE0 runs prvCheckTasksWaitingTermination() to reap nimble_host TCB/stack. */
        vTaskDelay(pdMS_TO_TICKS(2));
    } else {
        s_ble_host_exit_sem = NULL;
        s_ble_sync_sem = NULL;
    }
    ble_hs_cfg.sync_cb = NULL;
    (void)nimble_port_deinit();
    /* Yield so IDLE0 reaps btController TCB/stack torn down inside nimble_port_deinit(). */
    vTaskDelay(pdMS_TO_TICKS(2));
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

    esp_err_t res = nimble_port_init();
    if (res != ESP_OK) {
        s_ble = NULL;
        out->step = "nimble_init";
        out->err = res;
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        return res;
    }

    StaticSemaphore_t sync_buf;
    StaticSemaphore_t exit_buf;
    SemaphoreHandle_t host_exit_sem = NULL;
    if (!fg_ble_host_start_and_sync(&sync_buf, &exit_buf, &host_exit_sem, 3000U)) {
        fg_ble_host_stop_and_deinit(host_exit_sem);
        s_ble = NULL;
        out->guard = radio_hal_check_guard(true);
        out->step = "ble_sync_timeout";
        out->err = ESP_ERR_TIMEOUT;
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        return out->err;
    }

    struct ble_gap_disc_params params = {0};
    params.passive = 1; /* Strictly passive observer: no SCAN_REQ TX */
    params.filter_duplicates = 0;
    params.itvl = 0x50;
    params.window = 0x30;

    int64_t t0 = esp_timer_get_time();
    int rc = ble_gap_disc(fg_ble_own_addr_type, (int32_t)duration_ms, &params, gap_event_cb, NULL);
    if (rc != 0) {
        fg_ble_host_stop_and_deinit(host_exit_sem);
        s_ble = NULL;
        out->guard = radio_hal_check_guard(true);
        out->step = "ble_gap_disc";
        out->err = ESP_FAIL;
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        return out->err;
    }

    vTaskDelay(pdMS_TO_TICKS(duration_ms + 50U));
    (void)ble_gap_disc_cancel();
    out->capture_us = esp_timer_get_time() - t0;

    fg_ble_host_stop_and_deinit(host_exit_sem);
    s_ble = NULL;

    out->adv_count = accum.adv_count;
    out->unique_addr_count = accum.uniq_count;
    out->rssi_min = (accum.rssi_count > 0U) ? accum.rssi_min : 0;
    out->rssi_max = (accum.rssi_count > 0U) ? accum.rssi_max : 0;
    out->rssi_sum = accum.rssi_sum;
    out->rssi_count = accum.rssi_count;

    out->guard = radio_hal_check_guard(true);
    out->step = "ok";
    out->err = ESP_OK;
    out->ok = true;
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, true, "ok");
    return ESP_OK;
}

#if defined(CONFIG_FG_LAB_TX_ENABLE) && CONFIG_FG_LAB_TX_ENABLE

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

    esp_err_t res = nimble_port_init();
    if (res != ESP_OK) {
        out->step = "nimble_init";
        out->stop_reason = "fault";
        out->err = res;
        fg_tx_gate_disarm("fault");
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        return res;
    }

    StaticSemaphore_t sync_buf;
    StaticSemaphore_t exit_buf;
    SemaphoreHandle_t host_exit_sem = NULL;
    if (!fg_ble_host_start_and_sync(&sync_buf, &exit_buf, &host_exit_sem, 3000U)) {
        fg_ble_host_stop_and_deinit(host_exit_sem);
        out->guard = radio_hal_check_guard(true);
        out->step = "ble_sync_timeout";
        out->stop_reason = "timeout";
        out->err = ESP_ERR_TIMEOUT;
        fg_tx_gate_disarm("fault");
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        return out->err;
    }

    int8_t actual_pwr = 0;
    esp_err_t perr = fg_tx_power_apply_ble(&actual_pwr);
    if (perr != ESP_OK) {
        fg_ble_host_stop_and_deinit(host_exit_sem);
        out->guard = radio_hal_check_guard(true);
        out->step = "tx_power";
        out->stop_reason = "tx_power_fault";
        out->err = perr;
        fg_tx_gate_disarm("tx_power_fault");
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        return out->err;
    }
    out->ble_pwr_dbm = actual_pwr;

    const char *gate_reason = NULL;
    if (!fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_ADV, &gate_reason)) {
        fg_ble_host_stop_and_deinit(host_exit_sem);
        out->guard = radio_hal_check_guard(true);
        out->step = "tx_gate";
        out->stop_reason = gate_reason ? gate_reason : "tx_gate";
        out->err = ESP_ERR_INVALID_STATE;
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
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
        fg_ble_host_stop_and_deinit(host_exit_sem);
        out->guard = radio_hal_check_guard(true);
        out->step = "adv_set_fields";
        out->stop_reason = "fault";
        out->err = ESP_FAIL;
        fg_tx_gate_disarm("fault");
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        return out->err;
    }

    struct ble_gap_adv_params adv_params;
    memset(&adv_params, 0, sizeof(adv_params));
    adv_params.conn_mode = BLE_GAP_CONN_MODE_NON;
    adv_params.disc_mode = BLE_GAP_DISC_MODE_GEN;

    int64_t t0 = esp_timer_get_time();
    rc = ble_gap_adv_start(fg_ble_own_addr_type, NULL, (int32_t)duration_ms,
                           &adv_params, NULL, NULL);
    if (rc != 0) {
        fg_ble_host_stop_and_deinit(host_exit_sem);
        out->guard = radio_hal_check_guard(true);
        out->step = "adv_start";
        out->stop_reason = "fault";
        out->err = ESP_FAIL;
        fg_tx_gate_disarm("fault");
        (void)radio_hal_release(RADIO_OWNER_BLE_RX, false, out->step);
        return out->err;
    }

    /* Continuously verify TX authorization, lease expiry, and cancel requests. */
    const char *stop_reason = "completed";
    const char *final_step = "ok";
    esp_err_t final_err = ESP_OK;
    int64_t deadline_us = t0 + (int64_t)duration_ms * 1000LL;
    while (esp_timer_get_time() < deadline_us) {
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_ADV, &gate_reason)) {
            stop_reason = gate_reason ? gate_reason : "disarmed";
            final_step = stop_reason;
            final_err = ESP_ERR_INVALID_STATE;
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(25));
    }

    (void)ble_gap_adv_stop();
    out->elapsed_us = esp_timer_get_time() - t0;

    fg_ble_host_stop_and_deinit(host_exit_sem);

    out->guard = radio_hal_check_guard(true);
    out->step = final_step;
    out->stop_reason = stop_reason;
    out->err = final_err;
    out->ok = (final_err == ESP_OK);
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, out->ok, final_step);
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
