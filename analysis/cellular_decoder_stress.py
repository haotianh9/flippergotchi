#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Cellular LTE/5G NR decoder stress hardening, RF impairment models, and statistical controls.

Original FlipperGotchi offline host DSP module (LicenseRef-MITNC-1.0). Imports
and extends ``analysis/sdr_signal_analysis.py`` and
``analysis/{lte_pss,lte_mib,cell_nr,nr_mib}_vectors.py`` without modifying them.
Runs in stdlib-only Python and accelerates inner kernels with NumPy when
available. No radio I/O, no third-party GPL/AGPL code.

Capabilities:
- **Random sampling phase & blind capture-window modeling:** Full 10 ms LTE
  radio frames (160,000 samples @ 16 MS/s) and 20 ms 5G NR SSB frames (320,000
  samples @ 16 MS/s) with uniformly random 16,380-sample (1.024 ms) burst
  slicing, separating conditional decode rate (given full in-window containment)
  from unconditional blind-phase hit rate ``p_blind`` and multi-burst detection
  curves ``1 - (1 - p_blind)^K``.
- **Multi-antenna LTE PBCH (1, 2, 4 TX ports):** Clean-room 3GPP TS 36.211
  §6.3.4.3 2-TX SFBC Alamouti and 4-TX SFBC-FSTD PBCH synthesis with per-port
  CRS pilots and MRC/SFBC-equalized blind 1/2/4-port CRC-16 mask decoding
  (``0x0000``, ``0xFFFF``, ``0x5555``).
- **Realistic RF impairments & pre-decimation mitigation:** 3GPP TS 36.101
  EPA/EVA tapped-delay-line multipath fading channels, static direct-conversion
  baseband DC offset (20-55 LSB matching measured ESP32-S3 Band 1/7 captures),
  narrowband clock-harmonic spurs, and FFT-domain narrowband spur detection &
  coherent+bin notching prior to FIR decimation.
- **Multi-burst cross-observation combining:** Aggregates ``K`` independent
  discontinuous bursts (strictly respecting per-burst boundaries) via PCI
  majority vote, trimmed-median CFO & ESP32-S3 XTAL ppm estimation
  (``ppm = cfo_hz / f_c_mhz``), and consensus MIB validation.
- **Exact one-sided Clopper-Pearson confidence bounds:** Stdlib-only exact
  binomial upper confidence bound (``1 - alpha^(1/N)`` at ``k = 0``, log-space
  binomial CDF bisection for ``0 < k < N``) for statistically valid ``N >= 300``
  negative-control validation (``p_upper,95 < 1.0%`` at ``k = 0``).

Usage:
    python -B analysis/cellular_decoder_stress.py --selftest
"""

from __future__ import annotations

import argparse
import cmath
import json
import math
import random
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import cell_nr_vectors as cell_nr  # noqa: E402
import esp_sdr_iq as iq  # noqa: E402
import lte_mib_vectors as lte_mib  # noqa: E402
import lte_pss_vectors as lte_pss  # noqa: E402
import nr_mib_vectors as nr_mib  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402

try:
    import numpy as _np  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - stdlib-only CI path
    _np = None

HAS_NUMPY: bool = _np is not None

# =====================================================================
# Frame, Burst, and Multipath Channel Constants
# =====================================================================

S3_RATE_HZ: float = sdr.DEFAULT_S3_RATE_HZ  # 16,000,000.0
BURST_SAMPLES_16M: int = sdr.DEFAULT_S3_BURST_SAMPLES  # 16,380 (1.02375 ms)
LTE_RATE_HZ: float = sdr.LTE_RATE_HZ  # 1,920,000.0
NR_RATE_HZ: float = sdr.NR_RATE_HZ  # 3,840,000.0

# Exact 10 ms LTE radio frame (normal CP): 20 slots x 960 samples @ 1.92 MS/s.
LTE_SLOT_SAMPLES_192: int = 960
LTE_SUBFRAME_SAMPLES_192: int = 1_920
LTE_FRAME_SAMPLES_192: int = 19_200  # 10.0 ms
LTE_FRAME_SAMPLES_16M: int = 160_000  # 10.0 ms exact (19200 * 25 / 3)
LTE_BURST_SAMPLES_192: int = (BURST_SAMPLES_16M * 3) // 25  # 1,965

# Exact 20 ms 5G NR 15 kHz SCS frame: 40 half-ms slots x 1920 samples @ 3.84 MS/s.
NR_HALF_MS_SAMPLES_384: int = 1_920  # sym 0 CP=20 (276) + 6 * (CP=18 -> 274) = 1920
NR_FRAME_SAMPLES_384: int = 76_800  # 20.0 ms (default SSB periodicity)
NR_FRAME_SAMPLES_16M: int = 320_000  # 20.0 ms exact (76800 * 25 / 6)
NR_BURST_SAMPLES_384: int = (BURST_SAMPLES_16M * 6) // 25  # 3,931

# FIR edge-transient guard margins (decimated samples on each burst edge).
LTE_FIR_EDGE_MARGIN_192: int = 10
NR_FIR_EDGE_MARGIN_384: int = 20

# 3GPP TS 36.101 Annex B.2.1 tapped-delay-line multipath profiles: (delay_ns, rel_power_db).
MULTIPATH_PROFILES: dict[str, tuple[tuple[float, float], ...]] = {
    "awgn": ((0.0, 0.0),),
    "epa": (
        (0.0, 0.0),
        (30.0, -1.0),
        (70.0, -2.0),
        (90.0, -3.0),
        (110.0, -8.0),
        (190.0, -17.2),
        (410.0, -20.8),
    ),
    "eva": (
        (0.0, 0.0),
        (30.0, -1.5),
        (150.0, -1.4),
        (310.0, -3.6),
        (370.0, -0.6),
        (710.0, -9.1),
        (1090.0, -7.0),
        (1730.0, -12.0),
        (2510.0, -16.9),
    ),
}

# Measured ESP32-S3 Band 1 (40.1-54.6 LSB) & Band 7 (20.6-23.1 LSB) static DC range.
S3_MEASURED_DC_RANGE_LSB: tuple[float, float] = (20.0, 55.0)
MULTIBURST_K_GRID: tuple[int, ...] = (1, 5, 10, 20, 50)

_INV_SQRT2: float = 1.0 / math.sqrt(2.0)
_SQRT2: float = math.sqrt(2.0)


def _want_numpy(use_numpy: bool | None) -> bool:
    if use_numpy is None:
        return HAS_NUMPY
    return bool(use_numpy and HAS_NUMPY)


# =====================================================================
# 1. Exact One-Sided Clopper-Pearson Upper Confidence Bound (Stdlib)
# =====================================================================


def _binom_cdf_le(k: int, n: int, p: float) -> float:
    """Compute exact P(Binomial(n, p) <= k) in log-space (overflow-safe)."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 0.0
    log_p = math.log(p)
    log_q = math.log1p(-p)
    lg_n1 = math.lgamma(n + 1)
    total = 0.0
    for j in range(k + 1):
        log_term = lg_n1 - math.lgamma(j + 1) - math.lgamma(n - j + 1) + j * log_p + (n - j) * log_q
        if log_term > -745.0:
            total += math.exp(log_term)
    return min(1.0, total)


def clopper_pearson_upper(k: int, n: int, *, alpha: float = 0.05) -> float:
    """Exact one-sided ``(1 - alpha)`` Clopper-Pearson upper confidence bound.

    For ``k = 0`` false positives in ``n`` independent trials, equals the closed
    form ``1 - alpha^(1/n)`` (e.g., ``N=300, k=0, alpha=0.05 -> 0.00993617``,
    or ``0.9936% < 1.0%``). For ``0 < k < n``, solves ``P(Bin(n, p_u) <= k) = alpha``
    by full-precision bisection without requiring SciPy.
    """
    if n <= 0:
        raise ValueError(f"n must be positive, got {n!r}")
    if k < 0 or k > n:
        raise ValueError(f"k must lie in [0, n], got k={k!r}, n={n!r}")
    if not (0.0 < alpha < 1.0):
        raise ValueError(f"alpha must lie in (0, 1), got {alpha!r}")
    if k == 0:
        return 1.0 - (alpha ** (1.0 / n))
    if k == n:
        return 1.0
    lo = k / n
    hi = 1.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if _binom_cdf_le(k, n, mid) > alpha:
            lo = mid
        else:
            hi = mid
    return hi


def multiburst_detection_prob(p_single: float, k_bursts: int) -> float:
    """Analytical independent multi-burst detection probability ``1 - (1 - p)^K``."""
    if k_bursts < 0:
        raise ValueError("k_bursts must be non-negative")
    p = max(0.0, min(1.0, float(p_single)))
    return 1.0 - ((1.0 - p) ** k_bursts)


def empirical_multiburst_curve(
    trial_hits: Sequence[bool],
    k_values: Sequence[int] = MULTIBURST_K_GRID,
    *,
    num_draws: int = 2000,
    seed: int = 12345,
) -> dict[int, dict[str, float]]:
    """Compare analytical ``1 - (1 - p_hat)^K`` vs resampled empirical K-burst hit rate."""
    n = len(trial_hits)
    if n == 0:
        raise ValueError("trial_hits must be non-empty")
    p_hat = sum(1 for h in trial_hits if h) / n
    rng = random.Random(seed)
    out: dict[int, dict[str, float]] = {}
    for k in k_values:
        emp_hits = 0
        for _ in range(num_draws):
            if any(trial_hits[rng.randrange(n)] for _ in range(k)):
                emp_hits += 1
        out[int(k)] = {
            "analytical_from_empirical_p": round(multiburst_detection_prob(p_hat, k), 6),
            "empirical_resampled": round(emp_hits / num_draws, 6),
        }
    return out


# =====================================================================
# 2. Realistic RF Impairments: EPA/EVA Multipath, DC Offset, Spurs & Notching
# =====================================================================


def multipath_rms_delay_spread_ns(profile: str) -> float:
    """Return theoretical RMS delay spread in nanoseconds for a named channel profile."""
    key = profile.lower()
    if key not in MULTIPATH_PROFILES:
        raise ValueError(f"Unsupported multipath profile {profile!r}")
    taps = MULTIPATH_PROFILES[key]
    powers = [10.0 ** (db / 10.0) for _, db in taps]
    p_sum = sum(powers)
    mean_tau = sum(tau * p for (tau, _), p in zip(taps, powers)) / p_sum
    var_tau = sum(((tau - mean_tau) ** 2) * p for (tau, _), p in zip(taps, powers)) / p_sum
    return math.sqrt(max(0.0, var_tau))


def generate_multipath_ir(
    profile: str,
    sample_rate_hz: float = S3_RATE_HZ,
    *,
    seed: int = 0,
    frac_half_taps: int = 4,
    normalize_realization: bool = False,
) -> list[complex]:
    """Generate a discrete-time complex tapped-delay-line impulse response.

    Uses Hann-windowed sinc fractional-delay interpolation for sub-sample tap
    delays (e.g., 30 ns = 0.48 samples at 16 MS/s) with independent Rayleigh
    complex Gaussian tap gains scaled to the 3GPP TS 36.101 power delay profile.
    """
    key = profile.lower()
    if key not in MULTIPATH_PROFILES:
        raise ValueError(f"Unsupported multipath profile {profile!r}")
    taps = MULTIPATH_PROFILES[key]
    if key == "awgn":
        return [1.0 + 0.0j]

    rng = random.Random(seed)
    lin_powers = [10.0 ** (db / 10.0) for _, db in taps]
    total_p = sum(lin_powers)
    norm_powers = [p / total_p for p in lin_powers]

    max_delay_samp = max(tau_ns * 1e-9 * sample_rate_hz for tau_ns, _ in taps)
    # Shift all delays by +frac_half_taps so fractional sinc tails remain causal.
    ir_len = int(math.ceil(max_delay_samp)) + 2 * frac_half_taps + 2
    ir = [0j] * ir_len
    span = 2 * frac_half_taps

    for (tau_ns, _), pwr in zip(taps, norm_powers):
        sigma = math.sqrt(pwr / 2.0)
        coeff = complex(rng.gauss(0.0, sigma), rng.gauss(0.0, sigma))
        d_exact = tau_ns * 1e-9 * sample_rate_hz + frac_half_taps
        center = int(round(d_exact))
        # Build normalized Hann-windowed sinc weights around d_exact.
        weights: list[tuple[int, float]] = []
        w_sum = 0.0
        for m in range(center - frac_half_taps, center + frac_half_taps + 1):
            if 0 <= m < ir_len:
                x = m - d_exact
                sinc = 1.0 if abs(x) < 1e-12 else math.sin(math.pi * x) / (math.pi * x)
                win = 0.5 * (1.0 + math.cos(math.pi * x / (frac_half_taps + 0.5))) if abs(x) <= (frac_half_taps + 0.5) else 0.0
                w = sinc * win
                weights.append((m, w))
                w_sum += w
        if abs(w_sum) > 1e-12:
            for m, w in weights:
                ir[m] += coeff * (w / w_sum)

    # Trim leading zero padding while retaining causal impulse structure.
    if normalize_realization:
        e = math.sqrt(sum(abs(h) ** 2 for h in ir))
        if e > 1e-12:
            ir = [h / e for h in ir]
    # Remove any trailing near-zero bins beyond span.
    while len(ir) > span + 1 and abs(ir[-1]) < 1e-15:
        ir.pop()
    return ir


def apply_multipath_channel(
    samples: Sequence[complex],
    ir: Sequence[complex],
    *,
    group_delay_comp: int | None = None,
    use_numpy: bool | None = None,
) -> list[complex]:
    """Convolve complex baseband samples with multipath impulse response ``ir``.

    Preserves output length equal to ``len(samples)`` and removes the
    ``frac_half_taps`` causal centering shift when ``group_delay_comp`` is set.
    """
    n = len(samples)
    m = len(ir)
    if n == 0 or m == 0:
        return list(samples)
    if m == 1:
        h0 = ir[0]
        if h0 == (1.0 + 0.0j):
            return list(samples)
        if _want_numpy(use_numpy):
            return (_np.asarray(samples, dtype=_np.complex128) * h0).tolist()
        return [z * h0 for z in samples]

    shift = 0 if group_delay_comp is None else max(0, int(group_delay_comp))
    if _want_numpy(use_numpy):
        x = _np.asarray(samples, dtype=_np.complex128)
        h = _np.asarray(ir, dtype=_np.complex128)
        full = _np.convolve(x, h, mode="full")
        end = shift + n
        if end <= full.size:
            return full[shift:end].tolist()
        out_arr = _np.zeros(n, dtype=_np.complex128)
        avail = max(0, full.size - shift)
        out_arr[:avail] = full[shift : shift + avail]
        return out_arr.tolist()

    out = [0j] * n
    for i in range(n):
        idx = i + shift
        acc = 0j
        k_lo = max(0, idx - n + 1)
        k_hi = min(m, idx + 1)
        for k in range(k_lo, k_hi):
            acc += samples[idx - k] * ir[k]
        out[i] = acc
    return out


