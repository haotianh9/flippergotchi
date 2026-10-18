#include "mission_state.h"

#include <string.h>

const char* flippergotchi_mission_name(FlipperGotchiMissionKind kind) {
    switch(kind) {
    case FlipperGotchiMissionSurvey:
        return "survey";
    case FlipperGotchiMissionOwnedLink:
        return "owned_link";
    case FlipperGotchiMissionProtocolLab:
        return "protocol_lab";
    case FlipperGotchiMissionCount:
    default:
        return "unknown";
    }
}

const char* flippergotchi_stop_reason_name(FlipperGotchiStopReason reason) {
    switch(reason) {
    case FlipperGotchiStopNone:
        return "running";
    case FlipperGotchiStopBudget:
        return "budget-exhausted";
    case FlipperGotchiStopCycles:
        return "cycle-limit";
    case FlipperGotchiStopLowValue:
        return "low-marginal-value";
    case FlipperGotchiStopRequested:
        return "operator-stop";
    default:
        return "unknown";
    }
}

void flippergotchi_mission_reset(FlipperGotchiMissionState* state, FlipperGotchiMissionKind kind) {
    if(!state) return;
    memset(state, 0, sizeof(*state));
    state->mission = kind;
    state->start_tick = furi_get_tick();
    state->last_best_value_x100 = 0;
}

void flippergotchi_mission_note_value(FlipperGotchiMissionState* state, int32_t best_value_x100) {
    if(!state) return;

    state->cycles++;
    state->last_best_value_x100 = best_value_x100;

    if(state->marginal_floor_x100 > 0 && best_value_x100 < state->marginal_floor_x100) {
        state->low_value_streak++;
    } else {
        /* Anything at or above the floor resets the streak, so a single good
           observation is enough to keep the mission alive. */
        state->low_value_streak = 0;
    }
}

void flippergotchi_mission_request_stop(FlipperGotchiMissionState* state) {
    if(!state) return;
    state->stop_requested = true;
}

uint32_t flippergotchi_mission_elapsed_ms(
    const FlipperGotchiMissionState* state,
    uint32_t now_tick) {
    if(!state) return 0;
    return now_tick - state->start_tick;
}

FlipperGotchiStopReason flippergotchi_mission_should_stop(
    const FlipperGotchiMissionState* state,
    uint32_t now_tick) {
    if(!state) return FlipperGotchiStopNone;
    if(state->stop_requested) return FlipperGotchiStopRequested;

    if(state->budget_ms > 0 && flippergotchi_mission_elapsed_ms(state, now_tick) >= state->budget_ms) {
        return FlipperGotchiStopBudget;
    }
    if(state->max_cycles > 0 && state->cycles >= state->max_cycles) {
        return FlipperGotchiStopCycles;
    }
    if(state->marginal_floor_x100 > 0 && state->low_value_streak_limit > 0 &&
       state->low_value_streak >= state->low_value_streak_limit) {
        return FlipperGotchiStopLowValue;
    }
    return FlipperGotchiStopNone;
}

uint32_t flippergotchi_mission_progress_pct(
    const FlipperGotchiMissionState* state,
    uint32_t now_tick) {
    if(!state || state->budget_ms == 0) return 0;

    uint32_t elapsed = flippergotchi_mission_elapsed_ms(state, now_tick);
    if(elapsed >= state->budget_ms) return 100u;
    return (uint32_t)(((uint64_t)elapsed * 100u) / state->budget_ms);
}
