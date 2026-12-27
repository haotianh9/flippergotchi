/*
 * FlipperGotchi Radio OS — Common low-power TX control & readback implementation.
 * Zero heap allocation; protected by FreeRTOS critical section.
 * Strictly fail-closed on every set/readback/cap violation.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "fg_tx_power.h"

#include <string.h>
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/portmacro.h"

#if defined(CONFIG_FG_LAB_TX_ENABLE) && CONFIG_FG_LAB_TX_ENABLE
#define FG_PWR_TX_BUILT 1
#include "esp_wifi.h"
#if defined(CONFIG_FG_ENABLE_BLE_RX) && CONFIG_FG_ENABLE_BLE_RX && defined(CONFIG_BT_ENABLED) && CONFIG_BT_ENABLED
#define FG_PWR_BLE_BUILT 1
#include "esp_bt.h"
#else
#define FG_PWR_BLE_BUILT 0
#endif
#else
#define FG_PWR_TX_BUILT  0
#define FG_PWR_BLE_BUILT 0
#endif

static portMUX_TYPE s_pwr_mux = portMUX_INITIALIZER_UNLOCKED;
static fg_tx_power_status_t s_pwr = {
    .wifi_req_qdbm = FG_TX_PWR_WIFI_DEFAULT_QDBM,
    .wifi_actual_qdbm = 0,
    .wifi_applied = false,
    .ble_req_dbm = FG_TX_PWR_BLE_DEFAULT_DBM,
    .ble_actual_dbm = 0,
    .ble_applied = false,
    .sdr_calibrated = false,
};

#if FG_PWR_BLE_BUILT
static esp_power_level_t dbm_to_esp_lvl(int8_t dbm)
{
    if (dbm >= 0)   return ESP_PWR_LVL_N0;
    if (dbm >= -3)  return ESP_PWR_LVL_N3;
    if (dbm >= -6)  return ESP_PWR_LVL_N6;
    if (dbm >= -9)  return ESP_PWR_LVL_N9;
    return ESP_PWR_LVL_N12;
}

static int8_t esp_lvl_to_dbm(esp_power_level_t lvl)
{
    switch (lvl) {
    case ESP_PWR_LVL_N24: return -24;
    case ESP_PWR_LVL_N21: return -21;
    case ESP_PWR_LVL_N18: return -18;
    case ESP_PWR_LVL_N15: return -15;
    case ESP_PWR_LVL_N12: return -12;
    case ESP_PWR_LVL_N9:  return -9;
    case ESP_PWR_LVL_N6:  return -6;
    case ESP_PWR_LVL_N3:  return -3;
    case ESP_PWR_LVL_N0:  return 0;
    case ESP_PWR_LVL_P3:  return 3;
    case ESP_PWR_LVL_P6:  return 6;
    case ESP_PWR_LVL_P9:  return 9;
    case ESP_PWR_LVL_P12: return 12;
    case ESP_PWR_LVL_P15: return 15;
    case ESP_PWR_LVL_P18: return 18;
    case ESP_PWR_LVL_P20: return 20;
    default:              return 127; /* ESP_PWR_LVL_INVALID or unknown -> fail closed */
    }
}
#endif

bool fg_tx_power_verify_wifi_readback(int8_t req_qdbm, int8_t got_qdbm)
{
    if (req_qdbm < FG_TX_PWR_WIFI_MIN_QDBM || req_qdbm > FG_TX_PWR_WIFI_CAP_QDBM) {
        return false;
    }
    if (got_qdbm < FG_TX_PWR_WIFI_MIN_QDBM || got_qdbm > FG_TX_PWR_WIFI_CAP_QDBM) {
        return false;
    }
    /* ESP32-S3 maps requested quarter-dBm down to quantized step; actual must never exceed req. */
    return (got_qdbm <= req_qdbm);
}

