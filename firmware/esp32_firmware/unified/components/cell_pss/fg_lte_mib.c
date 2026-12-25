/*
 * FlipperGotchi Radio OS — Clean-room 3GPP TS 36.212 §5.3.1 / TS 36.211 §6.6
 * LTE PBCH/MIB encoder & 3-pass wrap-around soft-decision Viterbi (WAVA) decoder.
 *
 * Parity with analysis/lte_mib_vectors.py:
 * - 24-bit MIB ({14, 30, 50, 100, 150, 200} x 0.1 MHz, PHICH duration/resource,
 *   sfn_msb8 + 40 ms tti_phase -> 10-bit SFN, 10 spare bits).
 * - CRC-16 (0x11021) + TX-port XOR masks (1: 0x0000, 2: 0xFFFF, 4: 0x5555).
 * - Rate-1/3 K=7 TBCC (octal 133, 171, 165).
 * - 32x2 sub-block interleaver + circular-buffer rate matching (120 -> 1,920).
 * - Length-31 Gold scrambling (c_init = PCI, N_C = 1600) computed on-the-fly.
 * - QPSK + soft LLR demapping + 3-pass WAVA with blind TX-port CRC check.
 *
 * Zero static mutable working arrays: all work buffers live in caller scratch.
 * Strictly receive-only (encoder included solely for deterministic self-test).
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "fg_lte_pss.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "esp_timer.h"

#define MIB_CRC16_POLY   0x11021U
#define MIB_SUBBLOCK_C   32U
#define MIB_SUBBLOCK_R   2U
#define MIB_SUBBLOCK_SZ  64U
#define MIB_SUBBLOCK_PAD 24U
#define MIB_GOLD_NC      1600U
#define MIB_INV_SQRT2    0.70710678118654752440f
#define MIB_SQRT2        1.41421356237309504880f

static const uint16_t k_dl_bw_x10[6] = {14U, 30U, 50U, 100U, 150U, 200U};
static const uint16_t k_tx_port_masks[3] = {0x0000U, 0xFFFFU, 0x5555U};
static const uint8_t  k_tx_port_counts[3] = {1U, 2U, 4U};
/* TS 36.212 Table 5.1.4.2-1 inter-column permutation for C_subblock = 32. */
static const uint8_t k_inter_col_perm[32] = {
    1U, 17U, 9U, 25U, 5U, 21U, 13U, 29U,
    3U, 19U, 11U, 27U, 7U, 23U, 15U, 31U,
    0U, 16U, 8U, 24U, 4U, 20U, 12U, 28U,
    2U, 18U, 10U, 26U, 6U, 22U, 14U, 30U,
};

typedef struct {
    uint8_t  rm_perm[FG_LTE_MIB_CODED_BITS];
    uint8_t  prev_state[FG_LTE_MIB_INFO_BITS][64];
    uint8_t  prev_bit[FG_LTE_MIB_INFO_BITS][64];
    float    metrics[64];
    float    cur[64];
    float    nxt[64];
    float    c120_llr[FG_LTE_MIB_CODED_BITS];
    uint8_t  order[64];
} mib_decode_scratch_t;

typedef struct {
    mib_decode_scratch_t dec;
    float syms_re[FG_LTE_PBCH_BURST_SYMS];
    float syms_im[FG_LTE_PBCH_BURST_SYMS];
} mib_selftest_scratch_t;

size_t fg_lte_mib_scratch_bytes(void)
{
    return sizeof(mib_decode_scratch_t);
}

static uint8_t parity7(uint32_t v)
{
    return (uint8_t)(__builtin_popcount(v & 0x7FU) & 1);
}

