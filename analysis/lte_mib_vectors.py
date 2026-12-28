#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Clean-room 3GPP TS 36.212 / TS 36.211 LTE PBCH/MIB golden vectors.

LicenseRef-MITNC-1.0, stdlib-only Python. No radio I/O, no third-party
GPL/AGPL code.

Implements:
- **MIB pack/unpack (TS 36.331 §6.2.2):** 24-bit payload covering all 6
  downlink bandwidths ({1.4, 3, 5, 10, 15, 20} MHz), ``phich_duration``
  (0=normal, 1=extended), ``phich_resource`` (0..3 -> 1/6, 1/2, 1, 2),
  8-bit ``sfn_msb8`` (+ 40 ms TTI phase 0..3 -> 10-bit SFN), and 10 spare bits.
- **CRC-16 + antenna-port XOR mask (TS 36.212 §5.1.1, §5.3.1.1):**
  generator ``0x11021`` (D^16 + D^12 + D^5 + 1), masks ``0x0000`` (1 TX),
  ``0xFFFF`` (2 TX), ``0x5555`` (4 TX).
- **Rate-1/3 K=7 TBCC (TS 36.212 §5.1.3.1):** octal polynomials
  ``(133, 171, 165)`` over the 40-bit block (120 coded bits).
- **Sub-block interleaver & circular-buffer rate matching (TS 36.212
  §5.1.4.2):** 32 columns, 2 rows, 24 dummy bits per stream, Table 5.1.4.2-1
  inter-column permutation, ``120 -> 1,920`` coded bits (normal CP, 4x480).
- **Gold-sequence scrambling (TS 36.211 §6.6.1, §7.2):** ``c_init = PCI``,
  ``N_C = 1600``.
- **QPSK modulation & soft-LLR demapping (TS 36.211 §6.6.2, §7.1.2).**
- **Wrap-around soft-decision Viterbi TBCC decoder** with blind TX-port /
  CRC-16 check and optional single-frame (480-bit / 240-symbol) 40 ms TTI
  phase search.

Usage:
    python analysis/lte_mib_vectors.py --selftest
