/*
 * FlipperGotchi Radio OS — Clean-room 3GPP TS 36.211 §6.11.2 LTE SSS detector.
 *
 * Implements length-31 m-sequences (s_tilde, c_tilde, z_tilde), coherent
 * channel estimation from the 62 PSS subcarriers, full 504-PCI search over
 * N_ID^(1) in 0..167 and subframe {0, 5}, and deterministic selftest.
 * Zero static working arrays: all buffers reside in caller-owned scratch.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "fg_lte_pss.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "esp_timer.h"
#include "fg_dsp.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

static const uint8_t k_sss_roots[3] = {25U, 29U, 34U};

/* Build bipolar +/-1 length-31 m-sequences on caller stack (tiny, 31 bytes each). */
static void lte_sss_build_mseq(int8_t s_tilde[31], int8_t c_tilde[31], int8_t z_tilde[31])
{
    uint8_t xs[31], xc[31], xz[31];
    memset(xs, 0, sizeof(xs));
    memset(xc, 0, sizeof(xc));
    memset(xz, 0, sizeof(xz));
    xs[4] = 1U;
    xc[4] = 1U;
    xz[4] = 1U;
    for (int i = 0; i < 26; i++) {
        xs[i + 5] = (uint8_t)((xs[i + 2] + xs[i]) & 1U);
        xc[i + 5] = (uint8_t)((xc[i + 3] + xc[i]) & 1U);
        xz[i + 5] = (uint8_t)((xz[i + 4] + xz[i + 2] + xz[i + 1] + xz[i]) & 1U);
    }
    for (int i = 0; i < 31; i++) {
        s_tilde[i] = (int8_t)(1 - 2 * (int)xs[i]);
        c_tilde[i] = (int8_t)(1 - 2 * (int)xc[i]);
        z_tilde[i] = (int8_t)(1 - 2 * (int)xz[i]);
    }
}

static void lte_sss_m0_m1(uint8_t nid1, int *m0_out, int *m1_out)
{
    int q_prime = (int)nid1 / 30;
    int q = ((int)nid1 + q_prime * (q_prime + 1) / 2) / 30;
    int m_prime = (int)nid1 + q * (q + 1) / 2;
    int m0 = m_prime % 31;
    int m1 = (m0 + (m_prime / 31) + 1) % 31;
    *m0_out = m0;
    *m1_out = m1;
}

static void lte_sss_freq_seq(uint8_t nid1, uint8_t nid2, uint8_t subframe,
                             const int8_t s_tilde[31], const int8_t c_tilde[31],
                             const int8_t z_tilde[31], int8_t d[62])
{
    int m0 = 0, m1 = 0;
    lte_sss_m0_m1(nid1, &m0, &m1);
    for (int n = 0; n < 31; n++) {
        int8_t s0 = s_tilde[(n + m0) % 31];
        int8_t s1 = s_tilde[(n + m1) % 31];
        int8_t c0 = c_tilde[(n + (int)nid2) % 31];
        int8_t c1 = c_tilde[(n + (int)nid2 + 3) % 31];
        if (subframe == 0U) {
            int8_t z1_m0 = z_tilde[(n + (m0 & 7)) % 31];
            d[2 * n]     = (int8_t)(s0 * c0);
            d[2 * n + 1] = (int8_t)(s1 * c1 * z1_m0);
        } else {
            int8_t z1_m1 = z_tilde[(n + (m1 & 7)) % 31];
            d[2 * n]     = (int8_t)(s1 * c0);
            d[2 * n + 1] = (int8_t)(s0 * c1 * z1_m1);
        }
    }
}

static bool sss_ifft128(float *re, float *im)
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

