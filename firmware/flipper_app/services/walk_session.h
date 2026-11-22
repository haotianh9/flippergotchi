#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/** Walk Survey session schema (Issue #1). Bump on any field change. */
#define FLIPPERGOTCHI_WALK_SCHEMA_VERSION (2)

/** Bounded fingerprint sketch: never retain every BSSID in RAM. */
#define FLIPPERGOTCHI_WALK_FP_SLOTS (32)
#define FLIPPERGOTCHI_WALK_FP_CHANGE_X100 (50)

/** Automated crossover: fixed-length alternating AB/BA blocks. */
#define FLIPPERGOTCHI_WALK_ARM_CYCLES (6)
/* Default budget is above the 3 sites × 5 balanced pairs confirmatory floor;
   site annotations are still required, so a long session alone is not proof. */
#define FLIPPERGOTCHI_WALK_PAIR_LIMIT (30)

/** Explicit safety stops (not the deferred marginal-value stop rule). */
#define FLIPPERGOTCHI_WALK_BATTERY_STOP_PCT (10)
#define FLIPPERGOTCHI_WALK_SD_STOP_FREE_BYTES (32ULL * 1024ULL * 1024ULL)

typedef enum {
    FlipperGotchiWalkArmPassive = 0,
    FlipperGotchiWalkArmBaseline = 1,
    FlipperGotchiWalkArmAdaptive = 2,
} FlipperGotchiWalkArm;

typedef struct {
    /* Session identity / provenance. */
    uint16_t boot_id;
    char build_id[40];
    char config_hash[16];
    char start_utc[32];
    bool utc_valid;
    bool active;
    bool crossover;
    bool receive_only;
    bool privacy_pseudonymous;
    /** Random per-session salt for exported `ap_xxxxxxxx` pseudonyms. */
    uint32_t pseudonym_salt;
    uint32_t start_tick_ms;
    uint32_t duration_limit_ms;

    /* Sequence, segmentation and crossover bookkeeping. */
    uint32_t seq;
    uint32_t gaps;
    uint32_t invalid_samples;
    uint32_t marks;
    uint32_t references;
    uint32_t segments;
    uint32_t cycles;
    uint8_t arm;
    uint32_t arm_cycles;
    uint32_t arm_index;
    uint32_t pair_index;
    bool warmup;
    char pair_id[24];
    char arm_order[8];

    /* Bounded RF fingerprint sketch and overlap with the previous segment. */
    uint32_t fp_hashes[FLIPPERGOTCHI_WALK_FP_SLOTS];
    size_t fp_count;
    size_t fp_saturated;
    uint32_t prev_fp_hashes[FLIPPERGOTCHI_WALK_FP_SLOTS];
    size_t prev_fp_count;
    uint32_t last_overlap_x100;
    bool segment_evidence;

    /* Cumulative counter baselines for per-record deltas. */
    uint32_t last_rx_bytes;
    uint32_t last_rx_consumed;
    uint32_t last_rx_dropped;
    uint32_t last_rx_callbacks;
    uint32_t last_parser_errors;
    uint32_t last_sd_written;
    uint32_t battery_min_pct;
    uint64_t sd_free_min_bytes;

    char stop_reason[64];
} FlipperGotchiWalkSession;

void flippergotchi_walk_session_reset(
    FlipperGotchiWalkSession* session,
    bool crossover,
    uint32_t duration_limit_ms,
    uint16_t boot_id,
    const char* build_id,
    const char* config_hash);

uint32_t flippergotchi_walk_next_seq(FlipperGotchiWalkSession* session);

/** Advance the crossover state machine. Returns true when policy/belief must reset. */
bool flippergotchi_walk_advance_crossover(FlipperGotchiWalkSession* session);

const char* flippergotchi_walk_arm_name(uint8_t arm);

/** Add a BSSID hash to the bounded current-segment sketch. */
void flippergotchi_walk_fp_add(FlipperGotchiWalkSession* session, uint32_t hash);

/** Rotate the current sketch into "previous" at a reference scan and score overlap. */
void flippergotchi_walk_fp_rotate(FlipperGotchiWalkSession* session);

/**
 * Safety stop check. This is deliberately independent of the deferred
 * marginal-value stop rule: only battery, SD space and an optional operator
 * duration budget can end a walk early.
 */
bool flippergotchi_walk_safety_stop(
    FlipperGotchiWalkSession* session,
    uint32_t elapsed_ms,
    uint8_t battery_pct,
    bool charging,
    uint64_t sd_free_bytes,
    char* reason,
    size_t reason_size);
