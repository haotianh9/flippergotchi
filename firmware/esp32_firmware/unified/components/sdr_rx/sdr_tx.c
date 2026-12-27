/*
 * FlipperGotchi Radio OS — Clean-room fail-closed ESP32-S3 SDR DAC TX adapter.
 *
 * ZERO mutable static working arrays. Bank 0 (0x3fcd0000) is filled while CPU
 * owns SRAM; Banks 1 & 2 stay untouched canary guards. All TX paths are
 * compiled strictly under CONFIG_FG_LAB_TX_ENABLE && CONFIG_FG_LAB_SDR_TX_ENABLE
 * and runtime-gated by fg_tx_gate_check(FG_TX_SCOPE_SDR_TX).
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "sdr_tx.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "esp_phy_init.h"
#include "esp_private/periph_ctrl.h"
#include "esp_private/regi2c_ctrl.h"
#include "esp_rom_crc.h"
#include "esp_rom_sys.h"
#include "esp_timer.h"
#include "fg_dsp.h"
#include "fg_lte_pss.h"
#include "fg_nr_sync.h"
#include "fg_tx_gate.h"
#include "freertos/FreeRTOS.h"
#include "soc/sensitive_reg.h"
#include "soc/soc.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define DUMP_CTRL_REG        0x60033d5cU
#define DAC_TRIG_REG         0x60033d64U
#define DUMP_CONFIG_REG      0x60033d90U
#define DUMP_CONFIG_IQ       0x000c2040U
#define DUMP_CTRL_RUN        BIT(31)
#define DUMP_CTRL_TRIGGER    BIT(19)
#define DUMP_CTRL_DONE       BIT(18)
#define DAC_CTRL_80MSPS      BIT(15)
#define DUMP_TIMEOUT_US      20000U

#define DUMP_USAGE_REG       SENSITIVE_INTERNAL_SRAM_USAGE_3_REG
#define DUMP_USAGE_MASK      SENSITIVE_INTERNAL_SRAM_MAC_DUMP_USAGE_M
#define DUMP_USAGE_BANK0_VAL (4U << SENSITIVE_INTERNAL_SRAM_MAC_DUMP_USAGE_S)

#define RFPLL_BLOCK          0x62U
#define RFPLL_HOST           1U
#define RFPLL_STATUS_REG     12U
#define RFPLL_VCO_MASK       0x0cU
#define LO_DIV_BLOCK         0x65U
#define LO_DIV_HOST          1U
#define LO_DIV_REG           0U
#define LO_DIV_MASK          0x10U
#define LO_DIV_BELOW_MHZ     2210U
#define CAL_CHANNEL_MHZ      2412U
#define TX_SETTLE_US         3000U

/* ESP32-S3 vendor PHY / ROM / librftest symbols. */
extern void rom_pbus_workmode(void);
extern void rom_pbus_xpd_rx_on(unsigned int en);
extern void rom_pbus_xpd_tx_off(void);
extern void stop_tx_tone(unsigned int en);
extern void set_chanfreq(unsigned int mhz, unsigned int bw);
extern void set_rf_freq_offset(unsigned int xtal, unsigned int mhz, int khz);
extern unsigned int rom_chip_i2c_readReg(unsigned int block, unsigned int host, unsigned int reg);
extern void rom_chip_i2c_writeReg(unsigned int block, unsigned int host, unsigned int reg, unsigned int val);
extern void force_txon_mode(unsigned int en, unsigned int mode, unsigned int ofs);

#if defined(CONFIG_FG_LAB_TX_ENABLE) && CONFIG_FG_LAB_TX_ENABLE && \
    defined(CONFIG_FG_LAB_SDR_TX_ENABLE) && CONFIG_FG_LAB_SDR_TX_ENABLE
#define FG_SDR_TX_COMPILED 1
extern void rom_pbus_xpd_tx_on(unsigned int en);
extern void force_tx_gain(unsigned int gain, unsigned int bb, int dig);

typedef struct {
    uint8_t gain;
    uint8_t bb;
} tx_ladder_entry_t;

