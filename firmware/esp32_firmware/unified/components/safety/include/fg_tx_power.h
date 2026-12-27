/*
 * FlipperGotchi Radio OS — Common low-power TX control & readback (TX-B).
 *
 * Wi-Fi uses quarter-dBm units (MIN=8 [2.0 dBm], DEFAULT=8, CAP=34 [8.5 dBm]).
 * BLE uses dBm units (MIN=-12, DEFAULT=-9, CAP=0), mapped to ESP_PWR_LVL_N12..N0.
 * Fail-closed: if set fails or readback exceeds CAP or requested setting,
 * apply clears applied state and returns error immediately.
 * sdr_calibrated is always false (SDR gain steps are uncalibrated DAC indices).
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_TX_POWER_H_
#define FG_UNIFIED_TX_POWER_H_

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

#define FG_TX_PWR_WIFI_MIN_QDBM      8
#define FG_TX_PWR_WIFI_DEFAULT_QDBM  8
#define FG_TX_PWR_WIFI_CAP_QDBM      34

#define FG_TX_PWR_BLE_MIN_DBM        (-12)
#define FG_TX_PWR_BLE_DEFAULT_DBM    (-9)
#define FG_TX_PWR_BLE_CAP_DBM        0
/* Bluetooth Core Spec Vol 4 Part E: valid HCI connection handles are 0x0000..0x0EFF. */
#define FG_TX_PWR_BLE_MAX_CONN_HANDLE 0x0EFFU

typedef struct {
    int8_t wifi_req_qdbm;
    int8_t wifi_actual_qdbm;
    bool wifi_applied;
    int8_t ble_req_dbm;
    int8_t ble_actual_dbm;
    bool ble_applied;
    bool sdr_calibrated;
} fg_tx_power_status_t;

typedef struct {
    bool ok;
    bool defaults_ok;
    bool wifi_high_rejected;
    bool wifi_low_rejected;
    bool ble_high_rejected;
    bool ble_low_rejected;
    bool sdr_uncalibrated_ok;
    bool cap_exceed_rejected;
    bool conn_fail_closed;
} fg_tx_power_selftest_t;

esp_err_t fg_tx_power_set_wifi_qdbm(int8_t qdbm);
esp_err_t fg_tx_power_set_ble_dbm(int8_t dbm);
void fg_tx_power_get_status(fg_tx_power_status_t *out);

bool fg_tx_power_verify_wifi_readback(int8_t req_qdbm, int8_t got_qdbm);
bool fg_tx_power_verify_ble_readback(int8_t req_dbm, int8_t got_dbm);

esp_err_t fg_tx_power_apply_wifi(int8_t *actual_qdbm_out);
esp_err_t fg_tx_power_apply_ble(int8_t *actual_dbm_out);
esp_err_t fg_tx_power_apply_ble_conn(int8_t *actual_dbm_out);
esp_err_t fg_tx_power_apply_ble_conn_handle(uint16_t conn_handle, int8_t *actual_dbm_out);

bool fg_tx_power_selftest(fg_tx_power_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_TX_POWER_H_ */
