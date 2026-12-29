#include "subghz_obs.h"

#if defined(FLIPPERGOTCHI_ENABLE_SUBGHZ_OBS) && FLIPPERGOTCHI_ENABLE_SUBGHZ_OBS

#include <furi.h>
#include <furi_hal_subghz.h>
#include <lib/subghz/devices/cc1101_configs.h>

#include <math.h>
#include <stdio.h>
#include <string.h>

/*
 * Strictly passive RX-only CC1101 observation implementation for Flipper Zero
 * SDK 1.4.3 / API 87.1. Always restores radio hardware via idle + sleep on
 * close, completion, cancellation, or error.
 */

static const SubGhzObsBandSpec kSubGhzObsBands[SubGhzObsBandCount] = {
    [SubGhzObsBandRadiosonde400] =
        {
            .id = SubGhzObsBandRadiosonde400,
            .name = "radiosonde_400",
            .label = "400-406 MHz Radiosonde",
            .start_hz = 400000000U,
            .stop_hz = 406000000U,
            .default_step_hz = 25000U,
            .default_dwell_ms = 10U,
            .default_preset = SubGhzObsPreset2FskDev238,
        },
    [SubGhzObsBandIsm433] =
        {
            .id = SubGhzObsBandIsm433,
            .name = "ism_433",
            .label = "433.05-434.79 MHz ISM",
            .start_hz = 433050000U,
            .stop_hz = 434790000U,
            .default_step_hz = 25000U,
            .default_dwell_ms = 10U,
            .default_preset = SubGhzObsPresetOok650,
        },
    [SubGhzObsBandAmateurSat435] =
        {
            .id = SubGhzObsBandAmateurSat435,
            .name = "amateur_sat_435",
            .label = "435-438 MHz Amateur Sat",
            .start_hz = 435000000U,
            .stop_hz = 438000000U,
            .default_step_hz = 25000U,
            .default_dwell_ms = 10U,
            .default_preset = SubGhzObsPreset2FskDev238,
        },
    [SubGhzObsBandIsm868Eu] =
        {
            .id = SubGhzObsBandIsm868Eu,
            .name = "ism_868_eu",
            .label = "868.0-868.6 MHz EU ISM",
            .start_hz = 868000000U,
            .stop_hz = 868600000U,
            .default_step_hz = 25000U,
            .default_dwell_ms = 10U,
            .default_preset = SubGhzObsPresetOok650,
        },
};

static const uint8_t* subghz_obs_preset_regs(SubGhzObsPreset preset) {
    switch(preset) {
    case SubGhzObsPresetOok270:
        return subghz_device_cc1101_preset_ook_270khz_async_regs;
    case SubGhzObsPresetOok650:
        return subghz_device_cc1101_preset_ook_650khz_async_regs;
    case SubGhzObsPreset2FskDev238:
        return subghz_device_cc1101_preset_2fsk_dev2_38khz_async_regs;
    case SubGhzObsPreset2FskDev476:
        return subghz_device_cc1101_preset_2fsk_dev47_6khz_async_regs;
    case SubGhzObsPresetGfsk999:
        return subghz_device_cc1101_preset_gfsk_9_99kb_async_regs;
    case SubGhzObsPresetMsk9997:
        return subghz_device_cc1101_preset_msk_99_97kb_async_regs;
    case SubGhzObsPresetCount:
    default:
        return NULL;
    }
}

static void subghz_obs_hardware_restore_sleep(void) {
    furi_hal_subghz_idle();
    furi_hal_subghz_sleep();
}

static bool subghz_obs_rssi_to_cdbm(float rssi_dbm, int32_t* out_cdbm) {
    if(!out_cdbm) return false;
    if(!isfinite(rssi_dbm)) return false;
    float scaled = rssi_dbm * 100.0f;
    if(scaled < (float)SUBGHZ_OBS_RSSI_MIN_CDBM || scaled > (float)SUBGHZ_OBS_RSSI_MAX_CDBM) {
        return false;
    }
    int32_t rounded = (scaled >= 0.0f) ? (int32_t)(scaled + 0.5f) : (int32_t)(scaled - 0.5f);
    *out_cdbm = rounded;
    return true;
}

