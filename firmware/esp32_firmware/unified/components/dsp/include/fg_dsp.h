/*
 * FlipperGotchi Radio OS — R4 Shared DSP interface.
 * Pure C signal-processing primitives shared by sdr_rx, flipper_compat,
 * and radio_kernel (Hann window, radix-2 FFT 128..1024, PSD metrics,
 * IQ unpack/pack, clipping, and deterministic selftest).
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_DSP_H_
#define FG_UNIFIED_DSP_H_

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define FG_DSP_FFT_MIN_BINS 128U
#define FG_DSP_FFT_MAX_BINS 1024U

typedef struct {
    double power_mean;
    double i_mean;
    double q_mean;
    double i_var;
    double q_var;
    int16_t i_min;
    int16_t i_max;
    int16_t q_min;
    int16_t q_max;
    uint32_t clipped;
    float clipping_pct;
    uint32_t crc32;
} fg_dsp_iq_stats_t;

typedef struct {
    uint32_t peak_bin;
    float peak_power;
    float passband_mean;
    float stopband_mean;
    float noise_floor;
    float snr_contrast_db;
    int32_t freq_err_hz;
} fg_dsp_psd_metrics_t;

typedef struct {
    bool ok;
    uint32_t peak_bin;
    uint32_t expected_bin;
    int32_t freq_err_hz;
    float snr_contrast_db;
    bool hann_sym_ok;
    bool iq8_roundtrip_ok;
    bool clip_detect_ok;
} fg_dsp_selftest_t;

/* Unpack signed 10-bit I/Q from one ESP32-S3 raw dump word (I: 19:10, Q: 9:0). */
static inline int16_t fg_dsp_unpack_i(uint32_t word)
{
    return (int16_t)((int32_t)(word << 12) >> 22);
}

static inline int16_t fg_dsp_unpack_q(uint32_t word)
{
    return (int16_t)((int32_t)(word << 22) >> 22);
}

bool fg_dsp_valid_fft_bins(uint32_t n);
void fg_dsp_init_hann(float *win, uint32_t n);
bool fg_dsp_radix2_fft(float *re, float *im, uint32_t n);
uint8_t fg_dsp_power_to_code(float p);

/* Pack raw 32-bit dump words into ESP-SDR IQ8 wire format (Q negated on wire)
 * and update a running IEEE CRC32 (pass crc_in=0 for the first chunk). */
uint32_t fg_dsp_pack_iq8_chunk(const uint32_t *words, uint32_t count,
                               int8_t *out_iq8, uint32_t crc_in);

/* Pack raw 32-bit dump words into ESP-SDR IQ8 wire format (Q negated on wire). */
uint32_t fg_dsp_pack_iq8(const uint32_t *words, uint32_t count, int8_t *out_iq8);

/* Compute aggregate IQ statistics and CRC32 over raw 32-bit dump words. */
void fg_dsp_iq_stats(const uint32_t *words, uint32_t count, fg_dsp_iq_stats_t *out);

/* Compute peak bin, frequency offset, noise floor, and SNR contrast from fftshifted PSD. */
bool fg_dsp_analyze_psd(const float *psd_shifted, uint32_t n, uint32_t sample_rate_hz,
                        fg_dsp_psd_metrics_t *out);

/* Deterministic offline/on-device DSP correctness check. */
bool fg_dsp_selftest(fg_dsp_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_DSP_H_ */