static void build_rm_perm(uint8_t rm_perm[FG_LTE_MIB_CODED_BITS])
{
    uint32_t out_idx = 0U;
    for (uint32_t stream = 0U; stream < 3U; stream++) {
        uint32_t base = stream * FG_LTE_MIB_INFO_BITS;
        for (uint32_t c = 0U; c < MIB_SUBBLOCK_C; c++) {
            uint32_t col = k_inter_col_perm[c];
            for (uint32_t r = 0U; r < MIB_SUBBLOCK_R; r++) {
                uint32_t pos = r * MIB_SUBBLOCK_C + col;
                if (pos >= MIB_SUBBLOCK_PAD) {
                    rm_perm[out_idx++] = (uint8_t)(base + (pos - MIB_SUBBLOCK_PAD));
                }
            }
        }
    }
}

static uint16_t crc16_lte(const uint8_t bits[FG_LTE_MIB_BITS])
{
    uint32_t reg = 0U;
    for (uint32_t i = 0U; i < FG_LTE_MIB_BITS; i++) {
        reg = ((reg << 1) | (bits[i] & 1U)) & 0x1FFFFU;
        if ((reg & 0x10000U) != 0U) {
            reg ^= MIB_CRC16_POLY;
        }
    }
    for (uint32_t i = 0U; i < FG_LTE_MIB_CRC_BITS; i++) {
        reg = (reg << 1) & 0x1FFFFU;
        if ((reg & 0x10000U) != 0U) {
            reg ^= MIB_CRC16_POLY;
        }
    }
    return (uint16_t)(reg & 0xFFFFU);
}

static uint8_t check_pbch_crc_blind(const uint8_t block40[FG_LTE_MIB_INFO_BITS])
{
    uint16_t rx_crc = 0U;
    for (uint32_t i = 0U; i < FG_LTE_MIB_CRC_BITS; i++) {
        rx_crc = (uint16_t)((rx_crc << 1) | (block40[FG_LTE_MIB_BITS + i] & 1U));
    }
    uint16_t diff = (uint16_t)(crc16_lte(block40) ^ rx_crc);
    for (uint32_t i = 0U; i < 3U; i++) {
        if (diff == k_tx_port_masks[i]) {
            return k_tx_port_counts[i];
        }
    }
    return 0U;
}

static uint8_t gold_step(uint32_t *x1, uint32_t *x2)
{
    uint32_t b1 = (*x1) & 1U;
    uint32_t b2 = (*x2) & 1U;
    uint32_t n1 = ((*x1) ^ ((*x1) >> 3)) & 1U;
    uint32_t n2 = ((*x2) ^ ((*x2) >> 1) ^ ((*x2) >> 2) ^ ((*x2) >> 3)) & 1U;
    *x1 = ((*x1) >> 1) | (n1 << 30);
    *x2 = ((*x2) >> 1) | (n2 << 30);
    return (uint8_t)(b1 ^ b2);
}

static void gold_init(uint16_t pci, uint32_t skip, uint32_t *x1, uint32_t *x2)
{
    *x1 = 1U;
    *x2 = ((uint32_t)pci) & 0x7FFFFFFFU;
    uint32_t total = MIB_GOLD_NC + skip;
    for (uint32_t i = 0U; i < total; i++) {
        (void)gold_step(x1, x2);
    }
}

bool fg_lte_mib_pack(uint16_t dl_bw_x10_mhz, uint8_t phich_duration,
                     uint8_t phich_resource, uint8_t sfn_msb8, uint16_t spare,
                     uint8_t out_bits[FG_LTE_MIB_BITS])
{
    if (out_bits == NULL || phich_duration > 1U || phich_resource > 3U || spare > 0x3FFU) {
        return false;
    }
    int bw_code = -1;
    for (int i = 0; i < 6; i++) {
        if (k_dl_bw_x10[i] == dl_bw_x10_mhz) {
            bw_code = i;
            break;
        }
    }
    if (bw_code < 0) {
        return false;
    }
    uint32_t val = (((uint32_t)bw_code) << 21) |
                   (((uint32_t)phich_duration) << 20) |
                   (((uint32_t)phich_resource) << 18) |
                   (((uint32_t)sfn_msb8) << 10) |
                   ((uint32_t)spare);
    for (uint32_t i = 0U; i < FG_LTE_MIB_BITS; i++) {
        out_bits[i] = (uint8_t)((val >> (23U - i)) & 1U);
    }
    return true;
}

