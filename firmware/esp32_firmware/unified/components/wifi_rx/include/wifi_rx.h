/*
 * FlipperGotchi Radio OS — R2 public ESP-IDF Wi-Fi promiscuous RX adapter.
 * Strictly receive-only: no Wi-Fi TX, no association, no raw payload retention.
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_WIFI_RX_H_
#define FG_UNIFIED_WIFI_RX_H_

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "radio_hal.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    bool ok;
    uint32_t lease_id;
    uint8_t channel;
    uint32_t duration_ms;
    uint32_t frames;
    uint32_t mgmt_frames;
    uint32_t data_frames;
    uint32_t ctrl_frames;
    uint32_t rx_err_frames;
    int32_t rssi_min;
    int32_t rssi_max;
    int64_t rssi_sum;
    uint32_t rssi_count;
    int64_t acquire_us;
    int64_t capture_us;
    int64_t release_us;
    radio_guard_status_t guard;
    const char *step;
    esp_err_t err;
} wifi_rx_result_t;

/* Raw promiscuous packet callback (keep fast; invoked in Wi-Fi task context). */
typedef void (*wifi_rx_pkt_cb_t)(const void *pkt, int pkt_type, void *ctx);

/* Initialize event loop once (does not initialize or start esp_wifi yet). */
esp_err_t wifi_rx_init(void);

/* Acquire WIFI_RX lease, capture aggregate promiscuous stats, stop & deinit Wi-Fi. */
esp_err_t wifi_rx_run(uint8_t channel, uint32_t duration_ms, wifi_rx_result_t *out);

/* Passive CSI summary callback (no raw CSI retention; invoked in Wi-Fi task context). */
typedef void (*wifi_rx_csi_cb_t)(const void *csi_info, void *ctx);

/* Session helpers for interactive passive Wi-Fi commands (sniffbeacon/scanall/sniffraw). */
esp_err_t wifi_rx_session_start(uint8_t channel, wifi_rx_pkt_cb_t cb, void *ctx,
                                uint32_t *lease_id_out);
esp_err_t wifi_rx_session_set_channel(uint8_t channel);
esp_err_t wifi_rx_session_stop(bool ok, const char *reason, radio_guard_status_t *guard_out);

/* Passive CSI session helpers (requires CONFIG_ESP_WIFI_CSI_ENABLED=y). */
esp_err_t wifi_rx_csi_start(uint8_t channel, wifi_rx_csi_cb_t cb, void *ctx,
                            uint32_t *lease_id_out);
esp_err_t wifi_rx_csi_stop(bool ok, const char *reason, radio_guard_status_t *guard_out);

/* Lab-only public-IDF Wi-Fi TX services (compiled only when CONFIG_FG_LAB_TX_ENABLE=y;
 * runtime-gated by fg_tx_gate_check). Never logs or retains passphrases. */
typedef struct {
    char ssid[33];
    uint8_t bssid[6];
    uint8_t channel;
    int8_t rssi;
    uint8_t authmode;
} wifi_lab_ap_t;

typedef struct {
    bool ok;
    uint32_t lease_id;
    uint8_t channel;
    uint32_t ap_count;
    int8_t tx_pwr_qdbm;
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    esp_err_t err;
} wifi_lab_scan_result_t;

typedef struct {
    bool ok;
    bool connected;
    uint32_t lease_id;
    uint8_t channel;
    int8_t rssi;
    int8_t tx_pwr_qdbm;
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    esp_err_t err;
} wifi_lab_join_result_t;

typedef struct {
    bool ok;
    uint32_t lease_id;
    uint8_t channel;
    uint32_t duration_ms;
    uint32_t sta_joined;
    int8_t tx_pwr_qdbm;
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    esp_err_t err;
} wifi_lab_ap_result_t;

typedef struct {
    bool ok;
    uint32_t lease_id;
    uint8_t channel;
    uint32_t sent;
    uint32_t requested;
    int8_t tx_pwr_qdbm;
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    esp_err_t err;
} wifi_lab_espnow_result_t;

typedef struct {
    bool ok;
    bool tx_built;
    bool ap_disarmed_rejected;
    bool espnow_disarmed_rejected;
    bool bad_pass_rejected;
    bool bad_ch_rejected;
    bool bad_count_rejected;
} wifi_lab_tx_selftest_t;

esp_err_t wifi_lab_active_scan(uint8_t channel, wifi_lab_ap_t *results,
                               uint32_t max_results, uint32_t *out_count,
                               wifi_lab_scan_result_t *out);
esp_err_t wifi_lab_sta_join(const char *ssid, const char *pass,
                            uint32_t timeout_ms, wifi_lab_join_result_t *out);
esp_err_t wifi_lab_softap_run(const char *ssid, const char *pass,
                              uint8_t channel, uint32_t duration_ms,
                              wifi_lab_ap_result_t *out);
esp_err_t wifi_lab_espnow_ping(uint8_t channel, uint32_t count, const char *msg,
                               wifi_lab_espnow_result_t *out);
bool wifi_lab_tx_selftest(wifi_lab_tx_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_WIFI_RX_H_ */
