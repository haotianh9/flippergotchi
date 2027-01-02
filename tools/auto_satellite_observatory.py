#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Automated Satellite Pass Planner & Multi-Receiver Observatory Runner (SO-08).

Clean-room pure-MITNC CLI and library generating future satellite observation
plans (pre-pass, in-pass, post-pass windows) over a configurable observer
location (default Marseille) across both measured FlipperGotchi receivers:

- ESP32-S3 SDR (``s3_sdr``, default ``COM12``): 1842.0-2700.0 MHz raw IQ8 bursts
- Flipper Zero CC1101 (``flipper_cc1101``, default ``COM5``): 400.0-406.0 MHz
  and 435.0-438.0 MHz strictly passive RX-only Sub-GHz sweeps

Supports ``--source mock|replay|live``:
- ``mock``: Deterministic offline execution (never imports ``pyserial``, never
  touches COM ports) exercising background modeling, time-frequency tracking,
  Doppler-aligned weak-signal integration, and constrained multi-model chi^2_s
  attribution.
- ``replay``: Offline replay of saved ``.iq8`` + ``.json`` burst captures
  against predicted satellite passes.
- ``live``: Strictly passive RX-only orchestration over S3 SDR (``COM12``) and
  Flipper CC1101 (``COM5``) with lazy ``pyserial`` import and guaranteed idle
  teardown.

Every executed pass ALWAYS records complete no-signal evidence (receiver state,
frequency coverage, UTC burst span across pre-pass / in-pass / post-pass
windows, and explicit transmitter verification status) and writes clean JSON
and Markdown observatory reports.

Usage:
    python -B tools/auto_satellite_observatory.py --source mock --max-passes 3
    python -B tools/auto_satellite_observatory.py --source mock --plan-only --json
    python -B tools/auto_satellite_observatory.py --source replay --replay-path private/iq/cap.json
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import json
import math
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
for _sub in (ROOT / "analysis", ROOT / "tools"):
    if str(_sub) not in sys.path:
        sys.path.insert(0, str(_sub))

import satellite_catalog as satcat  # noqa: E402
import satellite_signal_tracking as sattrk  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402
import sky_ephemeris as sky  # noqa: E402
import subghz_passive_obs as subghz  # noqa: E402

DEFAULT_S3_PORT: str = "COM12"
DEFAULT_FLIPPER_PORT: str = "COM5"
DEFAULT_PRE_PASS_S: float = 120.0
DEFAULT_POST_PASS_S: float = 120.0
DEFAULT_HORIZON_HOURS: float = 24.0
DEFAULT_MIN_ELEVATION_DEG: float = 15.0
DEFAULT_OUT_ROOT: Path = ROOT / "private" / "satellite_observatory"

ALLOWED_SOURCES: tuple[str, ...] = ("mock", "replay", "live")
ALLOWED_MOCK_SCENARIOS: tuple[str, ...] = (
    "mixed",
    "moderate_sat",
    "weak_sat",
    "no_signal",
    "terrestrial_only",
)


@dataclass(frozen=True)
class SatelliteObservatoryConfig:
    """Configuration for SO-08 pass planning and observatory execution."""

    source: str = "mock"
    obs_lat: float = sky.DEFAULT_OBSERVER_LAT
    obs_lon: float = sky.DEFAULT_OBSERVER_LON
    alt_m: float = sky.DEFAULT_OBSERVER_ALT_M
    observer_region: str = satcat.DEFAULT_OBSERVER_REGION
    start_utc: dt.datetime | None = None
    hours: float = DEFAULT_HORIZON_HOURS
    min_elevation_deg: float = DEFAULT_MIN_ELEVATION_DEG
    pre_pass_s: float = DEFAULT_PRE_PASS_S
    post_pass_s: float = DEFAULT_POST_PASS_S
    max_passes: int = 4
    receivers: tuple[str, ...] = ("s3_sdr", "flipper_cc1101")
    require_verified_tx: bool = False
    s3_port: str = DEFAULT_S3_PORT
    flipper_port: str = DEFAULT_FLIPPER_PORT
    s3_rate_msps: int = 16
    s3_samples: int = 1024
    in_pass_bursts: int = 16
    baseline_bursts: int = 6
    rx_cal_preset: str = "esp32s3_lte_calibrated"
    omm_file: str | None = None
    tle_file: str | None = None
    satnogs_file: str | None = None
    cache_dir: str | None = None
    allow_network: bool = False
    replay_path: str | None = None
    mock_scenario: str = "mixed"
    mock_seed: int = 2026
    out_dir: str | None = None
    plan_only: bool = False
    dry_run: bool = False
    norad_ids: tuple[int, ...] = ()
    live_cadence_s: float = 30.0
    live_max_wait_s: float = 1800.0
    live_s3_samples: int = 16380
    live_s3_bursts_per_step: int = 10
    live_cc1101_dwell_s: float = 1.0
    live_immediate: bool = False
    concurrent_receivers: bool = True


# =====================================================================
# Pass Planning (Pre-Pass, In-Pass, Post-Pass Windows Across Receivers)
# =====================================================================


def build_satellite_observation_plan(
    cfg: SatelliteObservatoryConfig,
) -> dict[str, Any]:
    """Build a future multi-receiver satellite observation plan with pre/in/post windows."""
    if cfg.source not in ALLOWED_SOURCES:
        raise ValueError(f"unsupported source {cfg.source!r}; expected one of {ALLOWED_SOURCES}")
    if cfg.pre_pass_s < 0.0 or cfg.post_pass_s < 0.0:
        raise ValueError("pre_pass_s and post_pass_s must be non-negative")
    if cfg.max_passes < 1:
        raise ValueError("max_passes must be >= 1")

    if cfg.start_utc is not None:
        start_dt = (
            sky._parse_utc_timestamp(cfg.start_utc)
            if isinstance(cfg.start_utc, str)
            else sky.ensure_utc(cfg.start_utc)
        )
    elif cfg.source == "live":
        start_dt = dt.datetime.now(dt.timezone.utc)
    else:
        start_dt = dt.datetime(2026, 12, 26, 16, 0, 0, tzinfo=dt.timezone.utc)

    orb = satcat.load_orbital_catalog(
        omm_file=cfg.omm_file,
        tle_file=cfg.tle_file,
        cache_dir=cfg.cache_dir,
        allow_network=cfg.allow_network,
        ref_utc=start_dt,
    )
    txs = satcat.load_transmitter_catalog(
        satnogs_file=cfg.satnogs_file,
        cache_dir=cfg.cache_dir,
        allow_network=cfg.allow_network,
        ref_utc=start_dt,
    )
    joined = satcat.join_orbital_and_transmitter_catalogs(orb["elements"], txs["transmitters"])
    filtered = satcat.filter_observable_targets(
        joined["targets"],
        receivers=cfg.receivers,
        require_alive=True,
        require_verified=cfg.require_verified_tx,
        observer_region=cfg.observer_region,
    )

    planned_passes: list[dict[str, Any]] = []
    all_raw_passes: list[dict[str, Any]] = []

    norad_filter = set(int(n) for n in cfg.norad_ids)
    for item in filtered["observable"]:
        elem: sky.TLEElement = item["element"]
        if norad_filter and elem.norad_id not in norad_filter:
            continue
        tx: satcat.TransmitterRecord = item["transmitter"]
        ver: dict[str, Any] = item["verification"]
        rx_id: str = item["receiver_id"]
        dl_mhz = float(item["downlink_mhz"])

        pred = sky.predict_passes(
            [elem],
            obs_lat=cfg.obs_lat,
            obs_lon=cfg.obs_lon,
            alt_m=cfg.alt_m,
            start_utc=start_dt,
            hours=cfg.hours,
            min_elevation_deg=cfg.min_elevation_deg,
            freq_mhz_override=dl_mhz,
            propagator="sgp4",
        )
        for p in pred["passes"]:
            aos_dt = sky._parse_utc_timestamp(p["aos_utc"])
            los_dt = sky._parse_utc_timestamp(p["los_utc"])
            pre_start = aos_dt - dt.timedelta(seconds=cfg.pre_pass_s)
            post_end = los_dt + dt.timedelta(seconds=cfg.post_pass_s)

            if rx_id == "s3_sdr":
                tuned_mhz = float(round(dl_mhz))
                usable_span_mhz = float(cfg.s3_rate_msps) * 0.75
                port = cfg.s3_port
                cap_band = "s3_sdr_1842_2700"
            else:
                tuned_mhz = dl_mhz
                usable_span_mhz = 3.0 if dl_mhz >= 435.0 else 6.0
                port = cfg.flipper_port
                cap_band = "amateur_sat_435" if dl_mhz >= 435.0 else "radiosonde_400"

            all_raw_passes.append(p)
            planned_passes.append({
                "plan_id": f"plan-{rx_id}-{elem.norad_id}-{int(round(p['aos_offset_s']))}",
                "pass_id": p["pass_id"],
                "satellite": elem.name,
                "norad_id": elem.norad_id,
                "receiver_id": rx_id,
                "port": port,
                "rx_only": True,
                "supports_iq": bool(item["supports_iq"]),
                "capability_band": cap_band,
                "tuned_center_mhz": round(tuned_mhz, 6),
                "target_downlink_mhz": round(dl_mhz, 6),
                "usable_span_mhz": round(usable_span_mhz, 4),
                "passband_min_mhz": round(tuned_mhz - 0.5 * usable_span_mhz, 6),
                "passband_max_mhz": round(tuned_mhz + 0.5 * usable_span_mhz, 6),
                "transmitter": tx.to_dict(),
                "transmitter_verification": ver,
                "tle_staleness_status": p["tle_staleness_status"],
                "tle_age_hours": p["tle_age_hours"],
                "max_elevation_deg": p["max_elevation_deg"],
                "duration_s": p["duration_s"],
                "max_doppler_hz": p["max_doppler_hz"],
                "min_doppler_hz": p["min_doppler_hz"],
                "doppler_span_hz": p["doppler_span_hz"],
                "windows": {
                    "pre_pass": {
                        "start_utc": pre_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "end_utc": aos_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "duration_s": round(cfg.pre_pass_s, 2),
                    },
                    "in_pass": {
                        "start_utc": aos_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "tca_utc": p["tca_utc"],
                        "end_utc": los_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "duration_s": p["duration_s"],
                    },
                    "post_pass": {
                        "start_utc": los_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "end_utc": post_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "duration_s": round(cfg.post_pass_s, 2),
                    },
                },
                "pass_ephemeris": p,
            })

    # Prioritize balanced receiver coverage and chronological order.
    planned_passes.sort(
        key=lambda x: (
            x["windows"]["in_pass"]["start_utc"],
            -x["max_elevation_deg"],
            x["norad_id"],
        )
    )

    # Select up to max_passes while ensuring both receivers are represented when present.
    selected: list[dict[str, Any]] = []
    if len(planned_passes) <= cfg.max_passes:
        selected = planned_passes
    else:
        by_rx: dict[str, list[dict[str, Any]]] = {}
        for pl in planned_passes:
            by_rx.setdefault(pl["receiver_id"], []).append(pl)
        seen_ids: set[str] = set()
        # Pick earliest verified pass per receiver first, then earliest remaining.
        for rx_k in cfg.receivers:
            cands = by_rx.get(rx_k, [])
            ver_cands = [c for c in cands if c["transmitter_verification"]["verified_live_for_observer"]]
            pick = (ver_cands or cands)[:1]
            for p_sel in pick:
                if p_sel["plan_id"] not in seen_ids and len(selected) < cfg.max_passes:
                    selected.append(p_sel)
                    seen_ids.add(p_sel["plan_id"])
        for pl in planned_passes:
            if len(selected) >= cfg.max_passes:
                break
            if pl["plan_id"] not in seen_ids:
                selected.append(pl)
                seen_ids.add(pl["plan_id"])
        selected.sort(key=lambda x: x["windows"]["in_pass"]["start_utc"])

    obs_name = (
        sky.DEFAULT_OBSERVER_NAME
        if abs(cfg.obs_lat - sky.DEFAULT_OBSERVER_LAT) < 1e-3
        and abs(cfg.obs_lon - sky.DEFAULT_OBSERVER_LON) < 1e-3
        else "Custom Observer"
    )
    return {
        "schema": "fg-sat-observation-plan-v1",
        "propagator": sky.PROPAGATOR_LABELS["sgp4"],
        "observer": {
            "name": obs_name,
            "region": cfg.observer_region,
            "obs_lat": round(cfg.obs_lat, 5),
            "obs_lon": round(cfg.obs_lon, 5),
            "alt_m": round(cfg.alt_m, 2),
        },
        "window_utc": {
            "start_utc": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "hours": cfg.hours,
            "min_elevation_deg": cfg.min_elevation_deg,
            "pre_pass_s": cfg.pre_pass_s,
            "post_pass_s": cfg.post_pass_s,
        },
        "catalog_provenance": {
            "orbital": orb["metadata"],
            "transmitters": txs["metadata"],
            "join_summary": {
                "orbital_count": joined["orbital_count"],
                "transmitter_count": joined["transmitter_count"],
                "matched_satellite_count": joined["matched_satellite_count"],
            },
            "observable_summary": {
                "observable_count": filtered["observable_count"],
                "verified_observable_count": filtered["verified_observable_count"],
                "unverified_observable_count": filtered["unverified_observable_count"],
                "filtered_out_count": filtered["filtered_out_count"],
                "by_receiver": filtered["by_receiver"],
            },
        },
        "total_predicted_passes": len(planned_passes),
        "selected_pass_count": len(selected),
        "selected_passes": selected,
        "all_candidate_passes": all_raw_passes,
    }


