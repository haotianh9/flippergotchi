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
    FlipperGotchiTelemetryKindCsiSummary,
    FlipperGotchiTelemetryKindLinkRssi,
    FlipperGotchiTelemetryKindWifiStatus,
    FlipperGotchiTelemetryKindWifiEvent,
    FlipperGotchiTelemetryKindCapabilities,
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
    bool session_active;
    char status[FLIPPERGOTCHI_TELEMETRY_STATUS_SIZE];
    char detail[FLIPPERGOTCHI_TELEMETRY_DETAIL_SIZE];
    char ip[FLIPPERGOTCHI_TELEMETRY_IP_SIZE];
} FlipperGotchiTelemetry;

void flippergotchi_telemetry_reset(FlipperGotchiTelemetry* telemetry);

bool flippergotchi_telemetry_parse_line(const char* line, FlipperGotchiTelemetry* telemetry);
