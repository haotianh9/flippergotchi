/*
 * FlipperGotchi Radio OS — R4 Shared DSP implementation.
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "fg_dsp.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "esp_rom_crc.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

bool fg_dsp_valid_fft_bins(uint32_t n)
{
    return (n >= FG_DSP_FFT_MIN_BINS) && (n <= FG_DSP_FFT_MAX_BINS) && ((n & (n - 1U)) == 0U);
}

void fg_dsp_init_hann(float *win, uint32_t n)
{
    if (win == NULL || n == 0U) {
        return;
    }
    for (uint32_t i = 0U; i < n; i++) {
        win[i] = 0.5f * (1.0f - cosf((2.0f * (float)M_PI * (float)i) / (float)n));
    }
}

bool fg_dsp_radix2_fft(float *re, float *im, uint32_t n)
{
    if (re == NULL || im == NULL || !fg_dsp_valid_fft_bins(n)) {
        return false;
    }
    for (uint32_t i = 1U, j = 0U; i < n; i++) {
        uint32_t bit = n >> 1U;
        for (; (j & bit) != 0U; bit >>= 1U) {
            j ^= bit;
        }
        j ^= bit;
        if (i < j) {
            float tr = re[i]; re[i] = re[j]; re[j] = tr;
            float ti = im[i]; im[i] = im[j]; im[j] = ti;
        }
    }

    for (uint32_t len = 2U; len <= n; len <<= 1U) {
        float ang = -2.0f * (float)M_PI / (float)len;
        float wlen_r = cosf(ang);
        float wlen_i = sinf(ang);
        uint32_t half = len >> 1U;
        for (uint32_t i = 0U; i < n; i += len) {
            float wr = 1.0f;
            float wi = 0.0f;
            for (uint32_t k = 0U; k < half; k++) {
                uint32_t u = i + k;
                uint32_t v = u + half;
                float vr = re[v] * wr - im[v] * wi;
                float vi = re[v] * wi + im[v] * wr;
                re[v] = re[u] - vr;
                im[v] = im[u] - vi;
                re[u] += vr;
                im[u] += vi;
                float nwr = wr * wlen_r - wi * wlen_i;
                wi = wr * wlen_i + wi * wlen_r;
                wr = nwr;
            }
        }
    }
    return true;
}

uint8_t fg_dsp_power_to_code(float p)
{
    if (p <= 1e-6f) {
        return 0U;
    }
    float db = 10.0f * log10f(p);
    float code = (db + 10.0f) * 3.0f;
    if (code <= 0.0f) return 0U;
    if (code >= 255.0f) return 255U;
    return (uint8_t)lroundf(code);
}

static int8_t clamp_i8(int32_t v)
{
    if (v > 127) return 127;
    if (v < -128) return -128;
    return (int8_t)v;
}

uint32_t fg_dsp_pack_iq8_chunk(const uint32_t *words, uint32_t count,
                               int8_t *out_iq8, uint32_t crc_in)
{
    if (words == NULL || out_iq8 == NULL || count == 0U) {
        return crc_in;
    }
    for (uint32_t k = 0U; k < count; k++) {
        int32_t iv = ((int32_t)fg_dsp_unpack_i(words[k])) >> 2;
        /* ESP-SDR wire convention: Q is negated on the wire. */
        int32_t qv = -(((int32_t)fg_dsp_unpack_q(words[k])) >> 2);
        out_iq8[2U * k] = clamp_i8(iv);
        out_iq8[2U * k + 1U] = clamp_i8(qv);
    }
    return esp_rom_crc32_le(crc_in, (const uint8_t *)out_iq8, count * 2U);
}

uint32_t fg_dsp_pack_iq8(const uint32_t *words, uint32_t count, int8_t *out_iq8)
{
    if (words == NULL || out_iq8 == NULL || count == 0U) {
        return 0U;
    }
    return fg_dsp_pack_iq8_chunk(words, count, out_iq8, 0U);
}