bool fg_lte_mib_unpack(const uint8_t bits[FG_LTE_MIB_BITS], uint8_t tti_phase,
                       fg_lte_mib_result_t *out)
{
    if (bits == NULL || out == NULL || tti_phase > 3U) {
        return false;
    }
    uint32_t val = 0U;
    for (uint32_t i = 0U; i < FG_LTE_MIB_BITS; i++) {
        val = (val << 1) | (bits[i] & 1U);
    }
    uint8_t bw_code = (uint8_t)((val >> 21) & 0x7U);
    if (bw_code >= 6U) {
        return false;
    }
    out->dl_bw_code = bw_code;
    out->dl_bw_x10_mhz = k_dl_bw_x10[bw_code];
    out->phich_duration = (uint8_t)((val >> 20) & 0x1U);
    out->phich_resource = (uint8_t)((val >> 18) & 0x3U);
    out->sfn_msb8 = (uint8_t)((val >> 10) & 0xFFU);
    out->spare = (uint16_t)(val & 0x3FFU);
    out->tti_phase = tti_phase;
    out->sfn = (uint16_t)((((uint16_t)out->sfn_msb8) << 2) | (uint16_t)tti_phase);
    return true;
}

void fg_lte_pbch_encode(const uint8_t mib_bits[FG_LTE_MIB_BITS],
                        uint8_t num_tx_ports, uint16_t pci,
                        float out_re[FG_LTE_PBCH_BURST_SYMS],
                        float out_im[FG_LTE_PBCH_BURST_SYMS])
{
    uint16_t mask = 0x0000U;
    if (num_tx_ports == 2U) {
        mask = 0xFFFFU;
    } else if (num_tx_ports == 4U) {
        mask = 0x5555U;
    }
    uint8_t block40[FG_LTE_MIB_INFO_BITS];
    memcpy(block40, mib_bits, FG_LTE_MIB_BITS);
    uint16_t crc_masked = (uint16_t)(crc16_lte(mib_bits) ^ mask);
    for (uint32_t i = 0U; i < FG_LTE_MIB_CRC_BITS; i++) {
        block40[FG_LTE_MIB_BITS + i] = (uint8_t)((crc_masked >> (15U - i)) & 1U);
    }

    /* Rate-1/3 K=7 TBCC: octal (133, 171, 165). */
    uint32_t state = 0U;
    for (uint32_t j = 0U; j < 6U; j++) {
        state = (state << 1) | (block40[FG_LTE_MIB_INFO_BITS - 1U - j] & 1U);
    }
    uint8_t coded120[FG_LTE_MIB_CODED_BITS];
    for (uint32_t i = 0U; i < FG_LTE_MIB_INFO_BITS; i++) {
        uint32_t reg7 = (((uint32_t)(block40[i] & 1U)) << 6) | state;
        coded120[i] = parity7(reg7 & 0133U);
        coded120[FG_LTE_MIB_INFO_BITS + i] = parity7(reg7 & 0171U);
        coded120[2U * FG_LTE_MIB_INFO_BITS + i] = parity7(reg7 & 0165U);
        state = (reg7 >> 1) & 0x3FU;
    }

    uint8_t rm_perm[FG_LTE_MIB_CODED_BITS];
    build_rm_perm(rm_perm);
    uint32_t x1 = 0U, x2 = 0U;
    gold_init(pci, 0U, &x1, &x2);

    for (uint32_t sym = 0U; sym < FG_LTE_PBCH_BURST_SYMS; sym++) {
        uint32_t i0 = 2U * sym;
        uint32_t i1 = i0 + 1U;
        uint8_t b0 = (uint8_t)(coded120[rm_perm[i0 % FG_LTE_MIB_CODED_BITS]] ^ gold_step(&x1, &x2));
        uint8_t b1 = (uint8_t)(coded120[rm_perm[i1 % FG_LTE_MIB_CODED_BITS]] ^ gold_step(&x1, &x2));
        out_re[sym] = (b0 == 0U ? 1.0f : -1.0f) * MIB_INV_SQRT2;
        out_im[sym] = (b1 == 0U ? 1.0f : -1.0f) * MIB_INV_SQRT2;
    }
}

