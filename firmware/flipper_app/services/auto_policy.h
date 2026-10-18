#pragma once

#include <furi.h>

#include "action_outcome.h"
#include "agent_belief.h"
#include "action_registry.h"
#include "capability_state.h"

typedef struct {
    uint32_t cycles_started;
    uint32_t last_cycle_by_action[FlipperGotchiActionKindCount];
    /** Runs that produced nothing trustworthy: timeout, error, failed observation. */
    uint32_t fault_count[FlipperGotchiActionKindCount];
    /** Runs that completed cleanly and observed nothing. Not a fault; a data point. */
    uint32_t empty_count[FlipperGotchiActionKindCount];
    /** Runs that produced a usable observation. */
    uint32_t observed_count[FlipperGotchiActionKindCount];
} FlipperGotchiAutoPolicyState;

typedef struct {
    FlipperGotchiCapabilityState capabilities;
    bool has_channel_candidates;
    bool has_selected_profile;
    bool active_deauth_ready;
    /**
     * Phase 3: the belief the selector may consult. Optional — when NULL the
     * policy behaves exactly like the v0.8 periodic baseline, which is what the
     * controlled comparison against the new policy needs.
     */
    const FlipperGotchiBelief* belief;
    /** Channel the scheduler currently favours, used as the survey channel. */
    uint8_t survey_channel;
    /** Channel the radio is on right now, for settle-cost accounting. */
    uint8_t current_channel;
    /** Best per-second value the selector saw, x100. Feeds the mission stop rule. */
    int32_t last_best_value_x100;
} FlipperGotchiAutoPolicyContext;

typedef struct {
    FlipperGotchiActionKind action;
    /** Dwell in ms chosen jointly with the action and channel; 0 means "use the
        action's own default". */
    uint32_t dwell_ms;
    bool valid;
    char reason[96];
} FlipperGotchiAutoDecision;

void flippergotchi_auto_policy_reset(FlipperGotchiAutoPolicyState* state);

/**
 * Record how an action actually ended.
 *
 * Only faults raise the failure counter. A clean run that observed nothing
 * increments `empty_count` instead, because "saw nothing" is a result, not a
 * malfunction — conflating the two is what made the old boolean feedback
 * useless for learning.
 */
void flippergotchi_auto_policy_note_result(
    FlipperGotchiAutoPolicyState* state,
    FlipperGotchiActionKind action,
    const FlipperGotchiActionOutcome* outcome);

/**
 * `context` is in/out: the selector writes the best per-second value it saw into
 * `context->last_best_value_x100` so the mission layer can decide whether further
 * measurement is still worth its cost.
 */
FlipperGotchiAutoDecision flippergotchi_auto_policy_select(
    FlipperGotchiAutoPolicyState* state,
    FlipperGotchiAutoPolicyContext* context,
    bool benchmark_mode);
