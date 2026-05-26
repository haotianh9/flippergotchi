#pragma once

#include <furi.h>

#include "action_registry.h"
#include "capability_state.h"

typedef struct {
    uint32_t cycles_started;
    uint32_t last_cycle_by_action[FlipperGotchiActionKindCount];
    uint32_t failure_count[FlipperGotchiActionKindCount];
} FlipperGotchiAutoPolicyState;

typedef struct {
    FlipperGotchiCapabilityState capabilities;
    bool has_channel_candidates;
    bool has_selected_profile;
    bool packet_sniffer_runnable;
    bool active_validation_ready;
    bool active_deauth_ready;
} FlipperGotchiAutoPolicyContext;

typedef struct {
    FlipperGotchiActionKind action;
    bool valid;
    char reason[96];
} FlipperGotchiAutoDecision;

void flippergotchi_auto_policy_reset(FlipperGotchiAutoPolicyState* state);

void flippergotchi_auto_policy_note_result(
    FlipperGotchiAutoPolicyState* state,
    FlipperGotchiActionKind action,
    bool success);

FlipperGotchiAutoDecision flippergotchi_auto_policy_select(
    FlipperGotchiAutoPolicyState* state,
    const FlipperGotchiAutoPolicyContext* context,
    bool benchmark_mode);