static void wava_traceback(const mib_decode_scratch_t *ws, uint8_t end_state,
                           uint8_t *start_state_out,
                           uint8_t bits_out[FG_LTE_MIB_INFO_BITS])
{
    uint8_t s = end_state;
    for (int t = (int)FG_LTE_MIB_INFO_BITS - 1; t >= 0; t--) {
        bits_out[t] = ws->prev_bit[t][s];
        s = ws->prev_state[t][s];
    }
    *start_state_out = s;
}

static bool decode_tbcc_wava(mib_decode_scratch_t *ws, uint8_t *ports_out,
                             uint8_t *passes_out,
                             uint8_t bits_out[FG_LTE_MIB_INFO_BITS])
{
    const float *l0 = &ws->c120_llr[0];
    const float *l1 = &ws->c120_llr[FG_LTE_MIB_INFO_BITS];
    const float *l2 = &ws->c120_llr[2U * FG_LTE_MIB_INFO_BITS];

    memset(ws->metrics, 0, sizeof(ws->metrics));
    for (uint8_t pass = 1U; pass <= 3U; pass++) {
        memcpy(ws->cur, ws->metrics, sizeof(ws->cur));
        for (uint32_t t = 0U; t < FG_LTE_MIB_INFO_BITS; t++) {
            float a0 = l0[t];
            float a1 = l1[t];
            float a2 = l2[t];
            for (uint32_t ns = 0U; ns < 64U; ns++) {
                ws->nxt[ns] = -1e30f;
            }
            for (uint32_t s = 0U; s < 64U; s++) {
                float cs = ws->cur[s];
                for (uint32_t bit = 0U; bit < 2U; bit++) {
                    uint32_t reg7 = (bit << 6) | s;
                    uint32_t ns = (reg7 >> 1) & 0x3FU;
                    float b0 = (parity7(reg7 & 0133U) == 0U) ? 1.0f : -1.0f;
                    float b1 = (parity7(reg7 & 0171U) == 0U) ? 1.0f : -1.0f;
                    float b2 = (parity7(reg7 & 0165U) == 0U) ? 1.0f : -1.0f;
                    float m = cs + a0 * b0 + a1 * b1 + a2 * b2;
                    if (m > ws->nxt[ns]) {
                        ws->nxt[ns] = m;
                        ws->prev_state[t][ns] = (uint8_t)s;
                        ws->prev_bit[t][ns] = (uint8_t)bit;
                    }
                }
            }
            memcpy(ws->cur, ws->nxt, sizeof(ws->cur));
        }

        /* Sort end states descending by metric (64 items, simple insertion sort). */
        for (uint32_t i = 0U; i < 64U; i++) {
            ws->order[i] = (uint8_t)i;
        }
        for (uint32_t i = 1U; i < 64U; i++) {
            uint8_t key = ws->order[i];
            float kv = ws->cur[key];
            int j = (int)i - 1;
            while (j >= 0 && ws->cur[ws->order[j]] < kv) {
                ws->order[j + 1] = ws->order[j];
                j--;
            }
            ws->order[j + 1] = key;
        }

        for (uint32_t i = 0U; i < 64U; i++) {
            uint8_t end_s = ws->order[i];
            uint8_t start_s = 0U;
            uint8_t cand[FG_LTE_MIB_INFO_BITS];
            wava_traceback(ws, end_s, &start_s, cand);
            if (start_s == end_s) {
                uint8_t ports = check_pbch_crc_blind(cand);
                if (ports != 0U) {
                    *ports_out = ports;
                    *passes_out = pass;
                    memcpy(bits_out, cand, FG_LTE_MIB_INFO_BITS);
                    return true;
                }
            }
        }

        float max_m = ws->cur[ws->order[0]];
        for (uint32_t s = 0U; s < 64U; s++) {
            ws->metrics[s] = ws->cur[s] - max_m;
        }
    }
    return false;
}

