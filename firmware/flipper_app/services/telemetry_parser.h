#pragma once

#include <furi.h>

#define FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE (18)
#define FLIPPERGOTCHI_TELEMETRY_SSID_SIZE (64)
#define FLIPPERGOTCHI_TELEMETRY_SOURCE_SIZE (16)
#define FLIPPERGOTCHI_TELEMETRY_STATUS_SIZE (24)
#define FLIPPERGOTCHI_TELEMETRY_DETAIL_SIZE (96)
#define FLIPPERGOTCHI_TELEMETRY_IP_SIZE (20)

typedef enum {
    FlipperGotchiTelemetryKindUnknown,
    FlipperGotchiTelemetryKindBeacon,
    FlipperGotchiTelemetryKindScanAp,
    FlipperGotchiTelemetryKindActiveScanAp,
    FlipperGotchiTelemetryKindPacketSummary,
    FlipperGotchiTelemetryKindCsiSummary,
    FlipperGotchiTelemetryKindLinkRssi,
    FlipperGotchiTelemetryKindLinkPing,
    FlipperGotchiTelemetryKindSpeedTest,
    FlipperGotchiTelemetryKindWifiStatus,
    FlipperGotchiTelemetryKindWifiEvent,
    FlipperGotchiTelemetryKindCapabilities,
    FlipperGotchiTelemetryKindBleSummary,
    FlipperGotchiTelemetryKindCellSummary,
    FlipperGotchiTelemetryKindSdrTxSummary,
    FlipperGotchiTelemetryKindR9SchedSummary,
} FlipperGotchiTelemetryKind;

typedef struct {
    bool valid;
    FlipperGotchiTelemetryKind kind;
    int channel;
    int rssi;
    char bssid[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];
    char ssid[FLIPPERGOTCHI_TELEMETRY_SSID_SIZE];
    int csi_len;
    int csi_amp_mean_x100;
    int csi_amp_std_x100;
    int noise_floor;
    bool csi_first_word_invalid;
    char csi_source[FLIPPERGOTCHI_TELEMETRY_SOURCE_SIZE];
    int api_version;
    bool capability_csi;
    bool capability_wifi_session;
    bool capability_link_rssi;
    bool capability_raw_csi;
    bool capability_ble;
    uint32_t ble_adv_count;
    uint32_t ble_unique_count;
    int ble_rssi_min;
    int ble_rssi_max;
    int ble_rssi_mean;
    char cell_rat[8];
    uint32_t cell_freq_mhz;
    bool cell_detected;
    int cell_pci;
    int cell_subframe;
    int cell_papr_x10;
    int cell_corr_x1000;
    uint32_t cell_bursts;
    uint32_t sdr_tx_freq_mhz;
    char sdr_tx_wf[16];
    uint32_t sdr_tx_gain;
    uint32_t sdr_tx_bursts;
    bool sdr_tx_pll_ok;
    long long sdr_tx_us;
    char r9_policy[12];
    char r9_profile[16];
    uint32_t r9_steps;
    uint32_t r9_duty_x10;
    uint32_t r9_ov_x10;
    uint32_t r9_misses;
    uint32_t r9_util;
    uint32_t r9_ramp;
    bool r9_guard_ok;
    bool session_active;
    char status[FLIPPERGOTCHI_TELEMETRY_STATUS_SIZE];
    char detail[FLIPPERGOTCHI_TELEMETRY_DETAIL_SIZE];
    char ip[FLIPPERGOTCHI_TELEMETRY_IP_SIZE];
    char gateway[FLIPPERGOTCHI_TELEMETRY_IP_SIZE];
    uint32_t mgmt_frames;
    uint32_t ctrl_frames;
    uint32_t data_frames;
    uint32_t eapol_frames;
    uint32_t fcs_fail_reported;
    uint32_t unique_transmitter_count;
    uint32_t unique_receiver_count;
    uint32_t duration_ms;
    uint32_t throughput_mbps_x100;
    uint32_t bytes;
    uint16_t target_port;
    uint16_t loss_pct;
    uint16_t rtt_ms;
    char target_ip[FLIPPERGOTCHI_TELEMETRY_IP_SIZE];
    char result[FLIPPERGOTCHI_TELEMETRY_STATUS_SIZE];
} FlipperGotchiTelemetry;

void flippergotchi_telemetry_reset(FlipperGotchiTelemetry* telemetry);

bool flippergotchi_telemetry_parse_line(const char* line, FlipperGotchiTelemetry* telemetry);

/** True when the line carries a structured-telemetry marker the parser is
 *  expected to understand. Lets callers count malformed-telemetry lines as
 *  parser errors without flagging ordinary console echoes or prompts. */
bool flippergotchi_telemetry_line_is_candidate(const char* line);
