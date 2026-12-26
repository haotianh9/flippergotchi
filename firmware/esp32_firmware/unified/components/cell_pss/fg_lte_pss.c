/*
 * FlipperGotchi Radio OS — Clean-room 3GPP TS 36.211 §6.11.1.1 LTE PSS detector.
 *
 * Uses published Zadoff-Chu roots u = {25, 29, 34} for N_ID^(2) = {0, 1, 2},
 * 128-point IFFT at 1.92 MS/s via fg_dsp_radix2_fft() conjugate symmetry, and
 * normalized matched-filter correlation with PAPR/correlation thresholding.
 * Zero static working arrays: all buffers are caller-owned scratch.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "fg_lte_pss.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "esp_rom_crc.h"
#include "esp_timer.h"
#include "fg_dsp.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define PSS_MAX_SAMPLES 1280U
#define PSS_SCRATCH_ALIGN 4U

static const uint8_t k_pss_roots[3] = {25U, 29U, 34U};

/* Caller-owned scratch layout (zero static .bss). */
typedef struct {
    float ref_re[FG_LTE_PSS_FFT_LEN];
    float ref_im[FG_LTE_PSS_FFT_LEN];
    float work_re[FG_LTE_PSS_FFT_LEN];
    float work_im[FG_LTE_PSS_FFT_LEN];
    float energy_prefix[PSS_MAX_SAMPLES + 1U];
    float cap_re[PSS_MAX_SAMPLES];
    float cap_im[PSS_MAX_SAMPLES];
    uint32_t raw_words[PSS_MAX_SAMPLES];
} pss_scratch_layout_t;

size_t fg_lte_rx_scratch_bytes(void)
{
    return sizeof(pss_scratch_layout_t);
}

static bool pss_ifft128(float *re, float *im)
{
    for (uint32_t i = 0U; i < FG_LTE_PSS_FFT_LEN; i++) {
        im[i] = -im[i];
    }
    if (!fg_dsp_radix2_fft(re, im, FG_LTE_PSS_FFT_LEN)) {
        return false;
    }
    const float inv_n = 1.0f / (float)FG_LTE_PSS_FFT_LEN;
    for (uint32_t i = 0U; i < FG_LTE_PSS_FFT_LEN; i++) {
        re[i] *= inv_n;
        im[i] = -im[i] * inv_n;
    }
    return true;
}

bool fg_lte_pss_gen_symbol(uint8_t nid2, uint32_t cp_len, bool unit_energy,
                           float *out_re, float *out_im,
                           float *work_re, float *work_im)
{
    if (nid2 > 2U || cp_len >= FG_LTE_PSS_FFT_LEN ||
        out_re == NULL || out_im == NULL || work_re == NULL || work_im == NULL) {
        return false;
    }
    const float u = (float)k_pss_roots[nid2];
    memset(work_re, 0, FG_LTE_PSS_FFT_LEN * sizeof(float));
    memset(work_im, 0, FG_LTE_PSS_FFT_LEN * sizeof(float));

    /* 3GPP TS 36.211 §6.11.1.1 / §6.11.1.2: n=0..30 -> -31..-1, DC=0, n=31..61 -> +1..+31. */
    for (uint32_t n = 0U; n < 62U; n++) {
        float phase;
        if (n <= 30U) {
            phase = -((float)M_PI) * u * (float)(n * (n + 1U)) / 63.0f;
        } else {
            phase = -((float)M_PI) * u * (float)((n + 1U) * (n + 2U)) / 63.0f;
        }
        uint32_t bin = (n < 31U) ? (FG_LTE_PSS_FFT_LEN - 31U + n) : (n - 30U);
        work_re[bin] = cosf(phase);
        work_im[bin] = sinf(phase);
    }

    if (!pss_ifft128(work_re, work_im)) {
        return false;
    }

    if (unit_energy) {
        float energy = 0.0f;
        for (uint32_t i = 0U; i < FG_LTE_PSS_FFT_LEN; i++) {
            energy += work_re[i] * work_re[i] + work_im[i] * work_im[i];
        }
        float norm = sqrtf(energy);
        if (norm > 1e-12f) {
            float inv = 1.0f / norm;
            for (uint32_t i = 0U; i < FG_LTE_PSS_FFT_LEN; i++) {
                work_re[i] *= inv;
                work_im[i] *= inv;
            }
        }
    }

    if (cp_len > 0U) {
        uint32_t start = FG_LTE_PSS_FFT_LEN - cp_len;
        memcpy(out_re, &work_re[start], cp_len * sizeof(float));
        memcpy(out_im, &work_im[start], cp_len * sizeof(float));
    }
    memcpy(&out_re[cp_len], work_re, FG_LTE_PSS_FFT_LEN * sizeof(float));
    memcpy(&out_im[cp_len], work_im, FG_LTE_PSS_FFT_LEN * sizeof(float));
    return true;
}

