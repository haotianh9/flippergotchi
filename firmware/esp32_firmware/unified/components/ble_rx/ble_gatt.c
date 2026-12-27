/*
 * FlipperGotchi Radio OS — Standard BLE bidirectional GATT Server & Client (TX-D).
 *
 * FlipperGotchi Lab GATT Service: f9a00001-4647-4c41-4200-000000000001
 *   ECHO   (...0002): Read / Write / Notify (<= 64 B)
 *   STATUS (...0003): Read ("unified-rc1-0 pwr=<dbm>")
 *
 * Strictly gated by CONFIG_FG_LAB_TX_ENABLE + FG_TX_SCOPE_BLE_GATT and
 * low-power fg_tx_power_apply_ble(). Never logs or echoes peer MAC addresses.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "ble_rx.h"

#include <stdio.h>
#include <string.h>
#include "esp_log.h"
#include "esp_timer.h"
#include "fg_tx_gate.h"
#include "fg_tx_power.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

#if defined(CONFIG_FG_ENABLE_BLE_RX) && CONFIG_FG_ENABLE_BLE_RX && \
    defined(CONFIG_FG_LAB_TX_ENABLE) && CONFIG_FG_LAB_TX_ENABLE && \
    defined(CONFIG_BT_NIMBLE_GATT_SERVER) && CONFIG_BT_NIMBLE_GATT_SERVER && \
    defined(CONFIG_BT_NIMBLE_GATT_CLIENT) && CONFIG_BT_NIMBLE_GATT_CLIENT

#include "host/ble_gap.h"
#include "host/ble_gatt.h"
#include "host/ble_hs.h"
#include "host/ble_uuid.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"

/* Shared NimBLE sync helpers from ble_rx.c. */
extern SemaphoreHandle_t fg_ble_sync_sem;
extern uint8_t fg_ble_own_addr_type;
extern void fg_ble_on_sync_cb(void);
extern void fg_ble_host_task(void *param);
extern void fg_ble_prepare_sync_sem(void);

#define FG_GATT_ECHO_MAX 64U

/* f9a00001-4647-4c41-4200-000000000001 (little-endian for NimBLE). */
static const ble_uuid128_t k_svc_uuid =
    BLE_UUID128_INIT(0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x42,
                     0x41, 0x4c, 0x47, 0x46, 0x01, 0x00, 0xa0, 0xf9);
static const ble_uuid128_t k_echo_uuid =
    BLE_UUID128_INIT(0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x42,
                     0x41, 0x4c, 0x47, 0x46, 0x01, 0x00, 0xa0, 0xf9);
static const ble_uuid128_t k_status_uuid =
    BLE_UUID128_INIT(0x03, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x42,
                     0x41, 0x4c, 0x47, 0x46, 0x01, 0x00, 0xa0, 0xf9);

static uint8_t s_echo_buf[FG_GATT_ECHO_MAX];
static uint16_t s_echo_len = 0U;
static uint16_t s_echo_val_handle = 0U;
static uint16_t s_srv_conn_handle = BLE_HS_CONN_HANDLE_NONE;
static int8_t s_status_pwr_dbm = FG_TX_PWR_BLE_DEFAULT_DBM;
static volatile uint32_t s_srv_writes = 0U;
static volatile uint32_t s_srv_reads = 0U;
static volatile bool s_srv_connected = false;
static volatile bool s_srv_done = false;