static void subghz_obs_format_cdbm(int32_t cdbm, char* out, size_t cap) {
    const char* sign = (cdbm < 0) ? "-" : "";
    uint32_t mag = (cdbm < 0) ? (uint32_t)(-cdbm) : (uint32_t)cdbm;
    uint32_t whole = mag / 100U;
    uint32_t frac = mag % 100U;
    (void)snprintf(out, cap, "%s%lu.%02lu", sign, (unsigned long)whole, (unsigned long)frac);
}

static int32_t subghz_obs_compute_median_cdbm(const int32_t* values, size_t count) {
    if(!values || count == 0U) return SUBGHZ_OBS_RSSI_MIN_CDBM;
    int32_t sorted[SUBGHZ_OBS_MAX_BINS_PER_SWEEP];
    if(count > SUBGHZ_OBS_MAX_BINS_PER_SWEEP) {
        count = SUBGHZ_OBS_MAX_BINS_PER_SWEEP;
    }
    for(size_t i = 0; i < count; i++) {
        int32_t v = values[i];
        size_t j = i;
        while(j > 0U && sorted[j - 1U] > v) {
            sorted[j] = sorted[j - 1U];
            j--;
        }
        sorted[j] = v;
    }
    if((count & 1U) != 0U) {
        return sorted[count / 2U];
    }
    int32_t a = sorted[(count / 2U) - 1U];
    int32_t b = sorted[count / 2U];
    return (a + b) / 2;
}

const SubGhzObsBandSpec* subghz_obs_band_spec(SubGhzObsBandId band) {
    if((uint32_t)band >= (uint32_t)SubGhzObsBandCount) {
        return NULL;
    }
    return &kSubGhzObsBands[band];
}

bool subghz_obs_band_by_name(const char* name, SubGhzObsBandId* out_band) {
    if(!name || !out_band) return false;
    for(uint32_t i = 0; i < (uint32_t)SubGhzObsBandCount; i++) {
        if(strcmp(name, kSubGhzObsBands[i].name) == 0) {
            *out_band = (SubGhzObsBandId)i;
            return true;
        }
    }
    return false;
}

bool subghz_obs_freq_in_band(SubGhzObsBandId band, uint32_t freq_hz) {
    const SubGhzObsBandSpec* spec = subghz_obs_band_spec(band);
    if(!spec) return false;
    return (freq_hz >= spec->start_hz) && (freq_hz <= spec->stop_hz);
}

bool subghz_obs_default_config(SubGhzObsBandId band, SubGhzObsSweepConfig* out_cfg) {
    const SubGhzObsBandSpec* spec = subghz_obs_band_spec(band);
    if(!spec || !out_cfg) return false;
    out_cfg->band = spec->id;
    out_cfg->start_hz = spec->start_hz;
    out_cfg->stop_hz = spec->stop_hz;
    out_cfg->step_hz = spec->default_step_hz;
    out_cfg->dwell_ms = spec->default_dwell_ms;
    out_cfg->avg_samples = 4U;
    out_cfg->preset = spec->default_preset;
    return true;
}

SubGhzObsStatus
    subghz_obs_validate_config(const SubGhzObsSweepConfig* cfg, uint32_t* out_bin_count) {
    if(!cfg) return SubGhzObsStatusInvalidArg;
    const SubGhzObsBandSpec* spec = subghz_obs_band_spec(cfg->band);
    if(!spec) return SubGhzObsStatusInvalidArg;
    if(!subghz_obs_preset_regs(cfg->preset)) return SubGhzObsStatusInvalidArg;
    if(cfg->start_hz > cfg->stop_hz) return SubGhzObsStatusInvalidArg;
    if(!subghz_obs_freq_in_band(cfg->band, cfg->start_hz) ||
       !subghz_obs_freq_in_band(cfg->band, cfg->stop_hz)) {
        return SubGhzObsStatusOutOfBand;
    }
    if(cfg->step_hz < SUBGHZ_OBS_MIN_STEP_HZ || cfg->step_hz > SUBGHZ_OBS_MAX_STEP_HZ) {
        return SubGhzObsStatusInvalidArg;
    }
    if(cfg->dwell_ms < SUBGHZ_OBS_MIN_DWELL_MS || cfg->dwell_ms > SUBGHZ_OBS_MAX_DWELL_MS) {
        return SubGhzObsStatusInvalidArg;
    }
    if(cfg->avg_samples < SUBGHZ_OBS_MIN_AVG_SAMPLES ||
       cfg->avg_samples > SUBGHZ_OBS_MAX_AVG_SAMPLES) {
        return SubGhzObsStatusInvalidArg;
    }
    uint32_t span_hz = cfg->stop_hz - cfg->start_hz;
    uint32_t bins = (span_hz / cfg->step_hz) + 1U;
    if(bins == 0U || bins > SUBGHZ_OBS_MAX_BINS_PER_SWEEP) {
        return SubGhzObsStatusBufferTooSmall;
    }
    if(out_bin_count) {
        *out_bin_count = bins;
    }
    return SubGhzObsStatusOk;
}

