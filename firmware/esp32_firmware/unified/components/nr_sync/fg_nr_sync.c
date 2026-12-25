/*
 * FlipperGotchi Radio OS — Clean-room 3GPP TS 38.211 §7.4.2.2/§7.4.2.3
 * 5G NR PSS & SSS detector (full 1008 PCI).
 *
 * Uses length-127 m-sequences at 256-pt FFT / 3.84 MS/s (normal CP 18,
 * SSB symbol 0 PSS and symbol 2 SSS). Reuses fg_dsp_radix2_fft() and
 * fg_dsp_unpack_{i,q}(). Zero static working arrays.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "fg_nr_sync.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "esp_rom_crc.h"
#include "esp_timer.h"
#include "fg_dsp.h"

#define NR_MAX_SAMPLES   1024U
#define NR_SCRATCH_ALIGN 4U

typedef struct {
    float ref_re[FG_NR_FFT_LEN];
    float ref_im[FG_NR_FFT_LEN];
    float work_re[FG_NR_FFT_LEN];
    float work_im[FG_NR_FFT_LEN];
    float fp_re[FG_NR_FFT_LEN];
    float fp_im[FG_NR_FFT_LEN];
    float fs_re[FG_NR_FFT_LEN];
    float fs_im[FG_NR_FFT_LEN];
    float energy_prefix[NR_MAX_SAMPLES + 1U];
    float cap_re[NR_MAX_SAMPLES];
    float cap_im[NR_MAX_SAMPLES];
    uint32_t raw_words[NR_MAX_SAMPLES];
} nr_scratch_layout_t;

size_t fg_nr_rx_scratch_bytes(void)
{
    return sizeof(nr_scratch_layout_t);
}

static void nr_build_mseq(int8_t xp[127], int8_t x0[127], int8_t x1[127])
{
    uint8_t bp[127], b0[127], b1[127];
    /* TS 38.211 §7.4.2.2: PSS init [0,1,1,0,1,1,1], x(i+7)=(x(i+4)+x(i)) mod 2. */
    bp[0] = 0U; bp[1] = 1U; bp[2] = 1U; bp[3] = 0U; bp[4] = 1U; bp[5] = 1U; bp[6] = 1U;
    /* TS 38.211 §7.4.2.3: SSS x0,x1 init [1,0,0,0,0,0,0]. */
    memset(b0, 0, 7); b0[0] = 1U;
    memset(b1, 0, 7); b1[0] = 1U;

    for (int i = 0; i < 120; i++) {
        bp[i + 7] = (uint8_t)((bp[i + 4] + bp[i]) & 1U);
        b0[i + 7] = (uint8_t)((b0[i + 4] + b0[i]) & 1U);
        b1[i + 7] = (uint8_t)((b1[i + 1] + b1[i]) & 1U);
    }
    for (int i = 0; i < 127; i++) {
        xp[i] = (int8_t)(1 - 2 * (int)bp[i]);
        x0[i] = (int8_t)(1 - 2 * (int)b0[i]);
        x1[i] = (int8_t)(1 - 2 * (int)b1[i]);
    }
}

static bool nr_ifft256(float *re, float *im)
{
    for (uint32_t i = 0U; i < FG_NR_FFT_LEN; i++) {
        im[i] = -im[i];
    }
    if (!fg_dsp_radix2_fft(re, im, FG_NR_FFT_LEN)) {
        return false;
    }
    const float inv_n = 1.0f / (float)FG_NR_FFT_LEN;
    for (uint32_t i = 0U; i < FG_NR_FFT_LEN; i++) {
        re[i] *= inv_n;
        im[i] = -im[i] * inv_n;
    }
    return true;
}

static uint32_t nr_subcarrier_bin(uint32_t n)
{
    /* Center 127 subcarriers (-63..+63) around DC bin 0 inside 256-pt FFT. */
    int32_t k_off = (int32_t)n - 63;
    return (k_off < 0) ? (uint32_t)((int32_t)FG_NR_FFT_LEN + k_off) : (uint32_t)k_off;
}