/* Low-power TX gain ladder steps 0..6 (strictly bounded). */
static const tx_ladder_entry_t k_tx_ladder[7] = {
    { 0U, 0U },
    { 16U, 0U },
    { 32U, 0U },
    { 48U, 0U },
    { 49U, 0U },
    { 81U, 0U },
    { 82U, 0U },
};
#else
#define FG_SDR_TX_COMPILED 0
#endif

const char *sdr_tx_waveform_name(sdr_tx_waveform_t wf)
{
    switch (wf) {
    case SDR_TX_WF_CW:       return "cw";
    case SDR_TX_WF_TWOTONE:  return "twotone";
    case SDR_TX_WF_BPSK:     return "bpsk";
    case SDR_TX_WF_LTE_PSS:  return "lte_pss";
    case SDR_TX_WF_NR_PSS:   return "nr_pss";
    case SDR_TX_WF_LTE_CELL: return "lte_cell";
    case SDR_TX_WF_NR_SSB:   return "nr_ssb";
    default:                 return "unknown";
    }
}

bool sdr_tx_parse_waveform(const char *name, sdr_tx_waveform_t *out)
{
    if (name == NULL || out == NULL) return false;
    if (strcmp(name, "cw") == 0)       { *out = SDR_TX_WF_CW; return true; }
    if (strcmp(name, "twotone") == 0)  { *out = SDR_TX_WF_TWOTONE; return true; }
    if (strcmp(name, "bpsk") == 0)     { *out = SDR_TX_WF_BPSK; return true; }
    if (strcmp(name, "lte_pss") == 0)  { *out = SDR_TX_WF_LTE_PSS; return true; }
    if (strcmp(name, "nr_pss") == 0)   { *out = SDR_TX_WF_NR_PSS; return true; }
    if (strcmp(name, "lte_cell") == 0) { *out = SDR_TX_WF_LTE_CELL; return true; }
    if (strcmp(name, "nr_ssb") == 0)   { *out = SDR_TX_WF_NR_SSB; return true; }
    return false;
}

static int16_t clamp_s10(float v)
{
    int32_t q = (int32_t)lroundf(v);
    if (q > SDR_TX_PEAK_AMPLITUDE) q = SDR_TX_PEAK_AMPLITUDE;
    if (q < -SDR_TX_PEAK_AMPLITUDE) q = -SDR_TX_PEAK_AMPLITUDE;
    return (int16_t)q;
}

static void generate_lte_pss_time(float *re, float *im, uint32_t n_fft)
{
    memset(re, 0, n_fft * sizeof(float));
    memset(im, 0, n_fft * sizeof(float));
    /* u = 25 (nid2 = 0), 62 Zadoff-Chu subcarriers around DC. */
    for (uint32_t n = 0U; n < 62U; n++) {
        float phase = (n <= 30U)
                          ? (-((float)M_PI) * 25.0f * (float)(n * (n + 1U)) / 63.0f)
                          : (-((float)M_PI) * 25.0f * (float)((n + 1U) * (n + 2U)) / 63.0f);
        uint32_t bin = (n < 31U) ? (n_fft - 31U + n) : (n - 30U);
        re[bin] = cosf(phase);
        im[bin] = -sinf(phase); /* conjugate for IFFT via forward FFT */
    }
    (void)fg_dsp_radix2_fft(re, im, n_fft);
    float peak = 1e-6f;
    for (uint32_t i = 0U; i < n_fft; i++) {
        float a = fabsf(re[i]);
        float b = fabsf(im[i]);
        if (a > peak) peak = a;
        if (b > peak) peak = b;
    }
    float s = (float)SDR_TX_PEAK_AMPLITUDE / peak;
    for (uint32_t i = 0U; i < n_fft; i++) {
        re[i] *= s;
        im[i] = -im[i] * s;
    }
}

