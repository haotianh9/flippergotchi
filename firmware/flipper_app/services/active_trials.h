#pragma once

#include <furi.h>

#include "active_targets_config.h"
#include "app_config.h"
#include "storage_log.h"
#include "telemetry_parser.h"

/*
 * Active lab trials are enabled by default. Configure your owned lab AP
 * targets via the Flipper SD active_targets.txt file or compile-time overrides.
 *
 * To customize targets, set these in app_config.h:
 *   FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID = "aa:bb:cc:dd:ee:ff"
 *   FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL = that AP's channel
 * Optional second owned target:
 *   FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID_2 = "<redacted-mac>"
 *   FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL_2 = that AP's channel
 */
#define FLIPPERGOTCHI_ACTIVE_TRIAL_MAX_MS (10000)
#define FLIPPERGOTCHI_ACTIVE_TRIAL_REASON_SIZE (64)
#define FLIPPERGOTCHI_ACTIVE_TRIAL_COMMAND_SIZE (96)
#define FLIPPERGOTCHI_TARGETED_BEACON_SNIFFER_MAX_MS (20000)
#define FLIPPERGOTCHI_EAPOL_CAPTURE_MAX_MS (30000)

typedef struct {
    uint8_t channel;
    uint32_t trial_ms;
    char bssid[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];
    char channel_command[24];
    char trial_command[FLIPPERGOTCHI_ACTIVE_TRIAL_COMMAND_SIZE];
} FlipperGotchiActiveTrialPlan;

typedef struct {
    uint8_t channel;
    uint32_t dwell_ms;
    char bssid[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];
    char ssid[FLIPPERGOTCHI_TELEMETRY_SSID_SIZE];
    char channel_command[24];
    char validation_command[FLIPPERGOTCHI_ACTIVE_TRIAL_COMMAND_SIZE];
} FlipperGotchiTargetedBeaconSnifferPlan;

typedef struct {
    uint8_t channel;
    uint32_t dwell_ms;
    bool requires_allowlist;
    char bssid[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];
    char ssid[FLIPPERGOTCHI_TELEMETRY_SSID_SIZE];
    char client_mac[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];
    char channel_command[24];
    char clear_ap_command[24];
    char clear_sta_command[24];
    char add_ap_command[FLIPPERGOTCHI_ACTIVE_TRIAL_COMMAND_SIZE];
    char add_sta_command[FLIPPERGOTCHI_ACTIVE_TRIAL_COMMAND_SIZE];
    char capture_command[FLIPPERGOTCHI_ACTIVE_TRIAL_COMMAND_SIZE];
} FlipperGotchiEapolCapturePlan;

bool flippergotchi_active_trials_build_plan(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    FlipperGotchiActiveTrialPlan* plan,
    char* reason,
    size_t reason_size);

bool flippergotchi_active_trials_target_configured(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    char* reason,
    size_t reason_size);

bool flippergotchi_targeted_beacon_sniffer_target_configured(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    bool require_configured_target,
    char* reason,
    size_t reason_size);

bool flippergotchi_targeted_beacon_sniffer_build_plan(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    FlipperGotchiTargetedBeaconSnifferPlan* plan,
    bool require_configured_target,
    uint8_t fallback_channel,
    char* reason,
    size_t reason_size);

bool flippergotchi_eapol_manual_build_plan(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    FlipperGotchiEapolCapturePlan* plan,
    uint8_t fallback_channel,
    char* reason,
    size_t reason_size);

bool flippergotchi_eapol_deauth_target_configured(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    char* reason,
    size_t reason_size);

bool flippergotchi_eapol_deauth_build_plan(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    FlipperGotchiEapolCapturePlan* plan,
    char* reason,
    size_t reason_size);

void flippergotchi_active_trials_write_log(
    FlipperGotchiStorageLog* log,
    const FlipperGotchiActiveTrialPlan* plan,
    const char* phase,
    uint32_t cycle,
    uint32_t tick,
    const char* note);

void flippergotchi_targeted_beacon_sniffer_write_log(
    FlipperGotchiStorageLog* log,
    const FlipperGotchiTargetedBeaconSnifferPlan* plan,
    const char* phase,
    uint32_t cycle,
    uint32_t tick,
    int observed_rssi,
    const char* note);

void flippergotchi_eapol_capture_write_log(
    FlipperGotchiStorageLog* log,
    const FlipperGotchiEapolCapturePlan* plan,
    const char* module_name,
    const char* phase,
    uint32_t cycle,
    uint32_t tick,
    int observed_eapol,
    const char* note);