static bool nr_gen_pss(uint8_t nid2, uint32_t cp_len, bool unit_energy,
                       const int8_t xp[127], float *out_re, float *out_im,
                       float *work_re, float *work_im)
{
    memset(work_re, 0, FG_NR_FFT_LEN * sizeof(float));
    memset(work_im, 0, FG_NR_FFT_LEN * sizeof(float));
    for (uint32_t n = 0U; n < FG_NR_SEQ_LEN; n++) {
        uint32_t m = (n + 43U * (uint32_t)nid2) % 127U;
        work_re[nr_subcarrier_bin(n)] = (float)xp[m];
    }
    if (!nr_ifft256(work_re, work_im)) {
        return false;
    }
    if (unit_energy) {
        float e = 0.0f;
        for (uint32_t i = 0U; i < FG_NR_FFT_LEN; i++) {
            e += work_re[i] * work_re[i] + work_im[i] * work_im[i];
        }
        float norm = sqrtf(e);
        if (norm > 1e-12f) {
            float inv = 1.0f / norm;
            for (uint32_t i = 0U; i < FG_NR_FFT_LEN; i++) {
                work_re[i] *= inv;
                work_im[i] *= inv;
            }
        }
    }
    if (cp_len > 0U) {
        uint32_t start = FG_NR_FFT_LEN - cp_len;
        memcpy(out_re, &work_re[start], cp_len * sizeof(float));
        memcpy(out_im, &work_im[start], cp_len * sizeof(float));
    }
    memcpy(&out_re[cp_len], work_re, FG_NR_FFT_LEN * sizeof(float));
    memcpy(&out_im[cp_len], work_im, FG_NR_FFT_LEN * sizeof(float));
    return true;
}

static bool nr_gen_sss(uint16_t nid1, uint8_t nid2, uint32_t cp_len,
                       const int8_t x0[127], const int8_t x1[127],
                       float *out_re, float *out_im,
                       float *work_re, float *work_im)
{
    uint32_t m0 = 15U * ((uint32_t)nid1 / 112U) + 5U * (uint32_t)nid2;
    uint32_t m1 = (uint32_t)nid1 % 112U;
    memset(work_re, 0, FG_NR_FFT_LEN * sizeof(float));
    memset(work_im, 0, FG_NR_FFT_LEN * sizeof(float));
    for (uint32_t n = 0U; n < FG_NR_SEQ_LEN; n++) {
        int8_t d = (int8_t)(x0[(n + m0) % 127U] * x1[(n + m1) % 127U]);
        work_re[nr_subcarrier_bin(n)] = (float)d;
    }
    if (!nr_ifft256(work_re, work_im)) {
        return false;
    }
    if (cp_len > 0U) {
        uint32_t start = FG_NR_FFT_LEN - cp_len;
        memcpy(out_re, &work_re[start], cp_len * sizeof(float));
        memcpy(out_im, &work_im[start], cp_len * sizeof(float));
    }
    memcpy(&out_re[cp_len], work_re, FG_NR_FFT_LEN * sizeof(float));
    memcpy(&out_im[cp_len], work_im, FG_NR_FFT_LEN * sizeof(float));
    return true;
}

static bool nr_validate_scratch(const fg_phy_scratch_t *scratch)
{
    if (scratch == NULL || scratch->ptr == NULL) return false;
    if (scratch->len_bytes < sizeof(nr_scratch_layout_t)) return false;
    if (((uintptr_t)scratch->ptr & (NR_SCRATCH_ALIGN - 1U)) != 0U) return false;
    return true;
}