SubGhzObsStatus subghz_obs_open(SubGhzObsSession* session, SubGhzObsPreset preset) {
    if(!session) return SubGhzObsStatusInvalidArg;
    const uint8_t* regs = subghz_obs_preset_regs(preset);
    if(!regs) return SubGhzObsStatusInvalidArg;

    memset(session, 0, sizeof(*session));
    furi_hal_subghz_reset();
    furi_hal_subghz_idle();
    furi_hal_subghz_load_custom_preset(regs);
    furi_hal_subghz_flush_rx();
    furi_hal_subghz_idle();

    session->open = true;
    session->preset = preset;
    return SubGhzObsStatusOk;
}

void subghz_obs_close(SubGhzObsSession* session) {
    subghz_obs_hardware_restore_sleep();
    if(session) {
        session->open = false;
        session->last_freq_hz = 0U;
    }
}

SubGhzObsStatus subghz_obs_sample_frequency(
    SubGhzObsSession* session,
    SubGhzObsBandId band,
    uint32_t freq_hz,
    uint16_t dwell_ms,
    uint8_t avg_samples,
    SubGhzObsBinSample* out_sample) {
    if(!session || !out_sample) return SubGhzObsStatusInvalidArg;
    if(!session->open) return SubGhzObsStatusNotOpen;
    if(!subghz_obs_freq_in_band(band, freq_hz)) return SubGhzObsStatusOutOfBand;
    if(dwell_ms < SUBGHZ_OBS_MIN_DWELL_MS || dwell_ms > SUBGHZ_OBS_MAX_DWELL_MS) {
        return SubGhzObsStatusInvalidArg;
    }
    if(avg_samples < SUBGHZ_OBS_MIN_AVG_SAMPLES || avg_samples > SUBGHZ_OBS_MAX_AVG_SAMPLES) {
        return SubGhzObsStatusInvalidArg;
    }

    memset(out_sample, 0, sizeof(*out_sample));
    out_sample->seq = ++session->seq_counter;
    out_sample->band = band;
    out_sample->freq_hz = freq_hz;
    out_sample->dwell_ms = dwell_ms;

    if(!furi_hal_subghz_is_frequency_valid(freq_hz)) {
        furi_hal_subghz_idle();
        session->invalid_samples++;
        out_sample->valid = false;
        out_sample->tick_ms = furi_get_tick();
        return SubGhzObsStatusHardwareRejectedFreq;
    }

    furi_hal_subghz_idle();
    uint32_t actual_hz = furi_hal_subghz_set_frequency_and_path(freq_hz);
    session->last_freq_hz = actual_hz;
    out_sample->actual_hz = actual_hz;

    furi_hal_subghz_flush_rx();
    furi_hal_subghz_rx();
    furi_delay_us(SUBGHZ_OBS_SETTLE_US);

    uint32_t step_delay_ms = (uint32_t)dwell_ms / (uint32_t)avg_samples;
    if(step_delay_ms == 0U) {
        step_delay_ms = 1U;
    }

    int64_t sum_cdbm = 0;
    int32_t min_cdbm = SUBGHZ_OBS_RSSI_MAX_CDBM;
    int32_t max_cdbm = SUBGHZ_OBS_RSSI_MIN_CDBM;
    uint8_t valid_count = 0U;
    uint32_t lqi_sum = 0U;

    for(uint8_t i = 0U; i < avg_samples; i++) {
        furi_delay_ms(step_delay_ms);
        float raw_rssi = furi_hal_subghz_get_rssi();
        int32_t cdbm = 0;
        if(subghz_obs_rssi_to_cdbm(raw_rssi, &cdbm)) {
            sum_cdbm += (int64_t)cdbm;
            if(cdbm < min_cdbm) min_cdbm = cdbm;
            if(cdbm > max_cdbm) max_cdbm = cdbm;
            lqi_sum += (uint32_t)furi_hal_subghz_get_lqi();
            valid_count++;
        }
    }

    furi_hal_subghz_idle();
    out_sample->tick_ms = furi_get_tick();
    out_sample->samples = valid_count;
    session->total_samples++;

    if(valid_count == 0U) {
        session->invalid_samples++;
        out_sample->valid = false;
        out_sample->rssi_cdbm = SUBGHZ_OBS_RSSI_MIN_CDBM;
        out_sample->rssi_min_cdbm = SUBGHZ_OBS_RSSI_MIN_CDBM;
        out_sample->rssi_max_cdbm = SUBGHZ_OBS_RSSI_MIN_CDBM;
        out_sample->lqi = 0U;
        return SubGhzObsStatusInvalidSample;
    }

    out_sample->valid = true;
    out_sample->rssi_cdbm = (int32_t)(sum_cdbm / (int64_t)valid_count);
    out_sample->rssi_min_cdbm = min_cdbm;
    out_sample->rssi_max_cdbm = max_cdbm;
    out_sample->lqi = (uint8_t)(lqi_sum / (uint32_t)valid_count);
    return SubGhzObsStatusOk;
}

