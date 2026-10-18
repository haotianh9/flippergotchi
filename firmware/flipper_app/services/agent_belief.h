#pragma once

#include <furi.h>

#include "action_outcome.h"
#include "action_registry.h"

/**
 * Compact agent Belief State (Phase 2 of the agent roadmap).
 *
 * The contract that makes this tractable on 256 KB of shared SRAM:
 *
 *  1. Cells are keyed by (observation class, channel), NOT by (action, channel).
 *     There are 7 instrument classes, not 21 actions. `Beacon Sniffer`,
 *     `Tracked AP` and `Targeted Beacon Sniffer` are the same instrument; treating
 *     them as separate keys would split the evidence for one measurement tool
 *     across three cells and starve all of them.
 *  2. Each cell keeps only cumulative sums and EWMA estimates. No history is
 *     retained, so the whole structure is fixed-size and bounds itself.
 *  3. Three observation states are kept distinct: unmeasured, measured-empty and
 *     measured-failed. None of them is ever collapsed into a numeric zero.
 *
 * All arithmetic is integer/fixed-point. The Python reference model in
 * `analysis/belief_model.py` implements exactly these update rules so the two can
 * be diffed on real JSONL.
 */

/** Observation instruments. A cell is one class on one channel. */
typedef enum {
    FlipperGotchiObsClassApScan = 0,
    FlipperGotchiObsClassBeacon,
    FlipperGotchiObsClassPacket,
    FlipperGotchiObsClassCsi,
    FlipperGotchiObsClassRouter,
    FlipperGotchiObsClassEapol,
    FlipperGotchiObsClassDeauth,
    FlipperGotchiObsClassCount,
} FlipperGotchiObservationClass;

#define FLIPPERGOTCHI_BELIEF_CHANNEL_COUNT 14
#define FLIPPERGOTCHI_BELIEF_CELL_COUNT \
    (FlipperGotchiObsClassCount * FLIPPERGOTCHI_BELIEF_CHANNEL_COUNT)

/**
 * Pass this when the caller has no real event count for the run.
 *
 * The alternative — passing 0 — would drive the rate estimate toward zero and make
 * a busy channel look quiet. Until Phase 3 wires per-action telemetry counters,
 * unknown is the only honest value, so exposure and observation state are recorded
 * and the rate is deliberately left alone.
 */
#define FLIPPERGOTCHI_BELIEF_EVENTS_UNKNOWN 0xFFFFFFFFu

/** Exploration bonus numerator, per under-sampled cell. Kept alongside the rate
 *  weights so both are mirrored by the Python model. */
#define FLIPPERGOTCHI_BELIEF_EXPLORATION_NUM 200

/** EWMA weight, as a numerator over 256. 1/8 ≈ responds within ~8 observations. */
#define FLIPPERGOTCHI_BELIEF_EWMA_NUM 32
#define FLIPPERGOTCHI_BELIEF_EWMA_DEN 256

typedef struct {
    /** Effective observation time actually spent here, in ms. */
    uint32_t exposure_ms;
    /** Number of observations of this class on this channel. */
    uint32_t visit_count;
    /** furi_get_tick() at the most recent observation. */
    uint32_t last_visit_tick;
    /** EWMA of observed events per second, x100. */
    int32_t rate_x100;
    /** EWMA of |sample - rate|, x100. An uncertainty proxy, not a variance. */
    int32_t spread_x100;
    /** Observation state of the most recent run. */
    FlipperGotchiObservationOutcome observation_state;
    /** True once any usable observation has been recorded here. Sticky. */
    bool measured;
    /**
     * True once the rate has been seeded by a real event-bearing sample.
     *
     * Separate from `measured`: a cell can have several count-only observations
     * (no event counter wired yet) before the first sample that carries a count,
     * and seeding on the literal first observation would make that sample fold
     * into an EWMA from zero instead of becoming the estimate.
     */
    bool rate_seeded;
    /** New entities (BSSIDs) first seen at this cell, cumulative. */
    uint32_t novelty_count;
    /** EWMA of mission-projected reward, x100. This is the planner's value signal. */
    int32_t score_x100;
    /** True once score_x100 has been seeded. */
    bool score_seeded;
} FlipperGotchiBeliefCell;

typedef struct {
    uint32_t schema_version;
    FlipperGotchiBeliefCell cells[FLIPPERGOTCHI_BELIEF_CELL_COUNT];
    uint32_t update_count;
    uint32_t model_version_bump;
} FlipperGotchiBelief;

/** Which instrument an action is. Pure classification, no side effects. */
FlipperGotchiObservationClass flippergotchi_observation_class_for_action(
    FlipperGotchiActionKind action);

const char* flippergotchi_observation_class_name(FlipperGotchiObservationClass klass);

void flippergotchi_belief_reset(FlipperGotchiBelief* belief);

/**
 * Record one observation. `events_seen` is what the instrument actually counted;
 * `exposure_ms` is how long it was really looking.
 *
 * The rate is events/second, so a 3 s window and a 10 s window on the same channel
 * are comparable afterwards — which is the whole reason exposure is tracked
 * separately from visit count.
 */