fg_phy_status_t fg_nr_sync_detect(const float *sig_re, const float *sig_im, size_t n_sig,
                                  fg_phy_scratch_t *scratch, fg_nr_sync_result_t *out)
{
    if (sig_re == NULL || sig_im == NULL || out == NULL ||
        n_sig < FG_NR_FFT_LEN || n_sig > NR_MAX_SAMPLES) {
        return FG_PHY_ERR_ARG;
    }
    if (!nr_validate_scratch(scratch)) {
        return FG_PHY_ERR_NOMEM;
    }
    memset(out, 0, sizeof(*out));
    nr_scratch_layout_t *ws = (nr_scratch_layout_t *)scratch->ptr;

    int8_t xp[127], x0[127], x1[127];
    nr_build_mseq(xp, x0, x1);

    ws->energy_prefix[0] = 0.0f;
    for (size_t i = 0U; i < n_sig; i++) {
        ws->energy_prefix[i + 1U] = ws->energy_prefix[i] +
                                    (sig_re[i] * sig_re[i] + sig_im[i] * sig_im[i]);
    }

    const size_t max_pss_lag = (n_sig > FG_NR_SSS_SYM_STRIDE + FG_NR_FFT_LEN)
                                   ? (n_sig - FG_NR_SSS_SYM_STRIDE - FG_NR_FFT_LEN + 1U)
                                   : (n_sig - FG_NR_FFT_LEN + 1U);
    float best_global_pwr = -1.0f;
    uint8_t best_nid2 = 0U;
    uint32_t best_lag = 0U;
    float best_papr = 0.0f;

    for (uint8_t nid2 = 0U; nid2 < 3U; nid2++) {
        if (!nr_gen_pss(nid2, 0U, true, xp, ws->ref_re, ws->ref_im, ws->work_re, ws->work_im)) {
            return FG_PHY_ERR_ARG;
        }
        for (uint32_t k = 0U; k < FG_NR_FFT_LEN; k++) {
            ws->ref_im[k] = -ws->ref_im[k];
        }
        float root_best = 0.0f;
        size_t root_lag = 0U;
        double sum_pwr = 0.0;
        for (size_t lag = 0U; lag < max_pss_lag; lag++) {
            float acc_r = 0.0f, acc_i = 0.0f;
            for (uint32_t k = 0U; k < FG_NR_FFT_LEN; k++) {
                float sr = sig_re[lag + k];
                float si = sig_im[lag + k];
                acc_r += sr * ws->ref_re[k] - si * ws->ref_im[k];
                acc_i += sr * ws->ref_im[k] + si * ws->ref_re[k];
            }
            float win_e = ws->energy_prefix[lag + FG_NR_FFT_LEN] - ws->energy_prefix[lag];
            if (win_e < 1e-30f) win_e = 1e-30f;
            float pwr = (acc_r * acc_r + acc_i * acc_i) / win_e;
            sum_pwr += (double)pwr;
            if (pwr > root_best) {
                root_best = pwr;
                root_lag = lag;
            }
        }
        if (root_best > best_global_pwr) {
            float mean_pwr = (float)(sum_pwr / (double)max_pss_lag);
            if (mean_pwr < 1e-30f) mean_pwr = 1e-30f;
            best_global_pwr = root_best;
            best_nid2 = nid2;
            best_lag = (uint32_t)root_lag;
            best_papr = 10.0f * log10f((root_best > 1e-30f ? root_best : 1e-30f) / mean_pwr);
        }
    }

    out->nid2 = best_nid2;
    out->peak_index = best_lag;
    out->pss_corr = (best_global_pwr > 0.0f) ? sqrtf(best_global_pwr) : 0.0f;
    out->pss_papr_db = best_papr;

    if (best_papr < FG_NR_PSS_PAPR_DB || out->pss_corr < FG_NR_PSS_MIN_CORR) {
        return FG_PHY_ERR_NO_SYNC;
    }
    if ((size_t)best_lag + FG_NR_SSS_SYM_STRIDE + FG_NR_FFT_LEN > n_sig) {
        return FG_PHY_ERR_NO_SYNC;
    }

    /* Coherent SSS search across N_ID^(1) in 0..335 (SSB symbol 2). */
    memcpy(ws->fp_re, &sig_re[best_lag], FG_NR_FFT_LEN * sizeof(float));
    memcpy(ws->fp_im, &sig_im[best_lag], FG_NR_FFT_LEN * sizeof(float));
    memcpy(ws->fs_re, &sig_re[best_lag + FG_NR_SSS_SYM_STRIDE], FG_NR_FFT_LEN * sizeof(float));
    memcpy(ws->fs_im, &sig_im[best_lag + FG_NR_SSS_SYM_STRIDE], FG_NR_FFT_LEN * sizeof(float));
    if (!fg_dsp_radix2_fft(ws->fp_re, ws->fp_im, FG_NR_FFT_LEN) ||
        !fg_dsp_radix2_fft(ws->fs_re, ws->fs_im, FG_NR_FFT_LEN)) {
        return FG_PHY_ERR_ARG;
    }

    /* Reuse ws->work_re for equalized SSS real parts to keep task stack lean. */
    float *eq_re = ws->work_re;
    float eq_energy = 0.0f;
    for (uint32_t n = 0U; n < FG_NR_SEQ_LEN; n++) {
        uint32_t bin = nr_subcarrier_bin(n);
        float p_val = (float)xp[(n + 43U * (uint32_t)best_nid2) % 127U];
        float hr = ws->fp_re[bin] * p_val;
        float hi = ws->fp_im[bin] * p_val;
        float rr = ws->fs_re[bin] * hr + ws->fs_im[bin] * hi;
        float ri = ws->fs_im[bin] * hr - ws->fs_re[bin] * hi;
        eq_re[n] = rr;
        eq_energy += rr * rr + ri * ri;
    }
    float norm_den = sqrtf(eq_energy * 127.0f);
    if (norm_den < 1e-12f) {
        return FG_PHY_ERR_NO_SYNC;
    }

    float best_sss = -1.0f;
    uint16_t best_nid1 = 0U;
    for (uint16_t nid1 = 0U; nid1 < FG_NR_NID1_MAX; nid1++) {
        uint32_t m0 = 15U * ((uint32_t)nid1 / 112U) + 5U * (uint32_t)best_nid2;
        uint32_t m1 = (uint32_t)nid1 % 112U;
        float acc = 0.0f;
        for (uint32_t n = 0U; n < FG_NR_SEQ_LEN; n++) {
            acc += eq_re[n] * (float)(x0[(n + m0) % 127U] * x1[(n + m1) % 127U]);
        }
        float score = acc / norm_den;
        if (score > best_sss) {
            best_sss = score;
            best_nid1 = nid1;
        }
    }

    out->nid1 = best_nid1;
    out->pci = (uint16_t)(3U * best_nid1 + (uint16_t)best_nid2);
    out->sss_corr = (best_sss > 0.0f) ? best_sss : 0.0f;
    out->detected = (best_sss >= FG_NR_SSS_MIN_CORR);
    return out->detected ? FG_PHY_OK : FG_PHY_ERR_NO_SYNC;
}

