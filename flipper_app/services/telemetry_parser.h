#pragma once

#include <furi.h>

#define FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE (18)
#define FLIPPERGOTCHI_TELEMETRY_SSID_SIZE (64)

typedef enum {
    FlipperGotchiTelemetryKindUnknown,
    FlipperGotchiTelemetryKindBeacon,
    FlipperGotchiTelemetryKindScanAp,
    FlipperGotchiTelemetryKindCsiSummary,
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
} FlipperGotchiTelemetry;

void flippergotchi_telemetry_reset(FlipperGotchiTelemetry* telemetry);

bool flippergotchi_telemetry_parse_line(const char* line, FlipperGotchiTelemetry* telemetry);
