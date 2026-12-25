/*
 * FlipperGotchi Radio OS — Clean-room 3GPP TS 38.212 §7.1/§5.3.1 & TS 38.211 §7.3.3
 * 5G NR PBCH/MIB Polar encoder & min-sum CA-SCL (L=4) decoder with CRC-24C.
 *
 * Parity with analysis/nr_mib_vectors.py:
 * - 32-bit NR PBCH payload (24-bit MIB + 8-bit timing).
 * - G_bar payload interleaver (TS 38.212 Table 7.1.1-1).
 * - 1st length-31 Gold scrambling (c_init = PCI, N_C = 1600).
 * - CRC-24C (0x1B2B117, K = 32 + 24 = 56).
 * - Polar (N = 512, K = 56) using exact Table 5.3.1.2-1 sequence filtered to < 512.
 * - Sub-block interleaver J(n) (Table 5.4.1.1-1) + circular rate matching (512 -> 864).
 * - 2nd Gold scrambling (c_init = PCI) + QPSK (432 symbols).
 * - Min-sum CA-SCL (L = 4, double-buffered) with CRC-24C candidate selection.
 *
 * Zero static mutable working arrays: lookup tables are static const (.rodata)
 * and all decoder buffers live in caller-owned scratch (+0 B static .bss).
 * Strictly receive-only (encoder included solely for deterministic self-test).
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "fg_nr_sync.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "esp_timer.h"

#define NR_CRC24C_POLY  0x1B2B117U
#define NR_GOLD_NC      1600U
#define NR_SCL_L        4U
#define NR_INV_SQRT2    0.70710678118654752440f
#define NR_SQRT2        1.41421356237309504880f

/* TS 38.212 Table 7.1.1-1 PBCH payload interleaver G_bar (32 entries). */
static const uint8_t k_g_bar[32] = {
    16U, 23U, 18U, 17U,  8U, 30U, 10U,  6U,
    24U,  7U,  0U,  5U,  3U,  2U,  1U,  4U,
     9U, 11U, 12U, 13U, 14U, 15U, 19U, 20U,
    21U, 22U, 25U, 26U, 27U, 28U, 29U, 31U,
};

/* TS 38.212 Table 5.4.1.1-1 sub-block interleaver P(0..31). */
static const uint8_t k_subblock_perm32[32] = {
     0U,  1U,  2U,  4U,  3U,  5U,  6U,  7U,
     8U, 16U,  9U, 17U, 10U, 18U, 11U, 19U,
    12U, 20U, 13U, 21U, 14U, 22U, 15U, 23U,
    24U, 25U, 26U, 28U, 27U, 29U, 30U, 31U,
};

