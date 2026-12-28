/*
 * FlipperGotchi Radio OS — Standard BLE bidirectional GATT Server & Client (TX-D).
 *
 * FlipperGotchi Lab GATT Service: f9a00001-4647-4c41-4200-000000000001
 *   ECHO   (...0002): Encrypted (+MITM auth by default) Read / Write / Notify (<= 64 B)
 *   STATUS (...0003): Encrypted (+MITM auth by default) Read ("unified-rc1-2 pwr=<dbm> sec=<mitm|enc>")
 *
 * Hardening (RC1-1):
 * - Enforces 128-bit encrypted (and MITM-authenticated by default) access at BOTH
 *   the NimBLE ATT layer (min_key_size=16, *_ENC / *_AUTHEN) and inside access/subscribe callbacks.
 * - Counts and reports unauthenticated/failed-auth rejections (`unauth_rejects`).
 * - Propagates ALL BLE TX power errors (DEFAULT/ADV/SCAN/INIT and per-handle CONN)
 *   fail-closed: immediately disconnects, stops advertising, disarms gate, and releases RF arbiter.
 * - Polls fg_tx_gate_poll_active() continuously throughout Server and Client lifetimes.
 * - Verifies structured `FGECHO seq=<n> crc=<8hex> data=<payload>` / `FGACK` integrity.
 * - Never logs or echoes peer MAC addresses.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "ble_rx.h"

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "esp_log.h"
#include "esp_random.h"
#include "esp_rom_crc.h"
#include "esp_timer.h"
#include "fg_fault_diag.h"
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
#include "host/ble_sm.h"
#include "host/ble_store.h"
#include "host/ble_uuid.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"

/* Shared NimBLE host lifecycle helpers from ble_rx.c (stack StaticSemaphore_t, 0 B .bss). */
extern uint8_t fg_ble_own_addr_type;
extern int fg_ble_get_reset_reason(void);
extern bool fg_ble_host_start_and_sync(StaticSemaphore_t *sync_buf,
                                       StaticSemaphore_t *exit_buf,
                                       SemaphoreHandle_t *exit_sem_out,
                                       uint32_t sync_timeout_ms);
extern esp_err_t fg_ble_cancel_disc_bounded(uint32_t timeout_ms, fg_svc_id_t svc, uint32_t lease_id);
extern esp_err_t fg_ble_stop_adv_bounded(uint32_t timeout_ms, fg_svc_id_t svc, uint32_t lease_id);
extern esp_err_t fg_ble_cancel_conn_bounded(uint32_t timeout_ms, fg_svc_id_t svc, uint32_t lease_id);
extern esp_err_t fg_ble_terminate_conn_bounded(uint16_t conn_handle, uint8_t reason,
                                               volatile bool *disconnected_flag,
                                               uint32_t timeout_ms, fg_svc_id_t svc,
                                               uint32_t lease_id);
extern esp_err_t fg_ble_host_stop_and_deinit(SemaphoreHandle_t exit_sem, bool synced_ok,
                                             fg_svc_id_t svc, uint32_t lease_id);

#define FG_GATT_ECHO_MAX           64U
#define FG_GATT_SRV_MIN_MS         1000U
#define FG_GATT_SRV_MAX_MS         45000U  /* Strictly inside UTX_ARM 60000 ms cap. */
#define FG_GATT_AUTH_TIMEOUT_US    8000000LL
#define FG_GATT_ADV_RESTART_MIN_US 500000LL
#define FG_GATT_POLL_STEP_MS       25U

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

typedef struct {
    uint8_t echo_buf[FG_GATT_ECHO_MAX];
    uint16_t echo_len;
    volatile uint16_t conn_handle;
    int8_t status_pwr_dbm;
    bool require_mitm;
    uint32_t passkey;
    volatile bool connected;
    volatile bool ever_connected;
    volatile bool authenticated;
    volatile bool notify_enabled;
    volatile bool peer_disconnected;
    volatile bool auth_disconnected;
    volatile bool restart_adv_pending;
    volatile bool done;
    volatile esp_err_t pwr_err;
    volatile int64_t conn_ts_us;
    volatile uint32_t conn_rejects_start;
    volatile uint32_t unauth_rejects;
    volatile uint32_t writes;
    volatile uint32_t reads;
    volatile uint32_t notifies;
    volatile uint32_t rx_pkts;
    volatile uint32_t tx_pkts;
    volatile uint32_t rx_bytes;
    volatile uint32_t tx_bytes;
    volatile uint32_t crc_err;
} gatt_srv_ctx_t;

static uint16_t s_echo_val_handle = 0U;
static gatt_srv_ctx_t *s_srv = NULL;

static int gatt_check_sec_policy(const struct ble_gap_sec_state *sec, bool require_mitm)
{
    if (sec == NULL || !sec->encrypted) {
        return BLE_ATT_ERR_INSUFFICIENT_AUTHEN;
    }
    if (require_mitm && !sec->authenticated) {
        return BLE_ATT_ERR_INSUFFICIENT_AUTHEN;
    }
    if (sec->key_size < 16U) {
        return BLE_ATT_ERR_INSUFFICIENT_KEY_SZ;
    }
    return 0;
}

static int gatt_verify_conn_access(uint16_t conn_handle, bool require_mitm)
{
    if (conn_handle == BLE_HS_CONN_HANDLE_NONE) {
        return BLE_ATT_ERR_INSUFFICIENT_AUTHEN;
    }
    struct ble_gap_conn_desc desc;
    if (ble_gap_conn_find(conn_handle, &desc) != 0) {
        return BLE_ATT_ERR_INSUFFICIENT_AUTHEN;
    }
    return gatt_check_sec_policy(&desc.sec_state, require_mitm);
}

static void configure_nimble_sm(bool require_mitm, bool is_client)
{
    ble_hs_cfg.sm_sc = 1;
    ble_hs_cfg.sm_bonding = 1;
    ble_hs_cfg.sm_our_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
    ble_hs_cfg.sm_their_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
    if (require_mitm) {
        ble_hs_cfg.sm_mitm = 1;
        ble_hs_cfg.sm_io_cap = is_client ? BLE_SM_IO_CAP_KEYBOARD_ONLY : BLE_SM_IO_CAP_DISP_ONLY;
    } else {
        ble_hs_cfg.sm_mitm = 0;
        ble_hs_cfg.sm_io_cap = BLE_SM_IO_CAP_NO_IO;
    }
}

/* Parse "FGECHO seq=<u32> crc=<8hex> data=<payload>" and verify IEEE CRC32. */
static bool parse_fgecho_payload(const uint8_t *buf, uint16_t len,
                                 bool *is_fgecho_out, bool *crc_ok_out,
                                 uint32_t *seq_out, uint32_t *crc_out,
                                 char *data_out, size_t data_cap)
{
    *is_fgecho_out = false;
    *crc_ok_out = false;
    *seq_out = 0U;
    *crc_out = 0U;
    if (data_cap > 0U) data_out[0] = '\0';

    if (len < 7U || memcmp(buf, "FGECHO ", 7U) != 0) {
        return false;
    }
    *is_fgecho_out = true;

    char tmp[FG_GATT_ECHO_MAX + 1U];
    uint16_t n = (len < FG_GATT_ECHO_MAX) ? len : FG_GATT_ECHO_MAX;
    memcpy(tmp, buf, n);
    tmp[n] = '\0';
    while (n > 0U && (tmp[n - 1U] == '\r' || tmp[n - 1U] == '\n')) {
        tmp[--n] = '\0';
    }

    const char *p_seq = strstr(tmp, "seq=");
    const char *p_crc = strstr(tmp, "crc=");
    const char *p_data = strstr(tmp, "data=");
    if (p_seq == NULL || p_crc == NULL || p_data == NULL) {
        return true;
    }
    char *end = NULL;
    unsigned long seq = strtoul(p_seq + 4, &end, 10);
    if (end == p_seq + 4) {
        return true;
    }
    unsigned long crc = strtoul(p_crc + 4, &end, 16);
    if (end == p_crc + 4) {
        return true;
    }
    const char *payload = p_data + 5;
    size_t plen = strlen(payload);
    uint32_t calc = esp_rom_crc32_le(0U, (const uint8_t *)payload, (uint32_t)plen);
    *seq_out = (uint32_t)seq;
    *crc_out = calc;
    if (data_cap > 0U) {
        size_t copy = (plen < data_cap - 1U) ? plen : (data_cap - 1U);
        memcpy(data_out, payload, copy);
        data_out[copy] = '\0';
    }
    *crc_ok_out = (calc == (uint32_t)crc);
    return true;
}

static bool verify_fgack_payload(const uint8_t *buf, uint16_t len,
                                 uint32_t expect_seq, const char *expect_data,
                                 uint32_t expect_crc)
{
    if (buf == NULL || len < 6U || expect_data == NULL) {
        return false;
    }
    char tmp[FG_GATT_ECHO_MAX + 1U];
    uint16_t n = (len < FG_GATT_ECHO_MAX) ? len : FG_GATT_ECHO_MAX;
    memcpy(tmp, buf, n);
    tmp[n] = '\0';
    while (n > 0U && (tmp[n - 1U] == '\r' || tmp[n - 1U] == '\n')) {
        tmp[--n] = '\0';
    }
    if (strncmp(tmp, "FGACK ", 6U) != 0) {
        return false;
    }
    const char *p_seq = strstr(tmp, "seq=");
    const char *p_crc = strstr(tmp, "crc=");
    const char *p_data = strstr(tmp, "data=");
    if (p_seq == NULL || p_crc == NULL || p_data == NULL) {
        return false;
    }
    unsigned long seq = strtoul(p_seq + 4, NULL, 10);
    unsigned long crc = strtoul(p_crc + 4, NULL, 16);
    const char *payload = p_data + 5;
    uint32_t calc = esp_rom_crc32_le(0U, (const uint8_t *)payload, (uint32_t)strlen(payload));
    return (seq == expect_seq) && ((uint32_t)crc == expect_crc) &&
           (calc == expect_crc) && (strcmp(payload, expect_data) == 0);
}