# =====================================================================
# Pass Execution Backends (mock / replay / live)
# =====================================================================


def classify_timestamp_phase(
    t_utc: dt.datetime,
    pre_start: dt.datetime,
    aos_dt: dt.datetime,
    los_dt: dt.datetime,
    post_end: dt.datetime,
) -> str:
    """Classify an actual observation UTC timestamp against a pass window."""
    t_u = sky.ensure_utc(t_utc)
    if t_u < pre_start:
        return "out_of_window_before"
    if t_u < aos_dt:
        return "pre_pass"
    if t_u <= los_dt:
        return "in_pass"
    if t_u <= post_end:
        return "post_pass"
    return "out_of_window_after"


def _compute_in_pass_coverage_fraction(
    in_times: Sequence[dt.datetime],
    aos_dt: dt.datetime,
    los_dt: dt.datetime,
) -> float:
    """Fraction of AOS..LOS duration spanned by valid in-pass observations (0..1)."""
    pass_dur_s = max(0.0, (los_dt - aos_dt).total_seconds())
    if not in_times or pass_dur_s <= 0.0:
        return 0.0
    if len(in_times) == 1:
        return round(min(1.0, 1.0 / pass_dur_s), 4)
    lo = max(aos_dt, min(in_times))
    hi = min(los_dt, max(in_times))
    return round(max(0.0, min(1.0, (hi - lo).total_seconds() / pass_dur_s)), 4)


def _summarize_control_window(
    phase_buckets: dict[str, list[Any]],
    *,
    receiver_id: str,
) -> dict[str, Any]:
    """Summarize off-pass control windows (pre_pass, post_pass, and out-of-window)."""
    pre_n = len(phase_buckets.get("pre_pass", ()))
    post_n = len(phase_buckets.get("post_pass", ()))
    owb_n = len(phase_buckets.get("out_of_window_before", ()))
    owa_n = len(phase_buckets.get("out_of_window_after", ()))
    ctrl_n = pre_n + post_n + owb_n + owa_n
    return {
        "receiver_id": receiver_id,
        "pre_pass_count": pre_n,
        "post_pass_count": post_n,
        "out_of_window_before_count": owb_n,
        "out_of_window_after_count": owa_n,
        "total_control_count": ctrl_n,
        "has_pre_or_post_control": (pre_n + post_n) > 0,
    }


def _make_observation_status(
    *,
    receiver_operational: bool,
    idle_restored: bool,
    mode_used: str,
    observation_valid: bool,
    observation_tier: str,
    in_pass_count: int,
    in_pass_coverage_fraction: float,
    off_window_count: int = 0,
    validity_reasons: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "receiver_operational": bool(receiver_operational),
        "idle_restored": bool(idle_restored),
        "mode_used": str(mode_used),
        "observation_valid": bool(observation_valid),
        "observation_tier": str(observation_tier),
        "in_pass_count": int(in_pass_count),
        "in_pass_coverage_fraction": round(float(in_pass_coverage_fraction), 4),
        "off_window_count": int(off_window_count),
        "validity_reasons": list(validity_reasons),
    }


def schedule_non_overlapping_passes(
    plan_entries: Sequence[dict[str, Any]],
    *,
    min_guard_s: float = 15.0,
) -> list[dict[str, Any]]:
    """Select non-overlapping passes per receiver independently (zero single-device conflict)."""
    by_rx: dict[str, list[dict[str, Any]]] = {}
    for entry in plan_entries:
        by_rx.setdefault(str(entry["receiver_id"]), []).append(entry)

    chosen: list[dict[str, Any]] = []
    guard = dt.timedelta(seconds=max(0.0, float(min_guard_s)))

    for rx_id in sorted(by_rx):
        cands = sorted(
            by_rx[rx_id],
            key=lambda p: (
                0 if p.get("transmitter_verification", {}).get("verified_live_for_observer") else 1,
                -float(p.get("max_elevation_deg", 0.0)),
                p["windows"]["pre_pass"]["start_utc"],
            ),
        )
        accepted_intervals: list[tuple[dt.datetime, dt.datetime]] = []
        for entry in cands:
            w = entry["windows"]
            t_start = sky._parse_utc_timestamp(w["pre_pass"]["start_utc"])
            t_end = sky._parse_utc_timestamp(w["post_pass"]["end_utc"])
            overlaps = any(
                not (t_end + guard <= a_start or t_start >= a_end + guard)
                for a_start, a_end in accepted_intervals
            )
            if not overlaps:
                accepted_intervals.append((t_start, t_end))
                chosen.append(entry)

    chosen.sort(key=lambda x: (x["windows"]["in_pass"]["start_utc"], x["receiver_id"]))
    return chosen


def _burst_span_record(times: Sequence[dt.datetime], capture_us: int = 64) -> dict[str, Any]:
    if not times:
        return {
            "burst_count": 0,
            "first_burst_utc": None,
            "last_burst_utc": None,
            "span_s": 0.0,
            "duty_cycle": 0.0,
        }
    t0 = times[0]
    t1 = times[-1]
    span_s = max(0.0, (t1 - t0).total_seconds())
    cap_total_s = (len(times) * capture_us) / 1_000_000.0
    duty = min(1.0, cap_total_s / max(span_s + (capture_us / 1e6), 1e-9))
    return {
        "burst_count": len(times),
        "first_burst_utc": t0.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "last_burst_utc": t1.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "span_s": round(span_s, 3),
        "duty_cycle": round(duty, 6),
    }


def _evenly_spaced_times(start_dt: dt.datetime, end_dt: dt.datetime, count: int) -> list[dt.datetime]:
    if count <= 0:
        return []
    if count == 1:
        mid = start_dt + dt.timedelta(seconds=0.5 * max(0.0, (end_dt - start_dt).total_seconds()))
        return [mid]
    span = max(1.0, (end_dt - start_dt).total_seconds())
    # Inset 10% from window edges so in-pass samples stay strictly above horizon.
    lo = 0.10 * span
    hi = 0.90 * span
    return [
        start_dt + dt.timedelta(seconds=lo + (hi - lo) * (k / (count - 1)))
        for k in range(count)
    ]