void flippergotchi_belief_observe(
    FlipperGotchiBelief* belief,
    FlipperGotchiActionKind action,
    uint8_t channel,
    uint32_t events_seen,
    uint32_t novelty,
    uint32_t exposure_ms,
    FlipperGotchiObservationOutcome observation_state);

/**
 * Staleness in ticks. Used as the scarcity term of the exploration bonus; a cell
 * with a high rate that has not been visited recently is still worth revisiting.
 */
uint32_t flippergotchi_belief_staleness(
    const FlipperGotchiBelief* belief,
    FlipperGotchiActionKind action,
    uint8_t channel,
    uint32_t now_tick);

/** Compact per-class summary of the best-known channel, for logging and UI. */
typedef struct {
    FlipperGotchiObservationClass klass;
    uint8_t channel;
    int32_t rate_x100;
    uint32_t visit_count;
    uint32_t exposure_ms;
    bool measured;
} FlipperGotchiBeliefHighlight;

FlipperGotchiBeliefHighlight flippergotchi_belief_best_cell(
    const FlipperGotchiBelief* belief,
    FlipperGotchiObservationClass klass);

/** Fixed-size digest written into the module log. Never grows with history. */
typedef struct {
    uint32_t measured_cells;
    uint32_t empty_cells;
    uint32_t fault_cells;
    uint32_t unmeasured_cells;
    uint32_t total_exposure_ms;
    uint32_t novelty_count;
    int32_t best_score_x100;
} FlipperGotchiBeliefDigest;

FlipperGotchiBeliefDigest flippergotchi_belief_digest(const FlipperGotchiBelief* belief);

/**
 * Mission-projected reward of one observation, x100.
 *
 * Deliberately a single documented rule rather than a tuned set of weights: the
 * Survey objective is "learn the environment per unit time", so reward is
 * discovery + activity, minus the dwell the observation cost.
 *
 * `Failed` and `Unknown` contribute nothing — that is the whole point of the
 * three-level outcome, since counting them would reward the agent for looking
 * busy rather than for learning.
 *
 * Mirrored exactly in `analysis/belief_model.py`.
 */
int32_t flippergotchi_belief_reward_x100(
    uint32_t events_seen,
    uint32_t novelty,
    uint32_t exposure_ms,
    FlipperGotchiObservationOutcome observation_state);

/**
 * Planning value of a cell: EWMA reward plus an exploration bonus that favours
 * under-sampled cells.
 *
 * The bonus is `K*100/(visits+1)` rather than a sqrt-of-log UCB term, because a
 * monotone integer surrogate is cheap enough for 64 MHz and has no libm
 * dependency. It preserves the property that matters early: never-visited cells
 * outrank exhaustively-known ones.
 */
int32_t flippergotchi_belief_cell_value_x100(const FlipperGotchiBeliefCell* cell);

/** Value of "run this action on this channel next", before any time cost. */
int32_t flippergotchi_belief_action_value_x100(
    const FlipperGotchiBelief* belief,
    FlipperGotchiActionKind action,
    uint8_t channel);

/**
 * Estimated wall-clock cost of a candidate in ms: channel settle plus dwell.
 * Compared against value, this is what turns the selection into value-per-time.
 */
uint32_t flippergotchi_belief_candidate_cost_ms(
    uint32_t dwell_ms,
    uint8_t channel,
    uint8_t current_channel);

/**
 * Discrete dwell ladder, x100 spread thresholds.
 *
 * A cell whose rate estimate is still moving needs a long dwell; one that has
 * settled does not. Mirrored in `analysis/belief_model.py`.
 */
#define FLIPPERGOTCHI_BELIEF_SPREAD_HIGH_X100 (500)
#define FLIPPERGOTCHI_BELIEF_SPREAD_LOW_X100 (50)

/** Dwell options in ms: quick explore / standard / deep track. */
#define FLIPPERGOTCHI_BELIEF_DWELL_QUICK_MS (3000)
#define FLIPPERGOTCHI_BELIEF_DWELL_STANDARD_MS (5000)
#define FLIPPERGOTCHI_BELIEF_DWELL_DEEP_MS (10000)

/** After this many visits a cell is considered well-sampled. Its rate and its
 *  fluctuation are already understood, so further dwell on it is capped at QUICK
 *  instead of being re-scored DEEP on transient spread. Honest A/B finding (§9.3):
 *  the adaptive arm over-spent on already-known cells in a saturated environment.
 *  Mirrored in `analysis/belief_model.py`. */
#define FLIPPERGOTCHI_BELIEF_VISIT_WELL_SAMPLED (8)

/**
 * Choose how long to observe on this instrument and channel.
 *
 * Discrete before continuous, per the roadmap: three rungs beat a continuous range
 * you cannot calibrate, and at 300 ms settle a 3 s dwell already spends ~10 % of its
 * budget on switching.
 *
 * `AP Scan` and the CSI family keep their hardware-validated durations — their dwell
 * is set by what the ESP32 needs to complete a scan, not by what the agent would
 * prefer. Applying a ladder there would fight the module's own timing.
 *
 * Mirrored in `analysis/belief_model.py`.
 */
uint32_t flippergotchi_belief_dwell_ms(
    const FlipperGotchiBelief* belief,
    FlipperGotchiActionKind action,
    uint8_t channel);
