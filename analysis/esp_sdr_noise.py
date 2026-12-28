#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Dependency-free relative noise / SNR statistics for ESP-SDR spectrum captures.

Computes uncalibrated relative noise floor and signal-to-noise contrast from
256-bin power-code spectra. Bins map to frequency offset from the tuned center
as (i if i < n/2 else i - n) * sample_rate_hz / n (DC at bin 0). Passband and
stopband definitions match the S2 baseline E11/E12/E13/E15 reports.

Codes are relative 20*log10 values in the normalized Q15 FFT domain, so all
outputs here are relative code differences, **not** calibrated dB SNR.
"""

from __future__ import annotations

import statistics
from typing import Any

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
    """Return (passband_indices, stopband_indices) for a centered FFT."""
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


def _band_means_per_frame(
    frames: list[dict[str, Any]], passband: list[int], stopband: list[int]
) -> tuple[list[float], list[float]]:
    pass_means: list[float] = []
    stop_means: list[float] = []
    for frame in frames:
        codes = frame["power_codes"]
        pass_means.append(sum(codes[i] for i in passband) / len(passband))
        stop_means.append(sum(codes[i] for i in stopband) / len(stopband))
    return pass_means, stop_means


def noise_snr_stats(
    capture: dict[str, Any],
    passband_mhz: float = PASSBAND_MHZ,
    stopband_low_mhz: float = STOPBAND_LOW_MHZ,
    stopband_high_mhz: float = STOPBAND_HIGH_MHZ,
) -> dict[str, float | int]:
    """Compute relative noise floor and SNR contrast for one spectrum capture.

    Returns numeric metrics suitable for an rf-bench-v1 manifest. Every value is
    descriptive and uncalibrated; no raw codes are emitted.
    """
    start = capture["start"]
    frames = capture["frames"]
    end = capture["end"]
    if not frames:
        raise ValueError("spectrum capture has no frames")
    n = int(start["fft_bins"])
    fs = float(start["sample_rate_hz"])
    passband, stopband = band_bins(
        n, fs, passband_mhz, stopband_low_mhz, stopband_high_mhz
    )
    pass_means, stop_means = _band_means_per_frame(frames, passband, stopband)

    noise_floor = statistics.fmean(stop_means)
    noise_mad = statistics.median([abs(v - noise_floor) for v in stop_means])
    pass_mean = statistics.fmean(pass_means)
    pass_mad = statistics.median([abs(v - pass_mean) for v in pass_means])
    pooled_stop = [frame["power_codes"][i] for frame in frames for i in stopband]
    noise_bin_std = statistics.pstdev(pooled_stop)
    gains = [int(frame["gain_index"]) for frame in frames]
    contrast = pass_mean - noise_floor

    return {
        "frames": int(end.get("frames", len(frames))),
        "drops": int(end.get("drops", 0)),
        "abandoned": int(end.get("abandoned", 0)),
        "gain_index_median": statistics.median(gains),
        "noise_floor_code": round(noise_floor, 4),
        "noise_floor_mad": round(noise_mad, 4),
        "noise_bin_std_code": round(noise_bin_std, 4),
        "passband_mean_code": round(pass_mean, 4),
        "passband_mad_code": round(pass_mad, 4),
        "snr_contrast_codes": round(contrast, 4),
        "snr_ratio": round(pass_mean / max(noise_floor, 1.0), 4),
    }