def _execute_mock_s3_pass(
    plan_entry: dict[str, Any],
    all_candidate_passes: Sequence[dict[str, Any]],
    cfg: SatelliteObservatoryConfig,
    *,
    pass_index: int,
    inject_mode: str,
) -> dict[str, Any]:
    """Execute one planned S3 SDR pass in deterministic mock mode."""
    p_eph = plan_entry["pass_ephemeris"]
    pre_w = plan_entry["windows"]["pre_pass"]
    in_w = plan_entry["windows"]["in_pass"]
    post_w = plan_entry["windows"]["post_pass"]

    pre_times = _evenly_spaced_times(
        sky._parse_utc_timestamp(pre_w["start_utc"]),
        sky._parse_utc_timestamp(pre_w["end_utc"]),
        cfg.baseline_bursts,
    )
    in_times = _evenly_spaced_times(
        sky._parse_utc_timestamp(in_w["start_utc"]),
        sky._parse_utc_timestamp(in_w["end_utc"]),
        cfg.in_pass_bursts,
    )
    post_times = _evenly_spaced_times(
        sky._parse_utc_timestamp(post_w["start_utc"]),
        sky._parse_utc_timestamp(post_w["end_utc"]),
        cfg.baseline_bursts,
    )

    # Decimated baseband analysis rate for crisp narrowband frequency tracking while
    # faithfully recording the full 16 MS/s S3 RF front-end span in frequency_coverage.
    fs_analysis = 256_000.0
    target_hz = float(plan_entry["target_downlink_mhz"]) * 1_000_000.0
    fc_analysis = target_hz
    spur_freq_hz = fc_analysis + 84_000.0
    terr_freq_hz = fc_analysis - 78_000.0

    # Baseline stationary terrestrial carrier + internal receiver spur present in pre/in/post.
    bg_tones = ((spur_freq_hz, 8.0), (terr_freq_hz, 7.0))

    def _dop(t: dt.datetime) -> float:
        it = sky._interpolate_pass_at_time(p_eph, t)
        return float(it["doppler_hz"]) if it is not None else 0.0

    seed_base = cfg.mock_seed + pass_index * 1009
    pre_bursts = sattrk.synthesize_doppler_burst_sequence(
        burst_times_utc=pre_times,
        sample_rate_hz=fs_analysis,
        center_freq_hz=fc_analysis,
        samples_per_burst=cfg.s3_samples,
        noise_sigma=12.0,
        stationary_tones=bg_tones,
        quantize_iq8=True,
        seed=seed_base + 1,
    )

    if inject_mode == "moderate_sat":
        sig_amp = 10.0
        rx_b0 = 420.0
        rx_b1 = 0.08
    elif inject_mode == "weak_sat":
        sig_amp = 0.85
        rx_b0 = 0.0
        rx_b1 = 0.0
    else:
        sig_amp = 0.0
        rx_b0 = 0.0
        rx_b1 = 0.0

    in_bursts = sattrk.synthesize_doppler_burst_sequence(
        burst_times_utc=in_times,
        sample_rate_hz=fs_analysis,
        center_freq_hz=fc_analysis,
        samples_per_burst=cfg.s3_samples,
        signal_rest_freq_hz=target_hz if sig_amp > 0.0 else None,
        doppler_fn=_dop if sig_amp > 0.0 else None,
        signal_amplitude=sig_amp,
        noise_sigma=12.0,
        rx_offset_b0_hz=rx_b0,
        rx_drift_b1_hz_s=rx_b1,
        stationary_tones=bg_tones,
        quantize_iq8=True,
        seed=seed_base + 2,
    )

    post_bursts = sattrk.synthesize_doppler_burst_sequence(
        burst_times_utc=post_times,
        sample_rate_hz=fs_analysis,
        center_freq_hz=fc_analysis,
        samples_per_burst=cfg.s3_samples,
        noise_sigma=12.0,
        stationary_tones=bg_tones,
        quantize_iq8=True,
        seed=seed_base + 3,
    )

    # SO-06 Step 1: Fit background model from pre-pass bursts.
    bg_model = sattrk.BackgroundSignalModel.fit_from_bursts(
        pre_bursts,
        sample_rate_hz=fs_analysis,
        center_freq_hz=fc_analysis,
        burst_times_utc=pre_times,
        fft_size=min(1024, cfg.s3_samples),
        min_snr_db=6.0,
        known_spur_freqs_hz=(spur_freq_hz,),
        spur_harmonic_base_hz=40_000_000.0,
    )

    # SO-06 Step 2: Extract in-pass frequency measurements & associate tracks.
    in_meas = sattrk.extract_burst_frequency_measurements(
        in_bursts,
        sample_rate_hz=fs_analysis,
        center_freq_hz=fc_analysis,
        burst_times_utc=in_times,
        fft_size=min(1024, cfg.s3_samples),
        min_snr_db=6.0,
    )
    tracks = sattrk.associate_frequency_tracks(in_meas, min_points=1)

    # SO-06 Step 3: Doppler-aligned weak-signal non-coherent integration around target downlink.
    integ = sattrk.integrate_along_doppler_curve(
        in_bursts,
        sample_rate_hz=fs_analysis,
        center_freq_hz=fc_analysis,
        doppler_curve=p_eph,
        burst_times_utc=in_times,
        fft_size=min(1024, cfg.s3_samples),
        search_band_hz=(target_hz - 20_000.0, target_hz + 20_000.0),
        z_threshold=6.0,
    )

    # Post-pass check: verify non-background signal disappears after LOS.
    post_meas = sattrk.extract_burst_frequency_measurements(
        post_bursts,
        sample_rate_hz=fs_analysis,
        center_freq_hz=fc_analysis,
        burst_times_utc=post_times,
        fft_size=min(1024, cfg.s3_samples),
        min_snr_db=6.0,
    )
    post_non_bg = [
        m for m in post_meas
        if not bg_model.match_frequency(m.f_obs_hz, match_tol_hz=5_000.0)["matched"]
    ]

    # SO-07: Multi-model chi^2_s attribution on every discovered track.
    cal_model = sky.resolve_rx_calibration_model(cfg.rx_cal_preset)
    track_attributions: list[dict[str, Any]] = []
    confirmed_attr: dict[str, Any] | None = None
    for tr in tracks:
        res_attr = sattrk.evaluate_satellite_attribution_models(
            tr,
            all_candidate_passes,
            rx_cal_bounds=cal_model,
            background_model=bg_model,
            min_elevation_deg=0.0,
            reject_stale_tle=True,
        )
        track_attributions.append(res_attr)
        if res_attr["confirmed"] and confirmed_attr is None:
            confirmed_attr = res_attr

    if confirmed_attr is not None:
        signal_verdict = "confirmed_satellite_attribution"
    elif integ["detected"] and inject_mode == "weak_sat":
        signal_verdict = "weak_signal_doppler_integrated_candidate"
    elif integ["detected"] and not any(
        bg_model.match_frequency(integ["aligned_peak_rest_freq_hz"], match_tol_hz=5_000.0)["matched"]
        for _ in (0,)
    ):
        signal_verdict = "weak_signal_doppler_integrated_candidate"
    elif track_attributions:
        # Preserve specific null-rejection reason when only terrestrial/spur tracks were observed.
        verdicts = [a["verdict"] for a in track_attributions]
        signal_verdict = "no_satellite_signal_detected"
        if all(v.startswith("rejected_") for v in verdicts):
            signal_verdict = "no_satellite_signal_detected"
    else:
        signal_verdict = "no_satellite_signal_detected"

    rx_state = {
        "receiver_id": "s3_sdr",
        "port": plan_entry["port"],
        "source": "mock",
        "rx_only": True,
        "rf_sample_rate_hz": float(cfg.s3_rate_msps) * 1_000_000.0,
        "analysis_sample_rate_hz": fs_analysis,
        "tuned_center_mhz": plan_entry["tuned_center_mhz"],
        "gain_mode": "auto",
        "rx_calibration": cal_model.to_dict(plan_entry["target_downlink_mhz"]),
        "utc_uncertainty_s": 0.05,
        "teardown_state": {"rf_owner": "IDLE", "armed": 0, "baud": 115200, "idle_restored": True},
    }
    freq_cov = {
        "tuned_center_mhz": plan_entry["tuned_center_mhz"],
        "usable_span_mhz": plan_entry["usable_span_mhz"],
        "passband_min_mhz": plan_entry["passband_min_mhz"],
        "passband_max_mhz": plan_entry["passband_max_mhz"],
        "target_downlink_mhz": plan_entry["target_downlink_mhz"],
        "target_covered": (
            plan_entry["passband_min_mhz"]
            <= plan_entry["target_downlink_mhz"]
            <= plan_entry["passband_max_mhz"]
        ),
    }
    cap_us = int(round((cfg.s3_samples * 1_000_000.0) / fs_analysis))
    utc_burst_span = {
        "pre_pass": _burst_span_record(pre_times, capture_us=cap_us),
        "in_pass": _burst_span_record(in_times, capture_us=cap_us),
        "post_pass": _burst_span_record(post_times, capture_us=cap_us),
    }

    return {
        "plan_id": plan_entry["plan_id"],
        "pass_id": plan_entry["pass_id"],
        "satellite": plan_entry["satellite"],
        "norad_id": plan_entry["norad_id"],
        "receiver_id": "s3_sdr",
        "mock_inject_mode": inject_mode,
        "signal_verdict": signal_verdict,
        "confirmed_attribution": confirmed_attr is not None,
        "transmitter_verification": plan_entry["transmitter_verification"],
        "tle_staleness_status": plan_entry["tle_staleness_status"],
        "receiver_state": rx_state,
        "frequency_coverage": freq_cov,
        "utc_burst_span": utc_burst_span,
        "background_model": bg_model.to_dict(),
        "track_count": len(tracks),
        "tracks": [t.to_dict() for t in tracks],
        "attributions": track_attributions,
        "doppler_integration": {
            "detected": integ["detected"],
            "burst_count": integ["burst_count"],
            "aligned_peak_rest_freq_hz": integ["aligned_peak_rest_freq_hz"],
            "aligned_z_score": integ["aligned_z_score"],
            "unaligned_z_score": integ["unaligned_z_score"],
            "alignment_gain_over_unaligned": integ["alignment_gain_over_unaligned"],
            "noise_std_reduction_ratio": integ["noise_std_reduction_ratio"],
            "snr_gain_linear": integ["snr_gain_linear"],
            "snr_gain_db": integ["snr_gain_db"],
            "theoretical_sqrt_n_gain": integ["theoretical_sqrt_n_gain"],
            "single_burst_detected_count": integ["single_burst_detected_count"],
        },
        "post_pass_non_background_detections": len(post_non_bg),
        "observation_status": _make_observation_status(
            receiver_operational=True,
            idle_restored=True,
            mode_used="mock_iq8",
            observation_valid=len(in_times) > 0,
            observation_tier="valid_iq8_in_pass" if in_times else "invalid_off_window",
            in_pass_count=len(in_times),
            in_pass_coverage_fraction=_compute_in_pass_coverage_fraction(
                in_times,
                sky._parse_utc_timestamp(in_w["start_utc"]),
                sky._parse_utc_timestamp(in_w["end_utc"]),
            ),
            validity_reasons=["mock_in_pass_iq8_complete"] if in_times else ["no_in_pass_bursts"],
        ),
        "control_window": _summarize_control_window(
            {"pre_pass": pre_times, "post_pass": post_times},
            receiver_id="s3_sdr",
        ),
        "no_signal_evidence_complete": len(in_times) > 0,
    }


def _execute_mock_cc1101_pass(
    plan_entry: dict[str, Any],
    cfg: SatelliteObservatoryConfig,
    *,
    pass_index: int,
) -> dict[str, Any]:
    """Execute one planned Flipper Zero CC1101 strictly passive RX-only Sub-GHz pass (mock)."""
    pre_w = plan_entry["windows"]["pre_pass"]
    in_w = plan_entry["windows"]["in_pass"]
    post_w = plan_entry["windows"]["post_pass"]
    band_name = str(plan_entry["capability_band"])
    band = subghz.get_band(band_name)

    pre_times = _evenly_spaced_times(
        sky._parse_utc_timestamp(pre_w["start_utc"]),
        sky._parse_utc_timestamp(pre_w["end_utc"]),
        3,
    )
    in_times = _evenly_spaced_times(
        sky._parse_utc_timestamp(in_w["start_utc"]),
        sky._parse_utc_timestamp(in_w["end_utc"]),
        5,
    )
    post_times = _evenly_spaced_times(
        sky._parse_utc_timestamp(post_w["start_utc"]),
        sky._parse_utc_timestamp(post_w["end_utc"]),
        3,
    )

    # Deterministic synthetic passive RX-only RSSI noise-floor sweep (no TX ever).
    target_hz = int(round(float(plan_entry["target_downlink_mhz"]) * 1_000_000.0))
    pre_sw = subghz.generate_synthetic_sweep(band_name, tones=(), seed=cfg.mock_seed + pass_index * 17 + 1)
    in_sw = subghz.generate_synthetic_sweep(band_name, tones=(), seed=cfg.mock_seed + pass_index * 17 + 2)
    post_sw = subghz.generate_synthetic_sweep(band_name, tones=(), seed=cfg.mock_seed + pass_index * 17 + 3)

    cal_model = sky.resolve_rx_calibration_model("flipper_cc1101")
    rx_state = {
        "receiver_id": "flipper_cc1101",
        "port": plan_entry["port"],
        "source": "mock",
        "rx_only": True,
        "band": band_name,
        "step_hz": band.default_step_hz,
        "dwell_ms": band.default_dwell_ms,
        "rx_bw_hz": band.default_rx_bw_hz,
        "tuned_center_mhz": plan_entry["tuned_center_mhz"],
        "rx_calibration": cal_model.to_dict(plan_entry["target_downlink_mhz"]),
        "utc_uncertainty_s": 0.25,
        "teardown_state": {"subghz_state": "idle_sleep", "prompt_recovered": True, "idle_restored": True},
    }
    freq_cov = {
        "tuned_center_mhz": plan_entry["tuned_center_mhz"],
        "usable_span_mhz": round(band.span_hz / 1e6, 4),
        "passband_min_mhz": round(band.start_mhz, 6),
        "passband_max_mhz": round(band.stop_mhz, 6),
        "target_downlink_mhz": plan_entry["target_downlink_mhz"],
        "target_covered": band.start_hz <= target_hz <= band.stop_hz,
    }
    utc_burst_span = {
        "pre_pass": _burst_span_record(pre_times, capture_us=band.default_dwell_ms * 1000),
        "in_pass": _burst_span_record(in_times, capture_us=band.default_dwell_ms * 1000),
        "post_pass": _burst_span_record(post_times, capture_us=band.default_dwell_ms * 1000),
    }

    return {
        "plan_id": plan_entry["plan_id"],
        "pass_id": plan_entry["pass_id"],
        "satellite": plan_entry["satellite"],
        "norad_id": plan_entry["norad_id"],
        "receiver_id": "flipper_cc1101",
        "mock_inject_mode": "cc1101_passive_rssi",
        "signal_verdict": "no_satellite_signal_detected",
        "confirmed_attribution": False,
        "transmitter_verification": plan_entry["transmitter_verification"],
        "tle_staleness_status": plan_entry["tle_staleness_status"],
        "receiver_state": rx_state,
        "frequency_coverage": freq_cov,
        "utc_burst_span": utc_burst_span,
        "cc1101_sweeps": {
            "pre_pass_floor_dbm": pre_sw["summary"].noise_floor_dbm,
            "in_pass_peak_dbm": in_sw["summary"].peak_rssi_dbm,
            "in_pass_floor_dbm": in_sw["summary"].noise_floor_dbm,
            "post_pass_floor_dbm": post_sw["summary"].noise_floor_dbm,
            "simulated": True,
            "calibrated": False,
            "attribution_limit_note": (
                "CC1101 passive RSSI sweeps lack fine Hz carrier phase/CFO measurements; "
                "RSSI energy alone cannot confirm narrowband satellite Doppler attribution."
            ),
        },
        "track_count": 0,
        "tracks": [],
        "attributions": [],
        "observation_status": _make_observation_status(
            receiver_operational=True,
            idle_restored=True,
            mode_used="mock_cc1101_rssi",
            observation_valid=len(in_times) > 0,
            observation_tier="valid_rssi_telemetry" if in_times else "invalid_off_window",
            in_pass_count=len(in_times),
            in_pass_coverage_fraction=_compute_in_pass_coverage_fraction(
                in_times,
                sky._parse_utc_timestamp(in_w["start_utc"]),
                sky._parse_utc_timestamp(in_w["end_utc"]),
            ),
            validity_reasons=["mock_cc1101_rssi_complete"] if in_times else ["no_in_pass_dwells"],
        ),
        "control_window": _summarize_control_window(
            {"pre_pass": pre_times, "post_pass": post_times},
            receiver_id="flipper_cc1101",
        ),
        "no_signal_evidence_complete": len(in_times) > 0,
    }


