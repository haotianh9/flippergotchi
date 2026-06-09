#pragma once

#include <furi.h>

#include "app_config.h"
#include "storage_log.h"
#include "telemetry_parser.h"

/*
 * Active lab trials are intentionally disabled and unconfigured by default.
 *
 * To run a trial on your own lab AP, set these values in app_config.h:
 *   FLIPPERGOTCHI_ACTIVE_TRIALS_ENABLED = 1
 *   FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID = "aa:bb:cc:dd:ee:ff"
 *   FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL = that AP's channel
 *
 * The app exposes Active Deauth Trial as a first-class action. Automatic use is
 * still gated separately by FLIPPERGOTCHI_AUTO_ALLOW_ACTIVE_DEAUTH.
 */
#define FLIPPERGOTCHI_ACTIVE_TRIAL_MAX_MS (2000)
#define FLIPPERGOTCHI_ACTIVE_TRIAL_REASON_SIZE (64)
#define FLIPPERGOTCHI_ACTIVE_TRIAL_COMMAND_SIZE (96)
#define FLIPPERGOTCHI_ACTIVE_VALIDATION_MAX_MS (20000)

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
} FlipperGotchiActiveValidationPlan;

bool flippergotchi_active_trials_build_plan(
    FlipperGotchiActiveTrialPlan* plan,
    char* reason,
    size_t reason_size);

bool flippergotchi_active_trials_target_configured(char* reason, size_t reason_size);

bool flippergotchi_active_validation_target_configured(
    bool require_configured_target,
    char* reason,
    size_t reason_size);

bool flippergotchi_active_validation_build_plan(
    FlipperGotchiActiveValidationPlan* plan,
    bool require_configured_target,
    uint8_t fallback_channel,
    char* reason,
    size_t reason_size);

void flippergotchi_active_trials_write_log(
    FlipperGotchiStorageLog* log,
    const FlipperGotchiActiveTrialPlan* plan,
    const char* phase,
    uint32_t cycle,
    uint32_t tick,
    const char* note);

void flippergotchi_active_validation_write_log(
    FlipperGotchiStorageLog* log,
    const FlipperGotchiActiveValidationPlan* plan,
    const char* phase,
    uint32_t cycle,
    uint32_t tick,
    int observed_rssi,
    const char* note);
