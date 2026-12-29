#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/*
 * FlipperGotchi Sub-GHz (CC1101) strictly passive observation interface.
 *
 * Targets official Flipper Zero SDK 1.4.3 / API 87.1 (furi_hal_subghz).
 * Receive-only by construction: exposes bounded frequency validation, RSSI
 * sweep sampling, dwell pacing, and structured FGSUBGHZ record formatting.
 * No transmit paths are implemented or exposed.
 *
 * Compilation into FlipperGotchi FAP binaries is gated behind
 * FLIPPERGOTCHI_ENABLE_SUBGHZ_OBS (off by default) so public_release SHF_ALLOC
 * and action admission remain unchanged until live hardware qualification.
 */

#ifdef __cplusplus
extern "C" {
#endif

#define SUBGHZ_OBS_MIN_STEP_HZ        (5000U)
#define SUBGHZ_OBS_MAX_STEP_HZ        (1000000U)
#define SUBGHZ_OBS_MIN_DWELL_MS       (2U)
#define SUBGHZ_OBS_MAX_DWELL_MS       (500U)
#define SUBGHZ_OBS_MAX_BINS_PER_SWEEP (256U)
#define SUBGHZ_OBS_SETTLE_US          (800U)
#define SUBGHZ_OBS_MIN_AVG_SAMPLES    (1U)
#define SUBGHZ_OBS_MAX_AVG_SAMPLES    (16U)
#define SUBGHZ_OBS_RSSI_MIN_CDBM      (-14000)
#define SUBGHZ_OBS_RSSI_MAX_CDBM      (2000)

typedef enum {
    SubGhzObsBandRadiosonde400 = 0,
    SubGhzObsBandIsm433,
    SubGhzObsBandAmateurSat435,
    SubGhzObsBandIsm868Eu,
    SubGhzObsBandCount,
} SubGhzObsBandId;

typedef enum {
    SubGhzObsPresetOok270 = 0,
    SubGhzObsPresetOok650,
    SubGhzObsPreset2FskDev238,
    SubGhzObsPreset2FskDev476,
    SubGhzObsPresetGfsk999,
    SubGhzObsPresetMsk9997,
    SubGhzObsPresetCount,
} SubGhzObsPreset;

typedef enum {
    SubGhzObsStatusOk = 0,
    SubGhzObsStatusInvalidArg,
    SubGhzObsStatusOutOfBand,
    SubGhzObsStatusHardwareRejectedFreq,
    SubGhzObsStatusNotOpen,
    SubGhzObsStatusBufferTooSmall,
    SubGhzObsStatusInvalidSample,
    SubGhzObsStatusCanceled,
} SubGhzObsStatus;

typedef struct {
    SubGhzObsBandId id;
    const char* name;
    const char* label;
    uint32_t start_hz;
    uint32_t stop_hz;
    uint32_t default_step_hz;
    uint16_t default_dwell_ms;
    SubGhzObsPreset default_preset;
} SubGhzObsBandSpec;

typedef struct {
    SubGhzObsBandId band;
    uint32_t start_hz;
    uint32_t stop_hz;
    uint32_t step_hz;
    uint16_t dwell_ms;
    uint8_t avg_samples;
    SubGhzObsPreset preset;
} SubGhzObsSweepConfig;

typedef struct {
    uint32_t seq;
    SubGhzObsBandId band;
    uint32_t freq_hz;
    uint32_t actual_hz;
    int32_t rssi_cdbm;
    int32_t rssi_min_cdbm;
    int32_t rssi_max_cdbm;
    uint8_t lqi;
    uint16_t dwell_ms;
    uint8_t samples;
    bool valid;
    uint32_t tick_ms;
} SubGhzObsBinSample;

typedef struct {
    uint32_t seq;
    SubGhzObsBandId band;
    uint32_t start_hz;
    uint32_t stop_hz;
    uint32_t step_hz;
    uint16_t bins_total;
    uint16_t valid_bins;
    uint16_t invalid_bins;
    uint32_t peak_freq_hz;
    int32_t peak_rssi_cdbm;
    int32_t noise_floor_cdbm;
    uint32_t elapsed_ms;
    bool canceled;
    bool rx_only;
} SubGhzObsSweepSummary;

typedef struct {
    bool open;
    SubGhzObsPreset preset;
    uint32_t seq_counter;
    uint32_t last_freq_hz;
    uint32_t total_samples;
    uint32_t invalid_samples;
} SubGhzObsSession;

typedef bool (*SubGhzObsCancelFn)(void* context);

/* Predefined passive observation band helpers. */
const SubGhzObsBandSpec* subghz_obs_band_spec(SubGhzObsBandId band);
bool subghz_obs_band_by_name(const char* name, SubGhzObsBandId* out_band);
bool subghz_obs_freq_in_band(SubGhzObsBandId band, uint32_t freq_hz);
bool subghz_obs_default_config(SubGhzObsBandId band, SubGhzObsSweepConfig* out_cfg);
SubGhzObsStatus
    subghz_obs_validate_config(const SubGhzObsSweepConfig* cfg, uint32_t* out_bin_count);

/* Strictly receive-only CC1101 session lifecycle and sampling. */
SubGhzObsStatus subghz_obs_open(SubGhzObsSession* session, SubGhzObsPreset preset);
void subghz_obs_close(SubGhzObsSession* session);

SubGhzObsStatus subghz_obs_sample_frequency(
    SubGhzObsSession* session,
    SubGhzObsBandId band,
    uint32_t freq_hz,
    uint16_t dwell_ms,
    uint8_t avg_samples,
    SubGhzObsBinSample* out_sample);

SubGhzObsStatus subghz_obs_run_sweep(
    SubGhzObsSession* session,
    const SubGhzObsSweepConfig* cfg,
    SubGhzObsBinSample* out_bins,
    size_t max_bins,
    SubGhzObsSweepSummary* out_summary,
    SubGhzObsCancelFn cancel_fn,
    void* cancel_ctx);

/* Structured FGSUBGHZ text and JSONL telemetry formatters (fixed-point, no %f). */
size_t subghz_obs_format_text_sample(char* out, size_t cap, const SubGhzObsBinSample* sample);
size_t subghz_obs_format_text_sweep(char* out, size_t cap, const SubGhzObsSweepSummary* summary);
size_t subghz_obs_format_jsonl_sample(char* out, size_t cap, const SubGhzObsBinSample* sample);
size_t subghz_obs_format_jsonl_sweep(char* out, size_t cap, const SubGhzObsSweepSummary* summary);

#ifdef __cplusplus
}
#endif
