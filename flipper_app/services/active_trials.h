#pragma once

#include <furi.h>

#include "storage_log.h"
#include "telemetry_parser.h"

/*
 * Active lab trials are intentionally disabled and unconfigured by default.
 *
 * To run a trial on your own lab AP, set:
 *   FLIPPERGOTCHI_ACTIVE_TRIALS_ENABLED = 1
 *   FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID = "aa:bb:cc:dd:ee:ff"
 *   FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL = that AP's channel
 *
 * The app still requires the separate Active Deauth Trial module to be selected
 * and started manually while idle.
 */
#ifndef FLIPPERGOTCHI_ACTIVE_TRIALS_ENABLED
#define FLIPPERGOTCHI_ACTIVE_TRIALS_ENABLED (0)
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID
#define FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID ""
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL
#define FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL (0)
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_TRIAL_MS
#define FLIPPERGOTCHI_ACTIVE_TRIAL_MS (1000)
#endif

#define FLIPPERGOTCHI_ACTIVE_TRIAL_MAX_MS (2000)
#define FLIPPERGOTCHI_ACTIVE_TRIAL_REASON_SIZE (64)
#define FLIPPERGOTCHI_ACTIVE_TRIAL_COMMAND_SIZE (96)

typedef struct {
    uint8_t channel;
    uint32_t trial_ms;
    char bssid[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];
    char channel_command[24];
    char trial_command[FLIPPERGOTCHI_ACTIVE_TRIAL_COMMAND_SIZE];
} FlipperGotchiActiveTrialPlan;

bool flippergotchi_active_trials_build_plan(
    FlipperGotchiActiveTrialPlan* plan,
    char* reason,
    size_t reason_size);

bool flippergotchi_active_trials_target_configured(char* reason, size_t reason_size);

void flippergotchi_active_trials_write_log(
    FlipperGotchiStorageLog* log,
    const FlipperGotchiActiveTrialPlan* plan,
    const char* phase,
    uint32_t cycle,
    uint32_t tick,
    const char* note);
