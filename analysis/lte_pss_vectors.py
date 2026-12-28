#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Clean-room 3GPP TS 36.211 LTE PSS golden-vector generator & detector.

MITNC-1.0, dependency-free Python (reuses ``analysis.esp_sdr_iq.fft_radix2``).
Generates reference Primary Synchronization Signal (PSS) time-domain symbols
from the published 3GPP TS 36.211 §6.11.1.1 Zadoff-Chu definition (roots
u = 25, 29, 34 for N_ID^(2) = 0, 1, 2), synthesizes noisy/shifted/CFO test
captures, and runs a normalized matched-filter correlator across all three
roots. Intended as an offline R6/WP4 test-vector reference — no radio I/O, no
third-party GPL/AGPL code.

Usage:
    python analysis/lte_pss_vectors.py --selftest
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

SAMPLE_RATE_HZ = 1_920_000.0
FFT_LEN = 128
NORMAL_CP_LEN = 9  # OFDM symbol 6 (slot 0 / slot 10) at 1.92 MS/s
PSS_ROOTS: dict[int, int] = {0: 25, 1: 29, 2: 34}
DEFAULT_PAPR_THRESHOLD_DB = 12.0
DEFAULT_MIN_CORR = 0.35


def ifft_radix2(spectrum: list[complex]) -> list[complex]:
    """Inverse radix-2 FFT via conjugate symmetry using ``esp_sdr_iq.fft_radix2``."""
    n = len(spectrum)
    conj_out = iq.fft_radix2([x.conjugate() for x in spectrum])
    inv_n = 1.0 / n
    return [x.conjugate() * inv_n for x in conj_out]


def pss_freq_sequence(nid2: int) -> list[complex]:
    """Return the 62-element 3GPP TS 36.211 §6.11.1.1 Zadoff-Chu sequence."""
    if nid2 not in PSS_ROOTS:
        raise ValueError(f"nid2 must be in (0, 1, 2), got {nid2!r}")
    u = PSS_ROOTS[nid2]
    seq: list[complex] = []
    for n in range(62):
        if n <= 30:
            phase = -math.pi * u * n * (n + 1) / 63.0
        else:
            phase = -math.pi * u * (n + 1) * (n + 2) / 63.0
        seq.append(cmath.exp(1j * phase))
    return seq


def pss_time_symbol(
    nid2: int,
    *,
    fft_len: int = FFT_LEN,
    cp_len: int = NORMAL_CP_LEN,
    unit_energy: bool = False,
) -> list[complex]:
    """Generate one time-domain PSS OFDM symbol (optional cyclic prefix).

    Maps n=0..30 to negative subcarriers (-31..-1), leaves DC bin 0 empty, and
    maps n=31..61 to positive subcarriers (+1..+31) per TS 36.211 §6.11.1.2.
    """
    if fft_len < 64 or (fft_len & (fft_len - 1)):
        raise ValueError("fft_len must be a power of two >= 64")
    if cp_len < 0 or cp_len >= fft_len:
        raise ValueError("cp_len must satisfy 0 <= cp_len < fft_len")

    bins = [0j] * fft_len
    seq = pss_freq_sequence(nid2)
    for n in range(31):
        bins[fft_len - 31 + n] = seq[n]
    for n in range(31, 62):
        bins[n - 30] = seq[n]

    useful = ifft_radix2(bins)
    if unit_energy:
        norm = math.sqrt(sum(abs(x) ** 2 for x in useful))
        if norm > 0.0:
            useful = [x / norm for x in useful]
    if cp_len > 0:
        return useful[-cp_len:] + useful
    return useful


