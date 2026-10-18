#include "agent_belief.h"

#include "app_config.h"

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
    uint32_t novelty,
    uint32_t exposure_ms,
    FlipperGotchiObservationOutcome observation_state) {
    if(!belief || !flippergotchi_belief_channel_valid(channel)) return;

    FlipperGotchiBeliefCell* cell = &belief->cells[flippergotchi_belief_index(
        flippergotchi_observation_class_for_action(action), channel)];
    int32_t reward = 0;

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

    cell->novelty_count += novelty;

    reward = flippergotchi_belief_reward_x100(
        events_seen, novelty, exposure_ms, observation_state);
    if(!cell->score_seeded) {
        cell->score_x100 = reward;
        cell->score_seeded = true;
    } else {
        cell->score_x100 += (FLIPPERGOTCHI_BELIEF_EWMA_NUM *
                             (reward - cell->score_x100)) /
                            FLIPPERGOTCHI_BELIEF_EWMA_DEN;
    }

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
        digest.novelty_count += cell->novelty_count;
        if(cell->score_seeded && cell->score_x100 > digest.best_score_x100) {
            digest.best_score_x100 = cell->score_x100;
        }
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

int32_t flippergotchi_belief_reward_x100(
    uint32_t events_seen,
    uint32_t novelty,
    uint32_t exposure_ms,
    FlipperGotchiObservationOutcome observation_state) {
    /* Only a usable observation can earn anything. A failed or unwired run costs
       time and must not look like success. */
    if(observation_state != FlipperGotchiObservationValid &&
       observation_state != FlipperGotchiObservationEmpty) {
        return 0;
    }

    int32_t reward = 0;

    /* Discovery dominates: a new BSSID is the clearest evidence the environment
       was misread. Repeats earn nothing, so 500 duplicate beacons cannot buy
       their way back to the front of the queue. */
    if(novelty > 0) {
        reward += novelty > 4 ? 50 : (int32_t)(novelty * 10);
    }

    /* Activity, capped so a flood of frames on one channel is not unbounded. */
    if(events_seen != FLIPPERGOTCHI_BELIEF_EVENTS_UNKNOWN && exposure_ms > 0) {
        uint32_t per_sec = (events_seen * 1000u) / exposure_ms;
        if(per_sec > 15) per_sec = 15;
        reward += (int32_t)per_sec;
    }

    /* Time actually spent is a real cost, 2 points per second. */
    reward -= (int32_t)((exposure_ms / 1000u) * 2);

    return reward;
}

int32_t flippergotchi_belief_cell_value_x100(const FlipperGotchiBeliefCell* cell) {
    if(!cell) return 0;

    int32_t value = cell->score_seeded ? cell->score_x100 : 0;
    /* Under-sampled cells are preferred; a cell that has been visited 100 times
       is well understood and earns no exploration credit. */
    value += FLIPPERGOTCHI_BELIEF_EXPLORATION_NUM /
             (int32_t)(cell->visit_count + 1u);
    return value;
}

int32_t flippergotchi_belief_action_value_x100(
    const FlipperGotchiBelief* belief,
    FlipperGotchiActionKind action,
    uint8_t channel) {
    if(!belief || !flippergotchi_belief_channel_valid(channel)) return 0;

    const FlipperGotchiBeliefCell* cell = &belief->cells[flippergotchi_belief_index(
        flippergotchi_observation_class_for_action(action), channel)];
    return flippergotchi_belief_cell_value_x100(cell);
}

uint32_t flippergotchi_belief_dwell_ms(
    const FlipperGotchiBelief* belief,
    FlipperGotchiActionKind action,
    uint8_t channel) {
    /* AP Scan and CSI keep their hardware-validated durations. */
    FlipperGotchiObservationClass klass = flippergotchi_observation_class_for_action(action);
    if(klass == FlipperGotchiObsClassApScan || klass == FlipperGotchiObsClassCsi) {
        return flippergotchi_action_dwell_ms(action);
    }

    if(!belief || !flippergotchi_belief_channel_valid(channel)) {
        return FLIPPERGOTCHI_BELIEF_DWELL_STANDARD_MS;
    }

    const FlipperGotchiBeliefCell* cell =
        &belief->cells[flippergotchi_belief_index(klass, channel)];

    /* Never measured here: this is the first look, so learn it properly. */
    if(cell->visit_count == 0) {
        return FLIPPERGOTCHI_BELIEF_DWELL_DEEP_MS;
    }

    /* Well-sampled cell: its rate and its fluctuation are already understood.
       Further dwell mostly re-measures intrinsic noise and buys little, so cap at
       the cheapest rung instead of being re-scored DEEP on transient spread. This
       is the §9.3 fix: the adaptive arm spent 10 s on known cells in a saturated
       map and ran fewer cycles than v0.8. A high visit_count should pull it back
       to QUICK. */
    if(cell->visit_count >= FLIPPERGOTCHI_BELIEF_VISIT_WELL_SAMPLED) {
        return FLIPPERGOTCHI_BELIEF_DWELL_QUICK_MS;
    }

    /* The rate estimate is still moving, so more samples are worth their cost. */
    if(cell->spread_x100 > FLIPPERGOTCHI_BELIEF_SPREAD_HIGH_X100) {
        return FLIPPERGOTCHI_BELIEF_DWELL_DEEP_MS;
    }
    if(cell->spread_x100 > FLIPPERGOTCHI_BELIEF_SPREAD_LOW_X100) {
        return FLIPPERGOTCHI_BELIEF_DWELL_STANDARD_MS;
    }
    /* Settled channel: a short dwell re-confirms freshness cheaply. */
    return FLIPPERGOTCHI_BELIEF_DWELL_QUICK_MS;
}

uint32_t flippergotchi_belief_candidate_cost_ms(
    uint32_t dwell_ms,
    uint8_t channel,
    uint8_t current_channel) {
    /* Takes the dwell as an argument on purpose: computing it internally from the
       action default reported a cost that did not match the dwell actually chosen. */
    uint32_t cost = dwell_ms;
    /* Switching channels is not free: the radio needs settle time. */
    if(channel != current_channel) {
        cost += FLIPPERGOTCHI_CHANNEL_SETTLE_MS;
    }
    return cost;
}
