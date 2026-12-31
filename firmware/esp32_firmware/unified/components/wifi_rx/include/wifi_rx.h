/*
 * FlipperGotchi Radio OS — R2 public ESP-IDF Wi-Fi promiscuous RX adapter +
 * RC1-1 low-power standard Wi-Fi lab TX (Active Scan, Owned STA Exchange,
 * WPA2-PSK SoftAP Exchange, Authenticated ESP-NOW Peer Exchange).
 * Passive RX counts frame categories and RSSI aggregates only; never logs
 * or stores passphrases, keys, or peer MAC addresses.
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

/* Diagnostic counters for ESP32-S3 Wi-Fi MAC RX DMA descriptor bounds guard
 * (protects libpp.a wDev_IndicateFrame / wDev_SnifferRxData / wDev_IndicateCtrlFrame
 * against unsigned (first_len - 44) - csi_len underflow on malformed/truncated frames). */
typedef struct {
    uint32_t hook_installs;
    uint32_t rx_total;
    uint32_t rx_csi_ok;
    uint32_t rx_desc_drops;
    uint32_t last_first_w0;
    uint32_t last_end_w0;
    uint32_t last_rx_w0;
    uint32_t last_rx_w1;
    uint32_t last_rx_w7;
    uint16_t last_cnt;
    uint16_t last_csi_len;
    uint8_t last_promisc;
} wifi_rx_desc_guard_stats_t;

void wifi_rx_get_desc_guard_stats(wifi_rx_desc_guard_stats_t *out);

/* Lab-only public-IDF Wi-Fi TX services (compiled only when CONFIG_FG_LAB_TX_ENABLE=y;
 * runtime-gated by fg_tx_gate_check / fg_tx_gate_poll_active). Never logs or retains passphrases. */
#define WIFI_LAB_ECHO_PORT_DEFAULT 3333U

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
    const char *stop_reason;
    esp_err_t err;
} wifi_lab_scan_result_t;

typedef struct {
    bool ok;
    bool connected;
    bool ip_acquired;
    uint32_t lease_id;
    uint8_t channel;
    int8_t rssi;
    uint32_t rx_pkts;
    uint32_t tx_pkts;
    uint32_t rx_bytes;
    uint32_t tx_bytes;
    uint32_t crc_err;
    bool integrity_ok;
    int8_t tx_pwr_qdbm;
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    const char *stop_reason;
    esp_err_t err;
} wifi_lab_join_result_t;

typedef struct {
    bool ok;
    uint32_t lease_id;
    uint8_t channel;
    uint32_t duration_ms;
    uint16_t port;
    uint32_t sta_joined;
    uint32_t clients_connected;
    uint32_t rx_pkts;
    uint32_t tx_pkts;
    uint32_t rx_bytes;
    uint32_t tx_bytes;
    uint32_t crc_err;
    bool integrity_ok;
    int8_t tx_pwr_qdbm;
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    const char *stop_reason;
    esp_err_t err;
} wifi_lab_ap_result_t;

typedef struct {
    uint8_t channel;
    uint32_t count;
    uint32_t duration_ms;
    const char *msg;
    bool listen_mode;
    bool has_peer;
    uint8_t peer_mac[6];
    bool has_key;
    const char *key;
} wifi_lab_espnow_params_t;

typedef struct {
    bool ok;
    bool listen_mode;
    bool peer_bound;
    bool encrypted;
    uint32_t lease_id;
    uint8_t channel;
    uint32_t sent;
    uint32_t requested;
    uint32_t send_acked;
    uint32_t rx_pkts;
    uint32_t acks_ok;
    uint32_t rx_bytes;
    uint32_t tx_bytes;
    uint32_t crc_err;
    uint32_t auth_err;
    bool integrity_ok;
    int8_t tx_pwr_qdbm;
    int64_t elapsed_us;
    radio_guard_status_t guard;
    const char *step;
    const char *stop_reason;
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
    bool echo_crc_ok;
    bool espnow_frame_ok;
    bool espnow_auth_ok;
} wifi_lab_tx_selftest_t;

esp_err_t wifi_lab_active_scan(uint8_t channel, wifi_lab_ap_t *results,
                               uint32_t max_results, uint32_t *out_count,
                               wifi_lab_scan_result_t *out);

esp_err_t wifi_lab_sta_join_ex(const char *ssid, const char *pass,
                               uint32_t timeout_ms, const char *peer_ip,
                               uint16_t port, uint32_t count, bool use_tcp,
                               wifi_lab_join_result_t *out);
esp_err_t wifi_lab_sta_join(const char *ssid, const char *pass,
                            uint32_t timeout_ms, wifi_lab_join_result_t *out);

esp_err_t wifi_lab_softap_run_ex(const char *ssid, const char *pass,
                                 uint8_t channel, uint32_t duration_ms,
                                 uint16_t port, wifi_lab_ap_result_t *out);
esp_err_t wifi_lab_softap_run(const char *ssid, const char *pass,
                              uint8_t channel, uint32_t duration_ms,
                              wifi_lab_ap_result_t *out);

esp_err_t wifi_lab_espnow_run(const wifi_lab_espnow_params_t *params,
                              wifi_lab_espnow_result_t *out);
esp_err_t wifi_lab_espnow_ping(uint8_t channel, uint32_t count, const char *msg,
                               wifi_lab_espnow_result_t *out);

bool wifi_lab_tx_selftest(wifi_lab_tx_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_WIFI_RX_H_ */