bool fg_tx_power_verify_ble_readback(int8_t req_dbm, int8_t got_dbm)
{
    if (req_dbm < FG_TX_PWR_BLE_MIN_DBM || req_dbm > FG_TX_PWR_BLE_CAP_DBM) {
        return false;
    }
    if (got_dbm < -24 || got_dbm > FG_TX_PWR_BLE_CAP_DBM) {
        return false;
    }
    /* Controller quantizes in 3 dBm steps downwards; readback must never exceed requested level. */
    return (got_dbm <= req_dbm);
}

esp_err_t fg_tx_power_set_wifi_qdbm(int8_t qdbm)
{
    if (qdbm < FG_TX_PWR_WIFI_MIN_QDBM || qdbm > FG_TX_PWR_WIFI_CAP_QDBM) {
        return ESP_ERR_INVALID_ARG;
    }
    portENTER_CRITICAL(&s_pwr_mux);
    s_pwr.wifi_req_qdbm = qdbm;
    s_pwr.wifi_applied = false;
    portEXIT_CRITICAL(&s_pwr_mux);
    return ESP_OK;
}

esp_err_t fg_tx_power_set_ble_dbm(int8_t dbm)
{
    if (dbm < FG_TX_PWR_BLE_MIN_DBM || dbm > FG_TX_PWR_BLE_CAP_DBM) {
        return ESP_ERR_INVALID_ARG;
    }
    portENTER_CRITICAL(&s_pwr_mux);
    s_pwr.ble_req_dbm = dbm;
    s_pwr.ble_applied = false;
    portEXIT_CRITICAL(&s_pwr_mux);
    return ESP_OK;
}

void fg_tx_power_get_status(fg_tx_power_status_t *out)
{
    if (out == NULL) {
        return;
    }
    portENTER_CRITICAL(&s_pwr_mux);
    *out = s_pwr;
    out->sdr_calibrated = false;
    portEXIT_CRITICAL(&s_pwr_mux);
}

esp_err_t fg_tx_power_apply_wifi(int8_t *actual_qdbm_out)
{
#if FG_PWR_TX_BUILT
    portENTER_CRITICAL(&s_pwr_mux);
    int8_t req = s_pwr.wifi_req_qdbm;
    s_pwr.wifi_applied = false;
    portEXIT_CRITICAL(&s_pwr_mux);

    if (req < FG_TX_PWR_WIFI_MIN_QDBM || req > FG_TX_PWR_WIFI_CAP_QDBM) {
        return ESP_ERR_INVALID_ARG;
    }
    esp_err_t err = esp_wifi_set_max_tx_power(req);
    if (err != ESP_OK) {
        return err;
    }
    int8_t got = 0;
    err = esp_wifi_get_max_tx_power(&got);
    if (err != ESP_OK) {
        return err;
    }
    if (!fg_tx_power_verify_wifi_readback(req, got)) {
        ESP_LOGW("fg_tx_pwr", "wifi_tx_power readback violated cap/req: req=%d got=%d",
                 (int)req, (int)got);
        return ESP_FAIL;
    }
    portENTER_CRITICAL(&s_pwr_mux);
    s_pwr.wifi_actual_qdbm = got;
    s_pwr.wifi_applied = true;
    portEXIT_CRITICAL(&s_pwr_mux);
    if (actual_qdbm_out != NULL) {
        *actual_qdbm_out = got;
    }
    return ESP_OK;
#else
    (void)actual_qdbm_out;
    return ESP_ERR_NOT_SUPPORTED;
#endif
}

