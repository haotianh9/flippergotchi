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
    int8_t ble_pwr_dbm;
    radio_guard_status_t guard;
} ble_gatt_selftest_t;

typedef struct {
    bool ok;
    bool connected;
    uint32_t lease_id;
    uint32_t duration_ms;
    uint32_t writes;
    uint32_t reads;
    int8_t ble_pwr_dbm;
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    esp_err_t err;
} ble_gatt_srv_result_t;

typedef struct {
    bool ok;
    bool connected;
    bool svc_found;
    bool chr_found;
    bool wrote;
    bool read_ok;
    bool echo_match;
    uint32_t lease_id;
    uint32_t read_len;
    int8_t ble_pwr_dbm;
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    esp_err_t err;
} ble_gatt_cli_result_t;

bool ble_gatt_is_enabled(void);
bool ble_gatt_selftest(ble_gatt_selftest_t *out);
esp_err_t ble_gatt_server_run(uint32_t duration_ms, ble_gatt_srv_result_t *out);
esp_err_t ble_gatt_client_ping(const uint8_t addr[6], uint8_t addr_type,
                               uint32_t timeout_ms, const char *msg,
                               ble_gatt_cli_result_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_BLE_RX_H_ */
