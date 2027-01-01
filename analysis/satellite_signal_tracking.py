#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Time-frequency tracking, background model, Doppler-aligned integration & chi^2 attribution (SO-06 / SO-07).

Clean-room pure-MITNC host DSP and statistical inference module reusing
``analysis/sdr_signal_analysis.py`` and ``analysis/sky_ephemeris.py``.

Capabilities:
1. Per-burst frequency extraction from discontinuous IQ8 bursts (strictly
   per-burst PSD + CA-CFAR + parabolic peak refinement + SNR-derived sigma_f).
2. Discontinuous burst time-frequency track association
   (``associate_frequency_tracks``).
3. Baseline / pre-pass background model (``BackgroundSignalModel``) learning
   stationary terrestrial carriers and fixed internal receiver spurs.
4. Doppler-aligned weak-signal non-coherent integration
   (``integrate_along_doppler_curve``) shifting per-burst spectral energy by
   ``-D_s(t_i)`` and averaging non-coherently across ``N`` discontinuous bursts
   for ``~sqrt(N)`` radiometer SNR gain.
5. Constrained multi-model chi-squared / BIC satellite attribution
   (``evaluate_satellite_attribution_models``) solving exact 2D box-constrained
   weighted least squares over ``b_0 in [-B_0, B_0], b_1 in [-B_1, B_1]`` and
   comparing all visible candidate satellites against ``stationary_terrestrial``,
   ``linear_drift``, and ``internal_spur`` null models with multi-candidate
   exclusion margin and stale-TLE rejection.

Usage:
    python -B analysis/satellite_signal_tracking.py --selftest