static bool validate_scratch(const fg_phy_scratch_t *scratch)
{
    if (scratch == NULL || scratch->ptr == NULL) {
        return false;
    }
    if (scratch->len_bytes < sizeof(pss_scratch_layout_t)) {
        return false;
    }
    if (((uintptr_t)scratch->ptr & (PSS_SCRATCH_ALIGN - 1U)) != 0U) {
        return false;
    }
    return true;
}

fg_phy_status_t fg_lte_pss_detect(const float *sig_re, const float *sig_im, size_t n_sig,
                                  fg_phy_scratch_t *scratch, fg_lte_pss_result_t *out)
{
    if (sig_re == NULL || sig_im == NULL || out == NULL ||
        n_sig < FG_LTE_PSS_FFT_LEN || n_sig > PSS_MAX_SAMPLES) {
        return FG_PHY_ERR_ARG;
    }
    if (!validate_scratch(scratch)) {
        return FG_PHY_ERR_NOMEM;
    }
    memset(out, 0, sizeof(*out));
    pss_scratch_layout_t *ws = (pss_scratch_layout_t *)scratch->ptr;

    ws->energy_prefix[0] = 0.0f;
    for (size_t i = 0U; i < n_sig; i++) {
        ws->energy_prefix[i + 1U] = ws->energy_prefix[i] +
                                    (sig_re[i] * sig_re[i] + sig_im[i] * sig_im[i]);
    }

    const size_t num_lags = n_sig - FG_LTE_PSS_FFT_LEN + 1U;
    float best_global_pwr = -1.0f;

    for (uint8_t nid2 = 0U; nid2 < 3U; nid2++) {
        if (!fg_lte_pss_gen_symbol(nid2, 0U, true, ws->ref_re, ws->ref_im,
                                   ws->work_re, ws->work_im)) {
            return FG_PHY_ERR_ARG;
        }
        /* Conjugate reference once in place. */
        for (uint32_t k = 0U; k < FG_LTE_PSS_FFT_LEN; k++) {
            ws->ref_im[k] = -ws->ref_im[k];
        }

        float best_pwr = 0.0f;
        size_t best_lag = 0U;
        double sum_pwr = 0.0;

        for (size_t lag = 0U; lag < num_lags; lag++) {
            float acc_r = 0.0f;
            float acc_i = 0.0f;
            for (uint32_t k = 0U; k < FG_LTE_PSS_FFT_LEN; k++) {
                float sr = sig_re[lag + k];
                float si = sig_im[lag + k];
                float rr = ws->ref_re[k];
                float ri = ws->ref_im[k];
                acc_r += sr * rr - si * ri;
                acc_i += sr * ri + si * rr;
            }
            float win_e = ws->energy_prefix[lag + FG_LTE_PSS_FFT_LEN] - ws->energy_prefix[lag];
            if (win_e < 1e-30f) {
                win_e = 1e-30f;
            }
            float pwr = (acc_r * acc_r + acc_i * acc_i) / win_e;
            sum_pwr += (double)pwr;
            if (pwr > best_pwr) {
                best_pwr = pwr;
                best_lag = lag;
            }
        }

        if (best_pwr > best_global_pwr) {
            float mean_pwr = (float)(sum_pwr / (double)num_lags);
            if (mean_pwr < 1e-30f) {
                mean_pwr = 1e-30f;
            }
            float p_ref = (best_pwr > 1e-30f) ? best_pwr : 1e-30f;
            best_global_pwr = best_pwr;
            out->nid2 = nid2;
            out->root_u = k_pss_roots[nid2];
            out->peak_index = (uint32_t)best_lag;
            out->corr_mag = sqrtf(best_pwr);
            out->papr_db = 10.0f * log10f(p_ref / mean_pwr);
        }
    }

    out->detected = (out->papr_db >= FG_LTE_PSS_PAPR_THRESH_DB) &&
                    (out->corr_mag >= FG_LTE_PSS_MIN_CORR);
    return out->detected ? FG_PHY_OK : FG_PHY_ERR_NO_SYNC;
}