def synthesize_capture(
    nid2: int | None,
    *,
    total_len: int = 1024,
    offset: int = 200,
    snr_db: float | None = None,
    cfo_hz: float = 0.0,
    sample_rate_hz: float = SAMPLE_RATE_HZ,
    cp_len: int = NORMAL_CP_LEN,
    seed: int = 0,
) -> list[complex]:
    """Synthesize a complex baseband capture containing an optional PSS symbol.

    When ``nid2`` is ``None``, emits pure unit-variance complex AWGN (negative
    control). When ``snr_db`` is ``None``, emits a noiseless signal.
    """
    rng = random.Random(seed)
    buf = [0j] * total_len

    if nid2 is not None:
        sym = pss_time_symbol(nid2, fft_len=FFT_LEN, cp_len=cp_len, unit_energy=False)
        if offset < 0 or offset + len(sym) > total_len:
            raise ValueError("PSS symbol does not fit inside total_len at offset")
        sig_power = sum(abs(x) ** 2 for x in sym) / len(sym)
        for i, val in enumerate(sym):
            idx = offset + i
            rot = cmath.exp(1j * 2.0 * math.pi * cfo_hz * idx / sample_rate_hz)
            buf[idx] = val * rot
    else:
        sig_power = 1.0

    if nid2 is None or snr_db is not None:
        noise_power = sig_power if nid2 is None else sig_power / (10.0 ** (snr_db / 10.0))
        sigma = math.sqrt(noise_power / 2.0)
        buf = [
            x + complex(rng.gauss(0.0, sigma), rng.gauss(0.0, sigma))
            for x in buf
        ]
    return buf


def correlate_pss(
    samples: list[complex],
    *,
    papr_threshold_db: float = DEFAULT_PAPR_THRESHOLD_DB,
    min_corr: float = DEFAULT_MIN_CORR,
) -> dict[str, Any]:
    """Run normalized matched-filter PSS detection across N_ID^(2) in {0, 1, 2}.

    Returns the best candidate along with per-root peak metrics. ``peak_index``
    points to the start of the 128-sample useful symbol (i.e. ``offset + cp_len``
    for a CP-prefixed capture).
    """
    n_sig = len(samples)
    if n_sig < FFT_LEN:
        raise ValueError(f"samples must have at least {FFT_LEN} items")

    num_lags = n_sig - FFT_LEN + 1
    per_root: dict[int, dict[str, Any]] = {}
    best_nid2 = 0
    best_score = -1.0

    # Precompute prefix sums of |samples|^2 for O(1) window energy lookup.
    energy_prefix = [0.0] * (n_sig + 1)
    for i, s in enumerate(samples):
        energy_prefix[i + 1] = energy_prefix[i] + (s.real * s.real + s.imag * s.imag)

    for nid2 in (0, 1, 2):
        ref = pss_time_symbol(nid2, fft_len=FFT_LEN, cp_len=0, unit_energy=True)
        ref_conj = [x.conjugate() for x in ref]

        best_lag = 0
        best_mag = -1.0
        best_pwr = 0.0
        sum_pwr = 0.0

        for lag in range(num_lags):
            acc = 0j
            for k in range(FFT_LEN):
                acc += samples[lag + k] * ref_conj[k]
            win_e = energy_prefix[lag + FFT_LEN] - energy_prefix[lag]
            pwr = (acc.real * acc.real + acc.imag * acc.imag) / max(win_e, 1e-30)
            sum_pwr += pwr
            if pwr > best_pwr:
                best_pwr = pwr
                best_lag = lag
                best_mag = math.sqrt(pwr)

        mean_pwr = sum_pwr / num_lags
        papr_db = 10.0 * math.log10(max(best_pwr, 1e-30) / max(mean_pwr, 1e-30))
        # Estimate noise floor from all lags excluding +/- 2 samples around peak.
        excl = {lag for lag in range(max(0, best_lag - 2), min(num_lags, best_lag + 3))}
        floor_count = num_lags - len(excl)
        if floor_count > 0:
            floor_sum = sum_pwr
            for lag in excl:
                acc = 0j
                for k in range(FFT_LEN):
                    acc += samples[lag + k] * ref_conj[k]
                win_e = energy_prefix[lag + FFT_LEN] - energy_prefix[lag]
                floor_sum -= (acc.real * acc.real + acc.imag * acc.imag) / max(win_e, 1e-30)
            floor_pwr = max(floor_sum / floor_count, 1e-30)
        else:
            floor_pwr = max(mean_pwr, 1e-30)
        snr_est_db = 10.0 * math.log10(max(best_pwr, 1e-30) / floor_pwr)

        per_root[nid2] = {
            "nid2": nid2,
            "root_u": PSS_ROOTS[nid2],
            "peak_index": best_lag,
            "corr_mag": round(best_mag, 6),
            "papr_db": round(papr_db, 4),
            "snr_est_db": round(snr_est_db, 4),
        }
        if best_pwr > best_score:
            best_score = best_pwr
            best_nid2 = nid2

    best = per_root[best_nid2]
    detected = (best["papr_db"] >= papr_threshold_db) and (best["corr_mag"] >= min_corr)
    return {
        "detected": detected,
        "nid2": best["nid2"],
        "root_u": best["root_u"],
        "peak_index": best["peak_index"],
        "corr_mag": best["corr_mag"],
        "papr_db": best["papr_db"],
        "snr_est_db": best["snr_est_db"],
        "thresholds": {
            "papr_db": papr_threshold_db,
            "min_corr": min_corr,
        },
        "per_root": [per_root[i] for i in (0, 1, 2)],
    }


