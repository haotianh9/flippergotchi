#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Clean-room 3GPP TS 38.212 §7.1 / TS 38.211 §7.3.3 5G NR PBCH/MIB vectors.

LicenseRef-MITNC-1.0, stdlib-only Python. No radio I/O, no third-party
GPL/AGPL code.

Implements:
- **32-bit NR PBCH payload pack/unpack** (24-bit NR MIB + 8-bit timing:
  10-bit SFN split into 6 MSBs + 4 LSBs, ``scs_common`` 15/30 kHz,
  ``ssb_subcarrier_offset`` 4-bit, ``dmrs_type_a_pos`` 2/3,
  ``pdcch_cfg_sib1`` 8-bit, ``cell_barred``, ``intra_freq_reselection``,
  ``half_frame``, and ``ssb_idx`` 0..7).
- **PBCH payload interleaver ``G_bar``** (TS 38.212 Table 7.1.1-1).
- **First Gold scrambling** (``c_init = PCI``, ``N_C = 1600``).
- **CRC-24C** (``0x1B2B117``, ``K = 32 + 24 = 56``).
- **TS 38.212 §5.3.1 Polar code** (``N = 512``, ``K = 56``) using the exact
  Table 5.3.1.2-1 reliability sequence filtered to ``< 512``.
- **Sub-block interleaver ``J(n)``** (TS 38.212 Table 5.4.1.1-1) + circular
  repetition rate matching (``512 -> 864``).
- **Second Gold scrambling** (``c_init = PCI``) + **QPSK** (432 symbols).
- **Soft-decision min-sum SC-List (``L = 8``) Polar decoder** with CRC-24C
  check recovering full NR MIB + 10-bit SFN + SSB index.

Usage:
    python -B analysis/nr_mib_vectors.py --selftest