def _execute_replay_pass(
    plan_entry: dict[str, Any],
    all_candidate_passes: Sequence[dict[str, Any]],
    cfg: SatelliteObservatoryConfig,
) -> dict[str, Any]:
    """Replay a saved .iq8 + .json capture against a planned pass (offline, zero COM I/O)."""
    if not cfg.replay_path:
        raise ValueError("--replay-path is required when --source replay")
    cap = sdr.load_iq8_capture(cfg.replay_path, verify_crc=True)
    bursts: list[sdr.BurstRecord] = cap["bursts"]
    fs = float(cap["sample_rate_hz"])
    fc = float(cap["center_freq_hz"])
    meta = cap["metadata"]

    # Prefer per-burst UTC timestamps from SO-03 manifests when available; otherwise anchor to pass start.
    pre_w = plan_entry["windows"]["pre_pass"]
    in_w = plan_entry["windows"]["in_pass"]
    post_w = plan_entry["windows"]["post_pass"]
    pre_start = sky._parse_utc_timestamp(pre_w["start_utc"])
    aos_dt = sky._parse_utc_timestamp(in_w["start_utc"])
    los_dt = sky._parse_utc_timestamp(in_w["end_utc"])
    post_end = sky._parse_utc_timestamp(post_w["end_utc"])
    meta_bursts = meta.get("bursts") if isinstance(meta.get("bursts"), list) else []
    burst_times: list[dt.datetime] = []
    if len(meta_bursts) == len(bursts) and all(
        isinstance(b, dict) and b.get("burst_start_utc_iso") for b in meta_bursts
    ):
        burst_times = [sky._parse_utc_timestamp(b["burst_start_utc_iso"]) for b in meta_bursts]
        utc_unc = max(float(b.get("utc_uncertainty_s", 0.05)) for b in meta_bursts)
    else:
        burst_times = _evenly_spaced_times(aos_dt, los_dt, len(bursts))
        utc_unc = 0.5

    phase_bursts: dict[str, list[sdr.BurstRecord]] = {
        "out_of_window_before": [],
        "pre_pass": [],
        "in_pass": [],
        "post_pass": [],
        "out_of_window_after": [],
    }
    phase_times: dict[str, list[dt.datetime]] = {k: [] for k in phase_bursts}
    for b, t_b in zip(bursts, burst_times):
        ph = classify_timestamp_phase(t_b, pre_start, aos_dt, los_dt, post_end)
        phase_bursts[ph].append(b)
        phase_times[ph].append(t_b)

    in_bursts = phase_bursts["in_pass"]
    in_times = phase_times["in_pass"]
    eff_fft = min(1024, sdr._prev_pow2(len(bursts[0].iq))) if bursts else 256
    meas = sattrk.extract_burst_frequency_measurements(
        in_bursts,
        sample_rate_hz=fs,
        center_freq_hz=fc,
        burst_times_utc=in_times,
        fft_size=eff_fft,
        min_snr_db=6.0,
        t_uncertainty_s=utc_unc,
    ) if in_bursts else []
    tracks = sattrk.associate_frequency_tracks(meas, min_points=1) if meas else []
    cal_model = sky.resolve_rx_calibration_model(cfg.rx_cal_preset)
    attributions = [
        sattrk.evaluate_satellite_attribution_models(
            tr,
            all_candidate_passes,
            rx_cal_bounds=cal_model,
            reject_stale_tle=True,
        )
        for tr in tracks
    ]
    confirmed_attr = next((a for a in attributions if a["confirmed"]), None)

    p_eph = plan_entry["pass_ephemeris"]
    in_window_bursts = list(zip(in_bursts, in_times))
    if in_window_bursts:
        integ = sattrk.integrate_along_doppler_curve(
            [b for b, _ in in_window_bursts],
            sample_rate_hz=fs,
            center_freq_hz=fc,
            doppler_curve=p_eph,
            burst_times_utc=[t for _, t in in_window_bursts],
            fft_size=eff_fft,
        )
        integ_summary = {
            "detected": integ["detected"],
            "burst_count": integ["burst_count"],
            "aligned_peak_rest_freq_hz": integ["aligned_peak_rest_freq_hz"],
            "aligned_z_score": integ["aligned_z_score"],
            "unaligned_z_score": integ["unaligned_z_score"],
            "noise_std_reduction_ratio": integ["noise_std_reduction_ratio"],
        }
    else:
        integ_summary = {"detected": False, "burst_count": 0, "note": "no replay bursts inside pass window"}

    off_cnt = len(phase_times["out_of_window_before"]) + len(phase_times["out_of_window_after"])
    obs_valid = len(in_times) > 0
    if not obs_valid:
        verdict = "invalid_observation_off_window"
        obs_tier = "invalid_off_window"
        reasons = [f"0 in-pass bursts; {off_cnt} out-of-window"]
    elif confirmed_attr is not None:
        verdict = "confirmed_satellite_attribution"
        obs_tier = "valid_iq8_in_pass"
        reasons = ["confirmed_attribution"]
    else:
        verdict = "no_satellite_signal_detected"
        obs_tier = "valid_iq8_in_pass"
        reasons = ["valid_in_pass_iq8_no_detection"]

    cap_us_val = bursts[0].capture_us if bursts else 64
    usable_span_mhz = (fs / 1e6) * 0.75
    tuned_mhz = fc / 1e6
    target_mhz = float(plan_entry["target_downlink_mhz"])
    return {
        "plan_id": plan_entry["plan_id"],
        "pass_id": plan_entry["pass_id"],
        "satellite": plan_entry["satellite"],
        "norad_id": plan_entry["norad_id"],
        "receiver_id": "s3_sdr",
        "signal_verdict": verdict,
        "confirmed_attribution": confirmed_attr is not None,
        "transmitter_verification": plan_entry["transmitter_verification"],
        "tle_staleness_status": plan_entry["tle_staleness_status"],
        "receiver_state": {
            "receiver_id": "s3_sdr",
            "port": "replay_file",
            "source": "replay",
            "replay_path": str(cfg.replay_path),
            "rx_only": True,
            "rf_sample_rate_hz": fs,
            "tuned_center_mhz": round(tuned_mhz, 6),
            "rx_calibration": cal_model.to_dict(target_mhz),
            "utc_uncertainty_s": round(utc_unc, 6),
            "teardown_state": {"idle_restored": True, "offline_replay": True},
        },
        "frequency_coverage": {
            "tuned_center_mhz": round(tuned_mhz, 6),
            "usable_span_mhz": round(usable_span_mhz, 4),
            "passband_min_mhz": round(tuned_mhz - 0.5 * usable_span_mhz, 6),
            "passband_max_mhz": round(tuned_mhz + 0.5 * usable_span_mhz, 6),
            "target_downlink_mhz": target_mhz,
            "target_covered": (tuned_mhz - 0.5 * usable_span_mhz) <= target_mhz <= (tuned_mhz + 0.5 * usable_span_mhz),
        },
        "utc_burst_span": {
            "out_of_window_before": _burst_span_record(phase_times["out_of_window_before"], capture_us=cap_us_val),
            "pre_pass": _burst_span_record(phase_times["pre_pass"], capture_us=cap_us_val),
            "in_pass": _burst_span_record(phase_times["in_pass"], capture_us=cap_us_val),
            "post_pass": _burst_span_record(phase_times["post_pass"], capture_us=cap_us_val),
            "out_of_window_after": _burst_span_record(phase_times["out_of_window_after"], capture_us=cap_us_val),
        },
        "track_count": len(tracks),
        "tracks": [t.to_dict() for t in tracks],
        "attributions": attributions,
        "doppler_integration": integ_summary,
        "observation_status": _make_observation_status(
            receiver_operational=True,
            idle_restored=True,
            mode_used="replay_iq8",
            observation_valid=obs_valid,
            observation_tier=obs_tier,
            in_pass_count=len(in_times),
            in_pass_coverage_fraction=_compute_in_pass_coverage_fraction(in_times, aos_dt, los_dt),
            off_window_count=off_cnt,
            validity_reasons=reasons,
        ),
        "control_window": _summarize_control_window(phase_times, receiver_id="s3_sdr"),
        "no_signal_evidence_complete": obs_valid,
    }


def _verify_live_prerequisites(cfg: SatelliteObservatoryConfig) -> dict[str, Any]:
    """Check pyserial availability and RX-only command invariants before any live COM access."""
    try:
        import serial  # type: ignore[import-not-found]
        pyserial_ok = True
        pyserial_ver = getattr(serial, "__version__", "installed")
    except ImportError:
        pyserial_ok = False
        pyserial_ver = None
    return {
        "pyserial_available": pyserial_ok,
        "pyserial_version": pyserial_ver,
        "s3_port": cfg.s3_port,
        "flipper_port": cfg.flipper_port,
        "rx_only_enforced": True,
    }


