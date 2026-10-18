#include "agent_belief.h"

#include <string.h>

static bool flippergotchi_belief_channel_valid(uint8_t channel) {
    return channel >= 1 && channel <= FLIPPERGOTCHI_BELIEF_CHANNEL_COUNT;
}

static size_t flippergotchi_belief_index(FlipperGotchiObservationClass klass, uint8_t channel) {
    return (size_t)klass * FLIPPERGOTCHI_BELIEF_CHANNEL_COUNT + (size_t)(channel - 1);
}

FlipperGotchiObservationClass flippergotchi_observation_class_for_action(
    FlipperGotchiActionKind action) {
    switch(action) {
    case FlipperGotchiActionKindApScan:
        return FlipperGotchiObsClassApScan;
    case FlipperGotchiActionKindBeaconSniffer:
    case FlipperGotchiActionKindTrackedAp:
    case FlipperGotchiActionKindTargetedBeaconSniffer:
        return FlipperGotchiObsClassBeacon;
    case FlipperGotchiActionKindPacketSniffer:
    case FlipperGotchiActionKindActiveScan:
    case FlipperGotchiActionKindDirectedActiveScan:
        return FlipperGotchiObsClassPacket;
    case FlipperGotchiActionKindPassiveCsiSummary:
    case FlipperGotchiActionKindPassiveCsiRaw:
    case FlipperGotchiActionKindRouterCsiSummary:
    case FlipperGotchiActionKindRouterCsiRaw:
        return FlipperGotchiObsClassCsi;
    case FlipperGotchiActionKindRouterLinkCheck:
    case FlipperGotchiActionKindRouterSpeedTest:
        return FlipperGotchiObsClassRouter;
    case FlipperGotchiActionKindEapolCaptureManual:
    case FlipperGotchiActionKindEapolCaptureDeauthLab:
        return FlipperGotchiObsClassEapol;
    case FlipperGotchiActionKindActiveDeauthTrial:
        return FlipperGotchiObsClassDeauth;
    /* Utilities never observe the channel, so they get no cell. */
    case FlipperGotchiActionKindAutoAgent:
    case FlipperGotchiActionKindSchedulerBenchmark:
    case FlipperGotchiActionKindWiFiProfiles:
    case FlipperGotchiActionKindLogsSession:
    case FlipperGotchiActionKindHelp:
    default:
        return FlipperGotchiObsClassApScan;
    }
}

const char* flippergotchi_observation_class_name(FlipperGotchiObservationClass klass) {
    switch(klass) {
    case FlipperGotchiObsClassApScan:
        return "apscan";
    case FlipperGotchiObsClassBeacon:
        return "beacon";
    case FlipperGotchiObsClassPacket:
        return "packet";
    case FlipperGotchiObsClassCsi:
        return "csi";
    case FlipperGotchiObsClassRouter:
        return "router";
    case FlipperGotchiObsClassEapol:
        return "eapol";
    case FlipperGotchiObsClassDeauth:
        return "deauth";
    case FlipperGotchiObsClassCount:
    default:
        return "unknown";
    }
}

void flippergotchi_belief_reset(FlipperGotchiBelief* belief) {
    if(!belief) return;
    memset(belief, 0, sizeof(*belief));
    belief->schema_version = 1;
}