"""

from __future__ import annotations

import argparse
import json
import math
import random
from typing import Any

# ---------- Constants (TS 38.212 / TS 38.211 / TS 38.331) ----------
PBCH_PAYLOAD_BITS = 32
CRC24_BITS = 24
CRC24C_POLY = 0x1B2B117  # D^24+D^23+D^21+D^20+D^17+D^15+D^13+D^12+D^8+D^4+D^2+D+1
POLAR_K = PBCH_PAYLOAD_BITS + CRC24_BITS  # 56
POLAR_N_LOG2 = 9
POLAR_N = 1 << POLAR_N_LOG2  # 512
PBCH_RATE_MATCH_BITS = 864
PBCH_QPSK_SYMS = PBCH_RATE_MATCH_BITS // 2  # 432
GOLD_NC = 1600
_INV_SQRT2 = 1.0 / math.sqrt(2.0)

# TS 38.212 Table 7.1.1-1 PBCH payload interleaver G_bar (length 32)
G_BAR: tuple[int, ...] = (
    16, 23, 18, 17, 8, 30, 10, 6,
    24, 7, 0, 5, 3, 2, 1, 4,
    9, 11, 12, 13, 14, 15, 19, 20,
    21, 22, 25, 26, 27, 28, 29, 31,
)
_G_BAR_INV: tuple[int, ...] = tuple(
    idx for _, idx in sorted((val, i) for i, val in enumerate(G_BAR))
)

# TS 38.212 Table 5.4.1.1-1 sub-block interleaver permutation P(0..31)
SUBBLOCK_PERM_32: tuple[int, ...] = (
    0, 1, 2, 4, 3, 5, 6, 7,
    8, 16, 9, 17, 10, 18, 11, 19,
    12, 20, 13, 21, 14, 22, 15, 23,
    24, 25, 26, 28, 27, 29, 30, 31,
)
_SUBBLOCK_BLOCK_LEN = POLAR_N // 32  # 16
# J(n) = P(floor(n / B)) * B + (n mod B)
J_MAP_512: tuple[int, ...] = tuple(
    SUBBLOCK_PERM_32[n // _SUBBLOCK_BLOCK_LEN] * _SUBBLOCK_BLOCK_LEN + (n % _SUBBLOCK_BLOCK_LEN)
    for n in range(POLAR_N)
)

# 3GPP TS 38.212 Table 5.3.1.2-1 reliability sequence Q_0^{1024} filtered to < 512.
# Pure published standard integer table (ordered least-reliable -> most-reliable);
# cross-checked against Apache-2.0 NVlabs/sionna polar_5G.csv.
Q_512: tuple[int, ...] = (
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
)

# K=56 most reliable positions (ascending order) and frozen mask.
INFO_POSITIONS_56: tuple[int, ...] = tuple(sorted(Q_512[-POLAR_K:]))
IS_INFO_512: tuple[bool, ...] = tuple(i in INFO_POSITIONS_56 for i in range(POLAR_N))


# =====================================================================
# 1. 32-bit NR PBCH/MIB payload pack / unpack
# =====================================================================

def pack_nr_pbch_payload(
    sfn: int,
    scs_common_khz: int,
    ssb_subcarrier_offset: int,
    dmrs_type_a_pos: int,
    pdcch_cfg_sib1: int,
    cell_barred: int,
    intra_freq_reselection: int,
    half_frame: int,
    ssb_idx: int,
    *,
    spare: int = 0,
) -> list[int]:
    """Pack a 32-bit NR PBCH payload (24-bit MIB fields + 8-bit timing)."""
    if not (0 <= sfn <= 1023):
        raise ValueError(f"sfn must be in 0..1023, got {sfn!r}")
    if scs_common_khz not in (15, 30):
        raise ValueError(f"scs_common_khz must be 15 or 30, got {scs_common_khz!r}")
    if not (0 <= ssb_subcarrier_offset <= 15):
        raise ValueError(f"ssb_subcarrier_offset (4-bit) must be in 0..15, got {ssb_subcarrier_offset!r}")
    if dmrs_type_a_pos not in (2, 3):
        raise ValueError(f"dmrs_type_a_pos must be 2 or 3, got {dmrs_type_a_pos!r}")
    if not (0 <= pdcch_cfg_sib1 <= 255):
        raise ValueError(f"pdcch_cfg_sib1 must be in 0..255, got {pdcch_cfg_sib1!r}")
    if cell_barred not in (0, 1):
        raise ValueError(f"cell_barred must be 0 or 1, got {cell_barred!r}")
    if intra_freq_reselection not in (0, 1):
        raise ValueError(f"intra_freq_reselection must be 0 or 1, got {intra_freq_reselection!r}")
    if half_frame not in (0, 1):
        raise ValueError(f"half_frame must be 0 or 1, got {half_frame!r}")
    if not (0 <= ssb_idx <= 7):
        raise ValueError(f"ssb_idx must be in 0..7, got {ssb_idx!r}")
    if not (0 <= spare <= 3):
        raise ValueError(f"spare must be 2-bit (0..3), got {spare!r}")

    sfn_msb6 = (sfn >> 4) & 0x3F
    sfn_lsb4 = sfn & 0x0F
    scs_bit = 0 if scs_common_khz == 15 else 1
    dmrs_bit = 0 if dmrs_type_a_pos == 2 else 1

    mib24 = (
        (sfn_msb6 << 18)
        | (scs_bit << 17)
        | (ssb_subcarrier_offset << 13)
        | (dmrs_bit << 12)
        | (pdcch_cfg_sib1 << 4)
        | (cell_barred << 3)
        | (intra_freq_reselection << 2)
        | spare
    )
    timing8 = (sfn_lsb4 << 4) | (half_frame << 3) | ssb_idx
    val = (mib24 << 8) | timing8
    return [(val >> (31 - i)) & 1 for i in range(PBCH_PAYLOAD_BITS)]


def unpack_nr_pbch_payload(bits: list[int]) -> dict[str, Any]:
    """Unpack a 32-bit NR PBCH payload into named fields."""
    if len(bits) != PBCH_PAYLOAD_BITS or any(b not in (0, 1) for b in bits):
        raise ValueError(f"bits must be {PBCH_PAYLOAD_BITS} binary digits")
    val = 0
    for b in bits:
        val = (val << 1) | b
    mib24 = (val >> 8) & 0xFFFFFF
    timing8 = val & 0xFF
    sfn_msb6 = (mib24 >> 18) & 0x3F
    scs_bit = (mib24 >> 17) & 0x1
    ssb_sc_off = (mib24 >> 13) & 0x0F
    dmrs_bit = (mib24 >> 12) & 0x1
    pdcch_sib1 = (mib24 >> 4) & 0xFF
    cell_barred = (mib24 >> 3) & 0x1
    intra_resel = (mib24 >> 2) & 0x1
    spare = mib24 & 0x3
    sfn_lsb4 = (timing8 >> 4) & 0x0F
    half_frame = (timing8 >> 3) & 0x1
    ssb_idx = timing8 & 0x7
    return {
        "sfn": (sfn_msb6 << 4) | sfn_lsb4,
        "sfn_msb6": sfn_msb6,
        "sfn_lsb4": sfn_lsb4,
        "scs_common_khz": 15 if scs_bit == 0 else 30,
        "ssb_subcarrier_offset": ssb_sc_off,
        "dmrs_type_a_pos": 2 if dmrs_bit == 0 else 3,
        "pdcch_cfg_sib1": pdcch_sib1,
        "cell_barred": cell_barred,
        "intra_freq_reselection": intra_resel,
        "spare": spare,
        "half_frame": half_frame,
        "ssb_idx": ssb_idx,
    }


# =====================================================================
# 2. G_bar interleaver, Gold sequence & CRC-24C
# =====================================================================

def interleave_pbch_payload(bits32: list[int]) -> list[int]:
    return [bits32[G_BAR[i]] for i in range(PBCH_PAYLOAD_BITS)]


def deinterleave_pbch_payload(bits32: list[int]) -> list[int]:
    return [bits32[_G_BAR_INV[i]] for i in range(PBCH_PAYLOAD_BITS)]


def gold_sequence(c_init: int, length: int) -> list[int]:
    """TS 38.211 §5.2.1 length-31 Gold sequence (N_C = 1600)."""
    total = GOLD_NC + length
    x1 = [0] * total
    x1[0] = 1
    x2 = [(c_init >> i) & 1 for i in range(31)] + [0] * (total - 31)
    for n in range(total - 31):
        x1[n + 31] = x1[n + 3] ^ x1[n]
        x2[n + 31] = x2[n + 3] ^ x2[n + 2] ^ x2[n + 1] ^ x2[n]
    return [x1[n + GOLD_NC] ^ x2[n + GOLD_NC] for n in range(length)]


def scramble_bits(bits: list[int], pci: int) -> list[int]:
    if not (0 <= pci <= 1007):
        raise ValueError(f"pci must be in 0..1007, got {pci!r}")
    c = gold_sequence(pci, len(bits))
    return [b ^ c[i] for i, b in enumerate(bits)]


def descramble_llrs(llrs: list[float], pci: int) -> list[float]:
    if not (0 <= pci <= 1007):
        raise ValueError(f"pci must be in 0..1007, got {pci!r}")
    c = gold_sequence(pci, len(llrs))
    return [-llr if c[i] else llr for i, llr in enumerate(llrs)]


def crc24c(bits: list[int]) -> int:
    """Compute TS 38.212 §5.1 CRC-24C (poly 0x1B2B117) over ``bits``."""
    reg = 0
    for b in bits:
        reg = ((reg << 1) | (b & 1)) & 0x1FFFFFF
        if reg & 0x1000000:
            reg ^= CRC24C_POLY
    for _ in range(CRC24_BITS):
        reg = (reg << 1) & 0x1FFFFFF
        if reg & 0x1000000:
            reg ^= CRC24C_POLY
    return reg & 0xFFFFFF


def attach_crc24c(bits32: list[int]) -> list[int]:
    if len(bits32) != PBCH_PAYLOAD_BITS:
        raise ValueError(f"Expected {PBCH_PAYLOAD_BITS} bits")
    c = crc24c(bits32)
    return list(bits32) + [(c >> (23 - i)) & 1 for i in range(CRC24_BITS)]


def check_crc24c(bits56: list[int]) -> bool:
    if len(bits56) != POLAR_K:
        return False
    expected = crc24c(bits56[:PBCH_PAYLOAD_BITS])
    rx = 0
    for b in bits56[PBCH_PAYLOAD_BITS:]:
        rx = (rx << 1) | (b & 1)
    return rx == expected


# =====================================================================
# 3. Polar encoder (N=512, K=56), sub-block interleaver & rate matching
# =====================================================================

def polar_transform(vec: list[int]) -> list[int]:
    """In-place butterfly polar transform ``u -> u * G_N (mod 2)``."""
    out = list(vec)
    n = len(out)
    step = 1
    while step < n:
        half = step
        step <<= 1
        for start in range(0, n, step):
            for i in range(half):
                out[start + i] ^= out[start + i + half]
    return out


def polar_encode_512(info56: list[int]) -> list[int]:
    if len(info56) != POLAR_K:
        raise ValueError(f"Expected {POLAR_K} info bits")
    u = [0] * POLAR_N
    for bit, pos in zip(info56, INFO_POSITIONS_56):
        u[pos] = bit & 1
    return polar_transform(u)


def rate_match_512_to_864(d512: list[int]) -> list[int]:
    if len(d512) != POLAR_N:
        raise ValueError(f"Expected {POLAR_N} coded bits")
    y = [d512[J_MAP_512[i]] for i in range(POLAR_N)]
    return [y[k % POLAR_N] for k in range(PBCH_RATE_MATCH_BITS)]


def rate_dematch_864_to_512(llrs864: list[float]) -> list[float]:
    if len(llrs864) != PBCH_RATE_MATCH_BITS:
        raise ValueError(f"Expected {PBCH_RATE_MATCH_BITS} LLRs")
    acc_y = [0.0] * POLAR_N
    for k, llr in enumerate(llrs864):
        acc_y[k % POLAR_N] += llr
    out_d = [0.0] * POLAR_N
    for i in range(POLAR_N):
        out_d[J_MAP_512[i]] = acc_y[i]
    return out_d


def qpsk_modulate(bits: list[int]) -> list[complex]:
    return [
        complex(
            (1 - 2 * bits[2 * i]) * _INV_SQRT2,
            (1 - 2 * bits[2 * i + 1]) * _INV_SQRT2,
        )
        for i in range(len(bits) // 2)
    ]


def qpsk_demap_llr(symbols: list[complex], noise_var: float = 0.25) -> list[float]:
    scale = (2.0 * math.sqrt(2.0)) / max(noise_var, 1e-6)
    llrs: list[float] = []
    for y in symbols:
        llrs.append(y.real * scale)
        llrs.append(y.imag * scale)
    return llrs


# =====================================================================
# 4. Min-sum SC-List (L=8) Polar decoder with CRC-24C
# =====================================================================

def _f_minsum(a: float, b: float) -> float:
    mag = abs(a) if abs(a) < abs(b) else abs(b)
    if (a < 0.0) ^ (b < 0.0):
        return -mag
    return mag


def _g_fn(a: float, b: float, u: int) -> float:
    return b - a if u else b + a


class _SclPath:
    """One active candidate path in the min-sum SC-List Polar decoder."""

    __slots__ = ("pm", "llrs", "bits", "info")

    def __init__(self, llrs: list[list[float]], bits: list[list[int]], pm: float, info: list[int]) -> None:
        self.pm = pm
        self.llrs = llrs
        self.bits = bits
        self.info = info

    def clone(self) -> _SclPath:
        return _SclPath(
            [list(lvl) for lvl in self.llrs],
            [list(lvl) for lvl in self.bits],
            self.pm,
            list(self.info),
        )


def polar_scl_decode_512(llrs512: list[float], *, list_size: int = 8) -> dict[str, Any]:
    """Min-sum CA-SCL Polar decoder (``N=512``, ``K=56``, CRC-24C).

    Uses per-path stage-indexed partial-sum arrays ``bits[lvl][offset..offset+2^lvl]``
    matching the recursive butterfly ``(u_even ^ u_odd, u_odd)`` cleanly.
    """
    if len(llrs512) != POLAR_N:
        raise ValueError(f"Expected {POLAR_N} LLRs")
    if list_size < 1:
        raise ValueError("list_size must be >= 1")

    def _new_path() -> _SclPath:
        llrs = [[0.0] * (1 << lvl) for lvl in range(POLAR_N_LOG2 + 1)]
        llrs[POLAR_N_LOG2] = list(llrs512)
        bits = [[0] * POLAR_N for _ in range(POLAR_N_LOG2 + 1)]
        return _SclPath(llrs, bits, 0.0, [])

    def _descend_llr(path: _SclPath, leaf: int) -> float:
        if leaf == 0:
            for lvl in range(POLAR_N_LOG2 - 1, -1, -1):
                half = 1 << lvl
                parent = path.llrs[lvl + 1]
                child = path.llrs[lvl]
                for i in range(half):
                    child[i] = _f_minsum(parent[i], parent[i + half])
            return path.llrs[0][0]
        tz = (leaf & -leaf).bit_length() - 1
        half = 1 << tz
        parent = path.llrs[tz + 1]
        child = path.llrs[tz]
        left_start = leaf - half
        left_bits = path.bits[tz]
        for i in range(half):
            child[i] = _g_fn(parent[i], parent[i + half], left_bits[left_start + i])
        for lvl in range(tz - 1, -1, -1):
            half = 1 << lvl
            parent = path.llrs[lvl + 1]
            child = path.llrs[lvl]
            for i in range(half):
                child[i] = _f_minsum(parent[i], parent[i + half])
        return path.llrs[0][0]

    def _assign_bit(path: _SclPath, leaf: int, bit: int) -> None:
        path.bits[0][leaf] = bit
        lvl = 0
        idx = leaf
        while (idx & 1) == 1 and lvl < POLAR_N_LOG2:
            half = 1 << lvl
            right_start = idx * half
            left_start = right_start - half
            cur_b = path.bits[lvl]
            nxt_b = path.bits[lvl + 1]
            for i in range(half):
                nxt_b[left_start + i] = cur_b[left_start + i] ^ cur_b[right_start + i]
                nxt_b[right_start + i] = cur_b[right_start + i]
            lvl += 1
            idx >>= 1

    paths: list[_SclPath] = [_new_path()]
    for leaf in range(POLAR_N):
        is_info = IS_INFO_512[leaf]
        if not is_info:
            for p in paths:
                l = _descend_llr(p, leaf)
                if l < 0.0:
                    p.pm += -l
                _assign_bit(p, leaf, 0)
        else:
            candidates: list[_SclPath] = []
            for p in paths:
                l = _descend_llr(p, leaf)
                # Branch 0
                p0 = p.clone()
                if l < 0.0:
                    p0.pm += -l
                p0.info.append(0)
                _assign_bit(p0, leaf, 0)
                candidates.append(p0)
                # Branch 1
                p1 = p
                if l >= 0.0:
                    p1.pm += l
                p1.info.append(1)
                _assign_bit(p1, leaf, 1)
                candidates.append(p1)
            candidates.sort(key=lambda c: c.pm)
            paths = candidates[:list_size]

    # Check CRC-24C in ascending path-metric order.
    paths.sort(key=lambda c: c.pm)
    for rank, p in enumerate(paths):
        if check_crc24c(p.info):
            return {
                "crc_ok": True,
                "bits56": p.info,
                "path_rank": rank,
                "pm": round(p.pm, 4),
                "list_size": list_size,
            }
    return {
        "crc_ok": False,
        "bits56": paths[0].info,
        "path_rank": None,
        "pm": round(paths[0].pm, 4),
        "list_size": list_size,
    }


# =====================================================================
# 5. End-to-end NR PBCH/MIB encode & decode
# =====================================================================

def encode_nr_pbch(
    sfn: int,
    scs_common_khz: int,
    ssb_subcarrier_offset: int,
    dmrs_type_a_pos: int,
    pdcch_cfg_sib1: int,
    cell_barred: int,
    intra_freq_reselection: int,
    half_frame: int,
    ssb_idx: int,
    pci: int,
    *,
    spare: int = 0,
    snr_db: float | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """Encode a 5G NR PBCH burst (864 coded bits / 432 QPSK symbols)."""
    payload32 = pack_nr_pbch_payload(
        sfn,
        scs_common_khz,
        ssb_subcarrier_offset,
        dmrs_type_a_pos,
        pdcch_cfg_sib1,
        cell_barred,
        intra_freq_reselection,
        half_frame,
        ssb_idx,
        spare=spare,
    )
    interleaved = interleave_pbch_payload(payload32)
    scr1 = scramble_bits(interleaved, pci)
    bits56 = attach_crc24c(scr1)
    d512 = polar_encode_512(bits56)
    e864 = rate_match_512_to_864(d512)
    scr2 = scramble_bits(e864, pci)
    symbols = qpsk_modulate(scr2)
    noise_var = 0.25
    if snr_db is not None:
        noise_var = 10.0 ** (-snr_db / 10.0)
        sigma = math.sqrt(noise_var / 2.0)
        rng = random.Random(seed)
        symbols = [
            s + complex(rng.gauss(0.0, sigma), rng.gauss(0.0, sigma))
            for s in symbols
        ]
    return {
        "payload32": payload32,
        "bits56": bits56,
        "d512": d512,
        "e864": e864,
        "symbols": symbols,
        "noise_var": noise_var,
        "pci": pci,
    }


def decode_nr_pbch(
    symbols: list[complex],
    pci: int,
    *,
    noise_var: float = 0.25,
    list_size: int = 8,
) -> dict[str, Any]:
    """Decode 432 QPSK NR PBCH symbols via CA-SCL (``L=8``) + CRC-24C."""
    if len(symbols) != PBCH_QPSK_SYMS:
        raise ValueError(f"Expected {PBCH_QPSK_SYMS} QPSK symbols, got {len(symbols)}")
    llrs864 = descramble_llrs(qpsk_demap_llr(symbols, noise_var=noise_var), pci)
    llrs512 = rate_dematch_864_to_512(llrs864)
    scl = polar_scl_decode_512(llrs512, list_size=list_size)
    out: dict[str, Any] = {
        "decoded": scl["crc_ok"],
        "crc_ok": scl["crc_ok"],
        "path_rank": scl["path_rank"],
        "pm": scl["pm"],
        "list_size": list_size,
        "mib": None,
    }
    if scl["crc_ok"]:
        scr1 = scl["bits56"][:PBCH_PAYLOAD_BITS]
        interleaved = scramble_bits(scr1, pci)
        payload32 = deinterleave_pbch_payload(interleaved)
        out["mib"] = unpack_nr_pbch_payload(payload32)
    return out


def run_selftest() -> dict[str, Any]:
    """Run deterministic 5G NR PBCH/MIB Polar golden-vector self-test."""
    cases: list[dict[str, Any]] = []

    configs = [
        ("clean_scs15_pci0_sfn0_ssb0", 0, 15, 0, 2, 16, 1, 0, 0, 0, 0, None, 1),
        ("clean_scs30_pci502_sfn513_ssb5", 513, 30, 12, 3, 134, 1, 0, 1, 5, 502, None, 2),
        ("clean_scs30_pci1007_sfn1023_ssb7", 1023, 30, 15, 2, 255, 0, 1, 1, 7, 1007, None, 3),
        ("awgn_0db_scs30_pci742_sfn345_ssb3", 345, 30, 7, 2, 88, 1, 0, 0, 3, 742, 0.0, 4),
        ("awgn_m1db_scs15_pci211_sfn812_ssb2", 812, 15, 3, 3, 42, 1, 1, 1, 2, 211, -1.0, 5),
    ]
    for name, sfn, scs, kssb, dmrs, pdcch, barred, resel, hf, ssb, pci, snr, seed in configs:
        enc = encode_nr_pbch(
            sfn, scs, kssb, dmrs, pdcch, barred, resel, hf, ssb, pci, snr_db=snr, seed=seed
        )
        dec = decode_nr_pbch(enc["symbols"], pci, noise_var=enc["noise_var"])
        mib = dec["mib"] or {}
        ok = (
            dec["decoded"]
            and mib.get("sfn") == sfn
            and mib.get("scs_common_khz") == scs
            and mib.get("ssb_subcarrier_offset") == kssb
            and mib.get("dmrs_type_a_pos") == dmrs
            and mib.get("pdcch_cfg_sib1") == pdcch
            and mib.get("cell_barred") == barred
            and mib.get("intra_freq_reselection") == resel
            and mib.get("half_frame") == hf
            and mib.get("ssb_idx") == ssb
        )
        cases.append({
            "case": name,
            "ok": ok,
            "decoded": dec["decoded"],
            "sfn": mib.get("sfn"),
            "ssb_idx": mib.get("ssb_idx"),
            "scs_common_khz": mib.get("scs_common_khz"),
            "path_rank": dec["path_rank"],
            "pm": dec["pm"],
        })

    # Wrong-PCI negative control.
    enc_neg = encode_nr_pbch(222, 30, 4, 2, 100, 1, 0, 0, 4, 300, seed=19)
    dec_wrong = decode_nr_pbch(enc_neg["symbols"], 301, noise_var=enc_neg["noise_var"])
    cases.append({
        "case": "wrong_pci_negative_control",
        "ok": not dec_wrong["decoded"],
        "decoded": dec_wrong["decoded"],
        "path_rank": dec_wrong["path_rank"],
    })

    # Corrupted-symbol negative control (50% sign flips).
    bad_syms = [-s if (i % 2 == 0) else s for i, s in enumerate(enc_neg["symbols"])]
    dec_bad = decode_nr_pbch(bad_syms, 300, noise_var=enc_neg["noise_var"])
    cases.append({
        "case": "corrupted_bits_negative_control",
        "ok": not dec_bad["decoded"],
        "decoded": dec_bad["decoded"],
        "path_rank": dec_bad["path_rank"],
    })

    return {
        "schema": "fg-nr-mib-vectors-selftest-v1",
        "polar_n": POLAR_N,
        "polar_k": POLAR_K,
        "rate_match_bits": PBCH_RATE_MATCH_BITS,
        "passed": all(c["ok"] for c in cases),
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="Run deterministic TS 38.212 / TS 38.211 5G NR PBCH/MIB Polar self-test",
    )
    args = parser.parse_args(argv)
    if args.selftest:
        report = run_selftest()
        print(json.dumps(report, indent=2))
        return 0 if report["passed"] else 1
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