static void generate_nr_pss_time(float *re, float *im, uint32_t n_fft)
{
    uint8_t bp[127] = {0U, 1U, 1U, 0U, 1U, 1U, 1U};
    for (int i = 0; i < 120; i++) {
        bp[i + 7] = (uint8_t)((bp[i + 4] + bp[i]) & 1U);
    }
    memset(re, 0, n_fft * sizeof(float));
    memset(im, 0, n_fft * sizeof(float));
    for (uint32_t n = 0U; n < 127U; n++) {
        int32_t k_off = (int32_t)n - 63;
        uint32_t bin = (k_off < 0) ? (uint32_t)((int32_t)n_fft + k_off) : (uint32_t)k_off;
        re[bin] = (float)(1 - 2 * (int)bp[n]);
    }
    (void)fg_dsp_radix2_fft(re, im, n_fft);
    float peak = 1e-6f;
    for (uint32_t i = 0U; i < n_fft; i++) {
        float a = fabsf(re[i]);
        float b = fabsf(im[i]);
        if (a > peak) peak = a;
        if (b > peak) peak = b;
    }
    float s = (float)SDR_TX_PEAK_AMPLITUDE / peak;
    for (uint32_t i = 0U; i < n_fft; i++) {
        re[i] *= s;
        im[i] = -im[i] * s;
    }
}

