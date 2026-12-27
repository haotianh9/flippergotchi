#include "auto_policy.h"

#include "agent_belief.h"

#include "app_config.h"

#include <stdio.h>
#include <string.h>

static bool flippergotchi_auto_policy_due(
    const FlipperGotchiAutoPolicyState* state,
    FlipperGotchiActionKind action,
    uint32_t interval_cycles) {
    if(!state || interval_cycles == 0U) return false;

    /* Phase-1 fault backoff. `fault_count` is a streak (note_result resets it on
       any non-fault run). Repeated faults stretch the effective interval, and
       enough consecutive faults exclude the action for the session rather than
       retrying it forever. */
    uint32_t faults = state->fault_count[action];
    if(faults >= FLIPPERGOTCHI_AUTO_FAULT_EXCLUDE_AFTER) {
        return false;
    }
    uint32_t effective = interval_cycles;
    if(faults > 0U) {
        uint32_t multiplier = faults + 1U;
        if(multiplier > FLIPPERGOTCHI_AUTO_FAULT_BACKOFF_MAX) {
            multiplier = FLIPPERGOTCHI_AUTO_FAULT_BACKOFF_MAX;
        }
        effective = interval_cycles * multiplier;
    }

    return state->cycles_started == 0U ||
           (state->cycles_started - (uint32_t)state->last_cycle_by_action[action]) >= effective;
}

static bool flippergotchi_auto_policy_action_ready(
    const FlipperGotchiAutoPolicyContext* context,
    FlipperGotchiActionKind action) {
    if(!context) return false;
    if(!flippergotchi_action_is_admitted(action)) return false;
    const FlipperGotchiActionDescriptor* descriptor = flippergotchi_action_descriptor(action);

    /* One authoritative gate: the registry, not the menu category or action name.
       In FLIPPERGOTCHI_PUBLIC_RELEASE, all RF-transmitting actions are excluded
       from auto_policy both statically (auto_eligible=false) and at runtime below. */
    if(!descriptor->auto_eligible) return false;
    if(!descriptor->runnable) return false;

#if FLIPPERGOTCHI_PUBLIC_RELEASE
    /* RC1 / TX-A fail-closed runtime guard: passive automation (Auto / Bench / Walk)
       can NEVER select any RF-transmitting or non-passive action in public release. */
    if(descriptor->transport_kind != FlipperGotchiActionTransportPassive ||
       flippergotchi_action_transport_transmits_rf(descriptor->transport_kind)) {
        return false;
    }
#endif

    /* Walk Survey's authoritative passive gate: a passive survey may use only
       passive-transport instruments. This is evaluated before every other
       readiness check, so a router session or an active-test allowlist that
       becomes ready mid-walk can never expand the action set. */
    if(context->passive_only &&
       descriptor->transport_kind != FlipperGotchiActionTransportPassive) {
        return false;
    }

    if(descriptor->requires_profile && !context->has_selected_profile) return false;
    /* `requires_router_session` means a session must already exist before the
       action starts; the mission layer owns connect/reconnect. */
    if(descriptor->requires_router_session && !context->router_session_ready) return false;

    /* Only transmitting actions carry the owned-target allowlist gate.
       Targeted Beacon Sniffer is a passive `sniffbeacon` dwell, so it is
       auto-eligible exactly like Beacon Sniffer: if a target is configured it
       locks to that channel, otherwise it falls back to the preview channel. */
    if(descriptor->requires_allowlist &&
       action == FlipperGotchiActionKindActiveDeauthTrial && !context->active_deauth_ready) {
        return false;
    }
    if(!flippergotchi_capability_state_supports(&context->capabilities, descriptor->capability_flags)) {
        return false;
    }

    return true;
}

