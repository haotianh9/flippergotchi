#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline Flipper Sub-GHz (CC1101) passive observation parser, model & audit.

Stdlib-only host companion for ``firmware/flipper_app/services/subghz_obs.{h,c}``.
Provides:

1. Exact definitions for the four passive Sub-GHz observation bands (§7.2 / §9.6):
   - ``radiosonde_400``:  400.00–406.00 MHz
   - ``ism_433``:         433.05–434.79 MHz
   - ``amateur_sat_435``: 435.00–438.00 MHz
   - ``ism_868_eu``:      868.00–868.60 MHz
2. Parsers and formatters for both text (``FGSUBGHZ SAMPLE/SWEEP``) and JSONL
   (``fgsubghz_sample`` / ``fgsubghz_sweep``) telemetry records.
3. Deterministic synthetic CC1101 reference-signal sweep generation (explicitly
   stamped ``"simulated": true``, ``"calibrated": false``) for testing relative
   power accuracy, frequency resolution, and multi-sweep repeatability offline.
4. Static RX-only safety audit verifying ``subghz_obs.{h,c}`` contain zero TX
   HAL calls, restore ``idle`` + ``sleep`` cleanly, and remain compile-gated
   out of ``public_release`` FAP binaries.

Usage:
    python -B analysis/subghz_passive_obs.py --selftest
    python -B analysis/subghz_passive_obs.py --audit-c
    python -B analysis/subghz_passive_obs.py --demo-sweep ism_433 --repeats 10
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import statistics
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]

SUBGHZ_MIN_STEP_HZ = 5_000
SUBGHZ_MAX_STEP_HZ = 1_000_000
SUBGHZ_MIN_DWELL_MS = 2
SUBGHZ_MAX_DWELL_MS = 500
SUBGHZ_MAX_BINS_PER_SWEEP = 256
SUBGHZ_RSSI_MIN_DBM = -140.0
SUBGHZ_RSSI_MAX_DBM = 20.0

FORBIDDEN_TX_IDENTIFIERS: tuple[str, ...] = (
    "furi_hal_subghz_tx",
    "furi_hal_subghz_start_async_tx",
    "furi_hal_subghz_stop_async_tx",
    "furi_hal_subghz_is_async_tx_complete",
    "furi_hal_subghz_write_packet",
    "furi_hal_subghz_load_patable",
    "furi_hal_subghz_flush_tx",
    "furi_hal_subghz_set_async_mirror_pin",
    "subghz_devices_set_tx",
    "subghz_devices_start_async_tx",
    "subghz_devices_stop_async_tx",
    "subghz_devices_is_async_complete_tx",
    "subghz_devices_write_packet",
    "subghz_devices_flush_tx",
    "subghz_devices_set_async_mirror_pin",
)


@dataclass(frozen=True)
class SubGhzBand:
    name: str
    label: str
    start_hz: int
    stop_hz: int
    default_step_hz: int
    default_dwell_ms: int
    default_rx_bw_hz: int

    @property
    def start_mhz(self) -> float:
        return self.start_hz / 1e6

    @property
    def stop_mhz(self) -> float:
        return self.stop_hz / 1e6

    @property
    def span_hz(self) -> int:
        return self.stop_hz - self.start_hz


SUBGHZ_BANDS: dict[str, SubGhzBand] = {
    "radiosonde_400": SubGhzBand(
        name="radiosonde_400",
        label="400-406 MHz Radiosonde",
        start_hz=400_000_000,
        stop_hz=406_000_000,
        default_step_hz=25_000,
        default_dwell_ms=10,
        default_rx_bw_hz=58_000,
    ),
    "ism_433": SubGhzBand(
        name="ism_433",
        label="433.05-434.79 MHz ISM",
        start_hz=433_050_000,
        stop_hz=434_790_000,
        default_step_hz=25_000,
        default_dwell_ms=10,
        default_rx_bw_hz=65_000,
    ),
    "amateur_sat_435": SubGhzBand(
        name="amateur_sat_435",
        label="435-438 MHz Amateur Sat",
        start_hz=435_000_000,
        stop_hz=438_000_000,
        default_step_hz=25_000,
        default_dwell_ms=10,
        default_rx_bw_hz=58_000,
    ),
    "ism_868_eu": SubGhzBand(
        name="ism_868_eu",
        label="868.0-868.6 MHz EU ISM",
        start_hz=868_000_000,
        stop_hz=868_600_000,
        default_step_hz=25_000,
        default_dwell_ms=10,
        default_rx_bw_hz=65_000,
    ),
}


@dataclass(frozen=True)
class ReferenceTone:
    freq_hz: int
    power_dbm: float
    bandwidth_hz: float = 12_500.0
    label: str = "ref_carrier"


