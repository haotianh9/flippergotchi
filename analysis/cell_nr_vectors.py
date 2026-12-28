#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Clean-room 3GPP TS 36.211 LTE SSS & TS 38.211 5G NR PSS/SSS golden vectors.

LicenseRef-MITNC-1.0, stdlib-only Python (reuses ``analysis.esp_sdr_iq`` and
``analysis.lte_pss_vectors``). No radio I/O, no third-party GPL/AGPL code.

Provides:
- **LTE SSS (TS 36.211 §6.11.2.1):** full 504-PCI (N_ID^(1) in 0..167,
  N_ID^(2) in 0..2) and subframe (0 vs 5) generator + coherent PSS-aided
  detector @ 1.92 MS/s (128-pt FFT, normal CP 9, SSS one symbol before PSS).
- **5G NR PSS/SSS (TS 38.211 §7.4.2.2 + §7.4.2.3):** full 1008-PCI
  (N_ID^(1) in 0..335, N_ID^(2) in 0..2) generator + coherent detector
  @ 3.84 MS/s (256-pt FFT, CP 18, SSB sym 0 PSS / sym 2 SSS).

Usage:
    python analysis/cell_nr_vectors.py --selftest
"""

from __future__ import annotations

import argparse
import cmath
import json
import math
import random
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import esp_sdr_iq as iq  # noqa: E402
import lte_pss_vectors as lte_pss  # noqa: E402

# ---------- LTE constants (TS 36.211 §6.11) ----------
LTE_SAMPLE_RATE_HZ = lte_pss.SAMPLE_RATE_HZ
LTE_FFT_LEN = lte_pss.FFT_LEN
LTE_CP_LEN = lte_pss.NORMAL_CP_LEN
LTE_SYM_LEN = LTE_FFT_LEN + LTE_CP_LEN  # 137 samples

# ---------- NR constants (TS 38.211 §7.4.2) ----------
NR_SAMPLE_RATE_HZ = 3_840_000.0
NR_FFT_LEN = 256
NR_CP_LEN = 18
NR_SYM_LEN = NR_FFT_LEN + NR_CP_LEN  # 274 samples
NR_DEFAULT_PAPR_DB = 12.0
NR_DEFAULT_MIN_CORR = 0.35


# =====================================================================
# LTE SSS (3GPP TS 36.211 §6.11.2.1)
# =====================================================================

def _build_lte_mseq(taps: tuple[int, ...], length: int = 31) -> list[int]:
    """Generate BPSK (+1/-1) m-sequence from initial state [0, 0, 0, 0, 1]."""
    x = [0, 0, 0, 0, 1] + [0] * (length - 5)
    for i in range(length - 5):
        s = 0
        for t in taps:
            s ^= x[i + t]
        x[i + 5] = s
    return [1 - 2 * bit for bit in x]


LTE_S_TILDE = _build_lte_mseq((2, 0))
LTE_C_TILDE = _build_lte_mseq((3, 0))
LTE_Z_TILDE = _build_lte_mseq((4, 2, 1, 0))


def lte_sss_m0_m1(nid1: int) -> tuple[int, int]:
    """Compute TS 36.211 Table 6.11.2.1-1 indices (m0, m1) for N_ID^(1) in 0..167."""
    if not (0 <= nid1 <= 167):
        raise ValueError(f"nid1 must be in 0..167, got {nid1!r}")
    q_prime = nid1 // 30
    q = (nid1 + q_prime * (q_prime + 1) // 2) // 30
    m_prime = nid1 + q * (q + 1) // 2
    m0 = m_prime % 31
    m1 = (m0 + (m_prime // 31) + 1) % 31
    return m0, m1


def lte_sss_freq_sequence(nid1: int, nid2: int, subframe: int) -> list[int]:
    """Return length-62 BPSK (+1/-1) LTE SSS sequence for (nid1, nid2, sf)."""
    if nid2 not in (0, 1, 2):
        raise ValueError(f"nid2 must be in (0, 1, 2), got {nid2!r}")
    if subframe not in (0, 5):
        raise ValueError(f"subframe must be 0 or 5, got {subframe!r}")

    m0, m1 = lte_sss_m0_m1(nid1)
    s0 = [LTE_S_TILDE[(n + m0) % 31] for n in range(31)]
    s1 = [LTE_S_TILDE[(n + m1) % 31] for n in range(31)]
    c0 = [LTE_C_TILDE[(n + nid2) % 31] for n in range(31)]
    c1 = [LTE_C_TILDE[(n + nid2 + 3) % 31] for n in range(31)]
    z0 = [LTE_Z_TILDE[(n + (m0 % 8)) % 31] for n in range(31)]
    z1 = [LTE_Z_TILDE[(n + (m1 % 8)) % 31] for n in range(31)]

    d = [0] * 62
    for n in range(31):
        if subframe == 0:
            d[2 * n] = s0[n] * c0[n]
            d[2 * n + 1] = s1[n] * c1[n] * z0[n]
        else:
            d[2 * n] = s1[n] * c0[n]
            d[2 * n + 1] = s0[n] * c1[n] * z1[n]
    return d


def _map_lte_62_to_fft(seq: list[complex] | list[int], fft_len: int = LTE_FFT_LEN) -> list[complex]:
    bins = [0j] * fft_len
    for n in range(31):
        bins[fft_len - 31 + n] = complex(seq[n])
    for n in range(31, 62):
        bins[n - 30] = complex(seq[n])
    return bins


def _extract_lte_62_from_fft(bins: list[complex], fft_len: int = LTE_FFT_LEN) -> list[complex]:
    out = [bins[fft_len - 31 + n] for n in range(31)]
    out += [bins[n - 30] for n in range(31, 62)]
    return out


def lte_sss_time_symbol(nid1: int, nid2: int, subframe: int, *, cp_len: int = LTE_CP_LEN) -> list[complex]:
    """Generate one time-domain LTE SSS OFDM symbol with optional cyclic prefix."""
    bins = _map_lte_62_to_fft(lte_sss_freq_sequence(nid1, nid2, subframe), LTE_FFT_LEN)
    useful = lte_pss.ifft_radix2(bins)
    return useful[-cp_len:] + useful if cp_len > 0 else useful


def synthesize_lte_cell_capture(
    nid1: int | None,
    nid2: int | None = None,
    subframe: int = 0,
    *,
    total_len: int = 1024,
    sss_offset: int = 200,
    snr_db: float | None = None,
    phase_rad: float = 0.0,
    seed: int = 0,
) -> list[complex]:
    """Synthesize a capture with LTE SSS (sym 5) immediately followed by PSS (sym 6).

    When ``nid1`` is ``None``, outputs pure unit-variance complex AWGN.
    """
    rng = random.Random(seed)
    buf = [0j] * total_len

    if nid1 is not None:
        if nid2 is None:
            raise ValueError("nid2 required when nid1 is set")
        sss_sym = lte_sss_time_symbol(nid1, nid2, subframe, cp_len=LTE_CP_LEN)
        pss_sym = lte_pss.pss_time_symbol(nid2, fft_len=LTE_FFT_LEN, cp_len=LTE_CP_LEN)
        if sss_offset < 0 or sss_offset + 2 * LTE_SYM_LEN > total_len:
            raise ValueError("SSS+PSS symbols do not fit inside total_len at sss_offset")
        rot = cmath.exp(1j * phase_rad)
        for i, v in enumerate(sss_sym):
            buf[sss_offset + i] = v * rot
        for i, v in enumerate(pss_sym):
            buf[sss_offset + LTE_SYM_LEN + i] = v * rot
        sig_power = sum(abs(v) ** 2 for v in pss_sym) / len(pss_sym)
    else:
        sig_power = 1.0

    if nid1 is None or snr_db is not None:
        noise_power = sig_power if nid1 is None else sig_power / (10.0 ** (snr_db / 10.0))
        sigma = math.sqrt(noise_power / 2.0)
        buf = [x + complex(rng.gauss(0.0, sigma), rng.gauss(0.0, sigma)) for x in buf]
    return buf


def detect_lte_cell(
    samples: list[complex],
    *,
    papr_threshold_db: float = lte_pss.DEFAULT_PAPR_THRESHOLD_DB,
    min_corr: float = lte_pss.DEFAULT_MIN_CORR,
) -> dict[str, Any]:
    """Run LTE PSS detection followed by coherent PSS-aided SSS (full 504 PCI + sf)."""
    pss_res = lte_pss.correlate_pss(
        samples, papr_threshold_db=papr_threshold_db, min_corr=min_corr
    )
    if not pss_res["detected"]:
        return {
            "detected": False,
            "pci": None,
            "nid1": None,
            "nid2": pss_res["nid2"],
            "subframe": None,
            "pss": pss_res,
            "sss_score": 0.0,
        }

    pss_useful_idx = pss_res["peak_index"]
    sss_useful_idx = pss_useful_idx - LTE_SYM_LEN
    if sss_useful_idx < 0 or sss_useful_idx + LTE_FFT_LEN > len(samples):
        return {
            "detected": False,
            "pci": None,
            "nid1": None,
            "nid2": pss_res["nid2"],
            "subframe": None,
            "pss": pss_res,
            "sss_score": 0.0,
        }

    nid2 = int(pss_res["nid2"])
    y_pss = _extract_lte_62_from_fft(
        iq.fft_radix2(samples[pss_useful_idx : pss_useful_idx + LTE_FFT_LEN])
    )
    y_sss = _extract_lte_62_from_fft(
        iq.fft_radix2(samples[sss_useful_idx : sss_useful_idx + LTE_FFT_LEN])
    )
    d_pss = lte_pss.pss_freq_sequence(nid2)
    # Channel estimate on the 62 active subcarriers cancels constant phase/gain.
    eq_sss = [y_sss[k] * (y_pss[k] * d_pss[k].conjugate()).conjugate() for k in range(62)]
    eq_norm = math.sqrt(sum(abs(v) ** 2 for v in eq_sss)) * math.sqrt(62.0)

    best_score = -1e30
    best_nid1 = 0
    best_sf = 0
    for nid1 in range(168):
        for sf in (0, 5):
            cand = lte_sss_freq_sequence(nid1, nid2, sf)
            score = sum(eq_sss[k].real * cand[k] for k in range(62))
            if score > best_score:
                best_score = score
                best_nid1 = nid1
                best_sf = sf

    norm_score = best_score / max(eq_norm, 1e-30)
    return {
        "detected": True,
        "pci": 3 * best_nid1 + nid2,
        "nid1": best_nid1,
        "nid2": nid2,
        "subframe": best_sf,
        "pss": pss_res,
        "sss_score": round(norm_score, 6),
    }


# =====================================================================
# 5G NR PSS & SSS (3GPP TS 38.211 §7.4.2.2 + §7.4.2.3)
# =====================================================================

def _build_nr_mseq(init: list[int], taps: tuple[int, ...], length: int = 127) -> list[int]:
    x = list(init) + [0] * (length - len(init))
    for i in range(length - 7):
        s = 0
        for t in taps:
            s ^= x[i + t]
        x[i + 7] = s
    return [1 - 2 * bit for bit in x]


NR_PSS_BASE = _build_nr_mseq([0, 1, 1, 0, 1, 1, 1], (4, 0))
NR_SSS_X0 = _build_nr_mseq([1, 0, 0, 0, 0, 0, 0], (4, 0))
NR_SSS_X1 = _build_nr_mseq([1, 0, 0, 0, 0, 0, 0], (1, 0))


def nr_pss_freq_sequence(nid2: int) -> list[int]:
    """Return length-127 BPSK (+1/-1) NR PSS sequence (TS 38.211 §7.4.2.2.1)."""
    if nid2 not in (0, 1, 2):
        raise ValueError(f"nid2 must be in (0, 1, 2), got {nid2!r}")
    shift = 43 * nid2
    return [NR_PSS_BASE[(n + shift) % 127] for n in range(127)]


def nr_sss_freq_sequence(nid1: int, nid2: int) -> list[int]:
    """Return length-127 BPSK (+1/-1) NR SSS sequence (TS 38.211 §7.4.2.3.1)."""
    if not (0 <= nid1 <= 335):
        raise ValueError(f"nid1 must be in 0..335, got {nid1!r}")
    if nid2 not in (0, 1, 2):
        raise ValueError(f"nid2 must be in (0, 1, 2), got {nid2!r}")
    m0 = 15 * (nid1 // 112) + 5 * nid2
    m1 = nid1 % 112
    return [NR_SSS_X0[(n + m0) % 127] * NR_SSS_X1[(n + m1) % 127] for n in range(127)]


def _map_nr_127_to_fft(seq: list[int], fft_len: int = NR_FFT_LEN) -> list[complex]:
    bins = [0j] * fft_len
    for n in range(127):
        bins[(n - 63) % fft_len] = complex(seq[n])
    return bins


def _extract_nr_127_from_fft(bins: list[complex], fft_len: int = NR_FFT_LEN) -> list[complex]:
    return [bins[(n - 63) % fft_len] for n in range(127)]


def nr_time_symbol(seq: list[int], *, cp_len: int = NR_CP_LEN, unit_energy: bool = False) -> list[complex]:
    useful = lte_pss.ifft_radix2(_map_nr_127_to_fft(seq, NR_FFT_LEN))
    if unit_energy:
        norm = math.sqrt(sum(abs(x) ** 2 for x in useful))
        if norm > 0.0:
            useful = [x / norm for x in useful]
    return useful[-cp_len:] + useful if cp_len > 0 else useful


def synthesize_nr_ssb_capture(
    nid1: int | None,
    nid2: int | None = None,
    *,
    total_len: int = 1280,
    pss_offset: int = 160,
    snr_db: float | None = None,
    phase_rad: float = 0.0,
    seed: int = 0,
) -> list[complex]:
    """Synthesize an SSB-like capture: sym 0 = NR PSS, sym 2 = NR SSS @ 3.84 MS/s."""
    rng = random.Random(seed)
    buf = [0j] * total_len

    if nid1 is not None:
        if nid2 is None:
            raise ValueError("nid2 required when nid1 is set")
        pss_sym = nr_time_symbol(nr_pss_freq_sequence(nid2), cp_len=NR_CP_LEN)
        sss_sym = nr_time_symbol(nr_sss_freq_sequence(nid1, nid2), cp_len=NR_CP_LEN)
        sss_offset = pss_offset + 2 * NR_SYM_LEN
        if pss_offset < 0 or sss_offset + NR_SYM_LEN > total_len:
            raise ValueError("NR PSS/SSS symbols do not fit inside total_len at pss_offset")
        rot = cmath.exp(1j * phase_rad)
        for i, v in enumerate(pss_sym):
            buf[pss_offset + i] = v * rot
        for i, v in enumerate(sss_sym):
            buf[sss_offset + i] = v * rot
        sig_power = sum(abs(v) ** 2 for v in pss_sym) / len(pss_sym)
    else:
        sig_power = 1.0

    if nid1 is None or snr_db is not None:
        noise_power = sig_power if nid1 is None else sig_power / (10.0 ** (snr_db / 10.0))
        sigma = math.sqrt(noise_power / 2.0)
        buf = [x + complex(rng.gauss(0.0, sigma), rng.gauss(0.0, sigma)) for x in buf]
    return buf


def detect_nr_ssb(
    samples: list[complex],
    *,
    papr_threshold_db: float = NR_DEFAULT_PAPR_DB,
    min_corr: float = NR_DEFAULT_MIN_CORR,
) -> dict[str, Any]:
    """Coherent NR PSS + SSS detector recovering full 1008 PCI (N_ID^(1) 0..335)."""
    n_sig = len(samples)
    if n_sig < NR_FFT_LEN:
        raise ValueError(f"samples must have at least {NR_FFT_LEN} items")

    num_lags = n_sig - NR_FFT_LEN + 1
    energy_prefix = [0.0] * (n_sig + 1)
    for i, s in enumerate(samples):
        energy_prefix[i + 1] = energy_prefix[i] + (s.real * s.real + s.imag * s.imag)

    best_nid2 = 0
    best_lag = 0
    best_pwr = -1.0
    best_papr = 0.0
    best_mag = 0.0

    for nid2 in (0, 1, 2):
        ref = nr_time_symbol(nr_pss_freq_sequence(nid2), cp_len=0, unit_energy=True)
        ref_conj = [x.conjugate() for x in ref]
        lag_best = 0
        pwr_best = 0.0
        sum_pwr = 0.0
        for lag in range(num_lags):
            acc = 0j
            for k in range(NR_FFT_LEN):
                acc += samples[lag + k] * ref_conj[k]
            win_e = energy_prefix[lag + NR_FFT_LEN] - energy_prefix[lag]
            pwr = (acc.real * acc.real + acc.imag * acc.imag) / max(win_e, 1e-30)
            sum_pwr += pwr
            if pwr > pwr_best:
                pwr_best = pwr
                lag_best = lag
        mean_pwr = sum_pwr / num_lags
        papr_db = 10.0 * math.log10(max(pwr_best, 1e-30) / max(mean_pwr, 1e-30))
        if pwr_best > best_pwr:
            best_pwr = pwr_best
            best_nid2 = nid2
            best_lag = lag_best
            best_papr = papr_db
            best_mag = math.sqrt(pwr_best)

    detected_pss = (best_papr >= papr_threshold_db) and (best_mag >= min_corr)
    if not detected_pss:
        return {
            "detected": False,
            "pci": None,
            "nid1": None,
            "nid2": best_nid2,
            "pss_peak_index": best_lag,
            "pss_corr_mag": round(best_mag, 6),
            "pss_papr_db": round(best_papr, 4),
            "sss_score": 0.0,
        }

    sss_useful_idx = best_lag + 2 * NR_SYM_LEN
    if sss_useful_idx + NR_FFT_LEN > n_sig:
        return {
            "detected": False,
            "pci": None,
            "nid1": None,
            "nid2": best_nid2,
            "pss_peak_index": best_lag,
            "pss_corr_mag": round(best_mag, 6),
            "pss_papr_db": round(best_papr, 4),
            "sss_score": 0.0,
        }

    y_pss = _extract_nr_127_from_fft(iq.fft_radix2(samples[best_lag : best_lag + NR_FFT_LEN]))
    y_sss = _extract_nr_127_from_fft(iq.fft_radix2(samples[sss_useful_idx : sss_useful_idx + NR_FFT_LEN]))
    d_pss = nr_pss_freq_sequence(best_nid2)
    eq_sss = [y_sss[k] * (y_pss[k] * d_pss[k]).conjugate() for k in range(127)]
    eq_norm = math.sqrt(sum(abs(v) ** 2 for v in eq_sss)) * math.sqrt(127.0)

    best_score = -1e30
    best_nid1 = 0
    for nid1 in range(336):
        cand = nr_sss_freq_sequence(nid1, best_nid2)
        score = sum(eq_sss[k].real * cand[k] for k in range(127))
        if score > best_score:
            best_score = score
            best_nid1 = nid1

    return {
        "detected": True,
        "pci": 3 * best_nid1 + best_nid2,
        "nid1": best_nid1,
        "nid2": best_nid2,
        "pss_peak_index": best_lag,
        "pss_corr_mag": round(best_mag, 6),
        "pss_papr_db": round(best_papr, 4),
        "sss_score": round(best_score / max(eq_norm, 1e-30), 6),
    }


def run_selftest() -> dict[str, Any]:
    """Run deterministic LTE SSS (504 PCI) + NR PSS/SSS (1008 PCI) self-tests."""
    cases: list[dict[str, Any]] = []

    # LTE SSS: clean across nid2={0,1,2} & sf={0,5}, AWGN 3 dB, noise control.
    lte_tests = [
        ("lte_clean_pci0_sf0", 0, 0, 0, None, 0.0, 1),
        ("lte_clean_pci217_sf5", 72, 1, 5, None, 0.7, 2),
        ("lte_clean_pci503_sf5", 167, 2, 5, None, -1.2, 3),
        ("lte_awgn3db_pci351_sf0", 117, 0, 0, 3.0, 0.4, 4),
    ]
    for name, nid1, nid2, sf, snr, phase, seed in lte_tests:
        cap = synthesize_lte_cell_capture(nid1, nid2, sf, snr_db=snr, phase_rad=phase, seed=seed)
        res = detect_lte_cell(cap)
        exp_pci = 3 * nid1 + nid2
        cases.append({
            "case": name,
            "ok": res["detected"] and res["pci"] == exp_pci and res["subframe"] == sf,
            "detected": res["detected"],
            "pci": res["pci"],
            "expected_pci": exp_pci,
            "subframe": res["subframe"],
            "sss_score": res["sss_score"],
        })

    lte_noise = detect_lte_cell(synthesize_lte_cell_capture(None, seed=99))
    cases.append({
        "case": "lte_noise_negative_control",
        "ok": not lte_noise["detected"],
        "detected": lte_noise["detected"],
        "pci": lte_noise["pci"],
    })

    # 5G NR PSS/SSS: clean across nid2={0,1,2}, AWGN 3 dB, noise control.
    nr_tests = [
        ("nr_clean_pci0", 0, 0, None, 0.0, 11),
        ("nr_clean_pci502", 167, 1, None, 0.9, 12),
        ("nr_clean_pci1007", 335, 2, None, -0.6, 13),
        ("nr_awgn3db_pci742", 247, 1, 3.0, 0.5, 14),
    ]
    for name, nid1, nid2, snr, phase, seed in nr_tests:
        cap = synthesize_nr_ssb_capture(nid1, nid2, snr_db=snr, phase_rad=phase, seed=seed)
        res = detect_nr_ssb(cap)
        exp_pci = 3 * nid1 + nid2
        cases.append({
            "case": name,
            "ok": res["detected"] and res["pci"] == exp_pci,
            "detected": res["detected"],
            "pci": res["pci"],
            "expected_pci": exp_pci,
            "sss_score": res["sss_score"],
        })

    nr_noise = detect_nr_ssb(synthesize_nr_ssb_capture(None, seed=199))
    cases.append({
        "case": "nr_noise_negative_control",
        "ok": not nr_noise["detected"],
        "detected": nr_noise["detected"],
        "pci": nr_noise["pci"],
    })

    return {
        "schema": "fg-cell-nr-vectors-selftest-v1",
        "passed": all(c["ok"] for c in cases),
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="Run deterministic TS 36.211 LTE SSS and TS 38.211 NR PSS/SSS self-test",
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