/* TS 38.212 Table 5.3.1.2-1 reliability sequence Q_0^{1024} filtered to < 512. */
static const uint16_t k_q512[512] = {
      0,   1,   2,   4,   8,  16,  32,   3,   5,  64,   9,   6,  17,  10,  18, 128,
     12,  33,  65,  20, 256,  34,  24,  36,   7, 129,  66,  11,  40,  68, 130,  19,
     13,  48,  14,  72, 257,  21, 132,  35, 258,  26,  80,  37,  25,  22, 136, 260,
    264,  38,  96,  67,  41, 144,  28,  69,  42,  49,  74, 272, 160, 288, 192,  70,
     44, 131,  81,  50,  73,  15, 320, 133,  52,  23, 134, 384,  76, 137,  82,  56,
     27,  97,  39, 259,  84, 138, 145, 261,  29,  43,  98,  88, 140,  30, 146,  71,
    262, 265, 161,  45, 100,  51, 148,  46,  75, 266, 273, 104, 162,  53, 193, 152,
     77, 164, 268, 274,  54,  83,  57, 112, 135,  78, 289, 194,  85, 276,  58, 168,
    139,  99,  86,  60, 280,  89, 290, 196, 141, 101, 147, 176, 142, 321,  31, 200,
     90, 292, 322, 263, 149, 102, 105, 304, 296, 163,  92,  47, 267, 385, 324, 208,
    386, 150, 153, 165, 106,  55, 328, 113, 154,  79, 269, 108, 224, 166, 195, 270,
    275, 291,  59, 169, 114, 277, 156,  87, 197, 116, 170,  61, 281, 278, 177, 293,
    388,  91, 198, 172, 120, 201, 336,  62, 282, 143, 103, 178, 294,  93, 202, 323,
    392, 297, 107, 180, 151, 209, 284,  94, 204, 298, 400, 352, 325, 155, 210, 305,
    300, 109, 184, 115, 167, 225, 326, 306, 157, 329, 110, 117, 212, 171, 330, 226,
    387, 308, 216, 416, 271, 279, 158, 337, 118, 332, 389, 173, 121, 199, 179, 228,
    338, 312, 390, 174, 393, 283, 122, 448, 353, 203,  63, 340, 394, 181, 295, 285,
    232, 124, 205, 182, 286, 299, 354, 211, 401, 185, 396, 344, 240, 206,  95, 327,
    402, 356, 307, 301, 417, 213, 186, 404, 227, 418, 302, 360, 111, 331, 214, 309,
    188, 449, 217, 408, 229, 159, 420, 310, 333, 119, 339, 218, 368, 230, 391, 313,
    450, 334, 233, 175, 123, 341, 220, 314, 424, 395, 355, 287, 183, 234, 125, 342,
    316, 241, 345, 452, 397, 403, 207, 432, 357, 187, 236, 126, 242, 398, 346, 456,
    358, 405, 303, 244, 189, 361, 215, 348, 419, 406, 464, 362, 409, 219, 311, 421,
    410, 231, 248, 369, 190, 364, 335, 480, 315, 221, 370, 422, 425, 451, 235, 412,
    343, 372, 317, 222, 426, 453, 237, 433, 347, 243, 454, 318, 376, 428, 238, 359,
    457, 399, 434, 349, 245, 458, 363, 127, 191, 407, 436, 465, 246, 350, 460, 249,
    411, 365, 440, 374, 423, 466, 250, 371, 481, 413, 366, 468, 429, 252, 373, 482,
    427, 414, 223, 472, 455, 377, 435, 319, 484, 430, 488, 239, 378, 459, 437, 380,
    461, 496, 351, 467, 438, 251, 462, 442, 441, 469, 247, 367, 253, 375, 444, 470,
    483, 415, 485, 473, 474, 254, 379, 431, 489, 486, 476, 439, 490, 463, 381, 497,
    492, 443, 382, 498, 445, 471, 500, 446, 475, 487, 504, 255, 477, 491, 478, 383,
    493, 499, 502, 494, 501, 447, 505, 506, 479, 508, 495, 503, 507, 509, 510, 511,
};

typedef struct {
    float   llrs[511];       /* levels 0..8 packed at offset (1<<lvl)-1; lvl 9 is shared */
    uint8_t bits[10][64];    /* bit-packed partial sums (512 bits per level) */
    uint8_t info[FG_NR_POLAR_K];
    float   pm;
    uint8_t info_len;
} scl_path_t;

typedef struct {
    uint8_t    is_info[64];  /* bitset of K=56 information positions inside 0..511 */
    float      llrs512[FG_NR_POLAR_N];
    scl_path_t bank[2][NR_SCL_L];
} nr_mib_scratch_t;

typedef struct {
    nr_mib_scratch_t dec;
    float syms_re[FG_NR_PBCH_QPSK_SYMS];
    float syms_im[FG_NR_PBCH_QPSK_SYMS];
} nr_mib_selftest_scratch_t;

size_t fg_nr_mib_scratch_bytes(void)
{
    return sizeof(nr_mib_scratch_t);
}

static inline uint8_t bit_get(const uint8_t *arr, uint32_t idx)
{
    return (uint8_t)((arr[idx >> 3] >> (idx & 7U)) & 1U);
}

static inline void bit_set(uint8_t *arr, uint32_t idx, uint8_t val)
{
    uint8_t mask = (uint8_t)(1U << (idx & 7U));
    if (val != 0U) {
        arr[idx >> 3] |= mask;
    } else {
        arr[idx >> 3] &= (uint8_t)(~mask);
    }
}

