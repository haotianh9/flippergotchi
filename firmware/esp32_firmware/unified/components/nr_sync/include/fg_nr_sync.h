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

/* ---------- Clean-room 3GPP TS 38.212 §7.1/§5.3.1 & TS 38.211 §7.3.3 NR PBCH/MIB ---------- */
#define FG_NR_PBCH_PAYLOAD_BITS 32U
#define FG_NR_PBCH_CRC_BITS     24U
#define FG_NR_POLAR_K           56U
#define FG_NR_POLAR_N_LOG2      9U
#define FG_NR_POLAR_N           512U
#define FG_NR_PBCH_RM_BITS      864U
#define FG_NR_PBCH_QPSK_SYMS    432U

typedef struct {
    bool decoded;
    uint16_t sfn;                    /* 0..1023 */
    uint8_t scs_common_khz;          /* 15 or 30 */
    uint8_t ssb_subcarrier_offset;   /* 0..15 */
    uint8_t dmrs_type_a_pos;         /* 2 or 3 */
    uint8_t pdcch_cfg_sib1;          /* 0..255 */
    uint8_t cell_barred;             /* 0 or 1 */
    uint8_t intra_freq_reselection;  /* 0 or 1 */
    uint8_t half_frame;              /* 0 or 1 */
    uint8_t ssb_idx;                 /* 0..7 */
    uint8_t spare;                   /* 0..3 */
    uint8_t path_rank;               /* surviving SCL path rank */
} fg_nr_mib_result_t;

typedef struct {
    bool ok;
    bool mib0_ok;
    bool mib1_ok;
    bool mib2_ok;
    bool neg_pci_ok;
    bool neg_crc_ok;
    size_t scratch_bytes;
    int64_t elapsed_us;
} fg_nr_mib_selftest_t;

size_t fg_nr_mib_scratch_bytes(void);

bool fg_nr_mib_pack(uint16_t sfn, uint8_t scs_common_khz,
                    uint8_t ssb_subcarrier_offset, uint8_t dmrs_type_a_pos,
                    uint8_t pdcch_cfg_sib1, uint8_t cell_barred,
                    uint8_t intra_freq_reselection, uint8_t half_frame,
                    uint8_t ssb_idx, uint8_t spare,
                    uint8_t out_bits[FG_NR_PBCH_PAYLOAD_BITS]);

bool fg_nr_mib_unpack(const uint8_t bits[FG_NR_PBCH_PAYLOAD_BITS],
                      fg_nr_mib_result_t *out);

void fg_nr_pbch_encode(const uint8_t payload32[FG_NR_PBCH_PAYLOAD_BITS],
                       uint16_t pci,
                       float out_re[FG_NR_PBCH_QPSK_SYMS],
                       float out_im[FG_NR_PBCH_QPSK_SYMS]);

bool fg_nr_pbch_decode(const float syms_re[FG_NR_PBCH_QPSK_SYMS],
                       const float syms_im[FG_NR_PBCH_QPSK_SYMS],
                       uint16_t pci, float noise_var,
                       fg_phy_scratch_t *scratch, fg_nr_mib_result_t *out);

bool fg_nr_mib_selftest(fg_nr_mib_selftest_t *out);

typedef struct {
    bool ok;
    bool sync_ok;
    bool mib_ok;
    bool neg_ok;
    uint16_t pci;
    uint16_t sfn;
    uint8_t scs_common_khz;
    int64_t elapsed_us;
} fg_nr_e2e_selftest_t;

/* Extract & 1-tap equalize 432 PBCH QPSK symbols from NR SSB syms 1..3 after pss_idx. */
bool fg_nr_pbch_extract_ofdm(const float *sig_re, const float *sig_im, size_t n_sig,
                             uint32_t pss_idx, uint16_t pci,
                             float out_syms_re[FG_NR_PBCH_QPSK_SYMS],
                             float out_syms_im[FG_NR_PBCH_QPSK_SYMS],
                             float *noise_var_out, fg_phy_scratch_t *scratch);

/* Synthesize 4-symbol 3.84 MS/s NR SSB frame (PSS + PBCH + SSS/PBCH + PBCH = 1096 samples). */
bool fg_nr_ssb_gen_frame(uint16_t pci, uint16_t sfn, uint8_t scs_khz,
                         float *out_re, float *out_im,
                         float *work_re, float *work_im);

/* Full blind OFDM E2E selftest: synth 3.84 MS/s SSB -> PSS/SSS -> PBCH -> Polar MIB + noise. */
bool fg_nr_e2e_selftest(fg_nr_e2e_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_NR_SYNC_H_ */