static int echo_access_cb(uint16_t conn_handle, uint16_t attr_handle,
                          struct ble_gatt_access_ctxt *ctxt, void *arg)
{
    (void)attr_handle;
    (void)arg;

    gatt_srv_ctx_t *srv = s_srv;
    if (srv == NULL) {
        return BLE_ATT_ERR_UNLIKELY;
    }
    if (!fg_tx_gate_is_armed()) {
        return BLE_ATT_ERR_INSUFFICIENT_AUTHOR;
    }
    int sec_rc = gatt_verify_conn_access(conn_handle, srv->require_mitm);
    if (sec_rc != 0) {
        srv->unauth_rejects++;
        return sec_rc;
    }

    if (ctxt->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        srv->reads++;
        srv->tx_pkts++;
        srv->tx_bytes += srv->echo_len;
        int rc = os_mbuf_append(ctxt->om, srv->echo_buf, srv->echo_len);
        return (rc == 0) ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    if (ctxt->op == BLE_GATT_ACCESS_OP_WRITE_CHR) {
        uint16_t om_len = OS_MBUF_PKTLEN(ctxt->om);
        if (om_len > FG_GATT_ECHO_MAX) {
            return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
        }
        uint8_t rx_tmp[FG_GATT_ECHO_MAX];
        uint16_t copied = 0U;
        int rc = ble_hs_mbuf_to_flat(ctxt->om, rx_tmp, FG_GATT_ECHO_MAX, &copied);
        if (rc != 0) {
            return BLE_ATT_ERR_UNLIKELY;
        }
        srv->rx_pkts++;
        srv->rx_bytes += copied;
        srv->writes++;

        bool is_fgecho = false;
        bool crc_ok = false;
        uint32_t seq = 0U;
        uint32_t crc = 0U;
        char payload[40];
        parse_fgecho_payload(rx_tmp, copied, &is_fgecho, &crc_ok, &seq, &crc,
                             payload, sizeof(payload));
        if (is_fgecho) {
            int n = 0;
            if (crc_ok) {
                n = snprintf((char *)srv->echo_buf, sizeof(srv->echo_buf),
                             "FGACK seq=%" PRIu32 " crc=%08" PRIx32 " rx=%" PRIu32 " data=%s",
                             seq, crc, (uint32_t)srv->rx_pkts, payload);
            } else {
                srv->crc_err++;
                n = snprintf((char *)srv->echo_buf, sizeof(srv->echo_buf),
                             "FGNACK seq=%" PRIu32 " err=crc", seq);
            }
            if (n < 0) n = 0;
            if ((size_t)n >= sizeof(srv->echo_buf)) n = (int)(sizeof(srv->echo_buf) - 1U);
            srv->echo_len = (uint16_t)n;
        } else {
            memcpy(srv->echo_buf, rx_tmp, copied);
            srv->echo_len = copied;
        }

        if (srv->authenticated && srv->notify_enabled &&
            conn_handle != BLE_HS_CONN_HANDLE_NONE && s_echo_val_handle != 0U) {
            struct os_mbuf *om = ble_hs_mbuf_from_flat(srv->echo_buf, srv->echo_len);
            if (om != NULL &&
                ble_gatts_notify_custom(conn_handle, s_echo_val_handle, om) == 0) {
                srv->notifies++;
                srv->tx_pkts++;
                srv->tx_bytes += srv->echo_len;
            }
        }
        return 0;
    }
    return BLE_ATT_ERR_UNLIKELY;
}

static int status_access_cb(uint16_t conn_handle, uint16_t attr_handle,
                            struct ble_gatt_access_ctxt *ctxt, void *arg)
{
    (void)attr_handle;
    (void)arg;

    gatt_srv_ctx_t *srv = s_srv;
    if (srv == NULL) {
        return BLE_ATT_ERR_UNLIKELY;
    }
    if (!fg_tx_gate_is_armed()) {
        return BLE_ATT_ERR_INSUFFICIENT_AUTHOR;
    }
    int sec_rc = gatt_verify_conn_access(conn_handle, srv->require_mitm);
    if (sec_rc != 0) {
        srv->unauth_rejects++;
        return sec_rc;
    }

    if (ctxt->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        srv->reads++;
        char msg[48];
        int n = snprintf(msg, sizeof(msg), "unified-rc1-2 pwr=%d sec=%s",
                         (int)srv->status_pwr_dbm, srv->require_mitm ? "mitm" : "enc");
        if (n < 0) n = 0;
        if ((size_t)n >= sizeof(msg)) n = (int)(sizeof(msg) - 1U);
        srv->tx_pkts++;
        srv->tx_bytes += (uint32_t)n;
        int rc = os_mbuf_append(ctxt->om, msg, (uint16_t)n);
        return (rc == 0) ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    return BLE_ATT_ERR_UNLIKELY;
}

/* MITM-authenticated + 128-bit encrypted characteristic & service tables (Flash .rodata). */
static const struct ble_gatt_chr_def k_fg_gatt_chrs_mitm[] = {
    {
        .uuid = &k_echo_uuid.u,
        .access_cb = echo_access_cb,
        .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_NOTIFY |
                 BLE_GATT_CHR_F_READ_ENC | BLE_GATT_CHR_F_WRITE_ENC |
                 BLE_GATT_CHR_F_NOTIFY_INDICATE_ENC |
                 BLE_GATT_CHR_F_READ_AUTHEN | BLE_GATT_CHR_F_WRITE_AUTHEN |
                 BLE_GATT_CHR_F_NOTIFY_INDICATE_AUTHEN,
        .min_key_size = 16U,
        .val_handle = &s_echo_val_handle,
    },
    {
        .uuid = &k_status_uuid.u,
        .access_cb = status_access_cb,
        .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_READ_ENC |
                 BLE_GATT_CHR_F_READ_AUTHEN,
        .min_key_size = 16U,
    },
    { 0 },
};

static const struct ble_gatt_svc_def k_fg_gatt_svcs_mitm[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &k_svc_uuid.u,
        .characteristics = k_fg_gatt_chrs_mitm,
    },
    { 0 },
};

/* LE Secure Connections 128-bit encrypted characteristic & service tables (Flash .rodata). */
static const struct ble_gatt_chr_def k_fg_gatt_chrs_enc[] = {
    {
        .uuid = &k_echo_uuid.u,
        .access_cb = echo_access_cb,
        .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_NOTIFY |
                 BLE_GATT_CHR_F_READ_ENC | BLE_GATT_CHR_F_WRITE_ENC |
                 BLE_GATT_CHR_F_NOTIFY_INDICATE_ENC,
        .min_key_size = 16U,
        .val_handle = &s_echo_val_handle,
    },
    {
        .uuid = &k_status_uuid.u,
        .access_cb = status_access_cb,
        .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_READ_ENC,
        .min_key_size = 16U,
    },
    { 0 },
};

static const struct ble_gatt_svc_def k_fg_gatt_svcs_enc[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &k_svc_uuid.u,
        .characteristics = k_fg_gatt_chrs_enc,
    },
    { 0 },
};

static int register_fg_gatt_svcs(bool require_mitm)
{
    const struct ble_gatt_svc_def *svcs = require_mitm ? k_fg_gatt_svcs_mitm : k_fg_gatt_svcs_enc;
    int rc = ble_gatts_count_cfg(svcs);
    if (rc != 0) return rc;
    return ble_gatts_add_svcs(svcs);
}

static void gatt_request_terminate_checked(uint16_t conn_handle, uint8_t reason, const char *ctx)
{
    int trc = ble_gap_terminate(conn_handle, reason);
    if (trc != 0 && trc != BLE_HS_ENOTCONN && trc != BLE_HS_EALREADY) {
        ESP_LOGW("ble_gatt", "%s terminate(hdl=%u) rc=%d",
                 ctx ? ctx : "gatt", (unsigned)conn_handle, trc);
    }
}

