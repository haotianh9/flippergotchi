/*
 * FlipperGotchi Radio OS — Clean-room 3GPP TS 38.211 §7.4.2.2/§7.4.2.3
 * 5G NR PSS & SSS detector (full 1008 PCI).
 *
 * Implements the narrow RX-only fg_phy_abi.h contract using shared fg_dsp.h
 * primitives and caller-owned scratch memory (zero static working arrays).
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_NR_SYNC_H_
#define FG_UNIFIED_NR_SYNC_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "fg_phy_abi.h"

#ifdef __cplusplus
extern "C" {
#endif

#define FG_NR_FFT_LEN         256U
#define FG_NR_CP_LEN          18U
#define FG_NR_SAMPLE_RATE_HZ  3840000U
#define FG_NR_SEQ_LEN         127U
#define FG_NR_NID1_MAX        336U
#define FG_NR_SSS_SYM_STRIDE  (2U * (FG_NR_FFT_LEN + FG_NR_CP_LEN)) /* SSB sym 0 -> sym 2 */
#define FG_NR_PSS_PAPR_DB     10.0f
#define FG_NR_PSS_MIN_CORR    0.35f
#define FG_NR_SSS_MIN_CORR    0.45f

typedef struct {
    bool detected;
    uint16_t pci;            /* 0..1007 = 3*nid1 + nid2 */
    uint16_t nid1;           /* 0..335 */
    uint8_t nid2;            /* 0..2 */
    uint32_t peak_index;
    float pss_corr;
    float pss_papr_db;
    float sss_corr;
} fg_nr_sync_result_t;

typedef struct {
    bool ok;
    bool pci0_ok;
    bool pci1_ok;
    bool pci2_ok;
    bool neg_rejected;
    uint16_t pci0_got;
    uint16_t pci1_got;
    uint16_t pci2_got;
    size_t scratch_bytes;
    int64_t elapsed_us;
} fg_nr_sync_selftest_t;

/* Exact caller-owned scratch bytes required by fg_nr_rx_scan / detect. */
size_t fg_nr_rx_scratch_bytes(void);

/* Coherent NR PSS+SSS search over full 1008 PCIs. */
fg_phy_status_t fg_nr_sync_detect(const float *sig_re, const float *sig_im, size_t n_sig,
                                  fg_phy_scratch_t *scratch, fg_nr_sync_result_t *out);

/* Deterministic selftest (3 PCIs across nid2=0,1,2 + noise negative control). */
bool fg_nr_sync_selftest(fg_nr_sync_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_NR_SYNC_H_ */
