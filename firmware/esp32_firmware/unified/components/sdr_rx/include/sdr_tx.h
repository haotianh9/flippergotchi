/*
 * FlipperGotchi Radio OS — Clean-room fail-closed ESP32-S3 SDR DAC TX adapter.
 *
 * Strictly gated by CONFIG_FG_LAB_TX_ENABLE + CONFIG_FG_LAB_SDR_TX_ENABLE and
 * runtime fg_tx_gate_check(FG_TX_SCOPE_SDR_TX). Hardware PLL locks across
 * 1842-2700 MHz only (4 GHz / 5 GHz bands are physically unsupported).
 *
 * Provenance / License Gate (docs/sdr_lte_integration_plan.md §8.13):
 * Uses undocumented ESP32-S3 MAC dump/DAC trigger register addresses and ROM/
 * librftest symbols documented by published ESPARGOS / NoModem findings.
 * Independent clean-room implementation; owner license review required before
 * external redistribution.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_SDR_TX_H_
#define FG_UNIFIED_SDR_TX_H_

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "radio_hal.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SDR_TX_FREQ_MIN_MHZ   1842U
#define SDR_TX_FREQ_MAX_MHZ   2700U
#define SDR_TX_ISM_MIN_MHZ    2402U
#define SDR_TX_ISM_MAX_MHZ    2480U
#define SDR_TX_ISM_MAX_GAIN   6U
#define SDR_TX_OOB_MAX_GAIN   3U
#define SDR_TX_SAMPLES_MIN    256U
#define SDR_TX_SAMPLES_MAX    16380U
#define SDR_TX_MAX_BURSTS     200U
#define SDR_TX_MAX_TOTAL_US   100000U
#define SDR_TX_PEAK_AMPLITUDE 360
#define SDR_TX_LTE_CELL_BB_LEN 274U
#define SDR_TX_NR_SSB_BB_LEN   1096U
#define SDR_TX_WF_COUNT        7

typedef enum {
    SDR_TX_WF_CW = 0,
    SDR_TX_WF_TWOTONE = 1,
    SDR_TX_WF_BPSK = 2,
    SDR_TX_WF_LTE_PSS = 3,
    SDR_TX_WF_NR_PSS = 4,
    SDR_TX_WF_LTE_CELL = 5,
    SDR_TX_WF_NR_SSB = 6,
} sdr_tx_waveform_t;

typedef struct {
    uint32_t freq_mhz;
    sdr_tx_waveform_t waveform;
    int32_t tone_khz;      /* -10000..10000 */
    uint32_t gain_step;    /* 0..6 ISM, 0..3 shielded OOB */
    uint32_t rate_msps;    /* 40 or 80 */
    uint32_t samples;      /* 256..16380 */
    uint32_t bursts;       /* 1..200 */
    bool shielded;
} sdr_tx_params_t;

typedef struct {
    bool ok;
    uint32_t lease_id;
    uint32_t freq_mhz;
    sdr_tx_waveform_t waveform;
    uint32_t gain_step;
    uint32_t rate_msps;
    uint32_t samples;
    uint32_t bursts_requested;
    uint32_t bursts_done;
    bool pll_ok;
    uint32_t crc32;
    int64_t tx_us;
    radio_guard_status_t guard;
    const char *step;
    const char *stop_reason;
    esp_err_t err;
} sdr_tx_result_t;

typedef struct {
    bool ok;
    bool pack_ok;
    bool waveforms_ok;
    bool disarmed_rejected;
    bool oob_unshielded_rejected;
    bool hw_limit_4g_rejected;
    bool hw_limit_5g_rejected;
    bool gain_cap_rejected;
} sdr_tx_selftest_t;

/* Pack signed 10-bit TX sample word (I: 9:0, Q: 19:10). */
static inline uint32_t sdr_tx_pack_iq10(int16_t i_val, int16_t q_val)
{
    uint32_t iu = ((uint32_t)(int32_t)i_val) & 0x3ffU;
    uint32_t qu = ((uint32_t)(int32_t)q_val) & 0x3ffU;
    return iu | (qu << 10);
}

static inline int16_t sdr_tx_unpack_i(uint32_t word)
{
    return (int16_t)((int32_t)(word << 22) >> 22);
}

static inline int16_t sdr_tx_unpack_q(uint32_t word)
{
    return (int16_t)((int32_t)(word << 12) >> 22);
}

const char *sdr_tx_waveform_name(sdr_tx_waveform_t wf);
bool sdr_tx_parse_waveform(const char *name, sdr_tx_waveform_t *out);

#if defined(CONFIG_FG_LAB_TX_ENABLE) && CONFIG_FG_LAB_TX_ENABLE && \
    defined(CONFIG_FG_LAB_SDR_TX_ENABLE) && CONFIG_FG_LAB_SDR_TX_ENABLE
esp_err_t sdr_tx_run(const sdr_tx_params_t *params, sdr_tx_result_t *out);
#else
#include <string.h>
static inline esp_err_t sdr_tx_run(const sdr_tx_params_t *params, sdr_tx_result_t *out)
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
    out->step = "build_disabled";
    out->stop_reason = "build_disabled";
    out->err = ESP_ERR_NOT_SUPPORTED;
    out->guard = radio_hal_check_guard(true);
    return out->err;
}
#endif
bool sdr_tx_selftest(sdr_tx_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_SDR_TX_H_ */