static int srv_gap_event_cb(struct ble_gap_event *event, void *arg)
{
    (void)arg;
    gatt_srv_ctx_t *srv = s_srv;
    if (srv == NULL) {
        return 0;
    }
    switch (event->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (event->connect.status == 0) {
            if (srv->done) {
                gatt_request_terminate_checked(event->connect.conn_handle,
                                               BLE_ERR_REM_USER_CONN_TERM, "srv_late_conn");
                return 0;
            }
            srv->conn_handle = event->connect.conn_handle;
            srv->connected = true;
            srv->ever_connected = true;
            srv->authenticated = false;
            srv->notify_enabled = false;
            srv->restart_adv_pending = false;
            srv->conn_rejects_start = srv->unauth_rejects;
            srv->conn_ts_us = esp_timer_get_time();

            /* Fail-closed connection TX power enforcement: never log-and-continue. */
            int8_t conn_pwr = 0;
            esp_err_t perr = fg_tx_power_apply_ble_conn_handle(event->connect.conn_handle, &conn_pwr);
            if (perr != ESP_OK) {
                srv->pwr_err = perr;
                srv->done = true;
                int trc = ble_gap_terminate(event->connect.conn_handle, BLE_ERR_REM_USER_CONN_TERM);
                if (trc != 0 && trc != BLE_HS_ENOTCONN && trc != BLE_HS_EALREADY) {
                    ESP_LOGW("ble_gatt", "srv conn pwr terminate rc=%d", trc);
                }
                if (ble_gap_adv_active()) {
                    int arc = ble_gap_adv_stop();
                    if (arc != 0 && arc != BLE_HS_EALREADY) {
                        ESP_LOGW("ble_gatt", "srv conn pwr adv_stop rc=%d", arc);
                    }
                }
                fg_tx_gate_disarm("tx_power_fault");
                return 0;
            }
            srv->status_pwr_dbm = conn_pwr;
        } else if (!srv->done && !srv->authenticated && srv->pwr_err == ESP_OK) {
            /* Failed connection attempt stops advertising; request clean restart. */
            srv->restart_adv_pending = true;
        }
        break;

    case BLE_GAP_EVENT_ENC_CHANGE: {
        struct ble_gap_conn_desc desc;
        bool ok = (event->enc_change.status == 0) &&
                  (ble_gap_conn_find(event->enc_change.conn_handle, &desc) == 0) &&
                  (gatt_check_sec_policy(&desc.sec_state, srv->require_mitm) == 0);
        if (ok) {
            srv->authenticated = true;
        } else {
            srv->authenticated = false;
            srv->unauth_rejects++;
            gatt_request_terminate_checked(event->enc_change.conn_handle,
                                           BLE_ERR_AUTH_FAIL, "srv_enc_fail");
        }
        break;
    }

    case BLE_GAP_EVENT_PASSKEY_ACTION: {
        struct ble_sm_io pkey = {0};
        pkey.action = event->passkey.params.action;
        if (event->passkey.params.action == BLE_SM_IOACT_DISP) {
            pkey.passkey = srv->passkey;
            (void)ble_sm_inject_io(event->passkey.conn_handle, &pkey);
        } else if (event->passkey.params.action == BLE_SM_IOACT_NUMCMP) {
            pkey.numcmp_accept = (!srv->require_mitm) ? 1 : 0;
            (void)ble_sm_inject_io(event->passkey.conn_handle, &pkey);
        }
        break;
    }

    case BLE_GAP_EVENT_REPEAT_PAIRING: {
        struct ble_gap_conn_desc desc;
        if (ble_gap_conn_find(event->repeat_pairing.conn_handle, &desc) == 0) {
            (void)ble_store_util_delete_peer(&desc.peer_id_addr);
        }
        return BLE_GAP_REPEAT_PAIRING_RETRY;
    }

    case BLE_GAP_EVENT_SUBSCRIBE: {
        int sec_rc = gatt_verify_conn_access(event->subscribe.conn_handle, srv->require_mitm);
        if (sec_rc != 0) {
            srv->unauth_rejects++;
            srv->notify_enabled = false;
        } else if (event->subscribe.attr_handle == s_echo_val_handle) {
            srv->notify_enabled = (event->subscribe.cur_notify != 0);
        }
        break;
    }

    case BLE_GAP_EVENT_DISCONNECT:
        if (srv->connected && !srv->authenticated &&
            srv->unauth_rejects == srv->conn_rejects_start &&
            srv->pwr_err == ESP_OK) {
            /* Peer connected without completing authentication (e.g. ATT rejection). */
            srv->unauth_rejects++;
        }
        srv->conn_handle = BLE_HS_CONN_HANDLE_NONE;
        srv->connected = false;
        srv->notify_enabled = false;
        srv->peer_disconnected = true;
        if (srv->done || srv->pwr_err != ESP_OK || srv->authenticated) {
            if (srv->authenticated) {
                srv->auth_disconnected = true;
            }
            srv->done = true;
        } else {
            /* Unauthenticated probe disconnected: request adv restart from the main loop
             * so remaining window, TX gate/cancel, and TX power are re-verified fail-closed. */
            srv->restart_adv_pending = true;
        }
        break;

    case BLE_GAP_EVENT_ADV_COMPLETE:
        if (!srv->connected && !srv->restart_adv_pending) {
            srv->done = true;
        }
        break;

    default:
        break;
    }
    return 0;
}

static esp_err_t srv_start_connectable_adv(int32_t adv_duration_ms, const char **step_out)
{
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
        if (step_out != NULL) *step_out = "adv_set_fields";
        return ESP_FAIL;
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
        if (step_out != NULL) *step_out = "adv_rsp_set_fields";
        return ESP_FAIL;
    }

    struct ble_gap_adv_params adv_params;
    memset(&adv_params, 0, sizeof(adv_params));
    adv_params.conn_mode = BLE_GAP_CONN_MODE_UND;
    adv_params.disc_mode = BLE_GAP_DISC_MODE_GEN;
    adv_params.itvl_min = BLE_GAP_ADV_ITVL_MS(100);
    adv_params.itvl_max = BLE_GAP_ADV_ITVL_MS(150);

    arc = ble_gap_adv_start(fg_ble_own_addr_type, NULL, adv_duration_ms,
                            &adv_params, srv_gap_event_cb, NULL);
    if (arc != 0) {
        ESP_LOGW("ble_gatt", "ble_gap_adv_start rc=%d", arc);
        if (step_out != NULL) *step_out = "adv_start";
        return ESP_FAIL;
    }
    return ESP_OK;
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

    /* 1. Verify GATT authentication/encryption policy logic (zero RF). */
    struct ble_gap_sec_state s_none = {0};
    struct ble_gap_sec_state s_enc_only = { .encrypted = 1, .authenticated = 0, .key_size = 16 };
    struct ble_gap_sec_state s_weak = { .encrypted = 1, .authenticated = 1, .key_size = 7 };
    struct ble_gap_sec_state s_mitm = { .encrypted = 1, .authenticated = 1, .key_size = 16 };

    bool rej_none = (gatt_check_sec_policy(&s_none, true) == BLE_ATT_ERR_INSUFFICIENT_AUTHEN) &&
                    (gatt_check_sec_policy(&s_none, false) == BLE_ATT_ERR_INSUFFICIENT_AUTHEN);
    bool rej_unauth_mitm = (gatt_check_sec_policy(&s_enc_only, true) == BLE_ATT_ERR_INSUFFICIENT_AUTHEN);
    bool rej_weak = (gatt_check_sec_policy(&s_weak, true) == BLE_ATT_ERR_INSUFFICIENT_KEY_SZ);
    bool ok_enc = (gatt_check_sec_policy(&s_enc_only, false) == 0);
    bool ok_mitm = (gatt_check_sec_policy(&s_mitm, true) == 0);
    out->unauth_rejected = rej_none && rej_unauth_mitm && rej_weak;
    out->auth_policy_ok = out->unauth_rejected && ok_enc && ok_mitm;

    /* 2. Verify invalid conn-handle and idle-controller TX power calls fail closed cleanly. */
    int8_t dummy = 0;
    bool idle_invalid_ok = (fg_tx_power_apply_ble_conn_handle(0xFFFFU, &dummy) == ESP_ERR_INVALID_ARG);
    bool idle_state_ok = (fg_tx_power_apply_ble_conn_handle(0U, &dummy) == ESP_ERR_INVALID_STATE);
    bool enabled_invalid_ok = false;

    fg_tx_gate_snapshot_t snap;
    fg_tx_gate_save(&snap);

    if (fg_fault_is_rf_uncertain()) {
        out->guard = radio_hal_check_guard(true);
        fg_tx_gate_restore(&snap);
        return false;
    }

    uint32_t lease_id = 0U;
    if (radio_hal_acquire(RADIO_OWNER_BLE_RX, &lease_id, "UBLE_GATT_ST") != ESP_OK) {
        out->guard = radio_hal_check_guard(true);
        fg_tx_gate_restore(&snap);
        return false;
    }

    bool td_ok = true;
    fg_fault_set_stage(FG_SVC_SELFTEST, FG_STAGE_BLE_INIT, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, false);
    if (nimble_port_init() == ESP_OK) {
        out->init_ok = true;
        configure_nimble_sm(true, false);
        out->svcs_ok = (register_fg_gatt_svcs(true) == 0);
        StaticSemaphore_t sync_buf;
        StaticSemaphore_t exit_buf;
        SemaphoreHandle_t host_exit_sem = NULL;
        fg_fault_set_stage(FG_SVC_SELFTEST, FG_STAGE_BLE_SYNC, lease_id,
                           (uint8_t)RADIO_OWNER_BLE_RX, false);
        bool synced = fg_ble_host_start_and_sync(&sync_buf, &exit_buf, &host_exit_sem, 3000U);
        if (synced) {
            enabled_invalid_ok =
                (fg_tx_power_apply_ble_conn_handle(0xFFFFU, &dummy) == ESP_ERR_INVALID_ARG);
            int8_t pwr = 0;
            if (fg_tx_power_apply_ble(&pwr) == ESP_OK) {
                out->power_ok = true;
                out->ble_pwr_dbm = pwr;
            }
        }
        td_ok = (fg_ble_host_stop_and_deinit(host_exit_sem, synced, FG_SVC_SELFTEST, lease_id) == ESP_OK);
    }

    out->pwr_fail_closed_ok = idle_invalid_ok && idle_state_ok && enabled_invalid_ok;

    out->guard = radio_hal_check_guard(true);
    out->ok = out->init_ok && out->svcs_ok && out->power_ok && td_ok &&
              out->auth_policy_ok && out->pwr_fail_closed_ok && out->guard.all_ok;
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, out->ok, "gatt_selftest");
    fg_fault_set_idle();
    fg_tx_gate_restore(&snap);
    return out->ok;
}

