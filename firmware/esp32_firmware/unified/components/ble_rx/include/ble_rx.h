/*
 * FlipperGotchi Radio OS — R5b passive observer-only BLE 5.0 scanner.
 * Strictly receive-only: no advertising, no connections, no GATT, no TX.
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
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    esp_err_t err;
} ble_lab_adv_result_t;

/* Lab-only non-connectable BLE test beacon (100..5000 ms, gated by fg_tx_gate). */
esp_err_t ble_lab_adv_run(uint32_t duration_ms, ble_lab_adv_result_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_BLE_RX_H_ */
