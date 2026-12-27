/*
 * FlipperGotchi Radio OS — Standard BLE bidirectional GATT Server & Client (TX-D).
 *
 * FlipperGotchi Lab GATT Service: f9a00001-4647-4c41-4200-000000000001
 *   ECHO   (...0002): Encrypted (+MITM auth by default) Read / Write / Notify (<= 64 B)
 *   STATUS (...0003): Encrypted (+MITM auth by default) Read ("unified-rc1-1 pwr=<dbm> sec=<mitm|enc>")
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

/* Shared NimBLE sync helpers from ble_rx.c. */
extern SemaphoreHandle_t fg_ble_sync_sem;
extern uint8_t fg_ble_own_addr_type;
extern void fg_ble_on_sync_cb(void);
extern void fg_ble_host_task(void *param);
extern void fg_ble_prepare_sync_sem(void);

#define FG_GATT_ECHO_MAX        64U
#define FG_GATT_AUTH_TIMEOUT_US 8000000LL
#define FG_GATT_POLL_STEP_MS    25U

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
static bool s_srv_require_mitm = true;
static uint32_t s_srv_passkey = 0U;
static volatile bool s_srv_connected = false;
static volatile bool s_srv_authenticated = false;
static volatile bool s_srv_notify_enabled = false;
static volatile bool s_srv_peer_disconnected = false;
static volatile bool s_srv_done = false;
static volatile esp_err_t s_srv_pwr_err = ESP_OK;
static volatile int64_t s_srv_conn_ts_us = 0;
static volatile uint32_t s_srv_unauth_rejects = 0U;
static volatile uint32_t s_srv_writes = 0U;
static volatile uint32_t s_srv_reads = 0U;
static volatile uint32_t s_srv_notifies = 0U;
static volatile uint32_t s_srv_rx_pkts = 0U;
static volatile uint32_t s_srv_tx_pkts = 0U;
static volatile uint32_t s_srv_rx_bytes = 0U;
static volatile uint32_t s_srv_tx_bytes = 0U;
static volatile uint32_t s_srv_crc_err = 0U;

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

    if (!fg_tx_gate_is_armed()) {
        return BLE_ATT_ERR_INSUFFICIENT_AUTHOR;
    }
    int sec_rc = gatt_verify_conn_access(conn_handle, s_srv_require_mitm);
    if (sec_rc != 0) {
        s_srv_unauth_rejects++;
        return sec_rc;
    }

    if (ctxt->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        s_srv_reads++;
        s_srv_tx_pkts++;
        s_srv_tx_bytes += s_echo_len;
        int rc = os_mbuf_append(ctxt->om, s_echo_buf, s_echo_len);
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
        s_srv_rx_pkts++;
        s_srv_rx_bytes += copied;
        s_srv_writes++;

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
                n = snprintf((char *)s_echo_buf, sizeof(s_echo_buf),
                             "FGACK seq=%" PRIu32 " crc=%08" PRIx32 " rx=%" PRIu32 " data=%s",
                             seq, crc, (uint32_t)s_srv_rx_pkts, payload);
            } else {
                s_srv_crc_err++;
                n = snprintf((char *)s_echo_buf, sizeof(s_echo_buf),
                             "FGNACK seq=%" PRIu32 " err=crc", seq);
            }
            if (n < 0) n = 0;
            if ((size_t)n >= sizeof(s_echo_buf)) n = (int)(sizeof(s_echo_buf) - 1U);
            s_echo_len = (uint16_t)n;
        } else {
            memcpy(s_echo_buf, rx_tmp, copied);
            s_echo_len = copied;
        }

        if (s_srv_authenticated && s_srv_notify_enabled &&
            conn_handle != BLE_HS_CONN_HANDLE_NONE && s_echo_val_handle != 0U) {
            if (ble_gatts_notify(conn_handle, s_echo_val_handle) == 0) {
                s_srv_notifies++;
                s_srv_tx_pkts++;
                s_srv_tx_bytes += s_echo_len;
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

    if (!fg_tx_gate_is_armed()) {
        return BLE_ATT_ERR_INSUFFICIENT_AUTHOR;
    }
    int sec_rc = gatt_verify_conn_access(conn_handle, s_srv_require_mitm);
    if (sec_rc != 0) {
        s_srv_unauth_rejects++;
        return sec_rc;
    }

    if (ctxt->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        s_srv_reads++;
        char msg[48];
        int n = snprintf(msg, sizeof(msg), "unified-rc1-1 pwr=%d sec=%s",
                         (int)s_status_pwr_dbm, s_srv_require_mitm ? "mitm" : "enc");
        if (n < 0) n = 0;
        if ((size_t)n >= sizeof(msg)) n = (int)(sizeof(msg) - 1U);
        s_srv_tx_pkts++;
        s_srv_tx_bytes += (uint32_t)n;
        int rc = os_mbuf_append(ctxt->om, msg, (uint16_t)n);
        return (rc == 0) ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    return BLE_ATT_ERR_UNLIKELY;
}

/* MITM-authenticated + 128-bit encrypted service table (Security Mode 1 Level 4, default). */
static const struct ble_gatt_svc_def k_fg_gatt_svcs_mitm[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &k_svc_uuid.u,
        .characteristics = (struct ble_gatt_chr_def[]) {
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
        },
    },
    { 0 },
};

/* LE Secure Connections 128-bit encrypted service table (Security Mode 1 Level 2). */
static const struct ble_gatt_svc_def k_fg_gatt_svcs_enc[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &k_svc_uuid.u,
        .characteristics = (struct ble_gatt_chr_def[]) {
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
        },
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

static int srv_gap_event_cb(struct ble_gap_event *event, void *arg)
{
    (void)arg;
    switch (event->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (event->connect.status == 0) {
            s_srv_conn_handle = event->connect.conn_handle;
            s_srv_connected = true;
            s_srv_conn_ts_us = esp_timer_get_time();

            /* Fail-closed connection TX power enforcement: never log-and-continue. */
            int8_t conn_pwr = 0;
            esp_err_t perr = fg_tx_power_apply_ble_conn_handle(event->connect.conn_handle, &conn_pwr);
            if (perr != ESP_OK) {
                s_srv_pwr_err = perr;
                s_srv_done = true;
                (void)ble_gap_terminate(event->connect.conn_handle, BLE_ERR_REM_USER_CONN_TERM);
                (void)ble_gap_adv_stop();
                fg_tx_gate_disarm("tx_power_fault");
                return 0;
            }
            s_status_pwr_dbm = conn_pwr;
        }
        break;

    case BLE_GAP_EVENT_ENC_CHANGE: {
        struct ble_gap_conn_desc desc;
        bool ok = (event->enc_change.status == 0) &&
                  (ble_gap_conn_find(event->enc_change.conn_handle, &desc) == 0) &&
                  (gatt_check_sec_policy(&desc.sec_state, s_srv_require_mitm) == 0);
        if (ok) {
            s_srv_authenticated = true;
        } else {
            s_srv_authenticated = false;
            s_srv_unauth_rejects++;
            (void)ble_gap_terminate(event->enc_change.conn_handle, BLE_ERR_AUTH_FAIL);
        }
        break;
    }

    case BLE_GAP_EVENT_PASSKEY_ACTION: {
        struct ble_sm_io pkey = {0};
        pkey.action = event->passkey.params.action;
        if (event->passkey.params.action == BLE_SM_IOACT_DISP) {
            pkey.passkey = s_srv_passkey;
            (void)ble_sm_inject_io(event->passkey.conn_handle, &pkey);
        } else if (event->passkey.params.action == BLE_SM_IOACT_NUMCMP) {
            pkey.numcmp_accept = (!s_srv_require_mitm) ? 1 : 0;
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
        int sec_rc = gatt_verify_conn_access(event->subscribe.conn_handle, s_srv_require_mitm);
        if (sec_rc != 0) {
            s_srv_unauth_rejects++;
            s_srv_notify_enabled = false;
        } else if (event->subscribe.attr_handle == s_echo_val_handle) {
            s_srv_notify_enabled = (event->subscribe.cur_notify != 0);
        }
        break;
    }

    case BLE_GAP_EVENT_DISCONNECT:
        if (s_srv_connected && !s_srv_authenticated && s_srv_unauth_rejects == 0U &&
            s_srv_pwr_err == ESP_OK) {
            /* Peer connected without completing authentication (e.g. ATT rejection). */
            s_srv_unauth_rejects++;
        }
        s_srv_conn_handle = BLE_HS_CONN_HANDLE_NONE;
        s_srv_notify_enabled = false;
        s_srv_peer_disconnected = true;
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

    /* 2. Verify invalid conn-handle TX power call fails closed. */
    int8_t dummy = 0;
    out->pwr_fail_closed_ok = (fg_tx_power_apply_ble_conn_handle(0xFFFFU, &dummy) != ESP_OK);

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
        configure_nimble_sm(true, false);
        out->svcs_ok = (register_fg_gatt_svcs(true) == 0);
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
    out->ok = out->init_ok && out->svcs_ok && out->power_ok &&
              out->auth_policy_ok && out->pwr_fail_closed_ok && out->guard.all_ok;
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, out->ok, "gatt_selftest");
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

    if (duration_ms < 1000U || duration_ms > 30000U ||
        (passkey_provided && passkey > 999999U)) {
        out->err = ESP_ERR_INVALID_ARG;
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

    s_echo_len = 0U;
    s_srv_require_mitm = require_mitm;
    s_srv_passkey = passkey_provided ? passkey : (esp_random() % 1000000U);
    s_srv_writes = 0U;
    s_srv_reads = 0U;
    s_srv_notifies = 0U;
    s_srv_rx_pkts = 0U;
    s_srv_tx_pkts = 0U;
    s_srv_rx_bytes = 0U;
    s_srv_tx_bytes = 0U;
    s_srv_crc_err = 0U;
    s_srv_unauth_rejects = 0U;
    s_srv_connected = false;
    s_srv_authenticated = false;
    s_srv_notify_enabled = false;
    s_srv_peer_disconnected = false;
    s_srv_done = false;
    s_srv_pwr_err = ESP_OK;
    s_srv_conn_ts_us = 0;
    s_srv_conn_handle = BLE_HS_CONN_HANDLE_NONE;

    fg_ble_prepare_sync_sem();
    esp_err_t first_err = nimble_port_init();
    const char *first_step = "nimble_init";
    const char *stop_reason = "fault";
    bool started = false;
    int64_t t0 = esp_timer_get_time();

    if (first_err == ESP_OK) {
        configure_nimble_sm(require_mitm, false);
        if (register_fg_gatt_svcs(require_mitm) != 0) {
            first_err = ESP_FAIL;
            first_step = "gatt_svcs";
            stop_reason = "fault";
            (void)nimble_port_deinit();
            goto done;
        }
        ble_hs_cfg.sync_cb = fg_ble_on_sync_cb;
        nimble_port_freertos_init(fg_ble_host_task);
        started = true;

        if (xSemaphoreTake(fg_ble_sync_sem, pdMS_TO_TICKS(3000)) != pdTRUE) {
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
        s_status_pwr_dbm = actual_pwr;
        out->ble_pwr_dbm = actual_pwr;

        const char *gate_reason = NULL;
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_GATT, &gate_reason)) {
            first_err = ESP_ERR_INVALID_STATE;
            first_step = "tx_gate";
            stop_reason = gate_reason ? gate_reason : "tx_gate";
            goto teardown;
        }

        if (require_mitm && pk_cb != NULL) {
            pk_cb(s_srv_passkey, pk_ctx);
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
            first_err = ESP_FAIL;
            first_step = "adv_set_fields";
            stop_reason = "fault";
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
            first_err = ESP_FAIL;
            first_step = "adv_rsp_set_fields";
            stop_reason = "fault";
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
            first_err = ESP_FAIL;
            first_step = "adv_start";
            stop_reason = "fault";
            goto teardown;
        }

        first_err = ESP_OK;
        first_step = "ok";
        stop_reason = "completed";

        int64_t deadline_us = esp_timer_get_time() + (int64_t)duration_ms * 1000LL;
        while (!s_srv_done && esp_timer_get_time() < deadline_us) {
            if (s_srv_pwr_err != ESP_OK) {
                first_err = s_srv_pwr_err;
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
            if (s_srv_connected && !s_srv_authenticated &&
                s_srv_conn_handle != BLE_HS_CONN_HANDLE_NONE &&
                (esp_timer_get_time() - s_srv_conn_ts_us) >= FG_GATT_AUTH_TIMEOUT_US) {
                s_srv_unauth_rejects++;
                (void)ble_gap_terminate(s_srv_conn_handle, BLE_ERR_AUTH_FAIL);
                stop_reason = "auth_timeout";
                break;
            }
            vTaskDelay(pdMS_TO_TICKS(FG_GATT_POLL_STEP_MS));
        }

        if (s_srv_pwr_err != ESP_OK) {
            first_err = s_srv_pwr_err;
            first_step = "tx_power_conn";
            stop_reason = "tx_power_fault";
        } else if (first_err == ESP_OK && s_srv_peer_disconnected &&
                   strcmp(stop_reason, "auth_timeout") != 0) {
            stop_reason = s_srv_authenticated ? "peer_disconnect" : "auth_reject";
        }

        (void)ble_gap_adv_stop();
        if (s_srv_conn_handle != BLE_HS_CONN_HANDLE_NONE) {
            (void)ble_gap_terminate(s_srv_conn_handle, BLE_ERR_REM_USER_CONN_TERM);
            vTaskDelay(pdMS_TO_TICKS(50));
        }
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
    out->authenticated = s_srv_authenticated;
    out->unauth_rejects = s_srv_unauth_rejects;
    out->writes = s_srv_writes;
    out->reads = s_srv_reads;
    out->notifies = s_srv_notifies;
    out->rx_pkts = s_srv_rx_pkts;
    out->tx_pkts = s_srv_tx_pkts;
    out->rx_bytes = s_srv_rx_bytes;
    out->tx_bytes = s_srv_tx_bytes;
    out->crc_err = s_srv_crc_err;
    out->integrity_ok = s_srv_authenticated && (s_srv_writes > 0U) &&
                        ((s_srv_reads > 0U) || (s_srv_notifies > 0U)) &&
                        (s_srv_crc_err == 0U);
    out->ble_pwr_dbm = s_status_pwr_dbm;
    out->guard = radio_hal_check_guard(true);
    out->step = first_step;
    out->stop_reason = stop_reason;
    out->err = first_err;
    out->ok = (first_err == ESP_OK);
    if (!out->ok && strcmp(first_step, "tx_gate") != 0 &&
        strcmp(first_step, "expired") != 0 && strcmp(first_step, "cancelled") != 0 &&
        strcmp(first_step, "disarmed") != 0) {
        fg_tx_gate_disarm(strcmp(stop_reason, "tx_power_fault") == 0 ? "tx_power_fault" : "fault");
    }
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, out->ok, first_step);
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
    bool connected;
    bool disconnected;
    bool authenticated;
    bool auth_failed;
    bool svc_found;
    bool chr_found;
    bool cccd_found;
    bool subscribed;
    bool wrote;
    bool notify_rx;
    bool read_ok;
    esp_err_t pwr_err;
    int8_t conn_pwr_dbm;
    uint8_t rx_buf[FG_GATT_ECHO_MAX];
    uint16_t rx_len;
    uint8_t notify_buf[FG_GATT_ECHO_MAX];
    uint16_t notify_len;
    uint32_t rx_bytes;
    uint32_t tx_bytes;
    int status;
} gatt_cli_ctx_t;

static gatt_cli_ctx_t s_cli;
static StaticSemaphore_t s_cli_sem_buf;
static StaticSemaphore_t s_cli_notify_buf;

static bool cli_wait_gated(SemaphoreHandle_t sem, uint32_t timeout_ms,
                           const char **stop_reason_out, bool *gate_failed_out)
{
    if (gate_failed_out != NULL) *gate_failed_out = false;
    int64_t deadline = esp_timer_get_time() + (int64_t)timeout_ms * 1000LL;
    for (;;) {
        if (s_cli.pwr_err != ESP_OK) {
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

static int cli_read_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                       struct ble_gatt_attr *attr, void *arg)
{
    (void)conn_handle;
    (void)arg;
    if (error->status == 0 && attr != NULL && attr->om != NULL) {
        uint16_t copied = 0U;
        if (ble_hs_mbuf_to_flat(attr->om, s_cli.rx_buf, FG_GATT_ECHO_MAX, &copied) == 0) {
            s_cli.rx_len = copied;
            s_cli.rx_bytes += copied;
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

static int cli_sub_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                      struct ble_gatt_attr *attr, void *arg)
{
    (void)conn_handle;
    (void)attr;
    (void)arg;
    if (error->status == 0) {
        s_cli.subscribed = true;
    }
    s_cli.status = error->status;
    xSemaphoreGive(s_cli.done);
    return 0;
}

static int cli_disc_dsc_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                           uint16_t chr_val_handle, const struct ble_gatt_dsc *dsc, void *arg)
{
    (void)conn_handle;
    (void)chr_val_handle;
    (void)arg;
    if (error->status == 0 && dsc != NULL) {
        if (ble_uuid_u16(&dsc->uuid.u) == BLE_GATT_DSC_CLT_CFG_UUID16) {
            s_cli.cccd_handle = dsc->handle;
            s_cli.cccd_found = true;
        }
        return 0;
    }
    s_cli.status = (error->status == BLE_HS_EDONE) ? 0 : error->status;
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
    switch (event->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (event->connect.status == 0) {
            s_cli.conn_handle = event->connect.conn_handle;
            s_cli.connected = true;
            /* Fail-closed connection TX power enforcement: never ignore error. */
            int8_t conn_pwr = 0;
            esp_err_t perr = fg_tx_power_apply_ble_conn_handle(event->connect.conn_handle, &conn_pwr);
            if (perr != ESP_OK) {
                s_cli.pwr_err = perr;
                (void)ble_gap_terminate(event->connect.conn_handle, BLE_ERR_REM_USER_CONN_TERM);
                fg_tx_gate_disarm("tx_power_fault");
                s_cli.status = -1;
                xSemaphoreGive(s_cli.done);
                return 0;
            }
            s_cli.conn_pwr_dbm = conn_pwr;
        }
        s_cli.status = event->connect.status;
        xSemaphoreGive(s_cli.done);
        break;

    case BLE_GAP_EVENT_ENC_CHANGE: {
        struct ble_gap_conn_desc desc;
        bool ok = (event->enc_change.status == 0) &&
                  (ble_gap_conn_find(event->enc_change.conn_handle, &desc) == 0) &&
                  (gatt_check_sec_policy(&desc.sec_state, s_cli.require_mitm) == 0);
        if (ok) {
            s_cli.authenticated = true;
        } else {
            s_cli.auth_failed = true;
            (void)ble_gap_terminate(event->enc_change.conn_handle, BLE_ERR_AUTH_FAIL);
        }
        s_cli.status = event->enc_change.status;
        xSemaphoreGive(s_cli.done);
        break;
    }

    case BLE_GAP_EVENT_PASSKEY_ACTION: {
        struct ble_sm_io pkey = {0};
        pkey.action = event->passkey.params.action;
        if (event->passkey.params.action == BLE_SM_IOACT_INPUT) {
            pkey.passkey = s_cli.passkey;
            (void)ble_sm_inject_io(event->passkey.conn_handle, &pkey);
        } else if (event->passkey.params.action == BLE_SM_IOACT_NUMCMP) {
            pkey.numcmp_accept = (!s_cli.require_mitm) ? 1 : 0;
            (void)ble_sm_inject_io(event->passkey.conn_handle, &pkey);
        }
        break;
    }

    case BLE_GAP_EVENT_NOTIFY_RX:
        if (event->notify_rx.om != NULL) {
            uint16_t copied = 0U;
            if (ble_hs_mbuf_to_flat(event->notify_rx.om, s_cli.notify_buf,
                                    FG_GATT_ECHO_MAX, &copied) == 0) {
                s_cli.notify_len = copied;
                s_cli.rx_bytes += copied;
                s_cli.notify_rx = true;
                xSemaphoreGive(s_cli.notify_sem);
            }
        }
        break;

    case BLE_GAP_EVENT_DISCONNECT:
        s_cli.conn_handle = BLE_HS_CONN_HANDLE_NONE;
        s_cli.disconnected = true;
        xSemaphoreGive(s_cli.done);
        break;

    default:
        break;
    }
    return 0;
}

esp_err_t ble_gatt_client_ping_ex(const uint8_t addr[6], uint8_t addr_type,
                                  uint32_t timeout_ms, const char *msg,
                                  bool require_mitm, uint32_t passkey,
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
    if (addr == NULL || addr_type > 1U || timeout_ms < 1000U || timeout_ms > 15000U ||
        msg_len == 0U || msg_len > 24U || passkey > 999999U) {
        out->err = ESP_ERR_INVALID_ARG;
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

    memset(&s_cli, 0, sizeof(s_cli));
    s_cli.conn_handle = BLE_HS_CONN_HANDLE_NONE;
    s_cli.require_mitm = require_mitm;
    s_cli.passkey = passkey;
    s_cli.pwr_err = ESP_OK;
    s_cli.done = xSemaphoreCreateBinaryStatic(&s_cli_sem_buf);
    s_cli.notify_sem = xSemaphoreCreateBinaryStatic(&s_cli_notify_buf);

    fg_ble_prepare_sync_sem();
    esp_err_t first_err = nimble_port_init();
    const char *first_step = "nimble_init";
    const char *stop_reason = "fault";
    bool started = false;
    int64_t t0 = esp_timer_get_time();

    if (first_err == ESP_OK) {
        configure_nimble_sm(require_mitm, true);
        ble_hs_cfg.sync_cb = fg_ble_on_sync_cb;
        nimble_port_freertos_init(fg_ble_host_task);
        started = true;

        if (xSemaphoreTake(fg_ble_sync_sem, pdMS_TO_TICKS(3000)) != pdTRUE) {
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
        s_cli.conn_pwr_dbm = actual_pwr;

        const char *gate_reason = NULL;
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_GATT, &gate_reason)) {
            first_err = ESP_ERR_INVALID_STATE;
            first_step = "tx_gate";
            stop_reason = gate_reason ? gate_reason : "tx_gate";
            goto teardown;
        }

        ble_addr_t peer = {.type = addr_type};
        memcpy(peer.val, addr, 6U);
        (void)xSemaphoreTake(s_cli.done, 0);
        if (ble_gap_connect(fg_ble_own_addr_type, &peer, (int32_t)timeout_ms,
                            NULL, cli_gap_event_cb, NULL) != 0) {
            first_err = ESP_FAIL;
            first_step = "connect_start";
            stop_reason = "fault";
            goto teardown;
        }
        bool gate_fail = false;
        const char *wait_reason = NULL;
        if (!cli_wait_gated(s_cli.done, timeout_ms + 500U, &wait_reason, &gate_fail) ||
            !s_cli.connected || s_cli.pwr_err != ESP_OK) {
            (void)ble_gap_conn_cancel();
            if (s_cli.pwr_err != ESP_OK) {
                first_err = s_cli.pwr_err;
                first_step = "tx_power_conn";
                stop_reason = "tx_power_fault";
            } else if (gate_fail) {
                first_err = ESP_ERR_INVALID_STATE;
                first_step = wait_reason ? wait_reason : "disarmed";
                stop_reason = first_step;
            } else {
                first_err = ESP_ERR_TIMEOUT;
                first_step = "connect_timeout";
                stop_reason = "timeout";
            }
            goto disc;
        }
        out->ble_pwr_dbm = s_cli.conn_pwr_dbm;

        /* Initiate encrypted (+MITM) pairing before any GATT access. */
        (void)xSemaphoreTake(s_cli.done, 0);
        if (ble_gap_security_initiate(s_cli.conn_handle) != 0) {
            first_err = ESP_FAIL;
            first_step = "auth_start";
            stop_reason = "auth_reject";
            goto disc;
        }
        if (!cli_wait_gated(s_cli.done, 5000U, &wait_reason, &gate_fail) ||
            !s_cli.authenticated || s_cli.auth_failed) {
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

        (void)xSemaphoreTake(s_cli.done, 0);
        if (ble_gattc_disc_svc_by_uuid(s_cli.conn_handle, &k_svc_uuid.u,
                                       cli_disc_svc_cb, NULL) != 0 ||
            !cli_wait_gated(s_cli.done, 3000U, &wait_reason, &gate_fail) ||
            !s_cli.svc_found) {
            first_err = gate_fail ? ESP_ERR_INVALID_STATE : ESP_FAIL;
            first_step = gate_fail ? (wait_reason ? wait_reason : "disarmed") : "disc_svc";
            stop_reason = gate_fail ? first_step : "fault";
            goto disc;
        }

        (void)xSemaphoreTake(s_cli.done, 0);
        if (ble_gattc_disc_chrs_by_uuid(s_cli.conn_handle, s_cli.svc_start, s_cli.svc_end,
                                        &k_echo_uuid.u, cli_disc_chr_cb, NULL) != 0 ||
            !cli_wait_gated(s_cli.done, 3000U, &wait_reason, &gate_fail) ||
            !s_cli.chr_found) {
            first_err = gate_fail ? ESP_ERR_INVALID_STATE : ESP_FAIL;
            first_step = gate_fail ? (wait_reason ? wait_reason : "disarmed") : "disc_chr";
            stop_reason = gate_fail ? first_step : "fault";
            goto disc;
        }

        /* Subscribe to ECHO notifications (discover CCCD 0x2902 and write 0x0001). */
        if (s_cli.chr_handle < s_cli.svc_end) {
            (void)xSemaphoreTake(s_cli.done, 0);
            if (ble_gattc_disc_all_dscs(s_cli.conn_handle, s_cli.chr_handle, s_cli.svc_end,
                                        cli_disc_dsc_cb, NULL) == 0 &&
                cli_wait_gated(s_cli.done, 2000U, &wait_reason, &gate_fail) &&
                s_cli.cccd_found) {
                uint8_t cccd_val[2] = { 0x01U, 0x00U };
                (void)xSemaphoreTake(s_cli.done, 0);
                if (ble_gattc_write_flat(s_cli.conn_handle, s_cli.cccd_handle,
                                         cccd_val, sizeof(cccd_val), cli_sub_cb, NULL) == 0) {
                    (void)cli_wait_gated(s_cli.done, 2000U, &wait_reason, &gate_fail);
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

        (void)xSemaphoreTake(s_cli.notify_sem, 0);
        (void)xSemaphoreTake(s_cli.done, 0);
        if (ble_gattc_write_flat(s_cli.conn_handle, s_cli.chr_handle,
                                 req_buf, (uint16_t)req_n, cli_write_cb, NULL) != 0 ||
            !cli_wait_gated(s_cli.done, 3000U, &wait_reason, &gate_fail) ||
            !s_cli.wrote) {
            first_err = gate_fail ? ESP_ERR_INVALID_STATE : ESP_FAIL;
            first_step = gate_fail ? (wait_reason ? wait_reason : "disarmed") : "gatt_write";
            stop_reason = gate_fail ? first_step : "fault";
            goto disc;
        }
        s_cli.tx_bytes += (uint32_t)req_n;

        /* Wait briefly for Notify echo if subscribed. */
        if (s_cli.subscribed) {
            (void)cli_wait_gated(s_cli.notify_sem, 1000U, &wait_reason, &gate_fail);
            if (gate_fail) {
                first_err = ESP_ERR_INVALID_STATE;
                first_step = wait_reason ? wait_reason : "disarmed";
                stop_reason = first_step;
                goto disc;
            }
            if (s_cli.notify_rx) {
                out->notify_ok = verify_fgack_payload(s_cli.notify_buf, s_cli.notify_len,
                                                      1U, payload, crc);
            }
        }

        (void)xSemaphoreTake(s_cli.done, 0);
        if (ble_gattc_read(s_cli.conn_handle, s_cli.chr_handle, cli_read_cb, NULL) != 0 ||
            !cli_wait_gated(s_cli.done, 3000U, &wait_reason, &gate_fail) ||
            !s_cli.read_ok) {
            first_err = gate_fail ? ESP_ERR_INVALID_STATE : ESP_FAIL;
            first_step = gate_fail ? (wait_reason ? wait_reason : "disarmed") : "gatt_read";
            stop_reason = gate_fail ? first_step : "fault";
            goto disc;
        }

        out->echo_match = verify_fgack_payload(s_cli.rx_buf, s_cli.rx_len, 1U, payload, crc);
        out->integrity_ok = s_cli.authenticated && s_cli.wrote && s_cli.read_ok && out->echo_match;
        first_err = out->integrity_ok ? ESP_OK : ESP_FAIL;
        first_step = out->integrity_ok ? "ok" : "integrity_fail";
        stop_reason = out->integrity_ok ? "completed" : "fault";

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
    out->authenticated = s_cli.authenticated;
    out->svc_found = s_cli.svc_found;
    out->chr_found = s_cli.chr_found;
    out->subscribed = s_cli.subscribed;
    out->wrote = s_cli.wrote;
    out->read_ok = s_cli.read_ok;
    out->read_len = s_cli.rx_len;
    out->rx_bytes = s_cli.rx_bytes;
    out->tx_bytes = s_cli.tx_bytes;
    out->guard = radio_hal_check_guard(true);
    out->step = first_step;
    out->stop_reason = stop_reason;
    out->err = first_err;
    out->ok = (first_err == ESP_OK);
    if (!out->ok && strcmp(stop_reason, "tx_power_fault") == 0) {
        fg_tx_gate_disarm("tx_power_fault");
    }
    (void)radio_hal_release(RADIO_OWNER_BLE_RX, out->ok, first_step);
    return first_err;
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

#endif
