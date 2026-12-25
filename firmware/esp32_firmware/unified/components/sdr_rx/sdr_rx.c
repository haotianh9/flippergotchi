/*
 * FlipperGotchi Radio OS — R2 minimal ESP32-S3 raw-IQ burst RX adapter.
 * Strictly receive-only: no TX/DAC entry points.
 *
 * Provenance / License Gate (docs/sdr_lte_integration_plan.md §8.13):
 * Hardware register layout and ESP32-S3 ROM/librftest RX symbols are based on
 * published hardware findings from ESPARGOS/esp-sdr (GPL-3.0-or-later) and
 * NoModem (AGPL-3.0-or-later). Independent implementation for R2 coexistence
 * feasibility only; owner license review is required before redistribution.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "sdr_rx.h"

#include <string.h>
#include "esp_phy_init.h"
#include "esp_private/periph_ctrl.h"
#include "esp_private/regi2c_ctrl.h"
#include "esp_rom_crc.h"
#include "esp_rom_sys.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "heap_memory_layout.h"
#include "soc/sensitive_reg.h"
#include "soc/soc.h"

/* Reserve all three 64 KiB S3 MAC dump banks (0x3fcb0000..0x3fce0000) from heap. */
SOC_RESERVE_MEMORY_REGION(RADIO_HAL_DUMP_BANK2_ADDR, RADIO_HAL_DUMP_END_ADDR, s3_rf_dump);

/* ESP32-S3 MAC dump engine registers & bit definitions. */
#define DUMP_CTRL_REG        0x60033d5cU
#define DUMP_CTRL_RUN        BIT(31)
#define DUMP_CTRL_TRIGGER    BIT(19)
#define DUMP_CTRL_DONE       BIT(18)
#define DUMP_CTRL_16MSPS     BIT(16)
#define DUMP_CTRL_40MSPS     BIT(15)
#define DUMP_CONFIG_REG      0x60033d90U
#define DUMP_CONFIG_IQ       0x000c2040U
#define DUMP_TIMEOUT_US      20000U
#define DUMP_SENTINEL        0xa5a0055aU

/* Bank 0 (0x3fcd0000) selection inside SENSITIVE_INTERNAL_SRAM_USAGE_3_REG. */
#define DUMP_USAGE_REG       SENSITIVE_INTERNAL_SRAM_USAGE_3_REG
#define DUMP_USAGE_MASK      SENSITIVE_INTERNAL_SRAM_MAC_DUMP_USAGE_M
#define DUMP_USAGE_BANK0_VAL (4U << SENSITIVE_INTERNAL_SRAM_MAC_DUMP_USAGE_S)

/* RF PLL / LO divider / AGC register constants (ESP32-S3). */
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
#define AGC_FORCE_REG        0x6001c02cU
#define AGC_DEFAULT_INDEX    40U
#define RX_SETTLE_US         3000U

/* ESP32-S3 vendor PHY / ROM / librftest RX symbols (no TX enable symbols). */
extern void rom_pbus_workmode(void);
extern void rom_pbus_xpd_rx_on(unsigned int en);
extern void rom_pbus_xpd_tx_off(void);
extern void rom_set_rxclk_en(unsigned int en);
extern void stop_tx_tone(unsigned int en);
extern void set_chanfreq(unsigned int mhz, unsigned int bw);
extern void set_rf_freq_offset(unsigned int xtal, unsigned int mhz, int khz);
extern unsigned int rom_chip_i2c_readReg(unsigned int block, unsigned int host, unsigned int reg);
extern void rom_chip_i2c_writeReg(unsigned int block, unsigned int host, unsigned int reg, unsigned int val);
extern void force_rx_gain(unsigned int force, unsigned int index, unsigned int bt);
/* Called ONLY with en=0 during RX setup to ensure forced TX is disabled. */
extern void force_txon_mode(unsigned int en, unsigned int mode, unsigned int ofs);

/* Required by Espressif librftest.a archive; no shell is exposed. */
int cmd_parse(char *cmd, char *name, int *argc, char **argv)
{
    (void)cmd;
    (void)name;
    (void)argc;
    (void)argv;
    return -1;
}