"""

from __future__ import annotations

import argparse
import cmath
import datetime as dt
import json
import math
import random
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import sdr_signal_analysis as sdr  # noqa: E402
import sky_ephemeris as sky  # noqa: E402

try:
    import numpy as _np  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - stdlib-only path
    _np = None

HAS_NUMPY: bool = _np is not None

DEFAULT_MIN_DELTA_BIC_VS_NULL: float = 10.0
DEFAULT_MIN_DELTA_BIC_RUNNER_UP: float = 10.0
DEFAULT_MAX_REDUCED_CHI2: float = 9.0
DEFAULT_INTEGRATION_Z_THRESHOLD: float = 6.0


# =====================================================================
# Data Models: Per-Burst Frequency Measurements & Tracks (SO-06)
# =====================================================================


@dataclass(frozen=True)
class BurstFrequencyMeasurement:
    """Single detected RF carrier measurement from one discontinuous burst."""

    burst_idx: int
    t_utc: dt.datetime
    t_epoch_s: float
    f_obs_hz: float
    sigma_f_hz: float
    snr_db: float
    bw_hz: float
    center_freq_hz: float = 0.0
    f_baseband_hz: float = 0.0
    peak_db: float = 0.0
    noise_floor_db: float = 0.0
    t_uncertainty_s: float = 0.05
    source: str = "iq8_cfar_parabolic"

    def to_dict(self) -> dict[str, Any]:
        return {
            "burst_idx": int(self.burst_idx),
            "t_utc": self.t_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "t_epoch_s": round(self.t_epoch_s, 6),
            "t_uncertainty_s": round(self.t_uncertainty_s, 6),
            "center_freq_hz": round(self.center_freq_hz, 3),
            "f_baseband_hz": round(self.f_baseband_hz, 3),
            "f_obs_hz": round(self.f_obs_hz, 3),
            "sigma_f_hz": round(self.sigma_f_hz, 3),
            "snr_db": round(self.snr_db, 3),
            "bw_hz": round(self.bw_hz, 3),
            "peak_db": round(self.peak_db, 3),
            "noise_floor_db": round(self.noise_floor_db, 3),
            "source": self.source,
        }


@dataclass(frozen=True)
class FrequencyTrack:
    """Time-ordered sequence of associated discontinuous burst frequency measurements."""

    track_id: str
    measurements: tuple[BurstFrequencyMeasurement, ...]

    @property
    def point_count(self) -> int:
        return len(self.measurements)

    @property
    def start_utc(self) -> dt.datetime:
        return self.measurements[0].t_utc

    @property
    def end_utc(self) -> dt.datetime:
        return self.measurements[-1].t_utc

    @property
    def duration_s(self) -> float:
        if len(self.measurements) < 2:
            return 0.0
        return self.measurements[-1].t_epoch_s - self.measurements[0].t_epoch_s

    @property
    def mean_freq_hz(self) -> float:
        return sum(m.f_obs_hz for m in self.measurements) / max(1, len(self.measurements))

    @property
    def freq_span_hz(self) -> float:
        freqs = [m.f_obs_hz for m in self.measurements]
        return (max(freqs) - min(freqs)) if freqs else 0.0

    @property
    def mean_snr_db(self) -> float:
        return sum(m.snr_db for m in self.measurements) / max(1, len(self.measurements))

    @property
    def max_snr_db(self) -> float:
        return max((m.snr_db for m in self.measurements), default=0.0)

    def linear_fit(self) -> tuple[float, float, float]:
        """Weighted linear fit f(t) = c0 + c1*(t - t0); returns (c0, c1, slope_sigma_hz_s)."""
        if len(self.measurements) < 2:
            return (self.measurements[0].f_obs_hz if self.measurements else 0.0, 0.0, float("inf"))
        t0 = self.measurements[0].t_epoch_s
        s0 = s1 = s2 = t_0 = t_1 = 0.0
        for m in self.measurements:
            w = 1.0 / max(m.sigma_f_hz * m.sigma_f_hz, 1e-6)
            tau = m.t_epoch_s - t0
            s0 += w
            s1 += w * tau
            s2 += w * tau * tau
            t_0 += w * m.f_obs_hz
            t_1 += w * tau * m.f_obs_hz
        det = s0 * s2 - s1 * s1
        if det <= 1e-18:
            return (t_0 / max(s0, 1e-12), 0.0, float("inf"))
        c0 = (s2 * t_0 - s1 * t_1) / det
        c1 = (s0 * t_1 - s1 * t_0) / det
        slope_sigma = math.sqrt(max(s0 / det, 0.0))
        return (c0, c1, slope_sigma)

    def to_dict(self) -> dict[str, Any]:
        c0, c1, slope_sig = self.linear_fit()
        return {
            "track_id": self.track_id,
            "point_count": self.point_count,
            "start_utc": self.start_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ") if self.measurements else None,
            "end_utc": self.end_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ") if self.measurements else None,
            "duration_s": round(self.duration_s, 3),
            "mean_freq_hz": round(self.mean_freq_hz, 3),
            "freq_span_hz": round(self.freq_span_hz, 3),
            "linear_intercept_hz": round(c0, 3),
            "linear_slope_hz_s": round(c1, 4),
            "slope_sigma_hz_s": round(slope_sig, 4) if math.isfinite(slope_sig) else None,
            "mean_snr_db": round(self.mean_snr_db, 3),
            "max_snr_db": round(self.max_snr_db, 3),
            "measurements": [m.to_dict() for m in self.measurements],
        }


# =====================================================================
# Per-Burst Frequency Extraction (Strictly Discontinuous)
# =====================================================================


def _resolve_burst_times_utc(
    bursts: Sequence[sdr.BurstRecord | Sequence[complex]],
    burst_times_utc: Sequence[dt.datetime | str] | None,
    *,
    default_start_utc: dt.datetime | None = None,
) -> list[dt.datetime]:
    n = len(bursts)
    if burst_times_utc is not None:
        if len(burst_times_utc) != n:
            raise ValueError(f"burst_times_utc length ({len(burst_times_utc)}) != bursts length ({n})")
        return [sky._parse_utc_timestamp(t) for t in burst_times_utc]

    origin = sky.ensure_utc(default_start_utc)
    if n == 0:
        return []
    first = bursts[0]
    if isinstance(first, sdr.BurstRecord) and any(
        isinstance(b, sdr.BurstRecord) and int(b.ts_us) > 0 for b in bursts
    ):
        ts0 = int(first.ts_us)
        out: list[dt.datetime] = []
        for idx, b in enumerate(bursts):
            if isinstance(b, sdr.BurstRecord):
                out.append(origin + dt.timedelta(microseconds=max(0, int(b.ts_us) - ts0)))
            else:
                out.append(origin + dt.timedelta(seconds=float(idx)))
        return out
    return [origin + dt.timedelta(seconds=float(i)) for i in range(n)]


def _extract_burst_samples(item: sdr.BurstRecord | Sequence[complex]) -> Sequence[complex]:
    return item.iq if isinstance(item, sdr.BurstRecord) else item


def extract_burst_frequency_measurements(
    bursts: Sequence[sdr.BurstRecord | Sequence[complex]],
    sample_rate_hz: float,
    center_freq_hz: float,
    *,
    burst_times_utc: Sequence[dt.datetime | str] | None = None,
    fft_size: int = 1024,
    window: str = "hann",
    overlap: float = 0.5,
    min_snr_db: float = 6.0,
    pfa: float = 1e-5,
    num_train: int = 16,
    num_guard: int = 4,
    max_peaks_per_burst: int = 5,
    exclude_dc_bins: int = 2,
    t_uncertainty_s: float = 0.05,
    use_numpy: bool | None = None,
) -> list[BurstFrequencyMeasurement]:
    """Extract per-burst `(t_utc, f_obs_hz, sigma_f_hz, snr_db, bw_hz)` from discontinuous IQ bursts.

    Each burst is transformed strictly on its own samples using
    ``sdr_signal_analysis.compute_spectrum`` and ``detect_signals_cfar`` with
    parabolic log-PSD sub-bin interpolation and CRLB-inspired ``sigma_f_hz``.
    """
    if not bursts:
        return []
    if sample_rate_hz <= 0.0:
        raise ValueError("sample_rate_hz must be positive")
    times = _resolve_burst_times_utc(bursts, burst_times_utc)
    measurements: list[BurstFrequencyMeasurement] = []

    for idx, (burst_obj, t_utc) in enumerate(zip(bursts, times)):
        samples = _extract_burst_samples(burst_obj)
        if len(samples) < 16:
            continue
        eff_fft = min(fft_size, sdr._prev_pow2(len(samples)))
        eff_fft = max(16, eff_fft)
        sp = sdr.compute_spectrum(
            samples,
            sample_rate_hz,
            fft_size=eff_fft,
            overlap=overlap,
            window=window,
            center_freq_hz=0.0,
            remove_dc=True,
            normalize="power",
            use_numpy=use_numpy,
        )
        cfar = sdr.detect_signals_cfar(
            sp["freqs_hz"],
            sp["psd_linear"],
            num_train=min(num_train, max(4, eff_fft // 8)),
            num_guard=min(num_guard, max(1, eff_fft // 32)),
            pfa=pfa,
            num_averages=sp["segments"],
            min_prominence_db=min_snr_db,
        )
        dc_bin = eff_fft // 2
        bin_hz = sample_rate_hz / eff_fft
        enbw_hz = float(sp["enbw_hz"])
        n_seg = max(1, int(sp["segments"]))
        psd_db = sp["psd_db"]
        freqs_bb = sp["freqs_hz"]
        b_idx = burst_obj.burst_idx if isinstance(burst_obj, sdr.BurstRecord) else idx

        accepted = 0
        for det in cfar["detections"]:
            pk = int(det["bin_index"])
            if abs(pk - dc_bin) <= exclude_dc_bins:
                continue
            snr_db = float(det["snr_db"])
            if snr_db < min_snr_db:
                continue

            # Parabolic log-PSD peak interpolation for sub-bin accuracy.
            delta_bins = 0.0
            if 0 < pk < eff_fft - 1:
                ym1 = float(psd_db[pk - 1])
                y0 = float(psd_db[pk])
                yp1 = float(psd_db[pk + 1])
                denom = ym1 - 2.0 * y0 + yp1
                if denom < -1e-12:
                    delta_bins = max(-0.5, min(0.5, 0.5 * (ym1 - yp1) / denom))

            f_bb = float(freqs_bb[pk]) + delta_bins * bin_hz
            f_obs = float(center_freq_hz) + f_bb
            snr_lin = max(1.0, 10.0 ** (snr_db / 10.0))
            sigma_f = max(
                0.05 * bin_hz,
                enbw_hz / math.sqrt(2.0 * snr_lin * n_seg),
            )
            bw_hz = max(bin_hz, float(det["bandwidth_hz"]))

            measurements.append(
                BurstFrequencyMeasurement(
                    burst_idx=int(b_idx),
                    t_utc=t_utc,
                    t_epoch_s=t_utc.timestamp(),
                    f_obs_hz=f_obs,
                    sigma_f_hz=sigma_f,
                    snr_db=snr_db,
                    bw_hz=bw_hz,
                    center_freq_hz=float(center_freq_hz),
                    f_baseband_hz=f_bb,
                    peak_db=float(det["peak_db"]),
                    noise_floor_db=float(det["noise_db"]),
                    t_uncertainty_s=float(t_uncertainty_s),
                    source="iq8_cfar_parabolic",
                )
            )
            accepted += 1
            if accepted >= max_peaks_per_burst:
                break

    return measurements


# =====================================================================
# Discontinuous Burst Time-Frequency Track Association (SO-06)
# =====================================================================


def associate_frequency_tracks(
    measurements: Sequence[BurstFrequencyMeasurement],
    *,
    max_gap_s: float = 180.0,
    max_jump_hz: float = 25_000.0,
    max_rate_hz_s: float = 1_500.0,
    max_accel_hz_s2: float = 12.0,
    gate_hz: float = 4_000.0,
    min_points: int = 1,
) -> list[FrequencyTrack]:
    """Link discontinuous per-burst frequency measurements into coherent time-frequency tracks."""
    if not measurements:
        return []
    ordered = sorted(measurements, key=lambda m: (m.t_epoch_s, m.burst_idx, -m.snr_db))

    # Group measurements occurring at the same burst/epoch so two simultaneous peaks
    # in one burst never collapse onto the same track.
    epochs: list[list[BurstFrequencyMeasurement]] = []
    for m in ordered:
        if (
            epochs
            and m.burst_idx == epochs[-1][0].burst_idx
            and abs(m.t_epoch_s - epochs[-1][0].t_epoch_s) < 1e-3
        ):
            epochs[-1].append(m)
        else:
            epochs.append([m])

    active_tracks: list[list[BurstFrequencyMeasurement]] = []

    def _estimate_local_slope(pts: list[BurstFrequencyMeasurement]) -> float:
        if len(pts) < 2:
            return 0.0
        window_pts = pts[-min(5, len(pts)):]
        t0 = window_pts[0].t_epoch_s
        xs = [p.t_epoch_s - t0 for p in window_pts]
        ys = [p.f_obs_hz for p in window_pts]
        mx = sum(xs) / len(xs)
        my = sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        if sxx <= 1e-9:
            return 0.0
        sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        return sxy / sxx

    for group in epochs:
        pairs: list[tuple[float, int, int]] = []  # (cost, track_idx, meas_idx)
        for ti, tr in enumerate(active_tracks):
            last = tr[-1]
            slope = _estimate_local_slope(tr)
            for mi, m in enumerate(group):
                dt_s = m.t_epoch_s - last.t_epoch_s
                if dt_s <= 0.0 or dt_s > max_gap_s:
                    continue
                implied_rate = abs((m.f_obs_hz - last.f_obs_hz) / max(dt_s, 1e-3))
                if implied_rate > max_rate_hz_s:
                    continue
                sig_comb = math.hypot(m.sigma_f_hz, last.sigma_f_hz)
                if len(tr) == 1:
                    df = abs(m.f_obs_hz - last.f_obs_hz)
                    tol = max(gate_hz, min(max_jump_hz, max_rate_hz_s * dt_s + 3.0 * sig_comb))
                    if df <= tol:
                        pairs.append((df / max(sig_comb, 100.0), ti, mi))
                else:
                    pred_f = last.f_obs_hz + slope * dt_s
                    innov = abs(m.f_obs_hz - pred_f)
                    accel_margin = min(15_000.0, 0.5 * max_accel_hz_s2 * (dt_s * dt_s))
                    tol = min(19_000.0, gate_hz + accel_margin + 3.5 * sig_comb)
                    if innov <= tol:
                        pairs.append((innov / max(sig_comb, 100.0), ti, mi))

        pairs.sort(key=lambda item: item[0])
        used_tracks: set[int] = set()
        used_meas: set[int] = set()
        for _, ti, mi in pairs:
            if ti in used_tracks or mi in used_meas:
                continue
            active_tracks[ti].append(group[mi])
            used_tracks.add(ti)
            used_meas.add(mi)

        for mi, m in enumerate(group):
            if mi not in used_meas:
                active_tracks.append([m])

    tracks = [
        FrequencyTrack(track_id=f"trk-{i + 1:03d}", measurements=tuple(pts))
        for i, pts in enumerate(active_tracks)
        if len(pts) >= min_points
    ]
    tracks.sort(key=lambda t: (-t.point_count, -t.duration_s, -t.mean_snr_db))
    return tracks


# =====================================================================
# Background Model: Stationary Terrestrial Carriers & Internal Spurs
# =====================================================================


@dataclass(frozen=True)
class BackgroundCarrier:
    """Learned persistent stationary terrestrial carrier or internal receiver spur."""

    carrier_id: str
    kind: str  # "internal_spur" or "stationary_terrestrial"
    center_freq_hz: float
    freq_std_hz: float
    persistence_frac: float
    hit_count: int
    total_bursts: int
    mean_snr_db: float
    max_snr_db: float
    slope_hz_s: float
    source: str = "baseline_learned"

    def to_dict(self) -> dict[str, Any]:
        return {
            "carrier_id": self.carrier_id,
            "kind": self.kind,
            "center_freq_hz": round(self.center_freq_hz, 3),
            "freq_std_hz": round(self.freq_std_hz, 3),
            "persistence_frac": round(self.persistence_frac, 4),
            "hit_count": int(self.hit_count),
            "total_bursts": int(self.total_bursts),
            "mean_snr_db": round(self.mean_snr_db, 3),
            "max_snr_db": round(self.max_snr_db, 3),
            "slope_hz_s": round(self.slope_hz_s, 4),
            "source": self.source,
        }


class BackgroundSignalModel:
    """Baseline background model for stationary terrestrial carriers & fixed receiver spurs."""

    def __init__(
        self,
        carriers: Sequence[BackgroundCarrier] = (),
        *,
        known_spur_freqs_hz: Sequence[float] = (),
        baseline_burst_count: int = 0,
        center_freq_hz: float = 0.0,
        spur_harmonic_base_hz: float | None = 40_000_000.0,
    ) -> None:
        self.carriers: tuple[BackgroundCarrier, ...] = tuple(carriers)
        self.known_spur_freqs_hz: tuple[float, ...] = tuple(sorted({float(f) for f in known_spur_freqs_hz}))
        self.baseline_burst_count: int = int(baseline_burst_count)
        self.center_freq_hz: float = float(center_freq_hz)
        self.spur_harmonic_base_hz: float | None = (
            float(spur_harmonic_base_hz) if spur_harmonic_base_hz is not None else None
        )

    @classmethod
    def fit_from_measurements(
        cls,
        measurements: Sequence[BurstFrequencyMeasurement],
        *,
        total_bursts: int | None = None,
        freq_bin_hz: float = 5_000.0,
        min_persistence: float = 0.4,
        max_slope_hz_s: float = 2.0,
        known_spur_freqs_hz: Sequence[float] = (),
        spur_tolerance_hz: float = 5_000.0,
        spur_harmonic_base_hz: float | None = 40_000_000.0,
        center_freq_hz: float = 0.0,
    ) -> "BackgroundSignalModel":
        """Learn stationary terrestrial carriers and internal spurs from baseline measurements."""
        burst_ids = {m.burst_idx for m in measurements}
        n_bursts = max(int(total_bursts) if total_bursts is not None else len(burst_ids), 1)
        known_spurs = [float(f) for f in known_spur_freqs_hz]

        # Include exact harmonics of 40 MHz clock near observed center frequency if configured.
        ref_fc = center_freq_hz or (measurements[0].center_freq_hz if measurements else 0.0)
        if spur_harmonic_base_hz and spur_harmonic_base_hz > 0.0 and ref_fc > 0.0:
            k_center = int(round(ref_fc / spur_harmonic_base_hz))
            for k in range(max(1, k_center - 1), k_center + 2):
                f_h = k * spur_harmonic_base_hz
                if abs(f_h - ref_fc) <= 20_000_000.0:
                    known_spurs.append(f_h)

        # Greedy frequency clustering of baseline peaks.
        clusters: list[list[BurstFrequencyMeasurement]] = []
        for m in sorted(measurements, key=lambda x: x.f_obs_hz):
            placed = False
            for cl in clusters:
                mean_f = sum(p.f_obs_hz for p in cl) / len(cl)
                if abs(m.f_obs_hz - mean_f) <= freq_bin_hz:
                    cl.append(m)
                    placed = True
                    break
            if not placed:
                clusters.append([m])

        carriers: list[BackgroundCarrier] = []
        for idx, cl in enumerate(clusters):
            uniq_bursts = {p.burst_idx for p in cl}
            persistence = len(uniq_bursts) / float(n_bursts)
            if persistence < min_persistence:
                continue
            freqs = [p.f_obs_hz for p in cl]
            mean_f = sum(freqs) / len(freqs)
            var_f = sum((f - mean_f) ** 2 for f in freqs) / max(1, len(freqs))
            std_f = math.sqrt(max(0.0, var_f))
            tr_tmp = FrequencyTrack(track_id=f"bg-{idx}", measurements=tuple(sorted(cl, key=lambda x: x.t_epoch_s)))
            _, slope, _ = tr_tmp.linear_fit()
            if len(cl) >= 2 and abs(slope) > max_slope_hz_s:
                # Moving / drifting signal during baseline is not stationary background.
                continue

            is_spur = any(abs(mean_f - f_sp) <= spur_tolerance_hz for f_sp in known_spurs)
            kind = "internal_spur" if is_spur else "stationary_terrestrial"
            carriers.append(
                BackgroundCarrier(
                    carrier_id=f"bg-{idx + 1:03d}",
                    kind=kind,
                    center_freq_hz=mean_f,
                    freq_std_hz=std_f,
                    persistence_frac=persistence,
                    hit_count=len(uniq_bursts),
                    total_bursts=n_bursts,
                    mean_snr_db=sum(p.snr_db for p in cl) / len(cl),
                    max_snr_db=max(p.snr_db for p in cl),
                    slope_hz_s=slope if math.isfinite(slope) else 0.0,
                    source="baseline_learned",
                )
            )

        carriers.sort(key=lambda c: (-c.persistence_frac, -c.mean_snr_db))
        return cls(
            carriers=carriers,
            known_spur_freqs_hz=known_spurs,
            baseline_burst_count=n_bursts,
            center_freq_hz=ref_fc,
            spur_harmonic_base_hz=spur_harmonic_base_hz,
        )

    @classmethod
    def fit_from_bursts(
        cls,
        bursts: Sequence[sdr.BurstRecord | Sequence[complex]],
        sample_rate_hz: float,
        center_freq_hz: float,
        *,
        burst_times_utc: Sequence[dt.datetime | str] | None = None,
        fft_size: int = 1024,
        min_snr_db: float = 6.0,
        freq_bin_hz: float = 5_000.0,
        min_persistence: float = 0.4,
        max_slope_hz_s: float = 2.0,
        known_spur_freqs_hz: Sequence[float] = (),
        spur_tolerance_hz: float = 5_000.0,
        spur_harmonic_base_hz: float | None = 40_000_000.0,
        use_numpy: bool | None = None,
    ) -> "BackgroundSignalModel":
        """Extract baseline measurements from pre-pass IQ bursts and fit the background model."""
        meas = extract_burst_frequency_measurements(
            bursts,
            sample_rate_hz,
            center_freq_hz,
            burst_times_utc=burst_times_utc,
            fft_size=fft_size,
            min_snr_db=min_snr_db,
            use_numpy=use_numpy,
        )
        return cls.fit_from_measurements(
            meas,
            total_bursts=len(bursts),
            freq_bin_hz=freq_bin_hz,
            min_persistence=min_persistence,
            max_slope_hz_s=max_slope_hz_s,
            known_spur_freqs_hz=known_spur_freqs_hz,
            spur_tolerance_hz=spur_tolerance_hz,
            spur_harmonic_base_hz=spur_harmonic_base_hz,
            center_freq_hz=center_freq_hz,
        )

    def internal_spur_freqs_hz(self) -> list[float]:
        """Return all known + baseline-learned internal spur frequencies in Hz."""
        spurs = list(self.known_spur_freqs_hz)
        for c in self.carriers:
            if c.kind == "internal_spur":
                spurs.append(c.center_freq_hz)
        return sorted(set(spurs))

    def match_frequency(
        self,
        freq_hz: float,
        *,
        slope_hz_s: float = 0.0,
        match_tol_hz: float = 5_000.0,
        max_stationary_slope_hz_s: float = 3.0,
    ) -> dict[str, Any]:
        """Check whether ``freq_hz`` matches a learned background carrier or internal spur."""
        best_carrier: BackgroundCarrier | None = None
        best_dist = float("inf")
        for c in self.carriers:
            dist = abs(freq_hz - c.center_freq_hz)
            if dist < best_dist:
                best_dist = dist
                best_carrier = c

        best_spur_f: float | None = None
        best_spur_dist = float("inf")
        for f_sp in self.internal_spur_freqs_hz():
            d = abs(freq_hz - f_sp)
            if d < best_spur_dist:
                best_spur_dist = d
                best_spur_f = f_sp

        is_stationary = abs(slope_hz_s) <= max_stationary_slope_hz_s
        if best_spur_f is not None and best_spur_dist <= match_tol_hz and is_stationary:
            return {
                "matched": True,
                "kind": "internal_spur",
                "nearest_freq_hz": round(best_spur_f, 3),
                "offset_hz": round(freq_hz - best_spur_f, 3),
                "persistence_frac": best_carrier.persistence_frac if best_carrier and best_carrier.kind == "internal_spur" else 1.0,
            }
        if best_carrier is not None and best_dist <= match_tol_hz and is_stationary:
            return {
                "matched": True,
                "kind": best_carrier.kind,
                "nearest_freq_hz": round(best_carrier.center_freq_hz, 3),
                "offset_hz": round(freq_hz - best_carrier.center_freq_hz, 3),
                "persistence_frac": round(best_carrier.persistence_frac, 4),
            }
        return {
            "matched": False,
            "kind": "none",
            "nearest_freq_hz": round(best_carrier.center_freq_hz, 3) if best_carrier else None,
            "offset_hz": round(freq_hz - best_carrier.center_freq_hz, 3) if best_carrier else None,
            "persistence_frac": 0.0,
        }

    def classify_track(
        self,
        track: FrequencyTrack,
        *,
        match_tol_hz: float = 5_000.0,
        max_stationary_slope_hz_s: float = 3.0,
    ) -> dict[str, Any]:
        _, slope, _ = track.linear_fit()
        return self.match_frequency(
            track.mean_freq_hz,
            slope_hz_s=slope if math.isfinite(slope) else 0.0,
            match_tol_hz=match_tol_hz,
            max_stationary_slope_hz_s=max_stationary_slope_hz_s,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": "fg-sat-background-model-v1",
            "baseline_burst_count": self.baseline_burst_count,
            "center_freq_hz": round(self.center_freq_hz, 3),
            "spur_harmonic_base_hz": self.spur_harmonic_base_hz,
            "known_spur_freqs_hz": [round(f, 3) for f in self.known_spur_freqs_hz],
            "carrier_count": len(self.carriers),
            "carriers": [c.to_dict() for c in self.carriers],
        }

    @classmethod
    def from_dict(cls, doc: dict[str, Any]) -> "BackgroundSignalModel":
        carriers = [
            BackgroundCarrier(
                carrier_id=str(c["carrier_id"]),
                kind=str(c["kind"]),
                center_freq_hz=float(c["center_freq_hz"]),
                freq_std_hz=float(c.get("freq_std_hz", 0.0)),
                persistence_frac=float(c.get("persistence_frac", 1.0)),
                hit_count=int(c.get("hit_count", 1)),
                total_bursts=int(c.get("total_bursts", 1)),
                mean_snr_db=float(c.get("mean_snr_db", 0.0)),
                max_snr_db=float(c.get("max_snr_db", 0.0)),
                slope_hz_s=float(c.get("slope_hz_s", 0.0)),
                source=str(c.get("source", "deserialized")),
            )
            for c in doc.get("carriers", ())
        ]
        return cls(
            carriers=carriers,
            known_spur_freqs_hz=doc.get("known_spur_freqs_hz", ()),
            baseline_burst_count=int(doc.get("baseline_burst_count", 0)),
            center_freq_hz=float(doc.get("center_freq_hz", 0.0)),
            spur_harmonic_base_hz=doc.get("spur_harmonic_base_hz"),
        )


# =====================================================================
# Doppler-Aligned Weak-Signal Non-Coherent Integration (SO-06)
# =====================================================================


def _evaluate_doppler_shifts_hz(
    doppler_curve: Callable[[dt.datetime], float] | dict[str, Any] | Sequence[float],
    burst_times_utc: Sequence[dt.datetime],
) -> list[float]:
    if callable(doppler_curve):
        return [float(doppler_curve(t)) for t in burst_times_utc]
    if isinstance(doppler_curve, dict):
        shifts: list[float] = []
        for t in burst_times_utc:
            interp = sky._interpolate_pass_at_time(doppler_curve, t)
            if interp is None:
                raise ValueError(
                    f"burst timestamp {t.strftime('%Y-%m-%dT%H:%M:%SZ')} lies outside candidate pass window"
                )
            shifts.append(float(interp["doppler_hz"]))
        return shifts
    vals = [float(x) for x in doppler_curve]
    if len(vals) != len(burst_times_utc):
        raise ValueError(
            f"doppler_curve length ({len(vals)}) != burst_times_utc length ({len(burst_times_utc)})"
        )
    return vals


def _robust_noise_mean_std(
    psd_linear: Sequence[float],
    *,
    exclude_bins: set[int] | None = None,
    peak_guard_bins: int = 4,
) -> tuple[float, float, int]:
    """Compute unbiased noise mean & std over background bins (excluding DC & peak neighborhood).

    Avoids percentile tail-clipping so exponential (N=1) and Gamma(N) (N>1)
    noise distributions retain exact theoretical standard deviation scaling
    (sigma_N / sigma_1 = 1 / sqrt(N)).
    """
    n = len(psd_linear)
    excl = set(exclude_bins or ())
    cand = [k for k in range(n) if k not in excl and math.isfinite(psd_linear[k])]
    if not cand:
        return (1e-18, 1e-18, 0)
    # Guard only the top peak neighborhood so a narrowband tone does not bias noise stats.
    pk = max(cand, key=lambda k: psd_linear[k])
    for off in range(-peak_guard_bins, peak_guard_bins + 1):
        if 0 <= pk + off < n:
            excl.add(pk + off)
    vals = [float(psd_linear[k]) for k in range(n) if k not in excl and math.isfinite(psd_linear[k])]
    if len(vals) < 4:
        vals = [float(psd_linear[k]) for k in cand]
    mean_v = sum(vals) / len(vals)
    var_v = sum((v - mean_v) ** 2 for v in vals) / max(1, len(vals) - 1)
    std_v = math.sqrt(max(var_v, 1e-36))
    return (mean_v, std_v, len(vals))


def _shift_psd_linear_by_neg_doppler(
    freqs_hz: Sequence[float],
    psd_linear: Sequence[float],
    doppler_hz: float,
) -> tuple[list[float], list[bool]]:
    """Shift a burst PSD by ``-doppler_hz`` via linear interpolation onto ``freqs_hz``.

    A signal at rest frequency ``f_rest`` appears in burst ``i`` at
    ``f_obs = f_rest + doppler_hz``, so ``P_aligned(f_rest) = P_obs(f_rest + doppler_hz)``.
    """
    n = len(freqs_hz)
    if n < 2:
        return (list(psd_linear), [True] * n)
    f0 = float(freqs_hz[0])
    df = float(freqs_hz[1] - freqs_hz[0])
    out = [0.0] * n
    valid = [False] * n
    for k in range(n):
        f_query = float(freqs_hz[k]) + doppler_hz
        pos = (f_query - f0) / df
        if pos < 0.0 or pos > (n - 1):
            continue
        lo = int(math.floor(pos))
        hi = min(n - 1, lo + 1)
        frac = pos - lo
        out[k] = float(psd_linear[lo]) * (1.0 - frac) + float(psd_linear[hi]) * frac
        valid[k] = True
    return out, valid


def integrate_along_doppler_curve(
    bursts: Sequence[sdr.BurstRecord | Sequence[complex]] | None,
    sample_rate_hz: float,
    center_freq_hz: float,
    doppler_curve: Callable[[dt.datetime], float] | dict[str, Any] | Sequence[float],
    *,
    burst_times_utc: Sequence[dt.datetime | str] | None = None,
    fft_size: int = 1024,
    window: str = "hann",
    overlap: float = 0.0,
    shift_mode: str = "iq_mix",
    exclude_dc_bins: int = 2,
    z_threshold: float = DEFAULT_INTEGRATION_Z_THRESHOLD,
    search_band_hz: tuple[float, float] | None = None,
    precomputed_psds: Sequence[dict[str, Any]] | None = None,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Doppler-aligned non-coherent weak-signal PSD integration across ``N`` discontinuous bursts.

    Shifts each burst's spectral energy by ``-D_s(t_i)`` onto a common rest-frequency
    grid and averages spectral power non-coherently across all ``N`` bursts, achieving
    ``~sqrt(N)`` radiometer detection SNR (z-score) gain on weak signals buried in
    single-burst noise while preserving an unaligned baseline for comparison.
    """
    if bursts is None and precomputed_psds is None:
        raise ValueError("either bursts or precomputed_psds must be supplied")

    mode = str(shift_mode or "iq_mix").strip().lower()
    if mode not in ("iq_mix", "psd_interp"):
        raise ValueError(f"unsupported shift_mode {shift_mode!r}; expected 'iq_mix' or 'psd_interp'")

    if precomputed_psds is not None:
        n_bursts = len(precomputed_psds)
        if n_bursts == 0:
            raise ValueError("precomputed_psds must be non-empty")
        times = _resolve_burst_times_utc([()] * n_bursts, burst_times_utc)
        dopplers_hz = _evaluate_doppler_shifts_hz(doppler_curve, times)
        base_freqs = [float(f) for f in precomputed_psds[0]["freqs_hz"]]
        n_bins = len(base_freqs)
        eff_fft = n_bins
        mode = "psd_interp"
        raw_psds = [[float(v) for v in sp["psd_linear"]] for sp in precomputed_psds]
        aligned_psds: list[list[float]] = []
        valid_masks: list[list[bool]] = []
        for psd_i, d_hz in zip(raw_psds, dopplers_hz):
            sh, vm = _shift_psd_linear_by_neg_doppler(base_freqs, psd_i, d_hz)
            aligned_psds.append(sh)
            valid_masks.append(vm)
    else:
        assert bursts is not None
        n_bursts = len(bursts)
        if n_bursts == 0:
            raise ValueError("bursts must be non-empty")
        times = _resolve_burst_times_utc(bursts, burst_times_utc)
        dopplers_hz = _evaluate_doppler_shifts_hz(doppler_curve, times)
        first_s = _extract_burst_samples(bursts[0])
        eff_fft = max(16, min(fft_size, sdr._prev_pow2(len(first_s))))
        base_freqs = sdr.fft_freqs_shifted(eff_fft, sample_rate_hz, center_freq_hz)
        n_bins = eff_fft

        raw_psds = []
        aligned_psds = []
        valid_masks = []
        for b_obj, d_hz in zip(bursts, dopplers_hz):
            samples = _extract_burst_samples(b_obj)
            sp_raw = sdr.compute_spectrum(
                samples,
                sample_rate_hz,
                fft_size=eff_fft,
                overlap=overlap,
                window=window,
                center_freq_hz=center_freq_hz,
                remove_dc=True,
                normalize="power",
                use_numpy=use_numpy,
            )
            raw_psds.append(list(sp_raw["psd_linear"]))
            if mode == "iq_mix":
                # Remove DC prior to mixing by -D_s(t_i) so no shifted DC spur appears
                # across the Doppler sweep, then compute per-burst PSD non-coherently.
                n_s = len(samples)
                mean_i = sum(z.real for z in samples) / n_s
                mean_q = sum(z.imag for z in samples) / n_s
                nodc = [complex(z.real - mean_i, z.imag - mean_q) for z in samples]
                shifted_iq = sdr.apply_cfo_correction(nodc, d_hz, sample_rate_hz, use_numpy=use_numpy)
                sp_al = sdr.compute_spectrum(
                    shifted_iq,
                    sample_rate_hz,
                    fft_size=eff_fft,
                    overlap=overlap,
                    window=window,
                    center_freq_hz=center_freq_hz,
                    remove_dc=False,
                    normalize="power",
                    use_numpy=use_numpy,
                )
                aligned_psds.append(list(sp_al["psd_linear"]))
                valid_masks.append([True] * n_bins)
            else:
                sh, vm = _shift_psd_linear_by_neg_doppler(base_freqs, sp_raw["psd_linear"], d_hz)
                aligned_psds.append(sh)
                valid_masks.append(vm)

    # Mask raw DC bins (and only exact DC bin on unaligned spectrum; iq_mix removes DC before shift).
    dc_bin = n_bins // 2
    excl_raw = {k for k in range(max(0, dc_bin - exclude_dc_bins), min(n_bins, dc_bin + exclude_dc_bins + 1))}
    excl_aligned = set(excl_raw) if mode == "psd_interp" else set()

    # Non-coherent average across N bursts (aligned & unaligned controls).
    aligned_avg = [0.0] * n_bins
    aligned_cnt = [0] * n_bins
    unaligned_avg = [0.0] * n_bins
    for i in range(n_bursts):
        p_raw = raw_psds[i]
        p_al = aligned_psds[i]
        vm = valid_masks[i]
        for k in range(n_bins):
            unaligned_avg[k] += p_raw[k]
            if vm[k]:
                aligned_avg[k] += p_al[k]
                aligned_cnt[k] += 1

    for k in range(n_bins):
        unaligned_avg[k] /= float(n_bursts)
        aligned_avg[k] = (aligned_avg[k] / float(aligned_cnt[k])) if aligned_cnt[k] > 0 else 1e-18

    # Evaluate eligible search bins.
    def _eligible_bins(excl: set[int]) -> list[int]:
        out_bins: list[int] = []
        for k in range(n_bins):
            if k in excl or aligned_cnt[k] == 0:
                continue
            if search_band_hz is not None:
                if not (search_band_hz[0] <= base_freqs[k] <= search_band_hz[1]):
                    continue
            out_bins.append(k)
        return out_bins or [k for k in range(n_bins) if k not in excl]

    elig_al = _eligible_bins(excl_aligned)
    elig_raw = _eligible_bins(excl_raw)

    # Compute noise stats & radiometer detection z-scores.
    mu_al, sig_al, _ = _robust_noise_mean_std(aligned_avg, exclude_bins=excl_aligned)
    pk_al_bin = max(elig_al, key=lambda k: aligned_avg[k])
    pk_al_lin = aligned_avg[pk_al_bin]
    aligned_z = (pk_al_lin - mu_al) / max(sig_al, 1e-30)

    mu_un, sig_un, _ = _robust_noise_mean_std(unaligned_avg, exclude_bins=excl_raw)
    pk_un_bin = max(elig_raw, key=lambda k: unaligned_avg[k])
    unaligned_z = (unaligned_avg[pk_un_bin] - mu_un) / max(sig_un, 1e-30)

    # Single-burst z-score statistics evaluated BOTH at the aligned target bin (de-shifted)
    # and as single-burst global peaks; single-burst detectability uses the exponential
    # false-alarm threshold for N=1 (P(Exp(1) > 1 + z_1) = exp(-(1+z_1)) -> z_1 = 9.0 ~ 4.5e-5).
    single_burst_z_thresh = max(float(z_threshold), 9.0)
    single_target_z: list[float] = []
    single_global_z: list[float] = []
    single_noise_stds: list[float] = []
    single_detected_count = 0
    for i in range(n_bursts):
        mu_i, sig_i, _ = _robust_noise_mean_std(aligned_psds[i], exclude_bins=excl_aligned)
        single_noise_stds.append(sig_i)
        z_at_target = (aligned_psds[i][pk_al_bin] - mu_i) / max(sig_i, 1e-30)
        single_target_z.append(z_at_target)
        pk_i_bin = max(elig_raw, key=lambda k: raw_psds[i][k])
        mu_ri, sig_ri, _ = _robust_noise_mean_std(raw_psds[i], exclude_bins=excl_raw)
        z_global_i = (raw_psds[i][pk_i_bin] - mu_ri) / max(sig_ri, 1e-30)
        single_global_z.append(z_global_i)
        if z_at_target >= single_burst_z_thresh:
            single_detected_count += 1

    single_target_z_mean = sum(single_target_z) / max(1, len(single_target_z))
    single_target_z_med = sdr._median(single_target_z)
    single_noise_std_med = sdr._median(single_noise_stds)
    noise_std_reduction = single_noise_std_med / max(sig_al, 1e-30)
    snr_gain_lin = aligned_z / max(single_target_z_mean, 1e-9) if single_target_z_mean > 0.0 else 0.0
    snr_gain_db = 10.0 * math.log10(max(snr_gain_lin, 1e-12)) if snr_gain_lin > 0.0 else 0.0
    theo_sqrt_n = math.sqrt(float(n_bursts))

    aligned_db = [10.0 * math.log10(max(v, 1e-18)) for v in aligned_avg]
    unaligned_db = [10.0 * math.log10(max(v, 1e-18)) for v in unaligned_avg]

    return {
        "schema": "fg-sat-doppler-integration-v1",
        "method": "noncoherent_doppler_aligned_psd_average",
        "shift_mode": mode,
        "burst_count": n_bursts,
        "fft_size": eff_fft,
        "sample_rate_hz": float(sample_rate_hz),
        "center_freq_hz": float(center_freq_hz),
        "doppler_span_hz": round(max(dopplers_hz) - min(dopplers_hz), 3),
        "doppler_shifts_hz": [round(d, 3) for d in dopplers_hz],
        "z_threshold": float(z_threshold),
        "detected": bool(aligned_z >= z_threshold),
        "aligned_peak_bin": int(pk_al_bin),
        "aligned_peak_rest_freq_hz": round(base_freqs[pk_al_bin], 3),
        "aligned_peak_db": round(aligned_db[pk_al_bin], 3),
        "aligned_noise_mean_db": round(10.0 * math.log10(max(mu_al, 1e-18)), 3),
        "aligned_peak_excess_db": round(10.0 * math.log10(max(pk_al_lin / max(mu_al, 1e-30), 1e-12)), 3),
        "aligned_z_score": round(aligned_z, 3),
        "unaligned_peak_freq_hz": round(base_freqs[pk_un_bin], 3),
        "unaligned_z_score": round(unaligned_z, 3),
        "alignment_gain_over_unaligned": round(aligned_z / max(unaligned_z, 1e-6), 3),
        "single_burst_target_z_mean": round(single_target_z_mean, 3),
        "single_burst_target_z_median": round(single_target_z_med, 3),
        "single_burst_target_z_max": round(max(single_target_z), 3),
        "single_burst_global_z_max": round(max(single_global_z), 3),
        "single_burst_detected_count": int(single_detected_count),
        "noise_std_single_median": single_noise_std_med,
        "noise_std_aligned": sig_al,
        "noise_std_reduction_ratio": round(noise_std_reduction, 3),
        "snr_gain_linear": round(snr_gain_lin, 3),
        "snr_gain_db": round(snr_gain_db, 3),
        "theoretical_sqrt_n_gain": round(theo_sqrt_n, 3),
        "theoretical_sqrt_n_gain_db": round(10.0 * math.log10(theo_sqrt_n), 3),
        "rest_freqs_hz": base_freqs,
        "aligned_psd_linear": aligned_avg,
        "aligned_psd_db": aligned_db,
        "unaligned_psd_linear": unaligned_avg,
        "unaligned_psd_db": unaligned_db,
    }