esp_err_t ble_gatt_server_run_ex(uint32_t duration_ms, bool require_mitm,
                                 uint32_t passkey, bool passkey_provided,
                                 ble_gatt_passkey_cb_t pk_cb, void *pk_ctx,
                                 ble_gatt_srv_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->duration_ms = duration_ms;
    out->require_mitm = require_mitm;
    out->step = "validate";
    out->stop_reason = "fault";

    if (duration_ms < FG_GATT_SRV_MIN_MS || duration_ms > FG_GATT_SRV_MAX_MS ||
        (passkey_provided && passkey > 999999U)) {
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
    if (!fg_tx_gate_check(FG_TX_SCOPE_BLE_GATT)) {
        out->step = "tx_gate";
        out->stop_reason = "tx_gate";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    uint32_t lease_id = 0U;
    esp_err_t err = radio_hal_acquire(RADIO_OWNER_BLE_RX, &lease_id, "UBLE_GATT_SRV");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->stop_reason = "fault";
        out->err = err;
        return err;
    }
    out->lease_id = lease_id;

    gatt_srv_ctx_t srv;
    memset(&srv, 0, sizeof(srv));
    srv.conn_handle = BLE_HS_CONN_HANDLE_NONE;
    srv.status_pwr_dbm = FG_TX_PWR_BLE_DEFAULT_DBM;
    srv.require_mitm = require_mitm;
    srv.passkey = passkey_provided ? passkey : (esp_random() % 1000000U);
    srv.pwr_err = ESP_OK;
    s_srv = &srv;

    StaticSemaphore_t sync_buf;
    StaticSemaphore_t exit_buf;
    SemaphoreHandle_t host_exit_sem = NULL;
    fg_fault_set_stage(FG_SVC_BLE_GATT_SRV, FG_STAGE_BLE_INIT, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, true);
    esp_err_t first_err = nimble_port_init();
    const char *first_step = "nimble_init";
    const char *stop_reason = "fault";
    bool nimble_inited = (first_err == ESP_OK);
    bool synced = false;
    bool teardown_clean = true;
    int64_t t0 = esp_timer_get_time();

    if (nimble_inited) {
        configure_nimble_sm(require_mitm, false);
        if (register_fg_gatt_svcs(require_mitm) != 0) {
            first_err = ESP_FAIL;
            first_step = "gatt_svcs";
            stop_reason = "fault";
            goto teardown;
        }
        fg_fault_set_stage(FG_SVC_BLE_GATT_SRV, FG_STAGE_BLE_SYNC, lease_id,
                           (uint8_t)RADIO_OWNER_BLE_RX, true);
        synced = fg_ble_host_start_and_sync(&sync_buf, &exit_buf, &host_exit_sem, 3000U);
        if (!synced) {
            first_err = ESP_ERR_TIMEOUT;
            first_step = "ble_sync_timeout";
            stop_reason = "timeout";
            goto teardown;
        }

        int8_t actual_pwr = 0;
        first_err = fg_tx_power_apply_ble(&actual_pwr);
        if (first_err != ESP_OK) {
            first_step = "tx_power";
            stop_reason = "tx_power_fault";
            goto teardown;
        }
        srv.status_pwr_dbm = actual_pwr;
        out->ble_pwr_dbm = actual_pwr;

        const char *gate_reason = NULL;
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_GATT, &gate_reason)) {
            first_err = ESP_ERR_INVALID_STATE;
            first_step = "tx_gate";
            stop_reason = gate_reason ? gate_reason : "tx_gate";
            goto teardown;
        }

        if (require_mitm && pk_cb != NULL) {
            pk_cb(srv.passkey, pk_ctx);
        }

        const char *adv_step = "adv_start";
        first_err = srv_start_connectable_adv((int32_t)duration_ms, &adv_step);
        if (first_err != ESP_OK) {
            first_step = adv_step;
            stop_reason = "fault";
            goto teardown;
        }

        first_err = ESP_OK;
        first_step = "ok";
        stop_reason = "completed";
        fg_fault_set_stage(FG_SVC_BLE_GATT_SRV, FG_STAGE_GATT_SRV, lease_id,
                           (uint8_t)RADIO_OWNER_BLE_RX, true);

        int64_t deadline_us = esp_timer_get_time() + (int64_t)duration_ms * 1000LL;
        while (!srv.done && esp_timer_get_time() < deadline_us) {
            fg_wdt_feed();
            if (!ble_hs_synced() || fg_ble_get_reset_reason() != 0) {
                first_err = ESP_ERR_INVALID_STATE;
                first_step = "ble_reset";
                stop_reason = "fault";
                break;
            }
            if (srv.pwr_err != ESP_OK) {
                first_err = srv.pwr_err;
                first_step = "tx_power_conn";
                stop_reason = "tx_power_fault";
                break;
            }
            if (!fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_GATT, &gate_reason)) {
                first_err = ESP_ERR_INVALID_STATE;
                stop_reason = gate_reason ? gate_reason : "disarmed";
                first_step = stop_reason;
                break;
            }
            if (srv.restart_adv_pending) {
                srv.restart_adv_pending = false;
                if (!srv.connected && !srv.authenticated && !srv.done) {
                    int64_t rem_us = deadline_us - esp_timer_get_time();
                    if (rem_us <= FG_GATT_ADV_RESTART_MIN_US) {
                        srv.done = true;
                        break;
                    }
                    int8_t re_pwr = 0;
                    esp_err_t perr = fg_tx_power_apply_ble(&re_pwr);
                    if (perr != ESP_OK) {
                        srv.pwr_err = perr;
                        first_err = perr;
                        first_step = "tx_power";
                        stop_reason = "tx_power_fault";
                        fg_tx_gate_disarm("tx_power_fault");
                        srv.done = true;
                        break;
                    }
                    srv.status_pwr_dbm = re_pwr;
                    out->ble_pwr_dbm = re_pwr;

                    if (!fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_GATT, &gate_reason)) {
                        first_err = ESP_ERR_INVALID_STATE;
                        stop_reason = gate_reason ? gate_reason : "disarmed";
                        first_step = stop_reason;
                        srv.done = true;
                        break;
                    }

                    int32_t rem_ms = (int32_t)(rem_us / 1000LL);
                    if (rem_ms > (int32_t)duration_ms) {
                        rem_ms = (int32_t)duration_ms;
                    }
                    adv_step = "adv_restart";
                    esp_err_t aerr = srv_start_connectable_adv(rem_ms, &adv_step);
                    if (aerr != ESP_OK) {
                        first_err = aerr;
                        first_step = adv_step;
                        stop_reason = "fault";
                        srv.done = true;
                        break;
                    }
                }
            }
            uint16_t cur_hdl = srv.conn_handle;
            if (srv.connected && !srv.authenticated &&
                cur_hdl != BLE_HS_CONN_HANDLE_NONE &&
                (esp_timer_get_time() - srv.conn_ts_us) >= FG_GATT_AUTH_TIMEOUT_US) {
                srv.unauth_rejects++;
                gatt_request_terminate_checked(cur_hdl, BLE_ERR_AUTH_FAIL, "srv_auth_timeout");
                stop_reason = "auth_timeout";
                break;
            }
            vTaskDelay(pdMS_TO_TICKS(FG_GATT_POLL_STEP_MS));
        }

        if (srv.pwr_err != ESP_OK) {
            first_err = srv.pwr_err;
            if (strcmp(first_step, "tx_power") != 0) {
                first_step = "tx_power_conn";
            }
            stop_reason = "tx_power_fault";
        } else if (first_err == ESP_OK && strcmp(stop_reason, "auth_timeout") != 0) {
            if (srv.authenticated && srv.auth_disconnected) {
                stop_reason = "peer_disconnect";
            } else if (!srv.authenticated && srv.unauth_rejects > 0U) {
                stop_reason = "auth_reject";
            }
        }

        srv.done = true;
        esp_err_t adv_stop_err = fg_ble_stop_adv_bounded(500U, FG_SVC_BLE_GATT_SRV, lease_id);
        if (adv_stop_err != ESP_OK) {
            teardown_clean = false;
            fg_fault_mark_rf_uncertain(FG_SVC_BLE_GATT_SRV, FG_STAGE_BLE_ADV_STOP, lease_id,
                                       "gatt_srv_adv_stop_fail", false);
            if (first_err == ESP_OK) {
                first_err = adv_stop_err;
                first_step = "adv_stop";
                stop_reason = "fault";
            }
        }
        uint16_t term_hdl = srv.conn_handle;
        if (term_hdl != BLE_HS_CONN_HANDLE_NONE) {
            esp_err_t term_err = fg_ble_terminate_conn_bounded(
                term_hdl, BLE_ERR_REM_USER_CONN_TERM, &srv.peer_disconnected,
                1500U, FG_SVC_BLE_GATT_SRV, lease_id);
            if (term_err != ESP_OK) {
                teardown_clean = false;
                fg_fault_mark_rf_uncertain(FG_SVC_BLE_GATT_SRV, FG_STAGE_BLE_TERM, lease_id,
                                           "gatt_srv_term_fail", false);
                if (first_err == ESP_OK) {
                    first_err = term_err;
                    first_step = "ble_term";
                    stop_reason = "fault";
                }
            }
        }
    }

