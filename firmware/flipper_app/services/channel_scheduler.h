#pragma once

#include <furi.h>
#include "telemetry_parser.h"

#define FLIPPERGOTCHI_SCHEDULER_MAX_CHANNELS (16)

typedef struct {
    uint8_t channel;
    uint32_t dwell_ms;
    uint16_t aps_seen;
    uint16_t new_aps;
    uint16_t new_in_window;
    uint16_t new_in_session;
    uint16_t known_repeat;
    uint16_t beacons;
    uint16_t probes;
    uint16_t mgmt_frames;
    uint16_t ctrl_frames;
    uint16_t data_frames;
    uint16_t eapol;
    uint16_t fcs_fail_reported;
    uint16_t unique_transmitter_count;
    uint16_t unique_receiver_count;
    int16_t rssi_mean;
} FlipperGotchiDwellWindow;

typedef struct {
    uint32_t yield_x100;
    /* Information terms. novelty_x100 is their aggregate; the parts are
     * kept separate so the window log shows where a score came from. */
    uint32_t discovery_x100;
    uint32_t refinement_x100;
    uint32_t diversity_x100;
    uint32_t coverage_info_x100;
    uint32_t novelty_x100;
    uint32_t rssi_x100;
    uint32_t exploration_x100;
    uint32_t coverage_x100;
    uint32_t recent_penalty_x100;
    uint32_t repeat_penalty_x100;
    uint32_t total_x100;
} FlipperGotchiScoreBreakdown;

typedef struct {
    uint8_t channels[FLIPPERGOTCHI_SCHEDULER_MAX_CHANNELS];
    uint16_t observations[15];
    uint16_t visits[15];
    uint32_t score_x100[15];
    uint32_t last_score_x100[15];
    FlipperGotchiScoreBreakdown last_score_breakdown[15];
    uint32_t spent_ms[15];
    size_t channel_count;
    size_t current_index;
    uint8_t previous_channel;
    uint32_t decisions;
    uint32_t dwell_ms;
    char last_choice_reason[48];
} FlipperGotchiChannelScheduler;

void flippergotchi_channel_scheduler_init(FlipperGotchiChannelScheduler* scheduler);

void flippergotchi_channel_scheduler_add_candidate(
    FlipperGotchiChannelScheduler* scheduler,
    uint8_t channel);

uint8_t flippergotchi_channel_scheduler_current(const FlipperGotchiChannelScheduler* scheduler);

uint8_t flippergotchi_channel_scheduler_next(FlipperGotchiChannelScheduler* scheduler);

uint32_t flippergotchi_channel_scheduler_dwell_ms(const FlipperGotchiChannelScheduler* scheduler);

uint16_t flippergotchi_channel_scheduler_observations(
    const FlipperGotchiChannelScheduler* scheduler,
    uint8_t channel);

uint16_t flippergotchi_channel_scheduler_visits(
    const FlipperGotchiChannelScheduler* scheduler,
    uint8_t channel);

void flippergotchi_channel_scheduler_mark_visit(
    FlipperGotchiChannelScheduler* scheduler,
    uint8_t channel);

void flippergotchi_channel_scheduler_observe(
    FlipperGotchiChannelScheduler* scheduler,
    const FlipperGotchiTelemetry* telemetry);

uint32_t flippergotchi_channel_scheduler_record_window(
    FlipperGotchiChannelScheduler* scheduler,
    const FlipperGotchiDwellWindow* window);

uint32_t flippergotchi_channel_scheduler_score_x100(
    const FlipperGotchiChannelScheduler* scheduler,
    uint8_t channel);

FlipperGotchiScoreBreakdown flippergotchi_channel_scheduler_score_breakdown(
    const FlipperGotchiChannelScheduler* scheduler,
    uint8_t channel);

const char* flippergotchi_channel_scheduler_choice_reason(
    const FlipperGotchiChannelScheduler* scheduler);