void fg_dsp_iq_stats(const uint32_t *words, uint32_t count, fg_dsp_iq_stats_t *out)
{
    if (out == NULL) {
        return;
    }
    memset(out, 0, sizeof(*out));
    if (words == NULL || count == 0U) {
        return;
    }
    out->crc32 = esp_rom_crc32_le(0U, (const uint8_t *)words, count * sizeof(uint32_t));

    double sum_i = 0.0;
    double sum_q = 0.0;
    double sum_i2 = 0.0;
    double sum_q2 = 0.0;
    int16_t i_min = 512;
    int16_t i_max = -512;
    int16_t q_min = 512;
    int16_t q_max = -512;
    uint32_t clipped = 0U;

    for (uint32_t k = 0U; k < count; k++) {
        int16_t iv = fg_dsp_unpack_i(words[k]);
        int16_t qv = fg_dsp_unpack_q(words[k]);
        sum_i += (double)iv;
        sum_q += (double)qv;
        sum_i2 += (double)iv * (double)iv;
        sum_q2 += (double)qv * (double)qv;
        if (iv < i_min) i_min = iv;
        if (iv > i_max) i_max = iv;
        if (qv < q_min) q_min = qv;
        if (qv > q_max) q_max = qv;
        if (iv <= -511 || iv >= 511 || qv <= -511 || qv >= 511) {
            clipped++;
        }
    }

    double n = (double)count;
    double mi = sum_i / n;
    double mq = sum_q / n;
    out->i_mean = mi;
    out->q_mean = mq;
    out->i_var = (sum_i2 / n) - (mi * mi);
    out->q_var = (sum_q2 / n) - (mq * mq);
    out->power_mean = (sum_i2 + sum_q2) / n;
    out->i_min = i_min;
    out->i_max = i_max;
    out->q_min = q_min;
    out->q_max = q_max;
    out->clipped = clipped;
    out->clipping_pct = (100.0f * (float)clipped) / (float)count;
}

bool fg_dsp_analyze_psd(const float *psd_shifted, uint32_t n, uint32_t sample_rate_hz,
                        fg_dsp_psd_metrics_t *out)
{
    if (psd_shifted == NULL || out == NULL || !fg_dsp_valid_fft_bins(n) || sample_rate_hz == 0U) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    int32_t half = (int32_t)(n >> 1U);
    float peak = -1.0f;
    uint32_t peak_bin = 0U;
    double pass_sum = 0.0;
    uint32_t pass_cnt = 0U;
    double stop_sum = 0.0;
    uint32_t stop_cnt = 0U;

    /* Passband: |f| <= 0.125*fs (10 MHz @ 80 MS/s); stopband: 0.25..0.4375*fs (20..35 MHz @ 80 MS/s). */
    float fs = (float)sample_rate_hz;
    for (uint32_t k = 0U; k < n; k++) {
        float p = psd_shifted[k];
        if (p > peak) {
            peak = p;
            peak_bin = k;
        }
        float f_norm = fabsf(((float)((int32_t)k - half)) / (float)n);
        if (f_norm <= 0.125f) {
            pass_sum += (double)p;
            pass_cnt++;
        } else if (f_norm >= 0.25f && f_norm <= 0.4375f) {
            stop_sum += (double)p;
            stop_cnt++;
        }
    }

    float pass_mean = (pass_cnt > 0U) ? (float)(pass_sum / (double)pass_cnt) : 0.0f;
    float stop_mean = (stop_cnt > 0U) ? (float)(stop_sum / (double)stop_cnt) : 0.0f;
    float nf = (stop_mean > 1e-12f) ? stop_mean : 1e-12f;
    float ref = (peak > 1e-12f) ? peak : 1e-12f;

    out->peak_bin = peak_bin;
    out->peak_power = (peak > 0.0f) ? peak : 0.0f;
    out->passband_mean = pass_mean;
    out->stopband_mean = stop_mean;
    out->noise_floor = stop_mean;
    out->snr_contrast_db = 10.0f * log10f(ref / nf);
    out->freq_err_hz = (int32_t)lroundf((((float)((int32_t)peak_bin - half)) * fs) / (float)n);
    return true;
}