teardown:
    if (nimble_inited) {
        esp_err_t td_err = fg_ble_host_stop_and_deinit(
            host_exit_sem, synced && teardown_clean, FG_SVC_BLE_GATT_SRV, lease_id);
        if (td_err != ESP_OK && first_err == ESP_OK) {
            first_err = td_err;
            first_step = "ble_teardown";
            stop_reason = "fault";
        }
    }
    s_srv = NULL;
    out->elapsed_us = esp_timer_get_time() - t0;
    out->connected = srv.ever_connected;
    out->authenticated = srv.authenticated;
    out->unauth_rejects = srv.unauth_rejects;
    out->writes = srv.writes;
    out->reads = srv.reads;
    out->notifies = srv.notifies;
    out->rx_pkts = srv.rx_pkts;
    out->tx_pkts = srv.tx_pkts;
    out->rx_bytes = srv.rx_bytes;
    out->tx_bytes = srv.tx_bytes;
    out->crc_err = srv.crc_err;
    out->integrity_ok = srv.authenticated && (srv.writes > 0U) &&
                        ((srv.reads > 0U) || (srv.notifies > 0U)) &&
                        (srv.crc_err == 0U);
    out->ble_pwr_dbm = srv.status_pwr_dbm;
    out->guard = radio_hal_check_guard(true);
    out->step = first_step;
    out->stop_reason = stop_reason;
    out->err = first_err;
    out->ok = (first_err == ESP_OK);
    if (!out->ok && strcmp(first_step, "tx_gate") != 0 &&
        strcmp(first_step, "expired") != 0 && strcmp(first_step, "cancelled") != 0 &&
        strcmp(first_step, "disarmed") != 0 && strcmp(first_step, "rf_uncertain") != 0) {
        fg_tx_gate_disarm(strcmp(stop_reason, "tx_power_fault") == 0 ? "tx_power_fault" : "fault");
    }
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, out->ok, first_step);
    fg_fault_set_idle();
    return first_err;
}

esp_err_t ble_gatt_server_run(uint32_t duration_ms, ble_gatt_srv_result_t *out)
{
    return ble_gatt_server_run_ex(duration_ms, true, 0U, false, NULL, NULL, out);
}

typedef struct {
    SemaphoreHandle_t done;
    SemaphoreHandle_t notify_sem;
    uint16_t conn_handle;
    uint16_t svc_start;
    uint16_t svc_end;
    uint16_t chr_handle;
    uint16_t cccd_handle;
    bool require_mitm;
    uint32_t passkey;
    bool match_svc;
    const char *name_prefix;
    size_t name_prefix_len;
    ble_addr_t svc_candidate_addr;
    ble_addr_t name_candidate_addr;
    ble_addr_t discovered_addr;
    volatile bool svc_candidate_valid;
    volatile bool name_candidate_valid;
    volatile bool peer_found;
    volatile bool scan_done;
    volatile bool connected;
    volatile bool disconnected;
    volatile bool authenticated;
    volatile bool auth_failed;
    volatile bool svc_found;
    volatile bool chr_found;
    volatile bool cccd_found;
    volatile bool subscribed;
    volatile bool wrote;
    volatile bool notify_rx;
    volatile bool read_ok;
    volatile esp_err_t pwr_err;
    int8_t conn_pwr_dbm;
    uint8_t rx_buf[FG_GATT_ECHO_MAX];
    uint16_t rx_len;
    uint8_t notify_buf[FG_GATT_ECHO_MAX];
    uint16_t notify_len;
    uint32_t rx_bytes;
    uint32_t tx_bytes;
    uint16_t mtu;
    int status;
} gatt_cli_ctx_t;

static gatt_cli_ctx_t *s_cli = NULL;

static bool cli_wait_gated(gatt_cli_ctx_t *cli, SemaphoreHandle_t sem, uint32_t timeout_ms,
                           const char **stop_reason_out, bool *gate_failed_out)
{
    if (gate_failed_out != NULL) *gate_failed_out = false;
    int64_t deadline = esp_timer_get_time() + (int64_t)timeout_ms * 1000LL;
    for (;;) {
        fg_wdt_feed();
        if (!ble_hs_synced() || fg_ble_get_reset_reason() != 0) {
            if (stop_reason_out != NULL) *stop_reason_out = "fault";
            return false;
        }
        if (cli->pwr_err != ESP_OK) {
            if (stop_reason_out != NULL) *stop_reason_out = "tx_power_fault";
            return false;
        }
        const char *gate_reason = NULL;
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_GATT, &gate_reason)) {
            if (gate_failed_out != NULL) *gate_failed_out = true;
            if (stop_reason_out != NULL) *stop_reason_out = gate_reason ? gate_reason : "disarmed";
            return false;
        }
        if (xSemaphoreTake(sem, pdMS_TO_TICKS(FG_GATT_POLL_STEP_MS)) == pdTRUE) {
            return true;
        }
        if (esp_timer_get_time() >= deadline) {
            return false;
        }
    }
}

static bool cli_ble_addr_eq(const ble_addr_t *a, const ble_addr_t *b)
{
    return (a->type == b->type) && (memcmp(a->val, b->val, 6U) == 0);
}

/* Zero-allocation BLE AD LTV scanner: matches 128-bit lab GATT service UUID and/or name prefix. */
static void cli_adv_match_fields(const uint8_t *data, uint8_t len,
                                 const char *name_prefix, size_t name_prefix_len,
                                 bool *svc_hit_out, bool *name_hit_out)
{
    bool svc_hit = false;
    bool name_hit = false;
    size_t pos = 0U;
    while (pos + 1U < (size_t)len) {
        uint8_t flen = data[pos];
        if (flen == 0U || pos + 1U + (size_t)flen > (size_t)len) {
            break;
        }
        uint8_t ad_type = data[pos + 1U];
        const uint8_t *val = &data[pos + 2U];
        uint8_t vlen = (uint8_t)(flen - 1U);
        if (ad_type == BLE_HS_ADV_TYPE_INCOMP_UUIDS128 ||
            ad_type == BLE_HS_ADV_TYPE_COMP_UUIDS128) {
            for (uint8_t off = 0U; off + 16U <= vlen; off += 16U) {
                if (memcmp(val + off, k_svc_uuid.value, 16U) == 0) {
                    svc_hit = true;
                    break;
                }
            }
        } else if (name_prefix != NULL && name_prefix_len > 0U &&
                   (ad_type == BLE_HS_ADV_TYPE_INCOMP_NAME ||
                    ad_type == BLE_HS_ADV_TYPE_COMP_NAME)) {
            if ((size_t)vlen >= name_prefix_len &&
                memcmp(val, name_prefix, name_prefix_len) == 0) {
                name_hit = true;
            }
        }
        pos += 1U + (size_t)flen;
    }
    *svc_hit_out = svc_hit;
    *name_hit_out = name_hit;
}

static int cli_scan_gap_event_cb(struct ble_gap_event *event, void *arg)
{
    (void)arg;
    gatt_cli_ctx_t *cli = s_cli;
    if (cli == NULL) {
        return 0;
    }
    if (event->type == BLE_GAP_EVENT_DISC) {
        if (cli->peer_found) {
            return 0;
        }
        /* Match only connectable advertisements or scan responses (supports WinRT RPAs). */
        uint8_t ev = event->disc.event_type;
        if (ev != BLE_HCI_ADV_RPT_EVTYPE_ADV_IND &&
            ev != BLE_HCI_ADV_RPT_EVTYPE_DIR_IND &&
            ev != BLE_HCI_ADV_RPT_EVTYPE_SCAN_RSP) {
            return 0;
        }
        bool svc_hit = false;
        bool name_hit = false;
        cli_adv_match_fields(event->disc.data, event->disc.length_data,
                             cli->name_prefix, cli->name_prefix_len,
                             &svc_hit, &name_hit);
        bool want_svc = cli->match_svc;
        bool want_name = (cli->name_prefix != NULL && cli->name_prefix_len > 0U);
        bool matched = false;
        if (want_svc && want_name) {
            if (svc_hit && name_hit) {
                matched = true;
            } else if (svc_hit) {
                cli->svc_candidate_addr = event->disc.addr;
                cli->svc_candidate_valid = true;
                if (cli->name_candidate_valid &&
                    cli_ble_addr_eq(&event->disc.addr, &cli->name_candidate_addr)) {
                    matched = true;
                }
            } else if (name_hit) {
                cli->name_candidate_addr = event->disc.addr;
                cli->name_candidate_valid = true;
                if (cli->svc_candidate_valid &&
                    cli_ble_addr_eq(&event->disc.addr, &cli->svc_candidate_addr)) {
                    matched = true;
                }
            }
        } else if (want_svc) {
            matched = svc_hit;
        } else if (want_name) {
            matched = name_hit;
        }
        if (matched) {
            cli->discovered_addr = event->disc.addr;
            cli->peer_found = true;
            xSemaphoreGive(cli->done);
        }
    } else if (event->type == BLE_GAP_EVENT_DISC_COMPLETE) {
        cli->scan_done = true;
        xSemaphoreGive(cli->done);
    }
    return 0;
}

static int cli_mtu_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                      uint16_t mtu, void *arg)
{
    (void)conn_handle;
    (void)arg;
    gatt_cli_ctx_t *cli = s_cli;
    if (cli == NULL) {
        return 0;
    }
    if (error != NULL && error->status == 0) {
        cli->mtu = mtu;
    }
    cli->status = (error != NULL) ? error->status : 0;
    xSemaphoreGive(cli->done);
    return 0;
}

