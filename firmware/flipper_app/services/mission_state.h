#pragma once

#include <furi.h>

#include <stdbool.h>
#include <stdint.h>

/**
 * Mission state and resource budget (Phase 0 architecture + Phase 5 stop rules).
 *
 * Two things live here, deliberately together because they are the same question
 * "is this run over?":
 *
 *  1. Which mission is running. The enum exists from now even though only Survey
 *     has an intelligent policy, so later missions extend one core instead of
 *     forking the agent.
 *  2. When to stop. Without this the agent is a belief-driven loop, not an
 *     autonomous one: it would keep measuring after the marginal value has gone.
 *
 * Mirrored by `analysis/belief_model.py` so the stop decisions are testable
 * offline against the same retained logs.
 */

typedef enum {
    FlipperGotchiMissionSurvey = 0,
    FlipperGotchiMissionOwnedLink,
    FlipperGotchiMissionProtocolLab,
    FlipperGotchiMissionCount,
} FlipperGotchiMissionKind;

typedef enum {
    /** No stop condition met; keep going. */
    FlipperGotchiStopNone = 0,
    /** Wall-clock budget exhausted. */
    FlipperGotchiStopBudget,
    /** Cycle limit reached. */
    FlipperGotchiStopCycles,
    /** Marginal value stayed below the floor for long enough to mean "done". */
    FlipperGotchiStopLowValue,
    /** Operator asked to stop. */
    FlipperGotchiStopRequested,
} FlipperGotchiStopReason;

typedef struct {
    FlipperGotchiMissionKind mission;
    /** furi_get_tick() when the run started. */
    uint32_t start_tick;
    /** Wall-clock budget in ms; 0 means unlimited. */
    uint32_t budget_ms;
    /** Cycle budget; 0 means unlimited. */
    uint32_t max_cycles;
    /**
     * Best cell value below this, sustained, means further measurement is not
     * worth its cost. x100 fixed point. 0 disables the rule.
     */
    int32_t marginal_floor_x100;
    /** How many consecutive low-value cycles count as "done". */
    uint32_t low_value_streak_limit;

    /* Running state. */
    uint32_t cycles;
    uint32_t low_value_streak;
    int32_t last_best_value_x100;
    bool stop_requested;
} FlipperGotchiMissionState;

const char* flippergotchi_mission_name(FlipperGotchiMissionKind kind);
const char* flippergotchi_stop_reason_name(FlipperGotchiStopReason reason);

void flippergotchi_mission_reset(FlipperGotchiMissionState* state, FlipperGotchiMissionKind kind);

/** Record the best value the selector saw this cycle. */
void flippergotchi_mission_note_value(FlipperGotchiMissionState* state, int32_t best_value_x100);

void flippergotchi_mission_request_stop(FlipperGotchiMissionState* state);

uint32_t flippergotchi_mission_elapsed_ms(const FlipperGotchiMissionState* state, uint32_t now_tick);

/**
 * Evaluate every stop condition. Order is deliberate: operator stop first, then
 * budget, then the softer value rule, so a hard limit always reports itself
 * before a soft one when both are true.
 */
FlipperGotchiStopReason
    flippergotchi_mission_should_stop(const FlipperGotchiMissionState* state, uint32_t now_tick);

/**
 * Budget as a fraction of 100, for a progress readout. Returns 0 when there is no
 * budget to divide by, because "unknown progress" must not render as "all done".
 */
uint32_t flippergotchi_mission_progress_pct(const FlipperGotchiMissionState* state, uint32_t now_tick);