"""

from __future__ import annotations

import argparse
import json
import math
import random
from typing import Any

# ---------- Constants (TS 36.331 / TS 36.212 / TS 36.211) ----------
MIB_BITS = 24
CRC_BITS = 16
TBCC_INFO_BITS = MIB_BITS + CRC_BITS  # 40
CRC16_POLY = 0x11021

TX_PORT_MASKS: dict[int, int] = {
    1: 0x0000,
    2: 0xFFFF,
    4: 0x5555,
}

DL_BW_TO_CODE: dict[float, int] = {
    1.4: 0,
    3.0: 1,
    5.0: 2,
    10.0: 3,
    15.0: 4,
    20.0: 5,
}
CODE_TO_DL_BW: dict[int, float] = {v: k for k, v in DL_BW_TO_CODE.items()}
PHICH_RESOURCES: tuple[str, ...] = ("oneSixth", "half", "one", "two")

TBCC_GENS_OCT: tuple[int, int, int] = (0o133, 0o171, 0o165)
SUBBLOCK_COLS = 32
SUBBLOCK_ROWS = 2  # ceil(40 / 32)
SUBBLOCK_SIZE = SUBBLOCK_COLS * SUBBLOCK_ROWS  # 64
SUBBLOCK_DUMMY = SUBBLOCK_SIZE - TBCC_INFO_BITS  # 24
CIRC_BUF_LEN = 3 * SUBBLOCK_SIZE  # 192
PBCH_NORMAL_CP_BITS = 1920  # 4 radio frames x 480 bits
PBCH_FRAME_BITS = 480
PBCH_NORMAL_CP_SYMS = PBCH_NORMAL_CP_BITS // 2  # 960 QPSK symbols
GOLD_NC = 1600

# TS 36.212 Table 5.1.4.2-1 inter-column permutation pattern for C_subblock = 32
INTER_COL_PERM: tuple[int, ...] = (
    1, 17, 9, 25, 5, 21, 13, 29,
    3, 19, 11, 27, 7, 23, 15, 31,
    0, 16, 8, 24, 4, 20, 12, 28,
    2, 18, 10, 26, 6, 22, 14, 30,
)

_INV_SQRT2 = 1.0 / math.sqrt(2.0)


def _parity7(val: int) -> int:
    return val.bit_count() & 1


def _build_tbcc_tables() -> tuple[
    list[list[tuple[int, int, int, int]]],
    list[list[tuple[int, int, int, int, int]]],
]:
    """Precompute forward transitions and incoming edges for the 64-state K=7 TBCC.

    Register convention: ``reg7 = (in_bit << 6) | state`` where ``state`` holds
    ``[c_{k-1}, c_{k-2}, c_{k-3}, c_{k-4}, c_{k-5}, c_{k-6}]`` (MSB to LSB) and
    ``next_state = (reg7 >> 1) & 0x3F``.
    """
    fwd: list[list[tuple[int, int, int, int]]] = [[(0, 0, 0, 0), (0, 0, 0, 0)] for _ in range(64)]
    incoming: list[list[tuple[int, int, int, int, int]]] = [[] for _ in range(64)]
    g0, g1, g2 = TBCC_GENS_OCT
    for s in range(64):
        for bit in (0, 1):
            reg7 = (bit << 6) | s
            ns = (reg7 >> 1) & 0x3F
            d0 = _parity7(reg7 & g0)
            d1 = _parity7(reg7 & g1)
            d2 = _parity7(reg7 & g2)
            fwd[s][bit] = (ns, d0, d1, d2)
            # Store BPSK (+1 for bit 0, -1 for bit 1) for LLR correlation.
            incoming[ns].append((s, bit, 1 - 2 * d0, 1 - 2 * d1, 1 - 2 * d2))
    return fwd, incoming


_TBCC_FWD, _TBCC_IN = _build_tbcc_tables()


def _build_rate_match_map(out_len: int = PBCH_NORMAL_CP_BITS) -> tuple[int, ...]:
    """Return circular-buffer source index ``0..191`` for each output bit ``0..out_len-1``."""
    v_streams: list[list[int | None]] = []
    for stream in range(3):
        base = stream * TBCC_INFO_BITS
        matrix: list[int | None] = [None] * SUBBLOCK_DUMMY + [base + i for i in range(TBCC_INFO_BITS)]
        v: list[int | None] = []
        for col in INTER_COL_PERM:
            for row in range(SUBBLOCK_ROWS):
                v.append(matrix[row * SUBBLOCK_COLS + col])
        v_streams.append(v)

    circ: list[int | None] = v_streams[0] + v_streams[1] + v_streams[2]
    non_null = [idx for idx in circ if idx is not None]
    if len(non_null) != 3 * TBCC_INFO_BITS:
        raise RuntimeError("Circular buffer non-null count mismatch")
    return tuple(non_null[i % len(non_null)] for i in range(out_len))


_RM_MAP_1920 = _build_rate_match_map(PBCH_NORMAL_CP_BITS)


# =====================================================================
# 1. MIB pack / unpack (24 bits)
# =====================================================================

def pack_mib(
    dl_bw_mhz: float,
    phich_duration: int,
    phich_resource: int,
    sfn_msb8: int,
    *,
    spare: int = 0,
) -> list[int]:
    """Pack a 24-bit LTE MasterInformationBlock (MSB first per field)."""
    bw_key = float(dl_bw_mhz)
    if bw_key not in DL_BW_TO_CODE:
        raise ValueError(f"dl_bw_mhz must be in {sorted(DL_BW_TO_CODE)}, got {dl_bw_mhz!r}")
    if phich_duration not in (0, 1):
        raise ValueError(f"phich_duration must be 0 or 1, got {phich_duration!r}")
    if phich_resource not in (0, 1, 2, 3):
        raise ValueError(f"phich_resource must be in 0..3, got {phich_resource!r}")
    if not (0 <= sfn_msb8 <= 255):
        raise ValueError(f"sfn_msb8 must be in 0..255, got {sfn_msb8!r}")
    if not (0 <= spare <= 0x3FF):
        raise ValueError(f"spare must be 10-bit (0..1023), got {spare!r}")

    bw_code = DL_BW_TO_CODE[bw_key]
    val = (
        (bw_code << 21)
        | (phich_duration << 20)
        | (phich_resource << 18)
        | (sfn_msb8 << 10)
        | spare
    )
    return [(val >> (23 - i)) & 1 for i in range(MIB_BITS)]


def unpack_mib(bits: list[int], *, tti_phase: int | None = None) -> dict[str, Any]:
    """Unpack a 24-bit LTE MIB bit vector."""
    if len(bits) != MIB_BITS or any(b not in (0, 1) for b in bits):
        raise ValueError(f"bits must be {MIB_BITS} binary digits")
    val = 0
    for b in bits:
        val = (val << 1) | b
    bw_code = (val >> 21) & 0x7
    if bw_code not in CODE_TO_DL_BW:
        raise ValueError(f"Invalid dl-Bandwidth code {bw_code} in MIB")
    phich_duration = (val >> 20) & 0x1
    phich_resource = (val >> 18) & 0x3
    sfn_msb8 = (val >> 10) & 0xFF
    spare = val & 0x3FF
    out: dict[str, Any] = {
        "dl_bw_mhz": CODE_TO_DL_BW[bw_code],
        "dl_bw_code": bw_code,
        "phich_duration": phich_duration,
        "phich_resource": phich_resource,
        "phich_resource_name": PHICH_RESOURCES[phich_resource],
        "sfn_msb8": sfn_msb8,
        "spare": spare,
    }
    if tti_phase is not None:
        if tti_phase not in (0, 1, 2, 3):
            raise ValueError(f"tti_phase must be in 0..3, got {tti_phase!r}")
        out["tti_phase"] = tti_phase
        out["sfn"] = (sfn_msb8 << 2) | tti_phase
    return out


# =====================================================================
# 2. CRC-16 (0x11021) + antenna-port mask
# =====================================================================

def crc16_lte(bits: list[int]) -> int:
    """Compute TS 36.212 §5.1.1 16-bit CRC (g_CRC16 = 0x11021) over ``bits``."""
    reg = 0
    for b in bits:
        reg = ((reg << 1) | (b & 1)) & 0x1FFFF
        if reg & 0x10000:
            reg ^= CRC16_POLY
    for _ in range(CRC_BITS):
        reg = (reg << 1) & 0x1FFFF
        if reg & 0x10000:
            reg ^= CRC16_POLY
    return reg & 0xFFFF


def attach_pbch_crc(mib_bits: list[int], num_tx_ports: int) -> list[int]:
    """Append antenna-port-masked 16-bit CRC to a 24-bit MIB -> 40 bits."""
    if len(mib_bits) != MIB_BITS:
        raise ValueError(f"mib_bits must have length {MIB_BITS}")
    if num_tx_ports not in TX_PORT_MASKS:
        raise ValueError(f"num_tx_ports must be in {sorted(TX_PORT_MASKS)}, got {num_tx_ports!r}")
    crc_masked = crc16_lte(mib_bits) ^ TX_PORT_MASKS[num_tx_ports]
    crc_bits = [(crc_masked >> (15 - i)) & 1 for i in range(CRC_BITS)]
    return list(mib_bits) + crc_bits


def check_pbch_crc_blind(block40: list[int]) -> int | None:
    """Return matching TX port count (1, 2, or 4) if CRC-16 passes, else ``None``."""
    if len(block40) != TBCC_INFO_BITS:
        return None
    mib = block40[:MIB_BITS]
    rx_crc = 0
    for b in block40[MIB_BITS:]:
        rx_crc = (rx_crc << 1) | (b & 1)
    diff = crc16_lte(mib) ^ rx_crc
    for ports, mask in TX_PORT_MASKS.items():
        if diff == mask:
            return ports
    return None


# =====================================================================
# 3. Rate-1/3 K=7 TBCC + circular-buffer rate matching
# =====================================================================

def tbcc_encode(bits40: list[int]) -> list[int]:
    """Encode 40 bits into 120 stream-ordered bits ``[d0(0..39), d1(0..39), d2(0..39)]``."""
    n = len(bits40)
    if n != TBCC_INFO_BITS:
        raise ValueError(f"Expected {TBCC_INFO_BITS} bits, got {n}")
    # Initial state holds [c_{39}, c_{38}, c_{37}, c_{36}, c_{35}, c_{34}].
    state = 0
    for j in range(6):
        state = (state << 1) | (bits40[n - 1 - j] & 1)
    s0: list[int] = []
    s1: list[int] = []
    s2: list[int] = []
    for b in bits40:
        state, d0, d1, d2 = _TBCC_FWD[state][b & 1]
        s0.append(d0)
        s1.append(d1)
        s2.append(d2)
    return s0 + s1 + s2


def rate_match_pbch(coded120: list[int], out_len: int = PBCH_NORMAL_CP_BITS) -> list[int]:
    """Sub-block interleave and circular-buffer rate-match 120 bits -> ``out_len``."""
    if len(coded120) != 3 * TBCC_INFO_BITS:
        raise ValueError(f"Expected {3 * TBCC_INFO_BITS} coded bits")
    rm_map = _RM_MAP_1920 if out_len == PBCH_NORMAL_CP_BITS else _build_rate_match_map(out_len)
    return [coded120[idx] for idx in rm_map]


def rate_dematch_pbch(llrs: list[float], *, offset: int = 0) -> list[float]:
    """Accumulate (chase-combine) soft LLRs back into 120 stream-ordered positions."""
    acc = [0.0] * (3 * TBCC_INFO_BITS)
    end = offset + len(llrs)
    if offset < 0 or end > PBCH_NORMAL_CP_BITS:
        raise ValueError(f"LLR slice [{offset}:{end}] out of range 0..{PBCH_NORMAL_CP_BITS}")
    for i, llr in enumerate(llrs):
        acc[_RM_MAP_1920[offset + i]] += llr
    return acc


# =====================================================================
# 4. Gold-sequence scrambling & QPSK
# =====================================================================

def gold_sequence(c_init: int, length: int) -> list[int]:
    """Generate TS 36.211 §7.2 length-31 Gold sequence ``c(0..length-1)``."""
    total = GOLD_NC + length
    x1 = [0] * total
    x1[0] = 1
    x2 = [(c_init >> i) & 1 for i in range(31)] + [0] * (total - 31)
    for n in range(total - 31):
        x1[n + 31] = x1[n + 3] ^ x1[n]
        x2[n + 31] = x2[n + 3] ^ x2[n + 2] ^ x2[n + 1] ^ x2[n]
    return [x1[n + GOLD_NC] ^ x2[n + GOLD_NC] for n in range(length)]


def scramble_bits(bits: list[int], pci: int, *, offset: int = 0) -> list[int]:
    """Scramble or descramble PBCH bits using ``c_init = PCI``."""
    if not (0 <= pci <= 503):
        raise ValueError(f"pci must be in 0..503, got {pci!r}")
    c = gold_sequence(pci, offset + len(bits))
    return [b ^ c[offset + i] for i, b in enumerate(bits)]


def qpsk_modulate(bits: list[int]) -> list[complex]:
    """Map even-length bit vector to unit-power QPSK symbols (TS 36.211 §7.1.2)."""
    if len(bits) % 2 != 0:
        raise ValueError("Bit length must be even for QPSK")
    return [
        complex(
            (1 - 2 * bits[2 * i]) * _INV_SQRT2,
            (1 - 2 * bits[2 * i + 1]) * _INV_SQRT2,
        )
        for i in range(len(bits) // 2)
    ]


def qpsk_demap_llr(symbols: list[complex], noise_var: float = 1.0) -> list[float]:
    """Compute soft LLRs (positive favors bit 0) for unit-power QPSK symbols."""
    scale = (2.0 * math.sqrt(2.0)) / max(noise_var, 1e-6)
    llrs: list[float] = []
    for y in symbols:
        llrs.append(y.real * scale)
        llrs.append(y.imag * scale)
    return llrs


def descramble_llrs(llrs: list[float], pci: int, *, offset: int = 0) -> list[float]:
    """Apply Gold-sequence descrambling (sign flip where ``c(n) == 1``) to LLRs."""
    if not (0 <= pci <= 503):
        raise ValueError(f"pci must be in 0..503, got {pci!r}")
    c = gold_sequence(pci, offset + len(llrs))
    return [-llr if c[offset + i] else llr for i, llr in enumerate(llrs)]


# =====================================================================
# 5. End-to-end encoder & wrap-around soft-decision Viterbi decoder
# =====================================================================

def encode_pbch(
    dl_bw_mhz: float,
    phich_duration: int,
    phich_resource: int,
    sfn_msb8: int,
    num_tx_ports: int,
    pci: int,
    *,
    spare: int = 0,
    snr_db: float | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """Encode a full 40 ms normal-CP LTE PBCH burst (1,920 coded bits / 960 QPSK syms)."""
    mib_bits = pack_mib(dl_bw_mhz, phich_duration, phich_resource, sfn_msb8, spare=spare)
    block40 = attach_pbch_crc(mib_bits, num_tx_ports)
    coded120 = tbcc_encode(block40)
    rm1920 = rate_match_pbch(coded120, PBCH_NORMAL_CP_BITS)
    scrambled = scramble_bits(rm1920, pci)
    symbols = qpsk_modulate(scrambled)
    noise_var = 0.25  # nominal scaling when noiseless
    if snr_db is not None:
        noise_var = 10.0 ** (-snr_db / 10.0)
        sigma = math.sqrt(noise_var / 2.0)
        rng = random.Random(seed)
        symbols = [
            s + complex(rng.gauss(0.0, sigma), rng.gauss(0.0, sigma))
            for s in symbols
        ]
    return {
        "mib_bits": mib_bits,
        "block40": block40,
        "coded120": coded120,
        "rm1920": rm1920,
        "scrambled": scrambled,
        "symbols": symbols,
        "noise_var": noise_var,
        "pci": pci,
        "num_tx_ports": num_tx_ports,
    }


def _viterbi_traceback(
    prev_state: list[list[int]],
    prev_bit: list[list[int]],
    end_state: int,
) -> tuple[int, list[int]]:
    bits = [0] * TBCC_INFO_BITS
    s = end_state
    for t in range(TBCC_INFO_BITS - 1, -1, -1):
        bits[t] = prev_bit[t][s]
        s = prev_state[t][s]
    return s, bits


def decode_tbcc_wava(coded120_llrs: list[float], *, max_passes: int = 3) -> dict[str, Any]:
    """Wrap-around soft-decision Viterbi decoder for the 40-bit K=7 LTE PBCH TBCC.

    Runs up to ``max_passes`` iterations, checking tail-biting paths first and
    validating CRC-16 against ``{1, 2, 4}`` TX antenna-port masks.
    """
    if len(coded120_llrs) != 3 * TBCC_INFO_BITS:
        raise ValueError(f"Expected {3 * TBCC_INFO_BITS} LLRs")
    l0 = coded120_llrs[:TBCC_INFO_BITS]
    l1 = coded120_llrs[TBCC_INFO_BITS : 2 * TBCC_INFO_BITS]
    l2 = coded120_llrs[2 * TBCC_INFO_BITS :]

    metrics = [0.0] * 64
    best_fallback: dict[str, Any] | None = None

    for p in range(1, max_passes + 1):
        prev_state = [[0] * 64 for _ in range(TBCC_INFO_BITS)]
        prev_bit = [[0] * 64 for _ in range(TBCC_INFO_BITS)]
        cur = metrics
        for t in range(TBCC_INFO_BITS):
            a0, a1, a2 = l0[t], l1[t], l2[t]
            nxt = [-1e30] * 64
            ps_t = prev_state[t]
            pb_t = prev_bit[t]
            for ns in range(64):
                best_m = -1e30
                best_ps = 0
                best_pb = 0
                for s, bit, b0, b1, b2 in _TBCC_IN[ns]:
                    m = cur[s] + a0 * b0 + a1 * b1 + a2 * b2
                    if m > best_m:
                        best_m = m
                        best_ps = s
                        best_pb = bit
                nxt[ns] = best_m
                ps_t[ns] = best_ps
                pb_t[ns] = best_pb
            cur = nxt

        order = sorted(range(64), key=lambda s: cur[s], reverse=True)
        # First check tail-biting states in descending metric order.
        for s_end in order:
            s_start, bits = _viterbi_traceback(prev_state, prev_bit, s_end)
            if s_start == s_end:
                ports = check_pbch_crc_blind(bits)
                if ports is not None:
                    return {
                        "crc_ok": True,
                        "num_tx_ports": ports,
                        "bits40": bits,
                        "tail_biting": True,
                        "passes_used": p,
                        "metric": round(cur[s_end], 4),
                    }
                if best_fallback is None:
                    best_fallback = {
                        "crc_ok": False,
                        "num_tx_ports": None,
                        "bits40": bits,
                        "tail_biting": True,
                        "passes_used": p,
                        "metric": round(cur[s_end], 4),
                    }

        # Shift metrics for next wrap-around pass to prevent drift.
        max_m = cur[order[0]]
        metrics = [m - max_m for m in cur]

    if best_fallback is not None:
        return best_fallback
    return {
        "crc_ok": False,
        "num_tx_ports": None,
        "bits40": [0] * TBCC_INFO_BITS,
        "tail_biting": False,
        "passes_used": max_passes,
        "metric": 0.0,
    }


def decode_pbch(
    symbols: list[complex],
    pci: int,
    *,
    noise_var: float = 0.25,
    tti_phase: int | None = None,
) -> dict[str, Any]:
    """Decode either a full 40 ms PBCH (960 syms) or a single 10 ms frame (240 syms).

    When given 240 symbols without ``tti_phase``, blindly tries all four 40 ms
    phases ``0..3`` and returns the phase that passes CRC-16 (recovering the
    full 10-bit SFN).
    """
    n_sym = len(symbols)
    if n_sym == PBCH_NORMAL_CP_SYMS:
        llrs = qpsk_demap_llr(symbols, noise_var=noise_var)
        descr = descramble_llrs(llrs, pci, offset=0)
        c120 = rate_dematch_pbch(descr, offset=0)
        res = decode_tbcc_wava(c120)
        out = {
            "decoded": res["crc_ok"],
            "crc_ok": res["crc_ok"],
            "num_tx_ports": res["num_tx_ports"],
            "tail_biting": res["tail_biting"],
            "passes_used": res["passes_used"],
            "metric": res["metric"],
            "tti_phase": 0 if tti_phase is None else tti_phase,
            "mib": None,
        }
        if res["crc_ok"]:
            try:
                out["mib"] = unpack_mib(
                    res["bits40"][:MIB_BITS],
                    tti_phase=out["tti_phase"],
                )
            except ValueError:
                out["decoded"] = False
                out["crc_ok"] = False
        return out

    if n_sym == PBCH_FRAME_BITS // 2:
        phases = (tti_phase,) if tti_phase is not None else (0, 1, 2, 3)
        last: dict[str, Any] = {}
        for ph in phases:
            offset = ph * PBCH_FRAME_BITS
            llrs = qpsk_demap_llr(symbols, noise_var=noise_var)
            descr = descramble_llrs(llrs, pci, offset=offset)
            c120 = rate_dematch_pbch(descr, offset=offset)
            res = decode_tbcc_wava(c120)
            out = {
                "decoded": res["crc_ok"],
                "crc_ok": res["crc_ok"],
                "num_tx_ports": res["num_tx_ports"],
                "tail_biting": res["tail_biting"],
                "passes_used": res["passes_used"],
                "metric": res["metric"],
                "tti_phase": ph,
                "mib": None,
            }
            if res["crc_ok"]:
                try:
                    out["mib"] = unpack_mib(res["bits40"][:MIB_BITS], tti_phase=ph)
                    return out
                except ValueError:
                    out["decoded"] = False
                    out["crc_ok"] = False
            last = out
        return last

    raise ValueError(
        f"Expected {PBCH_NORMAL_CP_SYMS} (40 ms) or {PBCH_FRAME_BITS // 2} (10 ms) QPSK symbols, got {n_sym}"
    )


def run_selftest() -> dict[str, Any]:
    """Run deterministic LTE PBCH/MIB golden-vector self-test."""
    cases: list[dict[str, Any]] = []

    # 1. All 6 downlink bandwidths across 1, 2, 4 TX ports (clean full 40 ms).
    bw_configs = [
        (1.4, 0, 0, 10, 1, 0, 1),
        (3.0, 1, 1, 42, 2, 17, 2),
        (5.0, 0, 2, 99, 4, 123, 3),
        (10.0, 0, 1, 155, 2, 251, 4),
        (15.0, 1, 3, 200, 1, 389, 5),
        (20.0, 0, 0, 255, 4, 503, 6),
    ]
    for bw, dur, res_idx, sfn_msb8, ports, pci, seed in bw_configs:
        enc = encode_pbch(bw, dur, res_idx, sfn_msb8, ports, pci, seed=seed)
        dec = decode_pbch(enc["symbols"], pci, noise_var=enc["noise_var"])
        ok = (
            dec["decoded"]
            and dec["num_tx_ports"] == ports
            and dec["mib"]["dl_bw_mhz"] == bw
            and dec["mib"]["phich_duration"] == dur
            and dec["mib"]["phich_resource"] == res_idx
            and dec["mib"]["sfn_msb8"] == sfn_msb8
        )
        cases.append({
            "case": f"clean_bw_{bw}mhz_tx{ports}_pci{pci}",
            "ok": ok,
            "decoded": dec["decoded"],
            "num_tx_ports": dec["num_tx_ports"],
            "dl_bw_mhz": dec["mib"]["dl_bw_mhz"] if dec["mib"] else None,
            "sfn_msb8": dec["mib"]["sfn_msb8"] if dec["mib"] else None,
            "passes_used": dec["passes_used"],
        })

    # 2. AWGN soft-LLR recovery at -3 dB SNR (40 ms burst benefits from 16x rep).
    enc_awgn = encode_pbch(10.0, 0, 2, 173, 2, 314, snr_db=-3.0, seed=42)
    dec_awgn = decode_pbch(enc_awgn["symbols"], 314, noise_var=enc_awgn["noise_var"])
    cases.append({
        "case": "awgn_m3db_bw10_tx2_pci314",
        "ok": (
            dec_awgn["decoded"]
            and dec_awgn["num_tx_ports"] == 2
            and dec_awgn["mib"]["dl_bw_mhz"] == 10.0
            and dec_awgn["mib"]["sfn_msb8"] == 173
        ),
        "decoded": dec_awgn["decoded"],
        "num_tx_ports": dec_awgn["num_tx_ports"],
        "passes_used": dec_awgn["passes_used"],
        "metric": dec_awgn["metric"],
    })

    # 3. Single 10 ms frame blind 40 ms TTI phase recovery -> full 10-bit SFN.
    enc_10ms = encode_pbch(20.0, 0, 1, 77, 2, 111, seed=7)
    phase = 3
    frame_syms = enc_10ms["symbols"][phase * 240 : (phase + 1) * 240]
    dec_10ms = decode_pbch(frame_syms, 111, noise_var=enc_10ms["noise_var"])
    expected_sfn = (77 << 2) | phase
    cases.append({
        "case": "single_10ms_blind_tti_phase_3",
        "ok": (
            dec_10ms["decoded"]
            and dec_10ms["tti_phase"] == phase
            and dec_10ms["mib"]["sfn"] == expected_sfn
        ),
        "decoded": dec_10ms["decoded"],
        "tti_phase": dec_10ms["tti_phase"],
        "sfn": dec_10ms["mib"]["sfn"] if dec_10ms["mib"] else None,
        "expected_sfn": expected_sfn,
    })

    # 4. Wrong-PCI negative control.
    enc_neg = encode_pbch(10.0, 0, 1, 50, 2, 120, seed=19)
    dec_wrong_pci = decode_pbch(enc_neg["symbols"], 121, noise_var=enc_neg["noise_var"])
    cases.append({
        "case": "wrong_pci_negative_control",
        "ok": not dec_wrong_pci["decoded"],
        "decoded": dec_wrong_pci["decoded"],
        "num_tx_ports": dec_wrong_pci["num_tx_ports"],
    })

    # 5. Heavily corrupted symbols negative control (50% sign inversions).
    bad_syms = [
        -s if (i % 2 == 0) else s
        for i, s in enumerate(enc_neg["symbols"])
    ]
    dec_corrupt = decode_pbch(bad_syms, 120, noise_var=enc_neg["noise_var"])
    cases.append({
        "case": "corrupted_bits_negative_control",
        "ok": not dec_corrupt["decoded"],
        "decoded": dec_corrupt["decoded"],
        "num_tx_ports": dec_corrupt["num_tx_ports"],
    })

    return {
        "schema": "fg-lte-mib-vectors-selftest-v1",
        "passed": all(c["ok"] for c in cases),
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="Run deterministic TS 36.212 / TS 36.211 LTE PBCH/MIB self-test",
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
