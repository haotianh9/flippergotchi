#include "auto_policy.h"

#include "app_config.h"

#include <stdio.h>
#include <string.h>

static bool flippergotchi_auto_policy_due(
    const FlipperGotchiAutoPolicyState* state,
    FlipperGotchiActionKind action,
    uint32_t interval_cycles) {
    if(!state || interval_cycles == 0U) return false;
    return state->cycles_started == 0U ||
           (state->cycles_started - state->last_cycle_by_action[action]) >= interval_cycles;
}

static bool flippergotchi_auto_policy_action_ready(
    const FlipperGotchiAutoPolicyContext* context,
    FlipperGotchiActionKind action) {
    if(!context) return false;
    const FlipperGotchiActionDescriptor* descriptor = flippergotchi_action_descriptor(action);

    if(descriptor->requires_profile && !context->has_selected_profile) return false;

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

    return descriptor->runnable;
}

static FlipperGotchiAutoDecision flippergotchi_auto_policy_make(
    FlipperGotchiActionKind action,
    const char* reason) {
    FlipperGotchiAutoDecision decision;
    memset(&decision, 0, sizeof(decision));
    decision.action = action;
    decision.valid = true;
    snprintf(decision.reason, sizeof(decision.reason), "%s", reason ? reason : "");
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
    if(!state || action >= FlipperGotchiActionKindCount) return;

    if(outcome && flippergotchi_outcome_is_fault(outcome)) {
        /* Timeout, execution error, or untrustworthy data: a real malfunction. */
        state->fault_count[action]++;
    } else {
        state->fault_count[action] = 0;
    }

    if(outcome) {
        switch(outcome->observation) {
        case FlipperGotchiObservationValid:
            state->observed_count[action]++;
            break;
        case FlipperGotchiObservationEmpty:
            /* Ran cleanly, saw nothing. A result, not a malfunction: it must never
               be conflated with a fault, or the policy learns to avoid quiet
               channels that simply had nothing to show. */
            state->empty_count[action]++;
            break;
        case FlipperGotchiObservationUnknown:
        case FlipperGotchiObservationFailed:
        default:
            break;
        }
    }

    state->last_cycle_by_action[action] = state->cycles_started;
}

FlipperGotchiAutoDecision flippergotchi_auto_policy_select(
    FlipperGotchiAutoPolicyState* state,
    const FlipperGotchiAutoPolicyContext* context,
    bool benchmark_mode) {
    FlipperGotchiAutoDecision invalid = {0};
    if(!state || !context) return invalid;

    state->cycles_started++;

    if(!context->has_channel_candidates) {
        return flippergotchi_auto_policy_make(
            FlipperGotchiActionKindApScan, "bootstrap: no channel candidates");
    }

    if(!benchmark_mode && flippergotchi_auto_policy_action_ready(
                              context, FlipperGotchiActionKindRouterLinkCheck) &&
       flippergotchi_auto_policy_due(
           state,
           FlipperGotchiActionKindRouterLinkCheck,
           FLIPPERGOTCHI_AUTO_ROUTER_LINK_INTERVAL)) {
        return flippergotchi_auto_policy_make(
            FlipperGotchiActionKindRouterLinkCheck,
            "router: selected profile and WiFi session available");
    }

    if(flippergotchi_auto_policy_action_ready(context, FlipperGotchiActionKindPassiveCsiSummary) &&
       flippergotchi_auto_policy_due(
           state,
           FlipperGotchiActionKindPassiveCsiSummary,
           FLIPPERGOTCHI_AUTO_PASSIVE_CSI_INTERVAL)) {
        return flippergotchi_auto_policy_make(
            FlipperGotchiActionKindPassiveCsiSummary,
            "csi: periodic passive CSI summary on discovered channels");
    }

    if(!benchmark_mode && flippergotchi_auto_policy_action_ready(
                              context, FlipperGotchiActionKindRouterCsiSummary) &&
       flippergotchi_auto_policy_due(
           state,
           FlipperGotchiActionKindRouterCsiSummary,
           FLIPPERGOTCHI_AUTO_ROUTER_CSI_INTERVAL)) {
        return flippergotchi_auto_policy_make(
            FlipperGotchiActionKindRouterCsiSummary,
            "router-csi: session healthy and router sensing enabled");
    }

    if(!benchmark_mode && flippergotchi_auto_policy_action_ready(
                              context, FlipperGotchiActionKindTargetedBeaconSniffer) &&
       flippergotchi_auto_policy_due(
           state,
           FlipperGotchiActionKindTargetedBeaconSniffer,
           FLIPPERGOTCHI_AUTO_TARGETED_BEACON_SNIFFER_INTERVAL)) {
        return flippergotchi_auto_policy_make(
            FlipperGotchiActionKindTargetedBeaconSniffer,
            "discovery: channel-locked beacon dwell on configured/fallback channel");
    }

    if(!benchmark_mode && flippergotchi_auto_policy_action_ready(
                              context, FlipperGotchiActionKindActiveDeauthTrial) &&
       flippergotchi_auto_policy_due(
           state,
           FlipperGotchiActionKindActiveDeauthTrial,
           FLIPPERGOTCHI_AUTO_ACTIVE_DEAUTH_INTERVAL)) {
        return flippergotchi_auto_policy_make(
            FlipperGotchiActionKindActiveDeauthTrial,
            "active: deauth configured, allowlisted, and auto-eligible");
    }

    if(flippergotchi_auto_policy_action_ready(context, FlipperGotchiActionKindPacketSniffer) &&
       flippergotchi_auto_policy_due(
           state,
           FlipperGotchiActionKindPacketSniffer,
           FLIPPERGOTCHI_AUTO_PACKET_SNIFFER_INTERVAL)) {
        return flippergotchi_auto_policy_make(
            FlipperGotchiActionKindPacketSniffer,
            "discovery: periodic packet sniffer coverage");
    }

    return flippergotchi_auto_policy_make(
        FlipperGotchiActionKindBeaconSniffer,
        benchmark_mode ? "benchmark: scheduler beacon dwell" :
                         "baseline: scheduler-driven passive observation");
}