static bool fill_waveform(uint32_t *dst, const sdr_tx_params_t *p, uint32_t *crc_out)
{
    const float fs_khz = (float)p->rate_msps * 1000.0f;
    const float f1 = (float)p->tone_khz / fs_khz;
    const float f2 = -(float)p->tone_khz / fs_khz;
    const float amp = (float)SDR_TX_PEAK_AMPLITUDE;

    float *sym_re = NULL;
    float *sym_im = NULL;
    uint32_t sym_n = 0U;
    float bb_rate_mhz = 0.0f;
    if (p->waveform == SDR_TX_WF_LTE_PSS) {
        sym_n = 128U;
        sym_re = (float *)malloc(sym_n * sizeof(float));
        sym_im = (float *)malloc(sym_n * sizeof(float));
        if (!sym_re || !sym_im) { free(sym_re); free(sym_im); return false; }
        generate_lte_pss_time(sym_re, sym_im, sym_n);
    } else if (p->waveform == SDR_TX_WF_NR_PSS) {
        sym_n = 256U;
        sym_re = (float *)malloc(sym_n * sizeof(float));
        sym_im = (float *)malloc(sym_n * sizeof(float));
        if (!sym_re || !sym_im) { free(sym_re); free(sym_im); return false; }
        generate_nr_pss_time(sym_re, sym_im, sym_n);
    } else if (p->waveform == SDR_TX_WF_LTE_CELL || p->waveform == SDR_TX_WF_NR_SSB) {
        bool is_nr = (p->waveform == SDR_TX_WF_NR_SSB);
        sym_n = is_nr ? SDR_TX_NR_SSB_BB_LEN : SDR_TX_LTE_CELL_BB_LEN;
        bb_rate_mhz = is_nr ? 3.84f : 1.92f;
        uint32_t work_n = is_nr ? FG_NR_FFT_LEN : FG_LTE_PSS_FFT_LEN;
        sym_re = (float *)malloc(sym_n * sizeof(float));
        sym_im = (float *)malloc(sym_n * sizeof(float));
        float *work_re = (float *)malloc(work_n * sizeof(float));
        float *work_im = (float *)malloc(work_n * sizeof(float));
        if (!sym_re || !sym_im || !work_re || !work_im) {
            free(sym_re); free(sym_im); free(work_re); free(work_im);
            return false;
        }
        bool ok_gen = false;
        if (!is_nr) {
            /* LTE PCI=149 (nid1=49, nid2=2), SF=0: SSS sym 5 + PSS sym 6 = 274 samples @ 1.92 Msps. */
            ok_gen = fg_lte_sss_gen_symbol(49U, 2U, 0U, FG_LTE_PSS_CP_LEN,
                                           sym_re, sym_im, work_re, work_im) &&
                     fg_lte_pss_gen_symbol(2U, FG_LTE_PSS_CP_LEN, false,
                                           &sym_re[FG_LTE_SSS_SYM_STRIDE],
                                           &sym_im[FG_LTE_SSS_SYM_STRIDE],
                                           work_re, work_im);
        } else {
            /* NR PCI=507, SFN=612, SCS=15: 4-symbol SSB = 1096 samples @ 3.84 Msps. */
            ok_gen = fg_nr_ssb_gen_frame(507U, 612U, 15U, sym_re, sym_im, work_re, work_im);
        }
        free(work_re);
        free(work_im);
        if (!ok_gen) {
            free(sym_re);
            free(sym_im);
            return false;
        }
        float max_abs = 0.0f;
        for (uint32_t i = 0U; i < sym_n; i++) {
            float ai = fabsf(sym_re[i]);
            float aq = fabsf(sym_im[i]);
            if (ai > max_abs) max_abs = ai;
            if (aq > max_abs) max_abs = aq;
        }
        float scale = (max_abs > 1e-6f) ? (amp / max_abs) : 0.0f;
        for (uint32_t i = 0U; i < sym_n; i++) {
            sym_re[i] *= scale;
            sym_im[i] *= scale;
        }
    }

    uint32_t out_period = (bb_rate_mhz > 0.0f)
                              ? (uint32_t)lroundf((float)sym_n * (float)p->rate_msps / bb_rate_mhz)
                              : sym_n;
    if (out_period == 0U) out_period = 1U;
    uint32_t lfsr = 0x55aa1234U;
    for (uint32_t n = 0U; n < p->samples; n++) {
        float fi = 0.0f, fq = 0.0f;
        switch (p->waveform) {
        case SDR_TX_WF_CW: {
            float ph = 2.0f * (float)M_PI * f1 * (float)n;
            fi = amp * cosf(ph);
            fq = amp * sinf(ph);
            break;
        }
        case SDR_TX_WF_TWOTONE: {
            float ph1 = 2.0f * (float)M_PI * f1 * (float)n;
            float ph2 = 2.0f * (float)M_PI * f2 * (float)n;
            fi = 0.5f * amp * (cosf(ph1) + cosf(ph2));
            fq = 0.5f * amp * (sinf(ph1) + sinf(ph2));
            break;
        }
        case SDR_TX_WF_BPSK: {
            if ((n & 15U) == 0U) {
                uint32_t bit = ((lfsr >> 0) ^ (lfsr >> 2) ^ (lfsr >> 3) ^ (lfsr >> 5)) & 1U;
                lfsr = (lfsr >> 1) | (bit << 15);
            }
            float sgn = (lfsr & 1U) ? 1.0f : -1.0f;
            fi = 0.85f * amp * sgn;
            fq = 0.0f;
            break;
        }
        case SDR_TX_WF_LTE_PSS:
        case SDR_TX_WF_NR_PSS: {
            uint32_t idx = n % sym_n;
            fi = sym_re[idx];
            fq = sym_im[idx];
            break;
        }
        case SDR_TX_WF_LTE_CELL:
        case SDR_TX_WF_NR_SSB: {
            /* Linear interpolation from baseband rate (1.92 / 3.84 Msps) to rate_msps. */
            uint32_t m = n % out_period;
            float pos = (float)m * bb_rate_mhz / (float)p->rate_msps;
            uint32_t i0 = (uint32_t)pos;
            if (i0 >= sym_n) i0 = sym_n - 1U;
            uint32_t i1 = (i0 + 1U < sym_n) ? (i0 + 1U) : 0U;
            float frac = pos - (float)i0;
            fi = sym_re[i0] + frac * (sym_re[i1] - sym_re[i0]);
            fq = sym_im[i0] + frac * (sym_im[i1] - sym_im[i0]);
            break;
        }
        default:
            free(sym_re);
            free(sym_im);
            return false;
        }
        dst[n] = sdr_tx_pack_iq10(clamp_s10(fi), clamp_s10(fq));
    }

    free(sym_re);
    free(sym_im);
    if (crc_out != NULL) {
        *crc_out = esp_rom_crc32_le(0U, (const uint8_t *)dst,
                                    (uint32_t)(p->samples * sizeof(uint32_t)));
    }
    return true;
}