fg_phy_status_t fg_lte_rx_scan(const fg_phy_host_ops_t *host,
                               const fg_cell_scan_cfg_t *cfg,
                               fg_phy_scratch_t *scratch,
                               fg_cell_obs_t *out_cells,
                               size_t *out_count)
{
    if (host == NULL || cfg == NULL || out_cells == NULL || out_count == NULL ||
        host->acquire_rf == NULL || host->capture_iq == NULL || host->release_rf == NULL) {
        return FG_PHY_ERR_ARG;
    }
    *out_count = 0U;
    if (cfg->max_cells == 0U || cfg->sample_rate_hz == 0U) {
        return FG_PHY_ERR_ARG;
    }
    if (!validate_scratch(scratch)) {
        return FG_PHY_ERR_NOMEM;
    }

    pss_scratch_layout_t *ws = (pss_scratch_layout_t *)scratch->ptr;
    fg_phy_status_t st = host->acquire_rf(host->ctx, cfg->center_freq_khz,
                                          cfg->sample_rate_hz, cfg->gain_code);
    if (st != FG_PHY_OK) {
        return st;
    }

    size_t got = 0U;
    st = host->capture_iq(host->ctx, ws->raw_words, PSS_MAX_SAMPLES, &got);
    host->release_rf(host->ctx);
    if (st != FG_PHY_OK) {
        return st;
    }
    if (got < FG_LTE_PSS_FFT_LEN) {
        return FG_PHY_ERR_NO_SYNC;
    }

    for (size_t i = 0U; i < got; i++) {
        ws->cap_re[i] = (float)fg_dsp_unpack_i(ws->raw_words[i]);
        ws->cap_im[i] = (float)fg_dsp_unpack_q(ws->raw_words[i]);
    }

    fg_lte_pss_result_t res;
    st = fg_lte_pss_detect(ws->cap_re, ws->cap_im, got, scratch, &res);
    if (st == FG_PHY_OK && res.detected) {
        uint16_t pci = res.nid2;
        float report_snr_db = res.papr_db;
        /* Coherent SSS decoding requires symbol 5 (137 samples before PSS symbol 6). */
        if (res.peak_index >= FG_LTE_SSS_SYM_STRIDE) {
            uint32_t sss_idx = res.peak_index - FG_LTE_SSS_SYM_STRIDE;
            fg_lte_sss_result_t sss;
            if (fg_lte_sss_detect(&ws->cap_re[res.peak_index], &ws->cap_im[res.peak_index],
                                  &ws->cap_re[sss_idx], &ws->cap_im[sss_idx],
                                  res.nid2, scratch, &sss) == FG_PHY_OK && sss.detected) {
                pci = sss.pci;
                report_snr_db = 20.0f * log10f(sss.corr_mag > 1e-6f ? sss.corr_mag : 1e-6f) + 20.0f;
            }
        }
        fg_cell_obs_t *c = &out_cells[0];
        memset(c, 0, sizeof(*c));
        c->rat = 1U; /* LTE */
        c->center_freq_khz = cfg->center_freq_khz;
        c->pci = pci;
        c->snr_x10_db = (int16_t)lroundf(report_snr_db * 10.0f);
        c->bw_mhz = (uint16_t)(cfg->bw_khz / 1000U);
        c->calibration = 0U;
        c->valid = 1U;
        c->crc32 = esp_rom_crc32_le(0U, (const uint8_t *)ws->raw_words,
                                    (uint32_t)(got * sizeof(uint32_t)));
        *out_count = 1U;
    }
    return st;
}

/* Simple deterministic xorshift32 PRNG for reproducible noise negative control. */
static float prng_sym(uint32_t *state)
{
    uint32_t x = *state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *state = x;
    return ((float)(x & 0xffffU) / 32767.5f) - 1.0f;
}