SubGhzObsStatus subghz_obs_run_sweep(
    SubGhzObsSession* session,
    const SubGhzObsSweepConfig* cfg,
    SubGhzObsBinSample* out_bins,
    size_t max_bins,
    SubGhzObsSweepSummary* out_summary,
    SubGhzObsCancelFn cancel_fn,
    void* cancel_ctx) {
    if(!session || !cfg || !out_bins || !out_summary) {
        if(session) {
            subghz_obs_close(session);
        } else {
            subghz_obs_hardware_restore_sleep();
        }
        return SubGhzObsStatusInvalidArg;
    }

    uint32_t bin_count = 0U;
    SubGhzObsStatus vstatus = subghz_obs_validate_config(cfg, &bin_count);
    if(vstatus != SubGhzObsStatusOk) {
        subghz_obs_close(session);
        return vstatus;
    }
    if(max_bins < (size_t)bin_count) {
        subghz_obs_close(session);
        return SubGhzObsStatusBufferTooSmall;
    }

    bool opened_here = false;
    if(!session->open) {
        SubGhzObsStatus ostatus = subghz_obs_open(session, cfg->preset);
        if(ostatus != SubGhzObsStatusOk) {
            subghz_obs_close(session);
            return ostatus;
        }
        opened_here = true;
    } else if(session->preset != cfg->preset) {
        const uint8_t* regs = subghz_obs_preset_regs(cfg->preset);
        if(!regs) {
            subghz_obs_close(session);
            return SubGhzObsStatusInvalidArg;
        }
        furi_hal_subghz_idle();
        furi_hal_subghz_load_custom_preset(regs);
        furi_hal_subghz_flush_rx();
        session->preset = cfg->preset;
    }

    memset(out_summary, 0, sizeof(*out_summary));
    out_summary->seq = ++session->seq_counter;
    out_summary->band = cfg->band;
    out_summary->start_hz = cfg->start_hz;
    out_summary->stop_hz = cfg->stop_hz;
    out_summary->step_hz = cfg->step_hz;
    out_summary->rx_only = true;
    out_summary->peak_rssi_cdbm = SUBGHZ_OBS_RSSI_MIN_CDBM;
    out_summary->noise_floor_cdbm = SUBGHZ_OBS_RSSI_MIN_CDBM;

    int32_t valid_rssi[SUBGHZ_OBS_MAX_BINS_PER_SWEEP];
    size_t valid_rssi_count = 0U;
    uint32_t start_tick = furi_get_tick();
    SubGhzObsStatus final_status = SubGhzObsStatusOk;

    for(uint32_t idx = 0U; idx < bin_count; idx++) {
        if(cancel_fn && cancel_fn(cancel_ctx)) {
            out_summary->canceled = true;
            final_status = SubGhzObsStatusCanceled;
            break;
        }

        uint32_t freq_hz = cfg->start_hz + (idx * cfg->step_hz);
        if(freq_hz > cfg->stop_hz) {
            freq_hz = cfg->stop_hz;
        }

        SubGhzObsStatus sstatus = subghz_obs_sample_frequency(
            session, cfg->band, freq_hz, cfg->dwell_ms, cfg->avg_samples, &out_bins[idx]);
        out_summary->bins_total++;

        if(sstatus == SubGhzObsStatusOk && out_bins[idx].valid) {
            out_summary->valid_bins++;
            if(valid_rssi_count < SUBGHZ_OBS_MAX_BINS_PER_SWEEP) {
                valid_rssi[valid_rssi_count++] = out_bins[idx].rssi_cdbm;
            }
            if(out_summary->valid_bins == 1U ||
               out_bins[idx].rssi_cdbm > out_summary->peak_rssi_cdbm) {
                out_summary->peak_rssi_cdbm = out_bins[idx].rssi_cdbm;
                out_summary->peak_freq_hz =
                    (out_bins[idx].actual_hz != 0U) ? out_bins[idx].actual_hz : freq_hz;
            }
        } else {
            out_summary->invalid_bins++;
        }
    }

    if(valid_rssi_count > 0U) {
        out_summary->noise_floor_cdbm =
            subghz_obs_compute_median_cdbm(valid_rssi, valid_rssi_count);
    }

    uint32_t end_tick = furi_get_tick();
    out_summary->elapsed_ms = end_tick - start_tick;

    /* Always restore radio to idle + sleep on sweep exit/cancel/error. */
    if(opened_here || final_status != SubGhzObsStatusOk) {
        subghz_obs_close(session);
    } else {
        subghz_obs_hardware_restore_sleep();
        session->open = false;
        session->last_freq_hz = 0U;
    }

    return final_status;
}