def inject_rf_impairments_iq8(
    samples: Sequence[complex],
    *,
    sample_rate_hz: float = S3_RATE_HZ,
    sig_power_ref: float = 1.0,
    inband_bw_hz: float = LTE_RATE_HZ,
    snr_db: float | None = 10.0,
    cfo_hz: float = 0.0,
    dc_offset_lsb: complex = 0j,
    spurs: Sequence[tuple[float, float]] = (),
    target_ac_peak_lsb: float | None = None,
    quantize_iq8: bool = True,
    seed: int = 0,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Apply CFO, calibrated wideband AWGN, narrowband spurs, static DC (LSB), and IQ8 packing.

    ``spurs`` is a sequence of ``(freq_hz, power_above_inband_ref_db)`` pairs,
    where ``inband_ref`` is ``max(sig_power_ref, noise_power_inband)``.
    ``dc_offset_lsb`` is added directly in signed 8-bit ADC LSB units (e.g.
    magnitude 20-55 LSB matching measured ESP32-S3 Band 1/7 captures) while
    leaving AGC headroom so DC + AC fits realistically inside ``[-128, 127]``.
    """
    n = len(samples)
    if n == 0:
        raise ValueError("samples must be non-empty")

    work_arr: Any
    noise_inband = (
        0.0
        if snr_db is None
        else (sig_power_ref / (10.0 ** (snr_db / 10.0)))
    )
    noise_full = noise_inband * (sample_rate_hz / inband_bw_hz)
    spur_ref = max(sig_power_ref, noise_inband, 1e-12)

    if _want_numpy(use_numpy):
        arr = _np.asarray(samples, dtype=_np.complex128).copy()
        n_idx = _np.arange(n, dtype=_np.float64)
        if cfo_hz != 0.0:
            arr *= _np.exp((2j * math.pi * cfo_hz / sample_rate_hz) * n_idx)
        np_rng = _np.random.default_rng(seed + 300_007)
        if noise_full > 0.0:
            sigma = math.sqrt(noise_full / 2.0)
            arr += np_rng.normal(0.0, sigma, n) + 1j * np_rng.normal(0.0, sigma, n)
        for sp_idx, (f_hz, lvl_db) in enumerate(spurs):
            amp = math.sqrt(spur_ref * (10.0 ** (lvl_db / 10.0)))
            phi0 = float(np_rng.uniform(-math.pi, math.pi))
            arr += amp * _np.exp((2j * math.pi * f_hz / sample_rate_hz) * n_idx + 1j * phi0)

        dc_mag = abs(dc_offset_lsb)
        if quantize_iq8:
            ac_peak = float(max(_np.max(_np.abs(arr.real)), _np.max(_np.abs(arr.imag)), 1e-12))
            if target_ac_peak_lsb is not None:
                ac_target = float(target_ac_peak_lsb)
            else:
                # Leave headroom for static DC offset inside [-128, 127].
                ac_target = max(24.0, min(96.0, 118.0 - dc_mag))
            scale = ac_target / ac_peak
            arr_lsb = arr * scale + dc_offset_lsb
            iq8_bytes = sdr.iq8_pack(arr_lsb.tolist(), negate_q=True, scale=1.0)
            out_samples = sdr.iq8_unpack(iq8_bytes, negate_q=True)
        else:
            scale = 1.0
            iq8_bytes = None
            out_samples = (arr + dc_offset_lsb).tolist()
    else:
        rng = random.Random(seed)
        buf = list(samples)
        if cfo_hz != 0.0:
            buf = sdr.apply_cfo_correction(buf, -cfo_hz, sample_rate_hz, use_numpy=False)
        if noise_full > 0.0:
            sigma = math.sqrt(noise_full / 2.0)
            buf = [z + complex(rng.gauss(0.0, sigma), rng.gauss(0.0, sigma)) for z in buf]
        for f_hz, lvl_db in spurs:
            amp = math.sqrt(spur_ref * (10.0 ** (lvl_db / 10.0)))
            phi0 = rng.uniform(-math.pi, math.pi)
            step = 2.0 * math.pi * f_hz / sample_rate_hz
            for k in range(n):
                buf[k] += amp * cmath.exp(1j * (step * k + phi0))
        dc_mag = abs(dc_offset_lsb)
        if quantize_iq8:
            ac_peak = max((max(abs(z.real), abs(z.imag)) for z in buf), default=1.0)
            ac_target = (
                float(target_ac_peak_lsb)
                if target_ac_peak_lsb is not None
                else max(24.0, min(96.0, 118.0 - dc_mag))
            )
            scale = ac_target / max(ac_peak, 1e-12)
            scaled = [z * scale + dc_offset_lsb for z in buf]
            iq8_bytes = sdr.iq8_pack(scaled, negate_q=True, scale=1.0)
            out_samples = sdr.iq8_unpack(iq8_bytes, negate_q=True)
        else:
            scale = 1.0
            iq8_bytes = None
            out_samples = [z + dc_offset_lsb for z in buf]

    return {
        "samples": out_samples,
        "iq8_bytes": iq8_bytes,
        "adc_scale": scale,
        "dc_offset_lsb": dc_offset_lsb,
        "spurs": list(spurs),
        "cfo_hz": cfo_hz,
        "snr_db": snr_db,
    }


def detect_and_notch_spurs(
    samples: Sequence[complex],
    sample_rate_hz: float = S3_RATE_HZ,
    *,
    remove_dc: bool = True,
    spur_threshold_db: float = 12.0,
    max_spur_width_bins: int = 4,
    max_notches: int = 8,
    notch_half_bins: int = 3,
    welch_fft_size: int = 1024,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """FFT-domain narrowband spur detection & coherent+bin notching prior to decimation.

    1. Removes complex DC mean (if ``remove_dc=True``).
    2. Computes an averaged Welch PSD (default 1024-pt Hann, 50% overlap) and
       identifies narrowband spectral peaks exceeding their local median floor
       by ``>= spur_threshold_db`` while occupying ``<= max_spur_width_bins``
       above ``local_floor + 6 dB`` (protecting wideband LTE/NR OFDM carriers).
    3. For each detected spur, refines the exact tone frequency, subtracts the
       coherent complex sinusoid (eliminating Dirichlet sidelobes), and applies
       a narrow FFT-domain notch on any residual tone energy above the local
       spectral floor. Clean bursts with zero detected spurs bypass Step 3 with
       zero distortion.
    """
    n = len(samples)
    if n == 0:
        raise ValueError("samples must be non-empty")
    want_np = _want_numpy(use_numpy)

    if want_np:
        arr = _np.asarray(samples, dtype=_np.complex128).copy()
        dc_val = complex(_np.mean(arr)) if remove_dc else 0j
        if remove_dc:
            arr -= dc_val
        work_for_spec: Any = arr
    else:
        buf = list(samples)
        dc_val = (sum(buf) / n) if remove_dc else 0j
        if remove_dc:
            buf = [z - dc_val for z in buf]
        work_for_spec = buf

    n_fft = min(welch_fft_size, sdr._prev_pow2(n))
    if n_fft < 64:
        out_s = arr.tolist() if want_np else buf
        return {
            "samples": out_s,
            "dc_removed": dc_val,
            "spurs_detected": [],
            "notches_applied": 0,
            "max_spur_suppression_db": 0.0,
        }

    sp = sdr.compute_spectrum(
        work_for_spec,
        sample_rate_hz,
        fft_size=n_fft,
        overlap=0.5,
        window="hann",
        remove_dc=False,
        use_numpy=want_np,
    )
    psd_db = sp["psd_db"]
    freqs_hz = sp["freqs_hz"]
    bin_hz = sample_rate_hz / n_fft
    dc_bin = n_fft // 2
    half_win = min(20, max(6, n_fft // 32))

    # Locate narrowband local maxima above local median floor.
    raw_spurs: list[dict[str, Any]] = []
    for k in range(n_fft):
        if abs(k - dc_bin) <= 1:
            continue
        prev_v = psd_db[k - 1] if k > 0 else -1e30
        next_v = psd_db[k + 1] if k + 1 < n_fft else -1e30
        if not (psd_db[k] >= prev_v and psd_db[k] >= next_v):
            continue
        lo = max(0, k - half_win)
        hi = min(n_fft, k + half_win + 1)
        neigh = [psd_db[j] for j in range(lo, hi) if abs(j - k) > 3 and abs(j - dc_bin) > 1]
        if not neigh:
            continue
        local_med = sdr._median(neigh)
        prom = psd_db[k] - local_med
        if prom < spur_threshold_db:
            continue
        # Narrowband width guard: measure contiguous width above local_med + 6 dB.
        cut_db = max(local_med + 6.0, psd_db[k] - 10.0)
        left = k
        while left > 0 and psd_db[left - 1] >= cut_db and (k - left) <= max_spur_width_bins + 2:
            left -= 1
        right = k
        while right + 1 < n_fft and psd_db[right + 1] >= cut_db and (right - k) <= max_spur_width_bins + 2:
            right += 1
        width_bins = right - left + 1
        if width_bins > max_spur_width_bins:
            continue

        # Parabolic sub-bin frequency estimate from Hann log-magnitude peak.
        delta = 0.0
        if 0 < k < n_fft - 1:
            denom = psd_db[k - 1] - 2.0 * psd_db[k] + psd_db[k + 1]
            if abs(denom) > 1e-12:
                delta = max(-0.5, min(0.5, 0.5 * (psd_db[k - 1] - psd_db[k + 1]) / denom))
        raw_spurs.append({
            "bin_index": k,
            "coarse_freq_hz": float(freqs_hz[k] + delta * bin_hz),
            "power_db": round(psd_db[k], 3),
            "local_floor_db": round(local_med, 3),
            "prominence_db": round(prom, 3),
            "width_bins": width_bins,
        })

    # De-duplicate adjacent peaks within 3 bins, keep strongest up to max_notches.
    raw_spurs.sort(key=lambda s: s["prominence_db"], reverse=True)
    selected: list[dict[str, Any]] = []
    for cand in raw_spurs:
        if all(abs(cand["bin_index"] - prev["bin_index"]) > 3 for prev in selected):
            selected.append(cand)
            if len(selected) >= max_notches:
                break

    if not selected:
        out_s = arr.tolist() if want_np else buf
        return {
            "samples": out_s,
            "dc_removed": dc_val,
            "spurs_detected": [],
            "notches_applied": 0,
            "max_spur_suppression_db": 0.0,
        }

    # Refine each narrowband spur and subtract coherent sinusoid (iterative to catch leakage).
    refined_spurs: list[dict[str, Any]] = []
    full_bin_hz = sample_rate_hz / n

    if want_np:
        n_idx = _np.arange(n, dtype=_np.float64)
        spec_pre = _np.fft.fft(arr)
        mag_sq_pre = spec_pre.real * spec_pre.real + spec_pre.imag * spec_pre.imag
        for sp_item in selected:
            # Lock onto exact full-FFT peak bin within +/- 2 Welch bins of coarse_freq_hz.
            f_coarse = sp_item["coarse_freq_hz"]
            k_center = int(round((f_coarse / sample_rate_hz) * n))
            search_half = max(3, int(math.ceil((bin_hz * 1.5) / max(full_bin_hz, 1e-9))))
            cand_bins = [(k_center + off) % n for off in range(-search_half, search_half + 1)]
            best_bi = max(cand_bins, key=lambda b: float(mag_sq_pre[b]))
            # Parabolic interpolation on full-FFT log-magnitude around best_bi.
            p_m1 = math.log(max(float(mag_sq_pre[(best_bi - 1) % n]), 1e-30))
            p_0 = math.log(max(float(mag_sq_pre[best_bi]), 1e-30))
            p_p1 = math.log(max(float(mag_sq_pre[(best_bi + 1) % n]), 1e-30))
            denom = p_m1 - 2.0 * p_0 + p_p1
            delta_b = max(-0.5, min(0.5, 0.5 * (p_m1 - p_p1) / denom)) if abs(denom) > 1e-12 else 0.0
            signed_bin = best_bi if best_bi <= n // 2 else (best_bi - n)
            f_best = (signed_bin + delta_b) * full_bin_hz

            # 2-stage fine matched-tone polish (+/- 120 Hz, +/- 25 Hz) using vectorized complex phasors.
            for step_hz in (max(full_bin_hz * 0.2, 120.0), 25.0):
                grid = f_best + _np.array([-2.0, -1.0, 0.0, 1.0, 2.0]) * step_hz
                # Fast phasor recurrence via exp on 1D vector avoids huge 2D outer exponentiation.
                best_m = -1.0
                best_g = f_best
                for fg in grid:
                    tone_g = _np.exp((-2j * math.pi * float(fg) / sample_rate_hz) * n_idx)
                    m_val = abs(complex(_np.dot(arr, tone_g)))
                    if m_val > best_m:
                        best_m = m_val
                        best_g = float(fg)
                f_best = best_g
            tone = _np.exp((2j * math.pi * f_best / sample_rate_hz) * n_idx)
            amp = complex(_np.vdot(tone, arr) / n)
            arr -= amp * tone
            refined_spurs.append({
                **sp_item,
                "refined_freq_hz": round(f_best, 2),
                "estimated_amp": round(abs(amp), 5),
                "_pre_peak_lin": float(mag_sq_pre[best_bi]),
                "_peak_bin_full": best_bi,
            })

        # Residual narrow FFT-domain notch around detected spur frequencies (for broadened spurs).
        spec_full = _np.fft.fft(arr)
        mag_sq = spec_full.real * spec_full.real + spec_full.imag * spec_full.imag
        notched_any_bin = False
        for sp_item in refined_spurs:
            f_hz = sp_item["refined_freq_hz"]
            k_full = int(round((f_hz / sample_rate_hz) * n)) % n
            neigh_idx = [
                (k_full + off) % n
                for off in range(-24, 25)
                if abs(off) > notch_half_bins + 2
            ]
            floor_lin = float(_np.median(mag_sq[neigh_idx])) if neigh_idx else 0.0
            thr_lin = floor_lin * (10.0 ** (6.0 / 10.0))
            for off in range(-notch_half_bins, notch_half_bins + 1):
                bi = (k_full + off) % n
                if mag_sq[bi] > thr_lin:
                    spec_full[bi] = 0j
                    mag_sq[bi] = floor_lin
                    notched_any_bin = True
        if notched_any_bin:
            arr = _np.fft.ifft(spec_full)
        out_samples = arr.tolist()

        # Measure achieved spur suppression directly from pre/post full-FFT peak bins (avoids 2nd Welch pass).
        max_supp = 0.0
        for sp_item in refined_spurs:
            bi = sp_item.pop("_peak_bin_full")
            pre_lin = max(sp_item.pop("_pre_peak_lin"), 1e-30)
            post_lin = max(float(mag_sq[bi]), 1e-30)
            supp = 10.0 * math.log10(pre_lin / post_lin)
            sp_item["suppression_db"] = round(supp, 2)
            if supp > max_supp:
                max_supp = supp
        return {
            "samples": out_samples,
            "dc_removed": dc_val,
            "spurs_detected": refined_spurs,
            "notches_applied": len(refined_spurs),
            "max_spur_suppression_db": round(max_supp, 2),
        }
    else:
        for sp_item in selected:
            f_best = sp_item["coarse_freq_hz"]

            def _proj(freq_hz: float) -> complex:
                step = -2.0 * math.pi * freq_hz / sample_rate_hz
                w = cmath.exp(1j * step)
                cur = 1.0 + 0.0j
                acc = 0j
                for z in buf:
                    acc += z * cur
                    cur *= w
                return acc

            for step_hz in (bin_hz * 0.25, max(full_bin_hz * 0.5, 250.0), max(full_bin_hz * 0.1, 40.0), 8.0):
                best_f = f_best
                best_m = -1.0
                for m in (-2, -1, 0, 1, 2):
                    fc = f_best + m * step_hz
                    mag = abs(_proj(fc))
                    if mag > best_m:
                        best_m = mag
                        best_f = fc
                f_best = best_f
            amp = _proj(f_best) / n
            step = 2.0 * math.pi * f_best / sample_rate_hz
            w = cmath.exp(1j * step)
            cur = 1.0 + 0.0j
            for idx in range(n):
                buf[idx] -= amp * cur
                cur *= w
            refined_spurs.append({
                **sp_item,
                "refined_freq_hz": round(f_best, 2),
                "estimated_amp": round(abs(amp), 5),
            })

        # Residual narrow FFT-domain notch using radix-2 FFT in stdlib mode.
        n_pad = sdr._next_pow2(n)
        spec_full = iq.fft_radix2(buf + [0j] * (n_pad - n))
        mag_sq = [v.real * v.real + v.imag * v.imag for v in spec_full]
        for sp_item in refined_spurs:
            f_hz = sp_item["refined_freq_hz"]
            k_full = int(round((f_hz / sample_rate_hz) * n_pad)) % n_pad
            neigh_vals = [
                mag_sq[(k_full + off) % n_pad]
                for off in range(-24, 25)
                if abs(off) > notch_half_bins + 2
            ]
            floor_lin = sdr._median(neigh_vals) if neigh_vals else 0.0
            thr_lin = floor_lin * (10.0 ** (6.0 / 10.0))
            for off in range(-notch_half_bins, notch_half_bins + 1):
                bi = (k_full + off) % n_pad
                if mag_sq[bi] > thr_lin:
                    spec_full[bi] = 0j
        out_samples = lte_pss.ifft_radix2(spec_full)[:n]

    # Measure achieved spur suppression on the same Welch PSD grid.
    sp_after = sdr.compute_spectrum(
        out_samples,
        sample_rate_hz,
        fft_size=n_fft,
        overlap=0.5,
        window="hann",
        remove_dc=False,
        use_numpy=want_np,
    )
    max_supp = 0.0
    for sp_item in refined_spurs:
        k = sp_item["bin_index"]
        supp = sp_item["power_db"] - sp_after["psd_db"][k]
        sp_item["after_power_db"] = round(sp_after["psd_db"][k], 3)
        sp_item["suppression_db"] = round(supp, 2)
        if supp > max_supp:
            max_supp = supp

    return {
        "samples": out_samples,
        "dc_removed": dc_val,
        "spurs_detected": refined_spurs,
        "notches_applied": len(refined_spurs),
        "max_spur_suppression_db": round(max_supp, 2),
    }


# =====================================================================
# 3. Multi-Antenna LTE PBCH (1-TX, 2-TX SFBC Alamouti, 4-TX SFBC-FSTD)
# =====================================================================


def sfbc_alamouti_encode_2tx(symbols: Sequence[complex]) -> tuple[list[complex], list[complex]]:
    """3GPP TS 36.211 §6.3.4.3 2-TX SFBC Alamouti precoder.

    Maps consecutive pairs ``(d_{2i}, d_{2i+1})`` onto ports ``(0, 1)``:
    - Port 0: ``(d_{2i}, d_{2i+1}) / sqrt(2)``
    - Port 1: ``(-conj(d_{2i+1}), conj(d_{2i})) / sqrt(2)``
    """
    n = len(symbols)
    if n % 2 != 0:
        raise ValueError("2-TX SFBC requires an even number of modulation symbols")
    p0: list[complex] = []
    p1: list[complex] = []
    for i in range(0, n, 2):
        d0 = symbols[i]
        d1 = symbols[i + 1]
        p0.append(d0 * _INV_SQRT2)
        p0.append(d1 * _INV_SQRT2)
        p1.append(-d1.conjugate() * _INV_SQRT2)
        p1.append(d0.conjugate() * _INV_SQRT2)
    return p0, p1


def sfbc_fstd_encode_4tx(
    symbols: Sequence[complex],
) -> tuple[list[complex], list[complex], list[complex], list[complex]]:
    """3GPP TS 36.211 §6.3.4.3 4-TX SFBC-FSTD precoder.

    Maps consecutive quads ``(d_{4i}, d_{4i+1}, d_{4i+2}, d_{4i+3})``:
    - REs ``(4i, 4i+1)``: 2-TX SFBC Alamouti on Ports ``(0, 2)``, Ports ``(1, 3) = 0``
    - REs ``(4i+2, 4i+3)``: 2-TX SFBC Alamouti on Ports ``(1, 3)``, Ports ``(0, 2) = 0``
    """
    n = len(symbols)
    if n % 4 != 0:
        raise ValueError("4-TX SFBC-FSTD requires symbol count divisible by 4")
    p0: list[complex] = []
    p1: list[complex] = []
    p2: list[complex] = []
    p3: list[complex] = []
    for i in range(0, n, 4):
        d0, d1, d2, d3 = symbols[i], symbols[i + 1], symbols[i + 2], symbols[i + 3]
        # Pair 0 on Ports (0, 2)
        p0.extend((d0 * _INV_SQRT2, d1 * _INV_SQRT2, 0j, 0j))
        p2.extend((-d1.conjugate() * _INV_SQRT2, d0.conjugate() * _INV_SQRT2, 0j, 0j))
        # Pair 1 on Ports (1, 3)
        p1.extend((0j, 0j, d2 * _INV_SQRT2, d3 * _INV_SQRT2))
        p3.extend((0j, 0j, -d3.conjugate() * _INV_SQRT2, d2.conjugate() * _INV_SQRT2))
    return p0, p1, p2, p3


def sfbc_alamouti_combine_mrc(
    rx_symbols: Sequence[complex],
    h_port_a: Sequence[complex],
    h_port_b: Sequence[complex],
    *,
    exact_2x2: bool = False,
) -> tuple[list[complex], float]:
    """Equalize 2-port SFBC Alamouti symbols with MRC LLR weighting.

    Returns ``(soft_symbols, mean_diversity_gain)``. Each returned soft symbol
    is weighted by its local diversity power ``D_i / mean(D)`` so downstream
    ``lte_mib.decode_pbch`` receives exact MRC soft-LLR reliability weighting
    without zero-forcing noise blow-up in deep multipath fades.
    """
    n = len(rx_symbols)
    if n % 2 != 0 or len(h_port_a) != n or len(h_port_b) != n:
        raise ValueError("SFBC combiner inputs must have matching even length")
    if n == 0:
        return [], 1.0

    raw_num: list[complex] = []
    gains: list[float] = []
    for i in range(0, n, 2):
        ra = rx_symbols[i]
        rb = rx_symbols[i + 1]
        h0a, h0b = h_port_a[i], h_port_a[i + 1]
        h1a, h1b = h_port_b[i], h_port_b[i + 1]
        if exact_2x2:
            det = h0a * h0b.conjugate() + h1a * h1b.conjugate()
            g = abs(det)
            # Multiply by conj(det)/|det| phase alignment while keeping MRC weight |det|.
            phase_adj = (det.conjugate() / g) if g > 1e-12 else (1.0 + 0.0j)
            s0 = _SQRT2 * (h0b.conjugate() * ra + h1a * rb.conjugate()) * phase_adj
            s1 = _SQRT2 * (h0a.conjugate() * rb - h1b * ra.conjugate()) * phase_adj.conjugate()
            raw_num.append(s0)
            raw_num.append(s1)
            gains.append(g)
        else:
            h0 = 0.5 * (h0a + h0b)
            h1 = 0.5 * (h1a + h1b)
            g = (h0.real * h0.real + h0.imag * h0.imag) + (h1.real * h1.real + h1.imag * h1.imag)
            s0 = _SQRT2 * (h0.conjugate() * ra + h1 * rb.conjugate())
            s1 = _SQRT2 * (h0.conjugate() * rb - h1 * ra.conjugate())
            raw_num.append(s0)
            raw_num.append(s1)
            gains.append(g)

    mean_g = max(sum(gains) / len(gains), 1e-12)
    inv_mean_g = 1.0 / mean_g
    return [v * inv_mean_g for v in raw_num], mean_g


def _interpolate_crs_72(pilot_map: dict[int, complex]) -> list[complex]:
    """Linearly interpolate sparse CRS channel estimates across all 72 PBCH subcarriers."""
    if not pilot_map:
        return [0j] * 72
    ks = sorted(pilot_map)
    if len(ks) == 1:
        return [pilot_map[ks[0]]] * 72
    out: list[complex] = [0j] * 72
    # Estimate gentle linear edge slope from first/last two pilots (clamped for noise safety).
    k0, k1 = ks[0], ks[1]
    kn1, kn = ks[-2], ks[-1]
    slope_lo = (pilot_map[k1] - pilot_map[k0]) / float(k1 - k0)
    slope_hi = (pilot_map[kn] - pilot_map[kn1]) / float(kn - kn1)

    p_idx = 0
    for k in range(72):
        if k <= k0:
            out[k] = pilot_map[k0] + slope_lo * float(k - k0) * 0.5
        elif k >= kn:
            out[k] = pilot_map[kn] + slope_hi * float(k - kn) * 0.5
        else:
            while p_idx + 1 < len(ks) and ks[p_idx + 1] < k:
                p_idx += 1
            ka, kb = ks[p_idx], ks[p_idx + 1]
            alpha = (k - ka) / float(kb - ka)
            out[k] = pilot_map[ka] * (1.0 - alpha) + pilot_map[kb] * alpha
    return out


def _estimate_crs_nvar(pilot_map: dict[int, complex]) -> float:
    """Estimate normalized AWGN variance from 2nd differences of ordered CRS pilots."""
    ks = sorted(pilot_map)
    if len(ks) < 3:
        return 0.25
    vals = [pilot_map[k] for k in ks]
    h_pow = sum(abs(v) ** 2 for v in vals) / len(vals)
    diff_sum = 0.0
    for i in range(1, len(vals) - 1):
        err = vals[i] - 0.5 * (vals[i - 1] + vals[i + 1])
        diff_sum += err.real * err.real + err.imag * err.imag
    nvar = (diff_sum / (max(1, len(vals) - 2) * 1.5)) / max(h_pow, 1e-12)
    return max(0.02, min(10.0, nvar))


def _lte_slot_sym_offsets(slot_idx: int) -> list[tuple[int, int]]:
    """Return ``[(cp_start, cp_len), ...]`` for symbols 0..6 of LTE slot ``slot_idx`` at 1.92 MS/s."""
    base = slot_idx * LTE_SLOT_SAMPLES_192
    out = [(base, 10)]
    cur = base + 138
    for _ in range(1, 7):
        out.append((cur, 9))
        cur += 137
    return out


def _place_lte_crs_bins(
    bins_per_port: list[list[complex]],
    slot_idx: int,
    sym_in_slot: int,
    pci: int,
    num_tx_ports: int,
) -> set[int]:
    """Populate 3GPP TS 36.211 §6.10.1.2 CRS REs for 1, 2, or 4 ports; return used k_idx set."""
    used: set[int] = set()
    v_shift = pci % 6
    if sym_in_slot == 0:
        crs = sdr._lte_crs_seq(slot_idx, 0, pci, n_rb=6)
        for m, val in enumerate(crs):
            k0 = 6 * m + v_shift
            if k0 < 72:
                bins_per_port[0][sdr._lte_pbch_bin(k0)] = val
                used.add(k0)
            if num_tx_ports >= 2:
                k1 = 6 * m + ((v_shift + 3) % 6)
                if k1 < 72:
                    bins_per_port[1][sdr._lte_pbch_bin(k1)] = val
                    used.add(k1)
    elif sym_in_slot == 4:
        crs = sdr._lte_crs_seq(slot_idx, 4, pci, n_rb=6)
        for m, val in enumerate(crs):
            k0 = 6 * m + ((v_shift + 3) % 6)
            if k0 < 72:
                bins_per_port[0][sdr._lte_pbch_bin(k0)] = val
                used.add(k0)
            if num_tx_ports >= 2:
                k1 = 6 * m + v_shift
                if k1 < 72:
                    bins_per_port[1][sdr._lte_pbch_bin(k1)] = val
                    used.add(k1)
    elif sym_in_slot == 1 and num_tx_ports == 4:
        crs = sdr._lte_crs_seq(slot_idx, 1, pci, n_rb=6)
        v2 = 3 * (slot_idx % 2)
        v3 = 3 * ((slot_idx + 1) % 2)
        for m, val in enumerate(crs):
            k2 = 6 * m + ((v_shift + v2) % 6)
            k3 = 6 * m + ((v_shift + v3) % 6)
            if k2 < 72:
                bins_per_port[2][sdr._lte_pbch_bin(k2)] = val
                used.add(k2)
            if k3 < 72:
                bins_per_port[3][sdr._lte_pbch_bin(k3)] = val
                used.add(k3)
    return used


def synthesize_lte_multiport_ofdm_192(
    pci: int,
    *,
    num_tx_ports: int = 1,
    subframe: int = 0,
    dl_bw_mhz: float = 10.0,
    phich_duration: int = 0,
    phich_resource: int = 0,
    sfn: int = 348,
    total_len: int = LTE_BURST_SAMPLES_192,
    sss_offset: int = 300,
    fill_background: bool = False,
    seed: int = 0,
) -> dict[str, Any]:
    """Synthesize per-antenna-port 1.92 MS/s LTE OFDM waveforms (1, 2, or 4 TX ports).

    Port 0 carries PSS/SSS; PBCH carries 1-TX, 2-TX SFBC Alamouti, or 4-TX
    SFBC-FSTD with exact 3GPP TS 36.211 CRS pilots on all active ports.
    """
    if not (0 <= pci <= 503):
        raise ValueError(f"pci must be in 0..503, got {pci!r}")
    if num_tx_ports not in (1, 2, 4):
        raise ValueError(f"num_tx_ports must be 1, 2, or 4, got {num_tx_ports!r}")
    if subframe not in (0, 5):
        raise ValueError(f"subframe must be 0 or 5, got {subframe!r}")

    nid1 = pci // 3
    nid2 = pci % 3
    port_bufs: list[list[complex]] = [[0j] * total_len for _ in range(num_tx_ports)]

    sss_sym = cell_nr.lte_sss_time_symbol(nid1, nid2, subframe, cp_len=lte_pss.NORMAL_CP_LEN)
    pss_sym = lte_pss.pss_time_symbol(nid2, fft_len=lte_pss.FFT_LEN, cp_len=lte_pss.NORMAL_CP_LEN)
    pss_cp_off = sss_offset + cell_nr.LTE_SYM_LEN
    pss_useful_idx = pss_cp_off + lte_pss.NORMAL_CP_LEN
    pbch_end = pss_useful_idx + lte_pss.FFT_LEN + 10 + 3 * cell_nr.LTE_SYM_LEN + lte_pss.FFT_LEN
    if sss_offset < 0 or (subframe == 0 and pbch_end > total_len) or (pss_useful_idx + lte_pss.FFT_LEN > total_len):
        raise ValueError("LTE symbols do not fit inside total_len at sss_offset")

    for i, v in enumerate(sss_sym):
        port_bufs[0][sss_offset + i] = v
    for i, v in enumerate(pss_sym):
        port_bufs[0][pss_cp_off + i] = v

    slot0 = 2 * subframe
    # Optional slot 0 sym 4 CRS before SSS.
    if sss_offset >= cell_nr.LTE_SYM_LEN:
        bins_p = [[0j] * lte_pss.FFT_LEN for _ in range(num_tx_ports)]
        _place_lte_crs_bins(bins_p, slot0, 4, pci, num_tx_ports)
        off4 = sss_offset - cell_nr.LTE_SYM_LEN
        for p in range(num_tx_ports):
            u = lte_pss.ifft_radix2(bins_p[p])
            sym = u[-9:] + u
            for i, v in enumerate(sym):
                port_bufs[p][off4 + i] = v

    if subframe == 0:
        tti_phase = sfn & 0x3
        sfn_msb8 = (sfn >> 2) & 0xFF
        enc = lte_mib.encode_pbch(
            dl_bw_mhz, phich_duration, phich_resource, sfn_msb8, num_tx_ports, pci
        )
        frame_syms = enc["symbols"][tti_phase * 240 : (tti_phase + 1) * 240]
        if num_tx_ports == 1:
            coded_ports = [frame_syms]
        elif num_tx_ports == 2:
            p0_s, p1_s = sfbc_alamouti_encode_2tx(frame_syms)
            coded_ports = [p0_s, p1_s]
        else:
            p0_s, p1_s, p2_s, p3_s = sfbc_fstd_encode_4tx(frame_syms)
            coded_ports = [p0_s, p1_s, p2_s, p3_s]

        cur_off = pss_useful_idx + lte_pss.FFT_LEN
        in_pos = 0
        slot1 = slot0 + 1
        for s in range(4):
            cp = 10 if s == 0 else 9
            bins_p = [[0j] * lte_pss.FFT_LEN for _ in range(num_tx_ports)]
            if s in (0, 1):
                _place_lte_crs_bins(bins_p, slot1, s, pci, num_tx_ports)
            for k_idx in range(72):
                if s < 2 and (k_idx % 3) == (pci % 3):
                    continue
                b = sdr._lte_pbch_bin(k_idx)
                for p in range(num_tx_ports):
                    bins_p[p][b] = coded_ports[p][in_pos]
                in_pos += 1
            for p in range(num_tx_ports):
                u = lte_pss.ifft_radix2(bins_p[p])
                sym = u[-cp:] + u
                for i, v in enumerate(sym):
                    port_bufs[p][cur_off + i] = v
            cur_off += lte_pss.FFT_LEN + cp

        if cur_off + cell_nr.LTE_SYM_LEN <= total_len:
            bins_p = [[0j] * lte_pss.FFT_LEN for _ in range(num_tx_ports)]
            _place_lte_crs_bins(bins_p, slot1, 4, pci, num_tx_ports)
            for p in range(num_tx_ports):
                u = lte_pss.ifft_radix2(bins_p[p])
                sym = u[-9:] + u
                for i, v in enumerate(sym):
                    port_bufs[p][cur_off + i] = v

    if fill_background:
        # Optional low-overhead QPSK background filler outside sync/PBCH symbols.
        rng = random.Random(seed + 41)
        qpsk = (
            complex(_INV_SQRT2, _INV_SQRT2),
            complex(_INV_SQRT2, -_INV_SQRT2),
            complex(-_INV_SQRT2, _INV_SQRT2),
            complex(-_INV_SQRT2, -_INV_SQRT2),
        )
        busy_start = max(0, sss_offset - cell_nr.LTE_SYM_LEN)
        busy_end = min(total_len, pbch_end + cell_nr.LTE_SYM_LEN)
        pos = 0
        while pos + cell_nr.LTE_SYM_LEN <= total_len:
            if not (pos + cell_nr.LTE_SYM_LEN > busy_start and pos < busy_end):
                bins = [0j] * lte_pss.FFT_LEN
                for k_idx in range(72):
                    bins[sdr._lte_pbch_bin(k_idx)] = qpsk[rng.randrange(4)]
                u = lte_pss.ifft_radix2(bins)
                sym = u[-9:] + u
                for i, v in enumerate(sym):
                    port_bufs[0][pos + i] = v
            pos += cell_nr.LTE_SYM_LEN

    sig_power = sum(abs(v) ** 2 for v in pss_sym) / len(pss_sym)
    return {
        "port_samples_192": port_bufs,
        "pci": pci,
        "num_tx_ports": num_tx_ports,
        "subframe": subframe,
        "sfn": sfn,
        "dl_bw_mhz": dl_bw_mhz,
        "sss_offset": sss_offset,
        "pss_useful_index": pss_useful_idx,
        "sig_power": sig_power,
    }


def synthesize_lte_multiport_burst_16msps(
    pci: int,
    *,
    num_tx_ports: int = 2,
    channel_profile: str = "awgn",
    snr_db: float | None = 10.0,
    cfo_hz: float = 0.0,
    dl_bw_mhz: float = 10.0,
    sfn: int = 348,
    dc_offset_lsb: complex = 0j,
    spurs: Sequence[tuple[float, float]] = (),
    sss_offset_192: int | None = None,
    quantize_iq8: bool = True,
    seed: int = 0,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Synthesize a 16,380-sample 16 MS/s multi-antenna LTE burst through multipath + RF impairments."""
    rng = random.Random(seed)
    n_192 = LTE_BURST_SAMPLES_192 + 8
    if sss_offset_192 is None:
        sss_offset_192 = rng.randint(cell_nr.LTE_SYM_LEN + 20, max(cell_nr.LTE_SYM_LEN + 20, n_192 - 940))

    base = synthesize_lte_multiport_ofdm_192(
        pci,
        num_tx_ports=num_tx_ports,
        subframe=0,
        dl_bw_mhz=dl_bw_mhz,
        sfn=sfn,
        total_len=n_192,
        sss_offset=sss_offset_192,
        seed=seed,
    )

    want_np = _want_numpy(use_numpy)
    # Upsample each TX antenna port to 16 MS/s and pass through independent multipath channel.
    combined_16m: Any = (
        _np.zeros(BURST_SAMPLES_16M, dtype=_np.complex128) if want_np else [0j] * BURST_SAMPLES_16M
    )
    port_irs: list[list[complex]] = []
    for p in range(num_tx_ports):
        up_p = sdr.fir_resample_rational(
            base["port_samples_192"][p],
            25,
            3,
            half_lobes=10,
            cutoff_ratio=0.90,
            kaiser_beta=6.5,
            use_numpy=want_np,
        )[:BURST_SAMPLES_16M]
        if len(up_p) < BURST_SAMPLES_16M:
            up_p.extend([0j] * (BURST_SAMPLES_16M - len(up_p)))
        # Give each TX port an independent Rayleigh channel (and random phase on AWGN).
        if channel_profile.lower() == "awgn":
            phi_p = rng.uniform(-math.pi, math.pi)
            ir_p = [cmath.exp(1j * phi_p)]
            ch_p = apply_multipath_channel(up_p, ir_p, group_delay_comp=0, use_numpy=want_np)
        else:
            ir_p = generate_multipath_ir(
                channel_profile, S3_RATE_HZ, seed=seed * 31 + 997 * p + 17, frac_half_taps=4
            )
            ch_p = apply_multipath_channel(up_p, ir_p, group_delay_comp=4, use_numpy=want_np)
        port_irs.append(ir_p)
        if want_np:
            combined_16m += _np.asarray(ch_p, dtype=_np.complex128)
        else:
            combined_16m = [a + b for a, b in zip(combined_16m, ch_p)]

    rx_samples = combined_16m.tolist() if want_np else combined_16m
    imp = inject_rf_impairments_iq8(
        rx_samples,
        sample_rate_hz=S3_RATE_HZ,
        sig_power_ref=base["sig_power"],
        inband_bw_hz=LTE_RATE_HZ,
        snr_db=snr_db,
        cfo_hz=cfo_hz,
        dc_offset_lsb=dc_offset_lsb,
        spurs=spurs,
        quantize_iq8=quantize_iq8,
        seed=seed + 500_003,
        use_numpy=want_np,
    )
    return {
        **imp,
        "pci": pci,
        "num_tx_ports": num_tx_ports,
        "sfn": sfn,
        "dl_bw_mhz": dl_bw_mhz,
        "channel_profile": channel_profile.lower(),
        "sss_offset_192": sss_offset_192,
        "expected_pss_192": base["pss_useful_index"],
        "port_ir_lengths": [len(h) for h in port_irs],
    }


def decode_lte_pbch_multiport(
    samples_192: Sequence[complex],
    pss_idx: int,
    pci: int,
    *,
    try_timing_offsets: Sequence[int] = (0, -1),
) -> dict[str, Any]:
    """Blind 1/2/4-port CRS+SFBC MRC LTE PBCH/MIB decoder.

    Orders 1-TX (``0x0000``), 2-TX SFBC Alamouti (``0xFFFF``), and 4-TX
    SFBC-FSTD (``0x5555``) hypotheses by observed CRS port power so the active
    antenna configuration locks on the first Viterbi attempt, with PSS-channel
    fallback for CRS-less bursts and CP timing-advance recovery for EVA fades.
    """
    n_sig = len(samples_192)
    nid2 = pci % 3
    v_shift = pci % 6
    crs_s0 = sdr._lte_crs_seq(1, 0, pci, n_rb=6)
    crs_s1 = sdr._lte_crs_seq(1, 1, pci, n_rb=6)
    d_pss = lte_pss.pss_freq_sequence(nid2)

    for dt in try_timing_offsets:
        p_idx = pss_idx + dt
        sym_offs = (
            p_idx + lte_pss.FFT_LEN + 10,
            p_idx + lte_pss.FFT_LEN + 10 + cell_nr.LTE_SYM_LEN,
            p_idx + lte_pss.FFT_LEN + 10 + 2 * cell_nr.LTE_SYM_LEN,
            p_idx + lte_pss.FFT_LEN + 10 + 3 * cell_nr.LTE_SYM_LEN,
        )
        if p_idx < 0 or sym_offs[3] + lte_pss.FFT_LEN > n_sig:
            continue

        y_pss_fft = iq.fft_radix2(list(samples_192[p_idx : p_idx + lte_pss.FFT_LEN]))
        y_pss = cell_nr._extract_lte_62_from_fft(y_pss_fft, lte_pss.FFT_LEN)
        h_pss = [y_pss[k] * d_pss[k].conjugate() for k in range(62)]
        p_pss = sum(abs(v) ** 2 for v in h_pss) / 62.0

        y_pbch_ffts = [
            iq.fft_radix2(list(samples_192[sym_offs[s] : sym_offs[s] + lte_pss.FFT_LEN]))
            for s in range(4)
        ]

        # Extract per-port CRS channel estimates from slot 1 symbols 0 and 1.
        p0_map: dict[int, complex] = {}
        p1_map: dict[int, complex] = {}
        p2_map: dict[int, complex] = {}
        p3_map: dict[int, complex] = {}
        for m in range(12):
            k0 = 6 * m + v_shift
            k1 = 6 * m + ((v_shift + 3) % 6)
            if k0 < 72:
                p0_map[k0] = y_pbch_ffts[0][sdr._lte_pbch_bin(k0)] * crs_s0[m].conjugate()
                p3_map[k0] = y_pbch_ffts[1][sdr._lte_pbch_bin(k0)] * crs_s1[m].conjugate()
            if k1 < 72:
                p1_map[k1] = y_pbch_ffts[0][sdr._lte_pbch_bin(k1)] * crs_s0[m].conjugate()
                p2_map[k1] = y_pbch_ffts[1][sdr._lte_pbch_bin(k1)] * crs_s1[m].conjugate()

        h0_72 = _interpolate_crs_72(p0_map)
        h1_72 = _interpolate_crs_72(p1_map)
        h2_72 = _interpolate_crs_72(p2_map)
        h3_72 = _interpolate_crs_72(p3_map)

        p0_pwr = sum(abs(v) ** 2 for v in p0_map.values()) / max(1, len(p0_map))
        p1_pwr = sum(abs(v) ** 2 for v in p1_map.values()) / max(1, len(p1_map))
        p2_pwr = sum(abs(v) ** 2 for v in p2_map.values()) / max(1, len(p2_map))
        p3_pwr = sum(abs(v) ** 2 for v in p3_map.values()) / max(1, len(p3_map))
        has_crs0 = p0_pwr > 0.20 * max(p_pss, 1e-12)
        nvar = _estimate_crs_nvar(p0_map) if has_crs0 else 0.25

        # Gather the 240 PBCH RE observations and matching per-port channel vectors.
        rx_240: list[complex] = []
        h0_240: list[complex] = []
        h1_240: list[complex] = []
        h2_240: list[complex] = []
        h3_240: list[complex] = []
        for s in range(4):
            yf = y_pbch_ffts[s]
            for k_idx in range(72):
                if s < 2 and (k_idx % 3) == (pci % 3):
                    continue
                rx_240.append(yf[sdr._lte_pbch_bin(k_idx)])
                h0_240.append(h0_72[k_idx])
                h1_240.append(h1_72[k_idx])
                h2_240.append(h2_72[k_idx])
                h3_240.append(h3_72[k_idx])

        def _try_1tx() -> dict[str, Any] | None:
            mean_h0 = max(sum(abs(v) ** 2 for v in h0_240) / 240.0, 1e-12)
            soft_1tx = [(y * h.conjugate()) / mean_h0 for y, h in zip(rx_240, h0_240)]
            dec1 = lte_mib.decode_pbch(soft_1tx, pci, noise_var=nvar)
            if dec1["decoded"] and dec1["num_tx_ports"] == 1:
                return {**dec1, "equalizer": "crs_1tx_mrc", "timing_offset_samples": dt}
            return None

        def _try_2tx() -> dict[str, Any] | None:
            flags = ((False, "crs_2tx_sfbc_mrc"), (True, "crs_2tx_sfbc_2x2")) if dt == 0 else ((False, "crs_2tx_sfbc_mrc"),)
            for exact_flag, eq_name in flags:
                soft_2tx, _ = sfbc_alamouti_combine_mrc(rx_240, h0_240, h1_240, exact_2x2=exact_flag)
                dec2 = lte_mib.decode_pbch(soft_2tx, pci, noise_var=nvar)
                if dec2["decoded"] and dec2["num_tx_ports"] == 2:
                    return {**dec2, "equalizer": eq_name, "timing_offset_samples": dt}
            return None

        def _try_4tx() -> dict[str, Any] | None:
            rx_02: list[complex] = []
            h0_02: list[complex] = []
            h2_02: list[complex] = []
            rx_13: list[complex] = []
            h1_13: list[complex] = []
            h3_13: list[complex] = []
            for q in range(0, 240, 4):
                rx_02.extend((rx_240[q], rx_240[q + 1]))
                h0_02.extend((h0_240[q], h0_240[q + 1]))
                h2_02.extend((h2_240[q], h2_240[q + 1]))
                rx_13.extend((rx_240[q + 2], rx_240[q + 3]))
                h1_13.extend((h1_240[q + 2], h1_240[q + 3]))
                h3_13.extend((h3_240[q + 2], h3_240[q + 3]))
            flags = ((False, "crs_4tx_sfbc_fstd_mrc"), (True, "crs_4tx_sfbc_fstd_2x2")) if dt == 0 else ((False, "crs_4tx_sfbc_fstd_mrc"),)
            for exact_flag, eq_name in flags:
                s_02, g_02 = sfbc_alamouti_combine_mrc(rx_02, h0_02, h2_02, exact_2x2=exact_flag)
                s_13, g_13 = sfbc_alamouti_combine_mrc(rx_13, h1_13, h3_13, exact_2x2=exact_flag)
                g_avg = max(0.5 * (g_02 + g_13), 1e-12)
                w02 = g_02 / g_avg
                w13 = g_13 / g_avg
                soft_4tx: list[complex] = []
                for idx_q in range(60):
                    soft_4tx.append(s_02[2 * idx_q] * w02)
                    soft_4tx.append(s_02[2 * idx_q + 1] * w02)
                    soft_4tx.append(s_13[2 * idx_q] * w13)
                    soft_4tx.append(s_13[2 * idx_q + 1] * w13)
                dec4 = lte_mib.decode_pbch(soft_4tx, pci, noise_var=nvar)
                if dec4["decoded"] and dec4["num_tx_ports"] == 4:
                    return {**dec4, "equalizer": eq_name, "timing_offset_samples": dt}
            return None

        if has_crs0:
            # Order candidate port hypotheses by measured CRS port power signature.
            has_p1 = p1_pwr > 0.04 * max(p0_pwr, 1e-12)
            has_p23 = (p2_pwr + p3_pwr) > 0.08 * max(p0_pwr + p1_pwr, 1e-12)
            if has_p23 and (p2_pwr + p3_pwr) > 0.25 * max(p0_pwr + p1_pwr, 1e-12):
                order = (4, 2, 1)
            elif has_p1 and p1_pwr > 0.15 * max(p0_pwr, 1e-12):
                order = (2, 4, 1) if has_p23 else (2, 1)
            else:
                order = (1, 2, 4) if has_p23 else ((1, 2) if has_p1 else (1,))
            # On shifted timing offsets (dt != 0), test only the top 2 CRS-indicated hypotheses.
            if dt != 0:
                order = order[:2]
            for hp in order:
                res_hp = _try_1tx() if hp == 1 else (_try_2tx() if hp == 2 else _try_4tx())
                if res_hp is not None:
                    return res_hp
        else:
            # PSS-channel MRC fallback (supports CRS-less bursts from sdr_signal_analysis).
            slope_acc = 0j
            for k in range(61):
                if k != 30:
                    slope_acc += h_pss[k + 1] * h_pss[k].conjugate()
            dphi = math.atan2(slope_acc.imag, slope_acc.real)
            h_pss_72: list[complex] = []
            for k_idx in range(72):
                if k_idx < 5:
                    h_pss_72.append(h_pss[0] * cmath.exp(1j * dphi * (k_idx - 5)))
                elif k_idx >= 67:
                    h_pss_72.append(h_pss[61] * cmath.exp(1j * dphi * (k_idx - 66)))
                else:
                    h_pss_72.append(h_pss[k_idx - 5])
            h_pss_240: list[complex] = []
            for s in range(4):
                for k_idx in range(72):
                    if s < 2 and (k_idx % 3) == (pci % 3):
                        continue
                    h_pss_240.append(h_pss_72[k_idx])
            mean_hp = max(sum(abs(v) ** 2 for v in h_pss_240) / 240.0, 1e-12)
            soft_pss = [(y * h.conjugate()) / mean_hp for y, h in zip(rx_240, h_pss_240)]
            dec_pss = lte_mib.decode_pbch(soft_pss, pci, noise_var=0.25)
            if dec_pss["decoded"] and dec_pss["num_tx_ports"] == 1:
                return {**dec_pss, "equalizer": "pss_1tx_mrc", "timing_offset_samples": dt}

    return {
        "decoded": False,
        "crc_ok": False,
        "num_tx_ports": None,
        "tti_phase": None,
        "mib": None,
        "equalizer": None,
        "timing_offset_samples": None,
    }


def _decode_nr_pbch_dmrs_mrc(
    samples_384: Sequence[complex],
    pss_idx: int,
    pci: int,
    *,
    try_timing_offsets: Sequence[int] = (0, -1),
) -> dict[str, Any]:
    """Multipath-hardened NR PBCH decoder using linearly interpolated DMRS + MRC soft LLRs."""
    stride = cell_nr.NR_SYM_LEN
    n_sig = len(samples_384)
    for dt in try_timing_offsets:
        p_idx = pss_idx + dt
        if p_idx < 0 or p_idx + 3 * stride + cell_nr.NR_FFT_LEN > n_sig:
            continue
        y_syms = {
            s: iq.fft_radix2(list(samples_384[p_idx + s * stride : p_idx + s * stride + cell_nr.NR_FFT_LEN]))
            for s in (0, 1, 2, 3)
        }

        best_dmrs: tuple[float, int, int] = (0.0, 120, 0)
        for k_center in (119, 120):
            dmrs_obs: list[complex] = []
            pbch_obs: list[complex] = []
            for s in (1, 2, 3):
                ys = y_syms[s]
                for k_idx in range(240):
                    if s == 2 and 48 <= k_idx < 192:
                        continue
                    val = ys[sdr._nr_pbch_bin(k_idx, k_center=k_center)]
                    if (k_idx % 4) == (pci % 4):
                        dmrs_obs.append(val)
                    else:
                        pbch_obs.append(val)
            dmrs_pwr = sum(abs(v) ** 2 for v in dmrs_obs) / max(1, len(dmrs_obs))
            pbch_pwr = sum(abs(v) ** 2 for v in pbch_obs) / max(1, len(pbch_obs))
            if dmrs_pwr <= 0.25 * max(pbch_pwr, 1e-12):
                continue
            obs_norm = sum(abs(v) for v in dmrs_obs)
            for i_ssb in range(8):
                ref_d = sdr._nr_pbch_dmrs_seq(pci, i_ssb)
                c1 = sum(dmrs_obs[m] * ref_d[m].conjugate() for m in range(60))
                c2 = sum(dmrs_obs[m] * ref_d[m].conjugate() for m in range(60, 84))
                c3 = sum(dmrs_obs[m] * ref_d[m].conjugate() for m in range(84, 144))
                sc = (abs(c1) + abs(c2) + abs(c3)) / max(obs_norm, 1e-12)
                if sc > best_dmrs[0]:
                    best_dmrs = (sc, k_center, i_ssb)

        if best_dmrs[0] >= 0.35:
            _, k_center, best_i_ssb = best_dmrs
            ref_d = sdr._nr_pbch_dmrs_seq(pci, best_i_ssb)
            raw_soft: list[complex] = []
            h_powers: list[float] = []
            dmrs_pos = 0
            for s in (1, 2, 3):
                ys = y_syms[s]
                # Separate contiguous bands for sym 2 (0..47 and 192..239) to prevent cross-gap interp.
                bands = ((0, 48), (192, 240)) if s == 2 else ((0, 240),)
                for b_lo, b_hi in bands:
                    pilots: dict[int, complex] = {}
                    for k_idx in range(b_lo, b_hi):
                        if (k_idx % 4) == (pci % 4):
                            pilots[k_idx] = ys[sdr._nr_pbch_bin(k_idx, k_center=k_center)] * ref_d[dmrs_pos].conjugate()
                            dmrs_pos += 1
                    p_ks = sorted(pilots)
                    p_i = 0
                    for k_idx in range(b_lo, b_hi):
                        if (k_idx % 4) == (pci % 4):
                            continue
                        if k_idx <= p_ks[0]:
                            h_val = pilots[p_ks[0]]
                        elif k_idx >= p_ks[-1]:
                            h_val = pilots[p_ks[-1]]
                        else:
                            while p_i + 1 < len(p_ks) and p_ks[p_i + 1] < k_idx:
                                p_i += 1
                            ka, kb = p_ks[p_i], p_ks[p_i + 1]
                            alpha = (k_idx - ka) / float(kb - ka)
                            h_val = pilots[ka] * (1.0 - alpha) + pilots[kb] * alpha
                        y_val = ys[sdr._nr_pbch_bin(k_idx, k_center=k_center)]
                        raw_soft.append(y_val * h_val.conjugate())
                        h_powers.append(h_val.real * h_val.real + h_val.imag * h_val.imag)
            mean_hp = max(sum(h_powers) / max(1, len(h_powers)), 1e-12)
            soft_mrc = [z / mean_hp for z in raw_soft]
            dec3 = sdr._decode_nr_pbch_3gpp_scrambling(soft_mrc, pci, best_i_ssb, noise_var=0.25)
            if dec3["decoded"]:
                return {
                    **dec3,
                    "k_center": k_center,
                    "i_bar_ssb": best_i_ssb,
                    "equalizer": "dmrs_linear_mrc",
                    "timing_offset_samples": dt,
                }
            if dt == 0:
                dec_fg = nr_mib.decode_nr_pbch(soft_mrc, pci, noise_var=0.25)
                if dec_fg["decoded"]:
                    return {
                        **dec_fg,
                        "k_center": k_center,
                        "i_bar_ssb": best_i_ssb,
                        "equalizer": "dmrs_linear_mrc_fg",
                        "timing_offset_samples": dt,
                    }

        # Fallback to existing DMRS-less fg_nr_sync equalizer at dt=0.
        if dt == 0:
            fb = sdr._extract_and_decode_nr_pbch(samples_384, p_idx, pci)
            if fb is not None and fb.get("decoded"):
                return {
                    **fb,
                    "k_center": 120,
                    "i_bar_ssb": 0,
                    "equalizer": "pss_fallback",
                    "timing_offset_samples": 0,
                }

    return {
        "decoded": False,
        "mib": None,
        "k_center": None,
        "i_bar_ssb": None,
        "equalizer": None,
        "timing_offset_samples": None,
    }


# =====================================================================
# 4. Stress-Hardened LTE & 5G NR Decoders (DC + Spur Notch + Multi-Port)
# =====================================================================


def detect_lte_stress_hardened(
    samples: Sequence[complex],
    *,
    sample_rate_hz: float = S3_RATE_HZ,
    center_offset_hz: float = 0.0,
    max_cfo_hz: float = 60_000.0,
    decimator: str = "fir",
    remove_dc: bool = True,
    notch_spurs: bool = True,
    spur_threshold_db: float = 12.0,
    decode_mib: bool = True,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Stress-hardened LTE decoder: DC removal, FFT spur notching, FIR, ±60 kHz CFO, 1/2/4-TX SFBC PBCH."""
    want_np = _want_numpy(use_numpy)
    work = list(samples)
    spur_info: dict[str, Any] = {
        "dc_removed": 0j,
        "spurs_detected": [],
        "notches_applied": 0,
        "max_spur_suppression_db": 0.0,
    }
    if notch_spurs:
        spur_res = detect_and_notch_spurs(
            work,
            sample_rate_hz=sample_rate_hz,
            remove_dc=remove_dc,
            spur_threshold_db=spur_threshold_db,
            use_numpy=want_np,
        )
        work = spur_res["samples"]
        spur_info = {
            "dc_removed": spur_res["dc_removed"],
            "spurs_detected": spur_res["spurs_detected"],
            "notches_applied": spur_res["notches_applied"],
            "max_spur_suppression_db": spur_res["max_spur_suppression_db"],
        }
    elif remove_dc and work:
        mean_v = sum(work) / len(work)
        work = [z - mean_v for z in work]
        spur_info["dc_removed"] = mean_v

    if center_offset_hz != 0.0:
        work = sdr.apply_cfo_correction(work, center_offset_hz, sample_rate_hz, use_numpy=want_np)

    if decimator == "none" or abs(sample_rate_hz - LTE_RATE_HZ) < 1.0:
        sig_192 = work
    elif decimator == "fir":
        sig_192 = sdr.fir_decimate_16_to_192(work, use_numpy=want_np)
    elif decimator == "boxcar":
        sig_192 = sdr.boxcar_decimate(work, 25, 3)
    else:
        raise ValueError(f"unsupported decimator {decimator!r}")

    # Run Stage 4 PSS + SSS + CFO lock without legacy 1-TX-only PBCH decoding.
    res = sdr.detect_lte_wide_cfo(
        sig_192,
        sample_rate_hz=LTE_RATE_HZ,
        max_cfo_hz=max_cfo_hz,
        decimator="none",
        decode_mib=False,
        remove_dc=False,
        use_numpy=want_np,
    )
    res["decimator"] = decimator
    res["notches_applied"] = spur_info["notches_applied"]
    res["spurs_detected_count"] = len(spur_info["spurs_detected"])
    res["max_spur_suppression_db"] = spur_info["max_spur_suppression_db"]
    res["dc_removed_mag"] = round(abs(spur_info["dc_removed"]), 4)
    res["pbch_equalizer"] = None
    res["pbch_timing_offset"] = None

    if decode_mib and res["detected"] and res["pci"] is not None and res["subframe"] == 0:
        cfo_est = float(res["cfo_hz"])
        sig_corr = (
            sdr.apply_cfo_correction(sig_192, cfo_est, LTE_RATE_HZ, use_numpy=want_np)
            if cfo_est != 0.0
            else sig_192
        )
        pbch_res = decode_lte_pbch_multiport(sig_corr, int(res["peak_index"]), int(res["pci"]))
        if pbch_res["decoded"]:
            res["mib_decoded"] = True
            res["num_tx_ports"] = pbch_res["num_tx_ports"]
            res["tti_phase"] = pbch_res["tti_phase"]
            res["mib"] = pbch_res["mib"]
            res["pbch_equalizer"] = pbch_res["equalizer"]
            res["pbch_timing_offset"] = pbch_res["timing_offset_samples"]
    return res


def detect_nr_stress_hardened(
    samples: Sequence[complex],
    *,
    sample_rate_hz: float = S3_RATE_HZ,
    center_offset_hz: float = 0.0,
    max_cfo_hz: float = 60_000.0,
    decimator: str = "fir",
    remove_dc: bool = True,
    notch_spurs: bool = True,
    spur_threshold_db: float = 12.0,
    decode_mib: bool = True,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Stress-hardened 5G NR decoder: DC removal, FFT spur notching, FIR, wide CFO, DMRS-MRC PBCH."""
    want_np = _want_numpy(use_numpy)
    work = list(samples)
    spur_info: dict[str, Any] = {
        "dc_removed": 0j,
        "spurs_detected": [],
        "notches_applied": 0,
        "max_spur_suppression_db": 0.0,
    }
    if notch_spurs:
        spur_res = detect_and_notch_spurs(
            work,
            sample_rate_hz=sample_rate_hz,
            remove_dc=remove_dc,
            spur_threshold_db=spur_threshold_db,
            use_numpy=want_np,
        )
        work = spur_res["samples"]
        spur_info = {
            "dc_removed": spur_res["dc_removed"],
            "spurs_detected": spur_res["spurs_detected"],
            "notches_applied": spur_res["notches_applied"],
            "max_spur_suppression_db": spur_res["max_spur_suppression_db"],
        }
    elif remove_dc and work:
        mean_v = sum(work) / len(work)
        work = [z - mean_v for z in work]
        spur_info["dc_removed"] = mean_v

    if center_offset_hz != 0.0:
        work = sdr.apply_cfo_correction(work, center_offset_hz, sample_rate_hz, use_numpy=want_np)

    if decimator == "none" or abs(sample_rate_hz - NR_RATE_HZ) < 1.0:
        sig_384 = work
    elif decimator == "fir":
        sig_384 = sdr.fir_decimate_16_to_384(work, use_numpy=want_np)
    elif decimator == "boxcar":
        sig_384 = sdr.boxcar_decimate(work, 25, 6)
    else:
        raise ValueError(f"unsupported decimator {decimator!r}")

    res = sdr.detect_nr_wide_cfo(
        sig_384,
        sample_rate_hz=NR_RATE_HZ,
        max_cfo_hz=max_cfo_hz,
        decimator="none",
        decode_mib=False,
        remove_dc=False,
        use_numpy=want_np,
    )
    res["decimator"] = decimator
    res["notches_applied"] = spur_info["notches_applied"]
    res["spurs_detected_count"] = len(spur_info["spurs_detected"])
    res["max_spur_suppression_db"] = spur_info["max_spur_suppression_db"]
    res["dc_removed_mag"] = round(abs(spur_info["dc_removed"]), 4)
    res["pbch_equalizer"] = None
    res["pbch_timing_offset"] = None
    res["cfo_hz_aligned"] = res["cfo_hz"]

    if decode_mib and res["detected"] and res["pci"] is not None:
        cfo_est = float(res["cfo_hz"])
        sig_corr = (
            sdr.apply_cfo_correction(sig_384, cfo_est, NR_RATE_HZ, use_numpy=want_np)
            if cfo_est != 0.0
            else sig_384
        )
        pbch_res = _decode_nr_pbch_dmrs_mrc(sig_corr, int(res["peak_index"]), int(res["pci"]))
        if pbch_res["decoded"]:
            res["mib_decoded"] = True
            res["mib"] = pbch_res["mib"]
            res["pbch_equalizer"] = pbch_res["equalizer"]
            res["pbch_timing_offset"] = pbch_res["timing_offset_samples"]
            if pbch_res.get("k_center") == 119:
                # TS 38.211 Table 7.4.3.1-1 k=56..182 sits 15 kHz below symmetric -63..+63 center.
                res["cfo_hz_aligned"] = round(cfo_est + 15_000.0, 3)
    return res


# =====================================================================
# 5. Full 10 ms LTE / 20 ms NR Frame Builders & Random-Phase Slicers
# =====================================================================


def build_full_lte_frame_16msps(
    pci: int,
    *,
    dl_bw_mhz: float = 10.0,
    sfn: int = 348,
    num_tx_ports: int = 1,
    channel_profile: str = "awgn",
    fill_background: bool = True,
    seed: int = 0,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Generate a full 10 ms LTE FDD radio frame (160,000 samples @ 16 MS/s).

    Contains exact subframe 0 (SSS + PSS + 4-symbol PBCH + CRS) and subframe 5
    (SSS + PSS + CRS) plus stationary QPSK background OFDM traffic on remaining
    symbols so random 16,380-sample slices see realistic continuous-frame AGC.
    """
    if not (0 <= pci <= 503):
        raise ValueError(f"pci must be in 0..503, got {pci!r}")
    if num_tx_ports not in (1, 2, 4):
        raise ValueError(f"num_tx_ports must be 1, 2, or 4, got {num_tx_ports!r}")

    nid1 = pci // 3
    nid2 = pci % 3
    rng = random.Random(seed)
    port_bufs = [[0j] * LTE_FRAME_SAMPLES_192 for _ in range(num_tx_ports)]

    tti_phase = sfn & 0x3
    sfn_msb8 = (sfn >> 2) & 0xFF
    enc = lte_mib.encode_pbch(dl_bw_mhz, 0, 0, sfn_msb8, num_tx_ports, pci)
    frame_syms = enc["symbols"][tti_phase * 240 : (tti_phase + 1) * 240]
    if num_tx_ports == 1:
        pbch_ports = [frame_syms]
    elif num_tx_ports == 2:
        p0_s, p1_s = sfbc_alamouti_encode_2tx(frame_syms)
        pbch_ports = [p0_s, p1_s]
    else:
        p0_s, p1_s, p2_s, p3_s = sfbc_fstd_encode_4tx(frame_syms)
        pbch_ports = [p0_s, p1_s, p2_s, p3_s]

    qpsk = (
        complex(_INV_SQRT2, _INV_SQRT2),
        complex(_INV_SQRT2, -_INV_SQRT2),
        complex(-_INV_SQRT2, _INV_SQRT2),
        complex(-_INV_SQRT2, -_INV_SQRT2),
    )
    pss_sym = lte_pss.pss_time_symbol(nid2, fft_len=lte_pss.FFT_LEN, cp_len=lte_pss.NORMAL_CP_LEN)
    sss_sf0 = cell_nr.lte_sss_time_symbol(nid1, nid2, 0, cp_len=lte_pss.NORMAL_CP_LEN)
    sss_sf5 = cell_nr.lte_sss_time_symbol(nid1, nid2, 5, cp_len=lte_pss.NORMAL_CP_LEN)

    pbch_pos = 0
    bg_scale = 1.0 / math.sqrt(num_tx_ports)
    for slot_idx in range(20):
        sym_offsets = _lte_slot_sym_offsets(slot_idx)
        for sym_in_slot, (start_idx, cp_len) in enumerate(sym_offsets):
            # Sync symbols on Port 0 (slot 0 and slot 10, syms 5 and 6).
            if slot_idx == 0 and sym_in_slot == 5:
                port_bufs[0][start_idx : start_idx + len(sss_sf0)] = sss_sf0
                continue
            if slot_idx == 0 and sym_in_slot == 6:
                port_bufs[0][start_idx : start_idx + len(pss_sym)] = pss_sym
                continue
            if slot_idx == 10 and sym_in_slot == 5:
                port_bufs[0][start_idx : start_idx + len(sss_sf5)] = sss_sf5
                continue
            if slot_idx == 10 and sym_in_slot == 6:
                port_bufs[0][start_idx : start_idx + len(pss_sym)] = pss_sym
                continue

            bins_p = [[0j] * lte_pss.FFT_LEN for _ in range(num_tx_ports)]
            used_k = _place_lte_crs_bins(bins_p, slot_idx, sym_in_slot, pci, num_tx_ports)

            if slot_idx == 1 and sym_in_slot < 4:
                for k_idx in range(72):
                    if sym_in_slot < 2 and (k_idx % 3) == (pci % 3):
                        continue
                    b = sdr._lte_pbch_bin(k_idx)
                    for p in range(num_tx_ports):
                        bins_p[p][b] = pbch_ports[p][pbch_pos]
                    pbch_pos += 1
            elif fill_background:
                for k_idx in range(72):
                    if k_idx in used_k:
                        continue
                    b = sdr._lte_pbch_bin(k_idx)
                    for p in range(num_tx_ports):
                        bins_p[p][b] = qpsk[rng.randrange(4)] * bg_scale

            for p in range(num_tx_ports):
                if any(v != 0j for v in bins_p[p]):
                    u = lte_pss.ifft_radix2(bins_p[p])
                    sym_t = u[-cp_len:] + u
                    port_bufs[p][start_idx : start_idx + len(sym_t)] = sym_t

    # Circularly upsample each port from 19,200 (1.92 MS/s) to 160,000 (16 MS/s) with wrap padding
    # so frame boundaries have zero edge transients when sliced circularly!
    want_np = _want_numpy(use_numpy)
    pad_192 = 48
    pad_16m = (pad_192 * 25) // 3  # 400 exact
    combined_16m: Any = (
        _np.zeros(LTE_FRAME_SAMPLES_16M, dtype=_np.complex128) if want_np else [0j] * LTE_FRAME_SAMPLES_16M
    )
    for p in range(num_tx_ports):
        ext = port_bufs[p][-pad_192:] + port_bufs[p] + port_bufs[p][:pad_192]
        up_ext = sdr.fir_resample_rational(
            ext, 25, 3, half_lobes=10, cutoff_ratio=0.90, kaiser_beta=6.5, use_numpy=want_np
        )
        up_p = up_ext[pad_16m : pad_16m + LTE_FRAME_SAMPLES_16M]
        if channel_profile.lower() == "awgn":
            ch_p = up_p
        else:
            ir_p = generate_multipath_ir(
                channel_profile, S3_RATE_HZ, seed=seed * 37 + 911 * p + 5, frac_half_taps=4
            )
            # Circular wrap padding for multipath convolution too.
            mp_pad = len(ir_p) + 8
            ext_mp = up_p[-mp_pad:] + up_p + up_p[:mp_pad]
            ch_ext = apply_multipath_channel(ext_mp, ir_p, group_delay_comp=4, use_numpy=want_np)
            ch_p = ch_ext[mp_pad : mp_pad + LTE_FRAME_SAMPLES_16M]
        if want_np:
            combined_16m += _np.asarray(ch_p, dtype=_np.complex128)
        else:
            combined_16m = [a + b for a, b in zip(combined_16m, ch_p)]

    sig_power = sum(abs(v) ** 2 for v in pss_sym) / len(pss_sym)
    # Exact useful sample spans in 1.92 MS/s coordinates:
    # Subframe 0: SSS useful [695, 823), PSS useful [832, 960), PBCH useful [970, 1509)
    # Subframe 5: SSS useful [10295, 10423), PSS useful [10432, 10560)
    return {
        "samples_16m": combined_16m if want_np else combined_16m,
        "is_numpy": want_np,
        "frame_samples_16m": LTE_FRAME_SAMPLES_16M,
        "frame_samples_192": LTE_FRAME_SAMPLES_192,
        "pci": pci,
        "dl_bw_mhz": dl_bw_mhz,
        "sfn": sfn,
        "num_tx_ports": num_tx_ports,
        "channel_profile": channel_profile.lower(),
        "sig_power": sig_power,
        "spans_192": {
            "sf0_pci": (695, 960),
            "sf5_pci": (10_295, 10_560),
            "sf0_mib": (695, 1_509),
        },
    }


def build_full_nr_frame_16msps(
    pci: int,
    *,
    sfn: int = 266,
    scs_common_khz: int = 15,
    k_ssb: int = 0,
    dmrs_type_a_pos: int = 3,
    pdcch_cfg_sib1: int = 100,
    i_bar_ssb: int = 0,
    channel_profile: str = "awgn",
    fill_background: bool = True,
    seed: int = 0,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Generate a full 20 ms 5G NR 15 kHz SCS frame (320,000 samples @ 16 MS/s, 1 SSB / 20 ms).

    Places a strict 3GPP TS 38.211 Table 7.4.3.1-1 SSB (symbols 2..5 of slot 0,
    CP=18, stride=274, with PBCH DMRS and ``I_IL=1`` Polar coding) and fills the
    remaining 20 ms frame with stationary QPSK OFDM traffic for realistic AGC.
    """
    if not (0 <= pci <= 1007):
        raise ValueError(f"pci must be in 0..1007, got {pci!r}")

    want_np = _want_numpy(use_numpy)
    # Place SSB at symbols 2..5 of slot 0 (TS 38.211 Case A): start = 276 (sym 0) + 274 (sym 1) = 550.
    ssb_start_384 = 550
    ssb_len_384 = 4 * cell_nr.NR_SYM_LEN  # 1096
    ssb_dict = sdr.synthesize_nr_ssb_3gpp_384(
        pci,
        sfn=sfn,
        scs_common_khz=scs_common_khz,
        k_ssb=k_ssb,
        dmrs_type_a_pos=dmrs_type_a_pos,
        pdcch_cfg_sib1=pdcch_cfg_sib1,
        i_bar_ssb=i_bar_ssb,
        total_len=ssb_len_384 + 64,
        pss_offset=0,
        phase_rad=0.0,
        carrier_freq_hz=0.0,
    )
    ssb_block = ssb_dict["samples"][:ssb_len_384]

    if want_np:
        frame_384 = _np.zeros(NR_FRAME_SAMPLES_384, dtype=_np.complex128)
        if fill_background:
            # Generate 280 OFDM background symbols vectorized (fast, exact 240-SC QPSK).
            np_rng = _np.random.default_rng(seed + 700_001)
            n_half_slots = 40
            bins_all = _np.zeros((n_half_slots * 7, cell_nr.NR_FFT_LEN), dtype=_np.complex128)
            active_bins = _np.array([sdr._nr_pbch_bin(k, k_center=120) for k in range(240)], dtype=_np.int64)
            re_bits = np_rng.choice(_np.array([-_INV_SQRT2, _INV_SQRT2]), size=(n_half_slots * 7, 240))
            im_bits = np_rng.choice(_np.array([-_INV_SQRT2, _INV_SQRT2]), size=(n_half_slots * 7, 240))
            bins_all[:, active_bins] = re_bits + 1j * im_bits
            time_all = _np.fft.ifft(bins_all, axis=1)
            pos = 0
            sym_i = 0
            for _ in range(n_half_slots):
                for s_in in range(7):
                    cp = 20 if s_in == 0 else 18
                    u = time_all[sym_i]
                    frame_384[pos : pos + cp] = u[-cp:]
                    frame_384[pos + cp : pos + cp + cell_nr.NR_FFT_LEN] = u
                    pos += cp + cell_nr.NR_FFT_LEN
                    sym_i += 1
        frame_384[ssb_start_384 : ssb_start_384 + ssb_len_384] = _np.asarray(ssb_block, dtype=_np.complex128)
        pad_384 = 96
        pad_16m = (pad_384 * 25) // 6  # 400 exact
        ext = _np.concatenate((frame_384[-pad_384:], frame_384, frame_384[:pad_384]))
        up_ext = sdr.fir_resample_rational(
            ext, 25, 6, half_lobes=14, cutoff_ratio=0.94, kaiser_beta=5.5, use_numpy=True
        )
        up_16m = _np.asarray(up_ext[pad_16m : pad_16m + NR_FRAME_SAMPLES_16M], dtype=_np.complex128)
        if channel_profile.lower() != "awgn":
            ir = generate_multipath_ir(channel_profile, S3_RATE_HZ, seed=seed + 991, frac_half_taps=4)
            mp_pad = len(ir) + 8
            ext_mp = _np.concatenate((up_16m[-mp_pad:], up_16m, up_16m[:mp_pad]))
            ch_ext = apply_multipath_channel(ext_mp, ir, group_delay_comp=4, use_numpy=True)
            up_16m = _np.asarray(ch_ext[mp_pad : mp_pad + NR_FRAME_SAMPLES_16M], dtype=_np.complex128)
        samples_16m: Any = up_16m
    else:
        frame_384_l = [0j] * NR_FRAME_SAMPLES_384
        if fill_background:
            rng = random.Random(seed + 700_001)
            qpsk = (
                complex(_INV_SQRT2, _INV_SQRT2),
                complex(_INV_SQRT2, -_INV_SQRT2),
                complex(-_INV_SQRT2, _INV_SQRT2),
                complex(-_INV_SQRT2, -_INV_SQRT2),
            )
            pos = 0
            for _ in range(40):
                for s_in in range(7):
                    cp = 20 if s_in == 0 else 18
                    sym_len = cp + cell_nr.NR_FFT_LEN
                    if not (pos + sym_len > ssb_start_384 and pos < ssb_start_384 + ssb_len_384):
                        bins = [0j] * cell_nr.NR_FFT_LEN
                        for k_idx in range(240):
                            bins[sdr._nr_pbch_bin(k_idx, k_center=120)] = qpsk[rng.randrange(4)]
                        u = lte_pss.ifft_radix2(bins)
                        sym_t = u[-cp:] + u
                        frame_384_l[pos : pos + sym_len] = sym_t
                    pos += sym_len
        frame_384_l[ssb_start_384 : ssb_start_384 + ssb_len_384] = ssb_block
        pad_384 = 96
        pad_16m = (pad_384 * 25) // 6
        ext_l = frame_384_l[-pad_384:] + frame_384_l + frame_384_l[:pad_384]
        up_ext_l = sdr.fir_resample_rational(
            ext_l, 25, 6, half_lobes=14, cutoff_ratio=0.94, kaiser_beta=5.5, use_numpy=False
        )
        up_l = up_ext_l[pad_16m : pad_16m + NR_FRAME_SAMPLES_16M]
        if channel_profile.lower() != "awgn":
            ir = generate_multipath_ir(channel_profile, S3_RATE_HZ, seed=seed + 991, frac_half_taps=4)
            mp_pad = len(ir) + 8
            ext_mp_l = up_l[-mp_pad:] + up_l + up_l[:mp_pad]
            ch_ext_l = apply_multipath_channel(ext_mp_l, ir, group_delay_comp=4, use_numpy=False)
            up_l = ch_ext_l[mp_pad : mp_pad + NR_FRAME_SAMPLES_16M]
        samples_16m = up_l

    pss_useful_384 = ssb_start_384 + cell_nr.NR_CP_LEN  # 568
    return {
        "samples_16m": samples_16m,
        "is_numpy": want_np,
        "frame_samples_16m": NR_FRAME_SAMPLES_16M,
        "frame_samples_384": NR_FRAME_SAMPLES_384,
        "pci": pci,
        "sfn": sfn,
        "scs_common_khz": scs_common_khz,
        "dmrs_type_a_pos": dmrs_type_a_pos,
        "i_bar_ssb": i_bar_ssb,
        "channel_profile": channel_profile.lower(),
        "sig_power": ssb_dict["sig_power"],
        "spans_384": {
            "ssb_pci": (pss_useful_384, pss_useful_384 + 2 * cell_nr.NR_SYM_LEN + cell_nr.NR_FFT_LEN),
            "ssb_mib": (pss_useful_384, pss_useful_384 + 3 * cell_nr.NR_SYM_LEN + cell_nr.NR_FFT_LEN),
        },
    }


def _circular_span_contained(
    burst_start: int,
    burst_len: int,
    frame_len: int,
    span_start: int,
    span_end: int,
    margin: int = 0,
) -> bool:
    """Return True iff circular interval ``[span_start, span_end)`` lies strictly inside the burst."""
    rel_start = (span_start - burst_start) % frame_len
    span_len = (span_end - span_start) % frame_len
    return (rel_start >= margin) and (rel_start + span_len <= burst_len - margin)


def slice_random_phase_burst(
    frame_dict: dict[str, Any],
    *,
    rat: str,
    start_sample_16m: int | None = None,
    burst_samples: int = BURST_SAMPLES_16M,
    snr_db: float | None = 10.0,
    cfo_hz: float = 0.0,
    dc_offset_lsb: complex = 0j,
    spurs: Sequence[tuple[float, float]] = (),
    quantize_iq8: bool = True,
    seed: int = 0,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Slice a 16,380-sample burst at uniformly random phase across a 10 ms LTE or 20 ms NR frame.

    Computes exact ground-truth containment flags ``pci_contained`` and
    ``mib_contained`` (accounting for finite symbol spans and FIR edge margins)
    so callers cleanly separate conditional decode rate from blind-phase hit rate.
    """
    rng = random.Random(seed)
    n_frame_16m = int(frame_dict["frame_samples_16m"])
    if start_sample_16m is None:
        start_sample_16m = rng.randrange(n_frame_16m)
    else:
        start_sample_16m = int(start_sample_16m) % n_frame_16m

    src = frame_dict["samples_16m"]
    end_idx = start_sample_16m + burst_samples
    if frame_dict.get("is_numpy") and HAS_NUMPY:
        if end_idx <= n_frame_16m:
            raw_slice = src[start_sample_16m:end_idx]
        else:
            raw_slice = _np.concatenate((src[start_sample_16m:], src[: end_idx - n_frame_16m]))
        phi = rng.uniform(-math.pi, math.pi)
        raw_slice = raw_slice * cmath.exp(1j * phi)
    else:
        if end_idx <= n_frame_16m:
            raw_list = list(src[start_sample_16m:end_idx])
        else:
            raw_list = list(src[start_sample_16m:]) + list(src[: end_idx - n_frame_16m])
        rot = cmath.exp(1j * rng.uniform(-math.pi, math.pi))
        raw_slice = [z * rot for z in raw_list]

    rat_l = rat.lower()
    if rat_l == "lte":
        start_dec = (start_sample_16m * 3) / 25.0
        start_dec_i = int(round(start_dec)) % LTE_FRAME_SAMPLES_192
        burst_dec_len = (burst_samples * 3) // 25
        spans = frame_dict["spans_192"]
        sf0_pci = _circular_span_contained(
            start_dec_i, burst_dec_len, LTE_FRAME_SAMPLES_192, *spans["sf0_pci"], margin=LTE_FIR_EDGE_MARGIN_192
        )
        sf5_pci = _circular_span_contained(
            start_dec_i, burst_dec_len, LTE_FRAME_SAMPLES_192, *spans["sf5_pci"], margin=LTE_FIR_EDGE_MARGIN_192
        )
        pci_contained = sf0_pci or sf5_pci
        mib_contained = _circular_span_contained(
            start_dec_i, burst_dec_len, LTE_FRAME_SAMPLES_192, *spans["sf0_mib"], margin=LTE_FIR_EDGE_MARGIN_192
        )
        inband_bw = LTE_RATE_HZ
    elif rat_l == "nr":
        start_dec = (start_sample_16m * 6) / 25.0
        start_dec_i = int(round(start_dec)) % NR_FRAME_SAMPLES_384
        burst_dec_len = (burst_samples * 6) // 25
        spans = frame_dict["spans_384"]
        pci_contained = _circular_span_contained(
            start_dec_i, burst_dec_len, NR_FRAME_SAMPLES_384, *spans["ssb_pci"], margin=NR_FIR_EDGE_MARGIN_384
        )
        mib_contained = _circular_span_contained(
            start_dec_i, burst_dec_len, NR_FRAME_SAMPLES_384, *spans["ssb_mib"], margin=NR_FIR_EDGE_MARGIN_384
        )
        inband_bw = NR_RATE_HZ
    else:
        raise ValueError(f"Unsupported rat {rat!r}; expected 'lte' or 'nr'")

    imp = inject_rf_impairments_iq8(
        raw_slice,
        sample_rate_hz=S3_RATE_HZ,
        sig_power_ref=float(frame_dict["sig_power"]),
        inband_bw_hz=inband_bw,
        snr_db=snr_db,
        cfo_hz=cfo_hz,
        dc_offset_lsb=dc_offset_lsb,
        spurs=spurs,
        quantize_iq8=quantize_iq8,
        seed=seed + 800_009,
        use_numpy=use_numpy,
    )
    return {
        **imp,
        "rat": rat_l,
        "start_sample_16m": start_sample_16m,
        "start_time_ms": round(1000.0 * start_sample_16m / S3_RATE_HZ, 5),
        "pci_contained": pci_contained,
        "mib_contained": mib_contained,
        "pci": frame_dict["pci"],
        "sfn": frame_dict["sfn"],
    }


def analytical_blind_hit_probabilities(
    *,
    burst_samples: int = BURST_SAMPLES_16M,
    lte_margin_192: int = LTE_FIR_EDGE_MARGIN_192,
    nr_margin_384: int = NR_FIR_EDGE_MARGIN_384,
) -> dict[str, Any]:
    """Return exact geometric single-burst and multi-burst containment probabilities."""
    lte_burst_192 = (burst_samples * 3) // 25
    nr_burst_384 = (burst_samples * 6) // 25

    lte_pci_span = 960 - 695  # 265 samples (SSS useful -> PSS useful end)
    lte_mib_span = 1509 - 695  # 814 samples (SSS useful -> PBCH sym 3 end)
    nr_pci_span = 2 * cell_nr.NR_SYM_LEN + cell_nr.NR_FFT_LEN  # 804 samples
    nr_mib_span = 3 * cell_nr.NR_SYM_LEN + cell_nr.NR_FFT_LEN  # 1,078 samples

    # LTE PSS+SSS occurs twice per 10 ms frame (subframe 0 and 5 -> 9,600 samples/half-frame).
    p_lte_pci = max(0, lte_burst_192 - lte_pci_span - 2 * lte_margin_192 + 1) / (LTE_FRAME_SAMPLES_192 / 2.0)
    p_lte_mib = max(0, lte_burst_192 - lte_mib_span - 2 * lte_margin_192 + 1) / float(LTE_FRAME_SAMPLES_192)
    p_nr_pci = max(0, nr_burst_384 - nr_pci_span - 2 * nr_margin_384 + 1) / float(NR_FRAME_SAMPLES_384)
    p_nr_mib = max(0, nr_burst_384 - nr_mib_span - 2 * nr_margin_384 + 1) / float(NR_FRAME_SAMPLES_384)

    return {
        "burst_samples_16m": burst_samples,
        "burst_duration_ms": round(1000.0 * burst_samples / S3_RATE_HZ, 5),
        "lte_pci_p_geom": round(p_lte_pci, 6),
        "lte_mib_p_geom": round(p_lte_mib, 6),
        "nr_pci_p_geom_1ssb_20ms": round(p_nr_pci, 6),
        "nr_mib_p_geom_1ssb_20ms": round(p_nr_mib, 6),
        "curves": {
            "lte_pci": {str(k): round(multiburst_detection_prob(p_lte_pci, k), 6) for k in MULTIBURST_K_GRID},
            "lte_mib": {str(k): round(multiburst_detection_prob(p_lte_mib, k), 6) for k in MULTIBURST_K_GRID},
            "nr_pci": {str(k): round(multiburst_detection_prob(p_nr_pci, k), 6) for k in MULTIBURST_K_GRID},
            "nr_mib": {str(k): round(multiburst_detection_prob(p_nr_mib, k), 6) for k in MULTIBURST_K_GRID},
        },
    }


# =====================================================================
# 6. Multi-Burst Cross-Observation Combining (Discontinuous Bursts)
# =====================================================================


def trimmed_median(values: Sequence[float], *, trim_fraction: float = 0.15) -> float:
    """Compute robust trimmed median after dropping symmetric tails."""
    if not values:
        raise ValueError("values must be non-empty")
    s = sorted(float(v) for v in values)
    n = len(s)
    k = int(math.floor(n * trim_fraction)) if n >= 5 else 0
    if 2 * k >= n:
        k = 0
    core = s[k : n - k]
    return float(statistics.median(core))


VALID_TARGET_MOTIONS: tuple[str, ...] = ("static_terrestrial", "moving_or_leo")


def combine_multiburst_observations(
    burst_results: Sequence[dict[str, Any]],
    *,
    carrier_freq_mhz: float,
    rat: str = "lte",
    min_pci_votes: int = 2,
    trim_fraction: float = 0.15,
    known_doppler_hz: float | None = 0.0,
    carrier_center_uncertainty_hz: float = 0.0,
    target_motion: str = "static_terrestrial",
    doppler_uncertainty_hz: float = 0.0,
    doppler_compensated: bool | None = None,
) -> dict[str, Any]:
    """Aggregate ``K`` independent discontinuous burst decodes without crossing burst boundaries.

    Performs:
    - **PCI majority vote** across all bursts with valid PSS+SSS detection.
    - **Trimmed-median apparent CFO & physical CFO decomposition** separating
      apparent frequency offset ``apparent_cfo_hz`` (receiver XTAL + carrier
      center offset + Doppler) from compensated residual XTAL offset
      ``residual_xtal_cfo_hz = apparent_cfo_hz - known_doppler_hz``, propagated
      uncertainty ``xtal_ppm_uncertainty``, and validity flag
      ``xtal_ppm_estimate_valid``.
    - **Consensus MIB validation** over static cell parameters across all
      MIB-decoded bursts matching consensus PCI.
    """
    if carrier_freq_mhz <= 0.0:
        raise ValueError("carrier_freq_mhz must be positive")
    if target_motion not in VALID_TARGET_MOTIONS:
        raise ValueError(
            f"target_motion must be one of {VALID_TARGET_MOTIONS}, got {target_motion!r}"
        )
    if carrier_center_uncertainty_hz < 0.0:
        raise ValueError("carrier_center_uncertainty_hz must be non-negative")
    if doppler_uncertainty_hz < 0.0:
        raise ValueError("doppler_uncertainty_hz must be non-negative")

    doppler_is_none = known_doppler_hz is None
    eff_known_doppler_hz = 0.0 if doppler_is_none else float(known_doppler_hz)
    carrier_unc_hz = float(carrier_center_uncertainty_hz)
    doppler_unc_hz = float(doppler_uncertainty_hz)

    if doppler_compensated is not None:
        is_doppler_compensated = bool(doppler_compensated)
    elif target_motion == "static_terrestrial":
        is_doppler_compensated = True
    else:
        is_doppler_compensated = (not doppler_is_none) and (abs(eff_known_doppler_hz) > 0.0)

    total_bursts = len(burst_results)
    detected = [r for r in burst_results if r.get("detected") and r.get("pci") is not None]
    if not detected:
        return {
            "schema": "fg-multiburst-consensus-v1",
            "rat": rat.lower(),
            "carrier_freq_mhz": float(carrier_freq_mhz),
            "total_bursts": total_bursts,
            "detected_bursts": 0,
            "consensus_locked": False,
            "consensus_pci": None,
            "top_pci_candidate": None,
            "pci_votes": 0,
            "pci_vote_share": 0.0,
            "cfo_trimmed_median_hz": None,
            "cfo_mad_hz": None,
            "apparent_cfo_hz": None,
            "apparent_ppm": None,
            "known_doppler_hz": round(eff_known_doppler_hz, 2),
            "carrier_center_uncertainty_hz": round(carrier_unc_hz, 2),
            "target_motion": target_motion,
            "residual_xtal_cfo_hz": None,
            "xtal_ppm": None,
            "xtal_ppm_mad": None,
            "xtal_ppm_estimate": None,
            "xtal_ppm_uncertainty": None,
            "xtal_ppm_estimate_valid": False,
            "cfo_attribution_note": (
                "No bursts detected; apparent CFO (receiver XTAL + carrier center offset + Doppler) "
                "cannot be estimated or attributed to receiver XTAL (xtal_ppm_estimate_valid=False)."
            ),
            "mib_decode_count": 0,
            "consensus_mib_valid": False,
            "mib_agreement_rate": 0.0,
            "consensus_mib": None,
            "observed_sfns": [],
        }

    pci_counts = Counter(int(r["pci"]) for r in detected)
    consensus_pci, pci_votes = pci_counts.most_common(1)[0]
    vote_share = pci_votes / len(detected)
    eff_min_votes = min(min_pci_votes, max(1, total_bursts))
    locked = (pci_votes >= eff_min_votes) and (vote_share >= 0.5)

    matched = [r for r in detected if int(r["pci"]) == consensus_pci]
    cfo_vals = [
        float(r.get("cfo_hz_aligned", r["cfo_hz"]))
        for r in matched
        if r.get("cfo_hz") is not None
    ]
    cfo_tm = trimmed_median(cfo_vals, trim_fraction=trim_fraction) if cfo_vals else 0.0
    cfo_mad = (
        float(statistics.median([abs(v - cfo_tm) for v in cfo_vals]))
        if cfo_vals
        else 0.0
    )

    apparent_cfo_hz = cfo_tm
    apparent_ppm = apparent_cfo_hz / carrier_freq_mhz
    residual_xtal_cfo_hz = apparent_cfo_hz - eff_known_doppler_hz
    xtal_ppm_est = residual_xtal_cfo_hz / carrier_freq_mhz
    xtal_ppm_mad = cfo_mad / carrier_freq_mhz

    total_unc_hz = math.hypot(cfo_mad, carrier_unc_hz, doppler_unc_hz)
    xtal_ppm_unc = total_unc_hz / carrier_freq_mhz

    carrier_unc_ppm = carrier_unc_hz / carrier_freq_mhz
    doppler_unc_ppm = doppler_unc_hz / carrier_freq_mhz
    carrier_unc_dominates = (carrier_unc_ppm >= 5.0) or (
        carrier_unc_ppm > 1.0 and carrier_unc_ppm >= 0.5 * abs(xtal_ppm_est)
    )
    doppler_unc_dominates = (doppler_unc_ppm >= 5.0) or (
        doppler_unc_ppm > 1.0 and doppler_unc_ppm >= 0.5 * abs(xtal_ppm_est)
    )
    uncompensated_motion = (target_motion != "static_terrestrial") and (not is_doppler_compensated)
    xtal_ppm_valid = bool(
        locked
        and (not uncompensated_motion)
        and (not carrier_unc_dominates)
        and (not doppler_unc_dominates)
    )

    base_decomp = (
        f"Apparent CFO ({apparent_cfo_hz:+.2f} Hz, {apparent_ppm:+.5f} ppm at "
        f"{carrier_freq_mhz:.3f} MHz) is the sum of receiver XTAL offset + carrier center offset + Doppler."
    )
    invalid_reasons: list[str] = []
    if not locked:
        invalid_reasons.append("consensus PCI is not locked")
    if uncompensated_motion:
        invalid_reasons.append(
            f"target_motion='{target_motion}' has uncompensated Doppler (known_doppler_hz={eff_known_doppler_hz:+.2f} Hz)"
        )
    if carrier_unc_dominates:
        invalid_reasons.append(
            f"carrier_center_uncertainty_hz=±{carrier_unc_hz:.1f} Hz (±{carrier_unc_ppm:.3f} ppm) dominates XTAL attribution"
        )
    if doppler_unc_dominates:
        invalid_reasons.append(
            f"doppler_uncertainty_hz=±{doppler_unc_hz:.1f} Hz (±{doppler_unc_ppm:.3f} ppm) dominates XTAL attribution"
        )

    if xtal_ppm_valid:
        if target_motion == "static_terrestrial" and abs(eff_known_doppler_hz) == 0.0:
            cfo_note = (
                f"{base_decomp} Static terrestrial target with known_doppler_hz={eff_known_doppler_hz:+.2f} Hz "
                f"and carrier_center_uncertainty_hz=±{carrier_unc_hz:.1f} Hz yields residual XTAL CFO "
                f"{residual_xtal_cfo_hz:+.2f} Hz ({xtal_ppm_est:+.5f} ± {xtal_ppm_unc:.5f} ppm; xtal_ppm_estimate_valid=True)."
            )
        else:
            cfo_note = (
                f"{base_decomp} Subtracting known_doppler_hz={eff_known_doppler_hz:+.2f} Hz for "
                f"target_motion='{target_motion}' (carrier_center_uncertainty_hz=±{carrier_unc_hz:.1f} Hz) "
                f"yields residual XTAL CFO {residual_xtal_cfo_hz:+.2f} Hz "
                f"({xtal_ppm_est:+.5f} ± {xtal_ppm_unc:.5f} ppm; xtal_ppm_estimate_valid=True)."
            )
    else:
        cfo_note = (
            f"{base_decomp} Residual CFO after subtracting known_doppler_hz={eff_known_doppler_hz:+.2f} Hz is "
            f"{residual_xtal_cfo_hz:+.2f} Hz ({xtal_ppm_est:+.5f} ± {xtal_ppm_unc:.5f} ppm), "
            f"but xtal_ppm_estimate_valid=False because {'; '.join(invalid_reasons)}."
        )

    mib_obs = [r for r in matched if r.get("mib_decoded") and isinstance(r.get("mib"), dict)]
    consensus_mib: dict[str, Any] | None = None
    mib_valid = False
    mib_agree_rate = 0.0
    sfns: list[int] = []

    if mib_obs:
        rat_l = rat.lower()
        if rat_l == "lte":
            keys_list = [
                (
                    float(r["mib"]["dl_bw_mhz"]),
                    r.get("num_tx_ports"),
                    int(r["mib"]["phich_duration"]),
                    int(r["mib"]["phich_resource"]),
                )
                for r in mib_obs
            ]
            top_key, top_cnt = Counter(keys_list).most_common(1)[0]
            mib_agree_rate = top_cnt / len(mib_obs)
            mib_valid = locked and (mib_agree_rate >= 0.5)
            sfns = [int(r["mib"]["sfn"]) for r in mib_obs if "sfn" in r["mib"]]
            consensus_mib = {
                "dl_bw_mhz": top_key[0],
                "num_tx_ports": top_key[1],
                "phich_duration": top_key[2],
                "phich_resource": top_key[3],
            }
        else:
            keys_list = [
                (
                    int(r["mib"]["scs_common_khz"]),
                    int(r["mib"]["ssb_subcarrier_offset"]),
                    int(r["mib"]["dmrs_type_a_pos"]),
                    int(r["mib"]["pdcch_cfg_sib1"]),
                )
                for r in mib_obs
            ]
            top_key, top_cnt = Counter(keys_list).most_common(1)[0]
            mib_agree_rate = top_cnt / len(mib_obs)
            mib_valid = locked and (mib_agree_rate >= 0.5)
            sfns = [int(r["mib"]["sfn"]) for r in mib_obs if "sfn" in r["mib"]]
            consensus_mib = {
                "scs_common_khz": top_key[0],
                "ssb_subcarrier_offset": top_key[1],
                "dmrs_type_a_pos": top_key[2],
                "pdcch_cfg_sib1": top_key[3],
            }

    return {
        "schema": "fg-multiburst-consensus-v1",
        "rat": rat.lower(),
        "carrier_freq_mhz": float(carrier_freq_mhz),
        "total_bursts": total_bursts,
        "detected_bursts": len(detected),
        "consensus_locked": locked,
        "consensus_pci": consensus_pci if locked else None,
        "top_pci_candidate": consensus_pci,
        "pci_votes": pci_votes,
        "pci_vote_share": round(vote_share, 4),
        "cfo_trimmed_median_hz": round(cfo_tm, 2),
        "cfo_mad_hz": round(cfo_mad, 2),
        "apparent_cfo_hz": round(apparent_cfo_hz, 2),
        "apparent_ppm": round(apparent_ppm, 5),
        "known_doppler_hz": round(eff_known_doppler_hz, 2),
        "carrier_center_uncertainty_hz": round(carrier_unc_hz, 2),
        "target_motion": target_motion,
        "residual_xtal_cfo_hz": round(residual_xtal_cfo_hz, 2),
        "xtal_ppm": round(xtal_ppm_est, 5),
        "xtal_ppm_mad": round(xtal_ppm_mad, 5),
        "xtal_ppm_estimate": round(xtal_ppm_est, 5),
        "xtal_ppm_uncertainty": round(xtal_ppm_unc, 5),
        "xtal_ppm_estimate_valid": xtal_ppm_valid,
        "cfo_attribution_note": cfo_note,
        "mib_decode_count": len(mib_obs),
        "consensus_mib_valid": mib_valid,
        "mib_agreement_rate": round(mib_agree_rate, 4),
        "consensus_mib": consensus_mib,
        "observed_sfns": sfns,
    }


# =====================================================================
# 7. Negative-Control Burst Generator & Statistical Evaluator
# =====================================================================


def synthesize_negative_control_burst(
    control_class: str,
    *,
    total_samples: int = BURST_SAMPLES_16M,
    seed: int = 0,
    quantize_iq8: bool = True,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Generate one independent 16,380-sample 16 MS/s negative-control burst.

    Supported ``control_class`` values:
    - ``"awgn"``: Pure wideband complex AWGN across 16 MHz.
    - ``"cw_harmonic_spur"``: Wideband AWGN + single or dual CW / 40 MHz clock
      harmonic spurs across in-band and out-of-band frequencies (+6 to +25 dB).
    - ``"dc_plus_spur"``: Wideband AWGN + static baseband DC offset (20-55 LSB)
      + CW / harmonic spur(s) (+6 to +25 dB).
    """
    cls = control_class.lower()
    rng = random.Random(seed)
    zeros = [0j] * total_samples
    dc_val = 0j
    spurs: list[tuple[float, float]] = []

    spur_pool_hz = (
        -5_000_000.0,
        -3_500_000.0,
        -2_000_000.0,
        -750_000.0,
        -320_000.0,
        -140_000.0,
        180_000.0,
        420_000.0,
        810_000.0,
        2_000_000.0,
        4_000_000.0,
    )
    spur_levels_db = (6.0, 12.0, 18.0, 24.0)

    if cls == "awgn":
        pass
    elif cls in ("cw_harmonic_spur", "dc_plus_spur"):
        n_spurs = 1 if (seed % 3 != 0) else 2
        chosen_f = rng.sample(spur_pool_hz, k=n_spurs)
        for f_hz in chosen_f:
            # Small jitter avoids identical periodic bin alignment across trials.
            f_jit = f_hz + rng.uniform(-15_000.0, 15_000.0)
            lvl = spur_levels_db[rng.randrange(len(spur_levels_db))]
            spurs.append((f_jit, lvl))
        if cls == "dc_plus_spur":
            dc_mag = rng.uniform(S3_MEASURED_DC_RANGE_LSB[0], S3_MEASURED_DC_RANGE_LSB[1])
            dc_ang = rng.uniform(-math.pi, math.pi)
            dc_val = dc_mag * cmath.exp(1j * dc_ang)
    else:
        raise ValueError(f"Unsupported negative control class {control_class!r}")

    imp = inject_rf_impairments_iq8(
        zeros,
        sample_rate_hz=S3_RATE_HZ,
        sig_power_ref=1.0,
        inband_bw_hz=LTE_RATE_HZ,
        snr_db=0.0,
        cfo_hz=0.0,
        dc_offset_lsb=dc_val,
        spurs=spurs,
        quantize_iq8=quantize_iq8,
        seed=seed + 900_001,
        use_numpy=use_numpy,
    )
    return {
        **imp,
        "control_class": cls,
    }


def summarize_negative_control_counts(
    trials: int,
    counts: dict[str, int],
    *,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Summarize false-alarm counts, empirical rates, and exact 95% Clopper-Pearson upper bounds."""
    out: dict[str, Any] = {"trials": trials, "alpha": alpha, "metrics": {}}
    for key, k in counts.items():
        u95 = clopper_pearson_upper(k, trials, alpha=alpha)
        out["metrics"][key] = {
            "count": k,
            "rate": round(k / max(1, trials), 6),
            "rate_pct": round(100.0 * k / max(1, trials), 4),
            "ci95_upper": round(u95, 6),
            "ci95_upper_pct": round(100.0 * u95, 4),
            "below_1pct_ci95": bool(u95 < 0.01),
        }
    return out


# =====================================================================
# 8. Deterministic Offline Self-Test
# =====================================================================


def run_selftest() -> dict[str, Any]:
    """Run fast deterministic self-tests across all cellular stress-hardening primitives."""
    cases: list[dict[str, Any]] = []

    # 1. Exact Clopper-Pearson upper bound (N=300, k=0 -> 0.9936% < 1.0%).
    u300 = clopper_pearson_upper(0, 300, alpha=0.05)
    cases.append({
        "case": "clopper_pearson_n300_k0",
        "ok": abs(u300 - (1.0 - 0.05 ** (1.0 / 300.0))) < 1e-12 and u300 < 0.01,
        "upper_95_pct": round(100.0 * u300, 4),
    })

    # 2. 2-TX SFBC Alamouti & 4-TX SFBC-FSTD blind port mask recovery under EVA multipath.
    for ports, pci, sfn, seed in ((1, 102, 204, 11), (2, 217, 419, 12), (4, 389, 773, 13)):
        b = synthesize_lte_multiport_burst_16msps(
            pci,
            num_tx_ports=ports,
            channel_profile="eva",
            snr_db=12.0,
            cfo_hz=35_000.0,
            dl_bw_mhz=10.0,
            sfn=sfn,
            dc_offset_lsb=complex(38.0, -24.0),
            spurs=((280_000.0, 20.0),),
            seed=seed,
        )
        r = detect_lte_stress_hardened(b["samples"], max_cfo_hz=60_000.0)
        ok = (
            r["detected"]
            and r["pci"] == pci
            and r["mib_decoded"]
            and r["num_tx_ports"] == ports
            and r["mib"] is not None
            and r["mib"]["sfn"] == sfn
            and r["notches_applied"] >= 1
        )
        cases.append({
            "case": f"lte_{ports}tx_eva_dc_spur_pci{pci}",
            "ok": ok,
            "pci": r["pci"],
            "ports": r["num_tx_ports"],
            "sfn": r["mib"]["sfn"] if r["mib"] else None,
            "equalizer": r["pbch_equalizer"],
            "notches": r["notches_applied"],
            "supp_db": r["max_spur_suppression_db"],
        })

    # 3. Full 10 ms LTE frame exact contained vs non-contained slicing check.
    frame = build_full_lte_frame_16msps(150, dl_bw_mhz=10.0, sfn=531, num_tx_ports=2, seed=21)
    sl_in = slice_random_phase_burst(frame, rat="lte", start_sample_16m=2_000, snr_db=12.0, cfo_hz=-28_000.0, seed=22)
    res_in = detect_lte_stress_hardened(sl_in["samples"])
    sl_out = slice_random_phase_burst(frame, rat="lte", start_sample_16m=40_000, snr_db=12.0, cfo_hz=-28_000.0, seed=23)
    res_out = detect_lte_stress_hardened(sl_out["samples"])
    cases.append({
        "case": "lte_10ms_frame_phase_containment_split",
        "ok": (
            sl_in["pci_contained"]
            and sl_in["mib_contained"]
            and res_in["detected"]
            and res_in["pci"] == 150
            and res_in["mib_decoded"]
            and res_in["num_tx_ports"] == 2
            and (not sl_out["pci_contained"])
            and (not res_out["detected"])
        ),
        "in_pci": res_in["pci"],
        "in_mib": res_in["mib_decoded"],
        "out_detected": res_out["detected"],
    })

    # 4. Multi-burst cross-observation combining with outlier CFO rejection.
    synth_obs = [
        {"detected": True, "pci": 217, "cfo_hz": 39_580.0, "mib_decoded": True, "num_tx_ports": 2,
         "mib": {"dl_bw_mhz": 10.0, "phich_duration": 0, "phich_resource": 0, "sfn": 100}},
        {"detected": True, "pci": 217, "cfo_hz": 39_605.0, "mib_decoded": True, "num_tx_ports": 2,
         "mib": {"dl_bw_mhz": 10.0, "phich_duration": 0, "phich_resource": 0, "sfn": 104}},
        {"detected": True, "pci": 217, "cfo_hz": 39_590.0, "mib_decoded": True, "num_tx_ports": 2,
         "mib": {"dl_bw_mhz": 10.0, "phich_duration": 0, "phich_resource": 0, "sfn": 108}},
        {"detected": True, "pci": 217, "cfo_hz": 54_590.0, "mib_decoded": False, "num_tx_ports": None, "mib": None},
        {"detected": True, "pci": 217, "cfo_hz": 39_585.0, "mib_decoded": True, "num_tx_ports": 2,
         "mib": {"dl_bw_mhz": 10.0, "phich_duration": 0, "phich_resource": 0, "sfn": 112}},
        {"detected": False, "pci": None, "cfo_hz": 0.0, "mib_decoded": False, "mib": None},
    ]
    comb = combine_multiburst_observations(synth_obs, carrier_freq_mhz=2140.0, rat="lte")
    expected_ppm = 39_590.0 / 2140.0
    cases.append({
        "case": "multiburst_consensus_and_ppm",
        "ok": (
            comb["consensus_locked"]
            and comb["consensus_pci"] == 217
            and comb["consensus_mib_valid"]
            and abs(comb["xtal_ppm"] - expected_ppm) < 0.02
        ),
        "consensus_pci": comb["consensus_pci"],
        "xtal_ppm": comb["xtal_ppm"],
    })

    # 5. DC+spur negative control produces zero false alarms.
    neg = synthesize_negative_control_burst("dc_plus_spur", seed=99)
    rn_l = detect_lte_stress_hardened(neg["samples"])
    rn_n = detect_nr_stress_hardened(neg["samples"])
    cases.append({
        "case": "dc_plus_spur_negative_control",
        "ok": (not rn_l["pss_detected"]) and (not rn_l["mib_decoded"]) and (not rn_n["pss_detected"]) and (not rn_n["mib_decoded"]),
        "lte_notches": rn_l["notches_applied"],
        "lte_pss": rn_l["pss_detected"],
        "nr_pss": rn_n["pss_detected"],
    })

    return {
        "schema": "fg-cellular-decoder-stress-selftest-v1",
        "has_numpy": HAS_NUMPY,
        "passed": all(c["ok"] for c in cases),
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true", help="Run deterministic stress-hardening self-test")
    args = parser.parse_args(argv)
    if args.selftest:
        rep = run_selftest()
        print(json.dumps(rep, indent=2))
        return 0 if rep["passed"] else 1
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
