#pragma once

#include <furi.h>
#include <storage/storage.h>

#include "telemetry_parser.h"
#include "app_config.h"

#define FLIPPERGOTCHI_ACTIVE_TARGETS_CONFIG_FILE \
    EXT_PATH("apps_data/flippergotchi/active_targets.txt")

typedef struct {
    char ssid[FLIPPERGOTCHI_TELEMETRY_SSID_SIZE];
    char bssid[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];
    char client_mac[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];
    uint8_t channel;
} FlipperGotchiActiveTargetConfig;

typedef struct {
    FlipperGotchiActiveTargetConfig primary;
    FlipperGotchiActiveTargetConfig secondary;
} FlipperGotchiActiveTargetsConfig;

void flippergotchi_active_targets_config_reset(FlipperGotchiActiveTargetsConfig* config);

bool flippergotchi_active_targets_config_load(
    Storage* storage,
    FlipperGotchiActiveTargetsConfig* config);

bool flippergotchi_active_targets_config_save(
    Storage* storage,
    const FlipperGotchiActiveTargetsConfig* config);