bool fg_lte_pss_selftest(fg_lte_pss_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    out->scratch_bytes = fg_lte_rx_scratch_bytes();

    uint8_t *buf = (uint8_t *)malloc(out->scratch_bytes);
    if (buf == NULL) {
        return false;
    }
    fg_phy_scratch_t scratch = {
        .ptr = buf,
        .len_bytes = out->scratch_bytes,
        .align_bytes = PSS_SCRATCH_ALIGN,
    };
    pss_scratch_layout_t *ws = (pss_scratch_layout_t *)buf;

    const size_t n_sig = 512U;
    const size_t offset = 120U;
    const uint32_t expected_idx = (uint32_t)(offset + FG_LTE_PSS_CP_LEN);
    int64_t t0 = esp_timer_get_time();

    bool results[3] = {false, false, false};
    for (uint8_t nid2 = 0U; nid2 < 3U; nid2++) {
        memset(ws->cap_re, 0, n_sig * sizeof(float));
        memset(ws->cap_im, 0, n_sig * sizeof(float));
        if (!fg_lte_pss_gen_symbol(nid2, FG_LTE_PSS_CP_LEN, false,
                                   &ws->cap_re[offset], &ws->cap_im[offset],
                                   ws->work_re, ws->work_im)) {
            continue;
        }
        fg_lte_pss_result_t r;
        fg_phy_status_t st = fg_lte_pss_detect(ws->cap_re, ws->cap_im, n_sig, &scratch, &r);
        results[nid2] = (st == FG_PHY_OK) && r.detected &&
                        (r.nid2 == nid2) && (r.peak_index == expected_idx);
    }

    /* Noise-only negative control (must NOT trigger detection). */
    uint32_t seed = 0x13572468U;
    for (size_t i = 0U; i < n_sig; i++) {
        ws->cap_re[i] = prng_sym(&seed);
        ws->cap_im[i] = prng_sym(&seed);
    }
    fg_lte_pss_result_t nr;
    fg_phy_status_t nst = fg_lte_pss_detect(ws->cap_re, ws->cap_im, n_sig, &scratch, &nr);
    out->neg_rejected = (nst == FG_PHY_ERR_NO_SYNC) && (!nr.detected);

    out->elapsed_us = esp_timer_get_time() - t0;
    out->nid0 = results[0];
    out->nid1 = results[1];
    out->nid2 = results[2];
    out->ok = out->nid0 && out->nid1 && out->nid2 && out->neg_rejected;

    free(buf);
    return out->ok;
}

static uint32_t lte_pbch_k_bin(uint32_t k_idx)
{
    int32_t k = (k_idx < 36U) ? ((int32_t)k_idx - 36) : ((int32_t)k_idx - 35);
    return (k < 0) ? (uint32_t)((int32_t)FG_LTE_PSS_FFT_LEN + k) : (uint32_t)k;
}

