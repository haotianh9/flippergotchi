/*
 * FlipperGotchi Radio OS — Common low-power TX control & readback implementation.
 * Zero heap allocation; protected by FreeRTOS critical section.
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
    case ESP_PWR_LVL_N12: return -12;
    case ESP_PWR_LVL_N9:  return -9;
    case ESP_PWR_LVL_N6:  return -6;
    case ESP_PWR_LVL_N3:  return -3;
    case ESP_PWR_LVL_N0:  return 0;
    case ESP_PWR_LVL_P3:  return 3;
    case ESP_PWR_LVL_P6:  return 6;
    case ESP_PWR_LVL_P9:  return 9;
    default:              return 127; /* unknown -> fail closed */
    }
}
#endif

esp_err_t fg_tx_power_set_wifi_qdbm(int8_t qdbm)
{
    if (qdbm < FG_TX_PWR_WIFI_MIN_QDBM || qdbm > FG_TX_PWR_WIFI_CAP_QDBM) {
        return ESP_ERR_INVALID_ARG;
    }
    portENTER_CRITICAL(&s_pwr_mux);
    s_pwr.wifi_req_qdbm = qdbm;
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
    if (got > FG_TX_PWR_WIFI_CAP_QDBM) {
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
    portEXIT_CRITICAL(&s_pwr_mux);

    if (req < FG_TX_PWR_BLE_MIN_DBM || req > FG_TX_PWR_BLE_CAP_DBM) {
        return ESP_ERR_INVALID_ARG;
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
    int8_t adv_dbm = 0;
    for (int i = 0; i < 3; i++) {
        esp_power_level_t got_lvl = esp_ble_tx_power_get(types[i]);
        int8_t got_dbm = esp_lvl_to_dbm(got_lvl);
        if (got_dbm > FG_TX_PWR_BLE_CAP_DBM) {
            ESP_LOGW("fg_tx_pwr", "ble_tx_power_get(%s) out of cap: %d", names[i], (int)got_dbm);
            return ESP_FAIL;
        }
        if (types[i] == ESP_BLE_PWR_TYPE_ADV) {
            adv_dbm = got_dbm;
        }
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

esp_err_t fg_tx_power_apply_ble_conn(int8_t *actual_dbm_out)
{
#if FG_PWR_BLE_BUILT
    portENTER_CRITICAL(&s_pwr_mux);
    int8_t req = s_pwr.ble_req_dbm;
    portEXIT_CRITICAL(&s_pwr_mux);

    if (req < FG_TX_PWR_BLE_MIN_DBM || req > FG_TX_PWR_BLE_CAP_DBM) {
        return ESP_ERR_INVALID_ARG;
    }
    esp_power_level_t lvl = dbm_to_esp_lvl(req);
    esp_err_t err = esp_ble_tx_power_set(ESP_BLE_PWR_TYPE_CONN_HDL0, lvl);
    if (err != ESP_OK) {
        ESP_LOGW("fg_tx_pwr", "ble_tx_power_set(CONN_HDL0) failed: %d", (int)err);
        return err;
    }
    esp_power_level_t got_lvl = esp_ble_tx_power_get(ESP_BLE_PWR_TYPE_CONN_HDL0);
    int8_t got_dbm = esp_lvl_to_dbm(got_lvl);
    if (got_dbm > FG_TX_PWR_BLE_CAP_DBM) {
        ESP_LOGW("fg_tx_pwr", "ble_tx_power_get(CONN_HDL0) out of cap: %d", (int)got_dbm);
        return ESP_FAIL;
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
    (void)actual_dbm_out;
    return ESP_ERR_NOT_SUPPORTED;
#endif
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

    portENTER_CRITICAL(&s_pwr_mux);
    s_pwr = saved;
    portEXIT_CRITICAL(&s_pwr_mux);

    out->ok = out->defaults_ok && out->wifi_high_rejected && out->wifi_low_rejected &&
              out->ble_high_rejected && out->ble_low_rejected && out->sdr_uncalibrated_ok;
    return out->ok;
}