# =====================================================================
# Constrained Multi-Model chi^2_s Satellite Attribution (SO-07)
# =====================================================================


def solve_bounded_linear_wls(
    tau: Sequence[float],
    residual: Sequence[float],
    sigma: Sequence[float],
    b0_bound: float,
    b1_bound: float,
) -> dict[str, Any]:
    """Solve exact 2D box-constrained weighted least squares to machine precision:

        min_{b0 in [-B0, B0], b1 in [-B1, B1]} sum_i ((r_i - b0 - b1 * tau_i) / sigma_i)^2

    Because the objective is convex quadratic on a compact rectangle, the exact
    global optimum lies at the unconstrained interior stationary point (when
    feasible) or on one of the 4 boundary edges / 4 corners.
    """
    n = len(tau)
    if n == 0 or len(residual) != n or len(sigma) != n:
        raise ValueError("tau, residual, and sigma must be non-empty and equal length")
    B0 = max(0.0, float(b0_bound))
    B1 = max(0.0, float(b1_bound))

    ws = [1.0 / max(float(s) * float(s), 1e-12) for s in sigma]
    s0 = sum(ws)
    s1 = sum(w * t for w, t in zip(ws, tau))
    s2 = sum(w * t * t for w, t in zip(ws, tau))
    t0 = sum(w * r for w, r in zip(ws, residual))
    t1 = sum(w * t * r for w, t, r in zip(ws, tau, residual))

    def _eval(b0: float, b1: float) -> float:
        return sum(w * ((r - b0 - b1 * t) ** 2) for w, t, r in zip(ws, tau, residual))

    candidates: list[tuple[float, float]] = []

    # 1. Interior unconstrained stationary point.
    det = s0 * s2 - s1 * s1
    if det > 1e-18:
        b0_u = (s2 * t0 - s1 * t1) / det
        b1_u = (s0 * t1 - s1 * t0) / det
        if -B0 <= b0_u <= B0 and -B1 <= b1_u <= B1:
            candidates.append((b0_u, b1_u))

    # 2. Boundary edges with exact 1D optimum clamped to orthogonal box bound.
    for b0_fix in (-B0, B0):
        b1_opt = ((t1 - s1 * b0_fix) / s2) if s2 > 1e-18 else 0.0
        b1_clamped = max(-B1, min(B1, b1_opt))
        candidates.append((b0_fix, b1_clamped))

    for b1_fix in (-B1, B1):
        b0_opt = ((t0 - s1 * b1_fix) / s0) if s0 > 1e-18 else 0.0
        b0_clamped = max(-B0, min(B0, b0_opt))
        candidates.append((b0_clamped, b1_fix))

    # 3. All 4 corners explicitly.
    for b0_c in (-B0, B0):
        for b1_c in (-B1, B1):
            candidates.append((b0_c, b1_c))

    best_b0, best_b1 = min(candidates, key=lambda pair: _eval(pair[0], pair[1]))
    best_chi2 = _eval(best_b0, best_b1)
    res_post = [r - best_b0 - best_b1 * t for t, r in zip(tau, residual)]
    rms_hz = math.sqrt(sum(v * v for v in res_post) / n)

    eps0 = max(1e-9, 1e-6 * B0) if B0 > 0.0 else 0.0
    eps1 = max(1e-9, 1e-6 * B1) if B1 > 0.0 else 0.0
    return {
        "b0_hz": best_b0,
        "b1_hz_s": best_b1,
        "chi2": best_chi2,
        "residual_rms_hz": rms_hz,
        "hit_b0_bound": bool(B0 > 0.0 and abs(abs(best_b0) - B0) <= eps0),
        "hit_b1_bound": bool(B1 > 0.0 and abs(abs(best_b1) - B1) <= eps1),
        "b0_bound_hz": B0,
        "b1_bound_hz_s": B1,
    }