static FlipperGotchiAutoDecision flippergotchi_auto_policy_make(
    FlipperGotchiActionKind action,
    const char* reason) {
    FlipperGotchiAutoDecision decision;
    memset(&decision, 0, sizeof(decision));
    decision.action = action;
    decision.valid = true;
    strlcpy(decision.reason, reason ? reason : "", sizeof(decision.reason));
    return decision;
}

/**
 * Belief-driven passive observation: the Survey core.
 *
 * Chooses among the passive discovery instruments by value per unit of time,
 * `value_x100 * 1000 / cost_ms`, where cost includes the channel-settle penalty.
 * With an empty belief every cell ties on the exploration bonus, so the first pick
 * is AP Scan — the correct bootstrap — and the cheapest instrument wins afterwards.
 *
 * Scope is deliberately narrow: only instruments that the periodic policy already
 * considers auto-eligible can appear, so this cannot widen what the agent is
 * allowed to do, only reorder what it looks at. When `belief` is NULL this is
 * exactly the v0.8 baseline, which keeps the controlled comparison honest.
 */
static FlipperGotchiAutoDecision flippergotchi_auto_policy_belief_survey(
    const FlipperGotchiAutoPolicyState* state,
    FlipperGotchiAutoPolicyContext* context,
    bool benchmark_mode) {
    if(!state || !context) {
        return flippergotchi_auto_policy_make(
            FlipperGotchiActionKindBeaconSniffer, "baseline: no scheduler state");
    }
    if(context) {
        context->last_best_value_x100 = 0;
    }

    FlipperGotchiActionKind best = FlipperGotchiActionKindBeaconSniffer;
    if(benchmark_mode || !context->belief) {
        /* The baseline arm scores nothing, so it contributes no value signal. The
           mission stop rule must therefore be disabled for it, or a control run
           would stop after the low-value streak and look worse than the policy. */
        context->last_best_value_x100 = 0;
        return flippergotchi_auto_policy_make(
            best, benchmark_mode ? "benchmark: scheduler beacon dwell" :
                                   "baseline: scheduler-driven passive observation");
    }

    uint8_t channel = context->survey_channel;
    if(channel < 1 || channel > FLIPPERGOTCHI_BELIEF_CHANNEL_COUNT) {
        channel = 1;
    }

    /* Candidate set: always the scheduler beacon dwell, plus whatever the
       periodic intervals already permit. Intervals stay as a ceiling, so this
       cannot make Packet Sniffer run every cycle. */
    FlipperGotchiActionKind candidates[3];
    size_t candidate_count = 0;
    candidates[candidate_count++] = FlipperGotchiActionKindBeaconSniffer;
    if(flippergotchi_auto_policy_due(
           state, FlipperGotchiActionKindPacketSniffer, FLIPPERGOTCHI_AUTO_PACKET_SNIFFER_INTERVAL)) {
        candidates[candidate_count++] = FlipperGotchiActionKindPacketSniffer;
    }
    if(flippergotchi_auto_policy_due(
           state, FlipperGotchiActionKindApScan, FLIPPERGOTCHI_AUTO_AP_SCAN_INTERVAL)) {
        candidates[candidate_count++] = FlipperGotchiActionKindApScan;
    }

    int32_t best_value = 0;
    int32_t runner_up_value = 0;
    bool have_best = false;
    uint8_t eligible_count = 0;
    FlipperGotchiActionKind runner_up_action = best;
    uint32_t best_dwell_ms = 0;
    for(size_t i = 0; i < candidate_count; i++) {
        FlipperGotchiActionKind candidate = candidates[i];
        if(!flippergotchi_auto_policy_action_ready(context, candidate)) continue;
        eligible_count++;

        /* Joint choice: dwell is part of the candidate, not a fixed property of the
           action, so the value-per-time below already accounts for the dwell the
           agent would actually pick on this channel. */
        uint32_t dwell_ms =
            flippergotchi_belief_dwell_ms(context->belief, candidate, channel);
        uint32_t cost_ms = flippergotchi_belief_candidate_cost_ms(
            dwell_ms, channel, context->current_channel);
        int32_t value_x100 =
            flippergotchi_belief_action_value_x100(context->belief, candidate, channel);
        /* Value per second of real time, including settle (32-bit exact; avoids 64-bit libgcc div). */
        int32_t clamped_v = value_x100;
        if(clamped_v > 2000000) clamped_v = 2000000;
        else if(clamped_v < -2000000) clamped_v = -2000000;
        int32_t per_second_x100 = (clamped_v * 1000) / (int32_t)(cost_ms ? cost_ms : 1U);

        if(!have_best) {
            have_best = true;
            best_value = per_second_x100;
            best = candidate;
            best_dwell_ms = dwell_ms;
        } else if(per_second_x100 > best_value) {
            runner_up_value = best_value;
            runner_up_action = best;
            best_value = per_second_x100;
            best = candidate;
            best_dwell_ms = dwell_ms;
        } else if(per_second_x100 > runner_up_value) {
            runner_up_value = per_second_x100;
            runner_up_action = candidate;
        }
    }

    context->last_best_value_x100 = best_value;

    char reason[96];
    snprintf(
        reason,
        sizeof(reason),
        "survey: value %ld.%02ld/s ch%u dwell %lu ms (cost %lu ms)",
        (long)(best_value / 100),
        (long)(best_value % 100),
        (unsigned int)channel,
        (unsigned long)best_dwell_ms,
        (unsigned long)flippergotchi_belief_candidate_cost_ms(
            best_dwell_ms, channel, context->current_channel));
    FlipperGotchiAutoDecision decision = flippergotchi_auto_policy_make(best, reason);
    decision.dwell_ms = best_dwell_ms;
    decision.selected_per_second_x100 = best_value;
    decision.runner_up_per_second_x100 = runner_up_value;
    decision.candidate_count = eligible_count;
    decision.survey_channel = channel;
    strlcpy(
        decision.runner_up_action,
        flippergotchi_action_short_name(runner_up_action),
        sizeof(decision.runner_up_action));
    return decision;
}