bool fg_lte_pbch_extract_ofdm(const float *sig_re, const float *sig_im, size_t n_sig,
                              uint32_t pss_idx, uint16_t pci,
                              float out_syms_re[FG_LTE_PBCH_FRAME_SYMS],
                              float out_syms_im[FG_LTE_PBCH_FRAME_SYMS],
                              float *noise_var_out, fg_phy_scratch_t *scratch)
{
    /* Slot 1 sym 0 has CP=10; syms 1..3 have CP=9 (stride 137). */
    const uint32_t sym_off[4] = {
        pss_idx + FG_LTE_PSS_FFT_LEN + 10U,
        pss_idx + FG_LTE_PSS_FFT_LEN + 10U + FG_LTE_SSS_SYM_STRIDE,
        pss_idx + FG_LTE_PSS_FFT_LEN + 10U + 2U * FG_LTE_SSS_SYM_STRIDE,
        pss_idx + FG_LTE_PSS_FFT_LEN + 10U + 3U * FG_LTE_SSS_SYM_STRIDE,
    };
    if (sig_re == NULL || sig_im == NULL || out_syms_re == NULL || out_syms_im == NULL ||
        pci > 503U || !validate_scratch(scratch) ||
        (size_t)sym_off[3] + FG_LTE_PSS_FFT_LEN > n_sig) {
        return false;
    }

    pss_scratch_layout_t *ws = (pss_scratch_layout_t *)scratch->ptr;
    const uint8_t nid2 = (uint8_t)(pci % 3U);
    const float u = (float)k_pss_roots[nid2];

    /* FFT of received PSS useful symbol for 1-tap channel estimate H(k). */
    memcpy(ws->work_re, &sig_re[pss_idx], FG_LTE_PSS_FFT_LEN * sizeof(float));
    memcpy(ws->work_im, &sig_im[pss_idx], FG_LTE_PSS_FFT_LEN * sizeof(float));
    if (!fg_dsp_radix2_fft(ws->work_re, ws->work_im, FG_LTE_PSS_FFT_LEN)) {
        return false;
    }

    float h_re[72], h_im[72];
    float pss_h_re[62], pss_h_im[62];
    double h_pow_sum = 0.0;
    for (uint32_t n = 0U; n < 62U; n++) {
        float phase = (n <= 30U)
                          ? (-((float)M_PI) * u * (float)(n * (n + 1U)) / 63.0f)
                          : (-((float)M_PI) * u * (float)((n + 1U) * (n + 2U)) / 63.0f);
        float dr = cosf(phase);
        float di = -sinf(phase); /* conjugate */
        uint32_t bin = (n < 31U) ? (FG_LTE_PSS_FFT_LEN - 31U + n) : (n - 30U);
        float yr = ws->work_re[bin];
        float yi = ws->work_im[bin];
        pss_h_re[n] = yr * dr - yi * di;
        pss_h_im[n] = yr * di + yi * dr;
        h_pow_sum += (double)(pss_h_re[n] * pss_h_re[n] + pss_h_im[n] * pss_h_im[n]);
    }

    /* Map 62 PSS subcarriers onto center 72 REs; extrapolate 5 edge REs each side. */
    for (uint32_t k_idx = 0U; k_idx < 72U; k_idx++) {
        uint32_t src_n;
        if (k_idx < 5U) src_n = 0U;
        else if (k_idx >= 67U) src_n = 61U;
        else src_n = k_idx - 5U;
        h_re[k_idx] = pss_h_re[src_n];
        h_im[k_idx] = pss_h_im[src_n];
    }

    /* Estimate AWGN variance normalized to unit symbol power from PSS 2nd differences. */
    double diff_sum = 0.0;
    for (uint32_t n = 1U; n < 61U; n++) {
        float er = pss_h_re[n] - 0.5f * (pss_h_re[n - 1U] + pss_h_re[n + 1U]);
        float ei = pss_h_im[n] - 0.5f * (pss_h_im[n - 1U] + pss_h_im[n + 1U]);
        diff_sum += (double)(er * er + ei * ei);
    }
    float mean_h2 = (float)(h_pow_sum / 62.0);
    float nvar = (mean_h2 > 1e-12f)
                     ? (float)((diff_sum / (60.0 * 1.5)) / (double)mean_h2)
                     : 1.0f;
    if (nvar < 0.01f) nvar = 0.01f;
    if (noise_var_out != NULL) *noise_var_out = nvar;

    uint32_t out_pos = 0U;
    for (uint32_t s = 0U; s < 4U; s++) {
        memcpy(ws->work_re, &sig_re[sym_off[s]], FG_LTE_PSS_FFT_LEN * sizeof(float));
        memcpy(ws->work_im, &sig_im[sym_off[s]], FG_LTE_PSS_FFT_LEN * sizeof(float));
        if (!fg_dsp_radix2_fft(ws->work_re, ws->work_im, FG_LTE_PSS_FFT_LEN)) {
            return false;
        }
        for (uint32_t k_idx = 0U; k_idx < 72U; k_idx++) {
            /* Strip 4-port CRS-reserved REs in slot 1 symbols 0 and 1. */
            if (s < 2U && (k_idx % 3U) == (pci % 3U)) {
                continue;
            }
            if (out_pos >= FG_LTE_PBCH_FRAME_SYMS) {
                return false;
            }
            uint32_t bin = lte_pbch_k_bin(k_idx);
            float yr = ws->work_re[bin];
            float yi = ws->work_im[bin];
            float hr = h_re[k_idx];
            float hi = h_im[k_idx];
            float den = hr * hr + hi * hi;
            if (den < 1e-12f) den = 1e-12f;
            float inv = 1.0f / den;
            out_syms_re[out_pos] = (yr * hr + yi * hi) * inv;
            out_syms_im[out_pos] = (yi * hr - yr * hi) * inv;
            out_pos++;
        }
    }
    return (out_pos == FG_LTE_PBCH_FRAME_SYMS);
}