bool fg_lte_pbch_decode(const float *syms_re, const float *syms_im, size_t n_syms,
                        uint16_t pci, float noise_var, int8_t fixed_tti_phase,
                        fg_phy_scratch_t *scratch, fg_lte_mib_result_t *out)
{
    if (syms_re == NULL || syms_im == NULL || scratch == NULL || scratch->ptr == NULL ||
        scratch->len_bytes < sizeof(mib_decode_scratch_t) || out == NULL || pci > 503U) {
        return false;
    }
    if (n_syms != FG_LTE_PBCH_BURST_SYMS && n_syms != FG_LTE_PBCH_FRAME_SYMS) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    mib_decode_scratch_t *ws = (mib_decode_scratch_t *)scratch->ptr;
    build_rm_perm(ws->rm_perm);

    float scale = (2.0f * MIB_SQRT2) / (noise_var > 1e-6f ? noise_var : 1e-6f);
    uint8_t ph_start = 0U;
    uint8_t ph_end = 0U;
    if (n_syms == FG_LTE_PBCH_BURST_SYMS) {
        ph_start = (fixed_tti_phase >= 0 && fixed_tti_phase <= 3) ? (uint8_t)fixed_tti_phase : 0U;
        ph_end = ph_start;
    } else {
        if (fixed_tti_phase >= 0 && fixed_tti_phase <= 3) {
            ph_start = (uint8_t)fixed_tti_phase;
            ph_end = ph_start;
        } else {
            ph_start = 0U;
            ph_end = 3U;
        }
    }

    for (uint8_t ph = ph_start; ph <= ph_end; ph++) {
        uint32_t offset = (n_syms == FG_LTE_PBCH_BURST_SYMS) ? 0U : ((uint32_t)ph * FG_LTE_PBCH_FRAME_BITS);
        uint32_t x1 = 0U, x2 = 0U;
        gold_init(pci, offset, &x1, &x2);
        memset(ws->c120_llr, 0, sizeof(ws->c120_llr));

        for (uint32_t s = 0U; s < (uint32_t)n_syms; s++) {
            float l_i = syms_re[s] * scale;
            float l_q = syms_im[s] * scale;
            if (gold_step(&x1, &x2) != 0U) l_i = -l_i;
            if (gold_step(&x1, &x2) != 0U) l_q = -l_q;
            uint32_t b0 = offset + 2U * s;
            uint32_t b1 = b0 + 1U;
            ws->c120_llr[ws->rm_perm[b0 % FG_LTE_MIB_CODED_BITS]] += l_i;
            ws->c120_llr[ws->rm_perm[b1 % FG_LTE_MIB_CODED_BITS]] += l_q;
        }

        uint8_t ports = 0U;
        uint8_t passes = 0U;
        uint8_t bits40[FG_LTE_MIB_INFO_BITS];
        if (decode_tbcc_wava(ws, &ports, &passes, bits40)) {
            if (fg_lte_mib_unpack(bits40, ph, out)) {
                out->decoded = true;
                out->num_tx_ports = ports;
                out->passes_used = passes;
                return true;
            }
        }
    }
    return false;
}

