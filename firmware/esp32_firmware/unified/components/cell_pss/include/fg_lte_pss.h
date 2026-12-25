/*
 * FlipperGotchi Radio OS — Clean-room 3GPP TS 36.211 §6.11.1.1 LTE PSS detector.
 *
 * Implements the narrow RX-only fg_phy_abi.h contract (PSS-only search) using
 * shared fg_dsp.h primitives and caller-owned scratch memory (zero static .bss).
 * Strictly receive-only; zero GPL/AGPL upstream code copied.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_LTE_PSS_H_
#define FG_UNIFIED_LTE_PSS_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "fg_phy_abi.h"

#ifdef __cplusplus
extern "C" {
#endif

#define FG_LTE_PSS_FFT_LEN         128U
#define FG_LTE_PSS_CP_LEN          9U
#define FG_LTE_PSS_SAMPLE_RATE_HZ  1920000U
#define FG_LTE_PSS_PAPR_THRESH_DB  12.0f
#define FG_LTE_PSS_MIN_CORR        0.35f

typedef struct {
    bool detected;
    uint8_t nid2;
    uint8_t root_u;
    uint32_t peak_index;
    float corr_mag;
    float papr_db;
} fg_lte_pss_result_t;

typedef struct {
    bool ok;
    bool nid0;
    bool nid1;
    bool nid2;
    bool neg_rejected;
    size_t scratch_bytes;
    int64_t elapsed_us;
} fg_lte_pss_selftest_t;

/* Exact caller-owned scratch bytes required by fg_lte_rx_scan / detect. */
size_t fg_lte_rx_scratch_bytes(void);

/* Generate one 3GPP TS 36.211 §6.11.1.1 time-domain PSS symbol (FFT_LEN + cp_len). */
bool fg_lte_pss_gen_symbol(uint8_t nid2, uint32_t cp_len, bool unit_energy,
                           float *out_re, float *out_im,
                           float *work_re, float *work_im);

/* Normalized matched-filter PSS correlator across N_ID^(2) in {0, 1, 2}. */
fg_phy_status_t fg_lte_pss_detect(const float *sig_re, const float *sig_im, size_t n_sig,
                                  fg_phy_scratch_t *scratch, fg_lte_pss_result_t *out);

/* Deterministic on-device/offline selftest (nid2=0,1,2 + pure-noise negative control). */
bool fg_lte_pss_selftest(fg_lte_pss_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_LTE_PSS_H_ */