static uint32_t pack_rx_word(int16_t i, int16_t q)
{
    return (((uint32_t)(i & 0x3ff)) << 10U) | ((uint32_t)(q & 0x3ff));
}

bool fg_dsp_selftest(fg_dsp_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    const uint32_t n = 256U;
    const uint32_t tone_bin = 16U;
    const uint32_t fs_hz = 16000000U;
    float *re = (float *)calloc(n, sizeof(float));
    float *im = (float *)calloc(n, sizeof(float));
    float *win = (float *)calloc(n, sizeof(float));
    float *psd = (float *)calloc(n, sizeof(float));
    if (re == NULL || im == NULL || win == NULL || psd == NULL) {
        free(re); free(im); free(win); free(psd);
        return false;
    }

    fg_dsp_init_hann(win, n);
    out->hann_sym_ok = (fabsf(win[1] - win[n - 1U]) < 1e-5f) && (win[n >> 1U] > 0.999f);

    for (uint32_t k = 0U; k < n; k++) {
        float ang = (2.0f * (float)M_PI * (float)tone_bin * (float)k) / (float)n;
        re[k] = 100.0f * cosf(ang) * win[k];
        im[k] = 100.0f * sinf(ang) * win[k];
    }
    bool fft_ok = fg_dsp_radix2_fft(re, im, n);
    uint32_t half = n >> 1U;
    float inv_n2 = 1.0f / ((float)n * (float)n);
    for (uint32_t k = 0U; k < n; k++) {
        uint32_t src = (k + half) & (n - 1U);
        psd[k] = (re[src] * re[src] + im[src] * im[src]) * inv_n2;
    }

    fg_dsp_psd_metrics_t pm;
    bool psd_ok = fft_ok && fg_dsp_analyze_psd(psd, n, fs_hz, &pm);
    out->peak_bin = pm.peak_bin;
    out->expected_bin = half + tone_bin;
    out->freq_err_hz = pm.freq_err_hz;
    out->snr_contrast_db = pm.snr_contrast_db;

    free(re); free(im); free(win); free(psd);

    /* Check IQ8 wire pack (Q negated) and clipping detector. */
    uint32_t test_words[4] = {
        pack_rx_word(100, -40),
        pack_rx_word(-200, 80),
        pack_rx_word(511, 0),
        pack_rx_word(0, -512),
    };
    int8_t iq8[8] = {0};
    uint32_t crc = fg_dsp_pack_iq8(test_words, 4U, iq8);
    int8_t iq8_chunked[8] = {0};
    uint32_t crc_c = fg_dsp_pack_iq8_chunk(test_words, 2U, iq8_chunked, 0U);
    crc_c = fg_dsp_pack_iq8_chunk(test_words + 2U, 2U, iq8_chunked + 4U, crc_c);
    out->iq8_roundtrip_ok = (crc != 0U) && (crc_c == crc) &&
                            (memcmp(iq8, iq8_chunked, sizeof(iq8)) == 0) &&
                            (iq8[0] == 25) && (iq8[1] == 10) &&
                            (iq8[2] == -50) && (iq8[3] == -20);
    fg_dsp_iq_stats_t st;
    fg_dsp_iq_stats(test_words, 4U, &st);
    out->clip_detect_ok = (st.clipped == 2U) && (fabsf(st.clipping_pct - 50.0f) < 0.01f);

    out->ok = psd_ok && out->hann_sym_ok && out->iq8_roundtrip_ok && out->clip_detect_ok &&
              (out->peak_bin == out->expected_bin) && (out->snr_contrast_db > 30.0f);
    return out->ok;
}