def _normalize_track_points(
    track: FrequencyTrack | Sequence[BurstFrequencyMeasurement] | Sequence[dict[str, Any]],
) -> tuple[str, list[BurstFrequencyMeasurement]]:
    if isinstance(track, FrequencyTrack):
        return (track.track_id, list(track.measurements))
    pts: list[BurstFrequencyMeasurement] = []
    for idx, item in enumerate(track):
        if isinstance(item, BurstFrequencyMeasurement):
            pts.append(item)
        elif isinstance(item, dict):
            t_raw = item.get("t_utc") or item.get("obs_time_utc") or item.get("time_utc")
            if t_raw is None:
                raise ValueError("track measurement dict missing t_utc")
            t_dt = sky._parse_utc_timestamp(t_raw)
            f_obs = float(item["f_obs_hz"])
            sigma_f = float(item.get("sigma_f_hz", 200.0))
            if sigma_f <= 0.0:
                raise ValueError(f"sigma_f_hz must be positive, got {sigma_f}")
            pts.append(
                BurstFrequencyMeasurement(
                    burst_idx=int(item.get("burst_idx", idx)),
                    t_utc=t_dt,
                    t_epoch_s=t_dt.timestamp(),
                    f_obs_hz=f_obs,
                    sigma_f_hz=sigma_f,
                    snr_db=float(item.get("snr_db", 10.0)),
                    bw_hz=float(item.get("bw_hz", 1000.0)),
                    center_freq_hz=float(item.get("center_freq_hz", f_obs)),
                    f_baseband_hz=float(item.get("f_baseband_hz", 0.0)),
                )
            )
        else:
            raise TypeError(f"unsupported track measurement type: {type(item).__name__}")
    pts.sort(key=lambda m: m.t_epoch_s)
    return ("track", pts)