size_t subghz_obs_format_text_sample(char* out, size_t cap, const SubGhzObsBinSample* sample) {
    if(!out || cap == 0U || !sample) return 0U;
    const SubGhzObsBandSpec* spec = subghz_obs_band_spec(sample->band);
    const char* band_name = spec ? spec->name : "unknown";
    int n = snprintf(
        out,
        cap,
        "FGSUBGHZ SAMPLE SEQ:%lu BAND:%s FREQ:%lu ACTUAL:%lu RSSI_CDBM:%ld "
        "MIN_CDBM:%ld MAX_CDBM:%ld LQI:%u DWELL_MS:%u N:%u VALID:%u TICK:%lu RX_ONLY:1\n",
        (unsigned long)sample->seq,
        band_name,
        (unsigned long)sample->freq_hz,
        (unsigned long)sample->actual_hz,
        (long)sample->rssi_cdbm,
        (long)sample->rssi_min_cdbm,
        (long)sample->rssi_max_cdbm,
        (unsigned int)sample->lqi,
        (unsigned int)sample->dwell_ms,
        (unsigned int)sample->samples,
        sample->valid ? 1U : 0U,
        (unsigned long)sample->tick_ms);
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0U;
}

size_t subghz_obs_format_text_sweep(char* out, size_t cap, const SubGhzObsSweepSummary* summary) {
    if(!out || cap == 0U || !summary) return 0U;
    const SubGhzObsBandSpec* spec = subghz_obs_band_spec(summary->band);
    const char* band_name = spec ? spec->name : "unknown";
    int n = snprintf(
        out,
        cap,
        "FGSUBGHZ SWEEP SEQ:%lu BAND:%s START:%lu STOP:%lu STEP:%lu BINS:%u "
        "VALID_BINS:%u INVALID_BINS:%u PEAK_HZ:%lu PEAK_CDBM:%ld FLOOR_CDBM:%ld "
        "ELAPSED_MS:%lu CANCELED:%u RX_ONLY:1\n",
        (unsigned long)summary->seq,
        band_name,
        (unsigned long)summary->start_hz,
        (unsigned long)summary->stop_hz,
        (unsigned long)summary->step_hz,
        (unsigned int)summary->bins_total,
        (unsigned int)summary->valid_bins,
        (unsigned int)summary->invalid_bins,
        (unsigned long)summary->peak_freq_hz,
        (long)summary->peak_rssi_cdbm,
        (long)summary->noise_floor_cdbm,
        (unsigned long)summary->elapsed_ms,
        summary->canceled ? 1U : 0U);
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0U;
}