bool fg_lte_sss_gen_symbol(uint8_t nid1, uint8_t nid2, uint8_t subframe,
                           uint32_t cp_len, float *out_re, float *out_im,
                           float *work_re, float *work_im)
{
    if (nid1 >= FG_LTE_SSS_NID1_MAX || nid2 > 2U || (subframe != 0U && subframe != 5U) ||
        cp_len >= FG_LTE_PSS_FFT_LEN || out_re == NULL || out_im == NULL ||
        work_re == NULL || work_im == NULL) {
        return false;
    }
    int8_t s_tilde[31], c_tilde[31], z_tilde[31], d[62];
    lte_sss_build_mseq(s_tilde, c_tilde, z_tilde);
    lte_sss_freq_seq(nid1, nid2, subframe, s_tilde, c_tilde, z_tilde, d);

    memset(work_re, 0, FG_LTE_PSS_FFT_LEN * sizeof(float));
    memset(work_im, 0, FG_LTE_PSS_FFT_LEN * sizeof(float));
    for (uint32_t n = 0U; n < 62U; n++) {
        uint32_t bin = (n < 31U) ? (FG_LTE_PSS_FFT_LEN - 31U + n) : (n - 30U);
        work_re[bin] = (float)d[n];
        work_im[bin] = 0.0f;
    }
    if (!sss_ifft128(work_re, work_im)) {
        return false;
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

fg_phy_status_t fg_lte_sss_detect(const float *pss_re, const float *pss_im,
                                  const float *sss_re, const float *sss_im,
                                  uint8_t nid2, fg_phy_scratch_t *scratch,
                                  fg_lte_sss_result_t *out)
{
    if (pss_re == NULL || pss_im == NULL || sss_re == NULL || sss_im == NULL ||
        nid2 > 2U || scratch == NULL || scratch->ptr == NULL ||
        scratch->len_bytes < 4U * FG_LTE_PSS_FFT_LEN * sizeof(float) || out == NULL) {
        return FG_PHY_ERR_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->nid2 = nid2;

    float *fp_re = (float *)scratch->ptr;
    float *fp_im = fp_re + FG_LTE_PSS_FFT_LEN;
    float *fs_re = fp_im + FG_LTE_PSS_FFT_LEN;
    float *fs_im = fs_re + FG_LTE_PSS_FFT_LEN;

    memcpy(fp_re, pss_re, FG_LTE_PSS_FFT_LEN * sizeof(float));
    memcpy(fp_im, pss_im, FG_LTE_PSS_FFT_LEN * sizeof(float));
    memcpy(fs_re, sss_re, FG_LTE_PSS_FFT_LEN * sizeof(float));
    memcpy(fs_im, sss_im, FG_LTE_PSS_FFT_LEN * sizeof(float));

    if (!fg_dsp_radix2_fft(fp_re, fp_im, FG_LTE_PSS_FFT_LEN) ||
        !fg_dsp_radix2_fft(fs_re, fs_im, FG_LTE_PSS_FFT_LEN)) {
        return FG_PHY_ERR_ARG;
    }

    /* Coherent equalization: H_k = Y_pss[k]*conj(PSS_k); R_k = Y_sss[k]*conj(H_k). */
    const float u = (float)k_sss_roots[nid2];
    float eq_re[62];
    float eq_energy = 0.0f;
    for (uint32_t n = 0U; n < 62U; n++) {
        float phase = (n <= 30U)
                          ? (-((float)M_PI) * u * (float)(n * (n + 1U)) / 63.0f)
                          : (-((float)M_PI) * u * (float)((n + 1U) * (n + 2U)) / 63.0f);
        float pr = cosf(phase);
        float pi = sinf(phase);
        uint32_t bin = (n < 31U) ? (FG_LTE_PSS_FFT_LEN - 31U + n) : (n - 30U);
        float hr = fp_re[bin] * pr + fp_im[bin] * pi;
        float hi = fp_im[bin] * pr - fp_re[bin] * pi;
        float rr = fs_re[bin] * hr + fs_im[bin] * hi;
        float ri = fs_im[bin] * hr - fs_re[bin] * hi;
        eq_re[n] = rr;
        eq_energy += rr * rr + ri * ri;
    }

    float norm_den = sqrtf(eq_energy * 62.0f);
    if (norm_den < 1e-12f) {
        return FG_PHY_ERR_NO_SYNC;
    }

    int8_t s_tilde[31], c_tilde[31], z_tilde[31], d[62];
    lte_sss_build_mseq(s_tilde, c_tilde, z_tilde);

    float best_score = -1.0f;
    uint8_t best_nid1 = 0U;
    uint8_t best_sf = 0U;

    for (uint8_t sf_idx = 0U; sf_idx < 2U; sf_idx++) {
        uint8_t sf = (sf_idx == 0U) ? 0U : 5U;
        for (uint8_t nid1 = 0U; nid1 < FG_LTE_SSS_NID1_MAX; nid1++) {
            lte_sss_freq_seq(nid1, nid2, sf, s_tilde, c_tilde, z_tilde, d);
            float acc = 0.0f;
            for (uint32_t n = 0U; n < 62U; n++) {
                acc += eq_re[n] * (float)d[n];
            }
            float score = acc / norm_den;
            if (score > best_score) {
                best_score = score;
                best_nid1 = nid1;
                best_sf = sf;
            }
        }
    }

    out->nid1 = best_nid1;
    out->nid2 = nid2;
    out->pci = (uint16_t)(3U * (uint16_t)best_nid1 + (uint16_t)nid2);
    out->subframe = best_sf;
    out->corr_mag = (best_score > 0.0f) ? best_score : 0.0f;
    out->detected = (best_score >= FG_LTE_SSS_MIN_CORR);
    return out->detected ? FG_PHY_OK : FG_PHY_ERR_NO_SYNC;
}

static float sss_prng_sym(uint32_t *state)
{
    uint32_t x = *state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *state = x;
    return ((float)(x & 0xffffU) / 32767.5f) - 1.0f;
}

bool fg_lte_cell_selftest(fg_lte_cell_selftest_t *out)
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
        .align_bytes = 4U,
    };

    const uint8_t test_nid1[3] = {12U, 85U, 167U};
    const uint8_t test_nid2[3] = {0U, 1U, 2U};
    const uint8_t test_sf[3]   = {0U, 5U, 0U};

    const size_t n_sig = 512U;
    const size_t sss_off = 80U;
    const size_t pss_off = sss_off + FG_LTE_SSS_SYM_STRIDE;

    float *cap_re = (float *)calloc(n_sig, sizeof(float));
    float *cap_im = (float *)calloc(n_sig, sizeof(float));
    float *w_re   = (float *)calloc(FG_LTE_PSS_FFT_LEN, sizeof(float));
    float *w_im   = (float *)calloc(FG_LTE_PSS_FFT_LEN, sizeof(float));
    if (cap_re == NULL || cap_im == NULL || w_re == NULL || w_im == NULL) {
        free(cap_re); free(cap_im); free(w_re); free(w_im); free(buf);
        return false;
    }

    int64_t t0 = esp_timer_get_time();
    bool ok_case[3] = {false, false, false};
    uint16_t got_pci[3] = {0, 0, 0};
    uint8_t got_sf[3] = {0, 0, 0};

    for (int i = 0; i < 3; i++) {
        uint16_t exp_pci = (uint16_t)(3U * test_nid1[i] + test_nid2[i]);
        memset(cap_re, 0, n_sig * sizeof(float));
        memset(cap_im, 0, n_sig * sizeof(float));
        bool g1 = fg_lte_sss_gen_symbol(test_nid1[i], test_nid2[i], test_sf[i],
                                        FG_LTE_PSS_CP_LEN,
                                        &cap_re[sss_off], &cap_im[sss_off], w_re, w_im);
        bool g2 = fg_lte_pss_gen_symbol(test_nid2[i], FG_LTE_PSS_CP_LEN, false,
                                        &cap_re[pss_off], &cap_im[pss_off], w_re, w_im);
        if (!g1 || !g2) continue;

        fg_lte_pss_result_t pr;
        fg_phy_status_t pst = fg_lte_pss_detect(cap_re, cap_im, n_sig, &scratch, &pr);
        if (pst != FG_PHY_OK || !pr.detected || pr.peak_index < FG_LTE_SSS_SYM_STRIDE) continue;

        fg_lte_sss_result_t sr;
        fg_phy_status_t sst = fg_lte_sss_detect(&cap_re[pr.peak_index], &cap_im[pr.peak_index],
                                                &cap_re[pr.peak_index - FG_LTE_SSS_SYM_STRIDE],
                                                &cap_im[pr.peak_index - FG_LTE_SSS_SYM_STRIDE],
                                                pr.nid2, &scratch, &sr);
        got_pci[i] = sr.pci;
        got_sf[i] = sr.subframe;
        ok_case[i] = (sst == FG_PHY_OK) && sr.detected &&
                     (sr.pci == exp_pci) && (sr.subframe == test_sf[i]);
    }

    /* Noise-only negative control (must reject). */
    uint32_t seed = 0x24681357U;
    for (size_t i = 0U; i < n_sig; i++) {
        cap_re[i] = sss_prng_sym(&seed);
        cap_im[i] = sss_prng_sym(&seed);
    }
    fg_lte_pss_result_t npr;
    fg_phy_status_t npst = fg_lte_pss_detect(cap_re, cap_im, n_sig, &scratch, &npr);
    out->neg_rejected = (npst == FG_PHY_ERR_NO_SYNC) && (!npr.detected);

    out->elapsed_us = esp_timer_get_time() - t0;
    out->pci0_ok = ok_case[0]; out->pci0_got = got_pci[0]; out->sf0_got = got_sf[0];
    out->pci1_ok = ok_case[1]; out->pci1_got = got_pci[1]; out->sf1_got = got_sf[1];
    out->pci2_ok = ok_case[2]; out->pci2_got = got_pci[2]; out->sf2_got = got_sf[2];
    out->ok = out->pci0_ok && out->pci1_ok && out->pci2_ok && out->neg_rejected;

    free(cap_re); free(cap_im); free(w_re); free(w_im); free(buf);
    return out->ok;
}