static bool validate_params(const sdr_tx_params_t *p, const char **step_out, esp_err_t *err_out)
{
    if (p == NULL) {
        *step_out = "arg"; *err_out = ESP_ERR_INVALID_ARG; return false;
    }
    if (p->freq_mhz < SDR_TX_FREQ_MIN_MHZ || p->freq_mhz > SDR_TX_FREQ_MAX_MHZ) {
        *step_out = "freq_hw_limit"; *err_out = ESP_ERR_NOT_SUPPORTED; return false;
    }
    bool in_ism = (p->freq_mhz >= SDR_TX_ISM_MIN_MHZ && p->freq_mhz <= SDR_TX_ISM_MAX_MHZ);
    if (!in_ism && !p->shielded) {
        *step_out = "shielded_required"; *err_out = ESP_ERR_INVALID_STATE; return false;
    }
    uint32_t max_gain = in_ism ? SDR_TX_ISM_MAX_GAIN : SDR_TX_OOB_MAX_GAIN;
    if (p->gain_step > max_gain) {
        *step_out = "gain_limit"; *err_out = ESP_ERR_INVALID_ARG; return false;
    }
    if ((p->rate_msps != 40U && p->rate_msps != 80U) ||
        p->samples < SDR_TX_SAMPLES_MIN || p->samples > SDR_TX_SAMPLES_MAX ||
        p->bursts < 1U || p->bursts > SDR_TX_MAX_BURSTS ||
        p->tone_khz < -10000 || p->tone_khz > 10000 ||
        ((uint64_t)p->samples * (uint64_t)p->bursts) / (uint64_t)p->rate_msps > (uint64_t)SDR_TX_MAX_TOTAL_US) {
        *step_out = "arg"; *err_out = ESP_ERR_INVALID_ARG; return false;
    }
    return true;
}

#if FG_SDR_TX_COMPILED
static bool is_wifi_channel_mhz(uint32_t mhz)
{
    return (mhz >= 2412U && mhz <= 2472U && ((mhz - 2412U) % 5U == 0U)) || (mhz == 2484U);
}

static void lo_select_divided(bool divided)
{
    regi2c_enter_critical();
    unsigned int old = rom_chip_i2c_readReg(LO_DIV_BLOCK, LO_DIV_HOST, LO_DIV_REG);
    unsigned int val = (old & ~LO_DIV_MASK) | (divided ? LO_DIV_MASK : 0U);
    if (val != old) {
        rom_chip_i2c_writeReg(LO_DIV_BLOCK, LO_DIV_HOST, LO_DIV_REG, val);
    }
    regi2c_exit_critical();
}

static bool rfpll_in_window(void)
{
    regi2c_enter_critical();
    unsigned int status = rom_chip_i2c_readReg(RFPLL_BLOCK, RFPLL_HOST, RFPLL_STATUS_REG);
    regi2c_exit_critical();
    return (status & RFPLL_VCO_MASK) == 0U;
}

static void tune_lo_mhz(uint32_t freq_mhz)
{
    bool divided = (freq_mhz < LO_DIV_BELOW_MHZ);
    bool channel = (!divided) && is_wifi_channel_mhz(freq_mhz);
    unsigned int pll_khz = freq_mhz * (divided ? 1200U : 1000U);

    lo_select_divided(false);
    set_chanfreq(channel ? freq_mhz : CAL_CHANNEL_MHZ, 0U);
    if (!channel) {
        set_rf_freq_offset(0U, pll_khz / 1000U, (int)(pll_khz % 1000U));
    }
}