static int echo_access_cb(uint16_t conn_handle, uint16_t attr_handle,
                          struct ble_gatt_access_ctxt *ctxt, void *arg)
{
    (void)attr_handle;
    (void)arg;
    if (ctxt->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        s_srv_reads++;
        int rc = os_mbuf_append(ctxt->om, s_echo_buf, s_echo_len);
        return (rc == 0) ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    if (ctxt->op == BLE_GATT_ACCESS_OP_WRITE_CHR) {
        uint16_t om_len = OS_MBUF_PKTLEN(ctxt->om);
        if (om_len > FG_GATT_ECHO_MAX) {
            return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
        }
        uint16_t copied = 0U;
        int rc = ble_hs_mbuf_to_flat(ctxt->om, s_echo_buf, FG_GATT_ECHO_MAX, &copied);
        if (rc != 0) {
            return BLE_ATT_ERR_UNLIKELY;
        }
        s_echo_len = copied;
        s_srv_writes++;
        if (conn_handle != BLE_HS_CONN_HANDLE_NONE && s_echo_val_handle != 0U) {
            (void)ble_gatts_notify(conn_handle, s_echo_val_handle);
        }
        return 0;
    }
    return BLE_ATT_ERR_UNLIKELY;
}

static int status_access_cb(uint16_t conn_handle, uint16_t attr_handle,
                            struct ble_gatt_access_ctxt *ctxt, void *arg)
{
    (void)conn_handle;
    (void)attr_handle;
    (void)arg;
    if (ctxt->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        s_srv_reads++;
        char msg[40];
        int n = snprintf(msg, sizeof(msg), "unified-rc1-0 pwr=%d", (int)s_status_pwr_dbm);
        if (n < 0) n = 0;
        if ((size_t)n >= sizeof(msg)) n = (int)(sizeof(msg) - 1U);
        int rc = os_mbuf_append(ctxt->om, msg, (uint16_t)n);
        return (rc == 0) ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    return BLE_ATT_ERR_UNLIKELY;
}

static const struct ble_gatt_svc_def k_fg_gatt_svcs[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &k_svc_uuid.u,
        .characteristics = (struct ble_gatt_chr_def[]) {
            {
                .uuid = &k_echo_uuid.u,
                .access_cb = echo_access_cb,
                .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_NOTIFY,
                .val_handle = &s_echo_val_handle,
            },
            {
                .uuid = &k_status_uuid.u,
                .access_cb = status_access_cb,
                .flags = BLE_GATT_CHR_F_READ,
            },
            { 0 },
        },
    },
    { 0 },
};

static int register_fg_gatt_svcs(void)
{
    int rc = ble_gatts_count_cfg(k_fg_gatt_svcs);
    if (rc != 0) return rc;
    return ble_gatts_add_svcs(k_fg_gatt_svcs);
}

static int srv_gap_event_cb(struct ble_gap_event *event, void *arg)
{
    (void)arg;
    switch (event->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (event->connect.status == 0) {
            s_srv_conn_handle = event->connect.conn_handle;
            s_srv_connected = true;
            (void)fg_tx_power_apply_ble_conn(NULL);
        }
        break;
    case BLE_GAP_EVENT_DISCONNECT:
        s_srv_conn_handle = BLE_HS_CONN_HANDLE_NONE;
        s_srv_done = true;
        break;
    case BLE_GAP_EVENT_ADV_COMPLETE:
        s_srv_done = true;
        break;
    default:
        break;
    }
    return 0;
}

bool ble_gatt_is_enabled(void)
{
    return true;
}

bool ble_gatt_selftest(ble_gatt_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    out->gatt_built = true;

    fg_tx_gate_snapshot_t snap;
    fg_tx_gate_save(&snap);

    uint32_t lease_id = 0U;
    if (radio_hal_acquire(RADIO_OWNER_BLE_RX, &lease_id, "UBLE_GATT_ST") != ESP_OK) {
        out->guard = radio_hal_check_guard(true);
        fg_tx_gate_restore(&snap);
        return false;
    }

    fg_ble_prepare_sync_sem();
    if (nimble_port_init() == ESP_OK) {
        out->init_ok = true;
        out->svcs_ok = (register_fg_gatt_svcs() == 0);
        ble_hs_cfg.sync_cb = fg_ble_on_sync_cb;
        nimble_port_freertos_init(fg_ble_host_task);
        if (xSemaphoreTake(fg_ble_sync_sem, pdMS_TO_TICKS(3000)) == pdTRUE) {
            int8_t pwr = 0;
            if (fg_tx_power_apply_ble(&pwr) == ESP_OK) {
                out->power_ok = true;
                out->ble_pwr_dbm = pwr;
            }
        }
        (void)nimble_port_stop();
        vTaskDelay(pdMS_TO_TICKS(10));
        (void)nimble_port_deinit();
    }

    out->guard = radio_hal_check_guard(true);
    out->ok = out->init_ok && out->svcs_ok && out->power_ok && out->guard.all_ok;
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, out->ok, "gatt_selftest");
    fg_tx_gate_restore(&snap);
    return out->ok;
}