def _resolve_cal_bounds_hz(
    rx_cal_bounds: sky.ReceiverCalibrationModel | dict[str, Any] | tuple[float, float] | str | None,
    carrier_freq_mhz: float,
) -> tuple[float, float, dict[str, Any]]:
    if isinstance(rx_cal_bounds, tuple) and len(rx_cal_bounds) == 2:
        b0 = float(rx_cal_bounds[0])
        b1 = float(rx_cal_bounds[1])
        if b0 < 0.0 or b1 < 0.0:
            raise ValueError("rx_cal_bounds tuple entries must be non-negative")
        return b0, b1, {"source": "explicit_tuple", "B0_hz": b0, "B1_hz_s": b1}
    model = sky.resolve_rx_calibration_model(rx_cal_bounds)
    b0 = model.offset_bound_hz(carrier_freq_mhz)
    b1 = float(model.drift_bound_hz_s)
    return b0, b1, {
        "source": f"calibration_model:{model.name}",
        "B0_hz": round(b0, 3),
        "B1_hz_s": round(b1, 4),
        "model": model.to_dict(carrier_freq_mhz),
    }


def evaluate_satellite_attribution_models(
    track: FrequencyTrack | Sequence[BurstFrequencyMeasurement] | Sequence[dict[str, Any]],
    candidate_passes: Sequence[dict[str, Any]],
    rx_cal_bounds: sky.ReceiverCalibrationModel | dict[str, Any] | tuple[float, float] | str | None,
    background_model: BackgroundSignalModel | None = None,
    *,
    min_elevation_deg: float = 0.0,
    band_tolerance_mhz: float = sky.DEFAULT_BAND_TOLERANCE_MHZ,
    reject_stale_tle: bool = True,
    min_delta_bic_vs_null: float = DEFAULT_MIN_DELTA_BIC_VS_NULL,
    min_delta_bic_runner_up: float = DEFAULT_MIN_DELTA_BIC_RUNNER_UP,
    max_reduced_chi2: float = DEFAULT_MAX_REDUCED_CHI2,
    spur_match_tol_hz: float = 5_000.0,
) -> dict[str, Any]:
    """Constrained multi-model chi^2_s / BIC satellite attribution against null hypotheses.

    For each visible candidate satellite pass ``s``, minimizes:
        chi^2_s = min_{b0 in [-B0, B0], b1 in [-B1, B1]}
                  sum_{i=1}^N [f_i - f_{0,s} - D_s(t_i) - b0 - b1*(t_i - t_0)]^2 / sigma_i^2
    and compares ``BIC_s = chi^2_s + k_s * ln(N)`` against competing null models:
      - ``stationary_terrestrial`` (unknown constant carrier ``c_0``, ``k=1``)
      - ``linear_drift`` (unconstrained linear drift ``c_0 + c_1*(t - t_0)``, ``k=2``)
      - ``internal_spur`` (fixed known/learned receiver spur ``f_spur``, ``k=0``)
    enforcing bounded ``(b_0, b_1)``, stale-TLE rejection, and multi-candidate
    exclusion margin.
    """
    track_id, pts = _normalize_track_points(track)
    n_pts = len(pts)
    if n_pts == 0:
        return {
            "schema": "fg-sat-attribution-chi2-v1",
            "track_id": track_id,
            "attributed": False,
            "confirmed": False,
            "attribution_status": "rejected",
            "verdict": "rejected_empty_track",
            "matched_pass": None,
            "candidate_pass": None,
            "rejection_reasons": ["empty_track"],
            "explanation": "Fail-closed rejection: frequency track contains zero measurements.",
        }

    f_mean_hz = sum(p.f_obs_hz for p in pts) / n_pts
    f_mean_mhz = f_mean_hz / 1_000_000.0
    B0_hz, B1_hz_s, cal_meta = _resolve_cal_bounds_hz(rx_cal_bounds, f_mean_mhz)

    t0_s = pts[0].t_epoch_s
    taus = [p.t_epoch_s - t0_s for p in pts]
    fs = [p.f_obs_hz for p in pts]
    sigmas = [max(float(p.sigma_f_hz), 1e-3) for p in pts]
    ws = [1.0 / (s * s) for s in sigmas]
    ln_n = math.log(max(n_pts, 1))
    span_s = taus[-1] - taus[0]

    # 1. Competing Null Models.
    # 1a. stationary_terrestrial: f_i = c0 (k=1)
    s0 = sum(ws)
    c0_terr = sum(w * f for w, f in zip(ws, fs)) / max(s0, 1e-18)
    chi2_terr = sum(w * ((f - c0_terr) ** 2) for w, f in zip(ws, fs))
    bic_terr = chi2_terr + 1.0 * ln_n
    rms_terr = math.sqrt(sum((f - c0_terr) ** 2 for f in fs) / n_pts)

    # 1b. linear_drift: f_i = c0 + c1 * tau_i (unconstrained, k=2)
    s1 = sum(w * t for w, t in zip(ws, taus))
    s2 = sum(w * t * t for w, t in zip(ws, taus))
    tf0 = sum(w * f for w, f in zip(ws, fs))
    tf1 = sum(w * t * f for w, t, f in zip(ws, taus, fs))
    det = s0 * s2 - s1 * s1
    if n_pts >= 2 and det > 1e-18:
        c0_drift = (s2 * tf0 - s1 * tf1) / det
        c1_drift = (s0 * tf1 - s1 * tf0) / det
    else:
        c0_drift = c0_terr
        c1_drift = 0.0
    chi2_drift = sum(w * ((f - c0_drift - c1_drift * t) ** 2) for w, t, f in zip(ws, taus, fs))
    k_drift = 2.0 if n_pts >= 2 else 1.0
    bic_drift = chi2_drift + k_drift * ln_n
    rms_drift = math.sqrt(sum((f - c0_drift - c1_drift * t) ** 2 for t, f in zip(taus, fs)) / n_pts)

    # 1c. internal_spur: f_i = f_spur_known (k=0)
    spur_freqs = background_model.internal_spur_freqs_hz() if background_model is not None else []
    spur_applicable = False
    nearest_spur_hz: float | None = None
    chi2_spur = float("inf")
    bic_spur = float("inf")
    rms_spur: float | None = None
    if spur_freqs:
        nearest_spur_hz = min(spur_freqs, key=lambda f_sp: abs(f_sp - f_mean_hz))
        chi2_spur = sum(w * ((f - nearest_spur_hz) ** 2) for w, f in zip(ws, fs))
        bic_spur = chi2_spur  # k = 0 fixed known spur frequency
        rms_spur = math.sqrt(sum((f - nearest_spur_hz) ** 2 for f in fs) / n_pts)
        spur_applicable = abs(f_mean_hz - nearest_spur_hz) <= max(spur_match_tol_hz, 5.0 * sdr._median(sigmas))

    bg_check = (
        background_model.match_frequency(
            f_mean_hz,
            slope_hz_s=c1_drift,
            match_tol_hz=spur_match_tol_hz,
        )
        if background_model is not None
        else {"matched": False, "kind": "none"}
    )

    null_models: dict[str, dict[str, Any]] = {
        "stationary_terrestrial": {
            "k": 1,
            "c0_hz": round(c0_terr, 3),
            "chi2": round(chi2_terr, 4),
            "reduced_chi2": round(chi2_terr / max(1, n_pts - 1), 4),
            "bic": round(bic_terr, 4),
            "residual_rms_hz": round(rms_terr, 3),
            "background_matched": bool(bg_check.get("matched") and bg_check.get("kind") == "stationary_terrestrial"),
        },
        "linear_drift": {
            "k": int(k_drift),
            "c0_hz": round(c0_drift, 3),
            "c1_hz_s": round(c1_drift, 4),
            "chi2": round(chi2_drift, 4),
            "reduced_chi2": round(chi2_drift / max(1, n_pts - int(k_drift)), 4),
            "bic": round(bic_drift, 4),
            "residual_rms_hz": round(rms_drift, 3),
        },
        "internal_spur": {
            "k": 0,
            "applicable": spur_applicable,
            "spur_freq_hz": round(nearest_spur_hz, 3) if nearest_spur_hz is not None else None,
            "chi2": round(chi2_spur, 4) if math.isfinite(chi2_spur) else None,
            "reduced_chi2": round(chi2_spur / max(1, n_pts), 4) if math.isfinite(chi2_spur) else None,
            "bic": round(bic_spur, 4) if math.isfinite(bic_spur) else None,
            "residual_rms_hz": round(rms_spur, 3) if rms_spur is not None else None,
            "background_matched": bool(bg_check.get("matched") and bg_check.get("kind") == "internal_spur"),
        },
    }

    null_bics: list[tuple[float, str]] = [
        (bic_terr, "stationary_terrestrial"),
        (bic_drift, "linear_drift"),
    ]
    if math.isfinite(bic_spur):
        null_bics.append((bic_spur, "internal_spur"))
    null_bics.sort(key=lambda pair: pair[0])
    best_null_bic, best_null_name = null_bics[0]

    # 2. Evaluate Every Candidate Satellite Pass s via Exact Bounded Least Squares.
    k_sat = (1 if B0_hz > 0.0 else 0) + (1 if (B1_hz_s > 0.0 and n_pts >= 2) else 0)
    sat_models: list[dict[str, Any]] = []
    eligible_sats: list[dict[str, Any]] = []

    for p in candidate_passes:
        pass_id = str(p.get("pass_id") or f"{p.get('norad_id', 'sat')}-{p.get('aos_utc', '')}")
        sat_name = str(p.get("satellite") or "unknown")
        norad_id = p.get("norad_id")
        pass_freq_mhz = float(p.get("freq_mhz") or p.get("nominal_freq_mhz") or 0.0)
        f0_hz = pass_freq_mhz * 1_000_000.0
        tle_stale_info = p.get("tle_staleness") if isinstance(p.get("tle_staleness"), dict) else None
        tle_status = str(
            p.get("tle_staleness_status")
            or (tle_stale_info.get("status") if tle_stale_info else "unknown")
        )

        reasons: list[str] = []
        if pass_freq_mhz <= 0.0 or abs(f_mean_mhz - pass_freq_mhz) > band_tolerance_mhz:
            reasons.append("carrier_band_mismatch")

        if reject_stale_tle and tle_status == "stale":
            reasons.append("stale_tle_rejected")

        # Interpolate exact predicted Doppler D_s(t_i) across all track epochs,
        # propagating per-burst UTC clock uncertainty |dD_s/dt| * sigma_t in quadrature.
        pred_dops: list[float] = []
        pred_rates: list[float] = []
        els: list[float] = []
        visible_pts = 0
        for pt in pts:
            interp = sky._interpolate_pass_at_time(p, pt.t_utc)
            if interp is not None and float(interp["el_deg"]) > min_elevation_deg:
                visible_pts += 1
                pred_dops.append(float(interp["doppler_hz"]))
                pred_rates.append(float(interp["doppler_rate_hz_s"]))
                els.append(float(interp["el_deg"]))

        if visible_pts < n_pts:
            reasons.append("outside_pass_window_or_below_horizon")

        if reasons:
            sat_models.append({
                "pass_id": pass_id,
                "satellite": sat_name,
                "norad_id": norad_id,
                "pass_freq_mhz": round(pass_freq_mhz, 6),
                "tle_staleness_status": tle_status,
                "visible_points": visible_pts,
                "total_points": n_pts,
                "eligible": False,
                "reasons": reasons,
            })
            continue

        # Estimate pass-track piecewise-linear interpolation bound from discrete track curvature.
        trk_pts = p.get("track") if isinstance(p.get("track"), list) else []
        interp_sigma_hz = 0.0
        if len(trk_pts) >= 3:
            curv_errs = [
                abs(
                    float(trk_pts[j + 1]["doppler_hz"])
                    - 2.0 * float(trk_pts[j]["doppler_hz"])
                    + float(trk_pts[j - 1]["doppler_hz"])
                ) / 8.0
                for j in range(1, len(trk_pts) - 1)
            ]
            if curv_errs:
                interp_sigma_hz = min(250.0, sdr._median(curv_errs))

        eff_sigmas = [
            math.sqrt(
                s_f * s_f
                + (abs(d_rate) * max(0.0, pt.t_uncertainty_s)) ** 2
                + interp_sigma_hz * interp_sigma_hz
            )
            for s_f, d_rate, pt in zip(sigmas, pred_rates, pts)
        ]

        raw_res = [f_i - f0_hz - d_i for f_i, d_i in zip(fs, pred_dops)]
        fit = solve_bounded_linear_wls(
            taus,
            raw_res,
            eff_sigmas,
            b0_bound=B0_hz,
            b1_bound=B1_hz_s if n_pts >= 2 else 0.0,
        )
        chi2_s = float(fit["chi2"])
        dof = max(1, n_pts - k_sat)
        red_chi2 = chi2_s / dof
        bic_s = chi2_s + k_sat * ln_n

        sat_entry = {
            "pass_id": pass_id,
            "satellite": sat_name,
            "norad_id": norad_id,
            "pass_freq_mhz": round(pass_freq_mhz, 6),
            "tle_staleness_status": tle_status,
            "visible_points": visible_pts,
            "total_points": n_pts,
            "min_el_deg": round(min(els), 2),
            "max_el_deg": round(max(els), 2),
            "doppler_pred_start_hz": round(pred_dops[0], 2),
            "doppler_pred_end_hz": round(pred_dops[-1], 2),
            "k": k_sat,
            "b0_hz": round(float(fit["b0_hz"]), 3),
            "b1_hz_s": round(float(fit["b1_hz_s"]), 4),
            "hit_b0_bound": bool(fit["hit_b0_bound"]),
            "hit_b1_bound": bool(fit["hit_b1_bound"]),
            "chi2": round(chi2_s, 4),
            "reduced_chi2": round(red_chi2, 4),
            "bic": round(bic_s, 4),
            "residual_rms_hz": round(float(fit["residual_rms_hz"]), 3),
            "delta_bic_vs_best_null": round(best_null_bic - bic_s, 4),
            "eligible": True,
            "reasons": [],
        }
        sat_models.append(sat_entry)
        eligible_sats.append(sat_entry)

    # 3. Decision Gates.
    base_report = {
        "schema": "fg-sat-attribution-chi2-v1",
        "track_id": track_id,
        "point_count": n_pts,
        "duration_s": round(span_s, 3),
        "mean_freq_mhz": round(f_mean_mhz, 6),
        "rx_cal_bounds": cal_meta,
        "background_check": bg_check,
        "null_models": null_models,
        "best_null_model": best_null_name,
        "best_null_bic": round(best_null_bic, 4),
        "satellite_models": sat_models,
    }

    if not eligible_sats:
        unique_reasons: list[str] = []
        for sm in sat_models:
            for r in sm.get("reasons", ()):
                if r not in unique_reasons:
                    unique_reasons.append(r)
        if not unique_reasons:
            unique_reasons = ["no_candidate_passes"]
        verdict = (
            "rejected_stale_tle"
            if unique_reasons == ["stale_tle_rejected"]
            else "rejected_no_eligible_satellite_pass"
        )
        return {
            **base_report,
            "attributed": False,
            "confirmed": False,
            "attribution_status": "rejected",
            "verdict": verdict,
            "matched_pass": None,
            "candidate_pass": None,
            "delta_bic_vs_null": None,
            "delta_bic_vs_runner_up": None,
            "rejection_reasons": unique_reasons,
            "explanation": (
                f"Fail-closed rejection ({verdict}): no candidate pass satisfied visibility, "
                f"band match, and TLE freshness ({', '.join(unique_reasons)})."
            ),
        }

    eligible_sats.sort(key=lambda item: (item["bic"], item["chi2"]))
    best_sat = eligible_sats[0]
    distinct_runners = [s for s in eligible_sats[1:] if s["norad_id"] != best_sat["norad_id"]]
    runner_up = distinct_runners[0] if distinct_runners else None
    delta_bic_null = best_null_bic - best_sat["bic"]
    delta_bic_runner = (runner_up["bic"] - best_sat["bic"]) if runner_up is not None else None

    # Gate A: Single-epoch or 2-point track cannot confirm curvature against linear_drift.
    if n_pts < 3:
        cand_ok = best_sat["reduced_chi2"] <= max_reduced_chi2
        return {
            **base_report,
            "attributed": False,
            "confirmed": False,
            "attribution_status": "candidate_only" if cand_ok else "rejected",
            "verdict": "candidate_only_insufficient_epochs" if cand_ok else "rejected_poor_fit_or_bound_violation",
            "matched_pass": None,
            "candidate_pass": best_sat if cand_ok else None,
            "delta_bic_vs_null": round(delta_bic_null, 4),
            "delta_bic_vs_runner_up": round(delta_bic_runner, 4) if delta_bic_runner is not None else None,
            "rejection_reasons": ["insufficient_epochs_for_confirmed_attribution"],
            "explanation": (
                f"Downgraded to candidate_only: track has {n_pts} epoch(s) (< 3 required for "
                "multi-model chi^2/BIC confirmation against linear_drift and stationary nulls)."
            ),
        }

    # Gate B: Goodness-of-fit / calibration-bound saturation check.
    if best_sat["reduced_chi2"] > max_reduced_chi2:
        # Also report if a null model explains the data cleanly.
        if best_null_bic < best_sat["bic"]:
            verdict = f"rejected_{best_null_name}"
        else:
            verdict = "rejected_poor_fit_or_bound_violation"
        reasons = ["reduced_chi2_exceeds_limit"]
        if best_sat["hit_b0_bound"]:
            reasons.append("hit_b0_calibration_bound")
        if best_sat["hit_b1_bound"]:
            reasons.append("hit_b1_calibration_bound")
        return {
            **base_report,
            "attributed": False,
            "confirmed": False,
            "attribution_status": "rejected",
            "verdict": verdict,
            "matched_pass": None,
            "candidate_pass": None,
            "delta_bic_vs_null": round(delta_bic_null, 4),
            "delta_bic_vs_runner_up": round(delta_bic_runner, 4) if delta_bic_runner is not None else None,
            "rejection_reasons": reasons,
            "explanation": (
                f"Fail-closed rejection ({verdict}): bounded calibration fit for {best_sat['satellite']} "
                f"yielded reduced chi^2={best_sat['reduced_chi2']:.2f} > {max_reduced_chi2:.2f} "
                f"(b0={best_sat['b0_hz']:+.1f} Hz, b1={best_sat['b1_hz_s']:+.3f} Hz/s, "
                f"hit_bounds=({best_sat['hit_b0_bound']}, {best_sat['hit_b1_bound']}))."
            ),
        }

    # Gate C: Null-model comparison (internal_spur, stationary_terrestrial, linear_drift).
    if delta_bic_null < 0.0:
        verdict = f"rejected_{best_null_name}"
        return {
            **base_report,
            "attributed": False,
            "confirmed": False,
            "attribution_status": "rejected",
            "verdict": verdict,
            "matched_pass": None,
            "candidate_pass": None,
            "delta_bic_vs_null": round(delta_bic_null, 4),
            "delta_bic_vs_runner_up": round(delta_bic_runner, 4) if delta_bic_runner is not None else None,
            "rejection_reasons": [f"null_model_{best_null_name}_preferred"],
            "explanation": (
                f"Fail-closed rejection ({verdict}): null model '{best_null_name}' "
                f"(BIC={best_null_bic:.2f}) beats best satellite {best_sat['satellite']} "
                f"(BIC={best_sat['bic']:.2f}, delta_BIC={delta_bic_null:+.2f})."
            ),
        }

    if delta_bic_null < min_delta_bic_vs_null:
        return {
            **base_report,
            "attributed": False,
            "confirmed": False,
            "attribution_status": "candidate_only",
            "verdict": "candidate_only_insufficient_null_margin",
            "matched_pass": None,
            "candidate_pass": best_sat,
            "delta_bic_vs_null": round(delta_bic_null, 4),
            "delta_bic_vs_runner_up": round(delta_bic_runner, 4) if delta_bic_runner is not None else None,
            "rejection_reasons": ["insufficient_bic_margin_over_null"],
            "explanation": (
                f"Downgraded to candidate_only: {best_sat['satellite']} beats '{best_null_name}' by "
                f"delta_BIC={delta_bic_null:.2f} < required {min_delta_bic_vs_null:.1f}."
            ),
        }

    # Gate D: Multi-candidate exclusion margin across distinct NORAD IDs.
    if runner_up is not None and delta_bic_runner is not None and delta_bic_runner < min_delta_bic_runner_up:
        return {
            **base_report,
            "attributed": False,
            "confirmed": False,
            "attribution_status": "rejected",
            "verdict": "rejected_ambiguous_multiple_candidates",
            "matched_pass": None,
            "candidate_pass": best_sat,
            "delta_bic_vs_null": round(delta_bic_null, 4),
            "delta_bic_vs_runner_up": round(delta_bic_runner, 4),
            "rejection_reasons": ["ambiguous_multiple_candidates"],
            "explanation": (
                f"Fail-closed rejection: competing satellites {best_sat['satellite']} "
                f"(BIC={best_sat['bic']:.2f}) and {runner_up['satellite']} "
                f"(BIC={runner_up['bic']:.2f}) differ by only delta_BIC={delta_bic_runner:.2f} "
                f"< required exclusion margin {min_delta_bic_runner_up:.1f}."
            ),
        }

    # All gates passed: confirmed constrained multi-model satellite attribution!
    return {
        **base_report,
        "attributed": True,
        "confirmed": True,
        "attribution_status": "confirmed",
        "verdict": "confirmed_satellite_attribution",
        "matched_pass": best_sat,
        "candidate_pass": best_sat,
        "delta_bic_vs_null": round(delta_bic_null, 4),
        "delta_bic_vs_runner_up": round(delta_bic_runner, 4) if delta_bic_runner is not None else None,
        "rejection_reasons": [],
        "explanation": (
            f"Confirmed attribution to {best_sat['satellite']} (NORAD {best_sat['norad_id']}): "
            f"chi^2={best_sat['chi2']:.2f} (red={best_sat['reduced_chi2']:.2f}, RMS={best_sat['residual_rms_hz']:.1f} Hz), "
            f"b0={best_sat['b0_hz']:+.1f} Hz, b1={best_sat['b1_hz_s']:+.3f} Hz/s, "
            f"delta_BIC vs {best_null_name}={delta_bic_null:+.2f}"
            + (
                f", delta_BIC vs runner-up {runner_up['satellite']}={delta_bic_runner:+.2f}."
                if runner_up is not None and delta_bic_runner is not None
                else "."
            )
        ),
    }


