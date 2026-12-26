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
#define FG_LTE_SSS_NID1_MAX        168U
#define FG_LTE_SSS_MIN_CORR        0.45f
#define FG_LTE_SSS_SYM_STRIDE      (FG_LTE_PSS_FFT_LEN + FG_LTE_PSS_CP_LEN)

typedef struct {
    bool detected;
    uint8_t nid2;
    uint8_t root_u;
    uint32_t peak_index;
    float corr_mag;
    float papr_db;
} fg_lte_pss_result_t;

typedef struct {
    bool detected;
    uint16_t pci;            /* 0..503 = 3*nid1 + nid2 */
    uint8_t nid1;            /* 0..167 */
    uint8_t nid2;            /* 0..2 */
    uint8_t subframe;        /* 0 or 5 */
    float corr_mag;
} fg_lte_sss_result_t;

typedef struct {
    bool ok;
    bool nid0;
    bool nid1;
    bool nid2;
    bool neg_rejected;
    size_t scratch_bytes;
    int64_t elapsed_us;
} fg_lte_pss_selftest_t;

typedef struct {
    bool ok;
    bool pci0_ok;
    bool pci1_ok;
    bool pci2_ok;
    bool neg_rejected;
    uint16_t pci0_got;
    uint16_t pci1_got;
    uint16_t pci2_got;
    uint8_t sf0_got;
    uint8_t sf1_got;
    uint8_t sf2_got;
    size_t scratch_bytes;
    int64_t elapsed_us;
} fg_lte_cell_selftest_t;

/* Exact caller-owned scratch bytes required by fg_lte_rx_scan / detect. */
size_t fg_lte_rx_scratch_bytes(void);

/* Generate one 3GPP TS 36.211 §6.11.1.1 time-domain PSS symbol (FFT_LEN + cp_len). */
bool fg_lte_pss_gen_symbol(uint8_t nid2, uint32_t cp_len, bool unit_energy,
                           float *out_re, float *out_im,
                           float *work_re, float *work_im);

/* Generate one 3GPP TS 36.211 §6.11.2 time-domain SSS symbol (FFT_LEN + cp_len). */
bool fg_lte_sss_gen_symbol(uint8_t nid1, uint8_t nid2, uint8_t subframe,
                           uint32_t cp_len, float *out_re, float *out_im,
                           float *work_re, float *work_im);

/* Normalized matched-filter PSS correlator across N_ID^(2) in {0, 1, 2}. */
fg_phy_status_t fg_lte_pss_detect(const float *sig_re, const float *sig_im, size_t n_sig,
                                  fg_phy_scratch_t *scratch, fg_lte_pss_result_t *out);

/* Coherent PSS-aided LTE SSS detector recovering full 504 PCI + subframe 0/5. */
fg_phy_status_t fg_lte_sss_detect(const float *pss_re, const float *pss_im,
                                  const float *sss_re, const float *sss_im,
                                  uint8_t nid2, fg_phy_scratch_t *scratch,
                                  fg_lte_sss_result_t *out);

/* Deterministic on-device/offline selftest (nid2=0,1,2 + pure-noise negative control). */
bool fg_lte_pss_selftest(fg_lte_pss_selftest_t *out);

/* Deterministic PSS+SSS selftest (3 PCIs across nid2=0,1,2, sf=0/5 + noise control). */
bool fg_lte_cell_selftest(fg_lte_cell_selftest_t *out);

/* ---------- Clean-room 3GPP TS 36.212 §5.3.1 / TS 36.211 §6.6 LTE PBCH/MIB ---------- */
#define FG_LTE_MIB_BITS            24U
#define FG_LTE_MIB_CRC_BITS        16U
#define FG_LTE_MIB_INFO_BITS       40U
#define FG_LTE_MIB_CODED_BITS      120U
#define FG_LTE_PBCH_NORMAL_CP_BITS 1920U
#define FG_LTE_PBCH_FRAME_BITS     480U
#define FG_LTE_PBCH_FRAME_SYMS     240U
#define FG_LTE_PBCH_BURST_SYMS     960U

typedef struct {
    bool decoded;
    uint16_t dl_bw_x10_mhz;  /* {14, 30, 50, 100, 150, 200} */
    uint8_t dl_bw_code;      /* 0..5 */
    uint8_t phich_duration;  /* 0=normal, 1=extended */
    uint8_t phich_resource;  /* 0..3 */
    uint8_t sfn_msb8;        /* 0..255 */
    uint8_t tti_phase;       /* 0..3 */
    uint16_t sfn;            /* 0..1023 = (sfn_msb8 << 2) | tti_phase */
    uint8_t num_tx_ports;    /* 1, 2, or 4 */
    uint8_t passes_used;     /* 1..3 WAVA passes */
    uint16_t spare;          /* 10-bit spare */
} fg_lte_mib_result_t;

typedef struct {
    bool ok;
    bool mib0_ok;
    bool mib1_ok;
    bool mib2_ok;
    bool neg_pci_ok;
    bool neg_crc_ok;
    size_t scratch_bytes;
    int64_t elapsed_us;
} fg_lte_mib_selftest_t;

size_t fg_lte_mib_scratch_bytes(void);

bool fg_lte_mib_pack(uint16_t dl_bw_x10_mhz, uint8_t phich_duration,
                     uint8_t phich_resource, uint8_t sfn_msb8, uint16_t spare,
                     uint8_t out_bits[FG_LTE_MIB_BITS]);

bool fg_lte_mib_unpack(const uint8_t bits[FG_LTE_MIB_BITS], uint8_t tti_phase,
                       fg_lte_mib_result_t *out);

void fg_lte_pbch_encode(const uint8_t mib_bits[FG_LTE_MIB_BITS],
                        uint8_t num_tx_ports, uint16_t pci,
                        float out_re[FG_LTE_PBCH_BURST_SYMS],
                        float out_im[FG_LTE_PBCH_BURST_SYMS]);

bool fg_lte_pbch_decode(const float *syms_re, const float *syms_im, size_t n_syms,
                        uint16_t pci, float noise_var, int8_t fixed_tti_phase,
                        fg_phy_scratch_t *scratch, fg_lte_mib_result_t *out);

bool fg_lte_mib_selftest(fg_lte_mib_selftest_t *out);

typedef struct {
    bool ok;
    bool pss_ok;
    bool sss_ok;
    bool mib_ok;
    bool neg_ok;
    uint16_t pci;
    uint16_t sfn;
    uint16_t dl_bw_x10_mhz;
    int64_t elapsed_us;
} fg_lte_e2e_selftest_t;

/* Extract & 1-tap equalize 240 PBCH QPSK symbols from 4 OFDM symbols after pss_idx. */
bool fg_lte_pbch_extract_ofdm(const float *sig_re, const float *sig_im, size_t n_sig,
                              uint32_t pss_idx, uint16_t pci,
                              float out_syms_re[FG_LTE_PBCH_FRAME_SYMS],
                              float out_syms_im[FG_LTE_PBCH_FRAME_SYMS],
                              float *noise_var_out, fg_phy_scratch_t *scratch);

/* Full blind OFDM E2E selftest: synth 1.92 MS/s frame -> PSS -> SSS -> PBCH -> MIB + noise. */
bool fg_lte_e2e_selftest(fg_lte_e2e_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_LTE_PSS_H_ */