esp_err_t ble_gatt_server_run(uint32_t duration_ms, ble_gatt_srv_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->duration_ms = duration_ms;
    out->step = "validate";

    if (duration_ms < 1000U || duration_ms > 30000U) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (!fg_tx_gate_check(FG_TX_SCOPE_BLE_GATT)) {
        out->step = "tx_gate";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    uint32_t lease_id = 0U;
    esp_err_t err = radio_hal_acquire(RADIO_OWNER_BLE_RX, &lease_id, "UBLE_GATT_SRV");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->err = err;
        return err;
    }
    out->lease_id = lease_id;

    s_echo_len = 0U;
    s_srv_writes = 0U;
    s_srv_reads = 0U;
    s_srv_connected = false;
    s_srv_done = false;
    s_srv_conn_handle = BLE_HS_CONN_HANDLE_NONE;

    fg_ble_prepare_sync_sem();
    esp_err_t first_err = nimble_port_init();
    const char *first_step = "nimble_init";
    bool started = false;
    int64_t t0 = esp_timer_get_time();

    if (first_err == ESP_OK) {
        if (register_fg_gatt_svcs() != 0) {
            first_err = ESP_FAIL;
            first_step = "gatt_svcs";
            (void)nimble_port_deinit();
            goto done;
        }
        ble_hs_cfg.sync_cb = fg_ble_on_sync_cb;
        nimble_port_freertos_init(fg_ble_host_task);
        started = true;

        if (xSemaphoreTake(fg_ble_sync_sem, pdMS_TO_TICKS(3000)) != pdTRUE) {
            first_err = ESP_ERR_TIMEOUT;
            first_step = "ble_sync_timeout";
            goto teardown;
        }

        int8_t actual_pwr = 0;
        first_err = fg_tx_power_apply_ble(&actual_pwr);
        if (first_err != ESP_OK) {
            first_step = "tx_power";
            goto teardown;
        }
        s_status_pwr_dbm = actual_pwr;
        out->ble_pwr_dbm = actual_pwr;

        if (!fg_tx_gate_check(FG_TX_SCOPE_BLE_GATT)) {
            first_err = ESP_ERR_INVALID_STATE;
            first_step = "tx_gate";
            goto teardown;
        }

        static const char k_name[] = "FG-GATT-LAB";
        struct ble_hs_adv_fields fields;
        memset(&fields, 0, sizeof(fields));
        /* Primary ADV: flags (3 B) + 128-bit svc UUID (18 B) = 21 B <= 31 B limit. */
        fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
        fields.uuids128 = (ble_uuid128_t *)&k_svc_uuid;
        fields.num_uuids128 = 1;
        fields.uuids128_is_complete = 1;

        int arc = ble_gap_adv_set_fields(&fields);
        if (arc != 0) {
            ESP_LOGW("ble_gatt", "ble_gap_adv_set_fields rc=%d", arc);
            first_err = arc;
            first_step = "adv_set_fields";
            goto teardown;
        }

        /* Scan response: complete name (13 B) <= 31 B limit. */
        struct ble_hs_adv_fields rsp_fields;
        memset(&rsp_fields, 0, sizeof(rsp_fields));
        rsp_fields.name = (const uint8_t *)k_name;
        rsp_fields.name_len = (uint8_t)(sizeof(k_name) - 1U);
        rsp_fields.name_is_complete = 1;

        arc = ble_gap_adv_rsp_set_fields(&rsp_fields);
        if (arc != 0) {
            ESP_LOGW("ble_gatt", "ble_gap_adv_rsp_set_fields rc=%d", arc);
            first_err = arc;
            first_step = "adv_rsp_set_fields";
            goto teardown;
        }

        struct ble_gap_adv_params adv_params;
        memset(&adv_params, 0, sizeof(adv_params));
        adv_params.conn_mode = BLE_GAP_CONN_MODE_UND;
        adv_params.disc_mode = BLE_GAP_DISC_MODE_GEN;
        adv_params.itvl_min = BLE_GAP_ADV_ITVL_MS(100);
        adv_params.itvl_max = BLE_GAP_ADV_ITVL_MS(150);

        arc = ble_gap_adv_start(fg_ble_own_addr_type, NULL, (int32_t)duration_ms,
                                &adv_params, srv_gap_event_cb, NULL);
        if (arc != 0) {
            ESP_LOGW("ble_gatt", "ble_gap_adv_start rc=%d", arc);
            first_err = arc;
            first_step = "adv_start";
            goto teardown;
        }

        int64_t deadline_us = esp_timer_get_time() + (int64_t)duration_ms * 1000LL;
        while (!s_srv_done && esp_timer_get_time() < deadline_us) {
            vTaskDelay(pdMS_TO_TICKS(25));
        }

        (void)ble_gap_adv_stop();
        if (s_srv_conn_handle != BLE_HS_CONN_HANDLE_NONE) {
            (void)ble_gap_terminate(s_srv_conn_handle, BLE_ERR_REM_USER_CONN_TERM);
            vTaskDelay(pdMS_TO_TICKS(50));
        }
        first_err = ESP_OK;
        first_step = "ok";
    }

teardown:
    if (started) {
        (void)nimble_port_stop();
        vTaskDelay(pdMS_TO_TICKS(10));
        (void)nimble_port_deinit();
    }
done:
    out->elapsed_us = esp_timer_get_time() - t0;
    out->connected = s_srv_connected;
    out->writes = s_srv_writes;
    out->reads = s_srv_reads;
    out->guard = radio_hal_check_guard(true);
    out->step = first_step;
    out->err = first_err;
    out->ok = (first_err == ESP_OK);
    if (!out->ok && strcmp(first_step, "tx_gate") != 0) {
        fg_tx_gate_disarm("fault");
    }
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, out->ok, first_step);
    return first_err;
}