# =====================================================================
# Deterministic Synthetic Multi-Burst Signal Generator (Testing / Mock)
# =====================================================================


def synthesize_doppler_burst_sequence(
    *,
    burst_times_utc: Sequence[dt.datetime],
    sample_rate_hz: float,
    center_freq_hz: float,
    samples_per_burst: int = 1024,
    signal_rest_freq_hz: float | None = None,
    doppler_fn: Callable[[dt.datetime], float] | None = None,
    signal_amplitude: float = 0.0,
    noise_sigma: float = 10.0,
    rx_offset_b0_hz: float = 0.0,
    rx_drift_b1_hz_s: float = 0.0,
    stationary_tones: Sequence[tuple[float, float]] = (),
    quantize_iq8: bool = True,
    seed: int = 2026,
) -> list[sdr.BurstRecord]:
    """Synthesize deterministic discontinuous IQ8 bursts with Doppler signal, spurs & AWGN."""
    rng = random.Random(seed)
    t0_s = burst_times_utc[0].timestamp() if burst_times_utc else 0.0
    bursts: list[sdr.BurstRecord] = []
    cap_us = max(1, int(round((samples_per_burst * 1_000_000.0) / sample_rate_hz)))

    for idx, t_utc in enumerate(burst_times_utc):
        tau_s = t_utc.timestamp() - t0_s
        ts_us = int(round(tau_s * 1_000_000.0)) + cap_us
        gap_us = 0 if idx == 0 else max(
            0,
            int(round((t_utc.timestamp() - burst_times_utc[idx - 1].timestamp()) * 1_000_000.0)) - cap_us,
        )

        # Build tones active in this burst (random per-burst initial phase => strictly non-coherent!).
        tones: list[tuple[float, float, float]] = []  # (bb_freq_hz, amp, phase0)
        if signal_rest_freq_hz is not None and signal_amplitude > 0.0:
            d_hz = float(doppler_fn(t_utc)) if doppler_fn is not None else 0.0
            f_rf = signal_rest_freq_hz + d_hz + rx_offset_b0_hz + rx_drift_b1_hz_s * tau_s
            tones.append((f_rf - center_freq_hz, float(signal_amplitude), rng.uniform(0.0, 2.0 * math.pi)))
        for f_abs, amp in stationary_tones:
            tones.append((float(f_abs) - center_freq_hz, float(amp), rng.uniform(0.0, 2.0 * math.pi)))

        if HAS_NUMPY:
            np_rng = _np.random.default_rng(seed + idx * 7919)
            n_arr = _np.arange(samples_per_burst, dtype=_np.float64)
            z = (
                np_rng.normal(0.0, noise_sigma / math.sqrt(2.0), samples_per_burst)
                + 1j * np_rng.normal(0.0, noise_sigma / math.sqrt(2.0), samples_per_burst)
            )
            for f_bb, amp, ph0 in tones:
                z = z + amp * _np.exp(1j * (2.0 * math.pi * (f_bb / sample_rate_hz) * n_arr + ph0))
            iq_list = z.tolist()
        else:
            inv_s2 = 1.0 / math.sqrt(2.0)
            iq_list = []
            for k in range(samples_per_burst):
                val = complex(rng.gauss(0.0, noise_sigma * inv_s2), rng.gauss(0.0, noise_sigma * inv_s2))
                for f_bb, amp, ph0 in tones:
                    val += amp * cmath.exp(1j * (2.0 * math.pi * (f_bb / sample_rate_hz) * k + ph0))
                iq_list.append(val)

        if quantize_iq8:
            raw_bytes = sdr.iq8_pack(iq_list, negate_q=True, scale=1.0)
            iq_final = sdr.iq8_unpack(raw_bytes, negate_q=True)
            crc = sdr.iq8_crc32_hex(raw_bytes)
        else:
            iq_final = iq_list
            crc = "00000000"

        bursts.append(
            sdr.BurstRecord(
                burst_idx=idx,
                seq=idx,
                ts_us=ts_us,
                capture_us=cap_us,
                gap_us=gap_us,
                samples=samples_per_burst,
                crc32=crc,
                iq=iq_final,
                freq_mhz=center_freq_hz / 1e6,
                rate_msps=sample_rate_hz / 1e6,
            )
        )
    return bursts