esp_err_t fg_tx_power_apply_ble(int8_t *actual_dbm_out)
{
#if FG_PWR_BLE_BUILT
    portENTER_CRITICAL(&s_pwr_mux);
    int8_t req = s_pwr.ble_req_dbm;
    s_pwr.ble_applied = false;
    portEXIT_CRITICAL(&s_pwr_mux);

    if (req < FG_TX_PWR_BLE_MIN_DBM || req > FG_TX_PWR_BLE_CAP_DBM) {
        return ESP_ERR_INVALID_ARG;
    }
    /* Controller TX power APIs dereference internal state if BT controller is not enabled. */
    if (esp_bt_controller_get_status() != ESP_BT_CONTROLLER_STATUS_ENABLED) {
        ESP_LOGW("fg_tx_pwr", "ble_tx_power_apply rejected: bt controller not enabled");
        return ESP_ERR_INVALID_STATE;
    }
    esp_power_level_t lvl = dbm_to_esp_lvl(req);
    const esp_ble_power_type_t types[3] = {
        ESP_BLE_PWR_TYPE_DEFAULT,
        ESP_BLE_PWR_TYPE_ADV,
        ESP_BLE_PWR_TYPE_SCAN,
    };
    const char *names[3] = { "DEFAULT", "ADV", "SCAN" };
    for (int i = 0; i < 3; i++) {
        esp_err_t err = esp_ble_tx_power_set(types[i], lvl);
        if (err != ESP_OK) {
            ESP_LOGW("fg_tx_pwr", "ble_tx_power_set(%s) failed: %d", names[i], (int)err);
            return err;
        }
    }
    /* Also cap initiating state (Central connection creation packets) before connect. */
    esp_err_t init_err = esp_ble_tx_power_set_enhanced(ESP_BLE_ENHANCED_PWR_TYPE_INIT, 0U, lvl);
    if (init_err != ESP_OK) {
        ESP_LOGW("fg_tx_pwr", "ble_tx_power_set_enhanced(INIT) failed: %d", (int)init_err);
        return init_err;
    }

    int8_t adv_dbm = 127;
    for (int i = 0; i < 3; i++) {
        esp_power_level_t got_lvl = esp_ble_tx_power_get(types[i]);
        if (got_lvl == ESP_PWR_LVL_INVALID) {
            ESP_LOGW("fg_tx_pwr", "ble_tx_power_get(%s) invalid", names[i]);
            return ESP_FAIL;
        }
        int8_t got_dbm = esp_lvl_to_dbm(got_lvl);
        if (!fg_tx_power_verify_ble_readback(req, got_dbm)) {
            ESP_LOGW("fg_tx_pwr", "ble_tx_power_get(%s) out of cap/req: req=%d got=%d",
                     names[i], (int)req, (int)got_dbm);
            return ESP_FAIL;
        }
        if (types[i] == ESP_BLE_PWR_TYPE_ADV) {
            adv_dbm = got_dbm;
        }
    }
    esp_power_level_t init_lvl = esp_ble_tx_power_get_enhanced(ESP_BLE_ENHANCED_PWR_TYPE_INIT, 0U);
    if (init_lvl == ESP_PWR_LVL_INVALID) {
        ESP_LOGW("fg_tx_pwr", "ble_tx_power_get_enhanced(INIT) invalid");
        return ESP_FAIL;
    }
    int8_t init_dbm = esp_lvl_to_dbm(init_lvl);
    if (!fg_tx_power_verify_ble_readback(req, init_dbm)) {
        ESP_LOGW("fg_tx_pwr", "ble_tx_power_get_enhanced(INIT) out of cap/req: req=%d got=%d",
                 (int)req, (int)init_dbm);
        return ESP_FAIL;
    }

    portENTER_CRITICAL(&s_pwr_mux);
    s_pwr.ble_actual_dbm = adv_dbm;
    s_pwr.ble_applied = true;
    portEXIT_CRITICAL(&s_pwr_mux);
    if (actual_dbm_out != NULL) {
        *actual_dbm_out = adv_dbm;
    }
    return ESP_OK;
#else
    (void)actual_dbm_out;
    return ESP_ERR_NOT_SUPPORTED;
#endif
}