static inline uint16_t j_map_512(uint32_t n)
{
    return (uint16_t)((uint32_t)k_subblock_perm32[n >> 4] * 16U + (n & 15U));
}

static void build_is_info_mask(uint8_t mask[64])
{
    memset(mask, 0, 64);
    for (uint32_t i = FG_NR_POLAR_N - FG_NR_POLAR_K; i < FG_NR_POLAR_N; i++) {
        bit_set(mask, k_q512[i], 1U);
    }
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

static void gold_init(uint16_t pci, uint32_t *x1, uint32_t *x2)
{
    *x1 = 1U;
    *x2 = ((uint32_t)pci) & 0x7FFFFFFFU;
    for (uint32_t i = 0U; i < NR_GOLD_NC; i++) {
        (void)gold_step(x1, x2);
    }
}

static uint32_t crc24c(const uint8_t bits[FG_NR_PBCH_PAYLOAD_BITS])
{
    uint32_t reg = 0U;
    for (uint32_t i = 0U; i < FG_NR_PBCH_PAYLOAD_BITS; i++) {
        reg = ((reg << 1) | (bits[i] & 1U)) & 0x1FFFFFFU;
        if ((reg & 0x1000000U) != 0U) {
            reg ^= NR_CRC24C_POLY;
        }
    }
    for (uint32_t i = 0U; i < FG_NR_PBCH_CRC_BITS; i++) {
        reg = (reg << 1) & 0x1FFFFFFU;
        if ((reg & 0x1000000U) != 0U) {
            reg ^= NR_CRC24C_POLY;
        }
    }
    return reg & 0xFFFFFFU;
}

static bool check_crc24c(const uint8_t bits56[FG_NR_POLAR_K])
{
    uint32_t exp = crc24c(bits56);
    uint32_t rx = 0U;
    for (uint32_t i = 0U; i < FG_NR_PBCH_CRC_BITS; i++) {
        rx = (rx << 1) | (bits56[FG_NR_PBCH_PAYLOAD_BITS + i] & 1U);
    }
    return rx == exp;
}

bool fg_nr_mib_pack(uint16_t sfn, uint8_t scs_common_khz,
                    uint8_t ssb_subcarrier_offset, uint8_t dmrs_type_a_pos,
                    uint8_t pdcch_cfg_sib1, uint8_t cell_barred,
                    uint8_t intra_freq_reselection, uint8_t half_frame,
                    uint8_t ssb_idx, uint8_t spare,
                    uint8_t out_bits[FG_NR_PBCH_PAYLOAD_BITS])
{
    if (out_bits == NULL || sfn > 1023U || (scs_common_khz != 15U && scs_common_khz != 30U) ||
        ssb_subcarrier_offset > 15U || (dmrs_type_a_pos != 2U && dmrs_type_a_pos != 3U) ||
        cell_barred > 1U || intra_freq_reselection > 1U || half_frame > 1U ||
        ssb_idx > 7U || spare > 3U) {
        return false;
    }
    uint32_t sfn_msb6 = (uint32_t)((sfn >> 4) & 0x3FU);
    uint32_t sfn_lsb4 = (uint32_t)(sfn & 0x0FU);
    uint32_t scs_bit = (scs_common_khz == 15U) ? 0U : 1U;
    uint32_t dmrs_bit = (dmrs_type_a_pos == 2U) ? 0U : 1U;

    uint32_t mib24 = (sfn_msb6 << 18) | (scs_bit << 17) |
                     (((uint32_t)ssb_subcarrier_offset) << 13) | (dmrs_bit << 12) |
                     (((uint32_t)pdcch_cfg_sib1) << 4) |
                     (((uint32_t)cell_barred) << 3) |
                     (((uint32_t)intra_freq_reselection) << 2) | (uint32_t)spare;
    uint32_t timing8 = (sfn_lsb4 << 4) | (((uint32_t)half_frame) << 3) | (uint32_t)ssb_idx;
    uint32_t val = (mib24 << 8) | timing8;
    for (uint32_t i = 0U; i < FG_NR_PBCH_PAYLOAD_BITS; i++) {
        out_bits[i] = (uint8_t)((val >> (31U - i)) & 1U);
    }
    return true;
}

bool fg_nr_mib_unpack(const uint8_t bits[FG_NR_PBCH_PAYLOAD_BITS],
                      fg_nr_mib_result_t *out)
{
    if (bits == NULL || out == NULL) {
        return false;
    }
    uint32_t val = 0U;
    for (uint32_t i = 0U; i < FG_NR_PBCH_PAYLOAD_BITS; i++) {
        val = (val << 1) | (bits[i] & 1U);
    }
    uint32_t mib24 = (val >> 8) & 0xFFFFFFU;
    uint32_t timing8 = val & 0xFFU;
    uint16_t sfn_msb6 = (uint16_t)((mib24 >> 18) & 0x3FU);
    uint16_t sfn_lsb4 = (uint16_t)((timing8 >> 4) & 0x0FU);
    out->sfn = (uint16_t)((sfn_msb6 << 4) | sfn_lsb4);
    out->scs_common_khz = ((mib24 >> 17) & 1U) == 0U ? 15U : 30U;
    out->ssb_subcarrier_offset = (uint8_t)((mib24 >> 13) & 0x0FU);
    out->dmrs_type_a_pos = ((mib24 >> 12) & 1U) == 0U ? 2U : 3U;
    out->pdcch_cfg_sib1 = (uint8_t)((mib24 >> 4) & 0xFFU);
    out->cell_barred = (uint8_t)((mib24 >> 3) & 1U);
    out->intra_freq_reselection = (uint8_t)((mib24 >> 2) & 1U);
    out->spare = (uint8_t)(mib24 & 0x3U);
    out->half_frame = (uint8_t)((timing8 >> 3) & 1U);
    out->ssb_idx = (uint8_t)(timing8 & 0x7U);
    return true;
}

void fg_nr_pbch_encode(const uint8_t payload32[FG_NR_PBCH_PAYLOAD_BITS],
                       uint16_t pci,
                       float out_re[FG_NR_PBCH_QPSK_SYMS],
                       float out_im[FG_NR_PBCH_QPSK_SYMS])
{
    uint32_t x1 = 0U, x2 = 0U;
    gold_init(pci, &x1, &x2);
    uint8_t bits56[FG_NR_POLAR_K];
    for (uint32_t i = 0U; i < FG_NR_PBCH_PAYLOAD_BITS; i++) {
        bits56[i] = (uint8_t)((payload32[k_g_bar[i]] ^ gold_step(&x1, &x2)) & 1U);
    }
    uint32_t crc = crc24c(bits56);
    for (uint32_t i = 0U; i < FG_NR_PBCH_CRC_BITS; i++) {
        bits56[FG_NR_PBCH_PAYLOAD_BITS + i] = (uint8_t)((crc >> (23U - i)) & 1U);
    }

    uint8_t is_info[64];
    build_is_info_mask(is_info);
    uint8_t d512[FG_NR_POLAR_N];
    memset(d512, 0, sizeof(d512));
    uint32_t k_idx = 0U;
    for (uint32_t i = 0U; i < FG_NR_POLAR_N; i++) {
        if (bit_get(is_info, i) != 0U) {
            d512[i] = bits56[k_idx++];
        }
    }
    /* In-place butterfly polar transform u * G_512 (mod 2). */
    for (uint32_t step = 2U; step <= FG_NR_POLAR_N; step <<= 1) {
        uint32_t half = step >> 1;
        for (uint32_t start = 0U; start < FG_NR_POLAR_N; start += step) {
            for (uint32_t i = 0U; i < half; i++) {
                d512[start + i] ^= d512[start + i + half];
            }
        }
    }

    gold_init(pci, &x1, &x2);
    for (uint32_t s = 0U; s < FG_NR_PBCH_QPSK_SYMS; s++) {
        uint32_t k0 = (2U * s) & (FG_NR_POLAR_N - 1U);
        uint32_t k1 = (2U * s + 1U) & (FG_NR_POLAR_N - 1U);
        uint8_t b0 = (uint8_t)(d512[j_map_512(k0)] ^ gold_step(&x1, &x2));
        uint8_t b1 = (uint8_t)(d512[j_map_512(k1)] ^ gold_step(&x1, &x2));
        out_re[s] = (b0 == 0U ? 1.0f : -1.0f) * NR_INV_SQRT2;
        out_im[s] = (b1 == 0U ? 1.0f : -1.0f) * NR_INV_SQRT2;
    }
}

static inline float f_minsum(float a, float b)
{
    float aa = fabsf(a);
    float ab = fabsf(b);
    float mag = (aa < ab) ? aa : ab;
    return ((a < 0.0f) ^ (b < 0.0f)) ? -mag : mag;
}

static inline float *path_lvl_llrs(scl_path_t *p, const float *llrs512, uint32_t lvl)
{
    return (lvl == FG_NR_POLAR_N_LOG2) ? (float *)llrs512 : &p->llrs[(1U << lvl) - 1U];
}

static float scl_descend_llr(scl_path_t *p, const float *llrs512, uint32_t leaf)
{
    if (leaf == 0U) {
        for (int lvl = (int)FG_NR_POLAR_N_LOG2 - 1; lvl >= 0; lvl--) {
            uint32_t half = 1U << (uint32_t)lvl;
            const float *parent = path_lvl_llrs(p, llrs512, (uint32_t)lvl + 1U);
            float *child = path_lvl_llrs(p, llrs512, (uint32_t)lvl);
            for (uint32_t i = 0U; i < half; i++) {
                child[i] = f_minsum(parent[i], parent[i + half]);
            }
        }
        return p->llrs[0];
    }
    uint32_t tz = (uint32_t)__builtin_ctz(leaf);
    uint32_t half = 1U << tz;
    const float *parent = path_lvl_llrs(p, llrs512, tz + 1U);
    float *child = path_lvl_llrs(p, llrs512, tz);
    uint32_t left_start = leaf - half;
    for (uint32_t i = 0U; i < half; i++) {
        uint8_t u = bit_get(p->bits[tz], left_start + i);
        child[i] = (u != 0U) ? (parent[i + half] - parent[i]) : (parent[i + half] + parent[i]);
    }
    for (int lvl = (int)tz - 1; lvl >= 0; lvl--) {
        uint32_t h = 1U << (uint32_t)lvl;
        const float *par = path_lvl_llrs(p, llrs512, (uint32_t)lvl + 1U);
        float *ch = path_lvl_llrs(p, llrs512, (uint32_t)lvl);
        for (uint32_t i = 0U; i < h; i++) {
            ch[i] = f_minsum(par[i], par[i + h]);
        }
    }
    return p->llrs[0];
}

static void scl_assign_bit(scl_path_t *p, uint32_t leaf, uint8_t bit)
{
    bit_set(p->bits[0], leaf, bit);
    uint32_t lvl = 0U;
    uint32_t idx = leaf;
    while ((idx & 1U) != 0U && lvl < FG_NR_POLAR_N_LOG2) {
        uint32_t half = 1U << lvl;
        uint32_t right_start = idx * half;
        uint32_t left_start = right_start - half;
        for (uint32_t i = 0U; i < half; i++) {
            uint8_t lb = bit_get(p->bits[lvl], left_start + i);
            uint8_t rb = bit_get(p->bits[lvl], right_start + i);
            bit_set(p->bits[lvl + 1U], left_start + i, (uint8_t)(lb ^ rb));
            bit_set(p->bits[lvl + 1U], right_start + i, rb);
        }
        lvl++;
        idx >>= 1;
    }
}

typedef struct {
    uint8_t src;
    uint8_t bit;
    float   pm;
} scl_cand_t;

bool fg_nr_pbch_decode(const float syms_re[FG_NR_PBCH_QPSK_SYMS],
                       const float syms_im[FG_NR_PBCH_QPSK_SYMS],
                       uint16_t pci, float noise_var,
                       fg_phy_scratch_t *scratch, fg_nr_mib_result_t *out)
{
    if (syms_re == NULL || syms_im == NULL || scratch == NULL || scratch->ptr == NULL ||
        scratch->len_bytes < sizeof(nr_mib_scratch_t) || out == NULL || pci > 1007U) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    nr_mib_scratch_t *ws = (nr_mib_scratch_t *)scratch->ptr;
    build_is_info_mask(ws->is_info);

    float scale = (2.0f * NR_SQRT2) / (noise_var > 1e-6f ? noise_var : 1e-6f);
    memset(ws->llrs512, 0, sizeof(ws->llrs512));

    uint32_t x1 = 0U, x2 = 0U;
    gold_init(pci, &x1, &x2);
    for (uint32_t s = 0U; s < FG_NR_PBCH_QPSK_SYMS; s++) {
        float l0 = syms_re[s] * scale;
        float l1 = syms_im[s] * scale;
        if (gold_step(&x1, &x2) != 0U) l0 = -l0;
        if (gold_step(&x1, &x2) != 0U) l1 = -l1;
        ws->llrs512[j_map_512((2U * s) & (FG_NR_POLAR_N - 1U))] += l0;
        ws->llrs512[j_map_512((2U * s + 1U) & (FG_NR_POLAR_N - 1U))] += l1;
    }

    uint32_t cur_bank = 0U;
    uint32_t n_paths = 1U;
    memset(&ws->bank[0][0], 0, sizeof(scl_path_t));

    for (uint32_t leaf = 0U; leaf < FG_NR_POLAR_N; leaf++) {
        scl_path_t *cur = ws->bank[cur_bank];
        if (bit_get(ws->is_info, leaf) == 0U) {
            for (uint32_t pi = 0U; pi < n_paths; pi++) {
                float l = scl_descend_llr(&cur[pi], ws->llrs512, leaf);
                if (l < 0.0f) {
                    cur[pi].pm += -l;
                }
                scl_assign_bit(&cur[pi], leaf, 0U);
            }
        } else {
            scl_cand_t cands[2U * NR_SCL_L];
            uint32_t nc = 0U;
            for (uint32_t pi = 0U; pi < n_paths; pi++) {
                float l = scl_descend_llr(&cur[pi], ws->llrs512, leaf);
                cands[nc].src = (uint8_t)pi;
                cands[nc].bit = 0U;
                cands[nc].pm = cur[pi].pm + (l < 0.0f ? -l : 0.0f);
                nc++;
                cands[nc].src = (uint8_t)pi;
                cands[nc].bit = 1U;
                cands[nc].pm = cur[pi].pm + (l >= 0.0f ? l : 0.0f);
                nc++;
            }
            /* Insertion sort ascending by path metric (<= 8 entries). */
            for (uint32_t i = 1U; i < nc; i++) {
                scl_cand_t key = cands[i];
                int j = (int)i - 1;
                while (j >= 0 && cands[j].pm > key.pm) {
                    cands[j + 1] = cands[j];
                    j--;
                }
                cands[j + 1] = key;
            }
            uint32_t keep = (nc < NR_SCL_L) ? nc : NR_SCL_L;
            uint32_t nxt_bank = cur_bank ^ 1U;
            scl_path_t *nxt = ws->bank[nxt_bank];
            for (uint32_t k = 0U; k < keep; k++) {
                nxt[k] = cur[cands[k].src];
                nxt[k].pm = cands[k].pm;
                nxt[k].info[nxt[k].info_len++] = cands[k].bit;
                scl_assign_bit(&nxt[k], leaf, cands[k].bit);
            }
            cur_bank = nxt_bank;
            n_paths = keep;
        }
    }

    scl_path_t *final_p = ws->bank[cur_bank];
    for (uint32_t k = 0U; k < n_paths; k++) {
        if (final_p[k].info_len == FG_NR_POLAR_K && check_crc24c(final_p[k].info)) {
            gold_init(pci, &x1, &x2);
            uint8_t payload32[FG_NR_PBCH_PAYLOAD_BITS];
            for (uint32_t i = 0U; i < FG_NR_PBCH_PAYLOAD_BITS; i++) {
                payload32[k_g_bar[i]] = (uint8_t)((final_p[k].info[i] ^ gold_step(&x1, &x2)) & 1U);
            }
            if (fg_nr_mib_unpack(payload32, out)) {
                out->decoded = true;
                out->path_rank = (uint8_t)k;
                return true;
            }
        }
    }
    return false;
}

bool fg_nr_mib_selftest(fg_nr_mib_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    out->scratch_bytes = fg_nr_mib_scratch_bytes();

    nr_mib_selftest_scratch_t *buf =
        (nr_mib_selftest_scratch_t *)malloc(sizeof(nr_mib_selftest_scratch_t));
    if (buf == NULL) {
        return false;
    }
    fg_phy_scratch_t scratch = {
        .ptr = (uint8_t *)&buf->dec,
        .len_bytes = sizeof(buf->dec),
        .align_bytes = 4U,
    };
    int64_t t0 = esp_timer_get_time();

    uint8_t p32[FG_NR_PBCH_PAYLOAD_BITS];
    fg_nr_mib_result_t r;

    /* Case 0: 30 kHz, PCI 502, SFN 513, SSB 5. */
    (void)fg_nr_mib_pack(513U, 30U, 12U, 3U, 134U, 1U, 0U, 1U, 5U, 0U, p32);
    fg_nr_pbch_encode(p32, 502U, buf->syms_re, buf->syms_im);
    out->mib0_ok = fg_nr_pbch_decode(buf->syms_re, buf->syms_im, 502U, 0.25f, &scratch, &r) &&
                   r.decoded && r.sfn == 513U && r.scs_common_khz == 30U &&
                   r.ssb_subcarrier_offset == 12U && r.dmrs_type_a_pos == 3U &&
                   r.pdcch_cfg_sib1 == 134U && r.cell_barred == 1U &&
                   r.half_frame == 1U && r.ssb_idx == 5U;

    /* Negative control 1: wrong PCI (503 vs 502). */
    out->neg_pci_ok = !fg_nr_pbch_decode(buf->syms_re, buf->syms_im, 503U, 0.25f, &scratch, &r);

    /* Negative control 2: 50% sign inversions. */
    for (uint32_t i = 0U; i < FG_NR_PBCH_QPSK_SYMS; i += 2U) {
        buf->syms_re[i] = -buf->syms_re[i];
        buf->syms_im[i] = -buf->syms_im[i];
    }
    out->neg_crc_ok = !fg_nr_pbch_decode(buf->syms_re, buf->syms_im, 502U, 0.25f, &scratch, &r);

    /* Case 1: 15 kHz, PCI 0, SFN 0, SSB 0. */
    (void)fg_nr_mib_pack(0U, 15U, 0U, 2U, 16U, 1U, 0U, 0U, 0U, 0U, p32);
    fg_nr_pbch_encode(p32, 0U, buf->syms_re, buf->syms_im);
    out->mib1_ok = fg_nr_pbch_decode(buf->syms_re, buf->syms_im, 0U, 0.25f, &scratch, &r) &&
                   r.decoded && r.sfn == 0U && r.scs_common_khz == 15U &&
                   r.pdcch_cfg_sib1 == 16U && r.ssb_idx == 0U;

    /* Case 2: 30 kHz, PCI 1007, SFN 1023, SSB 7. */
    (void)fg_nr_mib_pack(1023U, 30U, 15U, 2U, 255U, 0U, 1U, 1U, 7U, 0U, p32);
    fg_nr_pbch_encode(p32, 1007U, buf->syms_re, buf->syms_im);
    out->mib2_ok = fg_nr_pbch_decode(buf->syms_re, buf->syms_im, 1007U, 0.25f, &scratch, &r) &&
                   r.decoded && r.sfn == 1023U && r.scs_common_khz == 30U &&
                   r.ssb_subcarrier_offset == 15U && r.pdcch_cfg_sib1 == 255U &&
                   r.intra_freq_reselection == 1U && r.ssb_idx == 7U;

    out->elapsed_us = esp_timer_get_time() - t0;
    out->ok = out->mib0_ok && out->mib1_ok && out->mib2_ok && out->neg_pci_ok && out->neg_crc_ok;
    free(buf);
    return out->ok;
}