esp_err_t sdr_tx_run(const sdr_tx_params_t *params, sdr_tx_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    if (params != NULL) {
        out->freq_mhz = params->freq_mhz;
        out->waveform = params->waveform;
        out->gain_step = params->gain_step;
        out->rate_msps = params->rate_msps;
        out->samples = params->samples;
        out->bursts_requested = params->bursts;
    }

    fg_tx_gate_clear_cancel();
    if (!fg_tx_gate_check(FG_TX_SCOPE_SDR_TX)) {
        out->step = "tx_gate";
        out->stop_reason = "tx_gate";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }
    const char *vstep = "arg";
    esp_err_t verr = ESP_ERR_INVALID_ARG;
    if (!validate_params(params, &vstep, &verr)) {
        out->step = vstep;
        out->stop_reason = "fault";
        out->err = verr;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    uint32_t lease_id = 0U;
    esp_err_t err = radio_hal_acquire(RADIO_OWNER_SDR_TX, &lease_id, "SDR_TX");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->stop_reason = "fault";
        out->err = err;
        out->guard = radio_hal_check_guard(true);
        return err;
    }
    out->lease_id = lease_id;

    /* Fill Bank 0 ONLY while CPU owns SRAM. */
    uint32_t crc = 0U;
    if (!fill_waveform((uint32_t *)RADIO_HAL_DUMP_BANK0_ADDR, params, &crc)) {
        out->step = "oom";
        out->stop_reason = "fault";
        out->err = ESP_ERR_NO_MEM;
        out->guard = radio_hal_check_guard(false);
        radio_hal_seed_guard_canaries(true);
        fg_tx_gate_disarm("sdr_tx_fault");
        (void)radio_hal_release(RADIO_OWNER_SDR_TX, false, out->step);
        return out->err;
    }
    out->crc32 = crc;

    /* Power up Wi-Fi RF domain & snapshot registers. */
    esp_wifi_bt_power_domain_on();
    wifi_module_enable();
    esp_phy_enable(PHY_MODEM_WIFI);
    phy_wifi_enable_set(1);

    uint32_t saved_dump_ctrl = REG_READ(DUMP_CTRL_REG);
    uint32_t saved_dump_cfg = REG_READ(DUMP_CONFIG_REG);
    uint32_t saved_sram_usage = REG_READ(DUMP_USAGE_REG);
    regi2c_enter_critical();
    unsigned int saved_lo_reg = rom_chip_i2c_readReg(LO_DIV_BLOCK, LO_DIV_HOST, LO_DIV_REG);
    regi2c_exit_critical();

    bool tx_enabled = false;
    bool ok = false;
    const char *step = "ok";
    const char *stop_reason = "completed";
    esp_err_t first_err = ESP_OK;
    int64_t t_tx0 = 0;

    tune_lo_mhz(params->freq_mhz);
    lo_select_divided(params->freq_mhz < LO_DIV_BELOW_MHZ);
    esp_rom_delay_us(TX_SETTLE_US);
    out->pll_ok = rfpll_in_window();
    if (!out->pll_ok) {
        step = "pll_unlock";
        stop_reason = "fault";
        first_err = ESP_ERR_INVALID_STATE;
        fg_tx_gate_disarm("pll_unlock");
        goto teardown;
    }

    /* Enable low-power TX front-end strictly behind the safety gate + cancel poll. */
    const char *gate_reason = NULL;
    if (!fg_tx_gate_poll_active(FG_TX_SCOPE_SDR_TX, &gate_reason)) {
        step = gate_reason ? gate_reason : "tx_gate";
        stop_reason = step;
        first_err = ESP_ERR_INVALID_STATE;
        goto teardown;
    }

    rom_pbus_workmode();
    rom_pbus_xpd_rx_on(0U);
    rom_pbus_xpd_tx_on(1U);
    tx_enabled = true;
    const tx_ladder_entry_t *le = &k_tx_ladder[params->gain_step];
    force_tx_gain(le->gain, le->bb, 0);
    lo_select_divided(params->freq_mhz < LO_DIV_BELOW_MHZ);
    force_txon_mode(1U, 0U, 0U);

    REG_WRITE(DUMP_CONFIG_REG, DUMP_CONFIG_IQ);
    REG_WRITE(DUMP_USAGE_REG, (saved_sram_usage & ~DUMP_USAGE_MASK) | DUMP_USAGE_BANK0_VAL);

    uint32_t rate_bit = (params->rate_msps == 80U) ? DAC_CTRL_80MSPS : 0U;
    uint32_t ctrl = DUMP_CTRL_RUN | rate_bit | (params->samples & 0x3fffU);
    t_tx0 = esp_timer_get_time();

    for (uint32_t b = 0U; b < params->bursts; b++) {
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_SDR_TX, &gate_reason)) {
            step = gate_reason ? gate_reason : "tx_gate";
            stop_reason = step;
            first_err = ESP_ERR_INVALID_STATE;
            break;
        }
        REG_WRITE(DAC_TRIG_REG, 0U);
        REG_WRITE(DAC_TRIG_REG, ctrl);
        REG_WRITE(DAC_TRIG_REG, ctrl | DUMP_CTRL_TRIGGER);
        REG_WRITE(DAC_TRIG_REG, ctrl);

        int64_t b0 = esp_timer_get_time();
        bool done = false;
        while (!done && (esp_timer_get_time() - b0) < (int64_t)DUMP_TIMEOUT_US) {
            done = (REG_READ(DAC_TRIG_REG) & DUMP_CTRL_DONE) != 0U;
        }
        if (!done) {
            step = "dac_timeout";
            stop_reason = "timeout";
            first_err = ESP_ERR_TIMEOUT;
            break;
        }
        out->bursts_done++;
    }
    out->tx_us = esp_timer_get_time() - t_tx0;
    if (first_err == ESP_OK && out->bursts_done == params->bursts) {
        ok = true;
    }

