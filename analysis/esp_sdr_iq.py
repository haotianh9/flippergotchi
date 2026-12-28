#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Dependency-free IQ-burst spectrum statistics for ESP-SDR CAP16 captures.

Computes relative passband/stopband spectrum contrast from one or more CAP16
complex IQ bursts. This is the transport-independent CAP16 equivalent of the
SPEC-based noise/SNR analysis (analysis/esp_sdr_noise.py): S3's ring-capture
SPEC requires USB transport, whereas CAP16 burst captures work over both native
USB CDC and UART. Power spectra are averaged in the linear domain across bursts
to reduce the variance of short (51.2 us at 80 MS/s) snapshots.

All outputs are relative, uncalibrated log-magnitude code values, NOT dBm or
calibrated dB SNR. Bins map to frequency offset from the tuned center as
(i if i < N/2 else i - N) * sample_rate_hz / N (DC at bin 0).
"""

from __future__ import annotations

import cmath
import math
import statistics
from typing import Iterable

PASSBAND_MHZ = 10.0
STOPBAND_LOW_MHZ = 20.0
STOPBAND_HIGH_MHZ = 35.0


def band_bins(
    n: int,
    sample_rate_hz: float,
    passband_mhz: float = PASSBAND_MHZ,
    stopband_low_mhz: float = STOPBAND_LOW_MHZ,
    stopband_high_mhz: float = STOPBAND_HIGH_MHZ,
) -> tuple[list[int], list[int]]:
    """Return (passband_indices, stopband_indices) for a centered N-point FFT."""
    bin_hz = sample_rate_hz / n
    passband: list[int] = []
    stopband: list[int] = []
    for i in range(n):
        offset_mhz = abs((i if i < n // 2 else i - n) * bin_hz) / 1e6
        if offset_mhz <= passband_mhz:
            passband.append(i)
        elif stopband_low_mhz <= offset_mhz <= stopband_high_mhz:
            stopband.append(i)
    return passband, stopband


def fft_radix2(samples: list[complex]) -> list[complex]:
    """Iterative in-place radix-2 Cooley-Tukey FFT; length must be a power of two."""
    n = len(samples)
    if n & (n - 1):
        raise ValueError("FFT length must be a power of two")
    a = list(samples)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            a[i], a[j] = a[j], a[i]
    length = 2
    while length <= n:
        ang = -2.0 * math.pi / length
        wlen = cmath.exp(1j * ang)
        for i in range(0, n, length):
            w = 1 + 0j
            half = length // 2
            for k in range(half):
                u = a[i + k]
                v = a[i + k + half] * w
                a[i + k] = u + v
                a[i + k + half] = u - v
                w *= wlen
        length <<= 1
    return a


def iq_burst_spectrum(
    bursts: Iterable[list[tuple[int, int]]],
    sample_rate_hz: float,
    passband_mhz: float = PASSBAND_MHZ,
    stopband_low_mhz: float = STOPBAND_LOW_MHZ,
    stopband_high_mhz: float = STOPBAND_HIGH_MHZ,
) -> dict[str, float | int]:
    """Average burst power spectra in the linear domain and return relative stats.

    Each burst is a list of (I, Q) integer pairs of equal length (power of two).
    DC is removed per burst before the FFT. Returns numeric metrics suitable for
    an rf-bench-v1 manifest.
    """
    burst_list = list(bursts)
    if not burst_list:
        raise ValueError("no IQ bursts provided")
    n = len(burst_list[0])
    if n == 0 or n & (n - 1):
        raise ValueError("burst length must be a positive power of two")
    if any(len(b) != n for b in burst_list):
        raise ValueError("all bursts must have the same length")
    passband, stopband = band_bins(
        n, sample_rate_hz, passband_mhz, stopband_low_mhz, stopband_high_mhz
    )
    if not passband or not stopband:
        raise ValueError("band definitions fall outside the Nyquist span")

    acc = [0.0] * n
    per_burst_contrast: list[float] = []
    for burst in burst_list:
        mean_i = sum(i for i, _ in burst) / n
        mean_q = sum(q for _, q in burst) / n
        spectrum = fft_radix2([(i - mean_i) + 1j * (q - mean_q) for i, q in burst])
        power = [abs(x) ** 2 for x in spectrum]
        for k in range(n):
            acc[k] += power[k] / len(burst_list)
        pb = 10.0 * math.log10(statistics.fmean(power[k] for k in passband) + 1e-9)
        sb = 10.0 * math.log10(statistics.fmean(power[k] for k in stopband) + 1e-9)
        per_burst_contrast.append(pb - sb)

    db = [10.0 * math.log10(v + 1e-9) for v in acc]
    pass_mean = statistics.fmean(db[k] for k in passband)
    stop_mean = statistics.fmean(db[k] for k in stopband)
    stop_mad = statistics.median([abs(db[k] - stop_mean) for k in stopband])
    contrast = pass_mean - stop_mean
    return {
        "bursts": len(burst_list),
        "fft_bins": n,
        "passband_mean_db": round(pass_mean, 4),
        "stopband_mean_db": round(stop_mean, 4),
        "stopband_bin_mad_db": round(stop_mad, 4),
        "snr_contrast_db": round(contrast, 4),
        "contrast_mad_db": round(
            statistics.median([abs(v - statistics.median(per_burst_contrast)) for v in per_burst_contrast]),
            4,
        ),
        "snr_ratio": round(
            statistics.fmean(10.0 ** (db[k] / 10.0) for k in passband)
            / max(statistics.fmean(10.0 ** (db[k] / 10.0) for k in stopband), 1e-9),
            4,
        ),
    }