esp_err_t fg_tx_power_apply_ble_conn_handle(uint16_t conn_handle, int8_t *actual_dbm_out)
{
#if FG_PWR_BLE_BUILT
    portENTER_CRITICAL(&s_pwr_mux);
    int8_t req = s_pwr.ble_req_dbm;
    s_pwr.ble_applied = false;
    portEXIT_CRITICAL(&s_pwr_mux);

    if (req < FG_TX_PWR_BLE_MIN_DBM || req > FG_TX_PWR_BLE_CAP_DBM) {
        return ESP_ERR_INVALID_ARG;
    }
    /* Reject invalid/reserved HCI connection handles BEFORE touching controller APIs. */
    if (conn_handle > FG_TX_PWR_BLE_MAX_CONN_HANDLE) {
        ESP_LOGW("fg_tx_pwr", "ble_tx_power_apply_conn rejected invalid handle=%u",
                 (unsigned)conn_handle);
        return ESP_ERR_INVALID_ARG;
    }
    /* Controller TX power APIs dereference internal state if BT controller is not enabled. */
    if (esp_bt_controller_get_status() != ESP_BT_CONTROLLER_STATUS_ENABLED) {
        ESP_LOGW("fg_tx_pwr", "ble_tx_power_apply_conn(hdl=%u) rejected: bt controller not enabled",
                 (unsigned)conn_handle);
        return ESP_ERR_INVALID_STATE;
    }
    esp_power_level_t lvl = dbm_to_esp_lvl(req);
    esp_err_t err = esp_ble_tx_power_set_enhanced(ESP_BLE_ENHANCED_PWR_TYPE_CONN, conn_handle, lvl);
    if (err != ESP_OK) {
        ESP_LOGW("fg_tx_pwr", "ble_tx_power_set_enhanced(CONN hdl=%u) failed: %d",
                 (unsigned)conn_handle, (int)err);
        return err;
    }
    esp_power_level_t got_lvl = esp_ble_tx_power_get_enhanced(ESP_BLE_ENHANCED_PWR_TYPE_CONN, conn_handle);
    if (got_lvl == ESP_PWR_LVL_INVALID) {
        ESP_LOGW("fg_tx_pwr", "ble_tx_power_get_enhanced(CONN hdl=%u) invalid",
                 (unsigned)conn_handle);
        return ESP_FAIL;
    }
    int8_t got_dbm = esp_lvl_to_dbm(got_lvl);
    if (!fg_tx_power_verify_ble_readback(req, got_dbm)) {
        ESP_LOGW("fg_tx_pwr", "ble_tx_power_get_enhanced(CONN hdl=%u) out of cap/req: req=%d got=%d",
                 (unsigned)conn_handle, (int)req, (int)got_dbm);
        return ESP_FAIL;
    }
    /* Also keep legacy CONN_HDL0 synced when conn_handle == 0. */
    if (conn_handle == 0U) {
        esp_power_level_t h0_lvl = esp_ble_tx_power_get(ESP_BLE_PWR_TYPE_CONN_HDL0);
        if (h0_lvl == ESP_PWR_LVL_INVALID ||
            !fg_tx_power_verify_ble_readback(req, esp_lvl_to_dbm(h0_lvl))) {
            ESP_LOGW("fg_tx_pwr", "ble_tx_power_get(CONN_HDL0) mismatch/invalid");
            return ESP_FAIL;
        }
    }
    portENTER_CRITICAL(&s_pwr_mux);
    s_pwr.ble_actual_dbm = got_dbm;
    s_pwr.ble_applied = true;
    portEXIT_CRITICAL(&s_pwr_mux);
    if (actual_dbm_out != NULL) {
        *actual_dbm_out = got_dbm;
    }
    return ESP_OK;
#else
    (void)conn_handle;
    (void)actual_dbm_out;
    return ESP_ERR_NOT_SUPPORTED;
#endif
}

esp_err_t fg_tx_power_apply_ble_conn(int8_t *actual_dbm_out)
{
    return fg_tx_power_apply_ble_conn_handle(0U, actual_dbm_out);
}