static bool is_wifi_channel_mhz(uint32_t mhz)
{
    return (mhz >= 2412U && mhz <= 2472U && ((mhz - 2412U) % 5U == 0U)) || (mhz == 2484U);
}

static uint32_t gain_hw_max(void)
{
    uint32_t max = (REG_READ(AGC_FORCE_REG) >> 8) & 0x7fU;
    return (max <= (uint32_t)SDR_RX_GAIN_MAX) ? max : (uint32_t)SDR_RX_GAIN_MAX;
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

static int16_t unpack_rx_i(uint32_t word)
{
    return (int16_t)((int32_t)(word << 12) >> 22);
}

static int16_t unpack_rx_q(uint32_t word)
{
    return (int16_t)((int32_t)(word << 22) >> 22);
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

static uint32_t rate_msps_to_bits(uint32_t rate_msps, bool *valid)
{
    if (rate_msps == 80U) {
        *valid = true;
        return 0U;
    }
    if (rate_msps == 40U) {
        *valid = true;
        return DUMP_CTRL_40MSPS;
    }
    if (rate_msps == 16U) {
        *valid = true;
        return DUMP_CTRL_16MSPS;
    }
    *valid = false;
    return 0U;
}

esp_err_t sdr_rx_session_open(sdr_rx_session_t *sess, uint32_t freq_mhz,
                              uint32_t rate_msps, int32_t gain_code)
{
    if (sess == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(sess, 0, sizeof(*sess));

    bool rate_ok = false;
    (void)rate_msps_to_bits(rate_msps, &rate_ok);
    if (!rate_ok || freq_mhz < SDR_RX_FREQ_MIN_MHZ || freq_mhz > SDR_RX_FREQ_MAX_MHZ ||
        gain_code < SDR_RX_GAIN_AUTO || gain_code > SDR_RX_GAIN_MAX) {
        return ESP_ERR_INVALID_ARG;
    }

    uint32_t lease_id = 0;
    esp_err_t err = radio_hal_acquire(RADIO_OWNER_SDR_RX, &lease_id, "SDR_RX");
    if (err != ESP_OK) {
        return err;
    }

    sess->lease_id = lease_id;
    sess->freq_mhz = freq_mhz;
    sess->rate_msps = rate_msps;
    sess->gain_manual = (gain_code >= 0);

    /* Power up the Wi-Fi RF domain / PHY directly (no esp_wifi_init). */
    esp_wifi_bt_power_domain_on();
    wifi_module_enable();
    esp_phy_enable(PHY_MODEM_WIFI);
    phy_wifi_enable_set(1);

    /* Snapshot registers we modify so release restores them cleanly. */
    sess->saved_dump_cfg = REG_READ(DUMP_CONFIG_REG);
    sess->saved_sram_usage = REG_READ(DUMP_USAGE_REG);
    regi2c_enter_critical();
    sess->saved_lo_reg = rom_chip_i2c_readReg(LO_DIV_BLOCK, LO_DIV_HOST, LO_DIV_REG);
    regi2c_exit_critical();

    /* Configure LO and receive-only baseband front-end. */
    tune_lo_mhz(freq_mhz);
    stop_tx_tone(1U);
    force_txon_mode(0U, 0U, 0U);
    rom_pbus_workmode();
    rom_pbus_xpd_tx_off();
    rom_pbus_xpd_rx_on(1U);
    rom_set_rxclk_en(1U);

    uint32_t max_g = gain_hw_max();
    uint32_t apply_g = sess->gain_manual ? ((uint32_t)gain_code <= max_g ? (uint32_t)gain_code : max_g)
                                         : (AGC_DEFAULT_INDEX <= max_g ? AGC_DEFAULT_INDEX : max_g);
    force_rx_gain(sess->gain_manual ? 1U : 0U, apply_g, 0U);
    sess->applied_gain = apply_g;
    sess->gain_code = sess->gain_manual ? (int32_t)apply_g : SDR_RX_GAIN_AUTO;

    lo_select_divided(freq_mhz < LO_DIV_BELOW_MHZ);
    esp_rom_delay_us(RX_SETTLE_US);
    sess->pll_in_window = rfpll_in_window();
    sess->active = true;
    return ESP_OK;
}

esp_err_t sdr_rx_session_capture(sdr_rx_session_t *sess, uint32_t samples,
                                 sdr_rx_burst_cb_t cb, void *ctx,
                                 int64_t *capture_us_out, uint32_t *sentinel_hits_out)
{
    if (sess == NULL || !sess->active) {
        return ESP_ERR_INVALID_STATE;
    }
    if (samples < SDR_RX_SAMPLES_MIN || samples > SDR_RX_SAMPLES_MAX) {
        return ESP_ERR_INVALID_ARG;
    }
    bool rate_ok = false;
    uint32_t rate_bits = rate_msps_to_bits(sess->rate_msps, &rate_ok);
    if (!rate_ok) {
        return ESP_ERR_INVALID_ARG;
    }

    volatile uint32_t *words = (volatile uint32_t *)RADIO_HAL_DUMP_BANK0_ADDR;
    for (uint32_t i = 0; i < samples; i++) {
        words[i] = DUMP_SENTINEL;
    }

    int64_t t_cap_start = esp_timer_get_time();
    REG_WRITE(DUMP_CTRL_REG, 0U);
    REG_WRITE(DUMP_CONFIG_REG, DUMP_CONFIG_IQ);
    REG_WRITE(DUMP_USAGE_REG, (sess->saved_sram_usage & ~DUMP_USAGE_MASK) | DUMP_USAGE_BANK0_VAL);

    uint32_t ctrl = DUMP_CTRL_RUN | rate_bits | (samples & 0x3fffU);
    REG_WRITE(DUMP_CTRL_REG, ctrl);
    REG_WRITE(DUMP_CTRL_REG, ctrl | DUMP_CTRL_TRIGGER);
    REG_WRITE(DUMP_CTRL_REG, ctrl);

    bool done = false;
    while (!done && (esp_timer_get_time() - t_cap_start) < (int64_t)DUMP_TIMEOUT_US) {
        done = (REG_READ(DUMP_CTRL_REG) & DUMP_CTRL_DONE) != 0U;
    }
    int64_t cap_us = esp_timer_get_time() - t_cap_start;

    /* Disarm dump engine immediately and restore register configuration. */
    REG_WRITE(DUMP_CTRL_REG, 0U);
    REG_WRITE(DUMP_CONFIG_REG, sess->saved_dump_cfg);
    REG_WRITE(DUMP_USAGE_REG, sess->saved_sram_usage);

    uint32_t sentinel_hits = 0U;
    for (uint32_t i = 0; i < samples; i++) {
        if (words[i] == DUMP_SENTINEL) {
            sentinel_hits++;
        }
    }
    if (capture_us_out != NULL) {
        *capture_us_out = cap_us;
    }
    if (sentinel_hits_out != NULL) {
        *sentinel_hits_out = sentinel_hits;
    }
    if (!done) {
        return ESP_ERR_TIMEOUT;
    }
    if (sentinel_hits > 0U) {
        return ESP_ERR_INVALID_RESPONSE;
    }
    if (cb != NULL) {
        cb((const uint32_t *)RADIO_HAL_DUMP_BANK0_ADDR, samples, cap_us, ctx);
    }
    return ESP_OK;
}

esp_err_t sdr_rx_session_close(sdr_rx_session_t *sess, bool ok, const char *reason,
                               radio_guard_status_t *guard_out)
{
    if (sess == NULL || !sess->active) {
        return ESP_ERR_INVALID_STATE;
    }
    force_rx_gain(0U, sess->applied_gain, 0U);
    regi2c_enter_critical();
    rom_chip_i2c_writeReg(LO_DIV_BLOCK, LO_DIV_HOST, LO_DIV_REG, sess->saved_lo_reg);
    regi2c_exit_critical();
    phy_wifi_enable_set(0U);
    esp_phy_disable(PHY_MODEM_WIFI);
    wifi_module_disable();
    esp_wifi_bt_power_domain_off();

    /* Check banks 1 & 2 BEFORE re-seeding bank 0 (which capture intentionally used). */
    radio_guard_status_t g = radio_hal_check_guard(false);
    /* Re-seed bank 0 canary so a subsequent WIFI_RX detects any overwrite. */
    radio_hal_seed_guard_canaries(true);
    if (guard_out != NULL) {
        *guard_out = g;
    }
    sess->active = false;
    return radio_hal_release(RADIO_OWNER_SDR_RX, ok, reason);
}

esp_err_t sdr_rx_capture_cb(uint32_t freq_mhz, uint32_t samples, uint32_t rate_msps,
                            int32_t gain_code, sdr_rx_burst_cb_t cb, void *ctx,
                            sdr_rx_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->freq_mhz = freq_mhz;
    out->samples = samples;
    out->rate_msps = rate_msps;
    out->gain_manual = (gain_code >= 0);
    out->gain_code = gain_code;
    out->step = "validate";

    bool rate_ok = false;
    (void)rate_msps_to_bits(rate_msps, &rate_ok);
    if (!rate_ok || freq_mhz < SDR_RX_FREQ_MIN_MHZ || freq_mhz > SDR_RX_FREQ_MAX_MHZ ||
        samples < SDR_RX_SAMPLES_MIN || samples > SDR_RX_SAMPLES_MAX ||
        gain_code < SDR_RX_GAIN_AUTO || gain_code > SDR_RX_GAIN_MAX) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }

    int64_t t_acq_start = esp_timer_get_time();
    sdr_rx_session_t sess;
    esp_err_t err = sdr_rx_session_open(&sess, freq_mhz, rate_msps, gain_code);
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->err = err;
        return err;
    }
    out->lease_id = sess.lease_id;
    out->gain_code = sess.gain_code;
    out->pll_in_window = sess.pll_in_window;
    out->acquire_us = esp_timer_get_time() - t_acq_start;

    int64_t cap_us = 0;
    uint32_t sentinel_hits = 0;
    err = sdr_rx_session_capture(&sess, samples, cb, ctx, &cap_us, &sentinel_hits);
    out->capture_us = cap_us;
    out->sentinel_hits = sentinel_hits;

    const char *step = "ok";
    if (err == ESP_ERR_TIMEOUT) {
        step = "dump_timeout";
    } else if (err == ESP_ERR_INVALID_RESPONSE) {
        step = "sentinel_left";
    } else if (err != ESP_OK) {
        step = "capture_err";
    }

    int64_t t_rel_start = esp_timer_get_time();
    (void)sdr_rx_session_close(&sess, err == ESP_OK, step, &out->guard);
    out->release_us = esp_timer_get_time() - t_rel_start;

    out->err = err;
    out->step = step;
    out->ok = (err == ESP_OK);
    return err;
}

static void stats_burst_cb(const uint32_t *ro, uint32_t samples, int64_t cap_us, void *ctx)
{
    (void)cap_us;
    sdr_rx_result_t *out = (sdr_rx_result_t *)ctx;
    out->crc32 = esp_rom_crc32_le(0U, (const uint8_t *)ro, samples * sizeof(uint32_t));

    double sum_i = 0.0;
    double sum_q = 0.0;
    double sum_i2 = 0.0;
    double sum_q2 = 0.0;
    int16_t i_min = 512;
    int16_t i_max = -512;
    int16_t q_min = 512;
    int16_t q_max = -512;
    uint32_t clipped = 0U;

    for (uint32_t k = 0; k < samples; k++) {
        int16_t iv = unpack_rx_i(ro[k]);
        int16_t qv = unpack_rx_q(ro[k]);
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
    double n = (double)samples;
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
}

esp_err_t sdr_rx_run(uint32_t freq_mhz, uint32_t samples, uint32_t rate_msps,
                     int32_t gain_code, sdr_rx_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    return sdr_rx_capture_cb(freq_mhz, samples, rate_msps, gain_code,
                             stats_burst_cb, out, out);
}