# =====================================================================
# D05: Offline Weak-Signal Injection Benchmark on Real Background Noise
# =====================================================================


def _inject_tone_into_burst(
    iq: Sequence[complex],
    sample_rate_hz: float,
    bb_freq_hz: float,
    amplitude: float,
    phase0_rad: float,
) -> list[complex]:
    """Add a complex tone directly onto real background IQ samples (preserving real noise/spurs/DC)."""
    if amplitude <= 0.0:
        return list(iq)
    n = len(iq)
    w = 2.0 * math.pi * (float(bb_freq_hz) / float(sample_rate_hz))
    if HAS_NUMPY:
        arr = _np.asarray(iq, dtype=_np.complex128)
        idx = _np.arange(n, dtype=_np.float64)
        out = arr + float(amplitude) * _np.exp(1j * (w * idx + float(phase0_rad)))
        return out.tolist()
    return [iq[k] + amplitude * cmath.exp(1j * (w * k + phase0_rad)) for k in range(n)]


def run_real_background_injection_benchmark(
    background_bursts: Sequence[sdr.BurstRecord],
    sample_rate_hz: float,
    center_freq_hz: float,
    *,
    snr_db_grid: Sequence[float] = (-15.0, -12.0, -9.0, -6.0, -3.0, 0.0, 3.0, 6.0),
    burst_counts: Sequence[int] = (5, 10, 25, 50, 100),
    clock_uncertainties_s: Sequence[float] = (0.005, 0.05, 0.5),
    trials_per_cell: int = 3,
    fft_size: int = 1024,
    z_threshold: float = 6.0,
    seed: int = 2027,
) -> dict[str, Any]:
    """Inject known synthetic satellite Doppler tones into real S3 background bursts (D05).

    Measures empirical detection probability P_d(SNR, N), minimum N for z >= threshold,
    clock-uncertainty sensitivity, multi-satellite separation (delta BIC), and
    negative-control false-attribution rate against real noise, DC offset, IQ image,
    and 40 MHz internal spurs.
    """
    if not background_bursts:
        raise ValueError("background_bursts must be non-empty")
    if sample_rate_hz <= 0.0:
        raise ValueError("sample_rate_hz must be positive")

    rng = random.Random(seed)
    n_avail = len(background_bursts)
    eff_fft = max(64, min(int(fft_size), sdr._prev_pow2(len(background_bursts[0].iq))))
    bin_hz = float(sample_rate_hz) / float(eff_fft)

    # Estimate robust real background time-domain noise std per sample (DC-removed, outlier-resistant).
    bg_stds: list[float] = []
    for b in background_bursts[: min(20, n_avail)]:
        iq_b = b.iq
        if len(iq_b) < eff_fft:
            continue
        mi = sum(v.real for v in iq_b) / len(iq_b)
        mq = sum(v.imag for v in iq_b) / len(iq_b)
        re_abs = sorted(abs(v.real - mi) for v in iq_b)
        im_abs = sorted(abs(v.imag - mq) for v in iq_b)
        sig_re = re_abs[len(re_abs) // 2] / 0.6745
        sig_im = im_abs[len(im_abs) // 2] / 0.6745
        bg_stds.append(math.hypot(sig_re, sig_im))
    bg_noise_rms = (
        sorted(bg_stds)[len(bg_stds) // 2]
        if bg_stds
        else 10.0
    )
    bg_noise_rms = max(bg_noise_rms, 0.5)

    # Build a fresh synthetic LEO S-band pass centered on center_freq_hz for clean Doppler trajectory.
    val_cat = sky.get_sgp4_validation_catalog()
    sat_ref = val_cat[3]
    pred = sky.predict_passes(
        [sat_ref],
        start_utc=sat_ref.epoch_utc + dt.timedelta(hours=3.0),
        hours=24.0,
        min_elevation_deg=25.0,
        freq_mhz_override=center_freq_hz / 1e6,
        propagator="sgp4",
    )
    pass_target = next((p for p in pred["passes"] if p["duration_s"] >= 300.0), pred["passes"][0])
    aos_dt = sky._parse_utc_timestamp(pass_target["aos_utc"])
    los_dt = sky._parse_utc_timestamp(pass_target["los_utc"])
    pass_dur_s = (los_dt - aos_dt).total_seconds()
    dop_span_hz = float(pass_target["doppler_span_hz"])

    def _dop_fn(t_u: dt.datetime) -> float:
        it = sky._interpolate_pass_at_time(pass_target, t_u)
        return float(it["doppler_hz"]) if it is not None else 0.0

    # Offset the injected rest frequency away from DC and exact 40 MHz harmonics.
    rest_offset_hz = max(4.0 * bin_hz, min(0.18 * sample_rate_hz, 300_000.0))
    if abs(((center_freq_hz + rest_offset_hz) % 40_000_000.0)) < 50_000.0:
        rest_offset_hz += 180_000.0
    target_rest_hz = center_freq_hz + rest_offset_hz
    search_half = max(3.0 * bin_hz, 60_000.0)
    search_band = (target_rest_hz - search_half, target_rest_hz + search_half)

    def _make_seq(
        n_count: int,
        amp: float,
        *,
        mode: str = "satellite",
        t_jitter_s: float = 0.0,
        trial_seed: int = 0,
        cadence_mode: str = "segmented",
    ) -> tuple[list[sdr.BurstRecord], list[dt.datetime]]:
        tr_rng = random.Random(trial_seed)
        bursts_out: list[sdr.BurstRecord] = []
        times_out: list[dt.datetime] = []
        for k in range(n_count):
            src_b = background_bursts[k % n_avail]
            if cadence_mode == "continuous_91ms":
                t_u = aos_dt + dt.timedelta(seconds=0.40 * pass_dur_s + k * 0.091)
            else:
                frac = 0.12 + 0.76 * (k / max(1, n_count - 1))
                t_u = aos_dt + dt.timedelta(seconds=pass_dur_s * frac)
            t_meas = t_u + dt.timedelta(seconds=tr_rng.gauss(0.0, t_jitter_s)) if t_jitter_s > 0.0 else t_u
            if mode == "satellite":
                bb_hz = rest_offset_hz + _dop_fn(t_u)
            elif mode == "stationary":
                bb_hz = rest_offset_hz
            elif mode == "drifting_spur":
                dt_s = (t_u - aos_dt).total_seconds()
                bb_hz = rest_offset_hz + 18.0 * dt_s
            else:
                bb_hz = 0.0
            iq_use = src_b.iq[:eff_fft] if len(src_b.iq) >= eff_fft else src_b.iq
            if amp > 0.0 and mode != "background_only":
                iq_inj = _inject_tone_into_burst(iq_use, sample_rate_hz, bb_hz, amp, tr_rng.uniform(0.0, 2.0 * math.pi))
            else:
                iq_inj = list(iq_use)
            bursts_out.append(
                sdr.BurstRecord(
                    burst_idx=k,
                    seq=src_b.seq,
                    ts_us=src_b.ts_us,
                    capture_us=int(round(1e6 * len(iq_inj) / sample_rate_hz)),
                    gap_us=src_b.gap_us,
                    samples=len(iq_inj),
                    crc32=src_b.crc32,
                    iq=iq_inj,
                    freq_mhz=center_freq_hz / 1e6,
                    rate_msps=sample_rate_hz / 1e6,
                )
            )
            times_out.append(t_meas)
        return bursts_out, times_out

    # 1. P_d(SNR, N) sweep over real background bursts.
    # Define per-burst time-domain SNR directly relative to bg_noise_rms.
    detection_grid: list[dict[str, Any]] = []
    min_n_by_snr: dict[str, int | None] = {}
    for snr_db in snr_db_grid:
        amp = bg_noise_rms * (10.0 ** (float(snr_db) / 20.0))
        min_n_hit: int | None = None
        for n_b in burst_counts:
            hits = 0
            z_vals: list[float] = []
            for ti in range(max(1, int(trials_per_cell))):
                b_seq, t_seq = _make_seq(int(n_b), amp, mode="satellite", trial_seed=seed + int(snr_db * 100) + int(n_b) * 13 + ti)
                integ = integrate_along_doppler_curve(
                    b_seq,
                    sample_rate_hz=sample_rate_hz,
                    center_freq_hz=center_freq_hz,
                    doppler_curve=pass_target,
                    burst_times_utc=t_seq,
                    fft_size=eff_fft,
                    search_band_hz=search_band,
                    z_threshold=z_threshold,
                )
                z_vals.append(float(integ["aligned_z_score"]))
                if integ["detected"]:
                    hits += 1
            pd = hits / float(max(1, int(trials_per_cell)))
            if min_n_hit is None and pd >= 0.99:
                min_n_hit = int(n_b)
            detection_grid.append({
                "snr_db": float(snr_db),
                "burst_count": int(n_b),
                "pd": round(pd, 3),
                "median_aligned_z": round(sorted(z_vals)[len(z_vals) // 2], 3),
            })
        min_n_by_snr[f"{float(snr_db):.1f}dB"] = min_n_hit

    # 2. Clock/UTC uncertainty & cadence comparison at representative -9 dB, N=min(25, max(burst_counts)).
    n_mid = 25 if 25 in burst_counts else int(max(burst_counts))
    amp_mid = bg_noise_rms * (10.0 ** (-9.0 / 20.0))
    clk_results: list[dict[str, Any]] = []
    for sig_t in clock_uncertainties_s:
        b_seq, t_seq = _make_seq(n_mid, amp_mid, mode="satellite", t_jitter_s=float(sig_t), trial_seed=seed + 501)
        integ = integrate_along_doppler_curve(
            b_seq,
            sample_rate_hz=sample_rate_hz,
            center_freq_hz=center_freq_hz,
            doppler_curve=pass_target,
            burst_times_utc=t_seq,
            fft_size=eff_fft,
            search_band_hz=search_band,
            z_threshold=z_threshold,
        )
        clk_results.append({
            "sigma_t_s": float(sig_t),
            "aligned_z": round(float(integ["aligned_z_score"]), 3),
            "detected": bool(integ["detected"]),
        })

    # Continuous 91 ms burst cadence vs full-pass segmented cadence.
    b_cont, t_cont = _make_seq(n_mid, amp_mid, mode="satellite", cadence_mode="continuous_91ms", trial_seed=seed + 505)
    integ_cont = integrate_along_doppler_curve(
        b_cont,
        sample_rate_hz=sample_rate_hz,
        center_freq_hz=center_freq_hz,
        doppler_curve=pass_target,
        burst_times_utc=t_cont,
        fft_size=eff_fft,
        search_band_hz=search_band,
        z_threshold=z_threshold,
    )

    # 3. Multi-satellite discrimination (genuine target pass vs synthetic decoy pass offset in time).
    # Use rest frequency near nominal downlink (+900 Hz) so it tests bounded RX calibration honestly.
    attr_rest_hz = float(pass_target["freq_mhz"]) * 1e6 + 900.0
    decoy_pass = dict(pass_target)
    decoy_pass["pass_id"] = "decoy-pass-01"
    decoy_pass["satellite"] = "DECOY-SAT"
    decoy_pass["norad_id"] = 99991
    decoy_pass["track"] = [
        {
            **pt,
            "doppler_hz": float(pt.get("doppler_hz", 0.0)) * -0.85,
        }
        for pt in pass_target["track"]
    ]
    n_trk = 12
    trk_times = [aos_dt + dt.timedelta(seconds=pass_dur_s * (0.15 + 0.70 * k / (n_trk - 1))) for k in range(n_trk)]
    sat_meas = [
        BurstFrequencyMeasurement(
            burst_idx=i,
            t_utc=t,
            t_epoch_s=t.timestamp(),
            f_obs_hz=attr_rest_hz + _dop_fn(t) + rng.gauss(0.0, 120.0),
            sigma_f_hz=150.0,
            snr_db=14.0,
            bw_hz=bin_hz,
            center_freq_hz=center_freq_hz,
        )
        for i, t in enumerate(trk_times)
    ]
    multi_sat_res = evaluate_satellite_attribution_models(
        FrequencyTrack("d05-multi-sat", tuple(sat_meas)),
        [pass_target, decoy_pass],
        rx_cal_bounds=(5_000.0, 2.0),
    )

    # 4. Negative controls on REAL background (un-injected bg, stationary tone, drifting spur).
    bg_only_b, bg_only_t = _make_seq(n_mid, 0.0, mode="background_only", trial_seed=seed + 701)
    bg_only_integ = integrate_along_doppler_curve(
        bg_only_b,
        sample_rate_hz=sample_rate_hz,
        center_freq_hz=center_freq_hz,
        doppler_curve=pass_target,
        burst_times_utc=bg_only_t,
        fft_size=eff_fft,
        search_band_hz=search_band,
        z_threshold=z_threshold,
    )
    stat_meas = [
        BurstFrequencyMeasurement(
            burst_idx=i,
            t_utc=t,
            t_epoch_s=t.timestamp(),
            f_obs_hz=target_rest_hz + rng.gauss(0.0, 100.0),
            sigma_f_hz=150.0,
            snr_db=14.0,
            bw_hz=bin_hz,
            center_freq_hz=center_freq_hz,
        )
        for i, t in enumerate(trk_times)
    ]
    stat_attr = evaluate_satellite_attribution_models(
        FrequencyTrack("d05-neg-stationary", tuple(stat_meas)),
        [pass_target],
        rx_cal_bounds=(5_000.0, 2.0),
    )
    spur_meas = [
        BurstFrequencyMeasurement(
            burst_idx=i,
            t_utc=t,
            t_epoch_s=t.timestamp(),
            f_obs_hz=target_rest_hz + 18.0 * (t - aos_dt).total_seconds() + rng.gauss(0.0, 100.0),
            sigma_f_hz=150.0,
            snr_db=14.0,
            bw_hz=bin_hz,
            center_freq_hz=center_freq_hz,
        )
        for i, t in enumerate(trk_times)
    ]
    spur_attr = evaluate_satellite_attribution_models(
        FrequencyTrack("d05-neg-drifting-spur", tuple(spur_meas)),
        [pass_target],
        rx_cal_bounds=(5_000.0, 2.0),
    )
    false_attrs = sum(
        1 for flag in (bg_only_integ["detected"], stat_attr["confirmed"], spur_attr["confirmed"]) if flag
    )

    return {
        "schema": "fg-d05-real-bg-injection-v1",
        "background_burst_count": n_avail,
        "sample_rate_hz": float(sample_rate_hz),
        "center_freq_hz": float(center_freq_hz),
        "fft_size": eff_fft,
        "bin_width_hz": round(bin_hz, 2),
        "doppler_span_hz": round(dop_span_hz, 2),
        "doppler_bins_spanned": round(dop_span_hz / max(bin_hz, 1e-6), 3),
        "estimated_bg_noise_rms_lsb": round(bg_noise_rms, 3),
        "z_threshold": float(z_threshold),
        "min_bursts_for_pd_100": min_n_by_snr,
        "detection_grid": detection_grid,
        "clock_uncertainty_sensitivity": clk_results,
        "cadence_comparison": {
            "continuous_91ms_aligned_z": round(float(integ_cont["aligned_z_score"]), 3),
            "continuous_91ms_detected": bool(integ_cont["detected"]),
            "note": "Continuous 91 ms dwells cover ~2.3 s (<1% of pass) so Doppler moves less than 1 FFT bin.",
        },
        "multi_satellite_discrimination": {
            "confirmed": bool(multi_sat_res["confirmed"]),
            "verdict": multi_sat_res["verdict"],
            "best_satellite": multi_sat_res.get("best_satellite"),
            "delta_bic_vs_null": multi_sat_res.get("delta_bic_vs_null"),
            "delta_bic_vs_runner_up": multi_sat_res.get("delta_bic_vs_runner_up"),
        },
        "negative_controls": {
            "background_only_detected": bool(bg_only_integ["detected"]),
            "background_only_z": round(float(bg_only_integ["aligned_z_score"]), 3),
            "stationary_tone_verdict": stat_attr["verdict"],
            "stationary_tone_confirmed": bool(stat_attr["confirmed"]),
            "drifting_spur_verdict": spur_attr["verdict"],
            "drifting_spur_confirmed": bool(spur_attr["confirmed"]),
            "false_attribution_count": false_attrs,
            "false_attribution_total": 3,
            "false_attribution_rate": round(false_attrs / 3.0, 4),
        },
        "method_caveat": (
            "Offline injection characterizes host DSP detection and attribution against real "
            "digital receiver background (noise, DC, IQ image, 40 MHz spurs); it does NOT "
            "measure analog RF front-end noise figure or antenna sensitivity."
        ),
    }


def run_selftest() -> dict[str, Any]:
    """Run deterministic offline self-test of SO-06 integration and SO-07 chi^2 attribution."""
    # 1. Generate a fresh S-band LEO pass over Marseille.
    val_cat = sky.get_sgp4_validation_catalog()
    sat = val_cat[3]  # 540 km LEO @ 1997 MHz
    t0 = sat.epoch_utc + dt.timedelta(hours=4.0)
    pred = sky.predict_passes([sat], start_utc=t0, hours=24.0, min_elevation_deg=20.0, propagator="sgp4")
    p0 = [p for p in pred["passes"] if p["duration_s"] > 300.0][0]
    aos = sky._parse_utc_timestamp(p0["aos_utc"])
    los = sky._parse_utc_timestamp(p0["los_utc"])
    dur = (los - aos).total_seconds()
    times = [aos + dt.timedelta(seconds=dur * (0.15 + 0.70 * k / 31.0)) for k in range(32)]

    def _dop(t: dt.datetime) -> float:
        it = sky._interpolate_pass_at_time(p0, t)
        assert it is not None
        return float(it["doppler_hz"])

    # 2. Weak-signal Doppler-aligned non-coherent integration test (N=32 bursts).
    fc = p0["freq_mhz"] * 1e6
    fs = 256_000.0
    weak_bursts = synthesize_doppler_burst_sequence(
        burst_times_utc=times,
        sample_rate_hz=fs,
        center_freq_hz=fc,
        samples_per_burst=1024,
        signal_rest_freq_hz=fc + 25_000.0,
        doppler_fn=_dop,
        signal_amplitude=0.85,
        noise_sigma=14.0,
        quantize_iq8=True,
        seed=404,
    )
    integ = integrate_along_doppler_curve(
        weak_bursts,
        sample_rate_hz=fs,
        center_freq_hz=fc,
        doppler_curve=p0,
        burst_times_utc=times,
        fft_size=1024,
        z_threshold=6.0,
    )

    # 3. Constrained multi-model chi^2 attribution test (genuine sat vs stationary null).
    meas_sat = [
        BurstFrequencyMeasurement(
            burst_idx=i,
            t_utc=t,
            t_epoch_s=t.timestamp(),
            f_obs_hz=fc + _dop(t) + 450.0,
            sigma_f_hz=120.0,
            snr_db=14.0,
            bw_hz=500.0,
            center_freq_hz=fc,
        )
        for i, t in enumerate(times[:12])
    ]
    attr_sat = evaluate_satellite_attribution_models(
        FrequencyTrack("sat-selftest", tuple(meas_sat)),
        [p0],
        rx_cal_bounds=(3_000.0, 2.0),
    )

    meas_terr = [
        BurstFrequencyMeasurement(
            burst_idx=i,
            t_utc=t,
            t_epoch_s=t.timestamp(),
            f_obs_hz=fc + 1200.0,
            sigma_f_hz=120.0,
            snr_db=14.0,
            bw_hz=500.0,
            center_freq_hz=fc,
        )
        for i, t in enumerate(times[:12])
    ]
    attr_terr = evaluate_satellite_attribution_models(
        FrequencyTrack("terr-selftest", tuple(meas_terr)),
        [p0],
        rx_cal_bounds=(3_000.0, 2.0),
    )

    passed = (
        bool(integ["detected"])
        and integ["aligned_z_score"] > integ["unaligned_z_score"] * 2.0
        and integ["noise_std_reduction_ratio"] > 3.5
        and attr_sat["confirmed"] is True
        and attr_terr["confirmed"] is False
        and attr_terr["verdict"] == "rejected_stationary_terrestrial"
    )
    return {
        "schema": "fg-sat-signal-tracking-selftest-v1",
        "integration_detected": integ["detected"],
        "aligned_z_score": integ["aligned_z_score"],
        "unaligned_z_score": integ["unaligned_z_score"],
        "noise_std_reduction_ratio": integ["noise_std_reduction_ratio"],
        "theoretical_sqrt_n_gain": integ["theoretical_sqrt_n_gain"],
        "attr_sat_verdict": attr_sat["verdict"],
        "attr_sat_delta_bic_null": attr_sat["delta_bic_vs_null"],
        "attr_terr_verdict": attr_terr["verdict"],
        "passed": passed,
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true", help="Run SO-06 / SO-07 offline self-test")
    _ = ap.parse_args(argv)
    res = run_selftest()
    print(json.dumps(res, indent=2))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