bool fg_lte_e2e_selftest(fg_lte_e2e_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    int64_t t0 = esp_timer_get_time();

    const uint16_t pci = 149U;
    const uint8_t nid1 = (uint8_t)(pci / 3U);
    const uint8_t nid2 = (uint8_t)(pci % 3U);
    const uint16_t sfn = 348U; /* msb8=87, tti_phase=0 */
    const uint16_t bw_x10 = 100U;
    const size_t n_sig = 1024U;
    const size_t sss_cp_off = 32U;
    const size_t pss_cp_off = sss_cp_off + FG_LTE_SSS_SYM_STRIDE;
    const size_t pss_u_off = pss_cp_off + FG_LTE_PSS_CP_LEN;

    const size_t det_bytes = fg_lte_rx_scratch_bytes();
    const size_t mib_bytes = fg_lte_mib_scratch_bytes();
    uint8_t *det_buf = (uint8_t *)malloc(det_bytes);
    float *tx_re = (float *)malloc(FG_LTE_PBCH_BURST_SYMS * sizeof(float));
    float *tx_im = (float *)malloc(FG_LTE_PBCH_BURST_SYMS * sizeof(float));
    float *eq_re = (float *)malloc(FG_LTE_PBCH_FRAME_SYMS * sizeof(float));
    float *eq_im = (float *)malloc(FG_LTE_PBCH_FRAME_SYMS * sizeof(float));
    if (!det_buf || !tx_re || !tx_im || !eq_re || !eq_im) {
        free(det_buf); free(tx_re); free(tx_im); free(eq_re); free(eq_im);
        return false;
    }

    fg_phy_scratch_t det_sc = {.ptr = det_buf, .len_bytes = det_bytes, .align_bytes = 4U};
    pss_scratch_layout_t *ws = (pss_scratch_layout_t *)det_buf;
    memset(ws->cap_re, 0, n_sig * sizeof(float));
    memset(ws->cap_im, 0, n_sig * sizeof(float));

    /* Synthesize SSS (sym 5, cp=9) + PSS (sym 6, cp=9, unscaled). */
    bool ok_syn = fg_lte_sss_gen_symbol(nid1, nid2, 0U, FG_LTE_PSS_CP_LEN,
                                        &ws->cap_re[sss_cp_off], &ws->cap_im[sss_cp_off],
                                        ws->work_re, ws->work_im) &&
                  fg_lte_pss_gen_symbol(nid2, FG_LTE_PSS_CP_LEN, false,
                                        &ws->cap_re[pss_cp_off], &ws->cap_im[pss_cp_off],
                                        ws->work_re, ws->work_im);

    uint8_t mib_bits[FG_LTE_MIB_BITS];
    ok_syn = ok_syn && fg_lte_mib_pack(bw_x10, 0U, 0U, (uint8_t)(sfn >> 2), 0U, mib_bits);
    if (ok_syn) {
        fg_lte_pbch_encode(mib_bits, 1U, pci, tx_re, tx_im);
        uint32_t in_pos = 0U;
        uint32_t cur_off = (uint32_t)(pss_u_off + FG_LTE_PSS_FFT_LEN);
        for (uint32_t s = 0U; s < 4U; s++) {
            uint32_t cp = (s == 0U) ? 10U : 9U;
            memset(ws->work_re, 0, FG_LTE_PSS_FFT_LEN * sizeof(float));
            memset(ws->work_im, 0, FG_LTE_PSS_FFT_LEN * sizeof(float));
            for (uint32_t k_idx = 0U; k_idx < 72U; k_idx++) {
                if (s < 2U && (k_idx % 3U) == (pci % 3U)) continue;
                uint32_t bin = lte_pbch_k_bin(k_idx);
                ws->work_re[bin] = tx_re[in_pos];
                ws->work_im[bin] = tx_im[in_pos];
                in_pos++;
            }
            if (!pss_ifft128(ws->work_re, ws->work_im)) { ok_syn = false; break; }
            memcpy(&ws->cap_re[cur_off], &ws->work_re[FG_LTE_PSS_FFT_LEN - cp], cp * sizeof(float));
            memcpy(&ws->cap_im[cur_off], &ws->work_im[FG_LTE_PSS_FFT_LEN - cp], cp * sizeof(float));
            memcpy(&ws->cap_re[cur_off + cp], ws->work_re, FG_LTE_PSS_FFT_LEN * sizeof(float));
            memcpy(&ws->cap_im[cur_off + cp], ws->work_im, FG_LTE_PSS_FFT_LEN * sizeof(float));
            cur_off += cp + FG_LTE_PSS_FFT_LEN;
        }
    }
    free(tx_re);
    free(tx_im);
    tx_re = NULL;
    tx_im = NULL;

    bool extracted = false;
    float nvar = 0.05f;
    if (ok_syn) {
        /* Apply flat phase rotation exp(j*0.7) + mild PRNG noise. */
        const float cr = cosf(0.7f), ci = sinf(0.7f);
        uint32_t rng = 0x13579bdfU;
        for (size_t i = 0U; i < n_sig; i++) {
            float xr = ws->cap_re[i], xi = ws->cap_im[i];
            ws->cap_re[i] = xr * cr - xi * ci + 0.005f * prng_sym(&rng);
            ws->cap_im[i] = xr * ci + xi * cr + 0.005f * prng_sym(&rng);
        }

        fg_lte_pss_result_t pr;
        if (fg_lte_pss_detect(ws->cap_re, ws->cap_im, n_sig, &det_sc, &pr) == FG_PHY_OK &&
            pr.detected && pr.nid2 == nid2) {
            out->pss_ok = true;
            if (pr.peak_index >= FG_LTE_SSS_SYM_STRIDE) {
                uint32_t s_idx = pr.peak_index - FG_LTE_SSS_SYM_STRIDE;
                fg_lte_sss_result_t sr;
                if (fg_lte_sss_detect(&ws->cap_re[pr.peak_index], &ws->cap_im[pr.peak_index],
                                      &ws->cap_re[s_idx], &ws->cap_im[s_idx],
                                      pr.nid2, &det_sc, &sr) == FG_PHY_OK &&
                    sr.detected && sr.pci == pci && sr.subframe == 0U) {
                    out->sss_ok = true;
                    out->pci = sr.pci;
                    extracted = fg_lte_pbch_extract_ofdm(ws->cap_re, ws->cap_im, n_sig,
                                                         pr.peak_index, sr.pci,
                                                         eq_re, eq_im, &nvar, &det_sc);
                }
            }
        }
    }

    /* Negative control: pure noise must not pass PSS+MIB detection. */
    uint32_t nseed = 0xdeadbeefU;
    for (size_t i = 0U; i < n_sig; i++) {
        ws->cap_re[i] = prng_sym(&nseed);
        ws->cap_im[i] = prng_sym(&nseed);
    }
    fg_lte_pss_result_t npr;
    out->neg_ok = (fg_lte_pss_detect(ws->cap_re, ws->cap_im, n_sig, &det_sc, &npr) == FG_PHY_ERR_NO_SYNC) &&
                  !npr.detected;

    /* Free rx_scratch BEFORE allocating mib_scratch to cut peak internal RAM. */
    free(det_buf);
    det_buf = NULL;

    if (extracted) {
        uint8_t *mib_buf = (uint8_t *)malloc(mib_bytes);
        if (mib_buf != NULL) {
            fg_phy_scratch_t mib_sc = {.ptr = mib_buf, .len_bytes = mib_bytes, .align_bytes = 4U};
            fg_lte_mib_result_t mr;
            if (fg_lte_pbch_decode(eq_re, eq_im, FG_LTE_PBCH_FRAME_SYMS,
                                   out->pci, nvar, -1, &mib_sc, &mr) &&
                mr.decoded && mr.sfn == sfn && mr.dl_bw_x10_mhz == bw_x10) {
                out->mib_ok = true;
                out->sfn = mr.sfn;
                out->dl_bw_x10_mhz = mr.dl_bw_x10_mhz;
            }
            free(mib_buf);
        }
    }

    out->ok = out->pss_ok && out->sss_ok && out->mib_ok && out->neg_ok;
    out->elapsed_us = esp_timer_get_time() - t0;

    free(eq_re);
    free(eq_im);
    return out->ok;
}