@dataclass(frozen=True)
class SubGhzSampleRecord:
    seq: int
    band: str
    freq_hz: int
    actual_hz: int
    rssi_dbm: float
    rssi_min_dbm: float
    rssi_max_dbm: float
    lqi: int
    dwell_ms: int
    samples: int
    valid: bool
    tick_ms: int
    rx_only: bool = True

    def to_text(self) -> str:
        rssi_c = int(round(self.rssi_dbm * 100.0))
        min_c = int(round(self.rssi_min_dbm * 100.0))
        max_c = int(round(self.rssi_max_dbm * 100.0))
        return (
            f"FGSUBGHZ SAMPLE SEQ:{self.seq} BAND:{self.band} "
            f"FREQ:{self.freq_hz} ACTUAL:{self.actual_hz} "
            f"RSSI_CDBM:{rssi_c} MIN_CDBM:{min_c} MAX_CDBM:{max_c} "
            f"LQI:{self.lqi} DWELL_MS:{self.dwell_ms} N:{self.samples} "
            f"VALID:{1 if self.valid else 0} TICK:{self.tick_ms} "
            f"RX_ONLY:{1 if self.rx_only else 0}"
        )

    def to_jsonl(self) -> str:
        payload = {
            "type": "fgsubghz_sample",
            "rx_only": self.rx_only,
            "seq": self.seq,
            "band": self.band,
            "freq_hz": self.freq_hz,
            "actual_hz": self.actual_hz,
            "rssi_dbm": round(self.rssi_dbm, 2),
            "rssi_min_dbm": round(self.rssi_min_dbm, 2),
            "rssi_max_dbm": round(self.rssi_max_dbm, 2),
            "lqi": self.lqi,
            "dwell_ms": self.dwell_ms,
            "samples": self.samples,
            "valid": self.valid,
            "tick_ms": self.tick_ms,
        }
        return json.dumps(payload, separators=(",", ":"))


@dataclass(frozen=True)
class SubGhzSweepSummaryRecord:
    seq: int
    band: str
    start_hz: int
    stop_hz: int
    step_hz: int
    bins: int
    valid_bins: int
    invalid_bins: int
    peak_freq_hz: int
    peak_rssi_dbm: float
    noise_floor_dbm: float
    elapsed_ms: int
    canceled: bool = False
    rx_only: bool = True

    def to_text(self) -> str:
        peak_c = int(round(self.peak_rssi_dbm * 100.0))
        floor_c = int(round(self.noise_floor_dbm * 100.0))
        return (
            f"FGSUBGHZ SWEEP SEQ:{self.seq} BAND:{self.band} "
            f"START:{self.start_hz} STOP:{self.stop_hz} STEP:{self.step_hz} "
            f"BINS:{self.bins} VALID_BINS:{self.valid_bins} "
            f"INVALID_BINS:{self.invalid_bins} PEAK_HZ:{self.peak_freq_hz} "
            f"PEAK_CDBM:{peak_c} FLOOR_CDBM:{floor_c} "
            f"ELAPSED_MS:{self.elapsed_ms} CANCELED:{1 if self.canceled else 0} "
            f"RX_ONLY:{1 if self.rx_only else 0}"
        )

    def to_jsonl(self) -> str:
        payload = {
            "type": "fgsubghz_sweep",
            "rx_only": self.rx_only,
            "seq": self.seq,
            "band": self.band,
            "start_hz": self.start_hz,
            "stop_hz": self.stop_hz,
            "step_hz": self.step_hz,
            "bins": self.bins,
            "valid_bins": self.valid_bins,
            "invalid_bins": self.invalid_bins,
            "peak_freq_hz": self.peak_freq_hz,
            "peak_rssi_dbm": round(self.peak_rssi_dbm, 2),
            "noise_floor_dbm": round(self.noise_floor_dbm, 2),
            "elapsed_ms": self.elapsed_ms,
            "canceled": self.canceled,
        }
        return json.dumps(payload, separators=(",", ":"))


def get_band(name: str) -> SubGhzBand:
    if name not in SUBGHZ_BANDS:
        raise ValueError(f"unknown Sub-GHz band: {name!r}")
    return SUBGHZ_BANDS[name]


def validate_frequency_hz(freq_hz: int, band: str | None = None) -> bool:
    """Validate whether ``freq_hz`` falls inside the specified (or any) passive band."""
    if band is not None:
        spec = get_band(band)
        return spec.start_hz <= freq_hz <= spec.stop_hz
    return any(spec.start_hz <= freq_hz <= spec.stop_hz for spec in SUBGHZ_BANDS.values())