size_t subghz_obs_format_jsonl_sample(char* out, size_t cap, const SubGhzObsBinSample* sample) {
    if(!out || cap == 0U || !sample) return 0U;
    const SubGhzObsBandSpec* spec = subghz_obs_band_spec(sample->band);
    const char* band_name = spec ? spec->name : "unknown";
    char rssi_str[16];
    char min_str[16];
    char max_str[16];
    subghz_obs_format_cdbm(sample->rssi_cdbm, rssi_str, sizeof(rssi_str));
    subghz_obs_format_cdbm(sample->rssi_min_cdbm, min_str, sizeof(min_str));
    subghz_obs_format_cdbm(sample->rssi_max_cdbm, max_str, sizeof(max_str));
    int n = snprintf(
        out,
        cap,
        "{\"type\":\"fgsubghz_sample\",\"rx_only\":true,\"seq\":%lu,\"band\":\"%s\","
        "\"freq_hz\":%lu,\"actual_hz\":%lu,\"rssi_dbm\":%s,\"rssi_min_dbm\":%s,"
        "\"rssi_max_dbm\":%s,\"lqi\":%u,\"dwell_ms\":%u,\"samples\":%u,\"valid\":%s,"
        "\"tick_ms\":%lu}\n",
        (unsigned long)sample->seq,
        band_name,
        (unsigned long)sample->freq_hz,
        (unsigned long)sample->actual_hz,
        rssi_str,
        min_str,
        max_str,
        (unsigned int)sample->lqi,
        (unsigned int)sample->dwell_ms,
        (unsigned int)sample->samples,
        sample->valid ? "true" : "false",
        (unsigned long)sample->tick_ms);
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0U;
}

size_t subghz_obs_format_jsonl_sweep(char* out, size_t cap, const SubGhzObsSweepSummary* summary) {
    if(!out || cap == 0U || !summary) return 0U;
    const SubGhzObsBandSpec* spec = subghz_obs_band_spec(summary->band);
    const char* band_name = spec ? spec->name : "unknown";
    char peak_str[16];
    char floor_str[16];
    subghz_obs_format_cdbm(summary->peak_rssi_cdbm, peak_str, sizeof(peak_str));
    subghz_obs_format_cdbm(summary->noise_floor_cdbm, floor_str, sizeof(floor_str));
    int n = snprintf(
        out,
        cap,
        "{\"type\":\"fgsubghz_sweep\",\"rx_only\":true,\"seq\":%lu,\"band\":\"%s\","
        "\"start_hz\":%lu,\"stop_hz\":%lu,\"step_hz\":%lu,\"bins\":%u,\"valid_bins\":%u,"
        "\"invalid_bins\":%u,\"peak_freq_hz\":%lu,\"peak_rssi_dbm\":%s,"
        "\"noise_floor_dbm\":%s,\"elapsed_ms\":%lu,\"canceled\":%s}\n",
        (unsigned long)summary->seq,
        band_name,
        (unsigned long)summary->start_hz,
        (unsigned long)summary->stop_hz,
        (unsigned long)summary->step_hz,
        (unsigned int)summary->bins_total,
        (unsigned int)summary->valid_bins,
        (unsigned int)summary->invalid_bins,
        (unsigned long)summary->peak_freq_hz,
        peak_str,
        floor_str,
        (unsigned long)summary->elapsed_ms,
        summary->canceled ? "true" : "false");
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0U;
}

#else

/* Compiled out unless FLIPPERGOTCHI_ENABLE_SUBGHZ_OBS=1 so public_release FAP
 * SHF_ALLOC and admission remain unchanged until live Sub-GHz verification. */
typedef int subghz_obs_disabled_unit_t;

#endif
