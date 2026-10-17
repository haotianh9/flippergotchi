#include "channel_scheduler.h"

#include <stdio.h>
#include <string.h>

#include "app_config.h"

static bool flippergotchi_channel_scheduler_valid_channel(uint8_t channel) {
    return channel > 0 && channel < 15;
}

void flippergotchi_channel_scheduler_add_candidate(
    FlipperGotchiChannelScheduler* scheduler,
    uint8_t channel) {
    if(!scheduler || !flippergotchi_channel_scheduler_valid_channel(channel)) return;

    for(size_t i = 0; i < scheduler->channel_count; i++) {
        if(scheduler->channels[i] == channel) return;
    }

    if(scheduler->channel_count < COUNT_OF(scheduler->channels)) {
        scheduler->channels[scheduler->channel_count++] = channel;
    }
}

static FlipperGotchiScoreBreakdown flippergotchi_channel_scheduler_window_score(
    const FlipperGotchiChannelScheduler* scheduler,
    const FlipperGotchiDwellWindow* window) {
    FlipperGotchiScoreBreakdown breakdown = {0};
    if(!window) return breakdown;

    uint32_t dwell_s = window->dwell_ms / 1000U;
    if(dwell_s == 0) dwell_s = 1;

    int16_t rssi_strength = 0;
    if(window->rssi_mean < 0) {
        rssi_strength = window->rssi_mean + 95;
        if(rssi_strength < 0) rssi_strength = 0;
        if(rssi_strength > 60) rssi_strength = 60;
    }

    breakdown.rssi_x100 = ((uint32_t)rssi_strength * 100U) / 60U;

    /* Information gain, expressed per second of dwell.
     *
     * discovery  - APs never seen before this session: entropy reduction on the
     *               AP set, the rarest and most valuable term
     * refinement - APs known to the session but newly active in this window: they
     *               refine where and when an entity appears, so they carry
     *               information even though the AP itself is not new
     * diversity  - distinct stations seen in the window. Station-level entities are
     *               the most numerous and, on the retained evidence, the largest
     *               single information carrier
     * coverage   - distinct APs observed in the window, a coarse coverage proxy
     *
     * new_in_session <= new_in_window by construction, but clamp anyway so a
     * malformed record cannot underflow.
     */
    uint32_t refinement_count = window->new_in_window;
    if(refinement_count > window->new_in_session) {
        refinement_count -= window->new_in_session;
    } else {
        refinement_count = 0;
    }

    breakdown.discovery_x100 = (1000U * window->new_in_session) / dwell_s;
    breakdown.refinement_x100 = (400U * refinement_count) / dwell_s;
    breakdown.diversity_x100 =
        (60U * (window->unique_transmitter_count + window->unique_receiver_count)) /
        dwell_s;
    breakdown.coverage_info_x100 = (25U * window->aps_seen) / dwell_s;
    breakdown.novelty_x100 = breakdown.discovery_x100 + breakdown.refinement_x100 +
                             breakdown.diversity_x100 + breakdown.coverage_info_x100;

    /* Throughput is still computed at its historical weight so the window log keeps
     * an unchanged, comparable yield figure, but it only enters the score by
     * FLIPPERGOTCHI_SCHEDULER_THROUGHPUT_IN_REWARD_PCT (default 0). See that
     * constant in app_config.h for the measurement behind the default. */
    breakdown.yield_x100 =
        (100U * window->beacons + 100U * window->probes + 60U * window->mgmt_frames +
         40U * window->ctrl_frames + 100U * window->data_frames + 150U * window->eapol) /
        dwell_s;
    uint32_t throughput_in_reward_x100 =
        (breakdown.yield_x100 * FLIPPERGOTCHI_SCHEDULER_THROUGHPUT_IN_REWARD_PCT) / 100U;
    breakdown.repeat_penalty_x100 = (window->known_repeat * 10U) / dwell_s;
    breakdown.repeat_penalty_x100 += (window->fcs_fail_reported * 5U) / dwell_s;

    if(scheduler && flippergotchi_channel_scheduler_valid_channel(window->channel)) {
        uint32_t spent_s = scheduler->spent_ms[window->channel] / 1000U;
        breakdown.exploration_x100 = spent_s < 15U ? (150U - MIN(spent_s * 10U, 150U)) : 0U;
        breakdown.coverage_x100 = scheduler->spent_ms[window->channel] <= window->dwell_ms ? 100U : 0U;
        breakdown.recent_penalty_x100 = scheduler->previous_channel == window->channel ? 100U : 0U;
    }

    breakdown.total_x100 = breakdown.novelty_x100 + throughput_in_reward_x100 +
                           ((50U * breakdown.rssi_x100) / 100U) +
                           breakdown.exploration_x100 + breakdown.coverage_x100;
    uint32_t penalties = breakdown.recent_penalty_x100 + breakdown.repeat_penalty_x100;
    breakdown.total_x100 = breakdown.total_x100 > penalties ? breakdown.total_x100 - penalties : 0U;
    return breakdown;
}