teardown:
    REG_WRITE(DAC_TRIG_REG, 0U);
    REG_WRITE(DUMP_CTRL_REG, saved_dump_ctrl);
    REG_WRITE(DUMP_CONFIG_REG, saved_dump_cfg);
    REG_WRITE(DUMP_USAGE_REG, saved_sram_usage);
    if (tx_enabled) {
        force_txon_mode(0U, 0U, 0U);
        rom_pbus_xpd_tx_off();
    }
    stop_tx_tone(1U);
    stop_tx_tone(0U);
    rom_pbus_xpd_rx_on(0U);
    regi2c_enter_critical();
    rom_chip_i2c_writeReg(LO_DIV_BLOCK, LO_DIV_HOST, LO_DIV_REG, saved_lo_reg);
    regi2c_exit_critical();
    phy_wifi_enable_set(0U);
    esp_phy_disable(PHY_MODEM_WIFI);
    wifi_module_disable();
    esp_wifi_bt_power_domain_off();

    radio_guard_status_t g = radio_hal_check_guard(false);
    radio_hal_seed_guard_canaries(true);
    out->guard = g;
    out->step = step;
    out->stop_reason = stop_reason;
    out->err = first_err;
    out->ok = ok && g.all_ok;

    if (!out->ok && strcmp(step, "tx_gate") != 0 && strcmp(step, "pll_unlock") != 0 &&
        strcmp(step, "expired") != 0 && strcmp(step, "cancelled") != 0 &&
        strcmp(step, "disarmed") != 0) {
        fg_tx_gate_disarm("sdr_tx_fault");
    }
    (void)radio_hal_release(RADIO_OWNER_SDR_TX, out->ok, step);
    return first_err;
}
#endif /* FG_SDR_TX_COMPILED */