void flippergotchi_auto_policy_reset(FlipperGotchiAutoPolicyState* state) {
    if(!state) return;
    memset(state, 0, sizeof(*state));
}

void flippergotchi_auto_policy_note_result(
    FlipperGotchiAutoPolicyState* state,
    FlipperGotchiActionKind action,
    const FlipperGotchiActionOutcome* outcome) {
    if(!state || !flippergotchi_action_is_admitted(action)) return;

    if(outcome && flippergotchi_outcome_is_fault(outcome)) {
        /* Timeout, execution error, or untrustworthy data: a real malfunction. */
        if(state->fault_count[action] < UINT8_MAX) {
            state->fault_count[action]++;
        }
    } else {
        /* Clean completion (or an operator stop). "Saw nothing" is a result, not
           a malfunction: counting it as a fault would teach the policy to avoid
           quiet channels that simply had nothing to show. */
        state->fault_count[action] = 0;
    }

    state->last_cycle_by_action[action] =
        (state->cycles_started > UINT16_MAX) ? UINT16_MAX : (uint16_t)state->cycles_started;
}

FlipperGotchiAutoDecision flippergotchi_auto_policy_select(
    FlipperGotchiAutoPolicyState* state,
    FlipperGotchiAutoPolicyContext* context,
    bool benchmark_mode) {
    FlipperGotchiAutoDecision invalid = {0};
    if(!state || !context) return invalid;

    state->cycles_started++;

    FlipperGotchiAutoDecision decision = invalid;
    if(!context->has_channel_candidates) {
        decision = flippergotchi_auto_policy_make(
            FlipperGotchiActionKindApScan, "bootstrap: no channel candidates");
    }
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    else if(
        !benchmark_mode &&
        flippergotchi_auto_policy_action_ready(context, FlipperGotchiActionKindRouterLinkCheck) &&
        flippergotchi_auto_policy_due(
            state,
            FlipperGotchiActionKindRouterLinkCheck,
            FLIPPERGOTCHI_AUTO_ROUTER_LINK_INTERVAL)) {
        decision = flippergotchi_auto_policy_make(
            FlipperGotchiActionKindRouterLinkCheck,
            "router: selected profile and WiFi session available");
    }
#endif
    else if(
        flippergotchi_auto_policy_action_ready(
            context, FlipperGotchiActionKindPassiveCsiSummary) &&
        flippergotchi_auto_policy_due(
            state,
            FlipperGotchiActionKindPassiveCsiSummary,
            FLIPPERGOTCHI_AUTO_PASSIVE_CSI_INTERVAL)) {
        decision = flippergotchi_auto_policy_make(
            FlipperGotchiActionKindPassiveCsiSummary,
            "csi: periodic passive CSI summary on discovered channels");
    }
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    else if(
        !benchmark_mode &&
        flippergotchi_auto_policy_action_ready(context, FlipperGotchiActionKindRouterCsiSummary) &&
        flippergotchi_auto_policy_due(
            state,
            FlipperGotchiActionKindRouterCsiSummary,
            FLIPPERGOTCHI_AUTO_ROUTER_CSI_INTERVAL)) {
        decision = flippergotchi_auto_policy_make(
            FlipperGotchiActionKindRouterCsiSummary,
            "router-csi: session healthy and router sensing enabled");
    }
#endif
    else if(
        !benchmark_mode &&
        flippergotchi_auto_policy_action_ready(
            context, FlipperGotchiActionKindTargetedBeaconSniffer) &&
        flippergotchi_auto_policy_due(
            state,
            FlipperGotchiActionKindTargetedBeaconSniffer,
            FLIPPERGOTCHI_AUTO_TARGETED_BEACON_SNIFFER_INTERVAL)) {
        decision = flippergotchi_auto_policy_make(
            FlipperGotchiActionKindTargetedBeaconSniffer,
            "discovery: channel-locked beacon dwell on configured/fallback channel");
    }
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    else if(
        !benchmark_mode &&
        flippergotchi_auto_policy_action_ready(
            context, FlipperGotchiActionKindActiveDeauthTrial) &&
        flippergotchi_auto_policy_due(
            state,
            FlipperGotchiActionKindActiveDeauthTrial,
            FLIPPERGOTCHI_AUTO_ACTIVE_DEAUTH_INTERVAL)) {
        decision = flippergotchi_auto_policy_make(
            FlipperGotchiActionKindActiveDeauthTrial,
            "active: deauth configured, allowlisted, and auto-eligible");
    }
#endif
    else if(
        flippergotchi_auto_policy_action_ready(context, FlipperGotchiActionKindPacketSniffer) &&
        flippergotchi_auto_policy_due(
            state,
            FlipperGotchiActionKindPacketSniffer,
            FLIPPERGOTCHI_AUTO_PACKET_SNIFFER_INTERVAL)) {
        decision = flippergotchi_auto_policy_make(
            FlipperGotchiActionKindPacketSniffer,
            "discovery: periodic packet sniffer coverage");
    } else {
        decision = flippergotchi_auto_policy_belief_survey(state, context, benchmark_mode);
    }

#if FLIPPERGOTCHI_PUBLIC_RELEASE
    /* Final fail-closed release invariant: never emit a non-admitted or TX decision. */
    if(decision.valid) {
        const FlipperGotchiActionDescriptor* chosen =
            flippergotchi_action_descriptor(decision.action);
        if(!flippergotchi_action_is_admitted(decision.action) ||
           chosen->transport_kind != FlipperGotchiActionTransportPassive ||
           flippergotchi_action_transport_transmits_rf(chosen->transport_kind)) {
            return invalid;
        }
    }
#endif

    return decision;
}