void flippergotchi_channel_scheduler_init(FlipperGotchiChannelScheduler* scheduler) {
    if(!scheduler) return;

    memset(scheduler, 0, sizeof(FlipperGotchiChannelScheduler));
    scheduler->current_index = 0;
    scheduler->dwell_ms = 5000;
    snprintf(scheduler->last_choice_reason, sizeof(scheduler->last_choice_reason), "no-candidates");
}

uint8_t flippergotchi_channel_scheduler_current(const FlipperGotchiChannelScheduler* scheduler) {
    if(!scheduler || scheduler->channel_count == 0) return 0;
    return scheduler->channels[scheduler->current_index];
}

uint8_t flippergotchi_channel_scheduler_next(FlipperGotchiChannelScheduler* scheduler) {
    if(!scheduler || scheduler->channel_count == 0) return 0;

    scheduler->decisions++;
    scheduler->previous_channel = flippergotchi_channel_scheduler_current(scheduler);

    size_t best_unvisited_index = scheduler->channel_count;
    uint16_t best_unvisited_score = 0;

    for(size_t i = 0; i < scheduler->channel_count; i++) {
        uint8_t channel = scheduler->channels[i];
        uint16_t observations = flippergotchi_channel_scheduler_observations(scheduler, channel);
        uint16_t visits = flippergotchi_channel_scheduler_visits(scheduler, channel);

        if(visits == 0) {
            uint16_t unvisited_score = observations ? (observations + 1000U) : 1U;
            if(unvisited_score >= best_unvisited_score) {
                best_unvisited_score = unvisited_score;
                best_unvisited_index = i;
            }
        }
    }

    if(best_unvisited_index < scheduler->channel_count) {
        scheduler->current_index = best_unvisited_index;
        snprintf(
            scheduler->last_choice_reason,
            sizeof(scheduler->last_choice_reason),
            "unvisited-observed");
    } else {
        size_t best_index = scheduler->current_index;
        uint32_t best_score = 0;
        uint32_t lowest_spent_ms = UINT32_MAX;

        for(size_t i = 0; i < scheduler->channel_count; i++) {
            uint8_t channel = scheduler->channels[i];
            if(scheduler->spent_ms[channel] < lowest_spent_ms) {
                lowest_spent_ms = scheduler->spent_ms[channel];
            }
        }

        for(size_t offset = 1; offset <= scheduler->channel_count; offset++) {
            size_t index = (scheduler->current_index + offset) % scheduler->channel_count;
            uint8_t channel = scheduler->channels[index];
            uint32_t observations =
                flippergotchi_channel_scheduler_observations(scheduler, channel);
            uint32_t visits = flippergotchi_channel_scheduler_visits(scheduler, channel);
            uint32_t score = scheduler->score_x100[channel];
            score += (observations * 25U) / (visits + 1U);
            score += (scheduler->spent_ms[channel] <= lowest_spent_ms + 1000U) ? 150U : 0U;

            /* Decaying exploration bonus: under-sampled channels keep a small pull, but
             * unlike the old "every third decision rotates" override this can never
             * bypass a genuinely higher-scoring channel. */
            score += FLIPPERGOTCHI_SCHEDULER_EXPLORATION_BONUS_X100 / (visits + 1U);

            uint32_t spent_penalty = (scheduler->spent_ms[channel] / 1000U) * 5U;
            score = (score > spent_penalty) ? (score - spent_penalty) : 0;

            /* Strictly greater: ties resolve to the first candidate, so the choice
             * is deterministic instead of depending on scan order. */
            if(score > best_score) {
                best_score = score;
                best_index = index;
            }
        }

        scheduler->current_index = best_index;
        snprintf(
            scheduler->last_choice_reason,
            sizeof(scheduler->last_choice_reason),
            "score-coverage");
    }

    uint8_t channel = flippergotchi_channel_scheduler_current(scheduler);
    uint16_t observations = flippergotchi_channel_scheduler_observations(scheduler, channel);
    uint16_t visits = flippergotchi_channel_scheduler_visits(scheduler, channel);
    uint32_t score = flippergotchi_channel_scheduler_score_x100(scheduler, channel);
    if(visits == 0 && observations >= 5) {
        scheduler->dwell_ms = 5000;
    } else if(visits == 0) {
        scheduler->dwell_ms = 5000;
    } else if(score >= 750 || observations >= 8) {
        scheduler->dwell_ms = 10000;
    } else if(score >= 250 || observations >= 3) {
        scheduler->dwell_ms = 5000;
    } else {
        scheduler->dwell_ms = 3000;
    }

    return flippergotchi_channel_scheduler_current(scheduler);
}