bool fg_lte_mib_selftest(fg_lte_mib_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    out->scratch_bytes = fg_lte_mib_scratch_bytes();

    mib_selftest_scratch_t *buf = (mib_selftest_scratch_t *)malloc(sizeof(mib_selftest_scratch_t));
    if (buf == NULL) {
        return false;
    }
    fg_phy_scratch_t scratch = {
        .ptr = (uint8_t *)&buf->dec,
        .len_bytes = sizeof(buf->dec),
        .align_bytes = 4U,
    };
    int64_t t0 = esp_timer_get_time();

    uint8_t mib_bits[FG_LTE_MIB_BITS];
    fg_lte_mib_result_t r;

    /* Case 0: 10 MHz, 2 TX, PCI 251, full 40 ms (960 syms). */
    (void)fg_lte_mib_pack(100U, 0U, 1U, 155U, 0U, mib_bits);
    fg_lte_pbch_encode(mib_bits, 2U, 251U, buf->syms_re, buf->syms_im);
    out->mib0_ok = fg_lte_pbch_decode(buf->syms_re, buf->syms_im, FG_LTE_PBCH_BURST_SYMS,
                                      251U, 0.25f, 0, &scratch, &r) &&
                   r.decoded && r.dl_bw_x10_mhz == 100U && r.num_tx_ports == 2U &&
                   r.phich_duration == 0U && r.phich_resource == 1U && r.sfn_msb8 == 155U;

    /* Negative control 1: wrong PCI (252 vs 251) on Case 0. */
    out->neg_pci_ok = !fg_lte_pbch_decode(buf->syms_re, buf->syms_im, FG_LTE_PBCH_BURST_SYMS,
                                          252U, 0.25f, 0, &scratch, &r);

    /* Negative control 2: 50% sign-inverted symbols on Case 0. */
    for (uint32_t i = 0U; i < FG_LTE_PBCH_BURST_SYMS; i += 2U) {
        buf->syms_re[i] = -buf->syms_re[i];
        buf->syms_im[i] = -buf->syms_im[i];
    }
    out->neg_crc_ok = !fg_lte_pbch_decode(buf->syms_re, buf->syms_im, FG_LTE_PBCH_BURST_SYMS,
                                          251U, 0.25f, 0, &scratch, &r);

    /* Case 1: 20 MHz, 4 TX, PCI 111, single 10 ms frame blind phase=3 -> SFN 311. */
    (void)fg_lte_mib_pack(200U, 0U, 2U, 77U, 0U, mib_bits);
    fg_lte_pbch_encode(mib_bits, 4U, 111U, buf->syms_re, buf->syms_im);
    const uint32_t p3_off = 3U * FG_LTE_PBCH_FRAME_SYMS;
    out->mib1_ok = fg_lte_pbch_decode(&buf->syms_re[p3_off], &buf->syms_im[p3_off],
                                      FG_LTE_PBCH_FRAME_SYMS, 111U, 0.25f, -1, &scratch, &r) &&
                   r.decoded && r.dl_bw_x10_mhz == 200U && r.num_tx_ports == 4U &&
                   r.tti_phase == 3U && r.sfn == ((77U << 2) | 3U);

    /* Case 2: 1.4 MHz, 1 TX, PCI 17, phich_dur=1, full 40 ms. */
    (void)fg_lte_mib_pack(14U, 1U, 0U, 42U, 0U, mib_bits);
    fg_lte_pbch_encode(mib_bits, 1U, 17U, buf->syms_re, buf->syms_im);
    out->mib2_ok = fg_lte_pbch_decode(buf->syms_re, buf->syms_im, FG_LTE_PBCH_BURST_SYMS,
                                      17U, 0.25f, 0, &scratch, &r) &&
                   r.decoded && r.dl_bw_x10_mhz == 14U && r.num_tx_ports == 1U &&
                   r.phich_duration == 1U && r.phich_resource == 0U && r.sfn_msb8 == 42U;

    out->elapsed_us = esp_timer_get_time() - t0;
    out->ok = out->mib0_ok && out->mib1_ok && out->mib2_ok && out->neg_pci_ok && out->neg_crc_ok;
    free(buf);
    return out->ok;
}