typedef struct {
    SemaphoreHandle_t done;
    uint16_t conn_handle;
    uint16_t svc_start;
    uint16_t svc_end;
    uint16_t chr_handle;
    bool connected;
    bool svc_found;
    bool chr_found;
    bool wrote;
    bool read_ok;
    uint8_t rx_buf[FG_GATT_ECHO_MAX];
    uint16_t rx_len;
    int status;
} gatt_cli_ctx_t;

static gatt_cli_ctx_t s_cli;
static StaticSemaphore_t s_cli_sem_buf;

static int cli_read_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                       struct ble_gatt_attr *attr, void *arg)
{
    (void)conn_handle;
    (void)arg;
    if (error->status == 0 && attr != NULL && attr->om != NULL) {
        uint16_t copied = 0U;
        if (ble_hs_mbuf_to_flat(attr->om, s_cli.rx_buf, FG_GATT_ECHO_MAX, &copied) == 0) {
            s_cli.rx_len = copied;
            s_cli.read_ok = true;
        }
    }
    s_cli.status = error->status;
    xSemaphoreGive(s_cli.done);
    return 0;
}

static int cli_write_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                        struct ble_gatt_attr *attr, void *arg)
{
    (void)conn_handle;
    (void)attr;
    (void)arg;
    if (error->status == 0) {
        s_cli.wrote = true;
    }
    s_cli.status = error->status;
    xSemaphoreGive(s_cli.done);
    return 0;
}

static int cli_disc_chr_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                           const struct ble_gatt_chr *chr, void *arg)
{
    (void)conn_handle;
    (void)arg;
    if (error->status == 0 && chr != NULL) {
        s_cli.chr_handle = chr->val_handle;
        s_cli.chr_found = true;
        return 0;
    }
    if (error->status == BLE_HS_EDONE) {
        s_cli.status = 0;
        xSemaphoreGive(s_cli.done);
    } else if (error->status != 0) {
        s_cli.status = error->status;
        xSemaphoreGive(s_cli.done);
    }
    return 0;
}