static int cli_read_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                       struct ble_gatt_attr *attr, void *arg)
{
    (void)conn_handle;
    (void)arg;
    gatt_cli_ctx_t *cli = s_cli;
    if (cli == NULL) {
        return 0;
    }
    if (error->status == 0 && attr != NULL && attr->om != NULL) {
        uint16_t copied = 0U;
        if (ble_hs_mbuf_to_flat(attr->om, cli->rx_buf, FG_GATT_ECHO_MAX, &copied) == 0) {
            cli->rx_len = copied;
            cli->rx_bytes += copied;
            cli->read_ok = true;
        }
    }
    cli->status = error->status;
    xSemaphoreGive(cli->done);
    return 0;
}

static int cli_write_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                        struct ble_gatt_attr *attr, void *arg)
{
    (void)conn_handle;
    (void)attr;
    (void)arg;
    gatt_cli_ctx_t *cli = s_cli;
    if (cli == NULL) {
        return 0;
    }
    if (error->status == 0) {
        cli->wrote = true;
    }
    cli->status = error->status;
    xSemaphoreGive(cli->done);
    return 0;
}

static int cli_sub_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                      struct ble_gatt_attr *attr, void *arg)
{
    (void)conn_handle;
    (void)attr;
    (void)arg;
    gatt_cli_ctx_t *cli = s_cli;
    if (cli == NULL) {
        return 0;
    }
    if (error->status == 0) {
        cli->subscribed = true;
    }
    cli->status = error->status;
    xSemaphoreGive(cli->done);
    return 0;
}

static int cli_disc_dsc_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                           uint16_t chr_val_handle, const struct ble_gatt_dsc *dsc, void *arg)
{
    (void)conn_handle;
    (void)chr_val_handle;
    (void)arg;
    gatt_cli_ctx_t *cli = s_cli;
    if (cli == NULL) {
        return 0;
    }
    if (error->status == 0 && dsc != NULL) {
        if (ble_uuid_u16(&dsc->uuid.u) == BLE_GATT_DSC_CLT_CFG_UUID16) {
            cli->cccd_handle = dsc->handle;
            cli->cccd_found = true;
        }
        return 0;
    }
    cli->status = (error->status == BLE_HS_EDONE) ? 0 : error->status;
    xSemaphoreGive(cli->done);
    return 0;
}

static int cli_disc_chr_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                           const struct ble_gatt_chr *chr, void *arg)
{
    (void)conn_handle;
    (void)arg;
    gatt_cli_ctx_t *cli = s_cli;
    if (cli == NULL) {
        return 0;
    }
    if (error->status == 0 && chr != NULL) {
        cli->chr_handle = chr->val_handle;
        cli->chr_found = true;
        return 0;
    }
    if (error->status == BLE_HS_EDONE) {
        cli->status = 0;
        xSemaphoreGive(cli->done);
    } else if (error->status != 0) {
        cli->status = error->status;
        xSemaphoreGive(cli->done);
    }
    return 0;
}

static int cli_disc_svc_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                           const struct ble_gatt_svc *svc, void *arg)
{
    (void)conn_handle;
    (void)arg;
    gatt_cli_ctx_t *cli = s_cli;
    if (cli == NULL) {
        return 0;
    }
    if (error->status == 0 && svc != NULL) {
        cli->svc_start = svc->start_handle;
        cli->svc_end = svc->end_handle;
        cli->svc_found = true;
        return 0;
    }
    if (error->status == BLE_HS_EDONE) {
        cli->status = 0;
        xSemaphoreGive(cli->done);
    } else if (error->status != 0) {
        cli->status = error->status;
        xSemaphoreGive(cli->done);
    }
    return 0;
}

static int cli_gap_event_cb(struct ble_gap_event *event, void *arg)
{
    (void)arg;
    gatt_cli_ctx_t *cli = s_cli;
    if (cli == NULL) {
        return 0;
    }
    switch (event->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (event->connect.status == 0) {
            cli->conn_handle = event->connect.conn_handle;
            cli->connected = true;
            /* Fail-closed connection TX power enforcement: never ignore error. */
            int8_t conn_pwr = 0;
            esp_err_t perr = fg_tx_power_apply_ble_conn_handle(event->connect.conn_handle, &conn_pwr);
            if (perr != ESP_OK) {
                cli->pwr_err = perr;
                gatt_request_terminate_checked(event->connect.conn_handle,
                                               BLE_ERR_REM_USER_CONN_TERM, "cli_pwr_fail");
                fg_tx_gate_disarm("tx_power_fault");
                cli->status = -1;
                xSemaphoreGive(cli->done);
                return 0;
            }
            cli->conn_pwr_dbm = conn_pwr;
        }
        cli->status = event->connect.status;
        xSemaphoreGive(cli->done);
        break;

    case BLE_GAP_EVENT_ENC_CHANGE: {
        struct ble_gap_conn_desc desc;
        bool ok = (event->enc_change.status == 0) &&
                  (ble_gap_conn_find(event->enc_change.conn_handle, &desc) == 0) &&
                  (gatt_check_sec_policy(&desc.sec_state, cli->require_mitm) == 0);
        if (ok) {
            cli->authenticated = true;
        } else {
            cli->auth_failed = true;
            gatt_request_terminate_checked(event->enc_change.conn_handle,
                                           BLE_ERR_AUTH_FAIL, "cli_enc_fail");
        }
        cli->status = event->enc_change.status;
        xSemaphoreGive(cli->done);
        break;
    }

    case BLE_GAP_EVENT_PASSKEY_ACTION: {
        struct ble_sm_io pkey = {0};
        pkey.action = event->passkey.params.action;
        if (event->passkey.params.action == BLE_SM_IOACT_INPUT) {
            pkey.passkey = cli->passkey;
            (void)ble_sm_inject_io(event->passkey.conn_handle, &pkey);
        } else if (event->passkey.params.action == BLE_SM_IOACT_NUMCMP) {
            pkey.numcmp_accept = (!cli->require_mitm) ? 1 : 0;
            (void)ble_sm_inject_io(event->passkey.conn_handle, &pkey);
        }
        break;
    }

    case BLE_GAP_EVENT_REPEAT_PAIRING: {
        struct ble_gap_conn_desc desc;
        if (ble_gap_conn_find(event->repeat_pairing.conn_handle, &desc) == 0) {
            (void)ble_store_util_delete_peer(&desc.peer_id_addr);
        }
        return BLE_GAP_REPEAT_PAIRING_RETRY;
    }

    case BLE_GAP_EVENT_NOTIFY_RX:
        if (event->notify_rx.om != NULL) {
            uint16_t copied = 0U;
            if (ble_hs_mbuf_to_flat(event->notify_rx.om, cli->notify_buf,
                                    FG_GATT_ECHO_MAX, &copied) == 0) {
                cli->notify_len = copied;
                cli->rx_bytes += copied;
                cli->notify_rx = true;
                xSemaphoreGive(cli->notify_sem);
            }
        }
        break;

    case BLE_GAP_EVENT_DISCONNECT:
        cli->conn_handle = BLE_HS_CONN_HANDLE_NONE;
        cli->disconnected = true;
        xSemaphoreGive(cli->done);
        break;

    default:
        break;
    }
    return 0;
}