fg_phy_status_t fg_nr_rx_scan(const fg_phy_host_ops_t *host,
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
    if (!nr_validate_scratch(scratch)) {
        return FG_PHY_ERR_NOMEM;
    }

    nr_scratch_layout_t *ws = (nr_scratch_layout_t *)scratch->ptr;
    fg_phy_status_t st = host->acquire_rf(host->ctx, cfg->center_freq_khz,
                                          cfg->sample_rate_hz, cfg->gain_code);
    if (st != FG_PHY_OK) {
        return st;
    }

    size_t got = 0U;
    st = host->capture_iq(host->ctx, ws->raw_words, NR_MAX_SAMPLES, &got);
    host->release_rf(host->ctx);
    if (st != FG_PHY_OK) {
        return st;
    }
    if (got < FG_NR_FFT_LEN) {
        return FG_PHY_ERR_NO_SYNC;
    }

    for (size_t i = 0U; i < got; i++) {
        ws->cap_re[i] = (float)fg_dsp_unpack_i(ws->raw_words[i]);
        ws->cap_im[i] = (float)fg_dsp_unpack_q(ws->raw_words[i]);
    }

    fg_nr_sync_result_t res;
    st = fg_nr_sync_detect(ws->cap_re, ws->cap_im, got, scratch, &res);
    if (st == FG_PHY_OK && res.detected) {
        fg_cell_obs_t *c = &out_cells[0];
        memset(c, 0, sizeof(*c));
        c->rat = 2U; /* 5G NR */
        c->center_freq_khz = cfg->center_freq_khz;
        c->pci = res.pci;
        c->snr_x10_db = (int16_t)lroundf(res.pss_papr_db * 10.0f);
        c->bw_mhz = (uint16_t)(cfg->bw_khz / 1000U);
        c->calibration = 0U;
        c->valid = 1U;
        c->crc32 = esp_rom_crc32_le(0U, (const uint8_t *)ws->raw_words,
                                    (uint32_t)(got * sizeof(uint32_t)));
        *out_count = 1U;
    }
    return st;
}