void flippergotchi_belief_observe(
    FlipperGotchiBelief* belief,
    FlipperGotchiActionKind action,
    uint8_t channel,
    uint32_t events_seen,
    uint32_t exposure_ms,
    FlipperGotchiObservationOutcome observation_state) {
    if(!belief || !flippergotchi_belief_channel_valid(channel)) return;

    FlipperGotchiBeliefCell* cell = &belief->cells[flippergotchi_belief_index(
        flippergotchi_observation_class_for_action(action), channel)];

    /* Exposure and visit count always advance: the radio really did spend this time
       on this channel, and skipping them would understate what the agent paid. */
    cell->exposure_ms += exposure_ms;
    cell->visit_count++;
    cell->last_visit_tick = furi_get_tick();
    cell->observation_state = observation_state;

    /* A failed or unwired run must not move the rate estimate: writing a zero there
       would claim "quiet channel" for "I could not see". */
    if(observation_state == FlipperGotchiObservationUnknown ||
       observation_state == FlipperGotchiObservationFailed) {
        return;
    }

    if(exposure_ms == 0) return;
    cell->measured = true;

    /* No real counter yet: leave the rate alone rather than driving it toward zero
       and calling a busy channel quiet. */
    if(events_seen == FLIPPERGOTCHI_BELIEF_EVENTS_UNKNOWN) return;

    /* events per second, x100 to stay integral. */
    int32_t sample_x100 =
        (int32_t)(((uint64_t)events_seen * 100000ULL) / exposure_ms);

    if(!cell->rate_seeded) {
        /* First event-bearing sample becomes the estimate outright. Seeding on
           `visit_count == 1` instead would let earlier count-only observations
           make this sample fold into an EWMA from zero. */
        cell->rate_x100 = sample_x100;
        cell->spread_x100 = 0;
        cell->rate_seeded = true;
    } else {
        int32_t delta = sample_x100 - cell->rate_x100;
        cell->rate_x100 += (FLIPPERGOTCHI_BELIEF_EWMA_NUM * delta) / FLIPPERGOTCHI_BELIEF_EWMA_DEN;
        int32_t magnitude = delta < 0 ? -delta : delta;
        cell->spread_x100 += (FLIPPERGOTCHI_BELIEF_EWMA_NUM *
                              (magnitude - cell->spread_x100)) /
                             FLIPPERGOTCHI_BELIEF_EWMA_DEN;
    }

    belief->update_count++;
    belief->model_version_bump = belief->update_count % 1000u;
}

uint32_t flippergotchi_belief_staleness(
    const FlipperGotchiBelief* belief,
    FlipperGotchiActionKind action,
    uint8_t channel,
    uint32_t now_tick) {
    if(!belief || !flippergotchi_belief_channel_valid(channel)) return 0;

    const FlipperGotchiBeliefCell* cell = &belief->cells[flippergotchi_belief_index(
        flippergotchi_observation_class_for_action(action), channel)];
    if(cell->visit_count == 0) return 0;
    return now_tick - cell->last_visit_tick;
}

FlipperGotchiBeliefHighlight flippergotchi_belief_best_cell(
    const FlipperGotchiBelief* belief,
    FlipperGotchiObservationClass klass) {
    FlipperGotchiBeliefHighlight highlight = {0};
    highlight.klass = klass;
    highlight.channel = 0;

    if(!belief || klass >= FlipperGotchiObsClassCount) return highlight;

    for(size_t i = 0; i < FLIPPERGOTCHI_BELIEF_CHANNEL_COUNT; i++) {
        const FlipperGotchiBeliefCell* cell =
            &belief->cells[(size_t)klass * FLIPPERGOTCHI_BELIEF_CHANNEL_COUNT + i];
        if(!cell->measured) continue;
        if(highlight.channel == 0 || cell->rate_x100 > highlight.rate_x100) {
            highlight.channel = (uint8_t)(i + 1);
            highlight.rate_x100 = cell->rate_x100;
            highlight.visit_count = cell->visit_count;
            highlight.exposure_ms = cell->exposure_ms;
            highlight.measured = true;
        }
    }
    return highlight;
}

FlipperGotchiBeliefDigest flippergotchi_belief_digest(const FlipperGotchiBelief* belief) {
    FlipperGotchiBeliefDigest digest = {0};
    if(!belief) return digest;

    for(size_t i = 0; i < FLIPPERGOTCHI_BELIEF_CELL_COUNT; i++) {
        const FlipperGotchiBeliefCell* cell = &belief->cells[i];
        digest.total_exposure_ms += cell->exposure_ms;
        if(cell->observation_state == FlipperGotchiObservationFailed) {
            digest.fault_cells++;
        } else if(cell->measured) {
            if(cell->observation_state == FlipperGotchiObservationEmpty) {
                digest.empty_cells++;
            } else {
                digest.measured_cells++;
            }
        } else {
            digest.unmeasured_cells++;
        }
    }
    return digest;
}
