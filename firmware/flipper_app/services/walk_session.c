#include "walk_session.h"

#include <furi_hal_random.h>
#include <stdio.h>
#include <string.h>

void flippergotchi_walk_session_reset(
    FlipperGotchiWalkSession* session,
    bool crossover,
    uint32_t duration_limit_ms,
    uint16_t boot_id,
    const char* build_id,
    const char* config_hash) {
    if(!session) return;
    memset(session, 0, sizeof(*session));
    session->active = true;
    session->receive_only = true;
    session->privacy_pseudonymous = true;
    session->pseudonym_salt = furi_hal_random_get();
    session->crossover = crossover;
    session->duration_limit_ms = duration_limit_ms;
    session->boot_id = boot_id;
    session->start_tick_ms = 0;
    session->sd_free_min_bytes = UINT64_MAX;
    session->battery_min_pct = 100;
    session->arm = FlipperGotchiWalkArmPassive;
    strlcpy(
        session->build_id,
        build_id ? build_id : "unknown",
        sizeof(session->build_id));
    strlcpy(
        session->config_hash,
        config_hash ? config_hash : "unknown",
        sizeof(session->config_hash));
    strlcpy(session->arm_order, "n/a", sizeof(session->arm_order));
    strlcpy(session->pair_id, "n/a", sizeof(session->pair_id));
    strlcpy(session->stop_reason, "running", sizeof(session->stop_reason));
}

uint32_t flippergotchi_walk_next_seq(FlipperGotchiWalkSession* session) {
    if(!session) return 0;
    session->seq++;
    return session->seq;
}

const char* flippergotchi_walk_arm_name(uint8_t arm) {
    switch(arm) {
    case FlipperGotchiWalkArmBaseline:
        return "baseline";
    case FlipperGotchiWalkArmAdaptive:
        return "adaptive";
    case FlipperGotchiWalkArmPassive:
    default:
        return "walk_passive";
    }
}

bool flippergotchi_walk_advance_crossover(FlipperGotchiWalkSession* session) {
    if(!session) return false;
    if(!session->crossover) {
        session->arm = FlipperGotchiWalkArmPassive;
        session->warmup = false;
        strlcpy(session->pair_id, "n/a", sizeof(session->pair_id));
        strlcpy(session->arm_order, "n/a", sizeof(session->arm_order));
        return false;
    }

    if(session->pair_index >= FLIPPERGOTCHI_WALK_PAIR_LIMIT) {
        /* Predeclared pair budget reached: fall back to a passive tail instead
           of silently extending the experiment. */
        session->crossover = false;
        session->arm = FlipperGotchiWalkArmPassive;
        session->warmup = false;
        strlcpy(session->pair_id, "complete", sizeof(session->pair_id));
        strlcpy(session->arm_order, "complete", sizeof(session->arm_order));
        return true;
    }

    bool reset = false;
    if(session->arm_cycles == 0) {
        if((session->arm_index % 2U) == 0U) {
            session->pair_index++;
            snprintf(
                session->pair_id,
                sizeof(session->pair_id),
                "p%02u",
                (unsigned)session->pair_index);
        }
        bool pair_starts_adaptive = ((session->pair_index + session->boot_id) % 2U) == 0U;
        bool is_second_arm = (session->arm_index % 2U) == 1U;
        session->arm = (pair_starts_adaptive != is_second_arm) ?
                           FlipperGotchiWalkArmAdaptive :
                           FlipperGotchiWalkArmBaseline;
        snprintf(
            session->arm_order,
            sizeof(session->arm_order),
            "%s%s",
            pair_starts_adaptive ? "A" : "B",
            pair_starts_adaptive ? "B" : "A");
        session->warmup = true;
        reset = true;
    } else {
        session->warmup = false;
    }

    session->arm_cycles++;
    session->cycles++;
    if(session->arm_cycles >= FLIPPERGOTCHI_WALK_ARM_CYCLES) {
        session->arm_cycles = 0;
        session->arm_index++;
    }
    return reset;
}

void flippergotchi_walk_fp_add(FlipperGotchiWalkSession* session, uint32_t hash) {
    if(!session || hash == 0) return;
    for(size_t i = 0; i < session->fp_count; i++) {
        if(session->fp_hashes[i] == hash) return;
    }
    if(session->fp_count >= FLIPPERGOTCHI_WALK_FP_SLOTS) {
        session->fp_saturated++;
        return;
    }
    session->fp_hashes[session->fp_count++] = hash;
}

static uint32_t walk_fp_overlap_x100(
    const uint32_t* a,
    size_t an,
    const uint32_t* b,
    size_t bn) {
    if(an == 0 && bn == 0) return 100;
    if(an == 0 || bn == 0) return 0;
    size_t common = 0;
    for(size_t i = 0; i < an; i++) {
        for(size_t j = 0; j < bn; j++) {
            if(a[i] == b[j]) {
                common++;
                break;
            }
        }
    }
    size_t uni = an + bn - common;
    return uni ? (uint32_t)(common * 100U / uni) : 100U;
}

void flippergotchi_walk_fp_rotate(FlipperGotchiWalkSession* session) {
    if(!session) return;
    /* Score the sketch accumulated since the previous reference scan against
       the previous segment's sketch BEFORE rotating, then start a fresh sketch. */
    session->last_overlap_x100 = walk_fp_overlap_x100(
        session->fp_hashes, session->fp_count, session->prev_fp_hashes, session->prev_fp_count);
    session->segment_evidence =
        session->prev_fp_count > 0 && session->fp_count > 0 &&
        session->last_overlap_x100 < FLIPPERGOTCHI_WALK_FP_CHANGE_X100;

    memset(session->prev_fp_hashes, 0, sizeof(session->prev_fp_hashes));
    memcpy(
        session->prev_fp_hashes,
        session->fp_hashes,
        session->fp_count * sizeof(uint32_t));
    session->prev_fp_count = session->fp_count;
    memset(session->fp_hashes, 0, sizeof(session->fp_hashes));
    session->fp_count = 0;
}

bool flippergotchi_walk_safety_stop(
    FlipperGotchiWalkSession* session,
    uint32_t elapsed_ms,
    uint8_t battery_pct,
    bool charging,
    uint64_t sd_free_bytes,
    char* reason,
    size_t reason_size) {
    if(!session || !reason || reason_size == 0) return false;
    reason[0] = '\0';

    if(session->duration_limit_ms > 0 && elapsed_ms >= session->duration_limit_ms) {
        snprintf(
            reason,
            reason_size,
            "safety-stop: duration %lu ms reached",
            (unsigned long)session->duration_limit_ms);
        return true;
    }
    if(battery_pct > 0 && battery_pct <= FLIPPERGOTCHI_WALK_BATTERY_STOP_PCT && !charging) {
        snprintf(
            reason,
            reason_size,
            "safety-stop: battery %u%%",
            (unsigned)battery_pct);
        return true;
    }
    if(sd_free_bytes < FLIPPERGOTCHI_WALK_SD_STOP_FREE_BYTES) {
        snprintf(
            reason,
            reason_size,
            "safety-stop: sd_free %llu bytes",
            (unsigned long long)sd_free_bytes);
        return true;
    }
    return false;
}