static float nr_prng_sym(uint32_t *state)
{
    uint32_t x = *state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *state = x;
    return ((float)(x & 0xffffU) / 32767.5f) - 1.0f;
}

bool fg_nr_sync_selftest(fg_nr_sync_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    out->scratch_bytes = fg_nr_rx_scratch_bytes();

    uint8_t *buf = (uint8_t *)malloc(out->scratch_bytes);
    if (buf == NULL) {
        return false;
    }
    fg_phy_scratch_t scratch = {
        .ptr = buf,
        .len_bytes = out->scratch_bytes,
        .align_bytes = NR_SCRATCH_ALIGN,
    };
    nr_scratch_layout_t *ws = (nr_scratch_layout_t *)buf;

    int8_t xp[127], x0[127], x1[127];
    nr_build_mseq(xp, x0, x1);

    const uint16_t test_nid1[3] = {10U, 150U, 335U};
    const uint8_t test_nid2[3]  = {0U, 1U, 2U};
    const size_t n_sig = 1024U;
    const size_t pss_off = 64U;
    const size_t sss_off = pss_off + FG_NR_SSS_SYM_STRIDE;

    int64_t t0 = esp_timer_get_time();
    bool ok_case[3] = {false, false, false};
    uint16_t got_pci[3] = {0, 0, 0};

    for (int i = 0; i < 3; i++) {
        uint16_t exp_pci = (uint16_t)(3U * test_nid1[i] + test_nid2[i]);
        memset(ws->cap_re, 0, n_sig * sizeof(float));
        memset(ws->cap_im, 0, n_sig * sizeof(float));
        bool g1 = nr_gen_pss(test_nid2[i], FG_NR_CP_LEN, false, xp,
                             &ws->cap_re[pss_off], &ws->cap_im[pss_off],
                             ws->work_re, ws->work_im);
        bool g2 = nr_gen_sss(test_nid1[i], test_nid2[i], FG_NR_CP_LEN, x0, x1,
                             &ws->cap_re[sss_off], &ws->cap_im[sss_off],
                             ws->work_re, ws->work_im);
        if (!g1 || !g2) continue;

        fg_nr_sync_result_t r;
        fg_phy_status_t st = fg_nr_sync_detect(ws->cap_re, ws->cap_im, n_sig, &scratch, &r);
        got_pci[i] = r.pci;
        ok_case[i] = (st == FG_PHY_OK) && r.detected && (r.pci == exp_pci);
    }

    uint32_t seed = 0x9e3779b9U;
    for (size_t i = 0U; i < n_sig; i++) {
        ws->cap_re[i] = nr_prng_sym(&seed);
        ws->cap_im[i] = nr_prng_sym(&seed);
    }
    fg_nr_sync_result_t nr;
    fg_phy_status_t nst = fg_nr_sync_detect(ws->cap_re, ws->cap_im, n_sig, &scratch, &nr);
    out->neg_rejected = (nst == FG_PHY_ERR_NO_SYNC) && (!nr.detected);

    out->elapsed_us = esp_timer_get_time() - t0;
    out->pci0_ok = ok_case[0]; out->pci0_got = got_pci[0];
    out->pci1_ok = ok_case[1]; out->pci1_got = got_pci[1];
    out->pci2_ok = ok_case[2]; out->pci2_got = got_pci[2];
    out->ok = out->pci0_ok && out->pci1_ok && out->pci2_ok && out->neg_rejected;

    free(buf);
    return out->ok;
}