bool sdr_tx_selftest(sdr_tx_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));

    /* 1. Pack / unpack roundtrip at boundaries. */
    uint32_t w1 = sdr_tx_pack_iq10(360, -360);
    uint32_t w2 = sdr_tx_pack_iq10(-511, 511);
    out->pack_ok = (sdr_tx_unpack_i(w1) == 360) && (sdr_tx_unpack_q(w1) == -360) &&
                   (sdr_tx_unpack_i(w2) == -511) && (sdr_tx_unpack_q(w2) == 511);

    /* 2. All 7 waveforms fit within signed 10-bit DAC range (|I|,|Q| <= 511) with non-zero energy. */
    bool wf_ok = true;
    for (int wf = 0; wf < SDR_TX_WF_COUNT && wf_ok; wf++) {
        uint32_t n = 256U;
        uint32_t rate = 80U;
        if (wf == (int)SDR_TX_WF_LTE_CELL) { n = 5708U; rate = 40U; }
        else if (wf == (int)SDR_TX_WF_NR_SSB) { n = 11417U; rate = 40U; }
        uint32_t *buf = (uint32_t *)malloc(n * sizeof(uint32_t));
        if (buf == NULL) {
            wf_ok = false;
            break;
        }
        sdr_tx_params_t p = {
            .freq_mhz = 2437U,
            .waveform = (sdr_tx_waveform_t)wf,
            .tone_khz = 1000,
            .gain_step = 0U,
            .rate_msps = rate,
            .samples = n,
            .bursts = 1U,
            .shielded = false,
        };
        uint32_t crc = 0U;
        uint64_t energy = 0U;
        if (!fill_waveform(buf, &p, &crc) || crc == 0U) {
            wf_ok = false;
        } else {
            for (uint32_t i = 0U; i < n; i++) {
                int16_t iv = sdr_tx_unpack_i(buf[i]);
                int16_t qv = sdr_tx_unpack_q(buf[i]);
                if (iv < -511 || iv > 511 || qv < -511 || qv > 511) {
                    wf_ok = false;
                    break;
                }
                energy += (uint64_t)((int32_t)iv * (int32_t)iv + (int32_t)qv * (int32_t)qv);
            }
            if (energy == 0U) {
                wf_ok = false;
            }
        }
        free(buf);
    }
    out->waveforms_ok = wf_ok;

    /* 3. Fail-closed parameter checks (ZERO RF emitted). */
    const char *st = "";
    esp_err_t er = ESP_OK;

    sdr_tx_params_t p_oob = {
        .freq_mhz = 2140U, .waveform = SDR_TX_WF_CW, .tone_khz = 1000,
        .gain_step = 0U, .rate_msps = 80U, .samples = 256U, .bursts = 1U, .shielded = false,
    };
    out->oob_unshielded_rejected = !validate_params(&p_oob, &st, &er) &&
                                   strcmp(st, "shielded_required") == 0;

    sdr_tx_params_t p_4g = p_oob;
    p_4g.freq_mhz = 4000U; p_4g.shielded = true;
    out->hw_limit_4g_rejected = !validate_params(&p_4g, &st, &er) &&
                                strcmp(st, "freq_hw_limit") == 0;

    sdr_tx_params_t p_5g = p_oob;
    p_5g.freq_mhz = 5180U; p_5g.shielded = true;
    out->hw_limit_5g_rejected = !validate_params(&p_5g, &st, &er) &&
                                strcmp(st, "freq_hw_limit") == 0;

    sdr_tx_params_t p_gain = p_oob;
    p_gain.freq_mhz = 2437U; p_gain.gain_step = 7U;
    out->gain_cap_rejected = !validate_params(&p_gain, &st, &er) &&
                             strcmp(st, "gain_limit") == 0;

    /* Disarmed gate check (exact save/restore preserves armed, auto_arm, scope, reason). */
    fg_tx_gate_snapshot_t snap;
    fg_tx_gate_save(&snap);
    fg_tx_gate_disarm("selftest");
    sdr_tx_result_t tr;
    esp_err_t dr = sdr_tx_run(&p_gain, &tr);
    out->disarmed_rejected = (dr != ESP_OK) && !tr.ok &&
                             (strcmp(tr.step, "tx_gate") == 0 || strcmp(tr.step, "build_disabled") == 0);
    fg_tx_gate_restore(&snap);

    out->ok = out->pack_ok && out->waveforms_ok && out->disarmed_rejected &&
              out->oob_unshielded_rejected && out->hw_limit_4g_rejected &&
              out->hw_limit_5g_rejected && out->gain_cap_rejected;
    return out->ok;
}