static esp_err_t ble_gatt_client_run_core(bool use_discovery,
                                          bool match_svc,
                                          const char *name_prefix,
                                          uint32_t scan_ms,
                                          const uint8_t *addr,
                                          uint8_t addr_type,
                                          uint32_t timeout_ms,
                                          const char *msg,
                                          bool require_mitm,
                                          uint32_t passkey,
                                          ble_gatt_cli_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->require_mitm = require_mitm;
    out->step = "validate";
    out->stop_reason = "fault";

    const char *payload = (msg != NULL && msg[0] != '\0') ? msg : "ping";
    size_t msg_len = strlen(payload);
    size_t name_len = (name_prefix != NULL) ? strlen(name_prefix) : 0U;
    if (timeout_ms < 1000U || timeout_ms > 15000U ||
        msg_len == 0U || msg_len > 24U || passkey > 999999U) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (use_discovery) {
        if ((!match_svc && name_len == 0U) || name_len > 24U ||
            scan_ms < 500U || scan_ms > 10000U) {
            out->err = ESP_ERR_INVALID_ARG;
            return out->err;
        }
    } else {
        if (addr == NULL || addr_type > 1U) {
            out->err = ESP_ERR_INVALID_ARG;
            return out->err;
        }
    }
    if (fg_fault_is_rf_uncertain()) {
        out->step = "rf_uncertain";
        out->stop_reason = "rf_uncertain";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }
    fg_tx_gate_clear_cancel();
    if (!fg_tx_gate_check(FG_TX_SCOPE_BLE_GATT)) {
        out->step = "tx_gate";
        out->stop_reason = "tx_gate";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    uint32_t lease_id = 0U;
    esp_err_t err = radio_hal_acquire(RADIO_OWNER_BLE_RX, &lease_id, "UBLE_GATT_CLI");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->stop_reason = "fault";
        out->err = err;
        return err;
    }
    out->lease_id = lease_id;

    gatt_cli_ctx_t cli;
    StaticSemaphore_t cli_sem_buf;
    StaticSemaphore_t cli_notify_buf;
    memset(&cli, 0, sizeof(cli));
    cli.conn_handle = BLE_HS_CONN_HANDLE_NONE;
    cli.require_mitm = require_mitm;
    cli.passkey = passkey;
    cli.match_svc = match_svc;
    cli.name_prefix = (name_len > 0U) ? name_prefix : NULL;
    cli.name_prefix_len = name_len;
    cli.pwr_err = ESP_OK;
    cli.mtu = 23U;
    cli.done = xSemaphoreCreateBinaryStatic(&cli_sem_buf);
    cli.notify_sem = xSemaphoreCreateBinaryStatic(&cli_notify_buf);
    s_cli = &cli;

    StaticSemaphore_t sync_buf;
    StaticSemaphore_t exit_buf;
    SemaphoreHandle_t host_exit_sem = NULL;
    fg_fault_set_stage(FG_SVC_BLE_GATT_CLI, FG_STAGE_BLE_INIT, lease_id,
                       (uint8_t)RADIO_OWNER_BLE_RX, true);
    esp_err_t first_err = nimble_port_init();
    const char *first_step = "nimble_init";
    const char *stop_reason = "fault";
    bool nimble_inited = (first_err == ESP_OK);
    bool synced = false;
    bool teardown_clean = true;
    int64_t t0 = esp_timer_get_time();

    if (nimble_inited) {
        configure_nimble_sm(require_mitm, true);
        fg_fault_set_stage(FG_SVC_BLE_GATT_CLI, FG_STAGE_BLE_SYNC, lease_id,
                           (uint8_t)RADIO_OWNER_BLE_RX, true);
        synced = fg_ble_host_start_and_sync(&sync_buf, &exit_buf, &host_exit_sem, 3000U);
        if (!synced) {
            first_err = ESP_ERR_TIMEOUT;
            first_step = "ble_sync_timeout";
            stop_reason = "timeout";
            goto teardown;
        }
        int8_t actual_pwr = 0;
        first_err = fg_tx_power_apply_ble(&actual_pwr);
        if (first_err != ESP_OK) {
            first_step = "tx_power";
            stop_reason = "tx_power_fault";
            goto teardown;
        }
        out->ble_pwr_dbm = actual_pwr;
        cli.conn_pwr_dbm = actual_pwr;

        const char *gate_reason = NULL;
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_GATT, &gate_reason)) {
            first_err = ESP_ERR_INVALID_STATE;
            first_step = "tx_gate";
            stop_reason = gate_reason ? gate_reason : "tx_gate";
            goto teardown;
        }

        ble_addr_t peer;
        memset(&peer, 0, sizeof(peer));
        bool gate_fail = false;
        const char *wait_reason = NULL;

        if (use_discovery) {
            /* Active scan AFTER BLE TX power policy & TX gate verification. */
            fg_fault_set_stage(FG_SVC_BLE_GATT_CLI, FG_STAGE_GATT_CLI_SCAN, lease_id,
                               (uint8_t)RADIO_OWNER_BLE_RX, true);
            struct ble_gap_disc_params sparams;
            memset(&sparams, 0, sizeof(sparams));
            sparams.passive = 0; /* Active scan collects SCAN_RSP for complete name/UUIDs. */
            sparams.filter_duplicates = 0;
            sparams.itvl = 0x50;
            sparams.window = 0x30;
            (void)xSemaphoreTake(cli.done, 0);
            int src = ble_gap_disc(fg_ble_own_addr_type, (int32_t)scan_ms, &sparams,
                                   cli_scan_gap_event_cb, NULL);
            if (src != 0) {
                first_err = ESP_FAIL;
                first_step = "scan_start";
                stop_reason = "fault";
                goto teardown;
            }
            (void)cli_wait_gated(&cli, cli.done, scan_ms + 100U, &wait_reason, &gate_fail);
            esp_err_t scancel_err = fg_ble_cancel_disc_bounded(500U, FG_SVC_BLE_GATT_CLI, lease_id);
            if (scancel_err != ESP_OK) {
                teardown_clean = false;
                fg_fault_mark_rf_uncertain(FG_SVC_BLE_GATT_CLI, FG_STAGE_BLE_DISC_CANCEL, lease_id,
                                           "gatt_cli_scan_cancel_fail", false);
                first_err = scancel_err;
                first_step = "ble_disc_cancel";
                stop_reason = "fault";
                goto teardown;
            }
            if (gate_fail) {
                first_err = ESP_ERR_INVALID_STATE;
                first_step = wait_reason ? wait_reason : "disarmed";
                stop_reason = first_step;
                goto teardown;
            }
            if (!cli.peer_found) {
                first_err = ESP_ERR_TIMEOUT;
                first_step = "scan_not_found";
                stop_reason = "timeout";
                goto teardown;
            }
            peer = cli.discovered_addr;
            out->discovered = true;
        } else {
            peer.type = addr_type;
            memcpy(peer.val, addr, 6U);
        }

        fg_fault_set_stage(FG_SVC_BLE_GATT_CLI, FG_STAGE_GATT_CLI, lease_id,
                           (uint8_t)RADIO_OWNER_BLE_RX, true);
        (void)xSemaphoreTake(cli.done, 0);
        if (ble_gap_connect(fg_ble_own_addr_type, &peer, (int32_t)timeout_ms,
                            NULL, cli_gap_event_cb, NULL) != 0) {
            first_err = ESP_FAIL;
            first_step = "connect_start";
            stop_reason = "fault";
            goto teardown;
        }
        if (!cli_wait_gated(&cli, cli.done, timeout_ms + 500U, &wait_reason, &gate_fail) ||
            !cli.connected || cli.pwr_err != ESP_OK) {
            esp_err_t cerr = fg_ble_cancel_conn_bounded(500U, FG_SVC_BLE_GATT_CLI, lease_id);
            if (cerr != ESP_OK) {
                teardown_clean = false;
                fg_fault_mark_rf_uncertain(FG_SVC_BLE_GATT_CLI, FG_STAGE_BLE_CONN_CANCEL, lease_id,
                                           "gatt_cli_conn_cancel_fail", false);
            }
            if (cli.pwr_err != ESP_OK) {
                first_err = cli.pwr_err;
                first_step = "tx_power_conn";
                stop_reason = "tx_power_fault";
            } else if (gate_fail) {
                first_err = ESP_ERR_INVALID_STATE;
                first_step = wait_reason ? wait_reason : "disarmed";
                stop_reason = first_step;
            } else if (cerr != ESP_OK) {
                first_err = cerr;
                first_step = "conn_cancel";
                stop_reason = "fault";
            } else {
                first_err = ESP_ERR_TIMEOUT;
                first_step = "connect_timeout";
                stop_reason = "timeout";
            }
            goto disc;
        }
        out->ble_pwr_dbm = cli.conn_pwr_dbm;

        /* Initiate encrypted (+MITM) pairing before any GATT access. */
        (void)xSemaphoreTake(cli.done, 0);
        if (ble_gap_security_initiate(cli.conn_handle) != 0) {
            first_err = ESP_FAIL;
            first_step = "auth_start";
            stop_reason = "auth_reject";
            goto disc;
        }
        if (!cli_wait_gated(&cli, cli.done, 6000U, &wait_reason, &gate_fail) ||
            !cli.authenticated || cli.auth_failed) {
            if (gate_fail) {
                first_err = ESP_ERR_INVALID_STATE;
                first_step = wait_reason ? wait_reason : "disarmed";
                stop_reason = first_step;
            } else {
                first_err = ESP_ERR_INVALID_STATE;
                first_step = "auth_fail";
                stop_reason = "auth_reject";
            }
            goto disc;
        }

        /* Negotiate ATT MTU (>= 64 B) so FGECHO/FGACK frames are never truncated. */
        (void)xSemaphoreTake(cli.done, 0);
        if (ble_gattc_exchange_mtu(cli.conn_handle, cli_mtu_cb, NULL) == 0) {
            (void)cli_wait_gated(&cli, cli.done, 2000U, &wait_reason, &gate_fail);
            if (gate_fail) {
                first_err = ESP_ERR_INVALID_STATE;
                first_step = wait_reason ? wait_reason : "disarmed";
                stop_reason = first_step;
                goto disc;
            }
        }

        (void)xSemaphoreTake(cli.done, 0);
        if (ble_gattc_disc_svc_by_uuid(cli.conn_handle, &k_svc_uuid.u,
                                       cli_disc_svc_cb, NULL) != 0 ||
            !cli_wait_gated(&cli, cli.done, 3000U, &wait_reason, &gate_fail) ||
            !cli.svc_found) {
            first_err = gate_fail ? ESP_ERR_INVALID_STATE : ESP_FAIL;
            first_step = gate_fail ? (wait_reason ? wait_reason : "disarmed") : "disc_svc";
            stop_reason = gate_fail ? first_step : "fault";
            goto disc;
        }

        (void)xSemaphoreTake(cli.done, 0);
        if (ble_gattc_disc_chrs_by_uuid(cli.conn_handle, cli.svc_start, cli.svc_end,
                                        &k_echo_uuid.u, cli_disc_chr_cb, NULL) != 0 ||
            !cli_wait_gated(&cli, cli.done, 3000U, &wait_reason, &gate_fail) ||
            !cli.chr_found) {
            first_err = gate_fail ? ESP_ERR_INVALID_STATE : ESP_FAIL;
            first_step = gate_fail ? (wait_reason ? wait_reason : "disarmed") : "disc_chr";
            stop_reason = gate_fail ? first_step : "fault";
            goto disc;
        }

        /* Subscribe to ECHO notifications (discover CCCD 0x2902 and write 0x0001). */
        if (cli.chr_handle < cli.svc_end) {
            (void)xSemaphoreTake(cli.done, 0);
            if (ble_gattc_disc_all_dscs(cli.conn_handle, cli.chr_handle, cli.svc_end,
                                        cli_disc_dsc_cb, NULL) == 0 &&
                cli_wait_gated(&cli, cli.done, 2000U, &wait_reason, &gate_fail) &&
                cli.cccd_found) {
                uint8_t cccd_val[2] = { 0x01U, 0x00U };
                (void)xSemaphoreTake(cli.done, 0);
                if (ble_gattc_write_flat(cli.conn_handle, cli.cccd_handle,
                                         cccd_val, sizeof(cccd_val), cli_sub_cb, NULL) == 0) {
                    (void)cli_wait_gated(&cli, cli.done, 2000U, &wait_reason, &gate_fail);
                }
            }
            if (gate_fail) {
                first_err = ESP_ERR_INVALID_STATE;
                first_step = wait_reason ? wait_reason : "disarmed";
                stop_reason = first_step;
                goto disc;
            }
        }

        /* Build structured FGECHO envelope with IEEE CRC32. */
        uint32_t crc = esp_rom_crc32_le(0U, (const uint8_t *)payload, (uint32_t)msg_len);
        char req_buf[FG_GATT_ECHO_MAX];
        int req_n = snprintf(req_buf, sizeof(req_buf),
                             "FGECHO seq=1 crc=%08" PRIx32 " data=%s", crc, payload);
        if (req_n <= 0 || (size_t)req_n >= sizeof(req_buf)) {
            first_err = ESP_ERR_INVALID_ARG;
            first_step = "req_format";
            stop_reason = "fault";
            goto disc;
        }

        (void)xSemaphoreTake(cli.notify_sem, 0);
        (void)xSemaphoreTake(cli.done, 0);
        if (ble_gattc_write_flat(cli.conn_handle, cli.chr_handle,
                                 req_buf, (uint16_t)req_n, cli_write_cb, NULL) != 0 ||
            !cli_wait_gated(&cli, cli.done, 3000U, &wait_reason, &gate_fail) ||
            !cli.wrote) {
            first_err = gate_fail ? ESP_ERR_INVALID_STATE : ESP_FAIL;
            first_step = gate_fail ? (wait_reason ? wait_reason : "disarmed") : "gatt_write";
            stop_reason = gate_fail ? first_step : "fault";
            goto disc;
        }
        cli.tx_bytes += (uint32_t)req_n;

        /* Wait briefly for Notify echo if subscribed. */
        if (cli.subscribed) {
            (void)cli_wait_gated(&cli, cli.notify_sem, 1000U, &wait_reason, &gate_fail);
            if (gate_fail) {
                first_err = ESP_ERR_INVALID_STATE;
                first_step = wait_reason ? wait_reason : "disarmed";
                stop_reason = first_step;
                goto disc;
            }
            if (cli.notify_rx) {
                out->notify_ok = verify_fgack_payload(cli.notify_buf, cli.notify_len,
                                                      1U, payload, crc);
            }
        }

        (void)xSemaphoreTake(cli.done, 0);
        if (ble_gattc_read(cli.conn_handle, cli.chr_handle, cli_read_cb, NULL) != 0 ||
            !cli_wait_gated(&cli, cli.done, 3000U, &wait_reason, &gate_fail) ||
            !cli.read_ok) {
            first_err = gate_fail ? ESP_ERR_INVALID_STATE : ESP_FAIL;
            first_step = gate_fail ? (wait_reason ? wait_reason : "disarmed") : "gatt_read";
            stop_reason = gate_fail ? first_step : "fault";
            goto disc;
        }

        out->echo_match = verify_fgack_payload(cli.rx_buf, cli.rx_len, 1U, payload, crc);
        out->integrity_ok = cli.authenticated && cli.wrote && cli.read_ok && out->echo_match;
        first_err = out->integrity_ok ? ESP_OK : ESP_FAIL;
        first_step = out->integrity_ok ? "ok" : "integrity_fail";
        stop_reason = out->integrity_ok ? "completed" : "fault";

