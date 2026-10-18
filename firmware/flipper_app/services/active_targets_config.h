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
    /** Phase 5: explicit authorisation for the autonomous Protocol-Lab mission.
     *  The loop refuses to run unless this is set, so unattended EAPOL capture
     *  can never start by accident. Set by a deliberate manual EAPOL capture in
     *  the session, or persisted here as protocol_lab_authorized=1. */
    bool protocol_lab_authorized;
} FlipperGotchiActiveTargetsConfig;

void flippergotchi_active_targets_config_reset(FlipperGotchiActiveTargetsConfig* config);

bool flippergotchi_active_targets_config_load(
    Storage* storage,
    FlipperGotchiActiveTargetsConfig* config);

bool flippergotchi_active_targets_config_save(
    Storage* storage,
    const FlipperGotchiActiveTargetsConfig* config);