def run_selftest() -> dict[str, Any]:
    """Run deterministic golden-vector checks and return a JSON-serializable report."""
    cases: list[dict[str, Any]] = []
    offset = 200
    expected_useful_idx = offset + NORMAL_CP_LEN

    for nid2 in (0, 1, 2):
        cap = synthesize_capture(nid2, total_len=1024, offset=offset, snr_db=None, seed=nid2)
        res = correlate_pss(cap)
        ok = res["detected"] and res["nid2"] == nid2 and res["peak_index"] == expected_useful_idx
        cases.append({
            "case": f"clean_nid2_{nid2}",
            "ok": ok,
            "detected": res["detected"],
            "nid2": res["nid2"],
            "peak_index": res["peak_index"],
            "corr_mag": res["corr_mag"],
            "papr_db": res["papr_db"],
        })

    cap_snr0 = synthesize_capture(1, total_len=1024, offset=offset, snr_db=0.0, seed=42)
    res_snr0 = correlate_pss(cap_snr0)
    cases.append({
        "case": "awgn_0db_nid2_1",
        "ok": res_snr0["detected"] and res_snr0["nid2"] == 1 and res_snr0["peak_index"] == expected_useful_idx,
        "detected": res_snr0["detected"],
        "nid2": res_snr0["nid2"],
        "peak_index": res_snr0["peak_index"],
        "corr_mag": res_snr0["corr_mag"],
        "papr_db": res_snr0["papr_db"],
    })

    cap_cfo = synthesize_capture(2, total_len=1024, offset=offset, snr_db=10.0, cfo_hz=1500.0, seed=7)
    res_cfo = correlate_pss(cap_cfo)
    cases.append({
        "case": "cfo_1500hz_nid2_2",
        "ok": res_cfo["detected"] and res_cfo["nid2"] == 2 and res_cfo["peak_index"] == expected_useful_idx,
        "detected": res_cfo["detected"],
        "nid2": res_cfo["nid2"],
        "peak_index": res_cfo["peak_index"],
        "corr_mag": res_cfo["corr_mag"],
        "papr_db": res_cfo["papr_db"],
    })

    cap_noise = synthesize_capture(None, total_len=1024, seed=99)
    res_noise = correlate_pss(cap_noise)
    cases.append({
        "case": "noise_only_negative_control",
        "ok": not res_noise["detected"],
        "detected": res_noise["detected"],
        "nid2": res_noise["nid2"],
        "corr_mag": res_noise["corr_mag"],
        "papr_db": res_noise["papr_db"],
    })

    all_ok = all(c["ok"] for c in cases)
    return {
        "schema": "fg-lte-pss-selftest-v1",
        "sample_rate_hz": SAMPLE_RATE_HZ,
        "fft_len": FFT_LEN,
        "cp_len": NORMAL_CP_LEN,
        "passed": all_ok,
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="Run deterministic TS 36.211 PSS golden-vector self-test and emit JSON",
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