bool fg_tx_power_selftest(fg_tx_power_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));

    portENTER_CRITICAL(&s_pwr_mux);
    fg_tx_power_status_t saved = s_pwr;
    portEXIT_CRITICAL(&s_pwr_mux);

    out->defaults_ok = (saved.wifi_req_qdbm >= FG_TX_PWR_WIFI_MIN_QDBM &&
                        saved.wifi_req_qdbm <= FG_TX_PWR_WIFI_CAP_QDBM &&
                        saved.ble_req_dbm >= FG_TX_PWR_BLE_MIN_DBM &&
                        saved.ble_req_dbm <= FG_TX_PWR_BLE_CAP_DBM);
    out->wifi_high_rejected = (fg_tx_power_set_wifi_qdbm(80) == ESP_ERR_INVALID_ARG);
    out->wifi_low_rejected  = (fg_tx_power_set_wifi_qdbm(4) == ESP_ERR_INVALID_ARG);
    out->ble_high_rejected  = (fg_tx_power_set_ble_dbm(9) == ESP_ERR_INVALID_ARG);
    out->ble_low_rejected   = (fg_tx_power_set_ble_dbm(-21) == ESP_ERR_INVALID_ARG);
    out->sdr_uncalibrated_ok = !saved.sdr_calibrated;

    /* Readback verification rejects cap exceedance, over-request drift, and invalid levels. */
    out->cap_exceed_rejected =
        fg_tx_power_verify_wifi_readback(8, 8) &&
        !fg_tx_power_verify_wifi_readback(8, 20) &&
        !fg_tx_power_verify_wifi_readback(34, 44) &&
        !fg_tx_power_verify_wifi_readback(8, 4) &&
        fg_tx_power_verify_ble_readback(-9, -9) &&
        !fg_tx_power_verify_ble_readback(-9, 0) &&
        !fg_tx_power_verify_ble_readback(0, 3) &&
        !fg_tx_power_verify_ble_readback(-9, 127);

    /* Calling conn apply with invalid handle or while controller is idle fails closed cleanly. */
    int8_t dummy = 0;
    esp_err_t cerr_bad = fg_tx_power_apply_ble_conn_handle(0xFFFFU, &dummy);
    fg_tx_power_status_t after_bad;
    fg_tx_power_get_status(&after_bad);
    bool bad_hdl_ok = false;
    bool idle_ctrl_ok = true;
#if FG_PWR_BLE_BUILT
    bad_hdl_ok = (cerr_bad == ESP_ERR_INVALID_ARG) &&
                 (fg_tx_power_apply_ble_conn_handle(0x0F00U, &dummy) == ESP_ERR_INVALID_ARG) &&
                 !after_bad.ble_applied;
    if (esp_bt_controller_get_status() != ESP_BT_CONTROLLER_STATUS_ENABLED) {
        esp_err_t cerr_idle = fg_tx_power_apply_ble_conn_handle(0U, &dummy);
        esp_err_t berr_idle = fg_tx_power_apply_ble(&dummy);
        fg_tx_power_status_t after_idle;
        fg_tx_power_get_status(&after_idle);
        idle_ctrl_ok = (cerr_idle == ESP_ERR_INVALID_STATE) &&
                       (berr_idle == ESP_ERR_INVALID_STATE) &&
                       !after_idle.ble_applied;
    }
#else
    bad_hdl_ok = (cerr_bad == ESP_ERR_NOT_SUPPORTED) && !after_bad.ble_applied;
#endif
    out->conn_fail_closed = bad_hdl_ok && idle_ctrl_ok;

    portENTER_CRITICAL(&s_pwr_mux);
    s_pwr = saved;
    portEXIT_CRITICAL(&s_pwr_mux);

    out->ok = out->defaults_ok && out->wifi_high_rejected && out->wifi_low_rejected &&
              out->ble_high_rejected && out->ble_low_rejected && out->sdr_uncalibrated_ok &&
              out->cap_exceed_rejected && out->conn_fail_closed;
    return out->ok;
}