disc:
        if (cli.conn_handle != BLE_HS_CONN_HANDLE_NONE) {
            esp_err_t term_err = fg_ble_terminate_conn_bounded(
                cli.conn_handle, BLE_ERR_REM_USER_CONN_TERM, &cli.disconnected,
                1500U, FG_SVC_BLE_GATT_CLI, lease_id);
            if (term_err != ESP_OK) {
                teardown_clean = false;
                fg_fault_mark_rf_uncertain(FG_SVC_BLE_GATT_CLI, FG_STAGE_BLE_TERM, lease_id,
                                           "gatt_cli_term_fail", false);
                if (first_err == ESP_OK) {
                    first_err = term_err;
                    first_step = "ble_term";
                    stop_reason = "fault";
                }
            }
        }
    }

teardown:
    if (nimble_inited) {
        esp_err_t td_err = fg_ble_host_stop_and_deinit(
            host_exit_sem, synced && teardown_clean, FG_SVC_BLE_GATT_CLI, lease_id);
        if (td_err != ESP_OK && first_err == ESP_OK) {
            first_err = td_err;
            first_step = "ble_teardown";
            stop_reason = "fault";
        }
    }
    s_cli = NULL;
    out->elapsed_us = esp_timer_get_time() - t0;
    out->connected = cli.connected;
    out->authenticated = cli.authenticated;
    out->svc_found = cli.svc_found;
    out->chr_found = cli.chr_found;
    out->subscribed = cli.subscribed;
    out->wrote = cli.wrote;
    out->read_ok = cli.read_ok;
    out->read_len = cli.rx_len;
    out->rx_bytes = cli.rx_bytes;
    out->tx_bytes = cli.tx_bytes;
    out->guard = radio_hal_check_guard(true);
    out->step = first_step;
    out->stop_reason = stop_reason;
    out->err = first_err;
    out->ok = (first_err == ESP_OK);
    if (!out->ok && strcmp(stop_reason, "tx_power_fault") == 0) {
        fg_tx_gate_disarm("tx_power_fault");
    }
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, out->ok, first_step);
    fg_fault_set_idle();
    return first_err;
}

esp_err_t ble_gatt_client_ping_ex(const uint8_t addr[6], uint8_t addr_type,
                                  uint32_t timeout_ms, const char *msg,
                                  bool require_mitm, uint32_t passkey,
                                  ble_gatt_cli_result_t *out)
{
    return ble_gatt_client_run_core(false, false, NULL, 0U, addr, addr_type,
                                    timeout_ms, msg, require_mitm, passkey, out);
}

esp_err_t ble_gatt_client_discover_and_ping_ex(bool match_svc,
                                               const char *name_prefix,
                                               uint32_t scan_ms,
                                               uint32_t timeout_ms,
                                               const char *msg,
                                               bool require_mitm,
                                               uint32_t passkey,
                                               ble_gatt_cli_result_t *out)
{
    return ble_gatt_client_run_core(true, match_svc, name_prefix, scan_ms, NULL, 0U,
                                    timeout_ms, msg, require_mitm, passkey, out);
}

esp_err_t ble_gatt_client_ping(const uint8_t addr[6], uint8_t addr_type,
                               uint32_t timeout_ms, const char *msg,
                               ble_gatt_cli_result_t *out)
{
    return ble_gatt_client_ping_ex(addr, addr_type, timeout_ms, msg, true, 0U, out);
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

esp_err_t ble_gatt_server_run_ex(uint32_t duration_ms, bool require_mitm,
                                 uint32_t passkey, bool passkey_provided,
                                 ble_gatt_passkey_cb_t pk_cb, void *pk_ctx,
                                 ble_gatt_srv_result_t *out)
{
    (void)require_mitm; (void)passkey; (void)passkey_provided; (void)pk_cb; (void)pk_ctx;
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->duration_ms = duration_ms;
        out->step = "tx_disabled";
        out->stop_reason = "build_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

esp_err_t ble_gatt_server_run(uint32_t duration_ms, ble_gatt_srv_result_t *out)
{
    return ble_gatt_server_run_ex(duration_ms, true, 0U, false, NULL, NULL, out);
}

esp_err_t ble_gatt_client_ping_ex(const uint8_t addr[6], uint8_t addr_type,
                                  uint32_t timeout_ms, const char *msg,
                                  bool require_mitm, uint32_t passkey,
                                  ble_gatt_cli_result_t *out)
{
    (void)addr; (void)addr_type; (void)timeout_ms; (void)msg;
    (void)require_mitm; (void)passkey;
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->step = "tx_disabled";
        out->stop_reason = "build_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

esp_err_t ble_gatt_client_ping(const uint8_t addr[6], uint8_t addr_type,
                               uint32_t timeout_ms, const char *msg,
                               ble_gatt_cli_result_t *out)
{
    return ble_gatt_client_ping_ex(addr, addr_type, timeout_ms, msg, true, 0U, out);
}

esp_err_t ble_gatt_client_discover_and_ping_ex(bool match_svc,
                                               const char *name_prefix,
                                               uint32_t scan_ms,
                                               uint32_t timeout_ms,
                                               const char *msg,
                                               bool require_mitm,
                                               uint32_t passkey,
                                               ble_gatt_cli_result_t *out)
{
    (void)match_svc; (void)name_prefix; (void)scan_ms;
    (void)timeout_ms; (void)msg; (void)require_mitm; (void)passkey;
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->step = "tx_disabled";
        out->stop_reason = "build_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

#endif
