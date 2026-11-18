#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "action_outcome.h"
#include "action_registry.h"

/**
 * Pure inputs needed to derive an action outcome.
 *
 * This lives outside the 5k-line application entry point so the decision can
 * be unit-tested without a Flipper device. The app layer is responsible for
 * snapshotting these signals at run start/end.
 */
typedef struct {
    bool stopped;
    bool target_seen;
    bool router_ip_seen;
    bool speed_test_seen;
    uint32_t telemetry_events;
    uint32_t event_snapshot;
} FlipperGotchiOutcomeSignals;

FlipperGotchiActionOutcome flippergotchi_action_outcome_from_signals(
    const FlipperGotchiOutcomeSignals* signals,
    FlipperGotchiActionKind action);