def compute_sweep_frequencies(
    band_name: str,
    *,
    start_hz: int | None = None,
    stop_hz: int | None = None,
    step_hz: int | None = None,
) -> list[int]:
    """Compute bounded sweep bin center frequencies matching ``subghz_obs.c``."""
    spec = get_band(band_name)
    lo = spec.start_hz if start_hz is None else int(start_hz)
    hi = spec.stop_hz if stop_hz is None else int(stop_hz)
    step = spec.default_step_hz if step_hz is None else int(step_hz)

    if lo > hi:
        raise ValueError(f"start_hz ({lo}) > stop_hz ({hi})")
    if not (spec.start_hz <= lo <= spec.stop_hz and spec.start_hz <= hi <= spec.stop_hz):
        raise ValueError(f"sweep range [{lo}, {hi}] outside band {band_name} [{spec.start_hz}, {spec.stop_hz}]")
    if not (SUBGHZ_MIN_STEP_HZ <= step <= SUBGHZ_MAX_STEP_HZ):
        raise ValueError(f"step_hz {step} outside [{SUBGHZ_MIN_STEP_HZ}, {SUBGHZ_MAX_STEP_HZ}]")

    bins = ((hi - lo) // step) + 1
    if bins > SUBGHZ_MAX_BINS_PER_SWEEP:
        raise ValueError(f"sweep requires {bins} bins > cap {SUBGHZ_MAX_BINS_PER_SWEEP}")
    return [min(hi, lo + idx * step) for idx in range(bins)]


_KV_TOKEN_RE = re.compile(r"([A-Z0-9_]+):([^\s]+)")


def parse_fgsubghz_line(
    line: str,
) -> SubGhzSampleRecord | SubGhzSweepSummaryRecord | None:
    """Parse one ``FGSUBGHZ`` text line or JSONL record. Returns None if unrelated."""
    text = line.strip()
    if not text:
        return None

    # 1. JSONL form.
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            return None
        if not isinstance(obj, dict):
            return None
        rec_type = obj.get("type")
        if rec_type == "fgsubghz_sample":
            if obj.get("rx_only") is not True:
                raise ValueError("fgsubghz_sample must declare rx_only=true")
            return SubGhzSampleRecord(
                seq=int(obj["seq"]),
                band=str(obj["band"]),
                freq_hz=int(obj["freq_hz"]),
                actual_hz=int(obj["actual_hz"]),
                rssi_dbm=float(obj["rssi_dbm"]),
                rssi_min_dbm=float(obj["rssi_min_dbm"]),
                rssi_max_dbm=float(obj["rssi_max_dbm"]),
                lqi=int(obj["lqi"]),
                dwell_ms=int(obj["dwell_ms"]),
                samples=int(obj["samples"]),
                valid=bool(obj["valid"]),
                tick_ms=int(obj["tick_ms"]),
                rx_only=True,
            )
        if rec_type == "fgsubghz_sweep":
            if obj.get("rx_only") is not True:
                raise ValueError("fgsubghz_sweep must declare rx_only=true")
            return SubGhzSweepSummaryRecord(
                seq=int(obj["seq"]),
                band=str(obj["band"]),
                start_hz=int(obj["start_hz"]),
                stop_hz=int(obj["stop_hz"]),
                step_hz=int(obj["step_hz"]),
                bins=int(obj["bins"]),
                valid_bins=int(obj["valid_bins"]),
                invalid_bins=int(obj["invalid_bins"]),
                peak_freq_hz=int(obj["peak_freq_hz"]),
                peak_rssi_dbm=float(obj["peak_rssi_dbm"]),
                noise_floor_dbm=float(obj["noise_floor_dbm"]),
                elapsed_ms=int(obj["elapsed_ms"]),
                canceled=bool(obj.get("canceled", False)),
                rx_only=True,
            )
        return None

    # 2. Text line form (tolerates leading UART/log prefixes before FGSUBGHZ).
    marker_idx = text.find("FGSUBGHZ ")
    if marker_idx < 0:
        return None
    if marker_idx > 0 and (text[marker_idx - 1].isupper() or text[marker_idx - 1] == "_"):
        return None

    body = text[marker_idx:]
    parts = body.split()
    if len(parts) < 3:
        raise ValueError(f"truncated FGSUBGHZ record: {body!r}")
    kind = parts[1]
    kv = {m.group(1): m.group(2) for m in _KV_TOKEN_RE.finditer(" ".join(parts[2:]))}

    if kv.get("RX_ONLY") != "1":
        raise ValueError(f"FGSUBGHZ record missing RX_ONLY:1: {body!r}")

    if kind == "SAMPLE":
        required = (
            "SEQ", "BAND", "FREQ", "ACTUAL", "RSSI_CDBM", "MIN_CDBM",
            "MAX_CDBM", "LQI", "DWELL_MS", "N", "VALID", "TICK",
        )
        missing = [k for k in required if k not in kv]
        if missing:
            raise ValueError(f"FGSUBGHZ SAMPLE missing keys {missing}")
        return SubGhzSampleRecord(
            seq=int(kv["SEQ"]),
            band=kv["BAND"],
            freq_hz=int(kv["FREQ"]),
            actual_hz=int(kv["ACTUAL"]),
            rssi_dbm=int(kv["RSSI_CDBM"]) / 100.0,
            rssi_min_dbm=int(kv["MIN_CDBM"]) / 100.0,
            rssi_max_dbm=int(kv["MAX_CDBM"]) / 100.0,
            lqi=int(kv["LQI"]),
            dwell_ms=int(kv["DWELL_MS"]),
            samples=int(kv["N"]),
            valid=kv["VALID"] == "1",
            tick_ms=int(kv["TICK"]),
            rx_only=True,
        )

    if kind == "SWEEP":
        required = (
            "SEQ", "BAND", "START", "STOP", "STEP", "BINS", "VALID_BINS",
            "INVALID_BINS", "PEAK_HZ", "PEAK_CDBM", "FLOOR_CDBM", "ELAPSED_MS",
        )
        missing = [k for k in required if k not in kv]
        if missing:
            raise ValueError(f"FGSUBGHZ SWEEP missing keys {missing}")
        return SubGhzSweepSummaryRecord(
            seq=int(kv["SEQ"]),
            band=kv["BAND"],
            start_hz=int(kv["START"]),
            stop_hz=int(kv["STOP"]),
            step_hz=int(kv["STEP"]),
            bins=int(kv["BINS"]),
            valid_bins=int(kv["VALID_BINS"]),
            invalid_bins=int(kv["INVALID_BINS"]),
            peak_freq_hz=int(kv["PEAK_HZ"]),
            peak_rssi_dbm=int(kv["PEAK_CDBM"]) / 100.0,
            noise_floor_dbm=int(kv["FLOOR_CDBM"]) / 100.0,
            elapsed_ms=int(kv["ELAPSED_MS"]),
            canceled=kv.get("CANCELED", "0") == "1",
            rx_only=True,
        )

    raise ValueError(f"unknown FGSUBGHZ record kind: {kind!r}")


def parse_fgsubghz_stream(lines: Iterable[str]) -> dict[str, Any]:
    """Parse a stream of text/JSONL lines into samples, sweeps, and errors."""
    samples: list[SubGhzSampleRecord] = []
    sweeps: list[SubGhzSweepSummaryRecord] = []
    errors: list[dict[str, Any]] = []
    for line_no, raw in enumerate(lines, start=1):
        try:
            rec = parse_fgsubghz_line(raw)
        except (ValueError, KeyError, TypeError) as exc:
            errors.append({"line": line_no, "error": str(exc), "raw": raw.strip()})
            continue
        if isinstance(rec, SubGhzSampleRecord):
            samples.append(rec)
        elif isinstance(rec, SubGhzSweepSummaryRecord):
            sweeps.append(rec)
    return {"samples": samples, "sweeps": sweeps, "errors": errors}


def _dbm_to_mw(dbm: float) -> float:
    return 10.0 ** (dbm / 10.0)


def _mw_to_dbm(mw: float) -> float:
    return 10.0 * math.log10(max(mw, 1e-18))


def _quantize_db(value_dbm: float, step_db: float) -> float:
    if step_db <= 0.0:
        return value_dbm
    return round(value_dbm / step_db) * step_db


def _cc1101_pll_actual_hz(freq_hz: int, xtal_hz: float = 26_000_000.0) -> int:
    """Model CC1101 24-bit FREQ synthesizer quantization (~396.7 Hz step)."""
    step = xtal_hz / float(1 << 16)
    word = int(round(freq_hz / step))
    return int(round(word * step))


def generate_synthetic_sweep(
    band_name: str,
    tones: Iterable[ReferenceTone],
    *,
    start_hz: int | None = None,
    stop_hz: int | None = None,
    step_hz: int | None = None,
    dwell_ms: int | None = None,
    avg_samples: int = 4,
    noise_floor_dbm: float = -104.0,
    noise_std_db: float = 1.1,
    rx_bw_hz: int | None = None,
    rssi_quant_db: float = 0.5,
    uncalibrated_offset_db: float = 0.0,
    invalid_bin_indices: frozenset[int] = frozenset(),
    seed: int = 0,
    seq_start: int = 1,
) -> dict[str, Any]:
    """Generate one deterministic synthetic CC1101 passive sweep (SIMULATED).

    Combines a Gaussian IF selectivity filter with CC1101 PLL quantization,
    per-sample thermal noise, and 0.5 dB RSSI quantization. Output is stamped
    ``simulated=True`` and ``calibrated=False``.
    """
    spec = get_band(band_name)
    freqs = compute_sweep_frequencies(
        band_name, start_hz=start_hz, stop_hz=stop_hz, step_hz=step_hz
    )
    eff_step = spec.default_step_hz if step_hz is None else int(step_hz)
    eff_dwell = spec.default_dwell_ms if dwell_ms is None else int(dwell_ms)
    eff_bw = float(spec.default_rx_bw_hz if rx_bw_hz is None else rx_bw_hz)
    sigma_hz = max(eff_bw / 2.35482, 1.0)  # FWHM == rx_bw_hz
    tone_list = list(tones)
    rng = random.Random(seed)

    samples: list[SubGhzSampleRecord] = []
    valid_rssis: list[float] = []
    peak_hz = 0
    peak_rssi = SUBGHZ_RSSI_MIN_DBM
    tick_ms = 1_000
    seq = seq_start

    noise_mw = _dbm_to_mw(noise_floor_dbm)
    for idx, freq_hz in enumerate(freqs):
        actual_hz = _cc1101_pll_actual_hz(freq_hz)
        if idx in invalid_bin_indices:
            rec = SubGhzSampleRecord(
                seq=seq,
                band=band_name,
                freq_hz=freq_hz,
                actual_hz=actual_hz,
                rssi_dbm=SUBGHZ_RSSI_MIN_DBM,
                rssi_min_dbm=SUBGHZ_RSSI_MIN_DBM,
                rssi_max_dbm=SUBGHZ_RSSI_MIN_DBM,
                lqi=0,
                dwell_ms=eff_dwell,
                samples=0,
                valid=False,
                tick_ms=tick_ms,
                rx_only=True,
            )
            samples.append(rec)
            seq += 1
            tick_ms += eff_dwell + 1
            continue

        total_mw = noise_mw
        for tone in tone_list:
            df = float(actual_hz - tone.freq_hz)
            # Gaussian IF selectivity with realistic CC1101 adjacent-channel floor (-55 dB).
            selectivity = max(math.exp(-0.5 * (df / sigma_hz) ** 2), 10.0 ** (-5.5))
            total_mw += _dbm_to_mw(tone.power_dbm) * selectivity

        true_bin_dbm = _mw_to_dbm(total_mw) + uncalibrated_offset_db
        draws: list[float] = []
        for _ in range(max(1, avg_samples)):
            noisy = true_bin_dbm + rng.gauss(0.0, noise_std_db)
            clamped = max(SUBGHZ_RSSI_MIN_DBM, min(SUBGHZ_RSSI_MAX_DBM, noisy))
            draws.append(_quantize_db(clamped, rssi_quant_db))

        mean_dbm = round(statistics.fmean(draws), 2)
        min_dbm = round(min(draws), 2)
        max_dbm = round(max(draws), 2)
        snr_est = max(0.0, mean_dbm - (noise_floor_dbm + uncalibrated_offset_db))
        lqi = max(0, min(127, int(round(max(0.0, 96.0 - 2.0 * snr_est)))))

        rec = SubGhzSampleRecord(
            seq=seq,
            band=band_name,
            freq_hz=freq_hz,
            actual_hz=actual_hz,
            rssi_dbm=mean_dbm,
            rssi_min_dbm=min_dbm,
            rssi_max_dbm=max_dbm,
            lqi=lqi,
            dwell_ms=eff_dwell,
            samples=max(1, avg_samples),
            valid=True,
            tick_ms=tick_ms,
            rx_only=True,
        )
        samples.append(rec)
        valid_rssis.append(mean_dbm)
        if len(valid_rssis) == 1 or mean_dbm > peak_rssi:
            peak_rssi = mean_dbm
            peak_hz = actual_hz
        seq += 1
        tick_ms += eff_dwell + 1

    floor_dbm = round(statistics.median(valid_rssis), 2) if valid_rssis else SUBGHZ_RSSI_MIN_DBM
    elapsed_ms = len(freqs) * (eff_dwell + 1)
    summary = SubGhzSweepSummaryRecord(
        seq=seq,
        band=band_name,
        start_hz=freqs[0],
        stop_hz=freqs[-1],
        step_hz=eff_step,
        bins=len(freqs),
        valid_bins=len(valid_rssis),
        invalid_bins=len(freqs) - len(valid_rssis),
        peak_freq_hz=peak_hz,
        peak_rssi_dbm=round(peak_rssi, 2),
        noise_floor_dbm=floor_dbm,
        elapsed_ms=elapsed_ms,
        canceled=False,
        rx_only=True,
    )
    return {
        "simulated": True,
        "calibrated": False,
        "rx_only": True,
        "band": band_name,
        "step_hz": eff_step,
        "rx_bw_hz": int(eff_bw),
        "samples": samples,
        "summary": summary,
        "text_lines": [s.to_text() for s in samples] + [summary.to_text()],
        "jsonl_lines": [s.to_jsonl() for s in samples] + [summary.to_jsonl()],
    }


def evaluate_reference_sweep(
    samples: list[SubGhzSampleRecord],
    expected_tones: list[ReferenceTone],
    *,
    detection_margin_db: float = 8.0,
    search_window_hz: int | None = None,
) -> dict[str, Any]:
    """Evaluate relative power accuracy, frequency resolution, and detection on one sweep."""
    valid = [s for s in samples if s.valid]
    if not valid:
        return {
            "valid_bins": 0,
            "invalid_bins": len(samples),
            "noise_floor_dbm": None,
            "step_hz": None,
            "detected_peaks": [],
            "tone_matches": [],
            "relative_power_errors_db": [],
            "max_relative_power_error_db": None,
            "max_freq_error_hz": None,
            "all_tones_detected": False,
        }

    ordered = sorted(valid, key=lambda s: s.freq_hz)
    steps = [
        ordered[i + 1].freq_hz - ordered[i].freq_hz
        for i in range(len(ordered) - 1)
        if ordered[i + 1].freq_hz > ordered[i].freq_hz
    ]
    step_hz = int(min(steps)) if steps else 0
    window_hz = search_window_hz if search_window_hz is not None else max(step_hz * 3, 75_000)

    rssis = sorted(s.rssi_dbm for s in ordered)
    # 25th-percentile floor resists upward bias when multiple tones occupy a narrow band.
    q25_idx = max(0, int(0.25 * (len(rssis) - 1)))
    noise_floor_dbm = round(rssis[q25_idx], 3)
    threshold_dbm = noise_floor_dbm + detection_margin_db

    # Local maxima above noise floor + detection margin.
    detected_peaks: list[dict[str, Any]] = []
    for i, rec in enumerate(ordered):
        if rec.rssi_dbm < threshold_dbm:
            continue
        left_ok = (i == 0) or (rec.rssi_dbm >= ordered[i - 1].rssi_dbm)
        right_ok = (i == len(ordered) - 1) or (rec.rssi_dbm > ordered[i + 1].rssi_dbm)
        if left_ok and right_ok:
            detected_peaks.append({
                "freq_hz": rec.actual_hz or rec.freq_hz,
                "nominal_freq_hz": rec.freq_hz,
                "rssi_dbm": rec.rssi_dbm,
                "snr_est_db": round(rec.rssi_dbm - noise_floor_dbm, 2),
            })

    tone_matches: list[dict[str, Any]] = []
    for tone in expected_tones:
        nearby = [s for s in ordered if abs(s.freq_hz - tone.freq_hz) <= window_hz]
        if not nearby:
            tone_matches.append({
                "label": tone.label,
                "expected_freq_hz": tone.freq_hz,
                "expected_power_dbm": tone.power_dbm,
                "detected": False,
                "measured_freq_hz": None,
                "measured_rssi_dbm": None,
                "freq_error_hz": None,
                "abs_power_error_db": None,
            })
            continue
        best = max(nearby, key=lambda s: s.rssi_dbm)
        detected = best.rssi_dbm >= threshold_dbm
        meas_f = best.actual_hz or best.freq_hz
        tone_matches.append({
            "label": tone.label,
            "expected_freq_hz": tone.freq_hz,
            "expected_power_dbm": tone.power_dbm,
            "detected": detected,
            "measured_freq_hz": meas_f,
            "measured_rssi_dbm": best.rssi_dbm,
            "freq_error_hz": meas_f - tone.freq_hz,
            "abs_power_error_db": round(best.rssi_dbm - tone.power_dbm, 3),
        })

    # Pairwise relative power accuracy (invariant to constant uncalibrated RF offset).
    rel_errors: list[dict[str, Any]] = []
    detected_matches = [m for m in tone_matches if m["detected"]]
    for i in range(len(detected_matches)):
        for j in range(i + 1, len(detected_matches)):
            a, b = detected_matches[i], detected_matches[j]
            true_diff = a["expected_power_dbm"] - b["expected_power_dbm"]
            meas_diff = a["measured_rssi_dbm"] - b["measured_rssi_dbm"]
            rel_errors.append({
                "pair": f"{a['label']} - {b['label']}",
                "expected_delta_db": round(true_diff, 3),
                "measured_delta_db": round(meas_diff, 3),
                "relative_error_db": round(meas_diff - true_diff, 3),
            })

    max_rel_err = (
        round(max(abs(e["relative_error_db"]) for e in rel_errors), 3)
        if rel_errors
        else (
            round(max(abs(m["abs_power_error_db"]) for m in detected_matches), 3)
            if detected_matches
            else None
        )
    )
    max_freq_err = (
        max(abs(m["freq_error_hz"]) for m in detected_matches)
        if detected_matches
        else None
    )

    return {
        "valid_bins": len(valid),
        "invalid_bins": len(samples) - len(valid),
        "noise_floor_dbm": noise_floor_dbm,
        "step_hz": step_hz,
        "detected_peaks": detected_peaks,
        "tone_matches": tone_matches,
        "relative_power_errors_db": rel_errors,
        "max_relative_power_error_db": max_rel_err,
        "max_freq_error_hz": max_freq_err,
        "all_tones_detected": (
            all(m["detected"] for m in tone_matches) if expected_tones else len(detected_peaks) == 0
        ),
    }


def evaluate_repeatability(
    sweep_results: list[dict[str, Any]],
    expected_tones: list[ReferenceTone] | None = None,
    *,
    detection_margin_db: float = 8.0,
) -> dict[str, Any]:
    """Compute multi-sweep RSSI repeatability, peak jitter, and accuracy statistics."""
    if not sweep_results:
        raise ValueError("sweep_results must be non-empty")

    tones = list(expected_tones or [])
    per_freq: dict[int, list[float]] = {}
    peak_freqs: list[int] = []
    peak_rssis: list[float] = []
    valid_fractions: list[float] = []
    evals: list[dict[str, Any]] = []

    for sw in sweep_results:
        samples: list[SubGhzSampleRecord] = sw["samples"]
        summary: SubGhzSweepSummaryRecord = sw["summary"]
        valid_fractions.append(summary.valid_bins / max(1, summary.bins))
        if summary.valid_bins > 0:
            peak_freqs.append(summary.peak_freq_hz)
            peak_rssis.append(summary.peak_rssi_dbm)
        for rec in samples:
            if rec.valid:
                per_freq.setdefault(rec.freq_hz, []).append(rec.rssi_dbm)
        evals.append(
            evaluate_reference_sweep(samples, tones, detection_margin_db=detection_margin_db)
        )

    bin_stds = [
        statistics.stdev(vals) for vals in per_freq.values() if len(vals) >= 2
    ]
    pooled_rssi_std = round(
        math.sqrt(statistics.fmean(s * s for s in bin_stds)), 4
    ) if bin_stds else 0.0
    max_bin_std = round(max(bin_stds), 4) if bin_stds else 0.0

    rel_errs = [
        e["max_relative_power_error_db"]
        for e in evals
        if e["max_relative_power_error_db"] is not None
    ]
    freq_errs = [
        e["max_freq_error_hz"]
        for e in evals
        if e["max_freq_error_hz"] is not None
    ]
    det_rate = statistics.fmean(1.0 if e["all_tones_detected"] else 0.0 for e in evals)

    return {
        "simulated": all(bool(sw.get("simulated", False)) for sw in sweep_results),
        "calibrated": False,
        "sweeps": len(sweep_results),
        "bins_tracked": len(per_freq),
        "mean_valid_bin_fraction": round(statistics.fmean(valid_fractions), 4),
        "pooled_bin_rssi_std_db": pooled_rssi_std,
        "max_bin_rssi_std_db": max_bin_std,
        "peak_rssi_mean_dbm": round(statistics.fmean(peak_rssis), 3) if peak_rssis else None,
        "peak_rssi_std_db": (
            round(statistics.stdev(peak_rssis), 4) if len(peak_rssis) >= 2 else 0.0
        ),
        "peak_freq_jitter_hz": (max(peak_freqs) - min(peak_freqs)) if peak_freqs else 0,
        "tone_detection_rate": round(det_rate, 4),
        "mean_max_relative_power_error_db": (
            round(statistics.fmean(rel_errs), 3) if rel_errs else None
        ),
        "worst_relative_power_error_db": round(max(rel_errs), 3) if rel_errs else None,
        "worst_freq_error_hz": max(freq_errs) if freq_errs else None,
    }


def _strip_c_comments(source: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", text)


def audit_c_rx_only(
    header_path: Path | None = None,
    source_path: Path | None = None,
) -> dict[str, Any]:
    """Static RX-only safety audit on ``firmware/flipper_app/services/subghz_obs.{h,c}``."""
    h_path = header_path or (ROOT / "firmware" / "flipper_app" / "services" / "subghz_obs.h")
    c_path = source_path or (ROOT / "firmware" / "flipper_app" / "services" / "subghz_obs.c")
    h_raw = h_path.read_text(encoding="utf-8")
    c_raw = c_path.read_text(encoding="utf-8")
    h_code = _strip_c_comments(h_raw)
    c_code = _strip_c_comments(c_raw)

    violations: list[str] = []
    for ident in FORBIDDEN_TX_IDENTIFIERS:
        pat = re.compile(rf"\b{re.escape(ident)}\b")
        if pat.search(h_raw) or pat.search(h_code):
            violations.append(f"header references forbidden TX API: {ident}")
        if pat.search(c_raw) or pat.search(c_code):
            violations.append(f"source references forbidden TX API: {ident}")

    has_idle = "furi_hal_subghz_idle()" in c_code
    has_sleep = "furi_hal_subghz_sleep()" in c_code
    has_freq_check = "furi_hal_subghz_is_frequency_valid(" in c_code
    has_rssi = "furi_hal_subghz_get_rssi()" in c_code
    has_compile_guard = "FLIPPERGOTCHI_ENABLE_SUBGHZ_OBS" in c_code
    has_spdx = (
        "SPDX-License-Identifier" in h_raw or "SPDX-License-Identifier" in c_raw
    )
    has_float_printf = bool(re.search(r"%[0-9.*+-]*[fFeEgG]", c_code))
    has_heap_alloc = bool(re.search(r"\b(malloc|calloc|realloc)\s*\(", c_code))

    if not has_idle:
        violations.append("missing furi_hal_subghz_idle() restore call")
    if not has_sleep:
        violations.append("missing furi_hal_subghz_sleep() restore call")
    if not has_freq_check:
        violations.append("missing furi_hal_subghz_is_frequency_valid() guard")
    if not has_rssi:
        violations.append("missing furi_hal_subghz_get_rssi() sampling call")
    if not has_compile_guard:
        violations.append("missing FLIPPERGOTCHI_ENABLE_SUBGHZ_OBS public_release guard")
    if has_float_printf:
        violations.append("floating-point printf specifier found (breaks nano.specs / -Wdouble-promotion)")
    if has_heap_alloc:
        violations.append("dynamic heap allocation found in subghz_obs.c")

    return {
        "rx_only_audit_pass": len(violations) == 0,
        "violations": violations,
        "has_idle_restore": has_idle,
        "has_sleep_restore": has_sleep,
        "has_freq_validation": has_freq_check,
        "has_rssi_sampling": has_rssi,
        "has_compile_guard": has_compile_guard,
        "has_spdx_header": has_spdx,
        "has_float_printf": has_float_printf,
        "has_heap_alloc": has_heap_alloc,
    }


def run_selftest() -> dict[str, Any]:
    """Run deterministic self-verification of parser, synthetic sweeps, and C audit."""
    tones = [
        ReferenceTone(freq_hz=433_420_000, power_dbm=-62.0, label="ref_lo"),
        ReferenceTone(freq_hz=433_920_000, power_dbm=-50.0, label="ref_hi"),
    ]
    sweeps = [
        generate_synthetic_sweep(
            "ism_433",
            tones,
            step_hz=25_000,
            uncalibrated_offset_db=-3.5,
            seed=100 + k,
            seq_start=1 + k * 100,
        )
        for k in range(8)
    ]
    rep = evaluate_repeatability(sweeps, tones)
    parsed = parse_fgsubghz_stream(sweeps[0]["text_lines"] + sweeps[0]["jsonl_lines"])
    audit = audit_c_rx_only()
    if parsed["errors"]:
        raise AssertionError(f"parse errors: {parsed['errors']}")
    if not audit["rx_only_audit_pass"]:
        raise AssertionError(f"RX-only audit failed: {audit['violations']}")
    if rep["tone_detection_rate"] < 1.0:
        raise AssertionError(f"expected 100% tone detection, got {rep['tone_detection_rate']}")
    if rep["worst_relative_power_error_db"] is None or rep["worst_relative_power_error_db"] > 2.5:
        raise AssertionError(f"relative power error too large: {rep}")
    return {
        "selftest_ok": True,
        "repeatability": rep,
        "parsed_samples": len(parsed["samples"]),
        "parsed_sweeps": len(parsed["sweeps"]),
        "c_audit": audit,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true", help="Run built-in verification checks")
    parser.add_argument("--audit-c", action="store_true", help="Run static RX-only audit on subghz_obs.{h,c}")
    parser.add_argument("--demo-sweep", choices=tuple(SUBGHZ_BANDS), help="Generate synthetic demo sweep")
    parser.add_argument("--repeats", type=int, default=5, help="Sweep repeats for --demo-sweep")
    parser.add_argument("--seed", type=int, default=20261229, help="Base PRNG seed")
    args = parser.parse_args(argv)

    if args.selftest:
        print(json.dumps(run_selftest(), indent=2))
        return 0
    if args.audit_c:
        res = audit_c_rx_only()
        print(json.dumps(res, indent=2))
        return 0 if res["rx_only_audit_pass"] else 1
    if args.demo_sweep:
        band = get_band(args.demo_sweep)
        mid = band.start_hz + (band.span_hz // 2)
        tones = [
            ReferenceTone(freq_hz=mid - 150_000, power_dbm=-65.0, label="tone_a"),
            ReferenceTone(freq_hz=mid + 150_000, power_dbm=-53.0, label="tone_b"),
        ]
        sweeps = [
            generate_synthetic_sweep(args.demo_sweep, tones, seed=args.seed + i)
            for i in range(max(1, args.repeats))
        ]
        print(
            json.dumps(
                {
                    "band": asdict(band),
                    "repeatability": evaluate_repeatability(sweeps, tones),
                },
                indent=2,
            )
        )
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
