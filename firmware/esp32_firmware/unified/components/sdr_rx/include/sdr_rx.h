/*
 * FlipperGotchi Radio OS — R2 minimal ESP32-S3 raw-IQ burst RX adapter.
 * Strictly receive-only: no DAC/TX playback or TX gain interfaces.
 *
 * Provenance / License Gate (§8.13):
 * Uses undocumented ESP32-S3 PHY/MAC dump-engine register addresses and ROM
 * symbols documented by ESPARGOS/esp-sdr (GPL-3.0-or-later) and NoModem
 * (AGPL-3.0-or-later). No upstream source files are copied here; licensing
 * compatibility with root MITNC-1.0 MUST be reviewed before any distribution.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_SDR_RX_H_
#define FG_UNIFIED_SDR_RX_H_

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "radio_hal.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SDR_RX_SAMPLES_MIN   256U
#define SDR_RX_SAMPLES_MAX   16380U
#define SDR_RX_FREQ_MIN_MHZ  1842U
#define SDR_RX_FREQ_MAX_MHZ  2700U
#define SDR_RX_GAIN_AUTO     (-1)
#define SDR_RX_GAIN_MAX      82

typedef struct {
    bool ok;
    uint32_t lease_id;
    uint32_t freq_mhz;
    uint32_t samples;
    uint32_t rate_msps;
    bool gain_manual;
    int32_t gain_code;
    bool pll_in_window;
    uint32_t crc32;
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
    uint32_t sentinel_hits;
    int64_t acquire_us;
    int64_t capture_us;
    int64_t release_us;
    radio_guard_status_t guard;
    const char *step;
    esp_err_t err;
} sdr_rx_result_t;

/* Callback invoked while the captured raw IQ words are valid in bank 0. */
typedef void (*sdr_rx_burst_cb_t)(const uint32_t *words, uint32_t count,
                                  int64_t capture_us, void *ctx);

/* Acquire SDR_RX lease, tune LO, capture one bounded raw-IQ burst into bank 0,
 * compute CRC32 + relative statistics, restore hardware state, and release lease. */
esp_err_t sdr_rx_run(uint32_t freq_mhz, uint32_t samples, uint32_t rate_msps,
                     int32_t gain_code, sdr_rx_result_t *out);

/* Same lease/capture/restore contract as sdr_rx_run(), invoking cb on raw words. */
esp_err_t sdr_rx_capture_cb(uint32_t freq_mhz, uint32_t samples, uint32_t rate_msps,
                            int32_t gain_code, sdr_rx_burst_cb_t cb, void *ctx,
                            sdr_rx_result_t *out);

/* Session helpers for multi-frame dwellings under a single SDR_RX lease. */
typedef struct {
    bool active;
    uint32_t lease_id;
    uint32_t freq_mhz;
    uint32_t rate_msps;
    int32_t gain_code;
    bool gain_manual;
    uint32_t applied_gain;
    uint32_t saved_dump_ctrl;
    uint32_t saved_dump_cfg;
    uint32_t saved_sram_usage;
    unsigned int saved_lo_reg;
    bool pll_in_window;
} sdr_rx_session_t;

esp_err_t sdr_rx_session_open(sdr_rx_session_t *sess, uint32_t freq_mhz,
                              uint32_t rate_msps, int32_t gain_code);
esp_err_t sdr_rx_session_capture(sdr_rx_session_t *sess, uint32_t samples,
                                 sdr_rx_burst_cb_t cb, void *ctx,
                                 int64_t *capture_us_out, uint32_t *sentinel_hits_out);
esp_err_t sdr_rx_session_close(sdr_rx_session_t *sess, bool ok, const char *reason,
                               radio_guard_status_t *guard_out);

/* Unpack signed 10-bit I/Q from one raw ESP32-S3 dump word (I: 19:10, Q: 9:0). */
static inline int16_t sdr_rx_unpack_i(uint32_t word)
{
    return (int16_t)((int32_t)(word << 12) >> 22);
}

static inline int16_t sdr_rx_unpack_q(uint32_t word)
{
    return (int16_t)((int32_t)(word << 22) >> 22);
}

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_SDR_RX_H_ */
