/*
 * FlipperGotchi Radio OS — BLE 5.0 observer RX + gated Lab/RC1 beacon & GATT.
 * Never logs or retains peer MAC addresses or advertisement payloads.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_BLE_RX_H_
#define FG_UNIFIED_BLE_RX_H_

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "radio_hal.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    bool ok;
    bool enabled;
    uint32_t lease_id;
    uint32_t duration_ms;
    uint32_t adv_count;
    uint32_t unique_addr_count;
    int32_t rssi_min;
    int32_t rssi_max;
    int64_t rssi_sum;
    uint32_t rssi_count;
    int64_t capture_us;
    radio_guard_status_t guard;
    const char *step;
    esp_err_t err;
} ble_rx_result_t;

bool ble_rx_is_enabled(void);
esp_err_t ble_rx_run(uint32_t duration_ms, ble_rx_result_t *out);

typedef struct {
    bool ok;
    bool enabled;
    uint32_t lease_id;
    uint32_t duration_ms;
    int8_t ble_pwr_dbm;
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    const char *stop_reason;
    esp_err_t err;
} ble_lab_adv_result_t;

/* Non-connectable BLE test beacon (100..5000 ms, gated by FG_TX_SCOPE_BLE_ADV). */
esp_err_t ble_lab_adv_run(uint32_t duration_ms, ble_lab_adv_result_t *out);

typedef struct {
    bool ok;
    bool gatt_built;
    bool init_ok;
    bool svcs_ok;
    bool power_ok;
    bool auth_policy_ok;
    bool unauth_rejected;
    bool pwr_fail_closed_ok;
    int8_t ble_pwr_dbm;
    radio_guard_status_t guard;
} ble_gatt_selftest_t;

typedef struct {
    bool ok;
    bool discovered;
    bool connected;
    bool authenticated;
    bool require_mitm;
    uint32_t unauth_rejects;
    uint32_t lease_id;
    uint32_t duration_ms;
    uint32_t writes;
    uint32_t reads;
    uint32_t notifies;
    uint32_t rx_pkts;
    uint32_t tx_pkts;
    uint32_t rx_bytes;
    uint32_t tx_bytes;
    uint32_t crc_err;
    bool integrity_ok;
    int8_t ble_pwr_dbm;
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    const char *stop_reason;
    esp_err_t err;
} ble_gatt_srv_result_t;

typedef struct {
    bool ok;
    bool discovered;
    bool connected;
    bool authenticated;
    bool require_mitm;
    bool svc_found;
    bool chr_found;
    bool subscribed;
    bool wrote;
    bool notify_ok;
    bool read_ok;
    bool echo_match;
    bool integrity_ok;
    uint32_t lease_id;
    uint32_t read_len;
    uint32_t rx_bytes;
    uint32_t tx_bytes;
    int8_t ble_pwr_dbm;
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    const char *stop_reason;
    esp_err_t err;
} ble_gatt_cli_result_t;

typedef void (*ble_gatt_passkey_cb_t)(uint32_t passkey, void *ctx);

bool ble_gatt_is_enabled(void);
bool ble_gatt_selftest(ble_gatt_selftest_t *out);

esp_err_t ble_gatt_server_run_ex(uint32_t duration_ms, bool require_mitm,
                                 uint32_t passkey, bool passkey_provided,
                                 ble_gatt_passkey_cb_t pk_cb, void *pk_ctx,
                                 ble_gatt_srv_result_t *out);
esp_err_t ble_gatt_server_run(uint32_t duration_ms, ble_gatt_srv_result_t *out);

esp_err_t ble_gatt_client_ping_ex(const uint8_t addr[6], uint8_t addr_type,
                                  uint32_t timeout_ms, const char *msg,
                                  bool require_mitm, uint32_t passkey,
                                  ble_gatt_cli_result_t *out);
esp_err_t ble_gatt_client_ping(const uint8_t addr[6], uint8_t addr_type,
                               uint32_t timeout_ms, const char *msg,
                               ble_gatt_cli_result_t *out);

/* RPA-capable discovery mode: bounded active scan for 128-bit lab GATT service UUID
 * and/or local name prefix, then connect to the peer's live ble_addr_t. */
esp_err_t ble_gatt_client_discover_and_ping_ex(bool match_svc,
                                               const char *name_prefix,
                                               uint32_t scan_ms,
                                               uint32_t timeout_ms,
                                               const char *msg,
                                               bool require_mitm,
                                               uint32_t passkey,
                                               ble_gatt_cli_result_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_BLE_RX_H_ */