uint32_t flippergotchi_channel_scheduler_dwell_ms(const FlipperGotchiChannelScheduler* scheduler) {
    if(!scheduler || scheduler->dwell_ms == 0) return 5000;
    return scheduler->dwell_ms;
}

uint16_t flippergotchi_channel_scheduler_observations(
    const FlipperGotchiChannelScheduler* scheduler,
    uint8_t channel) {
    if(!scheduler || channel >= COUNT_OF(scheduler->observations)) return 0;
    return scheduler->observations[channel];
}

uint16_t flippergotchi_channel_scheduler_visits(
    const FlipperGotchiChannelScheduler* scheduler,
    uint8_t channel) {
    if(!scheduler || channel >= COUNT_OF(scheduler->visits)) return 0;
    return scheduler->visits[channel];
}

void flippergotchi_channel_scheduler_mark_visit(
    FlipperGotchiChannelScheduler* scheduler,
    uint8_t channel) {
    if(!scheduler || channel >= COUNT_OF(scheduler->visits)) return;
    scheduler->visits[channel]++;
}

void flippergotchi_channel_scheduler_observe(
    FlipperGotchiChannelScheduler* scheduler,
    const FlipperGotchiTelemetry* telemetry) {
    if(!scheduler || !telemetry || !telemetry->valid) return;
    if(telemetry->kind == FlipperGotchiTelemetryKindCsiSummary) return;

    if(telemetry->channel > 0 &&
       telemetry->channel < (int)COUNT_OF(scheduler->observations)) {
        scheduler->observations[telemetry->channel]++;
    }

    flippergotchi_channel_scheduler_add_candidate(scheduler, telemetry->channel);
}

uint32_t flippergotchi_channel_scheduler_record_window(
    FlipperGotchiChannelScheduler* scheduler,
    const FlipperGotchiDwellWindow* window) {
    if(!scheduler || !window || !flippergotchi_channel_scheduler_valid_channel(window->channel)) {
        return 0;
    }

    flippergotchi_channel_scheduler_add_candidate(scheduler, window->channel);

    uint8_t channel = window->channel;
    FlipperGotchiScoreBreakdown breakdown =
        flippergotchi_channel_scheduler_window_score(scheduler, window);
    uint32_t score = breakdown.total_x100;
    uint32_t old_score = scheduler->score_x100[channel];

    scheduler->last_score_x100[channel] = score;
    scheduler->last_score_breakdown[channel] = breakdown;
    scheduler->score_x100[channel] = old_score ? ((old_score * 3U) + score) / 4U : score;
    scheduler->spent_ms[channel] += window->dwell_ms;

    return score;
}

uint32_t flippergotchi_channel_scheduler_score_x100(
    const FlipperGotchiChannelScheduler* scheduler,
    uint8_t channel) {
    if(!scheduler || channel >= COUNT_OF(scheduler->score_x100)) return 0;
    return scheduler->score_x100[channel];
}

FlipperGotchiScoreBreakdown flippergotchi_channel_scheduler_score_breakdown(
    const FlipperGotchiChannelScheduler* scheduler,
    uint8_t channel) {
    FlipperGotchiScoreBreakdown breakdown = {0};
    if(!scheduler || channel >= COUNT_OF(scheduler->last_score_breakdown)) return breakdown;
    return scheduler->last_score_breakdown[channel];
}

const char* flippergotchi_channel_scheduler_choice_reason(
    const FlipperGotchiChannelScheduler* scheduler) {
    if(!scheduler) return "";
    return scheduler->last_choice_reason;
}