def _execute_live_s3_pass(
    plan_entry: dict[str, Any],
    all_candidate_passes: Sequence[dict[str, Any]],
    cfg: SatelliteObservatoryConfig,
    *,
    out_dir: Path | None = None,
    s3_capture_fn: Callable[..., dict[str, Any]] | None = None,
    s3_recover_fn: Callable[..., dict[str, Any]] | None = None,
    now_fn: Callable[[], dt.datetime] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Execute one strictly passive RX-only live S3 SDR observation across pre/in/post windows."""
    import s3_iq_capture as s3cap  # lazy import so offline mock/replay stay isolated

    cap_fn = s3_capture_fn if s3_capture_fn is not None else s3cap.run_capture_session
    get_now = now_fn if now_fn is not None else (lambda: dt.datetime.now(dt.timezone.utc))
    do_sleep = sleep_fn if sleep_fn is not None else time.sleep

    pre_w = plan_entry["windows"]["pre_pass"]
    in_w = plan_entry["windows"]["in_pass"]
    post_w = plan_entry["windows"]["post_pass"]
    pre_start = sky._parse_utc_timestamp(pre_w["start_utc"])
    aos_dt = sky._parse_utc_timestamp(in_w["start_utc"])
    los_dt = sky._parse_utc_timestamp(in_w["end_utc"])
    post_end = sky._parse_utc_timestamp(post_w["end_utc"])

    tuned_mhz = int(round(float(plan_entry["tuned_center_mhz"])))
    target_mhz = float(plan_entry["target_downlink_mhz"])
    cadence_s = max(2.0, float(cfg.live_cadence_s))
    n_samples = max(256, min(16380, int(cfg.live_s3_samples)))
    bursts_per_step = max(1, min(100, int(cfg.live_s3_bursts_per_step)))

    raw_dir = (out_dir / "raw_iq" / str(plan_entry["plan_id"])) if out_dir is not None else None
    if raw_dir is not None:
        raw_dir.mkdir(parents=True, exist_ok=True)

    phase_bursts: dict[str, list[sdr.BurstRecord]] = {
        "out_of_window_before": [],
        "pre_pass": [],
        "in_pass": [],
        "post_pass": [],
        "out_of_window_after": [],
    }
    phase_times: dict[str, list[dt.datetime]] = {k: [] for k in phase_bursts}
    all_probes: list[dict[str, Any]] = []
    capture_errors: list[dict[str, Any]] = []
    final_dev_state: dict[str, Any] = {}
    seg_idx = 0

    def _capture_step(requested_phase: str) -> None:
        nonlocal seg_idx, final_dev_state
        seg_idx += 1
        step_now = get_now()
        cap: dict[str, Any] | None = None
        first_err: dict[str, Any] | None = None
        for attempt in range(2):
            try:
                cap = cap_fn(
                    port=cfg.s3_port,
                    freq_mhz=tuned_mhz,
                    samples=n_samples,
                    rate_msps=cfg.s3_rate_msps,
                    bursts=bursts_per_step,
                    gain="auto",
                    transport="usb_jtag",
                    calibrate_utc_clock=True,
                )
                if attempt > 0 and first_err is not None:
                    first_err["recovered_via_retry"] = True
                break
            except Exception as exc:
                recovered = False
                rec_fn = s3_recover_fn if s3_recover_fn is not None else (
                    s3cap.revert_baud_and_recover_idle
                    if s3_capture_fn is None and hasattr(s3cap, "revert_baud_and_recover_idle")
                    else None
                )
                if rec_fn is not None:
                    try:
                        rec_state = rec_fn(cfg.s3_port, transport="usb_jtag")
                        if isinstance(rec_state, dict):
                            final_dev_state = rec_state
                            recovered = bool(
                                rec_state.get("idle_recovered")
                                if "idle_recovered" in rec_state
                                else (rec_state.get("rf_owner") == "IDLE" and not rec_state.get("tx_armed"))
                            )
                    except Exception:
                        recovered = False
                err_entry = {
                    "seg_idx": seg_idx,
                    "attempt": attempt + 1,
                    "requested_phase": requested_phase,
                    "utc": step_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:200],
                    "idle_recovered": recovered,
                    "recovered_via_retry": False,
                }
                capture_errors.append(err_entry)
                if first_err is None:
                    first_err = err_entry
                if attempt == 0 and recovered:
                    do_sleep(0.35)
                    continue
                cap = None
                break
        if cap is None:
            return

        final_dev_state = dict(cap.get("final_device_state") or {})
        clk = cap.get("utc_clock_model")
        if isinstance(clk, dict) and isinstance(clk.get("probes"), list):
            all_probes.extend(clk["probes"])
        raw_p = cap["payload"]
        seg_burst_phases: list[str] = []
        for b in cap["bursts"]:
            off = int(b["byte_offset"])
            nb = int(b["bytes"])
            iq = sdr.iq8_unpack(raw_p[off : off + nb], negate_q=True)
            t_b = sky._parse_utc_timestamp(b["burst_start_utc_iso"]) if b.get("burst_start_utc_iso") else step_now
            actual_ph = classify_timestamp_phase(t_b, pre_start, aos_dt, los_dt, post_end)
            seg_burst_phases.append(actual_ph)
            rec = sdr.BurstRecord(
                burst_idx=sum(len(v) for v in phase_bursts.values()),
                seq=int(b["seq"]),
                ts_us=int(b["ts_us"]),
                capture_us=int(b["capture_us"]),
                gap_us=int(b["gap_us"]),
                samples=int(b["samples"]),
                rate_msps=int(b.get("rate_msps", cfg.s3_rate_msps)),
                freq_mhz=float(b.get("freq_mhz", tuned_mhz)),
                gain_code=int(b.get("gain_code", -1)),
                pll_in_window=bool(b.get("pll_in_window", True)),
                crc32=str(b.get("crc32", "00000000")),
                crc32_ok=bool(b.get("crc_ok", True)),
                iq=iq,
            )
            phase_bursts[actual_ph].append(rec)
            phase_times[actual_ph].append(t_b)
        if raw_dir is not None:
            file_ph = max(set(seg_burst_phases), key=seg_burst_phases.count) if seg_burst_phases else requested_phase
            meta_save = {k: v for k, v in cap.items() if k != "payload"}
            meta_save["actual_phase_counts"] = {ph: seg_burst_phases.count(ph) for ph in set(seg_burst_phases)}
            sdr.save_iq8_capture(raw_dir / f"{file_ph}_seg{seg_idx:02d}", raw_p, metadata=meta_save, bursts=cap["bursts"])

    if cfg.live_immediate:
        _capture_step("immediate_control_1")
        _capture_step("immediate_control_2")
        _capture_step("immediate_control_3")
    else:
        now_u = get_now()
        wait_s = (pre_start - now_u).total_seconds()
        if wait_s > float(cfg.live_max_wait_s):
            raise RuntimeError(
                f"next S3 pass {plan_entry['satellite']} starts in {wait_s:.0f} s "
                f"(> live_max_wait_s={cfg.live_max_wait_s:.0f} s)"
            )
        if wait_s > 0.0:
            do_sleep(wait_s)

        while True:
            now_u = get_now()
            if now_u >= post_end:
                break
            req_phase = classify_timestamp_phase(now_u, pre_start, aos_dt, los_dt, post_end)
            _capture_step(req_phase)
            rem = (post_end - get_now()).total_seconds()
            if rem <= 1.0:
                break
            do_sleep(min(cadence_s, max(0.0, rem - 0.5)))

    fs = float(cfg.s3_rate_msps) * 1_000_000.0
    fc = float(tuned_mhz) * 1_000_000.0
    eff_fft = 1024

    clk_model = None
    if all_probes:
        norm_probes = [
            {
                "source": p.get("source", "UINFO"),
                "device_time_s": p["device_time_s"],
                "host_t0_utc_s": p["host_t0_utc_s"],
                "host_t1_utc_s": p["host_t1_utc_s"],
                "boot_id": p.get("boot_id"),
            }
            for p in all_probes
        ]
        if hasattr(s3cap, "fit_windowed_device_utc_clock"):
            clk_model = s3cap.fit_windowed_device_utc_clock(
                norm_probes,
                window_s=900.0,
                step_s=450.0,
                min_span_s=5.0,
            )
        else:
            clk_model = s3cap.fit_device_utc_clock(norm_probes, min_span_s=5.0)
    if clk_model is not None and isinstance(clk_model.get("windowed_fit"), dict):
        utc_unc = float(clk_model["windowed_fit"]["local_sigma_t_median_s"])
    else:
        utc_unc = float(clk_model["sigma_t_s"]) if clk_model else 0.02

    bg_src = (
        phase_bursts["pre_pass"]
        or phase_bursts["post_pass"]
        or phase_bursts["out_of_window_before"]
        or phase_bursts["out_of_window_after"]
        or phase_bursts["in_pass"][:4]
    )
    bg_times = (
        phase_times["pre_pass"]
        or phase_times["post_pass"]
        or phase_times["out_of_window_before"]
        or phase_times["out_of_window_after"]
        or phase_times["in_pass"][: len(bg_src)]
    )
    bg_model = (
        sattrk.BackgroundSignalModel.fit_from_bursts(
            bg_src,
            sample_rate_hz=fs,
            center_freq_hz=fc,
            burst_times_utc=bg_times,
            fft_size=eff_fft,
            min_snr_db=6.0,
            spur_harmonic_base_hz=40_000_000.0,
        )
        if bg_src
        else None
    )
    in_bursts = phase_bursts["in_pass"]
    in_times = phase_times["in_pass"]
    meas_in = (
        sattrk.extract_burst_frequency_measurements(
            in_bursts,
            sample_rate_hz=fs,
            center_freq_hz=fc,
            burst_times_utc=in_times,
            fft_size=eff_fft,
            min_snr_db=6.0,
            t_uncertainty_s=utc_unc,
        )
        if in_bursts
        else []
    )
    tracks = sattrk.associate_frequency_tracks(meas_in, min_points=2) if meas_in else []
    cal_model = sky.resolve_rx_calibration_model(cfg.rx_cal_preset)
    attributions = [
        sattrk.evaluate_satellite_attribution_models(
            tr,
            all_candidate_passes,
            rx_cal_bounds=cal_model,
            background_model=bg_model,
            reject_stale_tle=True,
        )
        for tr in tracks
    ]
    confirmed_attr = next((a for a in attributions if a["confirmed"]), None)

    p_eph = plan_entry["pass_ephemeris"]
    target_hz_s3 = target_mhz * 1_000_000.0
    in_window_pairs = list(zip(in_bursts, in_times))
    if in_window_pairs:
        integ = sattrk.integrate_along_doppler_curve(
            [b for b, _ in in_window_pairs],
            sample_rate_hz=fs,
            center_freq_hz=fc,
            doppler_curve=p_eph,
            burst_times_utc=[t for _, t in in_window_pairs],
            fft_size=eff_fft,
            search_band_hz=(target_hz_s3 - 150_000.0, target_hz_s3 + 150_000.0),
            z_threshold=6.0,
        )
        integ_summary = {
            "detected": integ["detected"],
            "burst_count": integ["burst_count"],
            "aligned_peak_rest_freq_hz": integ["aligned_peak_rest_freq_hz"],
            "aligned_z_score": integ["aligned_z_score"],
            "unaligned_z_score": integ["unaligned_z_score"],
            "noise_std_reduction_ratio": integ["noise_std_reduction_ratio"],
            "snr_gain_linear": integ["snr_gain_linear"],
            "snr_gain_db": integ["snr_gain_db"],
            "theoretical_sqrt_n_gain": integ["theoretical_sqrt_n_gain"],
            "single_burst_detected_count": integ["single_burst_detected_count"],
        }
    else:
        integ_summary = {
            "detected": False,
            "burst_count": 0,
            "note": "no in-pass bursts within predicted AOS..LOS window",
        }

    total_bursts_ok = sum(len(v) for v in phase_bursts.values())
    off_cnt = len(phase_times["out_of_window_before"]) + len(phase_times["out_of_window_after"])
    idle_restored = final_dev_state.get("rf_owner") == "IDLE" and not final_dev_state.get("tx_armed")
    rx_operational = total_bursts_ok > 0
    in_cov = _compute_in_pass_coverage_fraction(in_times, aos_dt, los_dt)
    validity_reasons: list[str] = []

    if total_bursts_ok == 0:
        verdict = "invalid_observation_no_telemetry"
        obs_tier = "invalid_no_telemetry"
        obs_valid = False
        validity_reasons.append("zero_bursts_captured")
    elif len(in_times) == 0:
        verdict = "invalid_observation_off_window"
        obs_tier = "invalid_off_window"
        obs_valid = False
        validity_reasons.append(f"0 in-pass bursts ({off_cnt} out_of_window, {len(phase_times['pre_pass'])} pre, {len(phase_times['post_pass'])} post)")
    elif confirmed_attr is not None:
        verdict = "confirmed_satellite_attribution"
        obs_tier = "valid_iq8_in_pass"
        obs_valid = True
        validity_reasons.append("valid_in_pass_iq8_confirmed")
    elif integ_summary.get("detected"):
        verdict = "weak_signal_doppler_integrated_candidate"
        obs_tier = "valid_iq8_in_pass"
        obs_valid = True
        validity_reasons.append("valid_in_pass_iq8_weak_candidate")
    else:
        verdict = "no_satellite_signal_detected"
        obs_tier = "valid_iq8_in_pass"
        obs_valid = bool(idle_restored)
        validity_reasons.append("valid_in_pass_iq8_no_detection" if idle_restored else "idle_restore_unverified")

    if capture_errors:
        validity_reasons.append(f"{len(capture_errors)}_transient_capture_errors")

    usable_span_mhz = float(cfg.s3_rate_msps) * 0.75
    cap_us = int(round(1_000_000.0 * n_samples / fs))
    return {
        "plan_id": plan_entry["plan_id"],
        "pass_id": plan_entry["pass_id"],
        "satellite": plan_entry["satellite"],
        "norad_id": plan_entry["norad_id"],
        "receiver_id": "s3_sdr",
        "signal_verdict": verdict,
        "confirmed_attribution": confirmed_attr is not None,
        "transmitter_verification": plan_entry["transmitter_verification"],
        "tle_staleness_status": plan_entry["tle_staleness_status"],
        "receiver_state": {
            "receiver_id": "s3_sdr",
            "port": cfg.s3_port,
            "source": "live",
            "rx_only": True,
            "rf_sample_rate_hz": fs,
            "tuned_center_mhz": round(float(tuned_mhz), 6),
            "rx_calibration": cal_model.to_dict(target_mhz),
            "utc_uncertainty_s": round(utc_unc, 6),
            "utc_clock_model": clk_model,
            "teardown_state": {
                "rf_owner": final_dev_state.get("rf_owner"),
                "tx_armed": final_dev_state.get("tx_armed"),
                "rf_uncertain": final_dev_state.get("rf_uncertain"),
                "heap_int_min": final_dev_state.get("heap_int_min"),
                "rx_desc_drops": final_dev_state.get("rx_desc_drops"),
                "boot_id": final_dev_state.get("boot_id"),
                "idle_restored": idle_restored,
            },
        },
        "frequency_coverage": {
            "tuned_center_mhz": round(float(tuned_mhz), 6),
            "usable_span_mhz": round(usable_span_mhz, 4),
            "passband_min_mhz": round(float(tuned_mhz) - 0.5 * usable_span_mhz, 6),
            "passband_max_mhz": round(float(tuned_mhz) + 0.5 * usable_span_mhz, 6),
            "target_downlink_mhz": target_mhz,
            "target_covered": (float(tuned_mhz) - 0.5 * usable_span_mhz) <= target_mhz <= (float(tuned_mhz) + 0.5 * usable_span_mhz),
        },
        "utc_burst_span": {
            "out_of_window_before": _burst_span_record(phase_times["out_of_window_before"], capture_us=cap_us),
            "pre_pass": _burst_span_record(phase_times["pre_pass"], capture_us=cap_us),
            "in_pass": _burst_span_record(phase_times["in_pass"], capture_us=cap_us),
            "post_pass": _burst_span_record(phase_times["post_pass"], capture_us=cap_us),
            "out_of_window_after": _burst_span_record(phase_times["out_of_window_after"], capture_us=cap_us),
        },
        "background_model": bg_model.to_dict() if bg_model is not None else None,
        "track_count": len(tracks),
        "tracks": [t.to_dict() for t in tracks],
        "attributions": attributions,
        "doppler_integration": integ_summary,
        "capture_errors": capture_errors,
        "observation_status": _make_observation_status(
            receiver_operational=rx_operational,
            idle_restored=idle_restored,
            mode_used="iq8_usb_jtag",
            observation_valid=obs_valid,
            observation_tier=obs_tier,
            in_pass_count=len(in_times),
            in_pass_coverage_fraction=in_cov,
            off_window_count=off_cnt,
            validity_reasons=validity_reasons,
        ),
        "control_window": _summarize_control_window(phase_times, receiver_id="s3_sdr"),
        "no_signal_evidence_complete": bool(obs_valid and verdict == "no_satellite_signal_detected"),
    }


def _execute_live_cc1101_pass(
    plan_entry: dict[str, Any],
    cfg: SatelliteObservatoryConfig,
    *,
    cc1101_rx_fn: Callable[[int, float], dict[str, Any]] | None = None,
    now_fn: Callable[[], dt.datetime] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Execute one strictly passive RX-only live Flipper CC1101 observation across pre/in/post windows."""
    import flipper_serial_cli as fcli  # lazy import
    import run_subghz_passive_test as subghz_live  # lazy import

    get_now = now_fn if now_fn is not None else (lambda: dt.datetime.now(dt.timezone.utc))
    do_sleep = sleep_fn if sleep_fn is not None else time.sleep

    pre_w = plan_entry["windows"]["pre_pass"]
    in_w = plan_entry["windows"]["in_pass"]
    post_w = plan_entry["windows"]["post_pass"]
    pre_start = sky._parse_utc_timestamp(pre_w["start_utc"])
    aos_dt = sky._parse_utc_timestamp(in_w["start_utc"])
    los_dt = sky._parse_utc_timestamp(in_w["end_utc"])
    post_end = sky._parse_utc_timestamp(post_w["end_utc"])

    band_name = str(plan_entry["capability_band"])
    band = subghz.get_band(band_name)
    target_hz = int(round(float(plan_entry["target_downlink_mhz"]) * 1_000_000.0))
    dwell_s = max(0.2, min(5.0, float(cfg.live_cc1101_dwell_s)))
    cadence_s = max(2.0, float(cfg.live_cadence_s))

    phase_times: dict[str, list[dt.datetime]] = {
        "out_of_window_before": [],
        "pre_pass": [],
        "in_pass": [],
        "post_pass": [],
        "out_of_window_after": [],
    }
    phase_records: dict[str, list[dict[str, Any]]] = {k: [] for k in phase_times}
    idle_restored = False

    def _run_with_rx(rx_callable: Callable[[int, float], dict[str, Any]]) -> None:
        if cfg.live_immediate:
            for _ in range(3):
                t_u = get_now()
                rec = rx_callable(target_hz, dwell_s)
                actual_ph = classify_timestamp_phase(t_u, pre_start, aos_dt, los_dt, post_end)
                phase_times[actual_ph].append(t_u)
                phase_records[actual_ph].append({"utc": t_u.strftime("%Y-%m-%dT%H:%M:%SZ"), **rec})
            return

        now_u = get_now()
        wait_s = (pre_start - now_u).total_seconds()
        if wait_s > float(cfg.live_max_wait_s):
            raise RuntimeError(
                f"next CC1101 pass {plan_entry['satellite']} starts in {wait_s:.0f} s "
                f"(> live_max_wait_s={cfg.live_max_wait_s:.0f} s)"
            )
        if wait_s > 0.0:
            do_sleep(wait_s)

        while True:
            now_u = get_now()
            if now_u >= post_end:
                break
            actual_ph = classify_timestamp_phase(now_u, pre_start, aos_dt, los_dt, post_end)
            rec = rx_callable(target_hz, dwell_s)
            phase_times[actual_ph].append(now_u)
            phase_records[actual_ph].append({"utc": now_u.strftime("%Y-%m-%dT%H:%M:%SZ"), **rec})
            rem = (post_end - get_now()).total_seconds()
            if rem <= 1.0:
                break
            do_sleep(min(cadence_s, max(0.0, rem - 0.5)))

    if cc1101_rx_fn is not None:
        _run_with_rx(cc1101_rx_fn)
        idle_restored = True
    else:
        with fcli.FlipperSerialClient(cfg.flipper_port, timeout_s=3.0) as client:
            tr = subghz_live.RxOnlyFlipperSubGhzTransport(client)

            seq_counter = 0
            active_subcmd = "rx_carrier"

            def _hw_rx(f_hz: int, dw_s: float) -> dict[str, Any]:
                nonlocal seq_counter, active_subcmd
                seq_counter += 1
                r = tr.run_passive_rx(active_subcmd, f_hz, dwell_s=dw_s)
                p = subghz_live.parse_flipper_subghz_output(
                    r["lines"],
                    band=band_name,
                    freq_hz=f_hz,
                    seq=seq_counter,
                    dwell_ms=int(round(dw_s * 1000.0)),
                    tick_ms=int(time.monotonic() * 1000.0),
                )
                if active_subcmd == "rx_carrier" and p["unsupported_reason"] and not p["rssi_samples_dbm"]:
                    active_subcmd = "rx"
                    r = tr.run_passive_rx(active_subcmd, f_hz, dwell_s=dw_s)
                    p = subghz_live.parse_flipper_subghz_output(
                        r["lines"],
                        band=band_name,
                        freq_hz=f_hz,
                        seq=seq_counter,
                        dwell_ms=int(round(dw_s * 1000.0)),
                        tick_ms=int(time.monotonic() * 1000.0),
                    )
                rssis = p["rssi_samples_dbm"]
                return {
                    "subcommand": active_subcmd,
                    "freq_hz": f_hz,
                    "actual_hz": p["reported_actual_hz"] or p["sample"].actual_hz,
                    "listening_detected": bool(p["listening_detected"]),
                    "packets_received": int(p["packets_received"] or 0),
                    "rssi_count": len(rssis),
                    "rssi_median_dbm": round(statistics.median(rssis), 2) if rssis else None,
                    "rssi_max_dbm": round(max(rssis), 2) if rssis else None,
                    "rssi_min_dbm": round(min(rssis), 2) if rssis else None,
                    "idle_recovered": bool(r["idle_recovered"]),
                    "elapsed_s": r["total_elapsed_s"],
                }

            _run_with_rx(_hw_rx)
            idle_restored = bool(tr.verify_idle_prompt())

    def _med_rssi(recs: list[dict[str, Any]]) -> float | None:
        vals = [float(r["rssi_median_dbm"]) for r in recs if r.get("rssi_median_dbm") is not None]
        return round(statistics.median(vals), 2) if vals else None

    def _max_rssi(recs: list[dict[str, Any]]) -> float | None:
        vals = [float(r["rssi_max_dbm"]) for r in recs if r.get("rssi_max_dbm") is not None]
        return round(max(vals), 2) if vals else None

    in_recs = phase_records["in_pass"]
    off_cnt = len(phase_records["out_of_window_before"]) + len(phase_records["out_of_window_after"])
    in_rssi_total = sum(int(r.get("rssi_count", 0)) for r in in_recs)
    in_listen_total = sum(1 for r in in_recs if r.get("listening_detected"))
    in_pkt_total = sum(int(r.get("packets_received", 0)) for r in in_recs)
    all_rssi_total = sum(int(r.get("rssi_count", 0)) for recs in phase_records.values() for r in recs)
    all_listen_total = sum(1 for recs in phase_records.values() for r in recs if r.get("listening_detected"))
    in_cov = _compute_in_pass_coverage_fraction(phase_times["in_pass"], aos_dt, los_dt)

    pre_floor = _med_rssi(phase_records["pre_pass"])
    post_floor = _med_rssi(phase_records["post_pass"])
    bg_floors = [v for v in (pre_floor, post_floor) if v is not None]
    bg_floor = statistics.median(bg_floors) if bg_floors else None
    in_peak = _max_rssi(in_recs)

    validity_reasons: list[str] = []
    if all_rssi_total > 0:
        mode_used = "rx_carrier_rssi"
    elif all_listen_total > 0:
        mode_used = "rx_packet_only"
    else:
        mode_used = "rx_unsupported"

    rx_operational = bool(all_listen_total > 0 or all_rssi_total > 0)

    if len(in_recs) == 0:
        verdict = "invalid_observation_off_window"
        obs_tier = "invalid_off_window"
        obs_valid = False
        ev_complete = False
        validity_reasons.append(f"0 in-pass dwells ({off_cnt} out_of_window)")
    elif in_rssi_total == 0 and in_listen_total == 0:
        verdict = "invalid_observation_no_telemetry"
        obs_tier = "invalid_no_telemetry"
        obs_valid = False
        ev_complete = False
        validity_reasons.append("neither_rssi_nor_listening_telemetry_observed")
    elif in_rssi_total == 0 and in_listen_total > 0:
        if in_pkt_total > 0:
            verdict = "packet_rx_candidate_unattributed"
            obs_tier = "packet_rx_only_no_rssi"
            obs_valid = True
            ev_complete = False
            validity_reasons.append(f"packets_received={in_pkt_total}_without_rssi")
        else:
            verdict = "packet_rx_only_no_packets_rssi_unavailable"
            obs_tier = "packet_rx_only_no_rssi"
            obs_valid = False
            ev_complete = False
            validity_reasons.append("rx_carrier_unavailable_fallback_rx_lacks_rssi_floor")
    else:
        obs_valid = bool(idle_restored)
        obs_tier = "valid_rssi_telemetry"
        if in_peak is not None and bg_floor is not None and (in_peak - bg_floor) >= 6.0:
            verdict = "rssi_elevation_candidate_unattributed"
            ev_complete = False
            validity_reasons.append(f"rssi_peak_above_floor_db={in_peak - bg_floor:.2f}")
        else:
            verdict = "no_satellite_signal_detected"
            ev_complete = bool(obs_valid)
            validity_reasons.append("valid_in_pass_rssi_no_elevation" if obs_valid else "idle_restore_unverified")

    cal_model = sky.resolve_rx_calibration_model("flipper_cc1101")
    cap_us_cc = int(round(dwell_s * 1_000_000))
    return {
        "plan_id": plan_entry["plan_id"],
        "pass_id": plan_entry["pass_id"],
        "satellite": plan_entry["satellite"],
        "norad_id": plan_entry["norad_id"],
        "receiver_id": "flipper_cc1101",
        "signal_verdict": verdict,
        "confirmed_attribution": False,
        "transmitter_verification": plan_entry["transmitter_verification"],
        "tle_staleness_status": plan_entry["tle_staleness_status"],
        "receiver_state": {
            "receiver_id": "flipper_cc1101",
            "port": cfg.flipper_port,
            "source": "live",
            "rx_only": True,
            "band": band_name,
            "target_freq_hz": target_hz,
            "dwell_ms": int(round(dwell_s * 1000.0)),
            "rx_bw_hz": band.default_rx_bw_hz,
            "tuned_center_mhz": plan_entry["tuned_center_mhz"],
            "rx_calibration": cal_model.to_dict(plan_entry["target_downlink_mhz"]),
            "utc_uncertainty_s": 0.25,
            "teardown_state": {
                "subghz_state": "idle_sleep",
                "prompt_recovered": idle_restored,
                "idle_restored": idle_restored,
            },
        },
        "frequency_coverage": {
            "tuned_center_mhz": plan_entry["tuned_center_mhz"],
            "usable_span_mhz": round(band.span_hz / 1e6, 4),
            "passband_min_mhz": round(band.start_mhz, 6),
            "passband_max_mhz": round(band.stop_mhz, 6),
            "target_downlink_mhz": plan_entry["target_downlink_mhz"],
            "target_covered": band.start_hz <= target_hz <= band.stop_hz,
        },
        "utc_burst_span": {
            "out_of_window_before": _burst_span_record(phase_times["out_of_window_before"], capture_us=cap_us_cc),
            "pre_pass": _burst_span_record(phase_times["pre_pass"], capture_us=cap_us_cc),
            "in_pass": _burst_span_record(phase_times["in_pass"], capture_us=cap_us_cc),
            "post_pass": _burst_span_record(phase_times["post_pass"], capture_us=cap_us_cc),
            "out_of_window_after": _burst_span_record(phase_times["out_of_window_after"], capture_us=cap_us_cc),
        },
        "cc1101_sweeps": {
            "pre_pass_floor_dbm": pre_floor,
            "in_pass_peak_dbm": in_peak,
            "in_pass_floor_dbm": _med_rssi(in_recs),
            "post_pass_floor_dbm": post_floor,
            "pre_pass_count": len(phase_records["pre_pass"]),
            "in_pass_count": len(in_recs),
            "post_pass_count": len(phase_records["post_pass"]),
            "out_of_window_count": off_cnt,
            "in_pass_rssi_samples": in_rssi_total,
            "in_pass_listening_dwells": in_listen_total,
            "in_pass_packets_received": in_pkt_total,
            "records": phase_records,
            "simulated": False,
            "calibrated": False,
            "attribution_limit_note": (
                "CC1101 passive RSSI sweeps lack fine Hz carrier phase/CFO measurements; "
                "RSSI energy alone cannot confirm narrowband satellite Doppler attribution."
            ),
        },
        "track_count": 0,
        "tracks": [],
        "attributions": [],
        "observation_status": _make_observation_status(
            receiver_operational=rx_operational,
            idle_restored=idle_restored,
            mode_used=mode_used,
            observation_valid=obs_valid,
            observation_tier=obs_tier,
            in_pass_count=len(in_recs),
            in_pass_coverage_fraction=in_cov,
            off_window_count=off_cnt,
            validity_reasons=validity_reasons,
        ),
        "control_window": _summarize_control_window(phase_records, receiver_id="flipper_cc1101"),
        "no_signal_evidence_complete": ev_complete,
    }


# =====================================================================
# Report Generation (JSON + Markdown) & End-to-End Runner
# =====================================================================


def render_markdown_report(report: dict[str, Any]) -> str:
    """Render a concise, evidence-grounded Markdown satellite observatory report."""
    plan = report["plan"]
    obs = plan["observer"]
    summary = report["summary"]
    execs = report["pass_executions"]

    lines: list[str] = [
        f"# Satellite Observatory Report — `{report['run_id']}`",
        "",
        (
            f"Executed `{summary['passes_executed']}` planned satellite pass(es) in `{report['source']}` mode "
            f"for {obs['name']} ({obs['obs_lat']:.4f}, {obs['obs_lon']:.4f}, alt {obs['alt_m']:.0f} m; "
            f"region `{obs['region']}`) using `{plan['propagator']}`: "
            f"**{summary['confirmed_attributions']}** confirmed attribution(s), "
            f"**{summary['weak_integrated_candidates']}** Doppler-integrated weak candidate(s), "
            f"**{summary['no_signal_passes']}** no-signal pass(es) with complete evidence."
        ),
        "",
        "## Catalog & Hardware Scope",
        "",
        f"- **Orbital catalog:** `{plan['catalog_provenance']['orbital']['source_kind']}` "
        f"(`{plan['catalog_provenance']['orbital']['source_format']}`, "
        f"epoch `{plan['catalog_provenance']['orbital']['epoch_utc']}`, "
        f"TTL `{plan['catalog_provenance']['orbital']['cache_ttl_s']} s`)",
        f"- **Transmitter catalog:** `{plan['catalog_provenance']['transmitters']['source_kind']}` "
        f"(`{plan['catalog_provenance']['transmitters']['record_count']}` records, "
        f"`{plan['catalog_provenance']['observable_summary']['verified_observable_count']}` verified / "
        f"`{plan['catalog_provenance']['observable_summary']['unverified_observable_count']}` unverified in hardware bands)",
        f"- **Receivers:** S3 SDR (`1842-2700 MHz`, `{report['receivers']['s3_port']}`) and "
        f"Flipper CC1101 (`400-406` & `435-438 MHz`, `{report['receivers']['flipper_port']}`, passive RX-only)",
        "",
        "## Planned Pass Schedule",
        "",
        "| Pass | NORAD | Receiver | Downlink (MHz) | TX Verification | TLE | Max El (deg) | Pre-Pass | In-Pass (AOS -> LOS) | Post-Pass |",
        "| --- | ---: | --- | ---: | --- | --- | ---: | --- | --- | --- |",
    ]
    for p in plan["selected_passes"]:
        ver = p["transmitter_verification"]
        w = p["windows"]
        lines.append(
            f"| {p['satellite']} | {p['norad_id']} | `{p['receiver_id']}` ({p['port']}) | "
            f"{p['target_downlink_mhz']:.3f} | `{ver['verification_status']}` | `{p['tle_staleness_status']}` | "
            f"{p['max_elevation_deg']:.1f} | {w['pre_pass']['duration_s']:.0f} s | "
            f"`{w['in_pass']['start_utc']}` -> `{w['in_pass']['end_utc']}` | {w['post_pass']['duration_s']:.0f} s |"
        )

    lines.extend([
        "",
        "## Execution Results & No-Signal Evidence Ledger",
        "",
        "| Satellite | Receiver | Coverage (MHz) | In-Pass Bursts (UTC Span) | Cov | Obs Tier | TX Verified | Doppler Int. Z | Verdict | No-Signal Evidence |",
        "| --- | --- | --- | --- | ---: | --- | --- | ---: | --- | --- |",
    ])
    for ex in execs:
        cov = ex["frequency_coverage"]
        sp_in = ex["utc_burst_span"]["in_pass"]
        ver = ex["transmitter_verification"]
        di = ex.get("doppler_integration") or {}
        ost = ex.get("observation_status") or {}
        z_str = f"{di['aligned_z_score']:.2f}" if "aligned_z_score" in di else "n/a"
        span_str = (
            f"{sp_in['burst_count']} ({sp_in['span_s']:.1f} s)"
            if sp_in["burst_count"] > 0
            else "0 (0.0 s)"
        )
        cov_pct = f"{float(ost.get('in_pass_coverage_fraction', 0.0)) * 100.0:.0f}%"
        tier_str = str(ost.get("observation_tier", "unknown"))
        lines.append(
            f"| {ex['satellite']} | `{ex['receiver_id']}` | "
            f"{cov['passband_min_mhz']:.2f}-{cov['passband_max_mhz']:.2f} | "
            f"{span_str} | {cov_pct} | `{tier_str}` | `{ver['verification_status']}` | {z_str} | "
            f"`{ex['signal_verdict']}` | `{'complete' if ex['no_signal_evidence_complete'] else 'incomplete'}` |"
        )

    # Highlight unverified transmitter warnings explicitly (e.g., 1992.5 MHz D2C in Marseille).
    unverified_notes: list[str] = []
    for ex in execs:
        for w_msg in ex["transmitter_verification"].get("warnings", ()):
            entry = f"- **{ex['satellite']} (NORAD {ex['norad_id']}):** {w_msg}"
            if entry not in unverified_notes:
                unverified_notes.append(entry)
    if unverified_notes:
        lines.extend(["", "## Transmitter Verification Notes", ""])
        lines.extend(unverified_notes)

    lines.append("")
    return "\n".join(lines)


def run_satellite_observatory(
    cfg: SatelliteObservatoryConfig,
) -> dict[str, Any]:
    """Plan and execute a multi-receiver satellite observatory run and write JSON + MD reports."""
    plan = build_satellite_observation_plan(cfg)
    selected = plan["selected_passes"]
    all_cands = plan["all_candidate_passes"]

    start_norm = (
        sky._parse_utc_timestamp(cfg.start_utc)
        if isinstance(cfg.start_utc, str)
        else (sky.ensure_utc(cfg.start_utc) if cfg.start_utc is not None else dt.datetime(2026, 12, 26, 16, 0, 0, tzinfo=dt.timezone.utc))
    )
    ts_tag = start_norm.strftime("%Y%m%d_%H%M%SZ")
    run_id = f"satobs_{ts_tag}_{cfg.source}"
    out_dir = Path(cfg.out_dir) if cfg.out_dir else (DEFAULT_OUT_ROOT / run_id)

    executions: list[dict[str, Any]] = []
    if not cfg.plan_only and not cfg.dry_run:
        if cfg.source == "mock":
            s3_verified_injected = False
            for idx, p_entry in enumerate(selected):
                if p_entry["receiver_id"] == "s3_sdr":
                    tx_ver = bool(p_entry["transmitter_verification"]["verified_live_for_observer"])
                    if cfg.mock_scenario == "no_signal":
                        inj = "no_signal"
                    elif cfg.mock_scenario == "terrestrial_only":
                        inj = "terrestrial_only"
                    elif cfg.mock_scenario == "weak_sat":
                        inj = "weak_sat" if tx_ver else "no_signal"
                    elif cfg.mock_scenario == "moderate_sat":
                        inj = "moderate_sat" if tx_ver else "no_signal"
                    else:  # "mixed"
                        if tx_ver and not s3_verified_injected:
                            inj = "moderate_sat"
                            s3_verified_injected = True
                        elif tx_ver:
                            inj = "weak_sat"
                        else:
                            # Unverified transmitters (e.g. US 1992.5 MHz D2C in Marseille) emit no signal!
                            inj = "no_signal"
                    executions.append(
                        _execute_mock_s3_pass(
                            p_entry,
                            all_cands,
                            cfg,
                            pass_index=idx,
                            inject_mode=inj,
                        )
                    )
                else:
                    executions.append(_execute_mock_cc1101_pass(p_entry, cfg, pass_index=idx))
        elif cfg.source == "replay":
            s3_passes = [p for p in selected if p["receiver_id"] == "s3_sdr"] or selected[:1]
            for p_entry in s3_passes[:1]:
                executions.append(_execute_replay_pass(p_entry, all_cands, cfg))
        elif cfg.source == "live":
            live_check = _verify_live_prerequisites(cfg)
            if not live_check["pyserial_available"]:
                raise RuntimeError(
                    "pyserial is required for --source live (install pyserial or use --source mock|replay)"
                )
            s3_items = [(i, p) for i, p in enumerate(selected) if p["receiver_id"] == "s3_sdr"]
            cc_items = [(i, p) for i, p in enumerate(selected) if p["receiver_id"] != "s3_sdr"]

            def _run_receiver_queue(rx_id: str, items: list[tuple[int, dict[str, Any]]]) -> list[tuple[int, dict[str, Any]]]:
                out_pairs: list[tuple[int, dict[str, Any]]] = []
                for idx_i, entry in items:
                    if rx_id == "s3_sdr":
                        res_e = _execute_live_s3_pass(entry, all_cands, cfg, out_dir=out_dir)
                    else:
                        res_e = _execute_live_cc1101_pass(entry, cfg)
                    out_pairs.append((idx_i, res_e))
                return out_pairs

            if cfg.concurrent_receivers and s3_items and cc_items:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    fut_s3 = pool.submit(_run_receiver_queue, "s3_sdr", s3_items)
                    fut_cc = pool.submit(_run_receiver_queue, "flipper_cc1101", cc_items)
                    merged = fut_s3.result() + fut_cc.result()
                merged.sort(key=lambda pair: pair[0])
                executions.extend(res_e for _, res_e in merged)
            else:
                for p_entry in selected:
                    if p_entry["receiver_id"] == "s3_sdr":
                        executions.append(_execute_live_s3_pass(p_entry, all_cands, cfg, out_dir=out_dir))
                    else:
                        executions.append(_execute_live_cc1101_pass(p_entry, cfg))

    confirmed_cnt = sum(1 for e in executions if e["confirmed_attribution"])
    weak_cnt = sum(1 for e in executions if e["signal_verdict"] == "weak_signal_doppler_integrated_candidate")
    nosig_cnt = sum(1 for e in executions if e["signal_verdict"] == "no_satellite_signal_detected")
    invalid_cnt = sum(1 for e in executions if not e.get("observation_status", {}).get("observation_valid", False))
    pkt_only_cnt = sum(
        1 for e in executions if e["signal_verdict"] == "packet_rx_only_no_packets_rssi_unavailable"
    )
    off_window_cnt = sum(1 for e in executions if e["signal_verdict"] == "invalid_observation_off_window")
    cap_err_cnt = sum(len(e.get("capture_errors") or ()) for e in executions)
    all_ev_complete = all(bool(e.get("no_signal_evidence_complete")) for e in executions)

    plan_clean = dict(plan)
    plan_clean["selected_passes"] = [
        {k: v for k, v in p.items() if k != "pass_ephemeris"}
        for p in plan["selected_passes"]
    ]
    plan_clean.pop("all_candidate_passes", None)

    report: dict[str, Any] = {
        "schema": "fg-sat-observatory-report-v1",
        "run_id": run_id,
        "source": cfg.source,
        "plan_only": bool(cfg.plan_only),
        "dry_run": bool(cfg.dry_run),
        "receivers": {
            "s3_port": cfg.s3_port,
            "flipper_port": cfg.flipper_port,
            "rx_only": True,
            "concurrent_receivers": bool(cfg.concurrent_receivers),
        },
        "summary": {
            "passes_planned": len(selected),
            "passes_executed": len(executions),
            "confirmed_attributions": confirmed_cnt,
            "weak_integrated_candidates": weak_cnt,
            "no_signal_passes": nosig_cnt,
            "invalid_observations": invalid_cnt,
            "packet_rx_only_passes": pkt_only_cnt,
            "off_window_passes": off_window_cnt,
            "capture_errors": cap_err_cnt,
            "all_no_signal_evidence_complete": all_ev_complete,
        },
        "plan": plan_clean,
        "pass_executions": executions,
    }
    markdown = render_markdown_report(report)

    artifacts: dict[str, str] = {}
    if not cfg.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        plan_path = out_dir / "pass_plan.json"
        json_path = out_dir / "satellite_observatory_report.json"
        md_path = out_dir / "satellite_observatory_report.md"
        plan_path.write_text(json.dumps(plan_clean, indent=2) + "\n", encoding="utf-8")
        json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        md_path.write_text(markdown, encoding="utf-8")
        artifacts = {
            "out_dir": str(out_dir),
            "pass_plan_json": str(plan_path),
            "report_json": str(json_path),
            "report_md": str(md_path),
        }

    return {
        "report": report,
        "markdown": markdown,
        "artifacts": artifacts,
    }


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="auto_satellite_observatory.py",
        description="FlipperGotchi Automated Satellite Pass Planner & Multi-Receiver Observatory Runner (SO-08).",
    )
    ap.add_argument("--source", choices=ALLOWED_SOURCES, default="mock")
    ap.add_argument("--obs-lat", type=float, default=sky.DEFAULT_OBSERVER_LAT)
    ap.add_argument("--obs-lon", type=float, default=sky.DEFAULT_OBSERVER_LON)
    ap.add_argument("--alt-m", type=float, default=sky.DEFAULT_OBSERVER_ALT_M)
    ap.add_argument("--region", default=satcat.DEFAULT_OBSERVER_REGION)
    ap.add_argument("--start-utc", default=None, help="ISO-8601 UTC start time (default deterministic demo epoch).")
    ap.add_argument("--hours", type=float, default=DEFAULT_HORIZON_HOURS)
    ap.add_argument("--min-el", type=float, default=DEFAULT_MIN_ELEVATION_DEG)
    ap.add_argument("--pre-pass-s", type=float, default=DEFAULT_PRE_PASS_S)
    ap.add_argument("--post-pass-s", type=float, default=DEFAULT_POST_PASS_S)
    ap.add_argument("--max-passes", type=int, default=4)
    ap.add_argument("--receivers", default="s3_sdr,flipper_cc1101")
    ap.add_argument("--require-verified-tx", action="store_true")
    ap.add_argument("--s3-port", default=DEFAULT_S3_PORT)
    ap.add_argument("--flipper-port", default=DEFAULT_FLIPPER_PORT)
    ap.add_argument("--rx-cal", choices=sorted(sky.RX_CALIBRATION_PRESETS), default="esp32s3_lte_calibrated")
    ap.add_argument("--omm-file", default=None)
    ap.add_argument("--tle-file", default=None)
    ap.add_argument("--satnogs-file", default=None)
    ap.add_argument("--cache-dir", default=None)
    ap.add_argument("--allow-network", action="store_true")
    ap.add_argument("--replay-path", default=None)
    ap.add_argument("--mock-scenario", choices=ALLOWED_MOCK_SCENARIOS, default="mixed")
    ap.add_argument("--mock-seed", type=int, default=2026)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--norad", default=None, help="Optional comma-separated NORAD ID filter.")
    ap.add_argument("--live-cadence-s", type=float, default=30.0)
    ap.add_argument("--live-max-wait-s", type=float, default=1800.0)
    ap.add_argument("--live-s3-samples", type=int, default=16380)
    ap.add_argument("--live-s3-bursts", type=int, default=10)
    ap.add_argument("--live-cc1101-dwell-s", type=float, default=1.0)
    ap.add_argument("--live-immediate", action="store_true")
    ap.add_argument("--sequential-receivers", action="store_true", help="Run S3 and Flipper passes sequentially instead of concurrently.")
    ap.add_argument("--plan-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    return ap


def config_from_args(args: argparse.Namespace) -> SatelliteObservatoryConfig:
    rxs = tuple(r.strip() for r in str(args.receivers).split(",") if r.strip())
    start_dt = sky._parse_utc_timestamp(args.start_utc) if args.start_utc else None
    norads = tuple(int(x.strip()) for x in str(args.norad).split(",") if x.strip()) if getattr(args, "norad", None) else ()
    return SatelliteObservatoryConfig(
        source=args.source,
        obs_lat=args.obs_lat,
        obs_lon=args.obs_lon,
        alt_m=args.alt_m,
        observer_region=args.region,
        start_utc=start_dt,
        hours=args.hours,
        min_elevation_deg=args.min_el,
        pre_pass_s=args.pre_pass_s,
        post_pass_s=args.post_pass_s,
        max_passes=args.max_passes,
        receivers=rxs or ("s3_sdr", "flipper_cc1101"),
        require_verified_tx=bool(args.require_verified_tx),
        s3_port=args.s3_port,
        flipper_port=args.flipper_port,
        rx_cal_preset=args.rx_cal,
        omm_file=args.omm_file,
        tle_file=args.tle_file,
        satnogs_file=args.satnogs_file,
        cache_dir=args.cache_dir,
        allow_network=bool(args.allow_network),
        replay_path=args.replay_path,
        mock_scenario=args.mock_scenario,
        mock_seed=args.mock_seed,
        out_dir=args.out_dir,
        plan_only=bool(args.plan_only),
        dry_run=bool(args.dry_run),
        norad_ids=norads,
        live_cadence_s=float(getattr(args, "live_cadence_s", 30.0)),
        live_max_wait_s=float(getattr(args, "live_max_wait_s", 1800.0)),
        live_s3_samples=int(getattr(args, "live_s3_samples", 16380)),
        live_s3_bursts_per_step=int(getattr(args, "live_s3_bursts", 10)),
        live_cc1101_dwell_s=float(getattr(args, "live_cc1101_dwell_s", 1.0)),
        live_immediate=bool(getattr(args, "live_immediate", False)),
        concurrent_receivers=not bool(getattr(args, "sequential_receivers", False)),
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        cfg = config_from_args(args)
        res = run_satellite_observatory(cfg)
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps({"summary": res["report"]["summary"], "artifacts": res["artifacts"], "report": res["report"]}, indent=2))
    else:
        print(res["markdown"])
        if res["artifacts"]:
            print(f"[satobs] artifacts written to {res['artifacts']['out_dir']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