static int cli_disc_svc_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                           const struct ble_gatt_svc *svc, void *arg)
{
    (void)conn_handle;
    (void)arg;
    if (error->status == 0 && svc != NULL) {
        s_cli.svc_start = svc->start_handle;
        s_cli.svc_end = svc->end_handle;
        s_cli.svc_found = true;
        return 0;
    }
    if (error->status == BLE_HS_EDONE) {
        s_cli.status = 0;
        xSemaphoreGive(s_cli.done);
    } else if (error->status != 0) {
        s_cli.status = error->status;
        xSemaphoreGive(s_cli.done);
    }
    return 0;
}

static int cli_gap_event_cb(struct ble_gap_event *event, void *arg)
{
    (void)arg;
    if (event->type == BLE_GAP_EVENT_CONNECT) {
        if (event->connect.status == 0) {
            s_cli.conn_handle = event->connect.conn_handle;
            s_cli.connected = true;
            (void)fg_tx_power_apply_ble_conn(NULL);
        }
        s_cli.status = event->connect.status;
        xSemaphoreGive(s_cli.done);
    } else if (event->type == BLE_GAP_EVENT_DISCONNECT) {
        s_cli.conn_handle = BLE_HS_CONN_HANDLE_NONE;
    }
    return 0;
}

esp_err_t ble_gatt_client_ping(const uint8_t addr[6], uint8_t addr_type,
                               uint32_t timeout_ms, const char *msg,
                               ble_gatt_cli_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->step = "validate";

    size_t msg_len = (msg != NULL) ? strlen(msg) : 0U;
    if (addr == NULL || timeout_ms < 1000U || timeout_ms > 15000U || msg_len > 32U) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (!fg_tx_gate_check(FG_TX_SCOPE_BLE_GATT)) {
        out->step = "tx_gate";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    uint32_t lease_id = 0U;
    esp_err_t err = radio_hal_acquire(RADIO_OWNER_BLE_RX, &lease_id, "UBLE_GATT_CLI");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->err = err;
        return err;
    }
    out->lease_id = lease_id;

    memset(&s_cli, 0, sizeof(s_cli));
    s_cli.conn_handle = BLE_HS_CONN_HANDLE_NONE;
    s_cli.done = xSemaphoreCreateBinaryStatic(&s_cli_sem_buf);

    fg_ble_prepare_sync_sem();
    esp_err_t first_err = nimble_port_init();
    const char *first_step = "nimble_init";
    bool started = false;
    int64_t t0 = esp_timer_get_time();

    if (first_err == ESP_OK) {
        ble_hs_cfg.sync_cb = fg_ble_on_sync_cb;
        nimble_port_freertos_init(fg_ble_host_task);
        started = true;

        if (xSemaphoreTake(fg_ble_sync_sem, pdMS_TO_TICKS(3000)) != pdTRUE) {
            first_err = ESP_ERR_TIMEOUT;
            first_step = "ble_sync_timeout";
            goto teardown;
        }
        int8_t actual_pwr = 0;
        first_err = fg_tx_power_apply_ble(&actual_pwr);
        if (first_err != ESP_OK) {
            first_step = "tx_power";
            goto teardown;
        }
        out->ble_pwr_dbm = actual_pwr;

        if (!fg_tx_gate_check(FG_TX_SCOPE_BLE_GATT)) {
            first_err = ESP_ERR_INVALID_STATE;
            first_step = "tx_gate";
            goto teardown;
        }

        ble_addr_t peer = {.type = addr_type};
        memcpy(peer.val, addr, 6U);
        (void)xSemaphoreTake(s_cli.done, 0);
        if (ble_gap_connect(fg_ble_own_addr_type, &peer, (int32_t)timeout_ms,
                            NULL, cli_gap_event_cb, NULL) != 0) {
            first_err = ESP_FAIL;
            first_step = "connect_start";
            goto teardown;
        }
        if (xSemaphoreTake(s_cli.done, pdMS_TO_TICKS(timeout_ms + 500U)) != pdTRUE ||
            !s_cli.connected) {
            (void)ble_gap_conn_cancel();
            first_err = ESP_ERR_TIMEOUT;
            first_step = "connect_timeout";
            goto teardown;
        }

        (void)xSemaphoreTake(s_cli.done, 0);
        if (ble_gattc_disc_svc_by_uuid(s_cli.conn_handle, &k_svc_uuid.u,
                                       cli_disc_svc_cb, NULL) != 0 ||
            xSemaphoreTake(s_cli.done, pdMS_TO_TICKS(3000)) != pdTRUE ||
            !s_cli.svc_found) {
            first_err = ESP_FAIL;
            first_step = "disc_svc";
            goto disc;
        }

        (void)xSemaphoreTake(s_cli.done, 0);
        if (ble_gattc_disc_chrs_by_uuid(s_cli.conn_handle, s_cli.svc_start, s_cli.svc_end,
                                        &k_echo_uuid.u, cli_disc_chr_cb, NULL) != 0 ||
            xSemaphoreTake(s_cli.done, pdMS_TO_TICKS(3000)) != pdTRUE ||
            !s_cli.chr_found) {
            first_err = ESP_FAIL;
            first_step = "disc_chr";
            goto disc;
        }

        if (msg_len > 0U) {
            (void)xSemaphoreTake(s_cli.done, 0);
            if (ble_gattc_write_flat(s_cli.conn_handle, s_cli.chr_handle,
                                     msg, (uint16_t)msg_len, cli_write_cb, NULL) != 0 ||
                xSemaphoreTake(s_cli.done, pdMS_TO_TICKS(3000)) != pdTRUE ||
                !s_cli.wrote) {
                first_err = ESP_FAIL;
                first_step = "gatt_write";
                goto disc;
            }
        }

        (void)xSemaphoreTake(s_cli.done, 0);
        if (ble_gattc_read(s_cli.conn_handle, s_cli.chr_handle, cli_read_cb, NULL) != 0 ||
            xSemaphoreTake(s_cli.done, pdMS_TO_TICKS(3000)) != pdTRUE ||
            !s_cli.read_ok) {
            first_err = ESP_FAIL;
            first_step = "gatt_read";
            goto disc;
        }

        if (msg_len > 0U) {
            out->echo_match = (s_cli.rx_len == msg_len) &&
                              (memcmp(s_cli.rx_buf, msg, msg_len) == 0);
        }
        first_err = ESP_OK;
        first_step = "ok";

disc:
        if (s_cli.conn_handle != BLE_HS_CONN_HANDLE_NONE) {
            (void)ble_gap_terminate(s_cli.conn_handle, BLE_ERR_REM_USER_CONN_TERM);
            vTaskDelay(pdMS_TO_TICKS(50));
        }
    }

teardown:
    if (started) {
        (void)nimble_port_stop();
        vTaskDelay(pdMS_TO_TICKS(10));
        (void)nimble_port_deinit();
    }
    out->elapsed_us = esp_timer_get_time() - t0;
    out->connected = s_cli.connected;
    out->svc_found = s_cli.svc_found;
    out->chr_found = s_cli.chr_found;
    out->wrote = s_cli.wrote;
    out->read_ok = s_cli.read_ok;
    out->read_len = s_cli.rx_len;
    out->guard = radio_hal_check_guard(true);
    out->step = first_step;
    out->err = first_err;
    out->ok = (first_err == ESP_OK);
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, out->ok, first_step);
    return first_err;
}

#else /* GATT disabled (rx_only or observer-only BLE) */

bool ble_gatt_is_enabled(void)
{
    return false;
}

bool ble_gatt_selftest(ble_gatt_selftest_t *out)
{
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->guard = radio_hal_check_guard(true);
    }
    return false;
}

esp_err_t ble_gatt_server_run(uint32_t duration_ms, ble_gatt_srv_result_t *out)
{
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->duration_ms = duration_ms;
        out->step = "tx_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

esp_err_t ble_gatt_client_ping(const uint8_t addr[6], uint8_t addr_type,
                               uint32_t timeout_ms, const char *msg,
                               ble_gatt_cli_result_t *out)
{
    (void)addr; (void)addr_type; (void)timeout_ms; (void)msg;
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->step = "tx_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

#endif
