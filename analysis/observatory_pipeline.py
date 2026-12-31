#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Unified Automated Radio Observatory Acquisition and Analysis Pipeline (WP2).

Original FlipperGotchi offline/host pipeline (LicenseRef-MITNC-1.0). Supports
three explicit acquisition sources:

- ``mock``: Deterministic synthetic radio backend simulating wideband band
  sweeps with configurable LTE/5G NR carriers, wideband AWGN, ESP32-S3 40 MHz
  crystal harmonic spurs, direct-conversion static DC offset, and optional
  CRC/timeout failure injection.
- ``replay``: Offline replayer for existing ``.iq8`` + ``.json`` captures,
  directories, or manifests. Defensively slices multi-burst captures per burst
  using ``byte_offset`` and ``bytes`` so discontinuous bursts are never
  concatenated across inter-burst gaps.
- ``live``: Real ESP32-S3 UART0 / Flipper bridge client built on
  ``tools/s3_iq_capture.py`` with lazy ``pyserial`` import and guaranteed
  ``finally`` restoration of ``rf_owner=IDLE``, ``armed=0``, and
  ``UBAUD=115200``.

Implements the end-to-end 7-step observatory workflow:
1. Device & capability check
2. Wideband band spectrum sweep & panorama stitching
3. Candidate carrier selection (CA-CFAR + band power + noise-floor excess +
   static DC / internal clock harmonic spur filtering with recorded rationale)
4. Batched per-candidate IQ capture with gap and duty-cycle tracking
5. Per-burst signal quality (IQ Explorer, Noise/Spur/Clipping) and Stage 4
   wide-CFO LTE/NR broadcast decoding (``remove_dc=True``) + cross-burst stats
6. Complete artifact persistence into a timestamped output bundle
7. Automatic Markdown, JSON, and CSV reporting
"""

from __future__ import annotations

import cmath
import concurrent.futures
import csv
import dataclasses
import datetime as dt
import io
import json
import math
import os
import queue
import random
import signal
import statistics
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_DIR = Path(__file__).resolve().parent
TOOLS_DIR = ROOT / "tools"
for _p in (ANALYSIS_DIR, TOOLS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import cellular_decoder_stress as cds  # noqa: E402
import s3_iq_capture as s3cap  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402

try:
    import numpy as _np  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - stdlib-only CI path
    _np = None

HAS_NUMPY: bool = _np is not None

SCHEMA_VERSION = "fg-observatory-v1"
LIVE_STATUS_SCHEMA_VERSION = "fg-observatory-live-v1"
SEGMENTS_INDEX_SCHEMA = "fg-observatory-segments-index-v1"
SEGMENT_META_SCHEMA = "fg-observatory-segment-v1"
SEGMENT_DECODE_SCHEMA = "fg-observatory-segment-decode-v1"
LO_SHIFT_CLASSIFY_SCHEMA = "fg-lo-shift-classify-v1"
COMPARE_RUNS_SCHEMA = "fg-observatory-compare-v1"
HEAP_INT_MIN_FLOOR_BYTES = 60_000
SUPPORTED_MAX_SAMPLES = s3cap.SAMPLES_MAX  # 16,380
SUPPORTED_MIN_SAMPLES = s3cap.SAMPLES_MIN  # 256
SUPPORTED_RATES_MSPS = s3cap.ALLOWED_RATES_MSPS  # (16, 40, 80)
FREQ_MIN_MHZ = s3cap.FREQ_MIN_MHZ  # 1842
FREQ_MAX_MHZ = s3cap.FREQ_MAX_MHZ  # 2700
DEFAULT_XTAL_HARMONIC_MHZ = 40.0
DEFAULT_BURSTS_PER_CANDIDATE = 10
DEFAULT_ESCALATE_BURSTS = 50
DEFAULT_ESCALATE_ON = "pss"
ALLOWED_ESCALATE_ON = ("pss", "pci", "snr", "none")
ALLOWED_TARGET_MOTIONS = ("static_terrestrial", "moving_or_leo")
ALLOWED_DECODE_MODES = ("inline", "async_process", "async_thread", "capture_only")
DEFAULT_DECODE_MODE = "async_process"
DEFAULT_DECODE_QUEUE_MAX = 16
DEFAULT_DECODE_BACKPRESSURE_WAIT_S = 0.05
DEFAULT_SEGMENT_BURSTS = 10
ALLOWED_PHASE_MODES = s3cap.ALLOWED_PHASE_MODES
ALLOWED_ENV_LABELS = ("indoor", "window", "outdoor")
ALLOWED_ENCLOSURE_STATES = ("bare", "backpack")

BAND_PRESETS: dict[str, dict[str, Any]] = {
    "eu_band1": {
        "name": "eu_band1",
        "label": "EU LTE Band 1 / NR n1 DL",
        "start_mhz": 2110,
        "stop_mhz": 2170,
        "default_step_mhz": 8,
        "default_rate_msps": 16,
        "expected_rat": "lte_nr",
        "description": "EU FDD Band 1 / NR n1 downlink (2110-2170 MHz)",
    },
    "eu_band7": {
        "name": "eu_band7",
        "label": "EU LTE Band 7 / NR n7 DL",
        "start_mhz": 2620,
        "stop_mhz": 2690,
        "default_step_mhz": 10,
        "default_rate_msps": 16,
        "expected_rat": "lte_nr",
        "description": "EU FDD Band 7 / NR n7 downlink (2620-2690 MHz)",
    },
    "ism_24": {
        "name": "ism_24",
        "label": "2.4 GHz ISM Band",
        "start_mhz": 2400,
        "stop_mhz": 2485,
        "default_step_mhz": 10,
        "default_rate_msps": 16,
        "expected_rat": "ism",
        "description": "2.4 GHz ISM band (2400-2485 MHz)",
    },
}


class ObservatoryError(RuntimeError):
    """Base error for observatory configuration or fatal capability blocks."""


class ObservatoryCaptureFailure(RuntimeError):
    """Recoverable capture/validation failure recorded in ``failures.json``."""

    def __init__(
        self,
        *,
        kind: str,
        stage: str,
        freq_mhz: int,
        burst_index: int | None,
        message: str,
        seq: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.stage = stage
        self.freq_mhz = int(freq_mhz)
        self.burst_index = burst_index
        self.message = message
        self.seq = seq
        self.details = dict(details or {})


@dataclasses.dataclass(frozen=True)
class MockCarrierSpec:
    """Synthetic carrier specification for the deterministic mock radio backend."""

    freq_mhz: float
    kind: str  # "lte", "nr", "ofdm_ism", "cw_spur"
    pci: int | None = None
    sfn: int = 348
    dl_bw_mhz: float = 10.0
    scs_common_khz: int = 15
    cfo_hz: float = 0.0
    snr_db: float = 12.0
    bandwidth_mhz: float | None = None
    label: str = ""
    num_tx_ports: int = 1
    channel_profile: str = "awgn"
    spurs: tuple[tuple[float, float], ...] = ()
    dc_offset_lsb: tuple[float, float] | None = None


@dataclasses.dataclass(frozen=True)
class MockFailureRule:
    """Injected failure rule for testing observatory resilience in mock mode."""

    stage: str = "capture"  # "sweep", "capture", "any"
    kind: str = "crc"  # "crc", "timeout", "device_error"
    attempt_index: int | None = None  # 1-based attempt counter inside stage
    freq_mhz: int | None = None
    burst_index: int | None = None
    message: str = ""


@dataclasses.dataclass
class ObservatoryConfig:
    """Complete configuration for an automated radio observatory run."""

    source: str = "mock"  # "mock", "replay", "live"
    band: str | None = None  # "eu_band1", "eu_band7", "ism_24", "custom", or None
    start_mhz: int | None = None
    stop_mhz: int | None = None
    step_mhz: int | None = None
    rate_msps: int = 16
    sweep_samples: int = 4096
    capture_samples: int = SUPPORTED_MAX_SAMPLES
    bursts_per_candidate: int = DEFAULT_BURSTS_PER_CANDIDATE
    escalate_bursts: int = DEFAULT_ESCALATE_BURSTS
    escalate_on: str = DEFAULT_ESCALATE_ON  # "pss", "pci", "snr", "none"
    escalate_snr_db: float = 8.0
    max_candidates: int = 3
    gain: str | int = "auto"
    fft_size: int = 256
    usable_bw_fraction: float = 0.75
    max_cfo_hz: float = 60_000.0
    decode_lte: bool = True
    decode_nr: bool = True
    decode_mib: bool = True
    # Physical CFO attribution options
    target_motion: str = "static_terrestrial"  # "static_terrestrial" or "moving_or_leo"
    known_doppler_hz: float | None = None
    carrier_center_offset_hz: float = 0.0
    carrier_center_uncertainty_hz: float = 0.0
    doppler_uncertainty_hz: float | None = None
    # Continuous multi-cycle observation options
    cycles: int = 1  # 1 = single cycle; 0 = continuous until KeyboardInterrupt
    interval_s: float = 0.0
    # Decoupled acquisition/decode & bounded queue options (Sprint 4)
    # None -> auto: async_process for live / multi-cycle / duration- or disk-bounded runs, inline for single-cycle offline.
    decode_mode: str | None = None  # None|inline|async_process|async_thread|capture_only
    decode_queue_max: int = DEFAULT_DECODE_QUEUE_MAX
    decode_backpressure_wait_s: float = DEFAULT_DECODE_BACKPRESSURE_WAIT_S
    decode_burn_ms: float = 0.0
    # Segmented crash-safe long-run storage & budgets
    duration_s: float | None = None
    max_disk_mb: float | None = None
    segment_bursts: int = DEFAULT_SEGMENT_BURSTS
    write_legacy_captures: bool | None = None
    # Sampling phase jitter control
    phase_mode: str = s3cap.PHASE_MODE_FIXED  # fixed|jitter
    jitter_min_ms: float = s3cap.DEFAULT_JITTER_MIN_MS
    jitter_max_ms: float = s3cap.DEFAULT_JITTER_MAX_MS
    jitter_seed: int | None = None
    # Controlled RF experiment metadata (A1-A5)
    experiment_id: str = ""
    env_label: str | None = None  # indoor|window|outdoor
    antenna_orientation: str = ""
    gain_list: tuple[str | int, ...] = ()
    center_shift_mhz: float = 0.0
    enclosure_state: str | None = None  # bare|backpack
    spur_harmonic_base_mhz: float = DEFAULT_XTAL_HARMONIC_MHZ
    spur_tolerance_hz: float = 350_000.0
    dc_guard_hz: float = 200_000.0
    extra_spur_mhz: tuple[float, ...] = ()
    min_candidate_snr_db: float = 5.0
    min_candidate_separation_mhz: float = 2.0
    out_dir: Path | None = None
    exact_out_dir: bool = False
    run_label: str = ""
    write_npz: bool = False
    # Live transport options
    port: str | None = None
    transport: str = "direct"  # "direct" or "flipper-bridge"
    capture_baud: int = s3cap.DEFAULT_INIT_BAUD
    revert_s: int = s3cap.REVERT_DEFAULT_S
    deadline_s: float | None = None
    # Replay options
    replay_path: Path | None = None
    # Mock options
    mock_seed: int = 2026
    mock_carriers: tuple[MockCarrierSpec, ...] | None = None
    mock_include_clock_spurs: bool = True
    mock_dc_offset: tuple[float, float] = (34.0, -24.0)
    mock_inter_burst_gap_us: int = 330_000
    mock_failure_rules: tuple[MockFailureRule, ...] = ()
    mock_use_numpy: bool | None = None

    def to_serializable_dict(self) -> dict[str, Any]:
        """Return a JSON-safe configuration dictionary (without workstation paths)."""
        out: dict[str, Any] = {}
        for f in dataclasses.fields(self):
            val = getattr(self, f.name)
            if isinstance(val, Path):
                out[f.name] = val.name
            elif isinstance(val, tuple):
                out[f.name] = [
                    dataclasses.asdict(x) if dataclasses.is_dataclass(x) else x
                    for x in val
                ]
            else:
                out[f.name] = val
        return out


# =====================================================================
# Band preset resolution & sweep center planning
# =====================================================================


def resolve_band_plan(cfg: ObservatoryConfig) -> dict[str, Any]:
    """Resolve and validate the band preset or custom sweep window."""
    band_name = cfg.band.lower() if cfg.band is not None else None
    has_custom_bounds = cfg.start_mhz is not None or cfg.stop_mhz is not None

    if band_name in (None, "custom"):
        if has_custom_bounds:
            if cfg.start_mhz is None or cfg.stop_mhz is None:
                raise ValueError("custom sweep requires both start_mhz and stop_mhz")
            start_mhz = int(cfg.start_mhz)
            stop_mhz = int(cfg.stop_mhz)
            step_mhz = int(cfg.step_mhz) if cfg.step_mhz is not None else max(
                1, int(round(cfg.rate_msps * cfg.usable_bw_fraction * 0.75))
            )
            band_key = "custom"
            label = f"Custom Band ({start_mhz}-{stop_mhz} MHz)"
            expected_rat = "lte_nr"
        elif cfg.source == "replay":
            return {
                "band": "replay_auto",
                "label": "Replay Archive Frequencies",
                "start_mhz": None,
                "stop_mhz": None,
                "step_mhz": cfg.step_mhz,
                "expected_rat": "lte_nr",
                "sweep_centers_mhz": [],
            }
        else:
            preset = BAND_PRESETS["eu_band1"]
            band_key = preset["name"]
            label = preset["label"]
            start_mhz = int(preset["start_mhz"])
            stop_mhz = int(preset["stop_mhz"])
            step_mhz = int(cfg.step_mhz) if cfg.step_mhz is not None else int(preset["default_step_mhz"])
            expected_rat = preset["expected_rat"]
    else:
        if band_name not in BAND_PRESETS:
            raise ValueError(
                f"unknown band preset {cfg.band!r}; choose from {', '.join(sorted(BAND_PRESETS))} or 'custom'"
            )
        preset = BAND_PRESETS[band_name]
        band_key = preset["name"]
        label = preset["label"]
        start_mhz = int(cfg.start_mhz) if cfg.start_mhz is not None else int(preset["start_mhz"])
        stop_mhz = int(cfg.stop_mhz) if cfg.stop_mhz is not None else int(preset["stop_mhz"])
        step_mhz = int(cfg.step_mhz) if cfg.step_mhz is not None else int(preset["default_step_mhz"])
        expected_rat = preset["expected_rat"]

    centers = compute_sweep_centers(
        start_mhz,
        stop_mhz,
        step_mhz,
        rate_msps=cfg.rate_msps,
        usable_bw_fraction=cfg.usable_bw_fraction,
    )
    return {
        "band": band_key,
        "label": label,
        "start_mhz": start_mhz,
        "stop_mhz": stop_mhz,
        "step_mhz": step_mhz,
        "expected_rat": expected_rat,
        "sweep_centers_mhz": centers,
    }


def compute_sweep_centers(
    start_mhz: int,
    stop_mhz: int,
    step_mhz: int,
    *,
    rate_msps: int = 16,
    usable_bw_fraction: float = 0.75,
) -> list[int]:
    """Compute integer MHz sweep centers covering ``[start_mhz, stop_mhz]``."""
    if start_mhz < FREQ_MIN_MHZ or stop_mhz > FREQ_MAX_MHZ or start_mhz > stop_mhz:
        raise ValueError(
            f"sweep bounds [{start_mhz}, {stop_mhz}] MHz outside valid S3 range [{FREQ_MIN_MHZ}, {FREQ_MAX_MHZ}]"
        )
    if step_mhz < 1:
        raise ValueError(f"step_mhz must be >= 1, got {step_mhz}")
    if rate_msps not in SUPPORTED_RATES_MSPS:
        raise ValueError(f"rate_msps must be in {SUPPORTED_RATES_MSPS}, got {rate_msps}")
    if not (0.1 <= usable_bw_fraction <= 1.0):
        raise ValueError(f"usable_bw_fraction must be in [0.1, 1.0], got {usable_bw_fraction}")

    if start_mhz == stop_mhz:
        return [int(start_mhz)]

    half_usable = int(math.floor(0.5 * rate_msps * usable_bw_fraction))
    span = stop_mhz - start_mhz
    if span <= 2 * half_usable:
        centers = list(range(int(start_mhz), int(stop_mhz) + 1, int(step_mhz)))
        if centers[-1] != int(stop_mhz):
            centers.append(int(stop_mhz))
        return centers

    first = min(int(stop_mhz), int(start_mhz) + half_usable)
    last = max(first, int(stop_mhz) - half_usable)
    centers = list(range(first, last + 1, int(step_mhz)))
    if not centers or centers[-1] < last:
        centers.append(last)
    return [max(FREQ_MIN_MHZ, min(FREQ_MAX_MHZ, c)) for c in centers]


def resolve_effective_decode_mode(cfg: ObservatoryConfig) -> str:
    """Resolve explicit or default decode mode (``async_process`` for live, multi-cycle, or budget-bounded runs)."""
    if cfg.decode_mode is not None:
        return str(cfg.decode_mode)
    if (
        cfg.source == "live"
        or int(cfg.cycles) != 1
        or cfg.duration_s is not None
        or cfg.max_disk_mb is not None
    ):
        return DEFAULT_DECODE_MODE
    return "inline"


def validate_config(cfg: ObservatoryConfig) -> dict[str, Any]:
    """Validate observatory configuration and return the resolved band plan."""
    if cfg.source not in ("mock", "replay", "live"):
        raise ValueError(f"unsupported source {cfg.source!r}; expected 'mock', 'replay', or 'live'")
    if cfg.rate_msps not in SUPPORTED_RATES_MSPS:
        raise ValueError(f"rate_msps {cfg.rate_msps} must be one of {SUPPORTED_RATES_MSPS}")
    if not (SUPPORTED_MIN_SAMPLES <= cfg.sweep_samples <= SUPPORTED_MAX_SAMPLES):
        raise ValueError(
            f"sweep_samples {cfg.sweep_samples} out of range [{SUPPORTED_MIN_SAMPLES}, {SUPPORTED_MAX_SAMPLES}]"
        )
    if not (SUPPORTED_MIN_SAMPLES <= cfg.capture_samples <= SUPPORTED_MAX_SAMPLES):
        raise ValueError(
            f"capture_samples {cfg.capture_samples} out of range [{SUPPORTED_MIN_SAMPLES}, {SUPPORTED_MAX_SAMPLES}]"
        )
    if not (s3cap.BURSTS_MIN <= cfg.bursts_per_candidate <= s3cap.BATCH_BURSTS_MAX):
        raise ValueError(
            f"bursts_per_candidate {cfg.bursts_per_candidate} out of range [{s3cap.BURSTS_MIN}, {s3cap.BATCH_BURSTS_MAX}]"
        )
    if not (0 <= cfg.escalate_bursts <= s3cap.BATCH_BURSTS_MAX):
        raise ValueError(
            f"escalate_bursts {cfg.escalate_bursts} out of range [0, {s3cap.BATCH_BURSTS_MAX}]"
        )
    if cfg.escalate_on not in ALLOWED_ESCALATE_ON:
        raise ValueError(
            f"escalate_on must be in {ALLOWED_ESCALATE_ON}, got {cfg.escalate_on!r}"
        )
    if cfg.target_motion not in ALLOWED_TARGET_MOTIONS:
        raise ValueError(
            f"target_motion must be in {ALLOWED_TARGET_MOTIONS}, got {cfg.target_motion!r}"
        )
    if cfg.carrier_center_uncertainty_hz < 0.0:
        raise ValueError("carrier_center_uncertainty_hz must be >= 0")
    if cfg.doppler_uncertainty_hz is not None and cfg.doppler_uncertainty_hz < 0.0:
        raise ValueError("doppler_uncertainty_hz must be >= 0")
    if cfg.cycles < 0:
        raise ValueError(f"cycles must be >= 0 (0 = continuous), got {cfg.cycles}")
    if cfg.source == "replay" and cfg.cycles == 0:
        raise ValueError("continuous cycles=0 is not supported in replay mode")
    if cfg.interval_s < 0.0:
        raise ValueError(f"interval_s must be >= 0.0, got {cfg.interval_s}")
    if cfg.decode_mode is not None and cfg.decode_mode not in ALLOWED_DECODE_MODES:
        raise ValueError(
            f"decode_mode must be in {ALLOWED_DECODE_MODES}, got {cfg.decode_mode!r}"
        )
    if int(cfg.decode_queue_max) < 1:
        raise ValueError(f"decode_queue_max must be >= 1, got {cfg.decode_queue_max}")
    if float(cfg.decode_backpressure_wait_s) < 0.0:
        raise ValueError(
            f"decode_backpressure_wait_s must be >= 0.0, got {cfg.decode_backpressure_wait_s}"
        )
    if float(cfg.decode_burn_ms) < 0.0:
        raise ValueError(f"decode_burn_ms must be >= 0.0, got {cfg.decode_burn_ms}")
    if cfg.duration_s is not None and float(cfg.duration_s) <= 0.0:
        raise ValueError(f"duration_s must be > 0 when specified, got {cfg.duration_s}")
    if cfg.max_disk_mb is not None and float(cfg.max_disk_mb) <= 0.0:
        raise ValueError(f"max_disk_mb must be > 0 when specified, got {cfg.max_disk_mb}")
    if not (s3cap.BURSTS_MIN <= int(cfg.segment_bursts) <= s3cap.BATCH_BURSTS_MAX):
        raise ValueError(
            f"segment_bursts {cfg.segment_bursts} out of range [{s3cap.BURSTS_MIN}, {s3cap.BATCH_BURSTS_MAX}]"
        )
    if cfg.phase_mode not in ALLOWED_PHASE_MODES:
        raise ValueError(
            f"phase_mode must be in {ALLOWED_PHASE_MODES}, got {cfg.phase_mode!r}"
        )
    if (
        float(cfg.jitter_min_ms) < 0.0
        or float(cfg.jitter_max_ms) < 0.0
        or float(cfg.jitter_min_ms) > float(cfg.jitter_max_ms)
        or float(cfg.jitter_max_ms) > 10_000.0
    ):
        raise ValueError(
            f"invalid jitter bounds [{cfg.jitter_min_ms}, {cfg.jitter_max_ms}] ms"
        )
    if cfg.env_label is not None and cfg.env_label not in ALLOWED_ENV_LABELS:
        raise ValueError(
            f"env_label must be in {ALLOWED_ENV_LABELS}, got {cfg.env_label!r}"
        )
    if cfg.enclosure_state is not None and cfg.enclosure_state not in ALLOWED_ENCLOSURE_STATES:
        raise ValueError(
            f"enclosure_state must be in {ALLOWED_ENCLOSURE_STATES}, got {cfg.enclosure_state!r}"
        )
    for g_item in cfg.gain_list:
        if isinstance(g_item, int):
            if not (0 <= g_item <= s3cap.GAIN_MAX):
                raise ValueError(f"gain_list entry {g_item} out of range [0, {s3cap.GAIN_MAX}]")
        else:
            gs = str(g_item).strip().lower()
            if gs != "auto":
                gv = int(gs, 10)
                if not (0 <= gv <= s3cap.GAIN_MAX):
                    raise ValueError(f"gain_list entry {gv} out of range [0, {s3cap.GAIN_MAX}]")
    if abs(float(cfg.center_shift_mhz)) > 200.0:
        raise ValueError(
            f"center_shift_mhz {cfg.center_shift_mhz} out of supported range [-200, 200] MHz"
        )
    if cfg.deadline_s is not None and cfg.deadline_s <= 0.0:
        raise ValueError(f"deadline_s must be > 0 when specified, got {cfg.deadline_s}")
    if cfg.max_candidates < 1:
        raise ValueError("max_candidates must be >= 1")
    if cfg.fft_size < 64 or (cfg.fft_size & (cfg.fft_size - 1)) != 0:
        raise ValueError("fft_size must be a power of two >= 64")
    if cfg.capture_baud not in s3cap.ALLOWED_BAUDS:
        raise ValueError(f"capture_baud must be in {s3cap.ALLOWED_BAUDS}, got {cfg.capture_baud}")
    if cfg.transport not in ("direct", "flipper-bridge", "usb_jtag"):
        raise ValueError(
            f"transport must be 'direct', 'flipper-bridge', or 'usb_jtag', got {cfg.transport!r}"
        )
    if cfg.transport == "flipper-bridge" and cfg.capture_baud != s3cap.DEFAULT_INIT_BAUD:
        raise ValueError("flipper-bridge transport must remain at 115200 baud")
    if isinstance(cfg.gain, int):
        if not (0 <= cfg.gain <= s3cap.GAIN_MAX):
            raise ValueError(f"gain {cfg.gain} out of range [0, {s3cap.GAIN_MAX}]")
    else:
        g_str = str(cfg.gain).strip().lower()
        if g_str != "auto":
            g_val = int(g_str, 10)
            if not (0 <= g_val <= s3cap.GAIN_MAX):
                raise ValueError(f"gain {g_val} out of range [0, {s3cap.GAIN_MAX}]")
    if cfg.source == "replay" and cfg.replay_path is None:
        raise ValueError("replay mode requires replay_path")
    if cfg.source == "live" and not cfg.port:
        raise ValueError("live mode requires port (e.g. COM9 or /dev/ttyACM0)")
    return resolve_band_plan(cfg)


# =====================================================================
# S3 unified protocol parsers & Step 1 capability verification
# =====================================================================


def _parse_kv(tokens: Sequence[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for tok in tokens:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def parse_uinfo_line(line: str) -> dict[str, Any]:
    """Parse an ESP32-S3 unified ``UINFO ...`` response line."""
    parts = line.strip().split()
    if not parts or parts[0] != "UINFO":
        raise ValueError(f"not a UINFO line: {line!r}")
    kv = _parse_kv(parts[1:])
    rates_raw = kv.get("rates", "80,40,16")
    rates = sorted(int(r) for r in rates_raw.split(",") if r.strip().isdigit())
    return {
        "fw": kv.get("fw", "unknown"),
        "profile": kv.get("profile", "unknown"),
        "target": kv.get("target", "esp32s3"),
        "idf": kv.get("idf", "unknown"),
        "rx_only": int(kv.get("rx_only", "0"), 10) == 1,
        "lab_tx": int(kv.get("lab_tx", "0"), 10) == 1,
        "sdr_tx": int(kv.get("sdr_tx", "0"), 10) == 1,
        "auto_tx": int(kv.get("auto_tx", "0"), 10) == 1,
        "sdr_max_samples": int(kv.get("sdr_max_samples", str(SUPPORTED_MAX_SAMPLES)), 10),
        "supported_rates_msps": rates or list(SUPPORTED_RATES_MSPS),
        "gain_max": int(kv.get("gain_max", str(s3cap.GAIN_MAX)), 10),
        "baud": int(kv.get("baud", str(s3cap.DEFAULT_INIT_BAUD)), 10),
        "iq_tx": kv.get("iq_tx", "uart0"),
        "console": kv.get("console", kv.get("iq_tx", "uart0")),
        "usb_jtag": int(kv.get("usb_jtag", "0"), 10) == 1,
        "rf_uncertain": int(kv.get("rf_uncertain", "0"), 10) == 1,
        "teardown_faults": int(kv.get("teardown_faults", "0"), 10),
        "boot_id": kv.get("boot_id", ""),
        "uptime_ms": int(kv.get("uptime_ms", "0"), 10),
    }


def parse_ustatus_line(line: str) -> dict[str, Any]:
    """Parse an ESP32-S3 unified ``USTATUS ...`` response line."""
    parts = line.strip().split()
    if not parts or parts[0] != "USTATUS":
        raise ValueError(f"not a USTATUS line: {line!r}")
    kv = _parse_kv(parts[1:])
    return {
        "rf_owner": kv.get("owner", kv.get("rf_owner", "UNKNOWN")),
        "lease_id": int(kv.get("lease_id", "0"), 10),
        "total_leases": int(kv.get("total_leases", "0"), 10),
        "sdr_leases": int(kv.get("sdr_leases", "0"), 10),
        "fault_count": int(kv.get("fault_count", "0"), 10),
        "guard_ok": int(kv.get("guard_ok", "1"), 10) == 1,
        "armed": int(kv.get("tx_armed", kv.get("armed", "0")), 10),
        "tx_scope": kv.get("tx_scope", "none"),
        "uart_overflows": int(kv.get("uart_overflows", "0"), 10),
        "rf_uncertain": int(kv.get("rf_uncertain", "0"), 10) == 1,
        "teardown_faults": int(kv.get("teardown_faults", "0"), 10),
        "uptime_ms": int(kv.get("uptime_ms", "0"), 10),
        "console": kv.get("console", ""),
        "iq_tx": kv.get("iq_tx", ""),
        "usb_jtag": int(kv.get("usb_jtag", "0"), 10) == 1,
    }


def parse_umem_line(line: str) -> dict[str, Any]:
    """Parse an ESP32-S3 unified ``UMEM ...`` response line."""
    parts = line.strip().split()
    if not parts or parts[0] != "UMEM":
        raise ValueError(f"not a UMEM line: {line!r}")
    kv = _parse_kv(parts[1:])
    return {
        "heap_int_free": int(kv.get("heap_int_free", "0"), 10),
        "heap_int_min": int(kv.get("heap_int_min", "0"), 10),
        "heap_int_largest": int(kv.get("heap_int_largest", "0"), 10),
        "heap_free": int(kv.get("heap_free", "0"), 10),
        "heap_min": int(kv.get("heap_min", "0"), 10),
        "stack_hwm": int(kv.get("stack_hwm", "0"), 10),
        "guard_ok": int(kv.get("guard_ok", "1"), 10) == 1,
    }


def parse_utx_status_line(line: str) -> dict[str, Any]:
    """Parse an ESP32-S3 unified ``UTX_STATUS ...`` response line."""
    parts = line.strip().split()
    if not parts or parts[0] != "UTX_STATUS":
        raise ValueError(f"not a UTX_STATUS line: {line!r}")
    kv = _parse_kv(parts[1:])
    return {
        "build_enabled": int(kv.get("build_enabled", "0"), 10) == 1,
        "sdr_tx_enabled": int(kv.get("sdr_tx_enabled", "0"), 10) == 1,
        "armed": int(kv.get("armed", "0"), 10),
        "rf_owner": kv.get("rf_owner", "UNKNOWN"),
        "rf_uncertain": int(kv.get("rf_uncertain", "0"), 10) == 1,
    }


def check_device_capabilities(
    device_state: dict[str, Any],
    cfg: ObservatoryConfig,
) -> dict[str, Any]:
    """Step 1: Verify device health, passive safety state, heap floor, and SDR limits."""
    errors: list[str] = []
    warnings: list[str] = []

    fw = str(device_state.get("fw", "")).strip()
    profile = str(device_state.get("profile", "")).strip()
    baud = int(device_state.get("baud", s3cap.DEFAULT_INIT_BAUD))
    rf_owner = str(device_state.get("rf_owner", "UNKNOWN"))
    armed = int(device_state.get("armed", 0))
    heap_int_min = device_state.get("heap_int_min")
    max_samples = int(device_state.get("sdr_max_samples", SUPPORTED_MAX_SAMPLES))
    rates = sorted(int(r) for r in device_state.get("supported_rates_msps", list(SUPPORTED_RATES_MSPS)))
    guard_ok = bool(device_state.get("guard_ok", True))
    rf_uncertain = bool(device_state.get("rf_uncertain", False))

    fw_ok = bool(fw)
    profile_ok = bool(profile)
    baud_ok = baud == s3cap.DEFAULT_INIT_BAUD
    idle_ok = rf_owner == "IDLE"
    disarmed_ok = armed == 0
    limits_samples_ok = max_samples >= max(cfg.sweep_samples, cfg.capture_samples) and max_samples <= SUPPORTED_MAX_SAMPLES
    limits_rates_ok = (cfg.rate_msps in rates) and all(r in rates for r in SUPPORTED_RATES_MSPS)

    if heap_int_min is None:
        heap_ok = cfg.source == "replay"
        if cfg.source != "replay":
            errors.append("heap_int_min missing from live/mock device telemetry")
        else:
            warnings.append("heap_int_min not present in offline replay metadata")
    else:
        heap_ok = int(heap_int_min) >= HEAP_INT_MIN_FLOOR_BYTES
        if not heap_ok:
            errors.append(
                f"heap_int_min {heap_int_min} B is below required floor {HEAP_INT_MIN_FLOOR_BYTES} B"
            )

    if not fw_ok:
        errors.append("firmware version missing")
    if not profile_ok:
        errors.append("firmware profile missing")
    if not baud_ok:
        errors.append(f"initial serial baud is {baud}, expected {s3cap.DEFAULT_INIT_BAUD}")
    if not idle_ok:
        errors.append(f"device rf_owner={rf_owner} (expected IDLE before observatory run)")
    if not disarmed_ok:
        errors.append(f"device armed={armed} (expected 0 for passive observation)")
    if rf_uncertain:
        errors.append("device reports rf_uncertain=1")
    if not guard_ok:
        errors.append("device reports guard_ok=0")
    if not limits_samples_ok:
        errors.append(
            f"sdr_max_samples={max_samples} incompatible with requested capture={cfg.capture_samples}"
        )
    if not limits_rates_ok:
        errors.append(f"supported_rates_msps={rates} missing required {SUPPORTED_RATES_MSPS}")

    return {
        "passed": len(errors) == 0,
        "source": cfg.source,
        "fw": fw,
        "profile": profile,
        "baud": baud,
        "rf_owner": rf_owner,
        "armed": armed,
        "heap_int_min": heap_int_min,
        "heap_int_min_floor": HEAP_INT_MIN_FLOOR_BYTES,
        "sdr_max_samples": max_samples,
        "supported_rates_msps": rates,
        "guard_ok": guard_ok,
        "rf_uncertain": rf_uncertain,
        "checks": {
            "firmware_present": fw_ok,
            "profile_present": profile_ok,
            "initial_baud_115200": baud_ok,
            "rf_owner_idle": idle_ok,
            "tx_disarmed": disarmed_ok,
            "heap_int_min_ok": heap_ok,
            "sample_limit_ok": limits_samples_ok,
            "rate_limit_ok": limits_rates_ok,
            "guard_ok": guard_ok,
            "rf_certain": not rf_uncertain,
        },
        "warnings": warnings,
        "errors": errors,
    }


# =====================================================================
# Timing & duty-cycle helper + defensive per-burst replay loader
# =====================================================================


def compute_eta_capture(capture_us: int, gap_us: int) -> float:
    """Compute per-burst capture duty cycle ``capture_us / (capture_us + gap_us)``."""
    cap = max(0, int(capture_us))
    gap = max(0, int(gap_us))
    denom = cap + gap
    if denom <= 0:
        return 0.0
    return round(cap / float(denom), 8)


def _replace_with_retry(tmp_path: Path, path: Path, *, max_attempts: int = 30) -> None:
    """Replace ``path`` with ``tmp_path``, retrying transient Windows reader locks."""
    for attempt in range(max_attempts):
        try:
            os.replace(tmp_path, path)
            return
        except PermissionError:
            if attempt >= max_attempts - 1:
                raise
            time.sleep(min(0.15, 0.015 * (attempt + 1)))


def _atomic_write_text(path: Path, text: str) -> None:
    """Atomically write UTF-8 text via sibling temporary file + ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.tmp.{os.getpid()}.{time.monotonic_ns()}"
    try:
        with tmp_path.open("w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        _replace_with_retry(tmp_path, path)
    except BaseException:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def _atomic_write_bytes(path: Path, data: bytes) -> int:
    """Atomically write binary bytes via sibling temporary file + ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.tmp.{os.getpid()}.{time.monotonic_ns()}"
    try:
        with tmp_path.open("wb") as fh:
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        _replace_with_retry(tmp_path, path)
        return len(data)
    except BaseException:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise
    return len(data)


def _atomic_write_json(path: Path, payload: Any) -> None:
    """Atomically persist JSON payload so concurrent UI readers never observe partial files."""
    _atomic_write_text(path, json.dumps(payload, indent=2) + "\n")


def _compute_dir_bytes(root: Path) -> int:
    """Compute total persisted bytes under ``root``, ignoring active ``.tmp.`` staging files."""
    if not root.exists():
        return 0
    total = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for fname in filenames:
            if ".tmp." in fname:
                continue
            try:
                total += (Path(dirpath) / fname).stat().st_size
            except OSError:
                pass
    return total


def build_experiment_metadata(cfg: ObservatoryConfig) -> dict[str, Any]:
    """Return normalized A1-A5 controlled RF experiment metadata dictionary."""
    return {
        "experiment_id": str(cfg.experiment_id or "").strip(),
        "env_label": cfg.env_label,
        "antenna_orientation": str(cfg.antenna_orientation or "").strip(),
        "gain": cfg.gain,
        "gain_list": list(cfg.gain_list),
        "center_shift_mhz": round(float(cfg.center_shift_mhz), 4),
        "enclosure_state": cfg.enclosure_state,
    }


def decompose_physical_cfo(
    apparent_cfo_hz: float | None,
    carrier_freq_mhz: float,
    *,
    target_motion: str = "static_terrestrial",
    known_doppler_hz: float | None = None,
    carrier_center_offset_hz: float = 0.0,
    carrier_center_uncertainty_hz: float = 0.0,
    doppler_uncertainty_hz: float | None = None,
    cfo_mad_hz: float | None = None,
) -> dict[str, Any]:
    """Decompose measured apparent CFO into receiver XTAL, carrier center offset, and Doppler.

    Measured baseband offset satisfies:
        ``apparent_cfo_hz = receiver_xtal_cfo_hz + carrier_center_offset_hz + doppler_hz``

    Never unconditionally labels ``apparent_cfo_hz / carrier_freq_mhz`` as pure
    receiver crystal error: explicitly distinguishes ``apparent_ppm`` from
    ``xtal_ppm_estimate`` and flags ``xtal_ppm_valid=False`` (``confounded=True``)
    whenever Doppler is uncompensated (e.g. ``moving_or_leo`` without known
    Doppler), carrier center uncertainty is non-negligible, or dispersion is high.
    """
    motion = str(target_motion or "static_terrestrial")
    fc_mhz = float(carrier_freq_mhz)
    center_off = float(carrier_center_offset_hz or 0.0)
    center_unc = max(0.0, float(carrier_center_uncertainty_hz or 0.0))

    if apparent_cfo_hz is None or fc_mhz <= 0.0:
        return {
            "apparent_cfo_hz": None,
            "apparent_ppm": None,
            "carrier_freq_mhz": fc_mhz,
            "target_motion": motion,
            "carrier_center_offset_hz": round(center_off, 3),
            "carrier_center_uncertainty_hz": round(center_unc, 3),
            "doppler_hz": (
                round(float(known_doppler_hz), 3)
                if known_doppler_hz is not None
                else (0.0 if motion == "static_terrestrial" else None)
            ),
            "doppler_compensated": (motion == "static_terrestrial") or (known_doppler_hz is not None),
            "receiver_xtal_cfo_hz": None,
            "residual_xtal_cfo_hz": None,
            "xtal_ppm_estimate": None,
            "xtal_ppm_uncertainty": None,
            "xtal_ppm_valid": False,
            "xtal_ppm_estimate_valid": False,
            "confounded": True,
            "confounding_factors": ["no_detection"],
            "attribution_status": "no_detection",
            "note": "No CFO detection available; receiver XTAL offset cannot be attributed.",
        }

    app_hz = float(apparent_cfo_hz)
    app_ppm = app_hz / fc_mhz

    if known_doppler_hz is not None:
        eff_doppler: float | None = float(known_doppler_hz)
        doppler_comp = True
    elif motion == "static_terrestrial":
        eff_doppler = 0.0
        doppler_comp = True
    else:
        eff_doppler = None
        doppler_comp = False

    confounding: list[str] = []
    if motion != "static_terrestrial" and not doppler_comp:
        confounding.append("uncompensated_doppler")

    residual_hz: float | None = None
    xtal_ppm_est: float | None = None
    if eff_doppler is not None:
        residual_hz = app_hz - center_off - eff_doppler
        xtal_ppm_est = residual_hz / fc_mhz

    eff_dopp_unc = (
        max(0.0, float(doppler_uncertainty_hz))
        if doppler_uncertainty_hz is not None
        else (0.0 if doppler_comp else None)
    )
    xtal_ppm_unc: float | None = None
    if eff_dopp_unc is not None:
        total_unc_hz = math.hypot(center_unc, eff_dopp_unc)
        xtal_ppm_unc = total_unc_hz / fc_mhz

    if center_unc > 0.0:
        center_ppm_unc = center_unc / fc_mhz
        ref_hz = max(abs(residual_hz if residual_hz is not None else app_hz), 1000.0)
        if center_ppm_unc >= 2.0 or center_unc >= 0.25 * ref_hz:
            confounding.append("carrier_center_offset_uncertainty")

    if eff_dopp_unc is not None and eff_dopp_unc > 0.0 and (eff_dopp_unc / fc_mhz) >= 2.0:
        confounding.append("doppler_uncertainty")

    if cfo_mad_hz is not None and float(cfo_mad_hz) > 2500.0:
        confounding.append("high_cfo_dispersion")

    valid = (len(confounding) == 0) and (xtal_ppm_est is not None)
    status = "valid_rx_xtal_estimate" if valid else "confounded"

    if valid:
        assert residual_hz is not None and xtal_ppm_est is not None and eff_doppler is not None
        note = (
            f"apparent_cfo_hz={app_hz:+.1f} Hz ({app_ppm:+.3f} apparent ppm) = "
            f"rx_xtal ({residual_hz:+.1f} Hz, {xtal_ppm_est:+.3f} ppm) + "
            f"carrier_center_offset ({center_off:+.1f} Hz) + doppler ({eff_doppler:+.1f} Hz); "
            f"target_motion={motion}, XTAL ppm attribution valid."
        )
    else:
        factors_s = ", ".join(confounding)
        note = (
            f"apparent_cfo_hz={app_hz:+.1f} Hz ({app_ppm:+.3f} apparent ppm) combines receiver XTAL "
            f"error, nominal carrier center offset ({center_off:+.1f} +/- {center_unc:.1f} Hz), and "
            f"target_motion={motion} Doppler ({'uncompensated' if eff_doppler is None else f'{eff_doppler:+.1f} Hz'}); "
            f"XTAL ppm attribution is confounded ({factors_s})."
        )

    return {
        "apparent_cfo_hz": round(app_hz, 3),
        "apparent_ppm": round(app_ppm, 5),
        "carrier_freq_mhz": fc_mhz,
        "target_motion": motion,
        "carrier_center_offset_hz": round(center_off, 3),
        "carrier_center_uncertainty_hz": round(center_unc, 3),
        "doppler_hz": round(eff_doppler, 3) if eff_doppler is not None else None,
        "doppler_compensated": doppler_comp,
        "receiver_xtal_cfo_hz": round(residual_hz, 3) if residual_hz is not None else None,
        "residual_xtal_cfo_hz": round(residual_hz, 3) if residual_hz is not None else None,
        "xtal_ppm_estimate": round(xtal_ppm_est, 5) if xtal_ppm_est is not None else None,
        "xtal_ppm_uncertainty": round(xtal_ppm_unc, 5) if xtal_ppm_unc is not None else None,
        "xtal_ppm_valid": valid,
        "xtal_ppm_estimate_valid": valid,
        "confounded": not valid,
        "confounding_factors": confounding,
        "attribution_status": status,
        "note": note,
    }


def load_iq8_bursts_isolated(path: str | Path) -> list[dict[str, Any]]:
    """Load a ``.json`` or ``.iq8`` capture and return strictly isolated per-burst records.

    Handles both multi-burst ``fg-s3-iq8-v1`` sidecars (slicing each burst via
    ``byte_offset`` and ``bytes`` and verifying per-burst IEEE CRC32) and
    single-burst ``fg-usdr-cap-v1`` sidecars. Discontinuous bursts are NEVER
    concatenated into a single complex sample vector.
    """
    p = Path(path)
    if p.suffix == ".json":
        meta_path = p
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        iq_name = meta.get("iq_file") or meta_path.with_suffix(".iq8").name
        iq_path = meta_path.parent / iq_name
    elif p.suffix == ".iq8":
        iq_path = p
        meta_path = p.with_suffix(".json")
        if not meta_path.is_file():
            raise ValueError(f"missing metadata sidecar for {iq_path}")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    else:
        meta_path = Path(str(p) + ".json")
        iq_path = Path(str(p) + ".iq8")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))

    if not iq_path.is_file():
        raise FileNotFoundError(f"IQ8 file not found: {iq_path}")
    raw = iq_path.read_bytes()

    expected_total_bytes = meta.get("total_bytes")
    if expected_total_bytes is None:
        expected_total_bytes = meta.get("payload_bytes")
    if expected_total_bytes is not None and len(raw) != int(expected_total_bytes):
        raise ObservatoryCaptureFailure(
            kind="length_mismatch",
            stage="replay",
            freq_mhz=int(meta.get("freq_mhz", 0)),
            burst_index=None,
            message=(
                f"{iq_path.name}: file length {len(raw)} B != expected {expected_total_bytes} B"
            ),
        )

    expected_overall_crc = meta.get("overall_crc32")
    if expected_overall_crc in (None, ""):
        expected_overall_crc = meta.get("crc32")
    actual_overall_crc = s3cap.crc32_hex(raw)
    if expected_overall_crc and actual_overall_crc != str(expected_overall_crc).lower():
        raise ObservatoryCaptureFailure(
            kind="crc_mismatch",
            stage="replay",
            freq_mhz=int(meta.get("freq_mhz", 0)),
            burst_index=None,
            message=(
                f"{iq_path.name}: overall CRC32 mismatch "
                f"(got {actual_overall_crc}, expected {str(expected_overall_crc).lower()})"
            ),
        )

    iq_fmt_default = str(meta.get("iq_fmt", "iq8_qneg")).lower()
    bursts_meta = meta.get("bursts")

    # Multi-burst (or explicit per-burst) sidecar format (`fg-s3-iq8-v1`).
    if isinstance(bursts_meta, list) and len(bursts_meta) > 0:
        isolated: list[dict[str, Any]] = []
        running_off = 0
        for b_idx, b in enumerate(bursts_meta):
            b_samples = int(b["samples"])
            b_bytes = int(b.get("bytes", b_samples * 2))
            off = int(b.get("byte_offset", running_off))
            running_off = off + b_bytes
            chunk = raw[off : off + b_bytes]
            freq_mhz = int(b.get("freq_mhz", meta.get("freq_mhz", 0)))
            if len(chunk) != b_bytes:
                raise ObservatoryCaptureFailure(
                    kind="length_mismatch",
                    stage="replay",
                    freq_mhz=freq_mhz,
                    burst_index=b_idx,
                    seq=int(b.get("seq", b_idx)),
                    message=(
                        f"{iq_path.name} burst #{b_idx}: slice length {len(chunk)} B != expected {b_bytes} B"
                    ),
                )
            b_crc_actual = s3cap.crc32_hex(chunk)
            b_crc_exp = str(b.get("crc32", "")).lower()
            if b_crc_exp and b_crc_actual != b_crc_exp:
                raise ObservatoryCaptureFailure(
                    kind="crc_mismatch",
                    stage="replay",
                    freq_mhz=freq_mhz,
                    burst_index=b_idx,
                    seq=int(b.get("seq", b_idx)),
                    message=(
                        f"{iq_path.name} burst #{b_idx} (seq={b.get('seq', b_idx)}): "
                        f"CRC32 mismatch (got {b_crc_actual}, expected {b_crc_exp})"
                    ),
                )
            b_fmt = str(b.get("iq_fmt", iq_fmt_default)).lower()
            negate_q = b_fmt in ("iq8_qneg", "cap16", "iq8_mirrored")
            complex_samples = sdr.iq8_unpack(chunk, negate_q=negate_q)
            rate_msps = int(b.get("rate_msps", meta.get("rate_msps", 16)))
            cap_us = int(b.get("capture_us", max(1, int(round(b_samples / float(rate_msps))))))
            gap_us = int(b.get("gap_us", 0))
            isolated.append(
                {
                    "seq": int(b.get("seq", b_idx)),
                    "ts_us": int(b.get("ts_us", 0)),
                    "freq_mhz": freq_mhz,
                    "rate_msps": rate_msps,
                    "samples": b_samples,
                    "bytes": b_bytes,
                    "byte_offset": off,
                    "gain_mode": str(b.get("gain_mode", meta.get("gain_mode", "auto"))),
                    "gain_code": int(b.get("gain_code", meta.get("gain_code", -1))),
                    "iq_fmt": b_fmt,
                    "clipped": int(b.get("clipped", 0)),
                    "pll_in_window": bool(b.get("pll_in_window", True)),
                    "crc32": b_crc_actual,
                    "crc_ok": True,
                    "capture_us": cap_us,
                    "gap_us": gap_us,
                    "eta_capture": compute_eta_capture(cap_us, gap_us),
                    "guard_ok": bool(b.get("guard_ok", True)),
                    "transport": str(b.get("transport", "replay")),
                    "iq8_bytes": chunk,
                    "complex_samples": complex_samples,
                    "source_meta_name": meta_path.name,
                    "source_iq_name": iq_path.name,
                    "source_burst_index": b_idx,
                }
            )
        return isolated

    # Single-burst sidecar format (`fg-usdr-cap-v1` or observatory per-burst sidecar).
    n_samples = len(raw) // 2
    expected_samples = meta.get("samples", meta.get("total_samples"))
    if expected_samples is not None and int(expected_samples) != n_samples:
        raise ObservatoryCaptureFailure(
            kind="length_mismatch",
            stage="replay",
            freq_mhz=int(meta.get("freq_mhz", 0)),
            burst_index=0,
            message=f"{iq_path.name}: sample count {n_samples} != metadata {expected_samples}",
        )
    negate_q = iq_fmt_default in ("iq8_qneg", "cap16", "iq8_mirrored")
    complex_samples = sdr.iq8_unpack(raw, negate_q=negate_q)
    rate_msps = int(
        meta.get("rate_msps")
        or (round(float(meta["sample_rate_hz"]) / 1e6) if "sample_rate_hz" in meta else 16)
    )
    freq_mhz = int(
        meta.get("freq_mhz")
        or (round(float(meta["center_freq_hz"]) / 1e6) if "center_freq_hz" in meta else 0)
    )
    cap_us = int(meta.get("capture_us", max(1, int(round(n_samples / float(max(rate_msps, 1)))))))
    gap_us = int(meta.get("gap_us", 0))
    return [
        {
            "seq": int(meta.get("seq", 0)),
            "ts_us": int(meta.get("ts_us", 0)),
            "freq_mhz": freq_mhz,
            "rate_msps": rate_msps,
            "samples": n_samples,
            "bytes": len(raw),
            "byte_offset": 0,
            "gain_mode": str(meta.get("gain_mode", "auto")),
            "gain_code": int(meta.get("gain_code", -1)),
            "iq_fmt": iq_fmt_default,
            "clipped": int(meta.get("clipped", 0)),
            "pll_in_window": bool(meta.get("pll_in_window", True)),
            "crc32": actual_overall_crc,
            "crc_ok": True,
            "capture_us": cap_us,
            "gap_us": gap_us,
            "eta_capture": compute_eta_capture(cap_us, gap_us),
            "guard_ok": bool(meta.get("guard_ok", True)),
            "transport": str(meta.get("transport", "replay")),
            "iq8_bytes": raw,
            "complex_samples": complex_samples,
            "source_meta_name": meta_path.name,
            "source_iq_name": iq_path.name,
            "source_burst_index": 0,
        }
    ]


# =====================================================================
# Source backends: Mock, Replay, Live
# =====================================================================


def default_mock_carriers_for_band(band_plan: dict[str, Any]) -> tuple[MockCarrierSpec, ...]:
    """Return realistic deterministic mock carriers for a given band plan."""
    band = band_plan["band"]
    if band == "eu_band1":
        return (
            MockCarrierSpec(
                freq_mhz=2140.0,
                kind="lte",
                pci=149,
                sfn=348,
                dl_bw_mhz=10.0,
                cfo_hz=38_000.0,
                snr_db=12.0,
                bandwidth_mhz=1.4,
                label="mock_lte_b1_2140",
            ),
            MockCarrierSpec(
                freq_mhz=2156.0,
                kind="nr",
                pci=507,
                sfn=612,
                scs_common_khz=15,
                cfo_hz=-42_000.0,
                snr_db=12.0,
                bandwidth_mhz=3.6,
                label="mock_nr_n1_2156",
            ),
        )
    if band == "eu_band7":
        return (
            MockCarrierSpec(
                freq_mhz=2650.0,
                kind="lte",
                pci=314,
                sfn=712,
                dl_bw_mhz=10.0,
                cfo_hz=-35_000.0,
                snr_db=12.0,
                bandwidth_mhz=1.4,
                label="mock_lte_b7_2650",
            ),
            MockCarrierSpec(
                freq_mhz=2670.0,
                kind="nr",
                pci=222,
                sfn=400,
                scs_common_khz=15,
                cfo_hz=28_000.0,
                snr_db=12.0,
                bandwidth_mhz=3.6,
                label="mock_nr_n7_2670",
            ),
        )
    if band == "ism_24":
        return (
            MockCarrierSpec(
                freq_mhz=2412.0,
                kind="ofdm_ism",
                cfo_hz=5_000.0,
                snr_db=14.0,
                bandwidth_mhz=4.0,
                label="mock_ism_ch1_2412",
            ),
            MockCarrierSpec(
                freq_mhz=2462.0,
                kind="ofdm_ism",
                cfo_hz=-4_000.0,
                snr_db=13.0,
                bandwidth_mhz=4.0,
                label="mock_ism_ch11_2462",
            ),
        )

    # Custom band: place 1 LTE (and 1 NR if span >= 16 MHz) away from 40 MHz harmonics.
    start_mhz = int(band_plan["start_mhz"])
    stop_mhz = int(band_plan["stop_mhz"])
    span = stop_mhz - start_mhz

    def _avoid_40mhz_harmonic(f_mhz: int) -> int:
        if f_mhz % 40 == 0:
            if f_mhz + 4 <= stop_mhz:
                return f_mhz + 4
            if f_mhz - 4 >= start_mhz:
                return f_mhz - 4
        return f_mhz

    if span < 16:
        f1 = _avoid_40mhz_harmonic(start_mhz + span // 2)
        return (
            MockCarrierSpec(
                freq_mhz=float(f1),
                kind="lte",
                pci=149,
                sfn=348,
                dl_bw_mhz=10.0,
                cfo_hz=30_000.0,
                snr_db=12.0,
                bandwidth_mhz=1.4,
                label=f"mock_lte_custom_{f1}",
            ),
        )
    f1 = _avoid_40mhz_harmonic(start_mhz + int(round(0.35 * span)))
    f2 = _avoid_40mhz_harmonic(start_mhz + int(round(0.70 * span)))
    if abs(f2 - f1) < 4:
        f2 = _avoid_40mhz_harmonic(min(stop_mhz, f1 + 8))
    return (
        MockCarrierSpec(
            freq_mhz=float(f1),
            kind="lte",
            pci=149,
            sfn=348,
            dl_bw_mhz=10.0,
            cfo_hz=32_000.0,
            snr_db=12.0,
            bandwidth_mhz=1.4,
            label=f"mock_lte_custom_{f1}",
        ),
        MockCarrierSpec(
            freq_mhz=float(f2),
            kind="nr",
            pci=507,
            sfn=612,
            scs_common_khz=15,
            cfo_hz=-36_000.0,
            snr_db=12.0,
            bandwidth_mhz=3.6,
            label=f"mock_nr_custom_{f2}",
        ),
    )


def _generate_ofdm_block(
    n_samples: int,
    sample_rate_hz: float,
    *,
    center_offset_hz: float,
    bandwidth_hz: float,
    power_total: float,
    seed: int,
    use_numpy: bool | None = None,
) -> list[complex]:
    """Synthesize a deterministic band-limited multi-subcarrier OFDM-like waveform."""
    n_tones = 25
    rng = random.Random(seed)
    sub_freqs = [
        center_offset_hz + ((i / float(max(1, n_tones - 1))) - 0.5) * bandwidth_hz
        for i in range(n_tones)
    ]
    phases = [rng.uniform(-math.pi, math.pi) for _ in range(n_tones)]
    amp = math.sqrt(max(power_total, 1e-18) / n_tones)
    want_np = HAS_NUMPY if use_numpy is None else bool(use_numpy and HAS_NUMPY)
    if want_np:
        k = _np.arange(n_samples, dtype=_np.float64)
        f_arr = _np.asarray(sub_freqs, dtype=_np.float64)[:, None]
        p_arr = _np.asarray(phases, dtype=_np.float64)[:, None]
        sig = amp * _np.sum(_np.exp(1j * (2.0 * math.pi * (f_arr / sample_rate_hz) * k[None, :] + p_arr)), axis=0)
        return sig.tolist()

    out = [0j] * n_samples
    for f_hz, ph in zip(sub_freqs, phases):
        step = 2.0 * math.pi * f_hz / sample_rate_hz
        w = cmath.exp(1j * step)
        cur = amp * cmath.exp(1j * ph)
        for idx in range(n_samples):
            out[idx] += cur
            cur *= w
    return out


class ObservatorySource:
    """Abstract interface shared by ``mock``, ``replay``, and ``live`` backends."""

    def probe_device(self) -> dict[str, Any]:
        raise NotImplementedError

    def capture_single_burst(
        self,
        *,
        freq_mhz: int,
        samples: int,
        rate_msps: int,
        gain: str | int,
        stage: str,
        burst_index: int = 0,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def capture_batch(
        self,
        *,
        freq_mhz: int,
        samples: int,
        rate_msps: int,
        gain: str | int,
        bursts: int,
        stage: str,
        burst_index_offset: int = 0,
        unpack_complex: bool = True,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Acquire ``bursts`` snapshots at ``freq_mhz``, returning ``(ok_bursts, failures)``."""
        ok_bursts: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        for rel_idx in range(bursts):
            b_idx = burst_index_offset + rel_idx
            try:
                rec = self.capture_single_burst(
                    freq_mhz=freq_mhz,
                    samples=samples,
                    rate_msps=rate_msps,
                    gain=gain,
                    stage=stage,
                    burst_index=b_idx,
                    unpack_complex=unpack_complex,
                )
                ok_bursts.append(rec)
            except TypeError:
                rec = self.capture_single_burst(
                    freq_mhz=freq_mhz,
                    samples=samples,
                    rate_msps=rate_msps,
                    gain=gain,
                    stage=stage,
                    burst_index=b_idx,
                )
                ok_bursts.append(rec)
            except ObservatoryCaptureFailure as exc:
                recovery = self.recover_idle()
                failures.append(
                    {
                        "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "stage": exc.stage,
                        "kind": exc.kind,
                        "freq_mhz": exc.freq_mhz,
                        "burst_index": exc.burst_index,
                        "seq": exc.seq,
                        "message": exc.message,
                        "recovery_action": "recover_idle_and_continue",
                        "device_state_after_recovery": {
                            "rf_owner": recovery.get("rf_owner"),
                            "armed": recovery.get("armed"),
                            "baud": recovery.get("baud"),
                        },
                    }
                )
        return ok_bursts, failures

    def recover_idle(self) -> dict[str, Any]:
        raise NotImplementedError

    def finalize(self) -> dict[str, Any]:
        raise NotImplementedError


class MockObservatoryBackend(ObservatorySource):
    """Deterministic synthetic ESP32-S3 radio observatory backend."""

    def __init__(self, cfg: ObservatoryConfig, band_plan: dict[str, Any]) -> None:
        self.cfg = cfg
        self.band_plan = band_plan
        self.carriers: tuple[MockCarrierSpec, ...] = (
            cfg.mock_carriers
            if cfg.mock_carriers is not None
            else default_mock_carriers_for_band(band_plan)
        )
        self.rf_owner = "IDLE"
        self.armed = 0
        self.baud = s3cap.DEFAULT_INIT_BAUD
        self.baud_history: list[int] = [s3cap.DEFAULT_INIT_BAUD]
        self.heap_int_free = 126_768
        self.heap_int_min = 124_756
        self.seq = 0
        self.ts_us = 1_000_000
        self.stage_attempts: dict[str, int] = {"sweep": 0, "capture": 0}
        self.total_attempts = 0
        self.recovery_count = 0
        if cfg.phase_mode == s3cap.PHASE_MODE_JITTER:
            self._jitter_rng: Any = (
                random.Random(cfg.jitter_seed)
                if cfg.jitter_seed is not None
                else random.Random(cfg.mock_seed + 4242)
            )
        else:
            self._jitter_rng = None

    def _snapshot_state(self) -> dict[str, Any]:
        return {
            "source": "mock",
            "fw": "unified-rc1-2",
            "profile": "public_unified",
            "target": "esp32s3",
            "idf": "v6.1.1",
            "baud": self.baud,
            "baud_history": list(self.baud_history),
            "iq_tx": "uart0",
            "rf_owner": self.rf_owner,
            "armed": self.armed,
            "heap_int_free": self.heap_int_free,
            "heap_int_min": self.heap_int_min,
            "sdr_max_samples": SUPPORTED_MAX_SAMPLES,
            "supported_rates_msps": list(SUPPORTED_RATES_MSPS),
            "guard_ok": True,
            "rf_uncertain": False,
            "uart_overflows": 0,
            "recovery_count": self.recovery_count,
        }

    def probe_device(self) -> dict[str, Any]:
        return self._snapshot_state()

    def _match_failure_rule(
        self,
        *,
        stage: str,
        stage_attempt: int,
        freq_mhz: int,
        burst_index: int,
    ) -> MockFailureRule | None:
        for rule in self.cfg.mock_failure_rules:
            if rule.stage not in (stage, "any"):
                continue
            if rule.attempt_index is not None and rule.attempt_index != stage_attempt:
                continue
            if rule.freq_mhz is not None and rule.freq_mhz != freq_mhz:
                continue
            if rule.burst_index is not None and rule.burst_index != burst_index:
                continue
            return rule
        return None

    def _clock_harmonics_in_window(self, center_mhz: float, rate_msps: int) -> list[float]:
        if not self.cfg.mock_include_clock_spurs:
            return []
        base = self.cfg.spur_harmonic_base_mhz
        if base <= 0.0:
            return []
        half_span = 0.45 * float(rate_msps)
        k_lo = int(math.floor((center_mhz - half_span) / base))
        k_hi = int(math.ceil((center_mhz + half_span) / base))
        out: list[float] = []
        for k in range(k_lo, k_hi + 1):
            f_mhz = k * base
            if abs(f_mhz - center_mhz) <= half_span:
                out.append(f_mhz)
        return out

    def _synthesize_burst_samples(
        self,
        *,
        freq_mhz: int,
        samples: int,
        rate_msps: int,
        stage: str,
        burst_index: int,
        seq: int,
    ) -> bytes:
        fs_hz = float(rate_msps) * 1e6
        want_np = HAS_NUMPY if self.cfg.mock_use_numpy is None else bool(self.cfg.mock_use_numpy and HAS_NUMPY)
        burst_seed = self.cfg.mock_seed + seq * 97 + freq_mhz * 13 + burst_index * 7

        # Check if there is an exact on-channel LTE/NR carrier during Stage 4 capture.
        on_channel_cellular: MockCarrierSpec | None = None
        if stage == "capture" and rate_msps == 16:
            for c in self.carriers:
                if c.kind == "lte" and samples >= 3500 and abs(c.freq_mhz - float(freq_mhz)) <= 0.51:
                    on_channel_cellular = c
                    break
                if c.kind == "nr" and samples >= 6144 and abs(c.freq_mhz - float(freq_mhz)) <= 0.51:
                    on_channel_cellular = c
                    break

        if on_channel_cellular is not None:
            residual_offset_hz = (on_channel_cellular.freq_mhz - float(freq_mhz)) * 1e6
            if on_channel_cellular.kind == "lte":
                sfn_val = (on_channel_cellular.sfn + burst_index) % 1024
                can_pbch = samples >= 8192
                use_wp3_synth = (
                    can_pbch
                    and samples == SUPPORTED_MAX_SAMPLES
                    and (
                        on_channel_cellular.num_tx_ports > 1
                        or on_channel_cellular.channel_profile.lower() != "awgn"
                        or bool(on_channel_cellular.spurs)
                        or on_channel_cellular.dc_offset_lsb is not None
                    )
                )
                if use_wp3_synth and on_channel_cellular.pci is not None:
                    dc_pair = on_channel_cellular.dc_offset_lsb or self.cfg.mock_dc_offset
                    syn_mp = cds.synthesize_lte_multiport_burst_16msps(
                        on_channel_cellular.pci,
                        num_tx_ports=on_channel_cellular.num_tx_ports,
                        channel_profile=on_channel_cellular.channel_profile,
                        snr_db=on_channel_cellular.snr_db,
                        cfo_hz=on_channel_cellular.cfo_hz + residual_offset_hz,
                        dl_bw_mhz=on_channel_cellular.dl_bw_mhz,
                        sfn=sfn_val,
                        dc_offset_lsb=complex(dc_pair[0], dc_pair[1]),
                        spurs=on_channel_cellular.spurs,
                        quantize_iq8=True,
                        seed=burst_seed,
                        use_numpy=want_np,
                    )
                    assert syn_mp["iq8_bytes"] is not None
                    return bytes(syn_mp["iq8_bytes"])
                syn = sdr.synthesize_lte_burst_16msps(
                    on_channel_cellular.pci,
                    total_samples=samples,
                    sss_offset_192=None if can_pbch else 40,
                    snr_db=on_channel_cellular.snr_db,
                    cfo_hz=on_channel_cellular.cfo_hz + residual_offset_hz,
                    subframe=0,
                    include_pbch=can_pbch,
                    dl_bw_mhz=on_channel_cellular.dl_bw_mhz,
                    sfn=sfn_val,
                    seed=burst_seed,
                    quantize_iq8=False,
                    use_numpy=want_np,
                )
            else:
                sfn_val = (on_channel_cellular.sfn + burst_index) % 1024
                syn = sdr.synthesize_nr_burst_16msps(
                    on_channel_cellular.pci,
                    total_samples=samples,
                    snr_db=on_channel_cellular.snr_db,
                    cfo_hz=on_channel_cellular.cfo_hz + residual_offset_hz,
                    include_pbch=True,
                    sfn=sfn_val,
                    scs_common_khz=on_channel_cellular.scs_common_khz,
                    seed=burst_seed,
                    quantize_iq8=False,
                    use_numpy=want_np,
                )
            sig = list(syn["samples"])
            base_power = sum(z.real * z.real + z.imag * z.imag for z in sig) / max(1, len(sig))
            # Add any in-window internal clock harmonic spurs (e.g., 2160 MHz when tuned to 2156 MHz).
            harmonics = self._clock_harmonics_in_window(float(freq_mhz), rate_msps)
            if harmonics:
                spur_amp = math.sqrt(max(base_power, 1e-6) * 0.25)
                if want_np:
                    arr = _np.asarray(sig, dtype=_np.complex128)
                    k_idx = _np.arange(samples, dtype=_np.float64)
                    for fh in harmonics:
                        f_off = (fh - float(freq_mhz)) * 1e6
                        if abs(f_off) > 500_000.0:  # avoid corrupting on-center cellular carrier directly
                            arr = arr + spur_amp * _np.exp(2j * math.pi * (f_off / fs_hz) * k_idx)
                    sig = arr.tolist()
                else:
                    for fh in harmonics:
                        f_off = (fh - float(freq_mhz)) * 1e6
                        if abs(f_off) > 500_000.0:
                            step = 2.0 * math.pi * f_off / fs_hz
                            for idx in range(samples):
                                sig[idx] += spur_amp * cmath.exp(1j * step * idx)
        else:
            # Sweep burst or non-cellular ISM burst: flat wideband AWGN + wideband carriers + CW clock spurs.
            noise_pwr_full = 1.0
            if want_np:
                np_rng = _np.random.default_rng(burst_seed)
                sigma = math.sqrt(noise_pwr_full / 2.0)
                arr = np_rng.normal(0.0, sigma, samples) + 1j * np_rng.normal(0.0, sigma, samples)
                sig = arr.tolist()
            else:
                rng = random.Random(burst_seed)
                sigma = math.sqrt(noise_pwr_full / 2.0)
                sig = [complex(rng.gauss(0.0, sigma), rng.gauss(0.0, sigma)) for _ in range(samples)]

            half_pass = 0.44 * float(rate_msps)
            for c_idx, carrier in enumerate(self.carriers):
                off_mhz = carrier.freq_mhz - float(freq_mhz)
                if abs(off_mhz) > half_pass:
                    continue
                bw_mhz = carrier.bandwidth_mhz or (
                    1.4 if carrier.kind == "lte" else (3.6 if carrier.kind == "nr" else 4.0)
                )
                if carrier.kind == "cw_spur":
                    spur_pwr = (noise_pwr_full / 256.0) * (10.0 ** (carrier.snr_db / 10.0))
                    amp = math.sqrt(spur_pwr)
                    step = 2.0 * math.pi * (off_mhz * 1e6) / fs_hz
                    for idx in range(samples):
                        sig[idx] += amp * cmath.exp(1j * step * idx)
                else:
                    # Target carrier PSD `snr_db` above noise PSD inside carrier bandwidth.
                    inband_noise_pwr = noise_pwr_full * (bw_mhz / float(rate_msps))
                    carrier_pwr = inband_noise_pwr * (10.0 ** (carrier.snr_db / 10.0))
                    block = _generate_ofdm_block(
                        samples,
                        fs_hz,
                        center_offset_hz=off_mhz * 1e6 + carrier.cfo_hz,
                        bandwidth_hz=bw_mhz * 1e6,
                        power_total=carrier_pwr,
                        seed=burst_seed + 1009 * (c_idx + 1),
                        use_numpy=want_np,
                    )
                    sig = [a + b for a, b in zip(sig, block)]

            # Inject strong narrowband 40 MHz ESP32-S3 crystal harmonics (+22 dB per-bin SNR).
            harmonics = self._clock_harmonics_in_window(float(freq_mhz), rate_msps)
            if harmonics:
                # Per-bin noise power at FFT=256 is ~noise_pwr_full/256; +24 dB tone is unmistakably louder than carriers.
                spur_pwr = (noise_pwr_full / 256.0) * (10.0 ** (24.0 / 10.0))
                spur_amp = math.sqrt(spur_pwr)
                if want_np:
                    arr = _np.asarray(sig, dtype=_np.complex128)
                    k_idx = _np.arange(samples, dtype=_np.float64)
                    for fh in harmonics:
                        f_off = (fh - float(freq_mhz)) * 1e6
                        arr = arr + spur_amp * _np.exp(2j * math.pi * (f_off / fs_hz) * k_idx)
                    sig = arr.tolist()
                else:
                    for fh in harmonics:
                        f_off = (fh - float(freq_mhz)) * 1e6
                        step = 2.0 * math.pi * f_off / fs_hz
                        for idx in range(samples):
                            sig[idx] += spur_amp * cmath.exp(1j * step * idx)

        # Scale AC waveform to ~68 LSB peak, then add realistic S3 direct-conversion static DC offset
        # so total peak stays safely below 127 LSB (0% clipping) while exercising remove_dc=True.
        dc_i, dc_q = self.cfg.mock_dc_offset
        dc_max = max(abs(dc_i), abs(dc_q))
        ac_headroom = max(32.0, 114.0 - dc_max)
        peak = max((max(abs(z.real), abs(z.imag)) for z in sig), default=1.0)
        scale = ac_headroom / max(peak, 1e-12)
        dc_c = complex(dc_i, dc_q)
        scaled = [z * scale + dc_c for z in sig]
        return sdr.iq8_pack(scaled, negate_q=True, scale=1.0)

    def capture_single_burst(
        self,
        *,
        freq_mhz: int,
        samples: int,
        rate_msps: int,
        gain: str | int,
        stage: str,
        burst_index: int = 0,
        unpack_complex: bool = True,
    ) -> dict[str, Any]:
        self.total_attempts += 1
        self.stage_attempts[stage] = self.stage_attempts.get(stage, 0) + 1
        attempt_idx = self.stage_attempts[stage]

        # Simulate baud switch if configured for 1 Mbaud capture.
        if self.cfg.capture_baud != self.baud:
            self.baud = self.cfg.capture_baud
            self.baud_history.append(self.baud)

        self.rf_owner = "SDR_RX"
        rule = self._match_failure_rule(
            stage=stage,
            stage_attempt=attempt_idx,
            freq_mhz=freq_mhz,
            burst_index=burst_index,
        )

        if rule is not None and rule.kind == "timeout":
            raise ObservatoryCaptureFailure(
                kind="timeout",
                stage=stage,
                freq_mhz=freq_mhz,
                burst_index=burst_index,
                seq=self.seq,
                message=rule.message or f"mock injected UART timeout at {freq_mhz} MHz burst #{burst_index}",
            )

        if rule is not None and rule.kind == "device_error":
            raise ObservatoryCaptureFailure(
                kind="device_error",
                stage=stage,
                freq_mhz=freq_mhz,
                burst_index=burst_index,
                seq=self.seq,
                message=rule.message or f"mock injected USDR_CAP_END ok=0 step=rf_uncertain at {freq_mhz} MHz",
            )

        seq = self.seq
        self.seq += 1
        cap_us = max(1, int(round(samples / float(rate_msps))))
        applied_jitter_ms = 0.0
        if seq == 0:
            gap_us = 0
        else:
            gap_us = int(self.cfg.mock_inter_burst_gap_us)
            if self._jitter_rng is not None and stage == "capture":
                applied_jitter_ms = float(
                    self._jitter_rng.uniform(self.cfg.jitter_min_ms, self.cfg.jitter_max_ms)
                )
                gap_us += int(round(applied_jitter_ms * 1000.0))
        self.ts_us += gap_us + cap_us

        payload = self._synthesize_burst_samples(
            freq_mhz=freq_mhz,
            samples=samples,
            rate_msps=rate_msps,
            stage=stage,
            burst_index=burst_index,
            seq=seq,
        )
        expected_crc = s3cap.crc32_hex(payload)
        wire_payload = bytearray(payload)

        if rule is not None and rule.kind == "crc" and wire_payload:
            wire_payload[min(16, len(wire_payload) - 1)] ^= 0xFF

        gain_mode = "auto" if str(gain).strip().lower() == "auto" else "manual"
        gain_code = -1 if gain_mode == "auto" else int(gain)
        header = {
            "seq": seq,
            "ts_us": self.ts_us,
            "freq_mhz": int(freq_mhz),
            "rate_msps": int(rate_msps),
            "samples": int(samples),
            "bytes": int(samples * 2),
            "gain_mode": gain_mode,
            "gain_code": gain_code,
            "iq_fmt": "iq8_qneg",
            "clipped": 0,
            "pll_in_window": True,
            "crc32": expected_crc,
            "capture_us": cap_us,
            "gap_us": gap_us,
        }
        footer = {
            "ok": True,
            "seq": seq,
            "samples": int(samples),
            "bytes": int(samples * 2),
            "crc32": expected_crc,
            "guard_ok": True,
            "transport": "uart0",
        }
        try:
            validated = s3cap.validate_iq8_burst(
                header, bytes(wire_payload), footer, compute_stats=unpack_complex
            )
        except s3cap.IqCaptureError as exc:
            raise ObservatoryCaptureFailure(
                kind="crc_mismatch",
                stage=stage,
                freq_mhz=freq_mhz,
                burst_index=burst_index,
                seq=seq,
                message=str(exc),
            ) from exc
        finally:
            self.rf_owner = "IDLE"

        validated["eta_capture"] = compute_eta_capture(cap_us, gap_us)
        validated["applied_jitter_ms"] = round(applied_jitter_ms, 4)
        validated["iq8_bytes"] = bytes(wire_payload)
        if unpack_complex:
            validated["complex_samples"] = sdr.iq8_unpack(bytes(wire_payload), negate_q=True)
        return validated

    def recover_idle(self) -> dict[str, Any]:
        self.recovery_count += 1
        self.rf_owner = "IDLE"
        self.armed = 0
        if self.baud != s3cap.DEFAULT_INIT_BAUD:
            self.baud = s3cap.DEFAULT_INIT_BAUD
            self.baud_history.append(self.baud)
        return self._snapshot_state()

    def finalize(self) -> dict[str, Any]:
        self.rf_owner = "IDLE"
        self.armed = 0
        if self.baud != s3cap.DEFAULT_INIT_BAUD:
            self.baud = s3cap.DEFAULT_INIT_BAUD
            self.baud_history.append(self.baud)
        return self._snapshot_state()


class ReplayObservatoryBackend(ObservatorySource):
    """Offline replay backend for single-burst, multi-burst, directory, or manifest captures."""

    def __init__(self, cfg: ObservatoryConfig) -> None:
        self.cfg = cfg
        if cfg.replay_path is None:
            raise ValueError("ReplayObservatoryBackend requires cfg.replay_path")
        self.replay_path = Path(cfg.replay_path)
        if not self.replay_path.exists():
            raise FileNotFoundError(f"replay path does not exist: {self.replay_path}")

        self.load_failures: list[dict[str, Any]] = []
        self.sweep_by_freq: dict[int, list[dict[str, Any]]] = {}
        self.capture_by_freq: dict[int, list[dict[str, Any]]] = {}
        self.is_observatory_bundle = False
        self.replay_device_meta: dict[str, Any] = {}
        self._load_sources()

    def _is_iq_sidecar(self, json_path: Path) -> bool:
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            return False
        if not isinstance(data, dict):
            return False
        if "iq_file" in data:
            return True
        if json_path.with_suffix(".iq8").is_file() and (
            "samples" in data or "total_samples" in data or "bursts" in data
        ):
            return True
        return False

    def _load_one_file(self, target: Path, bucket: dict[int, list[dict[str, Any]]]) -> None:
        try:
            bursts = load_iq8_bursts_isolated(target)
        except ObservatoryCaptureFailure as exc:
            self.load_failures.append(
                {
                    "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "stage": "replay_load",
                    "kind": exc.kind,
                    "freq_mhz": exc.freq_mhz,
                    "burst_index": exc.burst_index,
                    "seq": exc.seq,
                    "message": exc.message,
                    "recovery_action": "skip_corrupt_capture",
                    "device_state_after_recovery": {"rf_owner": "IDLE", "armed": 0, "baud": 115200},
                }
            )
            return
        for b in bursts:
            bucket.setdefault(int(b["freq_mhz"]), []).append(b)

    def _load_manifest_json(self, manifest_path: Path) -> bool:
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            return False
        if not isinstance(data, dict):
            return False
        base = manifest_path.parent
        # Case 1: observatory_summary.json produced by this pipeline.
        if data.get("schema_version") == SCHEMA_VERSION:
            self.is_observatory_bundle = True
            self.replay_device_meta = dict(data.get("initial_device_state") or {})
            seen_sw: set[Path] = set()
            for sw in data.get("sweep", {}).get("points", []):
                mf = sw.get("meta_file")
                if mf:
                    cand_p = (base / mf).resolve()
                    if cand_p.is_file() and cand_p not in seen_sw:
                        seen_sw.add(cand_p)
                        self._load_one_file(cand_p, self.sweep_by_freq)
            seen_cap: set[Path] = set()
            for b in data.get("captures", {}).get("bursts", []):
                mf = b.get("meta_file")
                if mf:
                    cand_p = (base / mf).resolve()
                    if cand_p.is_file() and cand_p not in seen_cap:
                        seen_cap.add(cand_p)
                        self._load_one_file(cand_p, self.capture_by_freq)
            # If interrupted or capture_only left bursts indexed in segments_index.json, load them too.
            if not seen_cap and (base / "segments_index.json").is_file():
                self._load_segments_index_file(base / "segments_index.json")
            return True

        # Case 1b: segments_index.json produced by Sprint 4 segmented storage.
        if data.get("schema_version") == SEGMENTS_INDEX_SCHEMA:
            self.is_observatory_bundle = True
            return self._load_segments_index_file(manifest_path)

        # Case 2: generic manifest listing `sweep_captures` / `captures` / `files`.
        found = False
        for key, target_bucket in (
            ("sweep_captures", self.sweep_by_freq),
            ("sweep_files", self.sweep_by_freq),
            ("candidate_captures", self.capture_by_freq),
            ("captures", self.capture_by_freq),
            ("files", self.capture_by_freq),
        ):
            entries = data.get(key)
            if isinstance(entries, list) and entries:
                found = True
                for item in entries:
                    rel = item.get("meta_file") or item.get("path") or item.get("file") if isinstance(item, dict) else str(item)
                    if rel:
                        p = (base / rel) if not Path(rel).is_absolute() else Path(rel)
                        if p.is_file():
                            self._load_one_file(p, target_bucket)
        return found

    def _load_segments_index_file(self, index_path: Path) -> bool:
        try:
            idx_doc = json.loads(index_path.read_text(encoding="utf-8"))
        except Exception:
            return False
        if not isinstance(idx_doc, dict):
            return False
        segs = idx_doc.get("segments")
        if not isinstance(segs, list):
            return False
        base = index_path.parent
        dev_file = base / "device_state.json"
        if dev_file.is_file() and not self.replay_device_meta:
            try:
                dev_data = json.loads(dev_file.read_text(encoding="utf-8"))
                self.replay_device_meta = dict(dev_data.get("initial") or {})
            except Exception:
                pass
        seen: set[Path] = set()
        for seg in segs:
            if not isinstance(seg, dict):
                continue
            rel = seg.get("iq_meta_file") or seg.get("iq_file")
            if not rel:
                continue
            cand_p = (base / str(rel)).resolve()
            if cand_p.is_file() and cand_p not in seen:
                seen.add(cand_p)
                self._load_one_file(cand_p, self.capture_by_freq)
        sweep_dir = base / "sweep"
        if sweep_dir.is_dir() and not self.sweep_by_freq:
            for jf in sorted(sweep_dir.glob("*.json")):
                if self._is_iq_sidecar(jf):
                    self._load_one_file(jf, self.sweep_by_freq)
        return True

    def _load_sources(self) -> None:
        p = self.replay_path
        if p.is_file():
            if p.suffix == ".json" and not self._is_iq_sidecar(p):
                if self._load_manifest_json(p):
                    self._finalize_loaded_buckets()
                    return
                raise ValueError(f"JSON file {p} is neither an IQ8 sidecar nor a supported manifest")
            self._load_one_file(p, self.capture_by_freq)
            self._finalize_loaded_buckets()
            return

        # Directory input: check for observatory bundle layout first (summary or crash-safe segments_index).
        summary_file = p / "observatory_summary.json"
        seg_index_file = p / "segments_index.json"
        if summary_file.is_file() and self._load_manifest_json(summary_file):
            self._finalize_loaded_buckets()
            return
        if seg_index_file.is_file() and self._load_segments_index_file(seg_index_file):
            self.is_observatory_bundle = True
            self._finalize_loaded_buckets()
            return

        sweep_dir = p / "sweep"
        cap_dir = p / "captures"
        seg_dir = p / "segments"
        if sweep_dir.is_dir() or cap_dir.is_dir() or seg_dir.is_dir():
            self.is_observatory_bundle = True
            dev_file = p / "device_state.json"
            if dev_file.is_file():
                try:
                    dev_data = json.loads(dev_file.read_text(encoding="utf-8"))
                    self.replay_device_meta = dict(dev_data.get("initial") or {})
                except Exception:
                    pass
            if sweep_dir.is_dir():
                for jf in sorted(sweep_dir.glob("*.json")):
                    if self._is_iq_sidecar(jf):
                        self._load_one_file(jf, self.sweep_by_freq)
            if seg_dir.is_dir():
                for jf in sorted(seg_dir.glob("seg_*/segment_iq.json")):
                    if self._is_iq_sidecar(jf):
                        self._load_one_file(jf, self.capture_by_freq)
            if cap_dir.is_dir() and not self.capture_by_freq:
                for jf in sorted(cap_dir.glob("*.json")):
                    if self._is_iq_sidecar(jf):
                        self._load_one_file(jf, self.capture_by_freq)
            self._finalize_loaded_buckets()
            return

        # Flat directory of .json + .iq8 files (also inspect immediate manifest.json if present).
        manifest_file = p / "manifest.json"
        if manifest_file.is_file() and self._load_manifest_json(manifest_file):
            self._finalize_loaded_buckets()
            return

        for jf in sorted(p.glob("*.json")):
            if self._is_iq_sidecar(jf):
                self._load_one_file(jf, self.capture_by_freq)
        self._finalize_loaded_buckets()

    def _finalize_loaded_buckets(self) -> None:
        # If no separate sweep captures existed, reuse captured bursts for spectrum sweep
        # (computing per-burst spectra, never concatenating bursts!).
        if not self.sweep_by_freq and self.capture_by_freq:
            self.sweep_by_freq = {f: list(bs) for f, bs in self.capture_by_freq.items()}
        elif not self.capture_by_freq and self.sweep_by_freq:
            self.capture_by_freq = {f: list(bs) for f, bs in self.sweep_by_freq.items()}
        for bucket in (self.sweep_by_freq, self.capture_by_freq):
            for f in bucket:
                bucket[f].sort(key=lambda b: (int(b["ts_us"]), int(b["seq"])))

    def available_sweep_freqs(self) -> list[int]:
        return sorted(self.sweep_by_freq.keys())

    def available_capture_freqs(self) -> list[int]:
        return sorted(self.capture_by_freq.keys())

    def probe_device(self) -> dict[str, Any]:
        all_bursts = [b for bs in self.capture_by_freq.values() for b in bs]
        max_s = max((int(b["samples"]) for b in all_bursts), default=SUPPORTED_MAX_SAMPLES)
        meta = self.replay_device_meta
        return {
            "source": "replay",
            "fw": str(meta.get("fw", "replay-offline")),
            "profile": str(meta.get("profile", "replay_offline")),
            "target": str(meta.get("target", "esp32s3")),
            "idf": str(meta.get("idf", "offline")),
            "baud": s3cap.DEFAULT_INIT_BAUD,
            "iq_tx": "replay_file",
            "rf_owner": "IDLE",
            "armed": 0,
            "heap_int_free": meta.get("heap_int_free"),
            "heap_int_min": meta.get("heap_int_min"),
            "sdr_max_samples": max(SUPPORTED_MAX_SAMPLES, max_s),
            "supported_rates_msps": list(SUPPORTED_RATES_MSPS),
            "guard_ok": True,
            "rf_uncertain": False,
            "uart_overflows": 0,
            "replay_input_name": self.replay_path.name,
            "replayed_sweep_freqs": self.available_sweep_freqs(),
            "replayed_capture_freqs": self.available_capture_freqs(),
        }

    def capture_single_burst(
        self,
        *,
        freq_mhz: int,
        samples: int,
        rate_msps: int,
        gain: str | int,
        stage: str,
        burst_index: int = 0,
    ) -> dict[str, Any]:
        del samples, rate_msps, gain
        bucket = self.sweep_by_freq if stage == "sweep" else self.capture_by_freq
        items = bucket.get(int(freq_mhz))
        if not items or burst_index >= len(items):
            raise ObservatoryCaptureFailure(
                kind="replay_missing_burst",
                stage=stage,
                freq_mhz=freq_mhz,
                burst_index=burst_index,
                message=f"no replayed burst at {freq_mhz} MHz index {burst_index}",
            )
        return dict(items[burst_index])

    def capture_batch(
        self,
        *,
        freq_mhz: int,
        samples: int,
        rate_msps: int,
        gain: str | int,
        bursts: int,
        stage: str,
        burst_index_offset: int = 0,
        unpack_complex: bool = True,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        del samples, rate_msps, gain, burst_index_offset, unpack_complex
        bucket = self.sweep_by_freq if stage == "sweep" else self.capture_by_freq
        items = bucket.get(int(freq_mhz), [])
        if not items:
            return [], [
                {
                    "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "stage": stage,
                    "kind": "replay_missing_frequency",
                    "freq_mhz": int(freq_mhz),
                    "burst_index": None,
                    "seq": None,
                    "message": f"replay archive has no bursts at {freq_mhz} MHz",
                    "recovery_action": "skip_missing_frequency",
                    "device_state_after_recovery": {"rf_owner": "IDLE", "armed": 0, "baud": 115200},
                }
            ]
        # Return all available isolated bursts for this frequency (up to requested cap if larger,
        # or all replayed bursts when replaying a saved bundle so none are silently dropped).
        selected = items if stage == "capture" else items[: max(1, bursts)]
        return [dict(b) for b in selected], []

    def recover_idle(self) -> dict[str, Any]:
        return self.probe_device()

    def finalize(self) -> dict[str, Any]:
        return self.probe_device()


class LiveObservatoryBackend(ObservatorySource):
    """Live ESP32-S3 UART0 / Native USB-Serial/JTAG / Flipper bridge backend with safe teardown."""

    def __init__(self, cfg: ObservatoryConfig, *, ser: Any = None) -> None:
        self.cfg = cfg
        if ser is None:
            ok, info = s3cap.check_pyserial_available()
            if not ok:
                raise ObservatoryError(f"live mode requires pyserial: {info}")
        if cfg.transport == "usb_jtag":
            client_transport = s3cap.TRANSPORT_USB_JTAG
        elif cfg.transport == "flipper-bridge":
            client_transport = s3cap.TRANSPORT_UART0
        else:
            client_transport = s3cap.TRANSPORT_AUTO
        self.client = s3cap.S3IqCaptureClient(
            port=cfg.port,
            init_baud=s3cap.DEFAULT_INIT_BAUD,
            capture_baud=cfg.capture_baud,
            revert_s=cfg.revert_s,
            transport=client_transport,
            ser=ser,
        )
        self._closed = False
        self.last_deadline_s: float | None = None

    def _query_prefixed(self, cmd: str, prefix: str, deadline_s: float = 3.0) -> str | None:
        self.client.send_line(cmd)
        end = time.monotonic() + deadline_s
        while time.monotonic() < end:
            rem = max(0.05, end - time.monotonic())
            try:
                line = self.client.read_line(deadline_s=rem)
            except TimeoutError:
                return None
            if not line:
                continue
            if line.startswith(prefix):
                return line
            if line.startswith("UERR"):
                return None
        return None

    def probe_device(self) -> dict[str, Any]:
        if self.client.current_baud != s3cap.DEFAULT_INIT_BAUD:
            self.client.revert_baud()
        uinfo_line = self._query_prefixed("UINFO", "UINFO ")
        ustatus_line = self._query_prefixed("USTATUS", "USTATUS ")
        umem_line = self._query_prefixed("UMEM", "UMEM ")
        utx_line = self._query_prefixed("UTX_STATUS", "UTX_STATUS ")

        state: dict[str, Any] = {
            "source": "live",
            "transport": self.cfg.transport,
            "baud": self.client.current_baud,
            "rf_owner": "UNKNOWN",
            "armed": 0,
            "heap_int_free": None,
            "heap_int_min": None,
            "sdr_max_samples": SUPPORTED_MAX_SAMPLES,
            "supported_rates_msps": list(SUPPORTED_RATES_MSPS),
            "guard_ok": True,
            "rf_uncertain": False,
        }
        if uinfo_line:
            state.update(parse_uinfo_line(uinfo_line))
        if ustatus_line:
            ust = parse_ustatus_line(ustatus_line)
            if not ust.get("console"):
                ust.pop("console", None)
            if not ust.get("iq_tx"):
                ust.pop("iq_tx", None)
            state.update(ust)
        if umem_line:
            state.update(parse_umem_line(umem_line))
        if utx_line:
            tx_info = parse_utx_status_line(utx_line)
            state["armed"] = tx_info["armed"]
            if state.get("rf_owner") == "UNKNOWN":
                state["rf_owner"] = tx_info["rf_owner"]
        detected_tx = s3cap.transport_from_device_reply(state)
        if detected_tx == s3cap.TRANSPORT_USB_JTAG:
            self.client.resolved_transport = s3cap.TRANSPORT_USB_JTAG
        elif detected_tx == s3cap.TRANSPORT_UART0 and self.client.resolved_transport is None:
            self.client.resolved_transport = s3cap.TRANSPORT_UART0
        state["resolved_transport"] = self.client.resolved_transport or detected_tx or s3cap.TRANSPORT_UART0
        return state

    def capture_single_burst(
        self,
        *,
        freq_mhz: int,
        samples: int,
        rate_msps: int,
        gain: str | int,
        stage: str,
        burst_index: int = 0,
    ) -> dict[str, Any]:
        bursts_out, failures = self.capture_batch(
            freq_mhz=freq_mhz,
            samples=samples,
            rate_msps=rate_msps,
            gain=gain,
            bursts=1,
            stage=stage,
        )
        if failures:
            f0 = failures[0]
            raise ObservatoryCaptureFailure(
                kind=str(f0["kind"]),
                stage=stage,
                freq_mhz=freq_mhz,
                burst_index=burst_index,
                message=str(f0["message"]),
            )
        return bursts_out[0]

    def capture_batch(
        self,
        *,
        freq_mhz: int,
        samples: int,
        rate_msps: int,
        gain: str | int,
        bursts: int,
        stage: str,
        burst_index_offset: int = 0,
        unpack_complex: bool = True,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        ok_bursts: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        is_usb_jtag = (
            self.cfg.transport == "usb_jtag"
            or self.client.detect_transport() == s3cap.TRANSPORT_USB_JTAG
        )
        eff_baud = (
            self.cfg.capture_baud
            if (self.cfg.transport == "direct" and not is_usb_jtag)
            else s3cap.DEFAULT_INIT_BAUD
        )
        eff_transport = s3cap.TRANSPORT_USB_JTAG if is_usb_jtag else s3cap.TRANSPORT_UART0
        eff_phase_mode = self.cfg.phase_mode if stage == "capture" else s3cap.PHASE_MODE_FIXED
        eff_deadline = (
            float(self.cfg.deadline_s)
            if self.cfg.deadline_s is not None
            else s3cap.estimate_capture_timeout_s(
                bursts,
                samples,
                eff_baud,
                transport=eff_transport,
                phase_mode=eff_phase_mode,
                jitter_max_ms=self.cfg.jitter_max_ms if eff_phase_mode == s3cap.PHASE_MODE_JITTER else 0.0,
            )
        )
        self.last_deadline_s = eff_deadline
        try:
            if (
                not is_usb_jtag
                and self.cfg.transport == "direct"
                and self.cfg.capture_baud != s3cap.DEFAULT_INIT_BAUD
                and self.client.current_baud != self.cfg.capture_baud
            ):
                self.client.switch_to_capture_baud()
            capture_kwargs: dict[str, Any] = {
                "freq_mhz": freq_mhz,
                "samples": samples,
                "rate_msps": rate_msps,
                "gain": gain,
                "bursts": bursts,
                "deadline_s": eff_deadline,
                "compute_stats": unpack_complex,
                "phase_mode": eff_phase_mode,
                "jitter_min_ms": self.cfg.jitter_min_ms,
                "jitter_max_ms": self.cfg.jitter_max_ms,
                "jitter_seed": self.cfg.jitter_seed,
            }
            res = self.client.capture(**capture_kwargs)
            raw = bytes(res["payload"])
            for b_idx, b in enumerate(res["bursts"]):
                off = int(b["byte_offset"])
                nbytes = int(b["bytes"])
                chunk = raw[off : off + nbytes]
                rec = dict(b)
                rec["eta_capture"] = compute_eta_capture(int(b["capture_us"]), int(b["gap_us"]))
                rec["iq8_bytes"] = chunk
                if unpack_complex:
                    rec["complex_samples"] = sdr.iq8_unpack(chunk, negate_q=True)
                rec["burst_index"] = burst_index_offset + b_idx
                ok_bursts.append(rec)
        except (s3cap.IqCaptureError, TimeoutError, OSError, ValueError) as exc:
            kind = "timeout" if isinstance(exc, TimeoutError) else (
                "crc_mismatch" if "CRC32" in str(exc) else "device_error"
            )
            recovery = self.recover_idle()
            failures.append(
                {
                    "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "stage": stage,
                    "kind": kind,
                    "freq_mhz": int(freq_mhz),
                    "burst_index": None,
                    "seq": None,
                    "message": str(exc),
                    "recovery_action": "revert_baud_and_recover_idle",
                    "device_state_after_recovery": {
                        "rf_owner": recovery.get("rf_owner"),
                        "armed": recovery.get("armed"),
                        "baud": recovery.get("baud"),
                    },
                }
            )
        finally:
            self.client.revert_baud()
        return ok_bursts, failures

    def recover_idle(self) -> dict[str, Any]:
        self.client.revert_baud()
        state = self.probe_device()
        if state.get("rf_owner") != "IDLE" or int(state.get("armed", 0)) != 0:
            self._query_prefixed("USTOP", "USTOP ")
            if int(state.get("armed", 0)) != 0:
                self._query_prefixed("UTX_DISARM", "UTX_DISARM ")
            state = self.probe_device()
        return state

    def finalize(self) -> dict[str, Any]:
        try:
            state = self.recover_idle()
            state["baud_reverted_to_115200"] = self.client.baud_reverted
            return state
        finally:
            if not self._closed:
                self.client.close()
                self._closed = True


# =====================================================================
# Step 3: Candidate selection & static DC / clock harmonic spur filter
# =====================================================================


def _classify_spur_frequency(
    freq_hz: float,
    *,
    bandwidth_hz: float,
    bin_hz: float,
    sweep_centers_hz: Sequence[float],
    cfg: ObservatoryConfig,
) -> tuple[bool, str | None]:
    """Identify known static DC residuals, internal clock harmonics, and masked spurs."""
    freq_mhz = freq_hz / 1e6

    # 1. Explicit user-supplied spur mask.
    for sp_mhz in cfg.extra_spur_mhz:
        if abs(freq_hz - sp_mhz * 1e6) <= cfg.spur_tolerance_hz:
            return True, f"explicit_spur_mask ({sp_mhz:.3f} MHz)"

    # 2. Internal ESP32-S3 crystal harmonic spurs (default 40 MHz multiples, narrowband CW).
    if cfg.spur_harmonic_base_mhz > 0.0:
        harmonic_n = int(round(freq_mhz / cfg.spur_harmonic_base_mhz))
        harmonic_hz = harmonic_n * cfg.spur_harmonic_base_mhz * 1e6
        if abs(freq_hz - harmonic_hz) <= cfg.spur_tolerance_hz:
            # Distinguish narrowband CW clock spur from a wide multi-MHz carrier.
            if bandwidth_hz <= max(650_000.0, 5.0 * bin_hz):
                return (
                    True,
                    f"internal_clock_harmonic ({harmonic_n}x{cfg.spur_harmonic_base_mhz:.0f} MHz = {harmonic_hz / 1e6:.1f} MHz)",
                )

    # 3. Narrowband static DC leakage right on a sweep LO center.
    if bandwidth_hz <= max(250_000.0, 3.0 * bin_hz):
        for cf_hz in sweep_centers_hz:
            if abs(freq_hz - cf_hz) <= cfg.dc_guard_hz:
                return True, f"static_dc_residual (LO {cf_hz / 1e6:.1f} MHz)"

    return False, None


def _build_channelized_grid(
    freqs_hz: Sequence[float],
    psd_linear: Sequence[float | None],
    *,
    channel_bw_hz: float = 500_000.0,
) -> tuple[list[float], list[float]]:
    """Average valid panorama PSD bins onto a coarser channel grid for wideband CA-CFAR."""
    valid = [(float(f), float(p)) for f, p in zip(freqs_hz, psd_linear) if p is not None]
    if not valid:
        return [], []
    f0 = valid[0][0]
    f_end = valid[-1][0]
    n_ch = max(1, int(math.floor((f_end - f0) / channel_bw_hz)) + 1)
    buckets: list[list[float]] = [[] for _ in range(n_ch)]
    for f, p in valid:
        idx = min(n_ch - 1, max(0, int((f - f0) / channel_bw_hz)))
        buckets[idx].append(p)
    ch_freqs: list[float] = []
    ch_psd: list[float] = []
    for i, vals in enumerate(buckets):
        if vals:
            ch_freqs.append(f0 + (i + 0.5) * channel_bw_hz)
            ch_psd.append(sum(vals) / len(vals))
    return ch_freqs, ch_psd


def select_candidates_from_sweep(
    panorama: dict[str, Any],
    sweep_points: Sequence[dict[str, Any]],
    cfg: ObservatoryConfig,
    *,
    replay_capture_freqs: Sequence[int] | None = None,
) -> dict[str, Any]:
    """Step 3: Detect, filter spurs, and rank candidate carrier frequencies.

    Combines fine-resolution CA-CFAR (for narrowband spur identification and
    notching) with wideband channelized CA-CFAR + band power + noise-floor
    excess so multi-MHz LTE/NR carriers are never self-masked by CA-CFAR and
    strong 40 MHz clock harmonics are cleanly rejected with explicit rationale.
    """
    pano_freqs: list[float] = list(panorama.get("freqs_hz", []))
    pano_lin: list[float | None] = list(panorama.get("psd_linear", []))
    bin_hz = float(panorama.get("bin_hz", 62_500.0))
    sweep_centers_hz = [float(p["freq_mhz"]) * 1e6 for p in sweep_points]

    valid_lin = [float(p) for p in pano_lin if p is not None]
    if not valid_lin:
        return {
            "noise_floor_db": 0.0,
            "selected": [],
            "rejected_rank_limit": [],
            "filtered_spurs": [],
            "all_detections_count": 0,
        }

    valid_db = [10.0 * math.log10(max(p, 1e-18)) for p in valid_lin]
    pano_noise_floor_db = float(statistics.median(valid_db))
    pano_noise_floor_lin = 10.0 ** (pano_noise_floor_db / 10.0)

    # Pass A: fine-resolution CA-CFAR over contiguous panorama segments to catch spurs & narrowband signals.
    filtered_spurs: list[dict[str, Any]] = []
    fine_non_spur_dets: list[dict[str, Any]] = []
    spur_notch_ranges: list[tuple[float, float]] = []

    idx = 0
    n_total = len(pano_freqs)
    while idx < n_total:
        if pano_lin[idx] is None:
            idx += 1
            continue
        seg_start = idx
        while idx < n_total and pano_lin[idx] is not None:
            idx += 1
        seg_freqs = pano_freqs[seg_start:idx]
        seg_lin = [float(pano_lin[k]) for k in range(seg_start, idx)]
        if len(seg_lin) >= 16:
            nt = min(16, max(4, len(seg_lin) // 8))
            ng = min(4, max(1, nt // 4))
            cfar_fine = sdr.detect_signals_cfar(
                seg_freqs,
                seg_lin,
                num_train=nt,
                num_guard=ng,
                pfa=1e-4,
                num_averages=max(1, len(sweep_points) * 4),
                min_prominence_db=max(6.0, cfg.min_candidate_snr_db),
                min_separation_bins=2,
            )
            for det in cfar_fine["detections"]:
                is_spur, reason = _classify_spur_frequency(
                    det["freq_hz"],
                    bandwidth_hz=det["bandwidth_hz"],
                    bin_hz=bin_hz,
                    sweep_centers_hz=sweep_centers_hz,
                    cfg=cfg,
                )
                if is_spur:
                    filtered_spurs.append(
                        {
                            "freq_mhz": round(det["freq_hz"] / 1e6, 4),
                            "freq_hz": det["freq_hz"],
                            "peak_db": round(det["peak_db"], 3),
                            "cfar_snr_db": round(det["snr_db"], 3),
                            "noise_floor_excess_db": round(det["peak_db"] - pano_noise_floor_db, 3),
                            "bandwidth_hz": round(det["bandwidth_hz"], 1),
                            "status": "filtered_spur",
                            "rationale": f"filtered: {reason}",
                        }
                    )
                    spur_notch_ranges.append(
                        (
                            det["freq_hz"] - max(cfg.spur_tolerance_hz, 2.0 * bin_hz),
                            det["freq_hz"] + max(cfg.spur_tolerance_hz, 2.0 * bin_hz),
                        )
                    )
                else:
                    fine_non_spur_dets.append(det)

    # Deduplicate filtered spurs within 0.5 MHz.
    filtered_spurs.sort(key=lambda s: s["peak_db"], reverse=True)
    dedup_spurs: list[dict[str, Any]] = []
    for sp in filtered_spurs:
        if all(abs(sp["freq_mhz"] - kept["freq_mhz"]) >= 0.5 for kept in dedup_spurs):
            dedup_spurs.append(sp)
    filtered_spurs = sorted(dedup_spurs, key=lambda s: s["freq_mhz"])

    # Replace notched spur bins with panorama noise floor before wideband CA-CFAR so
    # strong 40 MHz clock harmonics cannot distort wideband carrier centroids or CFAR training cells.
    clean_lin: list[float | None] = []
    for f_hz, p in zip(pano_freqs, pano_lin):
        if p is None:
            clean_lin.append(None)
        elif any(lo <= f_hz <= hi for lo, hi in spur_notch_ranges):
            clean_lin.append(pano_noise_floor_lin)
        else:
            clean_lin.append(p)

    # Pass B: wideband 250 kHz channelized CA-CFAR to robustly detect 1.0-4.0 MHz LTE/NR/ISM carriers.
    ch_bw_hz = 250_000.0
    ch_freqs, ch_psd = _build_channelized_grid(pano_freqs, clean_lin, channel_bw_hz=ch_bw_hz)
    wide_dets: list[dict[str, Any]] = []
    if len(ch_psd) >= 12:
        # Guard covers +/-2.5 MHz (10 bins at 250 kHz) on wideband sweeps so 1.4-4.0 MHz
        # carriers never self-mask CA-CFAR training cells, scaling gracefully on narrow replays.
        ng_w = min(10, max(2, len(ch_psd) // 10))
        nt_w = min(16, max(4, (len(ch_psd) - 2 * ng_w - 2) // 3))
        if nt_w >= 2:
            cfar_wide = sdr.detect_signals_cfar(
                ch_freqs,
                ch_psd,
                num_train=nt_w,
                num_guard=ng_w,
                pfa=1e-3,
                num_averages=max(1, len(sweep_points) * 8),
                min_prominence_db=max(4.0, cfg.min_candidate_snr_db - 1.0),
                min_separation_bins=4,
            )
            for det in cfar_wide["detections"]:
                # Compute power-weighted centroid across the contiguous elevated channel cluster.
                left = int(det["left_bin"])
                right = int(det["right_bin"])
                w_num = 0.0
                w_den = 0.0
                for k in range(left, right + 1):
                    excess = max(ch_psd[k] - pano_noise_floor_lin, 0.0)
                    w_num += ch_freqs[k] * excess
                    w_den += excess
                centroid_hz = (w_num / w_den) if w_den > 0.0 else det["freq_hz"]
                is_spur, reason = _classify_spur_frequency(
                    centroid_hz,
                    bandwidth_hz=det["bandwidth_hz"],
                    bin_hz=ch_bw_hz,
                    sweep_centers_hz=sweep_centers_hz,
                    cfg=cfg,
                )
                if is_spur:
                    continue
                wide_dets.append(
                    {
                        "freq_hz": centroid_hz,
                        "peak_db": det["peak_db"],
                        "cfar_snr_db": det["snr_db"],
                        "bandwidth_hz": det["bandwidth_hz"],
                        "detector": "wideband_cfar_250khz",
                    }
                )

    # Combine wideband and fine non-spur detections into merged candidate clusters.
    raw_candidates: list[dict[str, Any]] = list(wide_dets)
    for fd in fine_non_spur_dets:
        # Only add fine detection if not already covered by a wideband detection.
        if all(abs(fd["freq_hz"] - wd["freq_hz"]) >= cfg.min_candidate_separation_mhz * 1e6 for wd in raw_candidates):
            raw_candidates.append(
                {
                    "freq_hz": fd["freq_hz"],
                    "peak_db": fd["peak_db"],
                    "cfar_snr_db": fd["snr_db"],
                    "bandwidth_hz": fd["bandwidth_hz"],
                    "detector": "fine_cfar",
                }
            )

    # Score every candidate using CA-CFAR SNR + integrated band power excess + noise-floor excess.
    scored: list[dict[str, Any]] = []
    for cand in raw_candidates:
        fc_hz = float(cand["freq_hz"])
        half_eval = max(700_000.0, 0.5 * float(cand["bandwidth_hz"]))
        band_vals = [
            float(p)
            for f, p in zip(pano_freqs, clean_lin)
            if p is not None and abs(f - fc_hz) <= half_eval
        ]
        if band_vals:
            band_mean_db = 10.0 * math.log10(max(sum(band_vals) / len(band_vals), 1e-18))
            band_peak_db = 10.0 * math.log10(max(max(band_vals), 1e-18))
        else:
            band_mean_db = float(cand["peak_db"])
            band_peak_db = float(cand["peak_db"])

        band_power_excess_db = band_mean_db - pano_noise_floor_db
        noise_floor_excess_db = band_peak_db - pano_noise_floor_db
        cfar_snr_db = float(cand["cfar_snr_db"])
        bw_mhz = float(cand["bandwidth_hz"]) / 1e6

        # Require meaningful excess above noise floor.
        if max(cfar_snr_db, band_power_excess_db) < cfg.min_candidate_snr_db:
            continue

        score = 0.45 * cfar_snr_db + 0.35 * max(0.0, band_power_excess_db) + 0.20 * max(0.0, noise_floor_excess_db)
        tune_mhz = max(FREQ_MIN_MHZ, min(FREQ_MAX_MHZ, int(round(fc_hz / 1e6))))
        scored.append(
            {
                "tune_freq_mhz": tune_mhz,
                "centroid_freq_mhz": round(fc_hz / 1e6, 4),
                "bandwidth_mhz": round(bw_mhz, 3),
                "cfar_snr_db": round(cfar_snr_db, 3),
                "band_power_db": round(band_mean_db, 3),
                "band_power_excess_db": round(band_power_excess_db, 3),
                "noise_floor_db": round(pano_noise_floor_db, 3),
                "noise_floor_excess_db": round(noise_floor_excess_db, 3),
                "score": round(score, 4),
                "detector": cand["detector"],
                "rationale": (
                    f"{cand['detector']}: CFAR SNR {cfar_snr_db:.2f} dB, "
                    f"band excess {band_power_excess_db:.2f} dB, "
                    f"floor excess {noise_floor_excess_db:.2f} dB, "
                    f"BW {bw_mhz:.2f} MHz, non-spur"
                ),
            }
        )

    scored.sort(key=lambda c: c["score"], reverse=True)
    merged: list[dict[str, Any]] = []
    for cand in scored:
        if all(
            abs(cand["tune_freq_mhz"] - kept["tune_freq_mhz"]) >= cfg.min_candidate_separation_mhz
            for kept in merged
        ):
            merged.append(cand)

    # In replay mode, ensure explicitly replayed capture frequencies that didn't trigger
    # CFAR (e.g. indoor noise or negative-control single-frequency files) are still analyzed.
    if replay_capture_freqs is not None:
        # Snap replay candidates to exact available capture frequencies when within +/- 2 MHz.
        avail = sorted(set(int(f) for f in replay_capture_freqs))
        snapped: list[dict[str, Any]] = []
        used_freqs: set[int] = set()
        for cand in merged:
            nearest = min(avail, key=lambda af: abs(af - cand["tune_freq_mhz"])) if avail else None
            if nearest is not None and abs(nearest - cand["tune_freq_mhz"]) <= 2 and nearest not in used_freqs:
                c_copy = dict(cand)
                c_copy["tune_freq_mhz"] = nearest
                used_freqs.add(nearest)
                snapped.append(c_copy)
        for af in avail:
            if af not in used_freqs:
                # Avoid pulling a pure spur frequency if replay already discovered real carriers.
                if snapped and any(abs(sp["freq_mhz"] - af) <= 0.5 for sp in filtered_spurs):
                    continue
                snapped.append(
                    {
                        "tune_freq_mhz": af,
                        "centroid_freq_mhz": float(af),
                        "bandwidth_mhz": 0.0,
                        "cfar_snr_db": 0.0,
                        "band_power_db": round(pano_noise_floor_db, 3),
                        "band_power_excess_db": 0.0,
                        "noise_floor_db": round(pano_noise_floor_db, 3),
                        "noise_floor_excess_db": 0.0,
                        "score": 0.0,
                        "detector": "replay_archive",
                        "rationale": "replay_existing_capture: included for per-burst quality and decode verification",
                    }
                )
                used_freqs.add(af)
        merged = snapped

    selected: list[dict[str, Any]] = []
    rejected_rank: list[dict[str, Any]] = []
    max_sel = len(merged) if (replay_capture_freqs is not None and len(merged) <= max(cfg.max_candidates, len(replay_capture_freqs))) else cfg.max_candidates
    for rank_idx, cand in enumerate(merged, start=1):
        entry = dict(cand)
        entry["rank"] = rank_idx
        if len(selected) < max_sel:
            entry["status"] = "selected"
            selected.append(entry)
        else:
            entry["status"] = "not_selected_rank_limit"
            rejected_rank.append(entry)

    return {
        "noise_floor_db": round(pano_noise_floor_db, 3),
        "selected": selected,
        "rejected_rank_limit": rejected_rank,
        "filtered_spurs": filtered_spurs,
        "all_detections_count": len(selected) + len(rejected_rank) + len(filtered_spurs),
    }


# =====================================================================
# Step 5: Per-burst signal quality & Stage 4 LTE/NR decoding
# =====================================================================


def analyze_single_burst(
    burst: dict[str, Any],
    cfg: ObservatoryConfig,
    *,
    candidate_rank: int,
    cycle_index: int = 1,
) -> dict[str, Any]:
    """Analyze ONE isolated burst using WP3 hardened cellular decoding + signal quality.

    Applies pre-decimation DC removal + width-guarded FFT narrowband spur
    notching (``detect_and_notch_spurs``), 3GPP 1/2/4-port CRS+SFBC LTE PBCH
    decoding (``detect_lte_stress_hardened``), linearly interpolated DMRS-MRC
    5G NR PBCH decoding (``detect_nr_stress_hardened``), and explicit physical
    CFO attribution. Never accepts concatenated multi-burst arrays.
    """
    samples: list[complex] = burst["complex_samples"]
    fs_hz = float(burst["rate_msps"]) * 1e6
    freq_mhz = int(burst["freq_mhz"])
    fc_hz = float(freq_mhz) * 1e6

    eff_fft = min(cfg.fft_size, 1 << (max(64, len(samples)).bit_length() - 1))
    spec = sdr.compute_spectrum(
        samples,
        fs_hz,
        fft_size=eff_fft,
        window="hann",
        center_freq_hz=fc_hz,
        remove_dc=True,
        use_numpy=cfg.mock_use_numpy,
    )
    iqe = sdr.analyze_iq_explorer(samples, fs_hz, max_constellation_points=64)
    nsc = sdr.analyze_noise_spur_clipping(
        samples,
        fs_hz,
        full_scale=127.0,
        fft_size=eff_fft,
        center_freq_hz=fc_hz,
        use_numpy=cfg.mock_use_numpy,
    )

    lte_rate_ok = burst["rate_msps"] in (16,) or abs(fs_hz - sdr.LTE_RATE_HZ) < 1.0
    nr_rate_ok = burst["rate_msps"] in (16,) or abs(fs_hz - sdr.NR_RATE_HZ) < 1.0
    need_decode_prep = (cfg.decode_lte and lte_rate_ok) or (cfg.decode_nr and nr_rate_ok)

    cleaned_samples: list[complex] = samples
    notches_applied = 0
    spur_suppression_db = 0.0
    spurs_detected_count = 0
    dc_removed_mag = 0.0
    notched_spurs: list[dict[str, float]] = []
    if need_decode_prep and len(samples) >= 64:
        spur_res = cds.detect_and_notch_spurs(
            samples,
            sample_rate_hz=fs_hz,
            remove_dc=True,
            use_numpy=cfg.mock_use_numpy,
        )
        cleaned_samples = spur_res["samples"]
        notches_applied = int(spur_res["notches_applied"])
        spur_suppression_db = round(float(spur_res["max_spur_suppression_db"]), 2)
        spurs_detected_count = len(spur_res["spurs_detected"])
        dc_removed_mag = round(abs(spur_res["dc_removed"]), 4)
        notched_spurs = [
            {
                "freq_hz": round(float(s.get("refined_freq_hz", s.get("coarse_freq_hz", 0.0))), 2),
                "prominence_db": round(float(s.get("prominence_db", 0.0)), 2),
                "suppression_db": round(float(s.get("suppression_db", 0.0)), 2),
            }
            for s in spur_res["spurs_detected"]
        ]

    spur_mitigation = {
        "dc_removed_mag": dc_removed_mag,
        "notches_applied": notches_applied,
        "spurs_detected_count": spurs_detected_count,
        "spur_suppression_db": spur_suppression_db,
        "notched_spurs": notched_spurs,
    }

    lte_res: dict[str, Any]
    if not cfg.decode_lte:
        lte_res = {
            "status": "disabled",
            "detected": False,
            "pss_detected": False,
            "sss_detected": False,
            "mib_decoded": False,
            "pci": None,
            "tx_ports": None,
            "num_tx_ports": None,
            "pbch_equalizer": None,
            "cfo_hz": None,
            "cfo_ppm": None,
            "apparent_cfo_hz": None,
            "apparent_ppm": None,
            "cfo_attribution": None,
            "notches_applied": 0,
            "spur_suppression_db": 0.0,
        }
    elif not lte_rate_ok:
        lte_res = {
            "status": f"skipped_rate_{burst['rate_msps']}msps",
            "detected": False,
            "pss_detected": False,
            "sss_detected": False,
            "mib_decoded": False,
            "pci": None,
            "tx_ports": None,
            "num_tx_ports": None,
            "pbch_equalizer": None,
            "cfo_hz": None,
            "cfo_ppm": None,
            "apparent_cfo_hz": None,
            "apparent_ppm": None,
            "cfo_attribution": None,
            "notches_applied": notches_applied,
            "spur_suppression_db": spur_suppression_db,
        }
    else:
        raw_lte = cds.detect_lte_stress_hardened(
            cleaned_samples,
            sample_rate_hz=fs_hz,
            max_cfo_hz=cfg.max_cfo_hz,
            decimator="fir" if abs(fs_hz - sdr.DEFAULT_S3_RATE_HZ) < 1.0 else "none",
            remove_dc=False,
            notch_spurs=False,
            decode_mib=cfg.decode_mib,
            use_numpy=cfg.mock_use_numpy,
        )
        cfo_hz = float(raw_lte.get("cfo_hz", 0.0))
        cfo_ppm = round(cfo_hz / float(freq_mhz), 4) if freq_mhz > 0 else 0.0
        tx_ports = raw_lte.get("num_tx_ports")
        cfo_attr = decompose_physical_cfo(
            cfo_hz if raw_lte["detected"] else None,
            float(freq_mhz),
            target_motion=cfg.target_motion,
            known_doppler_hz=cfg.known_doppler_hz,
            carrier_center_offset_hz=cfg.carrier_center_offset_hz,
            carrier_center_uncertainty_hz=cfg.carrier_center_uncertainty_hz,
            doppler_uncertainty_hz=cfg.doppler_uncertainty_hz,
        )
        lte_res = {
            "status": "ok",
            "detected": bool(raw_lte["detected"]),
            "pss_detected": bool(raw_lte["pss_detected"]),
            "sss_detected": bool(raw_lte["sss_detected"]),
            "mib_decoded": bool(raw_lte["mib_decoded"]),
            "pci": raw_lte["pci"],
            "nid1": raw_lte["nid1"],
            "nid2": raw_lte["nid2"],
            "subframe": raw_lte["subframe"],
            "tx_ports": tx_ports,
            "num_tx_ports": tx_ports,
            "pbch_equalizer": raw_lte.get("pbch_equalizer"),
            "pbch_timing_offset": raw_lte.get("pbch_timing_offset"),
            "cfo_hz": round(cfo_hz, 3),
            "cfo_ppm": cfo_ppm,
            "apparent_cfo_hz": cfo_attr["apparent_cfo_hz"],
            "apparent_ppm": cfo_attr["apparent_ppm"],
            "cfo_attribution": cfo_attr,
            "notches_applied": notches_applied,
            "spur_suppression_db": spur_suppression_db,
            "pss_corr_mag": raw_lte.get("pss_corr_mag", 0.0),
            "pss_papr_db": raw_lte.get("pss_papr_db", 0.0),
            "sss_score": raw_lte.get("sss_score", 0.0),
            "mib": raw_lte.get("mib"),
        }

    nr_res: dict[str, Any]
    if not cfg.decode_nr:
        nr_res = {
            "status": "disabled",
            "detected": False,
            "pss_detected": False,
            "sss_detected": False,
            "mib_decoded": False,
            "pci": None,
            "pbch_equalizer": None,
            "cfo_hz": None,
            "cfo_ppm": None,
            "apparent_cfo_hz": None,
            "apparent_ppm": None,
            "cfo_attribution": None,
            "notches_applied": 0,
            "spur_suppression_db": 0.0,
        }
    elif not nr_rate_ok:
        nr_res = {
            "status": f"skipped_rate_{burst['rate_msps']}msps",
            "detected": False,
            "pss_detected": False,
            "sss_detected": False,
            "mib_decoded": False,
            "pci": None,
            "pbch_equalizer": None,
            "cfo_hz": None,
            "cfo_ppm": None,
            "apparent_cfo_hz": None,
            "apparent_ppm": None,
            "cfo_attribution": None,
            "notches_applied": notches_applied,
            "spur_suppression_db": spur_suppression_db,
        }
    else:
        raw_nr = cds.detect_nr_stress_hardened(
            cleaned_samples,
            sample_rate_hz=fs_hz,
            max_cfo_hz=cfg.max_cfo_hz,
            decimator="fir" if abs(fs_hz - sdr.DEFAULT_S3_RATE_HZ) < 1.0 else "none",
            remove_dc=False,
            notch_spurs=False,
            decode_mib=cfg.decode_mib,
            use_numpy=cfg.mock_use_numpy,
        )
        cfo_hz = float(raw_nr.get("cfo_hz_aligned", raw_nr.get("cfo_hz", 0.0)))
        cfo_ppm = round(cfo_hz / float(freq_mhz), 4) if freq_mhz > 0 else 0.0
        cfo_attr = decompose_physical_cfo(
            cfo_hz if raw_nr["detected"] else None,
            float(freq_mhz),
            target_motion=cfg.target_motion,
            known_doppler_hz=cfg.known_doppler_hz,
            carrier_center_offset_hz=cfg.carrier_center_offset_hz,
            carrier_center_uncertainty_hz=cfg.carrier_center_uncertainty_hz,
            doppler_uncertainty_hz=cfg.doppler_uncertainty_hz,
        )
        nr_res = {
            "status": "ok",
            "detected": bool(raw_nr["detected"]),
            "pss_detected": bool(raw_nr["pss_detected"]),
            "sss_detected": bool(raw_nr["sss_detected"]),
            "mib_decoded": bool(raw_nr["mib_decoded"]),
            "pci": raw_nr["pci"],
            "nid1": raw_nr["nid1"],
            "nid2": raw_nr["nid2"],
            "pbch_equalizer": raw_nr.get("pbch_equalizer"),
            "pbch_timing_offset": raw_nr.get("pbch_timing_offset"),
            "cfo_hz": round(cfo_hz, 3),
            "cfo_hz_aligned": round(cfo_hz, 3),
            "cfo_ppm": cfo_ppm,
            "apparent_cfo_hz": cfo_attr["apparent_cfo_hz"],
            "apparent_ppm": cfo_attr["apparent_ppm"],
            "cfo_attribution": cfo_attr,
            "notches_applied": notches_applied,
            "spur_suppression_db": spur_suppression_db,
            "pss_corr_mag": raw_nr.get("pss_corr_mag", 0.0),
            "pss_papr_db": raw_nr.get("pss_papr_db", 0.0),
            "sss_score": raw_nr.get("sss_score", 0.0),
            "mib": raw_nr.get("mib"),
        }

    verdict_parts: list[str] = []
    if lte_res["mib_decoded"]:
        verdict_parts.append(f"lte_mib_pci{lte_res['pci']}")
    elif lte_res["detected"]:
        verdict_parts.append(f"lte_pci{lte_res['pci']}")
    if nr_res["mib_decoded"]:
        verdict_parts.append(f"nr_mib_pci{nr_res['pci']}")
    elif nr_res["detected"]:
        verdict_parts.append(f"nr_pci{nr_res['pci']}")
    verdict = "+".join(verdict_parts) if verdict_parts else "no_decode"

    return {
        "cycle_index": int(cycle_index),
        "candidate_rank": candidate_rank,
        "burst_index": int(burst.get("burst_index", 0)),
        "seq": int(burst["seq"]),
        "ts_us": int(burst["ts_us"]),
        "burst_start_us": max(0, int(burst["ts_us"]) - int(burst["capture_us"])),
        "freq_mhz": freq_mhz,
        "rate_msps": int(burst["rate_msps"]),
        "samples": int(burst["samples"]),
        "bytes": int(burst["bytes"]),
        "gain_mode": str(burst["gain_mode"]),
        "gain_code": int(burst["gain_code"]),
        "capture_us": int(burst["capture_us"]),
        "gap_us": int(burst["gap_us"]),
        "eta_capture": float(burst["eta_capture"]),
        "crc32": str(burst["crc32"]),
        "crc_ok": bool(burst["crc_ok"]),
        "pll_in_window": bool(burst["pll_in_window"]),
        "clipped": int(burst["clipped"]),
        "guard_ok": bool(burst.get("guard_ok", True)),
        "transport": str(burst.get("transport", "")),
        "iq_file": burst.get("iq_file", ""),
        "meta_file": burst.get("meta_file", ""),
        "notches_applied": notches_applied,
        "spur_suppression_db": spur_suppression_db,
        "tx_ports": lte_res.get("tx_ports"),
        "spur_mitigation": spur_mitigation,
        "spectrum": {
            "peak_freq_hz": round(spec["peak_freq_hz"], 1),
            "peak_db": round(spec["peak_db"], 3),
            "noise_floor_db": round(spec["noise_floor_db"], 3),
            "snr_db": round(spec["snr_db"], 3),
            "segments": int(spec["segments"]),
        },
        "iq_explorer": {
            "dc_offset_mag": round(iqe["dc_offset_mag"], 4),
            "rms_mag": round(iqe["rms_mag"], 4),
            "mean_power": round(iqe["mean_power"], 4),
            "papr_db": round(iqe["papr_db"], 3),
            "iq_gain_imbalance_db": round(iqe["iq_gain_imbalance_db"], 4),
            "iq_quadrature_error_deg": round(iqe["iq_quadrature_error_deg"], 4),
            "image_rejection_est_db": round(iqe["image_rejection_est_db"], 3),
        },
        "noise_spur_clipping": {
            "clipping_pct": round(nsc["clipping_pct"], 5),
            "clipped_samples": int(nsc["clipped_samples"]),
            "headroom_db": round(nsc["headroom_db"], 3),
            "dc_spur_prominence_db": round(nsc["dc_spur_prominence_db"], 3),
            "noise_floor_median_db": round(nsc["noise_floor_median_db"], 3),
            "spectral_flatness": round(nsc["spectral_flatness"], 5),
            "spur_count": int(nsc["spur_count"]),
        },
        "lte": lte_res,
        "nr": nr_res,
        "verdict": verdict,
    }


def _evaluate_escalation(
    initial_analyses: Sequence[dict[str, Any]],
    candidate: dict[str, Any],
    cfg: ObservatoryConfig,
) -> tuple[bool, str]:
    """Decide whether a candidate's initial burst batch triggers adaptive burst escalation."""
    policy = str(cfg.escalate_on or "none").lower()
    if policy == "none":
        return False, "escalation_disabled"
    if not initial_analyses:
        return False, "no_initial_bursts"

    n = len(initial_analyses)
    if policy == "pss":
        pss_hits = sum(
            1
            for b in initial_analyses
            if b["lte"].get("pss_detected")
            or b["lte"].get("detected")
            or b["nr"].get("pss_detected")
            or b["nr"].get("detected")
        )
        if pss_hits > 0:
            return True, f"pss_detected ({pss_hits}/{n} initial bursts)"
        return False, f"no_pss_hit (0/{n} initial bursts)"

    if policy == "pci":
        pci_hits = sum(
            1
            for b in initial_analyses
            if b["lte"].get("detected") or b["nr"].get("detected")
        )
        if pci_hits > 0:
            return True, f"pci_detected ({pci_hits}/{n} initial bursts)"
        return False, f"no_pci_hit (0/{n} initial bursts)"

    if policy == "snr":
        max_snr = max(float(b["spectrum"]["snr_db"]) for b in initial_analyses)
        cand_snr = float(candidate.get("cfar_snr_db", 0.0))
        eff_snr = max(max_snr, cand_snr)
        if eff_snr >= cfg.escalate_snr_db:
            return True, f"snr_detected ({eff_snr:.2f} dB >= {cfg.escalate_snr_db:.2f} dB)"
        return False, f"snr_below_threshold ({eff_snr:.2f} dB < {cfg.escalate_snr_db:.2f} dB)"

    return False, f"unknown_policy:{policy}"


def _aggregate_rat_stats(
    burst_analyses: Sequence[dict[str, Any]],
    key: str,
    *,
    freq_mhz: float = 0.0,
    cfg: ObservatoryConfig | None = None,
) -> dict[str, Any]:
    """Aggregate cross-burst PCI, MIB, WP3 multi-burst consensus, and physical CFO attribution."""
    n_total = len(burst_analyses)
    pss_hits = sum(1 for b in burst_analyses if b[key].get("pss_detected"))
    det_bursts = [b[key] for b in burst_analyses if b[key].get("detected")]
    mib_bursts = [b[key] for b in burst_analyses if b[key].get("mib_decoded")]

    eff_freq_mhz = float(freq_mhz)
    if eff_freq_mhz <= 0.0 and burst_analyses:
        eff_freq_mhz = float(burst_analyses[0].get("freq_mhz", 0.0))

    pci_counts: dict[str, int] = {}
    for d in det_bursts:
        pk = str(d["pci"])
        pci_counts[pk] = pci_counts.get(pk, 0) + 1
    dominant_pci = int(max(pci_counts.items(), key=lambda kv: kv[1])[0]) if pci_counts else None

    cfos_hz = [float(d["cfo_hz"]) for d in det_bursts if d.get("cfo_hz") is not None]
    cfos_ppm = [float(d["cfo_ppm"]) for d in det_bursts if d.get("cfo_ppm") is not None]
    sfns = [
        int(m["mib"]["sfn"])
        for m in mib_bursts
        if isinstance(m.get("mib"), dict) and "sfn" in m["mib"]
    ]
    dl_bws = sorted(
        {
            float(m["mib"]["dl_bw_mhz"])
            for m in mib_bursts
            if isinstance(m.get("mib"), dict) and "dl_bw_mhz" in m["mib"]
        }
    )
    tx_ports_obs = [
        int(m["tx_ports"])
        for m in mib_bursts
        if m.get("tx_ports") is not None
    ]
    tx_ports_detected = sorted(set(tx_ports_obs))
    dominant_tx_ports = (
        Counter(tx_ports_obs).most_common(1)[0][0] if tx_ports_obs else None
    )

    motion = cfg.target_motion if cfg is not None else "static_terrestrial"
    known_dopp = cfg.known_doppler_hz if cfg is not None else None
    center_off = cfg.carrier_center_offset_hz if cfg is not None else 0.0
    center_unc = cfg.carrier_center_uncertainty_hz if cfg is not None else 0.0
    dopp_unc = cfg.doppler_uncertainty_hz if cfg is not None else None

    # Discontinuous multi-burst consensus combining (never crosses burst boundaries).
    if eff_freq_mhz > 0.0 and burst_analyses:
        raw_cons = cds.combine_multiburst_observations(
            [b[key] for b in burst_analyses],
            carrier_freq_mhz=eff_freq_mhz,
            rat=key,
        )
    else:
        raw_cons = {
            "schema": "fg-multiburst-consensus-v1",
            "rat": key,
            "carrier_freq_mhz": eff_freq_mhz,
            "total_bursts": n_total,
            "detected_bursts": len(det_bursts),
            "consensus_locked": False,
            "consensus_pci": None,
            "pci_votes": 0,
            "pci_vote_share": 0.0,
            "cfo_trimmed_median_hz": None,
            "cfo_mad_hz": None,
            "xtal_ppm": None,
            "xtal_ppm_mad": None,
            "mib_decode_count": len(mib_bursts),
            "consensus_mib_valid": False,
            "mib_agreement_rate": 0.0,
            "consensus_mib": None,
            "observed_sfns": sfns,
        }

    cons = dict(raw_cons)
    cons_attr = decompose_physical_cfo(
        cons.get("cfo_trimmed_median_hz"),
        eff_freq_mhz,
        target_motion=motion,
        known_doppler_hz=known_dopp,
        carrier_center_offset_hz=center_off,
        carrier_center_uncertainty_hz=center_unc,
        doppler_uncertainty_hz=dopp_unc,
        cfo_mad_hz=cons.get("cfo_mad_hz"),
    )
    cons["apparent_cfo_hz"] = cons_attr["apparent_cfo_hz"]
    cons["apparent_ppm"] = cons_attr["apparent_ppm"]
    cons["target_motion"] = cons_attr["target_motion"]
    cons["doppler_hz"] = cons_attr["doppler_hz"]
    cons["carrier_center_offset_hz"] = cons_attr["carrier_center_offset_hz"]
    cons["residual_xtal_cfo_hz"] = cons_attr["residual_xtal_cfo_hz"]
    cons["xtal_ppm_estimate"] = cons_attr["xtal_ppm_estimate"]
    cons["xtal_ppm_uncertainty"] = cons_attr["xtal_ppm_uncertainty"]
    cons["xtal_ppm_valid"] = cons_attr["xtal_ppm_valid"]
    cons["xtal_ppm_estimate_valid"] = cons_attr["xtal_ppm_valid"]
    cons["xtal_ppm"] = cons_attr["xtal_ppm_estimate"] if cons_attr["xtal_ppm_valid"] else None
    cons["cfo_attribution_note"] = cons_attr["note"]
    cons["cfo_attribution"] = cons_attr

    cfo_mean = round(statistics.fmean(cfos_hz), 3) if cfos_hz else None
    cfo_ppm_mean = round(statistics.fmean(cfos_ppm), 4) if cfos_ppm else None
    mean_attr = decompose_physical_cfo(
        cfo_mean,
        eff_freq_mhz,
        target_motion=motion,
        known_doppler_hz=known_dopp,
        carrier_center_offset_hz=center_off,
        carrier_center_uncertainty_hz=center_unc,
        doppler_uncertainty_hz=dopp_unc,
        cfo_mad_hz=cons.get("cfo_mad_hz"),
    )

    return {
        "bursts_analyzed": n_total,
        "pss_detected_count": pss_hits,
        "pci_detected_count": len(det_bursts),
        "mib_decoded_count": len(mib_bursts),
        "no_decode_count": n_total - len(det_bursts),
        "pci_counts": pci_counts,
        "dominant_pci": dominant_pci,
        "tx_ports_detected": tx_ports_detected,
        "dominant_tx_ports": dominant_tx_ports,
        "sfn_values": sfns,
        "dl_bw_mhz_values": dl_bws,
        "cfo_hz_mean": cfo_mean,
        "cfo_hz_std": round(statistics.pstdev(cfos_hz), 3) if len(cfos_hz) >= 2 else (0.0 if cfos_hz else None),
        "cfo_ppm_mean": cfo_ppm_mean,
        "cfo_ppm_std": round(statistics.pstdev(cfos_ppm), 4) if len(cfos_ppm) >= 2 else (0.0 if cfos_ppm else None),
        "apparent_cfo_hz_mean": mean_attr["apparent_cfo_hz"],
        "apparent_ppm_mean": mean_attr["apparent_ppm"],
        "cfo_attribution": mean_attr,
        "consensus": cons,
    }


def aggregate_candidate_statistics(
    candidate: dict[str, Any],
    burst_analyses: Sequence[dict[str, Any]],
    *,
    bursts_requested: int,
    burst_failures: int,
    cfg: ObservatoryConfig | None = None,
    escalation: dict[str, Any] | None = None,
    cycle_index: int = 1,
) -> dict[str, Any]:
    """Compute cross-burst timing, duty-cycle, quality, consensus, and LTE/NR summary."""
    n_ok = len(burst_analyses)
    freq_mhz = int(candidate["tune_freq_mhz"])
    cap_us_list = [int(b["capture_us"]) for b in burst_analyses]
    gap_us_list = [int(b["gap_us"]) for b in burst_analyses]
    total_cap_us = sum(cap_us_list)
    # Within-batch inter-burst gaps exclude the initial tuning gap before burst 0 when >1 burst.
    inter_gaps = gap_us_list[1:] if len(gap_us_list) > 1 else gap_us_list
    total_gap_us = sum(gap_us_list)
    inter_gap_sum = sum(inter_gaps) if len(gap_us_list) > 1 else 0
    batch_eta = compute_eta_capture(total_cap_us, inter_gap_sum if len(gap_us_list) > 1 else total_gap_us)

    lte_agg = _aggregate_rat_stats(burst_analyses, "lte", freq_mhz=float(freq_mhz), cfg=cfg)
    nr_agg = _aggregate_rat_stats(burst_analyses, "nr", freq_mhz=float(freq_mhz), cfg=cfg)

    total_notches = sum(int(b.get("notches_applied", 0)) for b in burst_analyses)
    bursts_notched = sum(1 for b in burst_analyses if int(b.get("notches_applied", 0)) > 0)
    max_supp = max((float(b.get("spur_suppression_db", 0.0)) for b in burst_analyses), default=0.0)

    if n_ok == 0:
        verdict = "capture_failed"
    elif lte_agg["mib_decoded_count"] > 0 and nr_agg["mib_decoded_count"] > 0:
        verdict = "lte_and_nr_mib_decoded"
    elif lte_agg["mib_decoded_count"] > 0:
        verdict = "lte_mib_decoded"
    elif nr_agg["mib_decoded_count"] > 0:
        verdict = "nr_mib_decoded"
    elif lte_agg["pci_detected_count"] > 0 and nr_agg["pci_detected_count"] > 0:
        verdict = "lte_and_nr_pci_only"
    elif lte_agg["pci_detected_count"] > 0:
        verdict = "lte_pci_only"
    elif nr_agg["pci_detected_count"] > 0:
        verdict = "nr_pci_only"
    else:
        verdict = "no_cellular_decode"

    esc_info = dict(escalation) if escalation is not None else {
        "policy": cfg.escalate_on if cfg is not None else "none",
        "target_bursts": cfg.escalate_bursts if cfg is not None else bursts_requested,
        "triggered": False,
        "reason": "not_evaluated",
        "initial_bursts_requested": bursts_requested,
        "initial_bursts_captured": n_ok,
        "escalated_bursts_requested": 0,
        "escalated_bursts_captured": 0,
        "total_bursts_requested": bursts_requested,
        "total_bursts_captured": n_ok,
    }

    return {
        "cycle_index": int(cycle_index),
        "candidate_rank": int(candidate["rank"]),
        "freq_mhz": freq_mhz,
        "score": candidate.get("score", 0.0),
        "rationale": candidate.get("rationale", ""),
        "initial_bursts_requested": int(esc_info["initial_bursts_requested"]),
        "escalated_bursts_requested": int(esc_info["escalated_bursts_requested"]),
        "escalation_triggered": bool(esc_info["triggered"]),
        "escalation": esc_info,
        "bursts_requested": bursts_requested,
        "bursts_captured": n_ok,
        "bursts_failed": burst_failures,
        "crc_ok_count": sum(1 for b in burst_analyses if b["crc_ok"]),
        "pll_in_window_count": sum(1 for b in burst_analyses if b["pll_in_window"]),
        "total_capture_us": total_cap_us,
        "total_gap_us": total_gap_us,
        "inter_burst_gaps_us": inter_gaps,
        "min_gap_us": min(gap_us_list) if gap_us_list else 0,
        "median_gap_us": round(statistics.median(gap_us_list), 1) if gap_us_list else 0.0,
        "max_gap_us": max(gap_us_list) if gap_us_list else 0,
        "eta_capture": batch_eta,
        "mean_snr_db": round(statistics.fmean(b["spectrum"]["snr_db"] for b in burst_analyses), 3) if n_ok else None,
        "mean_dc_offset_mag": round(statistics.fmean(b["iq_explorer"]["dc_offset_mag"] for b in burst_analyses), 3) if n_ok else None,
        "max_clipping_pct": round(max(b["noise_spur_clipping"]["clipping_pct"] for b in burst_analyses), 5) if n_ok else None,
        "total_notches_applied": total_notches,
        "bursts_with_spurs_notched": bursts_notched,
        "max_spur_suppression_db": round(max_supp, 2),
        "tx_ports": lte_agg["dominant_tx_ports"],
        "lte": lte_agg,
        "nr": nr_agg,
        "multiburst_consensus": {
            "lte": lte_agg["consensus"],
            "nr": nr_agg["consensus"],
        },
        "verdict": verdict,
    }


# =====================================================================
# Step 6 & 7: Bundle persistence and Markdown / JSON / CSV reporting
# =====================================================================


def _persist_single_burst(
    burst: dict[str, Any],
    *,
    bundle_dir: Path,
    subdir: str,
    stem: str,
    source: str,
    write_npz: bool = False,
) -> tuple[str, str]:
    """Save one isolated burst's ``.iq8`` payload and ``.json`` sidecar inside ``bundle_dir``."""
    target_dir = bundle_dir / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    iq_path = target_dir / f"{stem}.iq8"
    meta_path = target_dir / f"{stem}.json"

    raw = bytes(burst["iq8_bytes"])
    iq_path.write_bytes(raw)
    sidecar = {
        "schema_version": s3cap.SCHEMA_VERSION,
        "observatory_schema": SCHEMA_VERSION,
        "source": source,
        "iq_file": iq_path.name,
        "iq_fmt": str(burst.get("iq_fmt", "iq8_qneg")),
        "freq_mhz": int(burst["freq_mhz"]),
        "rate_msps": int(burst["rate_msps"]),
        "samples": int(burst["samples"]),
        "total_samples": int(burst["samples"]),
        "total_bytes": len(raw),
        "payload_bytes": len(raw),
        "crc32": str(burst["crc32"]),
        "overall_crc32": str(burst["crc32"]),
        "seq": int(burst["seq"]),
        "ts_us": int(burst["ts_us"]),
        "capture_us": int(burst["capture_us"]),
        "gap_us": int(burst["gap_us"]),
        "eta_capture": float(burst["eta_capture"]),
        "gain_mode": str(burst["gain_mode"]),
        "gain_code": int(burst["gain_code"]),
        "clipped": int(burst["clipped"]),
        "pll_in_window": bool(burst["pll_in_window"]),
        "guard_ok": bool(burst.get("guard_ok", True)),
        "bursts": [
            {
                "seq": int(burst["seq"]),
                "ts_us": int(burst["ts_us"]),
                "freq_mhz": int(burst["freq_mhz"]),
                "rate_msps": int(burst["rate_msps"]),
                "samples": int(burst["samples"]),
                "bytes": len(raw),
                "byte_offset": 0,
                "gain_mode": str(burst["gain_mode"]),
                "gain_code": int(burst["gain_code"]),
                "iq_fmt": str(burst.get("iq_fmt", "iq8_qneg")),
                "clipped": int(burst["clipped"]),
                "pll_in_window": bool(burst["pll_in_window"]),
                "crc32": str(burst["crc32"]),
                "crc_ok": bool(burst["crc_ok"]),
                "capture_us": int(burst["capture_us"]),
                "gap_us": int(burst["gap_us"]),
                "guard_ok": bool(burst.get("guard_ok", True)),
                "transport": str(burst.get("transport", source)),
            }
        ],
    }
    if write_npz:
        npz_path = target_dir / f"{stem}.npz"
        s3cap.write_npz_archive(npz_path, raw, sidecar["bursts"])
        sidecar["npz_file"] = npz_path.name

    _atomic_write_json(meta_path, sidecar)
    return f"{subdir}/{iq_path.name}", f"{subdir}/{meta_path.name}"


def _write_spectrum_sweep_csv(
    path: Path,
    panorama: dict[str, Any],
    sweep_points: Sequence[dict[str, Any]],
) -> None:
    """Atomically write ``spectrum_sweep.csv`` covering stitched panorama bins."""
    centers = [int(p["freq_mhz"]) for p in sweep_points]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(
        [
            "freq_hz",
            "freq_mhz",
            "psd_db",
            "psd_linear",
            "coverage_count",
            "nearest_sweep_center_mhz",
        ]
    )
    for f_hz, p_db, p_lin, cov in zip(
        panorama.get("freqs_hz", []),
        panorama.get("psd_db", []),
        panorama.get("psd_linear", []),
        panorama.get("coverage_counts", []),
    ):
        nearest = min(centers, key=lambda c: abs(c * 1e6 - f_hz)) if centers else ""
        w.writerow(
            [
                f"{f_hz:.1f}",
                f"{f_hz / 1e6:.6f}",
                "" if p_db is None else f"{p_db:.4f}",
                "" if p_lin is None else f"{p_lin:.6e}",
                int(cov),
                nearest,
            ]
        )
    _atomic_write_text(path, buf.getvalue())


def _write_waterfall_timeline_csv(
    path: Path,
    burst_analyses: Sequence[dict[str, Any]],
) -> None:
    """Atomically write gap-aware ``waterfall_timeline.csv`` (one row per isolated burst)."""
    ordered = sorted(burst_analyses, key=lambda b: (int(b["ts_us"]), int(b["seq"])))
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(
        [
            "timeline_index",
            "candidate_rank",
            "seq",
            "freq_mhz",
            "burst_start_us",
            "burst_end_us",
            "capture_us",
            "gap_us",
            "discontinuous_gap",
            "eta_capture",
            "peak_freq_mhz",
            "peak_db",
            "noise_floor_db",
            "snr_db",
            "dc_offset_mag",
            "clipping_pct",
            "lte_pci",
            "nr_pci",
            "verdict",
            "cycle_index",
        ]
    )
    for idx, b in enumerate(ordered):
        w.writerow(
            [
                idx,
                b["candidate_rank"],
                b["seq"],
                b["freq_mhz"],
                b["burst_start_us"],
                b["ts_us"],
                b["capture_us"],
                b["gap_us"],
                1 if int(b["gap_us"]) > 0 else 0,
                f"{b['eta_capture']:.8f}",
                f"{b['spectrum']['peak_freq_hz'] / 1e6:.6f}",
                f"{b['spectrum']['peak_db']:.3f}",
                f"{b['spectrum']['noise_floor_db']:.3f}",
                f"{b['spectrum']['snr_db']:.3f}",
                f"{b['iq_explorer']['dc_offset_mag']:.4f}",
                f"{b['noise_spur_clipping']['clipping_pct']:.5f}",
                "" if b["lte"]["pci"] is None else b["lte"]["pci"],
                "" if b["nr"]["pci"] is None else b["nr"]["pci"],
                b["verdict"],
                int(b.get("cycle_index", 1)),
            ]
        )
    _atomic_write_text(path, buf.getvalue())


def _write_decode_summary_csv(
    path: Path,
    burst_analyses: Sequence[dict[str, Any]],
) -> None:
    """Atomically write per-burst ``decode_summary.csv`` with WP3 decoder, spur, and CFO fields."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(
        [
            "candidate_rank",
            "freq_mhz",
            "burst_index",
            "seq",
            "ts_us",
            "capture_us",
            "gap_us",
            "eta_capture",
            "crc32",
            "pll_in_window",
            "clipped",
            "dc_offset_mag",
            "clipping_pct",
            "snr_db",
            "lte_detected",
            "lte_pci",
            "lte_mib_decoded",
            "lte_sfn",
            "lte_dl_bw_mhz",
            "lte_cfo_hz",
            "lte_cfo_ppm",
            "lte_pss_papr_db",
            "lte_sss_score",
            "nr_detected",
            "nr_pci",
            "nr_mib_decoded",
            "nr_sfn",
            "nr_cfo_hz",
            "nr_cfo_ppm",
            "nr_pss_papr_db",
            "nr_sss_score",
            "verdict",
            "cycle_index",
            "notches_applied",
            "spur_suppression_db",
            "lte_tx_ports",
            "lte_pbch_equalizer",
            "lte_apparent_cfo_hz",
            "lte_apparent_ppm",
            "lte_xtal_ppm_valid",
            "nr_pbch_equalizer",
            "nr_apparent_cfo_hz",
            "nr_apparent_ppm",
            "nr_xtal_ppm_valid",
            "cfo_target_motion",
            "cfo_attribution_status",
        ]
    )
    for b in burst_analyses:
        lte = b["lte"]
        nr = b["nr"]
        lte_mib = lte.get("mib") or {}
        nr_mib = nr.get("mib") or {}
        lte_attr = lte.get("cfo_attribution") or {}
        nr_attr = nr.get("cfo_attribution") or {}
        active_attr = lte_attr if lte.get("detected") else (nr_attr if nr.get("detected") else (lte_attr or nr_attr))
        w.writerow(
            [
                b["candidate_rank"],
                b["freq_mhz"],
                b["burst_index"],
                b["seq"],
                b["ts_us"],
                b["capture_us"],
                b["gap_us"],
                f"{b['eta_capture']:.8f}",
                b["crc32"],
                1 if b["pll_in_window"] else 0,
                b["clipped"],
                f"{b['iq_explorer']['dc_offset_mag']:.4f}",
                f"{b['noise_spur_clipping']['clipping_pct']:.5f}",
                f"{b['spectrum']['snr_db']:.3f}",
                1 if lte["detected"] else 0,
                "" if lte["pci"] is None else lte["pci"],
                1 if lte["mib_decoded"] else 0,
                "" if "sfn" not in lte_mib else lte_mib["sfn"],
                "" if "dl_bw_mhz" not in lte_mib else lte_mib["dl_bw_mhz"],
                "" if lte["cfo_hz"] is None else f"{lte['cfo_hz']:.3f}",
                "" if lte["cfo_ppm"] is None else f"{lte['cfo_ppm']:.4f}",
                "" if lte.get("pss_papr_db") is None else f"{lte['pss_papr_db']:.3f}",
                "" if lte.get("sss_score") is None else f"{lte['sss_score']:.5f}",
                1 if nr["detected"] else 0,
                "" if nr["pci"] is None else nr["pci"],
                1 if nr["mib_decoded"] else 0,
                "" if "sfn" not in nr_mib else nr_mib["sfn"],
                "" if nr["cfo_hz"] is None else f"{nr['cfo_hz']:.3f}",
                "" if nr["cfo_ppm"] is None else f"{nr['cfo_ppm']:.4f}",
                "" if nr.get("pss_papr_db") is None else f"{nr['pss_papr_db']:.3f}",
                "" if nr.get("sss_score") is None else f"{nr['sss_score']:.5f}",
                b["verdict"],
                int(b.get("cycle_index", 1)),
                int(b.get("notches_applied", 0)),
                f"{float(b.get('spur_suppression_db', 0.0)):.2f}",
                "" if lte.get("tx_ports") is None else lte["tx_ports"],
                "" if not lte.get("pbch_equalizer") else lte["pbch_equalizer"],
                "" if lte.get("apparent_cfo_hz") is None else f"{lte['apparent_cfo_hz']:.3f}",
                "" if lte.get("apparent_ppm") is None else f"{lte['apparent_ppm']:.5f}",
                "" if not lte_attr else (1 if lte_attr.get("xtal_ppm_valid") else 0),
                "" if not nr.get("pbch_equalizer") else nr["pbch_equalizer"],
                "" if nr.get("apparent_cfo_hz") is None else f"{nr['apparent_cfo_hz']:.3f}",
                "" if nr.get("apparent_ppm") is None else f"{nr['apparent_ppm']:.5f}",
                "" if not nr_attr else (1 if nr_attr.get("xtal_ppm_valid") else 0),
                "" if not active_attr else active_attr.get("target_motion", ""),
                "" if not active_attr else active_attr.get("attribution_status", ""),
            ]
        )
    _atomic_write_text(path, buf.getvalue())


def render_markdown_report(summary: dict[str, Any]) -> str:
    """Render a self-contained Markdown observatory report from ``summary``."""
    cap_chk = summary["capability_check"]
    final_dev = summary["final_device_state"]
    band = summary["band_plan"]
    sweep = summary["sweep"]
    cand_sel = summary["candidate_selection"]
    caps = summary["captures"]
    totals = summary["totals"]
    failures = summary["failures"]

    lines: list[str] = []
    lines.append(f"# Automated Radio Observatory Report — {band['label']}")
    lines.append("")
    cycles_completed = int(summary.get("cycles_completed", 1))
    cycles_target = int(summary.get("cycles_target", 1))
    cycle_note = (
        f" across `{cycles_completed}` cycle(s)"
        if cycles_target != 1 or cycles_completed > 1
        else ""
    )
    lines.append(
        f"Run `{summary['run_id']}` completed in `{summary['source']}` mode{cycle_note} "
        f"(`{summary['started_at_utc']}` -> `{summary['finished_at_utc']}`) across "
        f"`{sweep['points_captured']}/{sweep['points_requested']}` sweep centers, "
        f"selected `{len(cand_sel['selected'])}` candidate carrier(s) while filtering "
        f"`{len(cand_sel['filtered_spurs'])}` static DC / clock harmonic spur(s), "
        f"captured `{totals['bursts_captured']}` isolated IQ burst(s) "
        f"(`{totals['failures_count']}` failure(s), `{totals.get('total_notches_applied', 0)}` "
        f"FFT spur notch(es), max suppression `{totals.get('max_spur_suppression_db', 0.0):.2f} dB`, "
        f"overall duty cycle $\\eta_{{\\text{{capture}}}} = {totals['eta_capture_overall']:.6f}$), "
        f"and decoded `{totals['lte_mib_decoded']}` LTE MIB(s) and "
        f"`{totals['nr_mib_decoded']}` 5G NR MIB(s) "
        f"(`{totals['no_decode_bursts']}` burst(s) with no cellular decode). "
        f"Final device state verified `rf_owner={final_dev.get('rf_owner')}`, "
        f"`armed={final_dev.get('armed')}`, `baud={final_dev.get('baud')}`."
    )
    lines.append("")

    # Section 1: Device & Capability Verification
    lines.append("## 1. Device & Capability Check")
    lines.append("")
    lines.append("| Parameter | Initial State | Final State | Check |")
    lines.append("| --- | --- | --- | --- |")
    lines.append(f"| Firmware | `{cap_chk['fw']}` | `{final_dev.get('fw', cap_chk['fw'])}` | {'PASS' if cap_chk['checks']['firmware_present'] else 'FAIL'} |")
    lines.append(f"| Profile | `{cap_chk['profile']}` | `{final_dev.get('profile', cap_chk['profile'])}` | {'PASS' if cap_chk['checks']['profile_present'] else 'FAIL'} |")
    lines.append(f"| Serial Baud | `{cap_chk['baud']}` | `{final_dev.get('baud')}` | {'PASS' if cap_chk['checks']['initial_baud_115200'] and final_dev.get('baud') == 115200 else 'FAIL'} |")
    lines.append(f"| `rf_owner` | `{cap_chk['rf_owner']}` | `{final_dev.get('rf_owner')}` | {'PASS' if cap_chk['checks']['rf_owner_idle'] and final_dev.get('rf_owner') == 'IDLE' else 'FAIL'} |")
    lines.append(f"| `armed` | `{cap_chk['armed']}` | `{final_dev.get('armed')}` | {'PASS' if cap_chk['checks']['tx_disarmed'] and int(final_dev.get('armed', 0)) == 0 else 'FAIL'} |")
    heap_init = "n/a (replay)" if cap_chk["heap_int_min"] is None else f"{cap_chk['heap_int_min']:,} B"
    heap_fin = "n/a (replay)" if final_dev.get("heap_int_min") is None else f"{final_dev['heap_int_min']:,} B"
    lines.append(f"| `heap_int_min` (>= {HEAP_INT_MIN_FLOOR_BYTES:,} B) | `{heap_init}` | `{heap_fin}` | {'PASS' if cap_chk['checks']['heap_int_min_ok'] else 'FAIL'} |")
    lines.append(
        f"| SDR Capture Limits | `<= {cap_chk['sdr_max_samples']:,}` samples, `{cap_chk['supported_rates_msps']}` MS/s | same | "
        f"{'PASS' if cap_chk['checks']['sample_limit_ok'] and cap_chk['checks']['rate_limit_ok'] else 'FAIL'} |"
    )
    lines.append("")

    # Section 2: Wideband Spectrum Sweep & Panorama
    lines.append("## 2. Wideband Spectrum Sweep & Panorama")
    lines.append("")
    pano = sweep["panorama"]
    lines.append(
        f"- Band span: `{pano['start_freq_mhz']:.3f}` to `{pano['stop_freq_mhz']:.3f} MHz` "
        f"(bin `{pano['bin_hz'] / 1e3:.2f} kHz`, noise floor `{cand_sel['noise_floor_db']:.2f} dB`, "
        f"coverage gaps: `{len(pano['gaps_mhz'])}`)."
    )
    lines.append("")
    if sweep["points"]:
        lines.append("| Center (MHz) | Samples | Rate (MS/s) | Peak Freq (MHz) | Peak (dB) | Floor (dB) | SNR (dB) | DC Offset (LSB) | Clipping (%) | CRC32 |")
        lines.append("| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
        for pt in sweep["points"]:
            lines.append(
                f"| `{pt['freq_mhz']}` | `{pt['samples']}` | `{pt['rate_msps']}` | "
                f"`{pt['peak_freq_hz'] / 1e6:.3f}` | `{pt['peak_db']:.2f}` | "
                f"`{pt['noise_floor_db']:.2f}` | `{pt['snr_db']:.2f}` | "
                f"`{pt['dc_offset_mag']:.2f}` | `{pt['clipping_pct']:.4f}` | `{pt['crc32']}` |"
            )
        lines.append("")

    # Section 3: Candidate Carrier Selection & Spur Filtering
    lines.append("## 3. Candidate Carrier Selection & Spur Filtering")
    lines.append("")
    if cand_sel["selected"]:
        lines.append("| Rank | Tune (MHz) | Centroid (MHz) | BW (MHz) | CFAR SNR (dB) | Band Excess (dB) | Floor Excess (dB) | Score | Rationale |")
        lines.append("| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
        for c in cand_sel["selected"]:
            lines.append(
                f"| `{c['rank']}` | `{c['tune_freq_mhz']}` | `{c['centroid_freq_mhz']:.3f}` | "
                f"`{c['bandwidth_mhz']:.2f}` | `{c['cfar_snr_db']:.2f}` | "
                f"`{c['band_power_excess_db']:.2f}` | `{c['noise_floor_excess_db']:.2f}` | "
                f"`{c['score']:.2f}` | {c['rationale']} |"
            )
        lines.append("")
    else:
        lines.append("No candidate carriers exceeded selection thresholds.")
        lines.append("")

    if cand_sel["filtered_spurs"]:
        lines.append("### Filtered Static DC / Clock Harmonic Spurs")
        lines.append("")
        lines.append("| Freq (MHz) | Peak (dB) | CFAR SNR (dB) | BW (kHz) | Filter Rationale |")
        lines.append("| ---: | ---: | ---: | ---: | --- |")
        for sp in cand_sel["filtered_spurs"]:
            lines.append(
                f"| `{sp['freq_mhz']:.3f}` | `{sp['peak_db']:.2f}` | `{sp['cfar_snr_db']:.2f}` | "
                f"`{sp['bandwidth_hz'] / 1e3:.1f}` | {sp['rationale']} |"
            )
        lines.append("")

    # Section 4: Gap-Aware Waterfall Timeline & Capture Duty Cycle
    lines.append("## 4. Gap-Aware Waterfall Timeline & Capture Duty Cycle")
    lines.append("")
    lines.append(
        "Discontinuous IQ bursts are analyzed strictly per burst and are never concatenated across "
        "inter-burst gaps. Per-burst duty cycle is "
        "$\\eta_{\\text{capture}} = \\text{capture\\_us} / (\\text{capture\\_us} + \\text{gap\\_us})$."
    )
    lines.append("")
    if caps["candidates"]:
        lines.append("| Cycle | Rank | Freq (MHz) | Bursts OK/Req (Init+Esc) | Failed | Total Capture (us) | Total Gap (us) | Median Gap (us) | $\\eta_{\\text{capture}}$ | Verdict |")
        lines.append("| ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |")
        for ca in caps["candidates"]:
            init_r = int(ca.get("initial_bursts_requested", ca["bursts_requested"]))
            esc_r = int(ca.get("escalated_bursts_requested", 0))
            lines.append(
                f"| `{ca.get('cycle_index', 1)}` | `{ca['candidate_rank']}` | `{ca['freq_mhz']}` | "
                f"`{ca['bursts_captured']}/{ca['bursts_requested']}` (`{init_r}+{esc_r}`) | `{ca['bursts_failed']}` | "
                f"`{ca['total_capture_us']:,}` | `{ca['total_gap_us']:,}` | "
                f"`{ca['median_gap_us']:.1f}` | `{ca['eta_capture']:.6f}` | `{ca['verdict']}` |"
            )
        lines.append("")

    # Section 4b: Sampling Phase-Coverage & Aliasing Diagnostics
    phase_diag = summary.get("phase_diagnostics")
    if isinstance(phase_diag, dict):
        gdist = phase_diag.get("gap_us_distribution") or {}
        gmod = phase_diag.get("gap_mod_us") or {}
        lines.append("### Sampling Phase-Coverage & Aliasing Diagnostics")
        lines.append("")
        lines.append(
            f"- Phase mode: `{phase_diag.get('phase_mode', 'fixed')}` "
            f"(jitter `[{phase_diag.get('jitter_min_ms', 0.0):.2f}, {phase_diag.get('jitter_max_ms', 0.0):.2f}] ms`), "
            f"overall aliasing risk: `{phase_diag.get('overall_aliasing_risk', 'insufficient_samples')}`."
        )
        lines.append(
            f"- Empirical `gap_us` (`n={gdist.get('sample_count', 0)}`): "
            f"min `{gdist.get('min_us', 0.0):.1f}`, median `{gdist.get('median_us', 0.0):.1f}`, "
            f"p95 `{gdist.get('p95_us', 0.0):.1f}`, max `{gdist.get('max_us', 0.0):.1f}`, "
            f"std `{gdist.get('std_us', 0.0):.1f}` us."
        )
        lines.append("")
        if gmod:
            lines.append("| Modulo Period | Samples | Occupied Bins | Bin Occupancy | $\\chi^2$ | p-value | Uniformity Score | Aliasing Risk |")
            lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
            for p_key in sorted(gmod.keys(), key=lambda x: int(x)):
                h = gmod[p_key]
                lines.append(
                    f"| `{int(h['period_us']):,} us` (`{h['period_ms']:.0f} ms`) | "
                    f"`{h['sample_count']}` | `{h['occupied_bins']}/{h['num_bins']}` | "
                    f"`{h['bin_occupancy']:.3f}` | `{h['chi2_stat']:.2f}` | "
                    f"`{h['chi2_p_value']:.4f}` | `{h['uniformity_score']:.4f}` | `{h['aliasing_risk']}` |"
                )
            lines.append("")

    # Section 4c: Decoupled Decode Queue, Segments & Long-Run Budgets
    dp = summary.get("decode_pipeline")
    seg_meta = summary.get("segmentation")
    if isinstance(dp, dict) or isinstance(seg_meta, dict):
        lines.append("### Decoupled Decode Queue, Segments & Long-Run Budgets")
        lines.append("")
        dp = dp or {}
        seg_meta = seg_meta or {}
        lines.append("| Metric | Value |")
        lines.append("| --- | --- |")
        lines.append(f"| Decode mode | `{dp.get('decode_mode', 'inline')}` (requested `{dp.get('decode_mode_requested', dp.get('decode_mode', 'inline'))}`) |")
        lines.append(
            f"| Bounded queue (`depth / high_water / max`) | "
            f"`{dp.get('decode_queue_depth', 0)}` / `{dp.get('decode_queue_high_water', 0)}` / `{dp.get('decode_queue_max', 0)}` |"
        )
        lines.append(
            f"| Segments (`queued / completed / deferred / waits`) | "
            f"`{dp.get('decode_segments_queued', 0)}` / `{dp.get('decode_segments_completed', 0)}` / "
            f"`{dp.get('decode_backpressure_deferred', 0)}` / `{dp.get('decode_backpressure_waits', 0)}` |"
        )
        lines.append(
            f"| Indexed segments & disk | `{seg_meta.get('segments_count', 0)}` segment(s), "
            f"`{seg_meta.get('disk_used_mb', 0.0):.3f} MB` "
            f"(budget `{seg_meta.get('max_disk_mb')}` MB), elapsed `{seg_meta.get('elapsed_s', 0.0):.2f} s` "
            f"(budget `{seg_meta.get('duration_s')}` s), stop reason `{seg_meta.get('budget_stop_reason') or 'none'}` |"
        )
        lines.append("")

    exp_meta = summary.get("experiment_metadata")
    if isinstance(exp_meta, dict) and any(
        exp_meta.get(k) not in (None, "", [], 0.0)
        for k in ("experiment_id", "env_label", "antenna_orientation", "gain_list", "center_shift_mhz", "enclosure_state")
    ):
        lines.append("### Controlled RF Experiment Metadata (A1-A5)")
        lines.append("")
        lines.append("| Field | Value |")
        lines.append("| --- | --- |")
        for k in ("experiment_id", "env_label", "antenna_orientation", "gain", "gain_list", "center_shift_mhz", "enclosure_state"):
            lines.append(f"| `{k}` | `{exp_meta.get(k)}` |")
        lines.append("")

    # Section 5: Per-Burst Signal Quality & WP3 Hardened LTE/NR Broadcast Decoding
    lines.append("## 5. Per-Burst Signal Quality & WP3 Hardened LTE/NR Broadcast Decoding")
    lines.append("")
    lines.append(
        "Measured apparent CFO combines receiver crystal offset, nominal carrier center error, and Doppler "
        "($\\Delta f_{\\text{apparent}} = \\Delta f_{\\text{XTAL}} + \\Delta f_{\\text{center}} + \\Delta f_{\\text{Doppler}}$). "
        "`apparent_ppm = apparent_cfo_hz / f_c_mhz` is reported separately from attributed receiver XTAL ppm."
    )
    lines.append("")
    if caps["candidates"]:
        lines.append("### Multi-Burst Consensus, TX Ports, Spur Notching & Physical CFO Attribution")
        lines.append("")
        lines.append("| Freq (MHz) | Notches / Max Supp (dB) | LTE PCI/MIB | LTE TX Ports | LTE Consensus & Apparent CFO | NR PCI/MIB | NR Consensus & Apparent CFO | CFO Attribution |")
        lines.append("| ---: | --- | ---: | ---: | --- | ---: | --- | --- |")
        for ca in caps["candidates"]:
            lte = ca["lte"]
            nr = ca["nr"]
            l_cons = lte.get("consensus") or {}
            n_cons = nr.get("consensus") or {}
            l_attr = l_cons.get("cfo_attribution") or lte.get("cfo_attribution") or {}
            n_attr = n_cons.get("cfo_attribution") or nr.get("cfo_attribution") or {}

            if l_cons.get("apparent_cfo_hz") is not None:
                lte_s = (
                    f"PCI `{l_cons.get('consensus_pci') or lte['dominant_pci']}` "
                    f"(lock=`{l_cons.get('consensus_locked')}`, votes=`{l_cons.get('pci_votes', 0)}`), "
                    f"`{l_cons['apparent_cfo_hz']:+.1f} Hz` (`{l_cons['apparent_ppm']:+.2f}` apparent ppm)"
                )
            else:
                lte_s = "none"

            if n_cons.get("apparent_cfo_hz") is not None:
                nr_s = (
                    f"PCI `{n_cons.get('consensus_pci') or nr['dominant_pci']}` "
                    f"(lock=`{n_cons.get('consensus_locked')}`, votes=`{n_cons.get('pci_votes', 0)}`), "
                    f"`{n_cons['apparent_cfo_hz']:+.1f} Hz` (`{n_cons['apparent_ppm']:+.2f}` apparent ppm)"
                )
            else:
                nr_s = "none"

            active_attr = l_attr if l_cons.get("apparent_cfo_hz") is not None else n_attr
            if active_attr and active_attr.get("apparent_cfo_hz") is not None:
                attr_s = (
                    f"`{active_attr.get('attribution_status')}` "
                    f"(motion=`{active_attr.get('target_motion')}`, "
                    f"xtal_valid=`{active_attr.get('xtal_ppm_valid')}`)"
                )
            else:
                attr_s = "n/a"

            tx_ports_s = "n/a" if ca.get("tx_ports") is None else f"`{ca['tx_ports']}-TX`"
            notch_s = f"`{ca.get('total_notches_applied', 0)}` / `{ca.get('max_spur_suppression_db', 0.0):.1f} dB`"
            lines.append(
                f"| `{ca['freq_mhz']}` | {notch_s} | `{lte['pci_detected_count']}/{lte['mib_decoded_count']}` | "
                f"{tx_ports_s} | {lte_s} | `{nr['pci_detected_count']}/{nr['mib_decoded_count']}` | "
                f"{nr_s} | {attr_s} |"
            )
        lines.append("")

    if caps["bursts"]:
        lines.append("### Per-Burst Decode & Quality Table")
        lines.append("")
        lines.append("| Seq | Freq (MHz) | Capture / Gap (us) | $\\eta_{\\text{capture}}$ | DC (LSB) | Notches / Supp | LTE PCI / MIB / Ports / SFN / Apparent CFO | NR PCI / MIB / SFN / Apparent CFO | Verdict |")
        lines.append("| ---: | ---: | --- | ---: | ---: | --- | --- | --- | --- |")
        for b in caps["bursts"]:
            lm = b["lte"].get("mib") or {}
            nm = b["nr"].get("mib") or {}
            lte_s = (
                f"PCI `{b['lte']['pci']}` MIB=`{b['lte']['mib_decoded']}` "
                f"ports=`{b['lte'].get('tx_ports')}` SFN=`{lm.get('sfn')}` "
                f"`{b['lte']['cfo_hz']:+.0f} Hz`"
                if b["lte"]["detected"]
                else f"none (PAPR `{b['lte'].get('pss_papr_db', 0.0):.1f} dB`)"
            )
            nr_s = (
                f"PCI `{b['nr']['pci']}` MIB=`{b['nr']['mib_decoded']}` "
                f"SFN=`{nm.get('sfn')}` `{b['nr']['cfo_hz']:+.0f} Hz`"
                if b["nr"]["detected"]
                else f"none (PAPR `{b['nr'].get('pss_papr_db', 0.0):.1f} dB`)"
            )
            notch_b = f"`{b.get('notches_applied', 0)}` / `{b.get('spur_suppression_db', 0.0):.1f} dB`"
            lines.append(
                f"| `{b['seq']}` | `{b['freq_mhz']}` | `{b['capture_us']:,} / {b['gap_us']:,}` | "
                f"`{b['eta_capture']:.6f}` | `{b['iq_explorer']['dc_offset_mag']:.2f}` | "
                f"{notch_b} | {lte_s} | {nr_s} | `{b['verdict']}` |"
            )
        lines.append("")

    # Section 6: Failures & Artifacts
    lines.append("## 6. Failures, Resilience & Artifact Manifest")
    lines.append("")
    if failures:
        lines.append("| Stage | Kind | Freq (MHz) | Burst | Message | Recovery |")
        lines.append("| --- | --- | ---: | --- | --- | --- |")
        for f in failures:
            lines.append(
                f"| `{f['stage']}` | `{f['kind']}` | `{f['freq_mhz']}` | "
                f"`{f.get('burst_index')}` | {f['message']} | `{f['recovery_action']}` |"
            )
        lines.append("")
    else:
        lines.append("Zero capture, CRC32, or timeout failures occurred during this run.")
        lines.append("")

    lines.append("Generated bundle files:")
    for key, rel in sorted(summary["artifacts"].items()):
        lines.append(f"- `{key}`: `{rel}`")
    lines.append("")
    return "\n".join(lines)


# =====================================================================
# Sprint 4: Crash-safe segmented storage & decoupled decode workers
# =====================================================================


def _worker_ignore_sigint() -> None:
    """Ignore SIGINT inside decode worker subprocess so parent handles teardown cleanly."""
    try:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    except Exception:
        pass


def _worker_ping() -> int:
    """Lightweight subprocess health check returning worker PID."""
    return os.getpid()


def _cpu_burn_ms(duration_ms: float) -> float:
    """Deterministic CPU-bound loop for testing GIL/process isolation under load."""
    ms = float(duration_ms)
    if ms <= 0.0:
        return 0.0
    end = time.perf_counter() + (ms / 1000.0)
    acc = 0.0
    x = 1.0001
    while time.perf_counter() < end:
        for _ in range(512):
            acc += math.sin(x) * math.cos(x)
            x += 0.0003
    return acc


def _build_lightweight_burst_record(
    burst: dict[str, Any],
    *,
    candidate_rank: int,
    cycle_index: int,
    status_tag: str,
    segment_id: str,
    segment_index: int,
) -> dict[str, Any]:
    """Build a schema-compatible burst analysis record without running cellular/DSP decode."""
    disabled_rat = {
        "status": status_tag,
        "detected": False,
        "pss_detected": False,
        "sss_detected": False,
        "mib_decoded": False,
        "pci": None,
        "tx_ports": None,
        "num_tx_ports": None,
        "pbch_equalizer": None,
        "cfo_hz": None,
        "cfo_ppm": None,
        "apparent_cfo_hz": None,
        "apparent_ppm": None,
        "cfo_attribution": None,
        "notches_applied": 0,
        "spur_suppression_db": 0.0,
        "pss_papr_db": 0.0,
        "sss_score": 0.0,
        "mib": None,
    }
    return {
        "cycle_index": int(cycle_index),
        "candidate_rank": int(candidate_rank),
        "segment_id": segment_id,
        "segment_index": int(segment_index),
        "burst_index": int(burst.get("burst_index", 0)),
        "seq": int(burst["seq"]),
        "ts_us": int(burst["ts_us"]),
        "burst_start_us": max(0, int(burst["ts_us"]) - int(burst["capture_us"])),
        "freq_mhz": int(burst["freq_mhz"]),
        "rate_msps": int(burst["rate_msps"]),
        "samples": int(burst["samples"]),
        "bytes": int(burst["bytes"]),
        "gain_mode": str(burst["gain_mode"]),
        "gain_code": int(burst["gain_code"]),
        "capture_us": int(burst["capture_us"]),
        "gap_us": int(burst["gap_us"]),
        "eta_capture": float(burst.get("eta_capture", compute_eta_capture(int(burst["capture_us"]), int(burst["gap_us"])))),
        "crc32": str(burst["crc32"]),
        "crc_ok": bool(burst.get("crc_ok", True)),
        "pll_in_window": bool(burst.get("pll_in_window", True)),
        "clipped": int(burst.get("clipped", 0)),
        "guard_ok": bool(burst.get("guard_ok", True)),
        "transport": str(burst.get("transport", "")),
        "iq_file": str(burst.get("iq_file", "")),
        "meta_file": str(burst.get("meta_file", "")),
        "notches_applied": 0,
        "spur_suppression_db": 0.0,
        "tx_ports": None,
        "spur_mitigation": {
            "dc_removed_mag": 0.0,
            "notches_applied": 0,
            "spurs_detected_count": 0,
            "spur_suppression_db": 0.0,
            "notched_spurs": [],
        },
        "spectrum": {
            "peak_freq_hz": float(burst["freq_mhz"]) * 1e6,
            "peak_db": 0.0,
            "noise_floor_db": 0.0,
            "snr_db": 0.0,
            "segments": 0,
        },
        "iq_explorer": {
            "dc_offset_mag": 0.0,
            "rms_mag": 0.0,
            "mean_power": 0.0,
            "papr_db": 0.0,
            "iq_gain_imbalance_db": 0.0,
            "iq_quadrature_error_deg": 0.0,
            "image_rejection_est_db": 0.0,
        },
        "noise_spur_clipping": {
            "clipping_pct": 0.0,
            "clipped_samples": int(burst.get("clipped", 0)),
            "headroom_db": 0.0,
            "dc_spur_prominence_db": 0.0,
            "noise_floor_median_db": 0.0,
            "spectral_flatness": 0.0,
            "spur_count": 0,
        },
        "lte": dict(disabled_rat),
        "nr": dict(disabled_rat),
        "verdict": status_tag,
    }


def _persist_segment_raw(
    bursts: Sequence[dict[str, Any]],
    *,
    bundle_dir: Path,
    segment_index: int,
    cycle_index: int,
    candidate_rank: int,
    freq_mhz: int,
    nominal_freq_mhz: int,
    burst_index_start: int,
    source: str,
    gain: str | int,
    phase_mode: str,
    decode_status: str,
    experiment_metadata: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Atomically write one crash-safe raw IQ segment under ``segments/seg_NNNN/``.

    Performs ONLY C-speed CRC32 concatenation and atomic file replacement so the
    acquisition producer never blocks serial RX on Python DSP or unpacking.
    """
    seg_id = f"seg_{int(segment_index):04d}"
    seg_rel_dir = f"segments/{seg_id}"
    seg_dir = bundle_dir / "segments" / seg_id
    seg_dir.mkdir(parents=True, exist_ok=True)

    iq_path = seg_dir / "segment_iq.iq8"
    iq_meta_path = seg_dir / "segment_iq.json"
    seg_meta_path = seg_dir / "segment_meta.json"

    raw_chunks: list[bytes] = []
    sidecar_bursts: list[dict[str, Any]] = []
    lightweight_refs: list[dict[str, Any]] = []
    byte_offset = 0
    cap_us_total = 0
    gap_us_total = 0

    for rel_idx, b in enumerate(bursts):
        chunk = bytes(b["iq8_bytes"])
        b_crc = str(b.get("crc32") or s3cap.crc32_hex(chunk)).lower()
        cap_us = int(b["capture_us"])
        gap_us = int(b["gap_us"])
        cap_us_total += cap_us
        gap_us_total += gap_us
        b_idx = burst_index_start + rel_idx
        rec_meta = {
            "seq": int(b["seq"]),
            "ts_us": int(b["ts_us"]),
            "freq_mhz": int(b["freq_mhz"]),
            "rate_msps": int(b["rate_msps"]),
            "samples": int(b["samples"]),
            "bytes": len(chunk),
            "byte_offset": byte_offset,
            "burst_idx": rel_idx,
            "burst_index": b_idx,
            "burst_total": len(bursts),
            "gain_mode": str(b["gain_mode"]),
            "gain_code": int(b["gain_code"]),
            "iq_fmt": str(b.get("iq_fmt", "iq8_qneg")),
            "clipped": int(b["clipped"]),
            "pll_in_window": bool(b["pll_in_window"]),
            "crc32": b_crc,
            "crc_ok": bool(b.get("crc_ok", True)),
            "capture_us": cap_us,
            "gap_us": gap_us,
            "eta_capture": compute_eta_capture(cap_us, gap_us),
            "applied_jitter_ms": float(b.get("applied_jitter_ms", 0.0)),
            "guard_ok": bool(b.get("guard_ok", True)),
            "transport": str(b.get("transport", source)),
        }
        sidecar_bursts.append(rec_meta)
        ref = dict(rec_meta)
        ref["iq_file"] = f"{seg_rel_dir}/segment_iq.iq8"
        ref["meta_file"] = f"{seg_rel_dir}/segment_iq.json"
        lightweight_refs.append(ref)
        raw_chunks.append(chunk)
        byte_offset += len(chunk)

    combined = b"".join(raw_chunks)
    overall_crc = s3cap.crc32_hex(combined)
    rate_msps = int(bursts[0]["rate_msps"]) if bursts else 16
    samples_per_burst = int(bursts[0]["samples"]) if bursts else 0
    timing = s3cap.compute_capture_timing(sidecar_bursts, rate_msps=rate_msps)
    created_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    _atomic_write_bytes(iq_path, combined)

    sidecar_doc = {
        "schema_version": s3cap.SCHEMA_VERSION,
        "observatory_schema": SCHEMA_VERSION,
        "segment_id": seg_id,
        "segment_index": int(segment_index),
        "cycle_index": int(cycle_index),
        "candidate_rank": int(candidate_rank),
        "source": source,
        "captured_at_utc": created_utc,
        "iq_file": iq_path.name,
        "iq_fmt": str(bursts[0].get("iq_fmt", "iq8_qneg")) if bursts else "iq8_qneg",
        "freq_mhz": int(freq_mhz),
        "nominal_freq_mhz": int(nominal_freq_mhz),
        "rate_msps": rate_msps,
        "samples_per_burst": samples_per_burst,
        "bursts_requested": len(bursts),
        "bursts_captured": len(bursts),
        "total_samples": sum(int(x["samples"]) for x in sidecar_bursts),
        "total_bytes": len(combined),
        "payload_bytes": len(combined),
        "overall_crc32": overall_crc,
        "all_crc_ok": True,
        "all_guard_ok": all(bool(x["guard_ok"]) for x in sidecar_bursts),
        "eta_capture": timing["eta_capture"],
        "timing": timing,
        "phase_mode": phase_mode,
        "gain": gain,
        "experiment_metadata": experiment_metadata,
        "bursts": sidecar_bursts,
    }
    _atomic_write_json(iq_meta_path, sidecar_doc)

    seq_start = int(sidecar_bursts[0]["seq"]) if sidecar_bursts else 0
    seq_end = int(sidecar_bursts[-1]["seq"]) if sidecar_bursts else 0
    bytes_on_disk = _compute_dir_bytes(seg_dir)

    seg_entry = {
        "schema_version": SEGMENT_META_SCHEMA,
        "segment_id": seg_id,
        "segment_index": int(segment_index),
        "segment_dir": seg_rel_dir,
        "cycle_index": int(cycle_index),
        "candidate_rank": int(candidate_rank),
        "freq_mhz": int(freq_mhz),
        "nominal_freq_mhz": int(nominal_freq_mhz),
        "rate_msps": rate_msps,
        "samples_per_burst": samples_per_burst,
        "bursts_count": len(sidecar_bursts),
        "burst_index_start": int(burst_index_start),
        "seq_start": seq_start,
        "seq_end": seq_end,
        "capture_us_total": cap_us_total,
        "gap_us_total": gap_us_total,
        "eta_capture": timing["eta_capture"],
        "gain": gain,
        "phase_mode": phase_mode,
        "iq_file": f"{seg_rel_dir}/segment_iq.iq8",
        "iq_meta_file": f"{seg_rel_dir}/segment_iq.json",
        "meta_file": f"{seg_rel_dir}/segment_meta.json",
        "decode_file": f"{seg_rel_dir}/decode_result.json",
        "decode_status": decode_status,
        "overall_crc32": overall_crc,
        "bytes_on_disk": bytes_on_disk,
        "created_at_utc": created_utc,
        "decoded_at_utc": None,
        "lte_pci_detected": 0,
        "lte_mib_decoded": 0,
        "nr_pci_detected": 0,
        "nr_mib_decoded": 0,
        "experiment_metadata": experiment_metadata,
    }
    _atomic_write_json(seg_meta_path, seg_entry)
    seg_entry["bytes_on_disk"] = _compute_dir_bytes(seg_dir)
    return seg_entry, lightweight_refs


def load_segments_index(bundle_dir: str | Path) -> dict[str, Any]:
    """Load and return ``segments_index.json`` from a segmented observatory bundle."""
    bdir = Path(bundle_dir)
    idx_path = bdir if bdir.is_file() else (bdir / "segments_index.json")
    if not idx_path.is_file():
        raise FileNotFoundError(f"segments_index.json not found at {idx_path}")
    return json.loads(idx_path.read_text(encoding="utf-8"))


def _decode_segment_worker(task: dict[str, Any]) -> dict[str, Any]:
    """Picklable top-level worker decoding one persisted IQ segment off the serial RX thread."""
    t0 = time.monotonic()
    seg_id = str(task["segment_id"])
    seg_idx = int(task["segment_index"])
    bundle_dir = Path(task["bundle_dir"])
    iq_meta_path = Path(task["iq_meta_path"])
    decode_result_path = Path(task["decode_result_path"])
    dcfg = dict(task["decode_cfg"])

    burn_ms = float(dcfg.get("decode_burn_ms", 0.0))
    if burn_ms > 0.0:
        _cpu_burn_ms(burn_ms)

    isolated = load_iq8_bursts_isolated(iq_meta_path)
    worker_cfg = ObservatoryConfig(
        source=str(task["source"]),
        fft_size=int(dcfg["fft_size"]),
        max_cfo_hz=float(dcfg["max_cfo_hz"]),
        decode_lte=bool(dcfg["decode_lte"]),
        decode_nr=bool(dcfg["decode_nr"]),
        decode_mib=bool(dcfg["decode_mib"]),
        target_motion=str(dcfg["target_motion"]),
        known_doppler_hz=dcfg.get("known_doppler_hz"),
        carrier_center_offset_hz=float(dcfg.get("carrier_center_offset_hz", 0.0)),
        carrier_center_uncertainty_hz=float(dcfg.get("carrier_center_uncertainty_hz", 0.0)),
        doppler_uncertainty_hz=dcfg.get("doppler_uncertainty_hz"),
        mock_use_numpy=dcfg.get("mock_use_numpy"),
    )

    candidate_rank = int(task["candidate_rank"])
    cycle_index = int(task["cycle_index"])
    burst_index_start = int(task["burst_index_start"])
    write_legacy = bool(dcfg.get("write_legacy_captures", False))
    write_npz = bool(dcfg.get("write_npz", False))
    cycle_prefix = str(dcfg.get("cycle_prefix", ""))

    analyses: list[dict[str, Any]] = []
    for rel_idx, burst in enumerate(isolated):
        b_idx = burst_index_start + rel_idx
        burst["burst_index"] = b_idx
        if write_legacy:
            iq_rel, meta_rel = _persist_single_burst(
                burst,
                bundle_dir=bundle_dir,
                subdir="captures",
                stem=f"{cycle_prefix}cand_{candidate_rank:02d}_{int(burst['freq_mhz'])}mhz_b{b_idx:02d}_seq{int(burst['seq']):04d}",
                source=str(task["source"]),
                write_npz=write_npz,
            )
            burst["iq_file"] = iq_rel
            burst["meta_file"] = meta_rel
        else:
            burst["iq_file"] = str(task["iq_file_rel"])
            burst["meta_file"] = str(task["iq_meta_rel"])

        analysis = analyze_single_burst(
            burst,
            worker_cfg,
            candidate_rank=candidate_rank,
            cycle_index=cycle_index,
        )
        analysis["segment_id"] = seg_id
        analysis["segment_index"] = seg_idx
        analyses.append(analysis)

    elapsed_s = round(max(0.0, time.monotonic() - t0), 4)
    decoded_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    decode_doc = {
        "schema_version": SEGMENT_DECODE_SCHEMA,
        "segment_id": seg_id,
        "segment_index": seg_idx,
        "cycle_index": cycle_index,
        "candidate_rank": candidate_rank,
        "freq_mhz": int(task["freq_mhz"]),
        "decode_mode": str(task["decode_mode"]),
        "worker_pid": os.getpid(),
        "decoded_at_utc": decoded_utc,
        "decode_elapsed_s": elapsed_s,
        "bursts_decoded": len(analyses),
        "lte_pci_detected": sum(1 for a in analyses if a["lte"]["detected"]),
        "lte_mib_decoded": sum(1 for a in analyses if a["lte"]["mib_decoded"]),
        "nr_pci_detected": sum(1 for a in analyses if a["nr"]["detected"]),
        "nr_mib_decoded": sum(1 for a in analyses if a["nr"]["mib_decoded"]),
        "bursts": analyses,
    }
    _atomic_write_json(decode_result_path, decode_doc)
    return decode_doc


class DecoupledSegmentDecoder:
    """Bounded-queue, GIL-isolated decode consumer decoupling CPU DSP from serial RX.

    Supports four explicit modes:
    - ``async_process``: Dedicated ``ProcessPoolExecutor(max_workers=1)`` child
      process fed from a bounded ``queue.Queue(maxsize=N)`` via one coordinator
      thread (zero Python GIL contention with serial RX; clean fallback to
      ``async_thread`` if subprocess spawning is unavailable).
    - ``async_thread``: Dedicated single consumer thread draining bounded
      ``queue.Queue(maxsize=N)``.
    - ``inline``: Synchronous decode on the calling thread while still emitting
      identical segment artifacts and queue metrics.
    - ``capture_only``: Zero decode work; marks all segments ``capture_only``.
    """

    def __init__(
        self,
        *,
        decode_mode: str = DEFAULT_DECODE_MODE,
        queue_max: int = DEFAULT_DECODE_QUEUE_MAX,
        backpressure_wait_s: float = DEFAULT_DECODE_BACKPRESSURE_WAIT_S,
        on_segment_decoded: Callable[[str, dict[str, Any] | None, str | None], None] | None = None,
        worker_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        if decode_mode not in ALLOWED_DECODE_MODES:
            raise ValueError(f"unsupported decode_mode: {decode_mode!r}")
        if int(queue_max) < 1:
            raise ValueError(f"queue_max must be >= 1, got {queue_max}")

        self.decode_mode_requested = decode_mode
        self.decode_mode = decode_mode
        self.fallback_reason: str | None = None
        self.queue_max = int(queue_max)
        self.backpressure_wait_s = max(0.0, float(backpressure_wait_s))
        self._on_segment_decoded = on_segment_decoded
        self._worker_fn = worker_fn or _decode_segment_worker

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._queue: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=self.queue_max)
        self._queued_unpopped = 0
        self._in_flight = False
        self.queue_high_water = 0
        self.segments_queued = 0
        self.segments_completed = 0
        self.segments_failed = 0
        self.backpressure_waits = 0
        self.backpressure_deferred = 0
        self.worker_pids: set[int] = set()
        self.results_by_segment: dict[str, dict[str, Any]] = {}
        self.errors_by_segment: dict[str, str] = {}
        self.deferred_segment_ids: list[str] = []
        self._events: dict[str, threading.Event] = {}

        self._pool: concurrent.futures.ProcessPoolExecutor | None = None
        self._consumer_thread: threading.Thread | None = None
        self._started = False
        self._closed = False

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        if self.decode_mode in ("inline", "capture_only"):
            return

        if self.decode_mode == "async_process":
            if self._worker_fn is not _decode_segment_worker:
                # Non-default test hook may be a local closure (unpicklable on Windows spawn).
                try:
                    import pickle

                    pickle.dumps(self._worker_fn)
                except Exception as exc:
                    self.decode_mode = "async_thread"
                    self.fallback_reason = f"custom_worker_unpicklable:{type(exc).__name__}"

        if self.decode_mode == "async_process":
            prev_pypath = os.environ.get("PYTHONPATH")
            add_paths = [str(ANALYSIS_DIR), str(TOOLS_DIR)]
            merged_parts = list(add_paths)
            if prev_pypath:
                for p in prev_pypath.split(os.pathsep):
                    if p and p not in merged_parts:
                        merged_parts.append(p)
            os.environ["PYTHONPATH"] = os.pathsep.join(merged_parts)
            try:
                pool = concurrent.futures.ProcessPoolExecutor(
                    max_workers=1,
                    initializer=_worker_ignore_sigint,
                )
                warmup_pid = pool.submit(_worker_ping).result(timeout=20.0)
                self._pool = pool
                with self._lock:
                    self.worker_pids.add(int(warmup_pid))
            except Exception as exc:
                try:
                    if self._pool is not None:
                        self._pool.shutdown(wait=False, cancel_futures=True)
                except Exception:
                    pass
                self._pool = None
                self.decode_mode = "async_thread"
                self.fallback_reason = f"process_pool_unavailable:{type(exc).__name__}:{exc}"
            finally:
                if prev_pypath is None:
                    os.environ.pop("PYTHONPATH", None)
                else:
                    os.environ["PYTHONPATH"] = prev_pypath

        self._consumer_thread = threading.Thread(
            target=self._consumer_loop,
            name=f"fg-obs-decode-{self.decode_mode}",
            daemon=True,
        )
        self._consumer_thread.start()

    def _consumer_loop(self) -> None:
        while True:
            try:
                item = self._queue.get(timeout=0.05)
            except queue.Empty:
                if self._stop_event.is_set():
                    break
                continue

            if item is None:
                self._queue.task_done()
                break

            seg_id = str(item["segment_id"])
            with self._lock:
                self._queued_unpopped = max(0, self._queued_unpopped - 1)
                self._in_flight = True

            res: dict[str, Any] | None = None
            err_msg: str | None = None
            try:
                if self._pool is not None and self.decode_mode == "async_process":
                    fut = self._pool.submit(self._worker_fn, item)
                    res = fut.result()
                else:
                    res = self._worker_fn(item)
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
            finally:
                with self._lock:
                    self._in_flight = False
                    if err_msg is None and res is not None:
                        self.results_by_segment[seg_id] = res
                        self.segments_completed += 1
                        if "worker_pid" in res:
                            self.worker_pids.add(int(res["worker_pid"]))
                    else:
                        self.errors_by_segment[seg_id] = err_msg or "unknown_decode_error"
                        self.segments_failed += 1
                    ev = self._events.get(seg_id)
                if self._on_segment_decoded is not None:
                    try:
                        self._on_segment_decoded(seg_id, res, err_msg)
                    except Exception:
                        pass
                if ev is not None:
                    ev.set()
                self._queue.task_done()

    def submit(self, task: dict[str, Any]) -> str:
        """Submit a compact segment decode task; returns ``queued``, ``completed``, ``deferred``, or ``capture_only``."""
        if not self._started:
            self.start()

        seg_id = str(task["segment_id"])
        task = dict(task)
        task["decode_mode"] = self.decode_mode

        if self.decode_mode == "capture_only":
            return "capture_only"

        ev = threading.Event()
        with self._lock:
            self._events[seg_id] = ev

        if self.decode_mode == "inline":
            with self._lock:
                self.segments_queued += 1
                self.queue_high_water = max(self.queue_high_water, 1)
                self._in_flight = True
            res: dict[str, Any] | None = None
            err_msg: str | None = None
            try:
                res = self._worker_fn(task)
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
            finally:
                with self._lock:
                    self._in_flight = False
                    if err_msg is None and res is not None:
                        self.results_by_segment[seg_id] = res
                        self.segments_completed += 1
                        if "worker_pid" in res:
                            self.worker_pids.add(int(res["worker_pid"]))
                    else:
                        self.errors_by_segment[seg_id] = err_msg or "unknown_decode_error"
                        self.segments_failed += 1
            if self._on_segment_decoded is not None:
                self._on_segment_decoded(seg_id, res, err_msg)
            ev.set()
            return "completed" if err_msg is None else "failed"

        # Asynchronous bounded queue (`async_process` or `async_thread`).
        try:
            self._queue.put_nowait(task)
        except queue.Full:
            with self._lock:
                self.backpressure_waits += 1
            try:
                if self.backpressure_wait_s > 0.0:
                    self._queue.put(task, timeout=self.backpressure_wait_s)
                else:
                    raise queue.Full
            except queue.Full:
                with self._lock:
                    self.backpressure_deferred += 1
                    self.deferred_segment_ids.append(seg_id)
                ev.set()
                return "deferred"

        with self._lock:
            self.segments_queued += 1
            self._queued_unpopped += 1
            depth = min(self.queue_max, max(self._queue.qsize(), self._queued_unpopped))
            if depth > self.queue_high_water:
                self.queue_high_water = depth
        return "queued"

    def wait_for_segments(self, segment_ids: Sequence[str], timeout_s: float | None = None) -> bool:
        """Wait until all specified segment IDs complete decoding (used for adaptive escalation)."""
        deadline = None if timeout_s is None else (time.monotonic() + float(timeout_s))
        for seg_id in segment_ids:
            with self._lock:
                ev = self._events.get(seg_id)
            if ev is None:
                continue
            rem = None if deadline is None else max(0.0, deadline - time.monotonic())
            if not ev.wait(timeout=rem):
                return False
        return True

    def metrics_snapshot(self) -> dict[str, Any]:
        """Return thread-safe observable queue & backpressure metrics."""
        with self._lock:
            depth = min(self.queue_max, max(self._queue.qsize(), self._queued_unpopped))
            return {
                "decode_mode": self.decode_mode,
                "decode_mode_requested": self.decode_mode_requested,
                "decode_fallback_reason": self.fallback_reason,
                "decode_queue_max": self.queue_max,
                "decode_queue_depth": depth,
                "decode_queue_high_water": self.queue_high_water,
                "decode_segments_queued": self.segments_queued,
                "decode_segments_completed": self.segments_completed,
                "decode_segments_failed": self.segments_failed,
                "decode_backpressure_waits": self.backpressure_waits,
                "decode_backpressure_deferred": self.backpressure_deferred,
                "decode_in_flight": 1 if self._in_flight else 0,
                "decode_worker_pids": sorted(self.worker_pids),
            }

    def drain_and_close(self, *, interrupted: bool = False) -> list[str]:
        """Drain queued tasks cleanly (or cancel unstarted tasks on SIGINT) and shut down workers."""
        if self._closed:
            return []
        self._closed = True
        cancelled_ids: list[str] = []

        if self._consumer_thread is not None:
            if interrupted:
                self._stop_event.set()
                while True:
                    try:
                        pending = self._queue.get_nowait()
                    except queue.Empty:
                        break
                    if pending is not None:
                        sid = str(pending["segment_id"])
                        cancelled_ids.append(sid)
                        with self._lock:
                            self._queued_unpopped = max(0, self._queued_unpopped - 1)
                            ev = self._events.get(sid)
                        if ev is not None:
                            ev.set()
                    self._queue.task_done()
                self._consumer_thread.join(timeout=10.0)
            else:
                while True:
                    try:
                        self._queue.put(None, timeout=0.1)
                        break
                    except queue.Full:
                        if not self._consumer_thread.is_alive():
                            break
                self._consumer_thread.join()

        if self._pool is not None:
            try:
                self._pool.shutdown(wait=not interrupted, cancel_futures=interrupted)
            except TypeError:
                self._pool.shutdown(wait=not interrupted)
            self._pool = None
        return cancelled_ids


# =====================================================================
# End-to-end 7-step orchestrator (decoupled, segmented, budget-bounded)
# =====================================================================


def _make_bundle_dir(cfg: ObservatoryConfig, band_name: str, started_utc: dt.datetime) -> Path:
    base = Path(cfg.out_dir) if cfg.out_dir is not None else (ROOT / "private" / "observatory")
    if cfg.exact_out_dir:
        base.mkdir(parents=True, exist_ok=True)
        return base
    ts = started_utc.strftime("%Y%m%d_%H%M%SZ")
    suffix = f"_{cfg.run_label.strip()}" if cfg.run_label.strip() else ""
    safe_suffix = "".join(ch if (ch.isalnum() or ch in ("-", "_")) else "_" for ch in suffix)
    bundle = base / f"obs_{ts}_{cfg.source}_{band_name}{safe_suffix}"
    bundle.mkdir(parents=True, exist_ok=True)
    return bundle


def _sleep_interruptible(seconds: float) -> None:
    """Sleep for ``seconds`` in short increments so ``KeyboardInterrupt`` fires promptly."""
    if seconds <= 0.0:
        return
    deadline = time.monotonic() + float(seconds)
    while True:
        rem = deadline - time.monotonic()
        if rem <= 0.0:
            break
        time.sleep(min(0.1, rem))


def run_observatory_pipeline(
    cfg: ObservatoryConfig,
    *,
    live_ser: Any = None,
    checkpoint_callback: Callable[[dict[str, Any]], None] | None = None,
    decode_worker_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute the Automated Radio Observatory pipeline with decoupled decode & crash-safe segments."""
    band_plan = validate_config(cfg)
    started_dt = dt.datetime.now(dt.timezone.utc)
    started_utc = started_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    run_mono_start = time.monotonic()
    bundle_dir = _make_bundle_dir(cfg, band_plan["band"], started_dt)
    run_id = bundle_dir.name
    experiment_meta = build_experiment_metadata(cfg)

    eff_decode_mode = resolve_effective_decode_mode(cfg)
    eff_legacy_captures = (
        bool(cfg.write_legacy_captures)
        if cfg.write_legacy_captures is not None
        else (
            cfg.cycles == 1
            and cfg.duration_s is None
            and cfg.max_disk_mb is None
            and eff_decode_mode != "capture_only"
            and not cfg.gain_list
        )
    )

    backend: ObservatorySource
    if cfg.source == "mock":
        backend = MockObservatoryBackend(cfg, band_plan)
    elif cfg.source == "replay":
        backend = ReplayObservatoryBackend(cfg)
    else:
        backend = LiveObservatoryBackend(cfg, ser=live_ser)

    failures: list[dict[str, Any]] = []
    if isinstance(backend, ReplayObservatoryBackend) and backend.load_failures:
        failures.extend(backend.load_failures)

    initial_device: dict[str, Any] = {}
    capability_check: dict[str, Any] = {}
    final_device: dict[str, Any] = {}
    sweep_points: list[dict[str, Any]] = []
    candidate_selection: dict[str, Any] = {
        "noise_floor_db": 0.0,
        "selected": [],
        "rejected_rank_limit": [],
        "filtered_spurs": [],
        "all_detections_count": 0,
    }
    cycle_records: list[dict[str, Any]] = []
    cycles_completed = 0
    current_cycle = 0
    checkpoint_seq = 0
    segment_counter = 0
    budget_stop_reason: str | None = None
    interrupted = False

    # Crash-safe segment ledger & candidate run registry (synchronized between producer & consumer).
    state_lock = threading.RLock()
    segments_order: list[str] = []
    segments_by_id: dict[str, dict[str, Any]] = {}
    segment_raw_refs: dict[str, list[dict[str, Any]]] = {}
    candidate_runs: list[dict[str, Any]] = []

    panorama: dict[str, Any] = {
        "schema": "fg-sdr-panorama-v1",
        "center_freqs_hz": [],
        "usable_bw_fraction": cfg.usable_bw_fraction,
        "bin_hz": (cfg.rate_msps * 1e6) / cfg.fft_size,
        "start_freq_hz": 0.0,
        "stop_freq_hz": 0.0,
        "span_hz": 0.0,
        "freqs_hz": [],
        "psd_linear": [],
        "psd_db": [],
        "coverage_counts": [],
        "gaps_hz": [],
    }

    artifacts = {
        "run_config": "run_config.json",
        "device_state": "device_state.json",
        "failures": "failures.json",
        "live_status": "live_status.json",
        "segments_index": "segments_index.json",
        "summary_json": "observatory_summary.json",
        "report_md": "observatory_report.md",
        "spectrum_sweep_csv": "spectrum_sweep.csv",
        "waterfall_timeline_csv": "waterfall_timeline.csv",
        "decode_summary_csv": "decode_summary.csv",
    }

    def _elapsed_s() -> float:
        return round(max(0.0, time.monotonic() - run_mono_start), 4)

    def _build_segments_index_doc_locked() -> dict[str, Any]:
        entries = [dict(segments_by_id[sid]) for sid in segments_order]
        seg_decoded = sum(1 for e in entries if e.get("decode_status") == "completed")
        seg_pending = sum(1 for e in entries if e.get("decode_status") == "pending")
        seg_deferred = sum(1 for e in entries if e.get("decode_status") in ("deferred", "interrupted_pending"))
        total_bursts = sum(int(e.get("bursts_count", 0)) for e in entries)
        disk_bytes = _compute_dir_bytes(bundle_dir)
        disk_mb = round(disk_bytes / (1024.0 * 1024.0), 4)
        now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {
            "schema_version": SEGMENTS_INDEX_SCHEMA,
            "observatory_schema": SCHEMA_VERSION,
            "run_id": run_id,
            "source": cfg.source,
            "band": band_plan["band"],
            "band_label": band_plan["label"],
            "decode_mode": decoder.decode_mode,
            "phase_mode": cfg.phase_mode,
            "jitter_min_ms": float(cfg.jitter_min_ms) if cfg.phase_mode == s3cap.PHASE_MODE_JITTER else 0.0,
            "jitter_max_ms": float(cfg.jitter_max_ms) if cfg.phase_mode == s3cap.PHASE_MODE_JITTER else 0.0,
            "segment_bursts": int(cfg.segment_bursts),
            "started_at_utc": started_utc,
            "updated_at_utc": now_utc,
            "elapsed_s": _elapsed_s(),
            "duration_s": cfg.duration_s,
            "disk_used_bytes": disk_bytes,
            "disk_used_mb": disk_mb,
            "max_disk_mb": cfg.max_disk_mb,
            "budget_stop_reason": budget_stop_reason,
            "segments_count": len(entries),
            "segments_decoded": seg_decoded,
            "segments_pending": seg_pending,
            "segments_deferred": seg_deferred,
            "total_bursts": total_bursts,
            "experiment_metadata": experiment_meta,
            "segments": entries,
        }

    def _persist_segments_index_locked() -> dict[str, Any]:
        doc = _build_segments_index_doc_locked()
        _atomic_write_json(bundle_dir / "segments_index.json", doc)
        return doc

    def _on_segment_decoded(seg_id: str, res: dict[str, Any] | None, err_msg: str | None) -> None:
        with state_lock:
            entry = segments_by_id.get(seg_id)
            if entry is not None:
                if err_msg is None and res is not None:
                    entry["decode_status"] = "completed"
                    entry["decoded_at_utc"] = res.get("decoded_at_utc")
                    entry["decode_elapsed_s"] = res.get("decode_elapsed_s")
                    entry["worker_pid"] = res.get("worker_pid")
                    entry["lte_pci_detected"] = int(res.get("lte_pci_detected", 0))
                    entry["lte_mib_decoded"] = int(res.get("lte_mib_decoded", 0))
                    entry["nr_pci_detected"] = int(res.get("nr_pci_detected", 0))
                    entry["nr_mib_decoded"] = int(res.get("nr_mib_decoded", 0))
                else:
                    entry["decode_status"] = "failed"
                    entry["decode_error"] = err_msg or "decode_failed"
                seg_meta_p = bundle_dir / entry["meta_file"]
                _atomic_write_json(seg_meta_p, entry)
                entry["bytes_on_disk"] = _compute_dir_bytes(bundle_dir / entry["segment_dir"])
                _persist_segments_index_locked()

    decoder = DecoupledSegmentDecoder(
        decode_mode=eff_decode_mode,
        queue_max=cfg.decode_queue_max,
        backpressure_wait_s=cfg.decode_backpressure_wait_s,
        on_segment_decoded=_on_segment_decoded,
        worker_fn=decode_worker_fn,
    )

    def _check_budgets(next_est_bytes: int = 0) -> str | None:
        nonlocal budget_stop_reason
        if budget_stop_reason is not None:
            return budget_stop_reason
        if cfg.duration_s is not None and (time.monotonic() - run_mono_start) >= float(cfg.duration_s):
            budget_stop_reason = "duration_budget_reached"
            return budget_stop_reason
        if cfg.max_disk_mb is not None:
            limit_bytes = int(float(cfg.max_disk_mb) * 1024.0 * 1024.0)
            cur_bytes = _compute_dir_bytes(bundle_dir)
            if cur_bytes >= limit_bytes or (len(segments_order) > 0 and (cur_bytes + next_est_bytes) > limit_bytes):
                budget_stop_reason = "disk_budget_reached"
                return budget_stop_reason
        return None

    def _collect_segment_bursts(seg_id: str) -> list[dict[str, Any]]:
        with decoder._lock:
            dec_res = decoder.results_by_segment.get(seg_id)
        if dec_res is not None and isinstance(dec_res.get("bursts"), list):
            return list(dec_res["bursts"])
        with state_lock:
            entry = dict(segments_by_id.get(seg_id) or {})
            raw_refs = list(segment_raw_refs.get(seg_id) or [])
        status_tag = str(entry.get("decode_status") or "pending")
        if status_tag == "deferred":
            status_tag = "deferred_decode"
        return [
            _build_lightweight_burst_record(
                r,
                candidate_rank=int(entry.get("candidate_rank", 0)),
                cycle_index=int(entry.get("cycle_index", 1)),
                status_tag=status_tag,
                segment_id=seg_id,
                segment_index=int(entry.get("segment_index", 0)),
            )
            for r in raw_refs
        ]

    def _assemble_captures() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        all_bursts: list[dict[str, Any]] = []
        cand_sums: list[dict[str, Any]] = []
        for cr in candidate_runs:
            seg_ids: list[str] = list(cr["segment_ids"])
            cand_bursts: list[dict[str, Any]] = []
            for sid in seg_ids:
                cand_bursts.extend(_collect_segment_bursts(sid))
            all_bursts.extend(cand_bursts)
            if cr.get("completed", False) or cand_bursts:
                cand_obj = dict(cr["candidate"])
                cand_obj["tune_freq_mhz"] = int(cr["freq_mhz"])
                cand_sum = aggregate_candidate_statistics(
                    cand_obj,
                    cand_bursts,
                    bursts_requested=int(cr["bursts_requested"]),
                    burst_failures=int(cr["burst_failures"]),
                    cfg=cfg,
                    escalation=cr.get("escalation"),
                    cycle_index=int(cr["cycle_index"]),
                )
                cand_sum["nominal_freq_mhz"] = int(cr["nominal_freq_mhz"])
                cand_sum["gain"] = cr["gain"]
                cand_sum["segment_ids"] = seg_ids
                cand_sums.append(cand_sum)
        return all_bursts, cand_sums

    def _compute_totals(burst_list: Sequence[dict[str, Any]], cand_sums: Sequence[dict[str, Any]]) -> dict[str, Any]:
        total_cap_us = sum(int(b["capture_us"]) for b in burst_list)
        total_gap_us = sum(int(b["gap_us"]) for b in burst_list)
        eta_overall = compute_eta_capture(total_cap_us, total_gap_us)
        lte_pci_cnt = sum(1 for b in burst_list if b["lte"]["detected"])
        lte_mib_cnt = sum(1 for b in burst_list if b["lte"]["mib_decoded"])
        nr_pci_cnt = sum(1 for b in burst_list if b["nr"]["detected"])
        nr_mib_cnt = sum(1 for b in burst_list if b["nr"]["mib_decoded"])
        no_dec_cnt = sum(1 for b in burst_list if b["verdict"] == "no_decode")
        total_notches = sum(int(b.get("notches_applied", 0)) for b in burst_list)
        max_supp = max((float(b.get("spur_suppression_db", 0.0)) for b in burst_list), default=0.0)
        esc_cnt = sum(1 for c in cand_sums if c.get("escalation_triggered"))
        return {
            "bursts_captured": len(burst_list),
            "failures_count": len(failures),
            "total_capture_us": total_cap_us,
            "total_gap_us": total_gap_us,
            "eta_capture_overall": eta_overall,
            "lte_pci_detected": lte_pci_cnt,
            "lte_mib_decoded": lte_mib_cnt,
            "nr_pci_detected": nr_pci_cnt,
            "nr_mib_decoded": nr_mib_cnt,
            "no_decode_bursts": no_dec_cnt,
            "total_notches_applied": total_notches,
            "max_spur_suppression_db": round(max_supp, 2),
            "candidates_escalated": esc_cnt,
            "cycles_completed": cycles_completed,
            "segments_count": len(segments_order),
        }

    def _build_summary_doc(
        *,
        finished_utc_val: str | None,
        active_dev: dict[str, Any],
        burst_list: Sequence[dict[str, Any]] | None = None,
        cand_sums: Sequence[dict[str, Any]] | None = None,
        seg_index_doc: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if burst_list is None or cand_sums is None:
            burst_list, cand_sums = _assemble_captures()
        if seg_index_doc is None:
            with state_lock:
                seg_index_doc = _build_segments_index_doc_locked()
        dp_metrics = decoder.metrics_snapshot()
        phase_diag = s3cap.compute_phase_coverage_diagnostics(
            burst_list,
            phase_mode=cfg.phase_mode,
            jitter_min_ms=cfg.jitter_min_ms if cfg.phase_mode == s3cap.PHASE_MODE_JITTER else 0.0,
            jitter_max_ms=cfg.jitter_max_ms if cfg.phase_mode == s3cap.PHASE_MODE_JITTER else 0.0,
        )
        pano_compact = {
            "start_freq_mhz": round(float(panorama["start_freq_hz"]) / 1e6, 4),
            "stop_freq_mhz": round(float(panorama["stop_freq_hz"]) / 1e6, 4),
            "span_mhz": round(float(panorama["span_hz"]) / 1e6, 4),
            "bin_hz": float(panorama["bin_hz"]),
            "bin_count": len(panorama["freqs_hz"]),
            "gaps_mhz": [
                [round(a / 1e6, 4), round(b / 1e6, 4)] for a, b in panorama.get("gaps_hz", [])
            ],
        }
        gain_sweep_summary: list[dict[str, Any]] = []
        if cfg.gain_list:
            by_gain: dict[str, list[dict[str, Any]]] = {}
            for b in burst_list:
                g_key = "auto" if str(b.get("gain_mode")) == "auto" else str(b.get("gain_code"))
                by_gain.setdefault(g_key, []).append(b)
            for g_item in cfg.gain_list:
                g_key = str(g_item).strip().lower()
                g_bursts = by_gain.get(g_key, [])
                snrs = [float(b["spectrum"]["snr_db"]) for b in g_bursts if b["spectrum"]["segments"] > 0]
                clips = [float(b["noise_spur_clipping"]["clipping_pct"]) for b in g_bursts]
                gain_sweep_summary.append(
                    {
                        "gain": g_item,
                        "bursts_captured": len(g_bursts),
                        "mean_snr_db": round(statistics.fmean(snrs), 3) if snrs else None,
                        "max_clipping_pct": round(max(clips), 5) if clips else 0.0,
                        "lte_mib_decoded": sum(1 for b in g_bursts if b["lte"]["mib_decoded"]),
                        "nr_mib_decoded": sum(1 for b in g_bursts if b["nr"]["mib_decoded"]),
                    }
                )

        exp_doc = dict(experiment_meta)
        if gain_sweep_summary:
            exp_doc["gain_sweep"] = gain_sweep_summary

        return {
            "schema_version": SCHEMA_VERSION,
            "run_id": run_id,
            "source": cfg.source,
            "started_at_utc": started_utc,
            "finished_at_utc": finished_utc_val,
            "interrupted": interrupted,
            "cycles_target": int(cfg.cycles),
            "cycles_completed": int(cycles_completed),
            "interval_s": float(cfg.interval_s),
            "cycles": list(cycle_records),
            "decode_mode": dp_metrics["decode_mode"],
            "decode_queue_max": dp_metrics["decode_queue_max"],
            "decode_queue_depth": dp_metrics["decode_queue_depth"],
            "decode_queue_high_water": dp_metrics["decode_queue_high_water"],
            "decode_segments_queued": dp_metrics["decode_segments_queued"],
            "decode_segments_completed": dp_metrics["decode_segments_completed"],
            "decode_backpressure_waits": dp_metrics["decode_backpressure_waits"],
            "decode_backpressure_deferred": dp_metrics["decode_backpressure_deferred"],
            "decode_pipeline": dp_metrics,
            "phase_mode": cfg.phase_mode,
            "phase_diagnostics": phase_diag,
            "segmentation": {
                "segments_index_file": "segments_index.json",
                "segment_bursts": int(cfg.segment_bursts),
                "segments_count": seg_index_doc["segments_count"],
                "segments_decoded": seg_index_doc["segments_decoded"],
                "segments_pending": seg_index_doc["segments_pending"],
                "segments_deferred": seg_index_doc["segments_deferred"],
                "elapsed_s": seg_index_doc["elapsed_s"],
                "duration_s": cfg.duration_s,
                "disk_used_bytes": seg_index_doc["disk_used_bytes"],
                "disk_used_mb": seg_index_doc["disk_used_mb"],
                "max_disk_mb": cfg.max_disk_mb,
                "budget_stop_reason": budget_stop_reason,
            },
            "experiment_metadata": exp_doc,
            "band_plan": band_plan,
            "capability_check": capability_check,
            "initial_device_state": initial_device,
            "final_device_state": active_dev,
            "sweep": {
                "points_requested": len(band_plan.get("sweep_centers_mhz", [])),
                "points_captured": len(sweep_points),
                "points": sweep_points,
                "panorama": pano_compact,
            },
            "candidate_selection": candidate_selection,
            "captures": {
                "candidates": list(cand_sums),
                "bursts": list(burst_list),
            },
            "totals": _compute_totals(burst_list, cand_sums),
            "failures": failures,
            "artifacts": artifacts,
        }

    def _write_live_checkpoint(
        *,
        status: str,
        phase: str,
        last_event: str,
        current_candidate_freq_mhz: int | None = None,
        write_summary: bool = True,
        finished_utc_val: str | None = None,
        active_dev: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        nonlocal checkpoint_seq
        with state_lock:
            checkpoint_seq += 1
            now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            dev_ref = active_dev if active_dev is not None else (final_device or initial_device)
            burst_list, cand_sums = _assemble_captures()
            totals_now = _compute_totals(burst_list, cand_sums)
            dp_metrics = decoder.metrics_snapshot()
            seg_doc = _build_segments_index_doc_locked()

            live_doc: dict[str, Any] = {
                "schema_version": LIVE_STATUS_SCHEMA_VERSION,
                "observatory_schema": SCHEMA_VERSION,
                "run_id": run_id,
                "bundle_name": bundle_dir.name,
                "source": cfg.source,
                "band": band_plan["band"],
                "band_label": band_plan["label"],
                "status": status,
                "phase": phase,
                "last_event": last_event,
                "started_at_utc": started_utc,
                "updated_at_utc": now_utc,
                "finished_at_utc": finished_utc_val,
                "interrupted": interrupted,
                "cycle_current": current_cycle,
                "cycles_target": int(cfg.cycles),
                "cycles_completed": int(cycles_completed),
                "continuous": cfg.cycles == 0,
                "interval_s": float(cfg.interval_s),
                "checkpoint_seq": checkpoint_seq,
                "current_candidate_freq_mhz": current_candidate_freq_mhz,
                # Decoupled decode queue & backpressure observables
                "decode_mode": dp_metrics["decode_mode"],
                "decode_queue_max": dp_metrics["decode_queue_max"],
                "decode_queue_depth": dp_metrics["decode_queue_depth"],
                "decode_queue_high_water": dp_metrics["decode_queue_high_water"],
                "decode_segments_queued": dp_metrics["decode_segments_queued"],
                "decode_segments_completed": dp_metrics["decode_segments_completed"],
                "decode_backpressure_waits": dp_metrics["decode_backpressure_waits"],
                "decode_backpressure_deferred": dp_metrics["decode_backpressure_deferred"],
                "decode_pipeline": dp_metrics,
                # Phase jitter & long-run segment/budget observables
                "phase_mode": cfg.phase_mode,
                "jitter_min_ms": float(cfg.jitter_min_ms) if cfg.phase_mode == s3cap.PHASE_MODE_JITTER else 0.0,
                "jitter_max_ms": float(cfg.jitter_max_ms) if cfg.phase_mode == s3cap.PHASE_MODE_JITTER else 0.0,
                "segments_count": seg_doc["segments_count"],
                "segments_decoded": seg_doc["segments_decoded"],
                "segments_pending": seg_doc["segments_pending"],
                "segments_deferred": seg_doc["segments_deferred"],
                "segments_index_file": "segments_index.json",
                "segment_bursts": int(cfg.segment_bursts),
                "elapsed_s": seg_doc["elapsed_s"],
                "duration_s": cfg.duration_s,
                "disk_used_bytes": seg_doc["disk_used_bytes"],
                "disk_used_mb": seg_doc["disk_used_mb"],
                "max_disk_mb": cfg.max_disk_mb,
                "budget_stop_reason": budget_stop_reason,
                "experiment_metadata": experiment_meta,
                "sweep": {
                    "points_requested": len(band_plan.get("sweep_centers_mhz", [])),
                    "points_captured": len(sweep_points),
                    "selected_candidates_mhz": [
                        int(c["tune_freq_mhz"]) for c in candidate_selection.get("selected", [])
                    ],
                    "filtered_spurs_count": len(candidate_selection.get("filtered_spurs", [])),
                },
                "totals": totals_now,
                "device_state": {
                    "rf_owner": dev_ref.get("rf_owner"),
                    "armed": dev_ref.get("armed"),
                    "baud": dev_ref.get("baud"),
                    "heap_int_min": dev_ref.get("heap_int_min"),
                },
                "summary_file": "observatory_summary.json",
            }
            if write_summary:
                summary_snap = _build_summary_doc(
                    finished_utc_val=finished_utc_val,
                    active_dev=dev_ref,
                    burst_list=burst_list,
                    cand_sums=cand_sums,
                    seg_index_doc=seg_doc,
                )
                _atomic_write_json(bundle_dir / "observatory_summary.json", summary_snap)
            _atomic_write_json(bundle_dir / "live_status.json", live_doc)
            if checkpoint_callback is not None:
                checkpoint_callback(dict(live_doc))
            return live_doc

    def _decode_cfg_payload(cycle_prefix: str) -> dict[str, Any]:
        return {
            "fft_size": int(cfg.fft_size),
            "max_cfo_hz": float(cfg.max_cfo_hz),
            "decode_lte": bool(cfg.decode_lte),
            "decode_nr": bool(cfg.decode_nr),
            "decode_mib": bool(cfg.decode_mib),
            "target_motion": str(cfg.target_motion),
            "known_doppler_hz": cfg.known_doppler_hz,
            "carrier_center_offset_hz": float(cfg.carrier_center_offset_hz),
            "carrier_center_uncertainty_hz": float(cfg.carrier_center_uncertainty_hz),
            "doppler_uncertainty_hz": cfg.doppler_uncertainty_hz,
            "mock_use_numpy": cfg.mock_use_numpy,
            "write_npz": bool(cfg.write_npz),
            "write_legacy_captures": bool(eff_legacy_captures),
            "cycle_prefix": cycle_prefix,
            "decode_burn_ms": float(cfg.decode_burn_ms),
        }

    def _persist_and_enqueue_segment(
        bursts: Sequence[dict[str, Any]],
        *,
        cycle_idx: int,
        cycle_prefix: str,
        candidate_rank: int,
        freq_mhz: int,
        nominal_freq_mhz: int,
        burst_index_start: int,
        cur_gain: str | int,
    ) -> str:
        nonlocal segment_counter
        segment_counter += 1
        init_status = "capture_only" if decoder.decode_mode == "capture_only" else "pending"
        seg_entry, light_refs = _persist_segment_raw(
            bursts,
            bundle_dir=bundle_dir,
            segment_index=segment_counter,
            cycle_index=cycle_idx,
            candidate_rank=candidate_rank,
            freq_mhz=freq_mhz,
            nominal_freq_mhz=nominal_freq_mhz,
            burst_index_start=burst_index_start,
            source=cfg.source,
            gain=cur_gain,
            phase_mode=cfg.phase_mode,
            decode_status=init_status,
            experiment_metadata=experiment_meta,
        )
        seg_id = seg_entry["segment_id"]
        with state_lock:
            segments_order.append(seg_id)
            segments_by_id[seg_id] = seg_entry
            segment_raw_refs[seg_id] = light_refs
            _persist_segments_index_locked()

        task = {
            "bundle_dir": str(bundle_dir),
            "segment_id": seg_id,
            "segment_index": int(seg_entry["segment_index"]),
            "iq_meta_path": str(bundle_dir / seg_entry["iq_meta_file"]),
            "decode_result_path": str(bundle_dir / seg_entry["decode_file"]),
            "iq_file_rel": seg_entry["iq_file"],
            "iq_meta_rel": seg_entry["iq_meta_file"],
            "candidate_rank": int(candidate_rank),
            "cycle_index": int(cycle_idx),
            "freq_mhz": int(freq_mhz),
            "burst_index_start": int(burst_index_start),
            "source": cfg.source,
            "decode_mode": decoder.decode_mode,
            "decode_cfg": _decode_cfg_payload(cycle_prefix),
        }
        submit_state = decoder.submit(task)
        if submit_state == "deferred":
            with state_lock:
                segments_by_id[seg_id]["decode_status"] = "deferred"
                _atomic_write_json(bundle_dir / seg_entry["meta_file"], segments_by_id[seg_id])
                _persist_segments_index_locked()
        return seg_id

    try:
        # Step 1: Device & capability check.
        initial_device = backend.probe_device()
        capability_check = check_device_capabilities(initial_device, cfg)
        if not capability_check["passed"]:
            raise ObservatoryError(
                "Step 1 capability check failed: " + "; ".join(capability_check["errors"])
            )

        # Start decoupled decode consumer BEFORE live RF/USB acquisition begins.
        decoder.start()
        with state_lock:
            _persist_segments_index_locked()

        _write_live_checkpoint(
            status="running",
            phase="initializing",
            last_event="capability_check_passed",
            write_summary=True,
            active_dev=initial_device,
        )

        # Resolve sweep centers once before entering cycle loop.
        if isinstance(backend, ReplayObservatoryBackend):
            sweep_centers = backend.available_sweep_freqs()
            if band_plan["start_mhz"] is not None and band_plan["stop_mhz"] is not None:
                lo_f, hi_f = int(band_plan["start_mhz"]), int(band_plan["stop_mhz"])
                filtered = [f for f in sweep_centers if lo_f <= f <= hi_f]
                if filtered:
                    sweep_centers = filtered
            band_plan = dict(band_plan)
            band_plan["sweep_centers_mhz"] = sweep_centers
        else:
            sweep_centers = list(band_plan["sweep_centers_mhz"])

        effective_gains: list[str | int] = list(cfg.gain_list) if cfg.gain_list else [cfg.gain]
        shift_mhz_int = int(round(cfg.center_shift_mhz)) if abs(float(cfg.center_shift_mhz)) >= 0.5 else 0
        producer_unpack = eff_decode_mode == "inline"

        # Multi-cycle observation loop (cycles=1 runs once; cycles=0 runs until budget/KeyboardInterrupt).
        while cfg.cycles == 0 or current_cycle < cfg.cycles:
            if _check_budgets() is not None:
                break
            current_cycle += 1
            cyc_started_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            cyc_seg_start_idx = len(segments_order)
            cyc_fails_start = len(failures)
            cycle_prefix = "" if current_cycle == 1 else f"c{current_cycle:03d}_"

            # Step 2: Wideband band spectrum sweep.
            cycle_sweep_points: list[dict[str, Any]] = []
            cycle_sweep_captures_for_pano: list[dict[str, Any]] = []
            for sw_idx, f_mhz in enumerate(sweep_centers):
                if _check_budgets(cfg.sweep_samples * 2 + 2048) is not None:
                    break
                ok_sw, sw_fails = backend.capture_batch(
                    freq_mhz=f_mhz,
                    samples=cfg.sweep_samples,
                    rate_msps=cfg.rate_msps,
                    gain=cfg.gain,
                    bursts=1,
                    stage="sweep",
                    unpack_complex=True,
                )
                failures.extend(sw_fails)
                if not ok_sw:
                    continue

                first_b = ok_sw[0]
                if "complex_samples" not in first_b:
                    first_b["complex_samples"] = sdr.iq8_unpack(bytes(first_b["iq8_bytes"]), negate_q=True)
                fs_hz = float(first_b["rate_msps"]) * 1e6
                fc_hz = float(f_mhz) * 1e6
                per_burst_psds: list[list[float]] = []
                freqs_axis: list[float] = []
                for sb in ok_sw:
                    sb_samples = sb.get("complex_samples")
                    if sb_samples is None:
                        sb_samples = sdr.iq8_unpack(bytes(sb["iq8_bytes"]), negate_q=True)
                    eff_fft = min(cfg.fft_size, 1 << (max(64, len(sb_samples)).bit_length() - 1))
                    sp = sdr.compute_spectrum(
                        sb_samples,
                        fs_hz,
                        fft_size=eff_fft,
                        window="hann",
                        center_freq_hz=fc_hz,
                        remove_dc=True,
                        use_numpy=cfg.mock_use_numpy,
                    )
                    freqs_axis = sp["freqs_hz"]
                    per_burst_psds.append(sp["psd_linear"])

                avg_psd_lin = [
                    sum(row[k] for row in per_burst_psds) / len(per_burst_psds)
                    for k in range(len(freqs_axis))
                ]
                avg_psd_db = [10.0 * math.log10(max(v, 1e-18)) for v in avg_psd_lin]
                peak_bin = max(range(len(avg_psd_lin)), key=lambda k: avg_psd_lin[k])
                floor_db = float(statistics.median(avg_psd_db))
                nsc = sdr.analyze_noise_spur_clipping(
                    first_b["complex_samples"],
                    fs_hz,
                    full_scale=127.0,
                    fft_size=min(cfg.fft_size, 1 << (max(64, len(first_b["complex_samples"])).bit_length() - 1)),
                    center_freq_hz=fc_hz,
                    use_numpy=cfg.mock_use_numpy,
                )

                iq_rel, meta_rel = _persist_single_burst(
                    first_b,
                    bundle_dir=bundle_dir,
                    subdir="sweep",
                    stem=f"{cycle_prefix}sweep_{sw_idx:03d}_{f_mhz}mhz_seq{int(first_b['seq']):04d}",
                    source=cfg.source,
                    write_npz=cfg.write_npz,
                )
                cycle_sweep_captures_for_pano.append(
                    {
                        "center_freq_hz": fc_hz,
                        "sample_rate_hz": fs_hz,
                        "freqs_hz": freqs_axis,
                        "psd_linear": avg_psd_lin,
                    }
                )
                cycle_sweep_points.append(
                    {
                        "cycle_index": current_cycle,
                        "sweep_index": sw_idx,
                        "freq_mhz": int(f_mhz),
                        "rate_msps": int(first_b["rate_msps"]),
                        "samples": int(first_b["samples"]),
                        "seq": int(first_b["seq"]),
                        "ts_us": int(first_b["ts_us"]),
                        "capture_us": int(first_b["capture_us"]),
                        "gap_us": int(first_b["gap_us"]),
                        "eta_capture": float(first_b["eta_capture"]),
                        "crc32": str(first_b["crc32"]),
                        "pll_in_window": bool(first_b["pll_in_window"]),
                        "peak_freq_hz": round(freqs_axis[peak_bin], 1),
                        "peak_db": round(avg_psd_db[peak_bin], 3),
                        "noise_floor_db": round(floor_db, 3),
                        "snr_db": round(avg_psd_db[peak_bin] - floor_db, 3),
                        "dc_offset_mag": round(nsc["dc_offset_mag"], 4),
                        "clipping_pct": round(nsc["clipping_pct"], 5),
                        "iq_file": iq_rel,
                        "meta_file": meta_rel,
                    }
                )

            sweep_points = cycle_sweep_points
            if cycle_sweep_captures_for_pano:
                local_floors = [
                    max(float(statistics.median(c["psd_linear"])), 1e-18)
                    for c in cycle_sweep_captures_for_pano
                ]
                ref_floor = float(statistics.median(local_floors))
                leveled_captures = []
                for cap_item, loc_floor in zip(cycle_sweep_captures_for_pano, local_floors):
                    gain_norm = ref_floor / loc_floor
                    leveled_captures.append(
                        {
                            "center_freq_hz": cap_item["center_freq_hz"],
                            "sample_rate_hz": cap_item["sample_rate_hz"],
                            "freqs_hz": cap_item["freqs_hz"],
                            "psd_linear": [v * gain_norm for v in cap_item["psd_linear"]],
                        }
                    )
                panorama = sdr.stitch_panorama(
                    leveled_captures,
                    usable_bw_fraction=cfg.usable_bw_fraction,
                    fft_size=cfg.fft_size,
                    use_numpy=cfg.mock_use_numpy,
                )
            else:
                panorama = {
                    "schema": "fg-sdr-panorama-v1",
                    "center_freqs_hz": [],
                    "usable_bw_fraction": cfg.usable_bw_fraction,
                    "bin_hz": (cfg.rate_msps * 1e6) / cfg.fft_size,
                    "start_freq_hz": 0.0,
                    "stop_freq_hz": 0.0,
                    "span_hz": 0.0,
                    "freqs_hz": [],
                    "psd_linear": [],
                    "psd_db": [],
                    "coverage_counts": [],
                    "gaps_hz": [],
                }

            # Step 3: Candidate carrier selection & spur filtering.
            replay_avail = (
                backend.available_capture_freqs()
                if isinstance(backend, ReplayObservatoryBackend)
                else None
            )
            candidate_selection = select_candidates_from_sweep(
                panorama,
                sweep_points,
                cfg,
                replay_capture_freqs=replay_avail,
            )

            # Atomic live checkpoint immediately after sweep + candidate selection.
            _write_spectrum_sweep_csv(bundle_dir / "spectrum_sweep.csv", panorama, sweep_points)
            _write_live_checkpoint(
                status="running",
                phase="sweep_complete",
                last_event=f"cycle_{current_cycle}_sweep_complete",
                write_summary=True,
                active_dev=initial_device,
            )

            # Step 4 & Step 5: Segmented acquisition producer -> bounded queue -> decoupled decode consumer.
            is_replay = isinstance(backend, ReplayObservatoryBackend)
            for cand in candidate_selection["selected"]:
                if _check_budgets() is not None:
                    break
                nominal_f_mhz = int(cand["tune_freq_mhz"])
                f_mhz = max(FREQ_MIN_MHZ, min(FREQ_MAX_MHZ, nominal_f_mhz + shift_mhz_int))
                rank = int(cand["rank"])

                for cur_gain in effective_gains:
                    if _check_budgets() is not None:
                        break
                    cand_run: dict[str, Any] = {
                        "cycle_index": current_cycle,
                        "candidate": dict(cand),
                        "nominal_freq_mhz": nominal_f_mhz,
                        "freq_mhz": f_mhz,
                        "gain": cur_gain,
                        "segment_ids": [],
                        "bursts_requested": 0,
                        "burst_failures": 0,
                        "escalation": None,
                        "completed": False,
                    }
                    candidate_runs.append(cand_run)

                    init_seg_ids: list[str] = []
                    init_bursts_ok = 0
                    init_fails_cnt = 0

                    if is_replay:
                        ok_all, rep_fails = backend.capture_batch(
                            freq_mhz=nominal_f_mhz,
                            samples=cfg.capture_samples,
                            rate_msps=cfg.rate_msps,
                            gain=cur_gain,
                            bursts=cfg.bursts_per_candidate,
                            stage="capture",
                            burst_index_offset=0,
                            unpack_complex=producer_unpack,
                        )
                        failures.extend(rep_fails)
                        init_fails_cnt += len(rep_fails)
                        cand_run["bursts_requested"] += len(ok_all) + len(rep_fails)
                        cand_run["burst_failures"] += len(rep_fails)
                        seg_step = max(1, int(cfg.segment_bursts))
                        for offset in range(0, len(ok_all), seg_step):
                            chunk_b = ok_all[offset : offset + seg_step]
                            est_bytes = sum(int(x["bytes"]) for x in chunk_b) + 4096
                            if _check_budgets(est_bytes) is not None:
                                break
                            sid = _persist_and_enqueue_segment(
                                chunk_b,
                                cycle_idx=current_cycle,
                                cycle_prefix=cycle_prefix,
                                candidate_rank=rank,
                                freq_mhz=int(chunk_b[0]["freq_mhz"]),
                                nominal_freq_mhz=nominal_f_mhz,
                                burst_index_start=offset,
                                cur_gain=cur_gain,
                            )
                            init_seg_ids.append(sid)
                            cand_run["segment_ids"].append(sid)
                            init_bursts_ok += len(chunk_b)
                            _write_live_checkpoint(
                                status="running",
                                phase="segment_captured",
                                last_event=f"segment_{sid}_{f_mhz}mhz_queued",
                                current_candidate_freq_mhz=f_mhz,
                                write_summary=False,
                                active_dev=initial_device,
                            )
                    else:
                        rem_init = int(cfg.bursts_per_candidate)
                        b_offset = 0
                        while rem_init > 0:
                            chunk_n = min(rem_init, int(cfg.segment_bursts))
                            est_bytes = chunk_n * int(cfg.capture_samples) * 2 + 4096
                            if _check_budgets(est_bytes) is not None:
                                break
                            ok_chunk, chunk_fails = backend.capture_batch(
                                freq_mhz=f_mhz,
                                samples=cfg.capture_samples,
                                rate_msps=cfg.rate_msps,
                                gain=cur_gain,
                                bursts=chunk_n,
                                stage="capture",
                                burst_index_offset=b_offset,
                                unpack_complex=producer_unpack,
                            )
                            failures.extend(chunk_fails)
                            cand_run["bursts_requested"] += chunk_n
                            cand_run["burst_failures"] += len(chunk_fails)
                            init_fails_cnt += len(chunk_fails)
                            if ok_chunk:
                                sid = _persist_and_enqueue_segment(
                                    ok_chunk,
                                    cycle_idx=current_cycle,
                                    cycle_prefix=cycle_prefix,
                                    candidate_rank=rank,
                                    freq_mhz=f_mhz,
                                    nominal_freq_mhz=nominal_f_mhz,
                                    burst_index_start=b_offset,
                                    cur_gain=cur_gain,
                                )
                                init_seg_ids.append(sid)
                                cand_run["segment_ids"].append(sid)
                                init_bursts_ok += len(ok_chunk)
                                b_offset += len(ok_chunk)
                                _write_live_checkpoint(
                                    status="running",
                                    phase="segment_captured",
                                    last_event=f"segment_{sid}_{f_mhz}mhz_queued",
                                    current_candidate_freq_mhz=f_mhz,
                                    write_summary=False,
                                    active_dev=initial_device,
                                )
                            rem_init -= chunk_n

                    # Adaptive burst escalation on candidate signal hit.
                    initial_req = cand_run["bursts_requested"]
                    extra_req = 0
                    extra_bursts_ok = 0

                    if is_replay:
                        esc_triggered = False
                        esc_reason = "replay_source_fixed_archive"
                    elif budget_stop_reason is not None:
                        esc_triggered = False
                        esc_reason = f"stopped:{budget_stop_reason}"
                    elif eff_decode_mode == "capture_only":
                        esc_triggered = False
                        esc_reason = "capture_only_mode"
                    elif cfg.escalate_on == "none":
                        esc_triggered = False
                        esc_reason = "escalation_disabled"
                    elif cfg.escalate_bursts <= cfg.bursts_per_candidate:
                        esc_triggered = False
                        esc_reason = "target_bursts_already_met"
                    else:
                        # Await ONLY this candidate's initial segment(s) while S3 is IDLE between commands.
                        decoder.wait_for_segments(init_seg_ids)
                        initial_analyses: list[dict[str, Any]] = []
                        for sid in init_seg_ids:
                            initial_analyses.extend(_collect_segment_bursts(sid))
                        esc_triggered, esc_reason = _evaluate_escalation(
                            initial_analyses, cand, cfg
                        )
                        if esc_triggered:
                            rem_extra = cfg.escalate_bursts - cfg.bursts_per_candidate
                            b_offset = init_bursts_ok
                            while rem_extra > 0:
                                chunk_n = min(rem_extra, int(cfg.segment_bursts))
                                est_bytes = chunk_n * int(cfg.capture_samples) * 2 + 4096
                                if _check_budgets(est_bytes) is not None:
                                    break
                                ok_extra, extra_fails = backend.capture_batch(
                                    freq_mhz=f_mhz,
                                    samples=cfg.capture_samples,
                                    rate_msps=cfg.rate_msps,
                                    gain=cur_gain,
                                    bursts=chunk_n,
                                    stage="capture",
                                    burst_index_offset=b_offset,
                                    unpack_complex=producer_unpack,
                                )
                                failures.extend(extra_fails)
                                extra_req += chunk_n
                                cand_run["bursts_requested"] += chunk_n
                                cand_run["burst_failures"] += len(extra_fails)
                                if ok_extra:
                                    sid = _persist_and_enqueue_segment(
                                        ok_extra,
                                        cycle_idx=current_cycle,
                                        cycle_prefix=cycle_prefix,
                                        candidate_rank=rank,
                                        freq_mhz=f_mhz,
                                        nominal_freq_mhz=nominal_f_mhz,
                                        burst_index_start=b_offset,
                                        cur_gain=cur_gain,
                                    )
                                    cand_run["segment_ids"].append(sid)
                                    extra_bursts_ok += len(ok_extra)
                                    b_offset += len(ok_extra)
                                    _write_live_checkpoint(
                                        status="running",
                                        phase="segment_captured",
                                        last_event=f"segment_{sid}_{f_mhz}mhz_escalated_queued",
                                        current_candidate_freq_mhz=f_mhz,
                                        write_summary=False,
                                        active_dev=initial_device,
                                    )
                                rem_extra -= chunk_n

                    cand_run["escalation"] = {
                        "policy": cfg.escalate_on,
                        "target_bursts": int(cfg.escalate_bursts),
                        "triggered": esc_triggered,
                        "reason": esc_reason,
                        "initial_bursts_requested": int(initial_req),
                        "initial_bursts_captured": int(init_bursts_ok),
                        "escalated_bursts_requested": int(extra_req),
                        "escalated_bursts_captured": int(extra_bursts_ok),
                        "total_bursts_requested": int(initial_req + extra_req),
                        "total_bursts_captured": int(init_bursts_ok + extra_bursts_ok),
                    }
                    cand_run["completed"] = True

                    # Atomic live checkpoint after every candidate batch.
                    bursts_now, _ = _assemble_captures()
                    _write_waterfall_timeline_csv(bundle_dir / "waterfall_timeline.csv", bursts_now)
                    _write_decode_summary_csv(bundle_dir / "decode_summary.csv", bursts_now)
                    _atomic_write_json(
                        bundle_dir / "failures.json",
                        {
                            "schema_version": SCHEMA_VERSION,
                            "count": len(failures),
                            "failures": failures,
                        },
                    )
                    _write_live_checkpoint(
                        status="running",
                        phase="candidate_capture",
                        last_event=f"cycle_{current_cycle}_candidate_{f_mhz}mhz_complete",
                        current_candidate_freq_mhz=f_mhz,
                        write_summary=True,
                        active_dev=initial_device,
                    )

            cycles_completed += 1
            cyc_seg_ids = segments_order[cyc_seg_start_idx:]
            cyc_bursts: list[dict[str, Any]] = []
            for sid in cyc_seg_ids:
                cyc_bursts.extend(_collect_segment_bursts(sid))
            cyc_finished_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            cycle_records.append(
                {
                    "cycle_index": current_cycle,
                    "started_at_utc": cyc_started_utc,
                    "finished_at_utc": cyc_finished_utc,
                    "sweep_points_captured": len(sweep_points),
                    "selected_candidates_mhz": [
                        int(c["tune_freq_mhz"]) for c in candidate_selection.get("selected", [])
                    ],
                    "segments_captured": len(cyc_seg_ids),
                    "bursts_captured": len(cyc_bursts),
                    "lte_mib_decoded": sum(1 for b in cyc_bursts if b["lte"]["mib_decoded"]),
                    "nr_mib_decoded": sum(1 for b in cyc_bursts if b["nr"]["mib_decoded"]),
                    "failures_count": len(failures) - cyc_fails_start,
                }
            )
            _write_live_checkpoint(
                status="running",
                phase="cycle_complete",
                last_event=f"cycle_{current_cycle}_complete",
                write_summary=True,
                active_dev=initial_device,
            )

            if _check_budgets() is not None:
                break

            more_cycles = (cfg.cycles == 0) or (current_cycle < cfg.cycles)
            if more_cycles and cfg.interval_s > 0.0:
                sleep_s = float(cfg.interval_s)
                if cfg.duration_s is not None:
                    rem_dur = float(cfg.duration_s) - (time.monotonic() - run_mono_start)
                    if rem_dur <= 0.0:
                        budget_stop_reason = "duration_budget_reached"
                        break
                    sleep_s = min(sleep_s, rem_dur)
                _write_live_checkpoint(
                    status="sleeping",
                    phase="interval_wait",
                    last_event=f"waiting_{sleep_s:.2f}s_before_cycle_{current_cycle + 1}",
                    write_summary=False,
                    active_dev=initial_device,
                )
                _sleep_interruptible(sleep_s)

    except KeyboardInterrupt:
        interrupted = True
        failures.append(
            {
                "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "stage": "pipeline",
                "kind": "keyboard_interrupt",
                "freq_mhz": 0,
                "burst_index": None,
                "seq": None,
                "message": "Operator interrupted observatory run; clean IDLE/115200 teardown executed",
                "recovery_action": "finalize_idle_and_persist_partial_bundle",
                "device_state_after_recovery": {},
            }
        )
    finally:
        # Priority 1: Immediately restore S3 radio hardware to IDLE / disarmed / 115200 baud.
        final_device = backend.finalize()
        if interrupted and failures:
            failures[-1]["device_state_after_recovery"] = {
                "rf_owner": final_device.get("rf_owner"),
                "armed": final_device.get("armed"),
                "baud": final_device.get("baud"),
            }
        # Priority 2: Drain queued decodes cleanly (or cancel unstarted tasks on SIGINT) and shut down workers.
        cancelled_ids = decoder.drain_and_close(interrupted=interrupted)
        if cancelled_ids:
            with state_lock:
                for sid in cancelled_ids:
                    if sid in segments_by_id and segments_by_id[sid].get("decode_status") == "pending":
                        segments_by_id[sid]["decode_status"] = "interrupted_pending"
                        _atomic_write_json(bundle_dir / segments_by_id[sid]["meta_file"], segments_by_id[sid])
                _persist_segments_index_locked()

    # Recompute final assembled burst analyses & cycle decode counts after async queue drain.
    captured_burst_analyses, candidate_summaries = _assemble_captures()
    for cr_rec in cycle_records:
        c_idx = int(cr_rec["cycle_index"])
        c_bursts = [b for b in captured_burst_analyses if int(b.get("cycle_index", 1)) == c_idx]
        cr_rec["bursts_captured"] = len(c_bursts)
        cr_rec["lte_mib_decoded"] = sum(1 for b in c_bursts if b["lte"]["mib_decoded"])
        cr_rec["nr_mib_decoded"] = sum(1 for b in c_bursts if b["nr"]["mib_decoded"])

    with state_lock:
        final_seg_index = _persist_segments_index_locked()

    finished_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    summary = _build_summary_doc(
        finished_utc_val=finished_utc,
        active_dev=final_device,
        burst_list=captured_burst_analyses,
        cand_sums=candidate_summaries,
        seg_index_doc=final_seg_index,
    )

    # Step 6 & 7: Atomically persist run config, device state, failures, CSVs, summary, live status, and report.
    run_config_doc = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "started_at_utc": started_utc,
        "finished_at_utc": finished_utc,
        "config": cfg.to_serializable_dict(),
        "band_plan": band_plan,
        "experiment_metadata": experiment_meta,
    }
    _atomic_write_json(bundle_dir / "run_config.json", run_config_doc)
    _atomic_write_json(
        bundle_dir / "device_state.json",
        {
            "schema_version": SCHEMA_VERSION,
            "capability_check": capability_check,
            "initial": initial_device,
            "final": final_device,
        },
    )
    _atomic_write_json(
        bundle_dir / "failures.json",
        {
            "schema_version": SCHEMA_VERSION,
            "count": len(failures),
            "failures": failures,
        },
    )
    _write_spectrum_sweep_csv(bundle_dir / "spectrum_sweep.csv", panorama, sweep_points)
    _write_waterfall_timeline_csv(bundle_dir / "waterfall_timeline.csv", captured_burst_analyses)
    _write_decode_summary_csv(bundle_dir / "decode_summary.csv", captured_burst_analyses)
    _atomic_write_json(bundle_dir / "observatory_summary.json", summary)
    report_md = render_markdown_report(summary)
    _atomic_write_text(bundle_dir / "observatory_report.md", report_md)
    _write_live_checkpoint(
        status="interrupted" if interrupted else "completed",
        phase="interrupted" if interrupted else "completed",
        last_event="run_interrupted" if interrupted else "run_completed",
        write_summary=False,
        finished_utc_val=finished_utc,
        active_dev=final_device,
    )

    # Return summary plus in-memory bundle_dir reference for callers (not persisted into JSON).
    return {
        "bundle_dir": str(bundle_dir),
        "summary": summary,
    }


# =====================================================================
# Sprint 4: A4 LO-Shift External-vs-Spur Classifier & A1-A5 Comparator
# =====================================================================


def _extract_baseband_spectrum(
    capture_input: Any,
    *,
    default_fs_hz: float = 16_000_000.0,
    fft_size: int = 1024,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Normalize diverse capture inputs into a baseband Welch PSD dictionary."""
    # Case 1: Path or string path to capture file or bundle directory.
    if isinstance(capture_input, (str, Path)):
        p = Path(capture_input)
        bursts: list[dict[str, Any]] = []
        if p.is_dir():
            idx_p = p / "segments_index.json"
            if idx_p.is_file():
                idx_doc = json.loads(idx_p.read_text(encoding="utf-8"))
                for seg in idx_doc.get("segments", []):
                    rel = seg.get("iq_meta_file")
                    if rel and (p / rel).is_file():
                        bursts.extend(load_iq8_bursts_isolated(p / rel))
            if not bursts:
                for sub in ("captures", "sweep"):
                    sd = p / sub
                    if sd.is_dir():
                        for jf in sorted(sd.glob("*.json")):
                            if jf.with_suffix(".iq8").is_file():
                                bursts.extend(load_iq8_bursts_isolated(jf))
                        if bursts:
                            break
            if not bursts:
                for jf in sorted(p.glob("*.json")):
                    if jf.with_suffix(".iq8").is_file():
                        bursts.extend(load_iq8_bursts_isolated(jf))
        else:
            bursts = load_iq8_bursts_isolated(p)
        if not bursts:
            raise ValueError(f"no IQ bursts found in capture input: {p}")
        fs_hz = float(bursts[0]["rate_msps"]) * 1e6
        freq_mhz = float(bursts[0].get("freq_mhz", 0.0))
        eff_fft = min(fft_size, 1 << (max(64, min(len(b["complex_samples"]) for b in bursts)).bit_length() - 1))
        psds: list[list[float]] = []
        freqs_bb: list[float] = []
        for b in bursts:
            sp = sdr.compute_spectrum(
                b["complex_samples"],
                fs_hz,
                fft_size=eff_fft,
                window="hann",
                center_freq_hz=0.0,
                remove_dc=True,
                use_numpy=use_numpy,
            )
            freqs_bb = sp["freqs_hz"]
            psds.append(sp["psd_linear"])
        avg_lin = [sum(row[k] for row in psds) / float(len(psds)) for k in range(len(freqs_bb))]
        avg_db = [10.0 * math.log10(max(v, 1e-18)) for v in avg_lin]
        return {
            "freqs_bb_hz": freqs_bb,
            "psd_db": avg_db,
            "psd_linear": avg_lin,
            "sample_rate_hz": fs_hz,
            "fft_size": eff_fft,
            "freq_mhz": freq_mhz,
            "bursts_averaged": len(bursts),
        }

    # Case 2: Precomputed spectrum or burst dict.
    if isinstance(capture_input, dict):
        if "freqs_hz" in capture_input and ("psd_db" in capture_input or "psd_linear" in capture_input):
            freqs_raw = [float(f) for f in capture_input["freqs_hz"]]
            center_hz = float(
                capture_input.get("center_freq_hz")
                or (float(capture_input["freq_mhz"]) * 1e6 if capture_input.get("freq_mhz") else 0.0)
            )
            # If freqs look like RF (> sample_rate_hz), shift to baseband around center_hz.
            fs_hz = float(capture_input.get("sample_rate_hz", default_fs_hz))
            if center_hz > 0.0 and freqs_raw and abs(freqs_raw[len(freqs_raw) // 2] - center_hz) < fs_hz:
                freqs_bb = [f - center_hz for f in freqs_raw]
            else:
                freqs_bb = freqs_raw
            if "psd_db" in capture_input:
                psd_db = [float(v) for v in capture_input["psd_db"]]
                psd_lin = [10.0 ** (v / 10.0) for v in psd_db]
            else:
                psd_lin = [float(v) for v in capture_input["psd_linear"]]
                psd_db = [10.0 * math.log10(max(v, 1e-18)) for v in psd_lin]
            return {
                "freqs_bb_hz": freqs_bb,
                "psd_db": psd_db,
                "psd_linear": psd_lin,
                "sample_rate_hz": fs_hz,
                "fft_size": len(freqs_bb),
                "freq_mhz": round(center_hz / 1e6, 4) if center_hz > 0.0 else None,
                "bursts_averaged": 1,
            }
        fs_hz = float(
            capture_input.get("sample_rate_hz")
            or (float(capture_input["rate_msps"]) * 1e6 if "rate_msps" in capture_input else default_fs_hz)
        )
        freq_mhz = float(capture_input["freq_mhz"]) if "freq_mhz" in capture_input else None
        if "complex_samples" in capture_input:
            samples = list(capture_input["complex_samples"])
        elif "samples" in capture_input and isinstance(capture_input["samples"], (list, tuple)):
            samples = list(capture_input["samples"])
        elif "iq8_bytes" in capture_input:
            samples = sdr.iq8_unpack(bytes(capture_input["iq8_bytes"]), negate_q=True)
        else:
            raise ValueError("capture dict must contain 'complex_samples', 'samples', 'iq8_bytes', or 'freqs_hz'")
        eff_fft = min(fft_size, 1 << (max(64, len(samples)).bit_length() - 1))
        sp = sdr.compute_spectrum(
            samples,
            fs_hz,
            fft_size=eff_fft,
            window="hann",
            center_freq_hz=0.0,
            remove_dc=True,
            use_numpy=use_numpy,
        )
        return {
            "freqs_bb_hz": sp["freqs_hz"],
            "psd_db": sp["psd_db"],
            "psd_linear": sp["psd_linear"],
            "sample_rate_hz": fs_hz,
            "fft_size": eff_fft,
            "freq_mhz": freq_mhz,
            "bursts_averaged": 1,
        }

    # Case 3: Raw IQ8 bytes or sequence of complex samples.
    if isinstance(capture_input, (bytes, bytearray)):
        samples = sdr.iq8_unpack(bytes(capture_input), negate_q=True)
    else:
        samples = list(capture_input)
    if len(samples) < 64:
        raise ValueError(f"need at least 64 complex samples for LO-shift classification, got {len(samples)}")
    eff_fft = min(fft_size, 1 << (max(64, len(samples)).bit_length() - 1))
    sp = sdr.compute_spectrum(
        samples,
        float(default_fs_hz),
        fft_size=eff_fft,
        window="hann",
        center_freq_hz=0.0,
        remove_dc=True,
        use_numpy=use_numpy,
    )
    return {
        "freqs_bb_hz": sp["freqs_hz"],
        "psd_db": sp["psd_db"],
        "psd_linear": sp["psd_linear"],
        "sample_rate_hz": float(default_fs_hz),
        "fft_size": eff_fft,
        "freq_mhz": None,
        "bursts_averaged": 1,
    }


def _find_baseband_peaks(
    freqs_bb_hz: Sequence[float],
    psd_db: Sequence[float],
    *,
    min_prominence_db: float,
    dc_guard_hz: float,
    min_sep_hz: float,
    max_peaks: int,
) -> tuple[float, list[dict[str, float]]]:
    """Detect local baseband spectral peaks with parabolic sub-bin frequency refinement."""
    n = len(psd_db)
    if n < 8:
        return 0.0, []
    noise_floor = float(statistics.median(psd_db))
    bin_hz = abs(float(freqs_bb_hz[1]) - float(freqs_bb_hz[0])) if n > 1 else 1.0
    threshold = noise_floor + float(min_prominence_db)

    raw_peaks: list[dict[str, float]] = []
    for k in range(1, n - 1):
        y0 = float(psd_db[k])
        if y0 < threshold:
            continue
        ym = float(psd_db[k - 1])
        yp = float(psd_db[k + 1])
        if y0 < ym or y0 < yp:
            continue
        denom = ym - 2.0 * y0 + yp
        delta = 0.5 * (ym - yp) / denom if abs(denom) > 1e-12 else 0.0
        delta = max(-0.5, min(0.5, delta))
        f_ref = float(freqs_bb_hz[k]) + delta * bin_hz
        if abs(f_ref) < dc_guard_hz:
            continue
        raw_peaks.append(
            {
                "freq_bb_hz": f_ref,
                "peak_db": y0,
                "snr_db": y0 - noise_floor,
            }
        )

    raw_peaks.sort(key=lambda item: item["snr_db"], reverse=True)
    merged: list[dict[str, float]] = []
    for pk in raw_peaks:
        if all(abs(pk["freq_bb_hz"] - kept["freq_bb_hz"]) >= min_sep_hz for kept in merged):
            merged.append(pk)
            if len(merged) >= max_peaks:
                break
    return noise_floor, merged


def classify_external_vs_spur_by_lo_shift(
    capture_a: Any,
    capture_b: Any,
    delta_f_mhz: float,
    *,
    sample_rate_hz: float = 16_000_000.0,
    fft_size: int = 1024,
    min_prominence_db: float = 8.0,
    freq_tol_hz: float | None = None,
    dc_guard_hz: float | None = None,
    max_peaks: int = 16,
    use_numpy: bool | None = None,
) -> dict[str, Any]:
    """Experiment A4 classifier separating external RF signals from fixed internal baseband spurs.

    When receiver center frequency shifts by ``+delta_f_mhz`` (capture B vs capture A):
    - An **external RF carrier** at true frequency $f_{\\text{sig}}$ moves in baseband by
      $-\\Delta f_{\\text{LO}}$: $f_{\\text{bb},B} \\approx f_{\\text{bb},A} - \\Delta f_{\\text{LO}}$.
    - A **fixed internal baseband spur** stays stationary in baseband:
      $f_{\\text{bb},B} \\approx f_{\\text{bb},A}$ (0 Hz shift).
    - A mirrored image / inverted-Q signal shifts by $+\\Delta f_{\\text{LO}}$ and is
      flagged explicitly as ``image_or_inverted_lo_shift``.
    """
    df_mhz = float(delta_f_mhz)
    if abs(df_mhz) < 1e-6:
        raise ValueError("delta_f_mhz must be non-zero for LO-shift classification")
    df_hz = df_mhz * 1e6

    spec_a = _extract_baseband_spectrum(
        capture_a, default_fs_hz=sample_rate_hz, fft_size=fft_size, use_numpy=use_numpy
    )
    spec_b = _extract_baseband_spectrum(
        capture_b, default_fs_hz=sample_rate_hz, fft_size=fft_size, use_numpy=use_numpy
    )

    fs_hz = float(spec_a["sample_rate_hz"])
    bin_hz = fs_hz / float(max(1, int(spec_a["fft_size"])))
    tol_hz = float(freq_tol_hz) if freq_tol_hz is not None else max(3.5 * bin_hz, 150_000.0)
    eff_dc_guard = float(dc_guard_hz) if dc_guard_hz is not None else max(2.5 * bin_hz, 50_000.0)
    min_sep = max(3.0 * bin_hz, 0.5 * tol_hz)

    floor_a, peaks_a = _find_baseband_peaks(
        spec_a["freqs_bb_hz"],
        spec_a["psd_db"],
        min_prominence_db=min_prominence_db,
        dc_guard_hz=eff_dc_guard,
        min_sep_hz=min_sep,
        max_peaks=max_peaks,
    )
    floor_b, peaks_b = _find_baseband_peaks(
        spec_b["freqs_bb_hz"],
        spec_b["psd_db"],
        min_prominence_db=max(4.0, min_prominence_db - 2.0),
        dc_guard_hz=eff_dc_guard,
        min_sep_hz=min_sep,
        max_peaks=max_peaks * 2,
    )

    def _nearest_b(target_hz: float) -> tuple[dict[str, float] | None, float | None]:
        best: dict[str, float] | None = None
        best_err: float | None = None
        for pb in peaks_b:
            err = abs(pb["freq_bb_hz"] - target_hz)
            if err <= tol_hz and (best_err is None or err < best_err):
                best = pb
                best_err = err
        return best, best_err

    nyquist_usable = 0.48 * fs_hz
    features: list[dict[str, Any]] = []
    counts: dict[str, int] = {
        "total_peaks_a": len(peaks_a),
        "external_rf": 0,
        "internal_baseband_spur": 0,
        "image_or_inverted_lo_shift": 0,
        "ambiguous_both_present": 0,
        "out_of_band_after_shift": 0,
        "unmatched_or_transient": 0,
    }

    for pa in peaks_a:
        f_a = pa["freq_bb_hz"]
        exp_ext = f_a - df_hz
        exp_spur = f_a
        exp_img = f_a + df_hz
        ext_in_band = abs(exp_ext) <= nyquist_usable

        m_ext, err_ext = _nearest_b(exp_ext) if ext_in_band else (None, None)
        m_spur, err_spur = _nearest_b(exp_spur)
        m_img, err_img = _nearest_b(exp_img) if abs(exp_img) <= nyquist_usable else (None, None)

        if m_ext is not None and m_spur is None:
            cls = "external_rf"
            matched_b = m_ext
            obs_shift = m_ext["freq_bb_hz"] - f_a
            shift_err = obs_shift - (-df_hz)
            rationale = (
                f"Baseband peak shifted {obs_shift / 1e3:+.1f} kHz (expected {-df_hz / 1e3:+.1f} kHz "
                f"for LO shift {df_mhz:+.3f} MHz; error {abs(shift_err) / 1e3:.1f} kHz <= tol {tol_hz / 1e3:.1f} kHz)."
            )
        elif m_spur is not None and m_ext is None:
            cls = "internal_baseband_spur"
            matched_b = m_spur
            obs_shift = m_spur["freq_bb_hz"] - f_a
            shift_err = obs_shift
            rationale = (
                f"Baseband peak remained stationary ({obs_shift / 1e3:+.1f} kHz shift; expected 0 kHz "
                f"for internal baseband spur while LO shifted {df_mhz:+.3f} MHz)."
            )
        elif m_ext is not None and m_spur is not None:
            cls = "ambiguous_both_present"
            matched_b = m_ext if (err_ext or 0.0) <= (err_spur or 0.0) else m_spur
            obs_shift = matched_b["freq_bb_hz"] - f_a
            shift_err = min(err_ext or 0.0, err_spur or 0.0)
            rationale = (
                f"Peaks observed in capture B at both external-shifted ({m_ext['freq_bb_hz'] / 1e3:+.1f} kHz) "
                f"and stationary ({m_spur['freq_bb_hz'] / 1e3:+.1f} kHz) offsets."
            )
        elif m_img is not None:
            cls = "image_or_inverted_lo_shift"
            matched_b = m_img
            obs_shift = m_img["freq_bb_hz"] - f_a
            shift_err = obs_shift - df_hz
            rationale = (
                f"Baseband peak shifted in opposite direction ({obs_shift / 1e3:+.1f} kHz vs expected "
                f"{-df_hz / 1e3:+.1f} kHz), consistent with image/inverted IQ sign."
            )
        elif not ext_in_band:
            cls = "out_of_band_after_shift"
            matched_b = None
            obs_shift = None
            shift_err = None
            rationale = (
                f"Expected shifted frequency ({exp_ext / 1e6:+.3f} MHz) lies outside capture B passband "
                f"(+/-{nyquist_usable / 1e6:.2f} MHz)."
            )
        else:
            cls = "unmatched_or_transient"
            matched_b = None
            obs_shift = None
            shift_err = None
            rationale = "Peak present in capture A but absent in capture B at both external-shifted and stationary offsets."

        counts[cls] += 1
        features.append(
            {
                "peak_a_bb_hz": round(f_a, 2),
                "peak_a_bb_mhz": round(f_a / 1e6, 6),
                "peak_a_snr_db": round(pa["snr_db"], 3),
                "expected_external_bb_hz": round(exp_ext, 2),
                "expected_shift_hz": round(-df_hz, 2),
                "matched_b_bb_hz": round(matched_b["freq_bb_hz"], 2) if matched_b is not None else None,
                "matched_b_snr_db": round(matched_b["snr_db"], 3) if matched_b is not None else None,
                "observed_shift_hz": round(obs_shift, 2) if obs_shift is not None else None,
                "shift_error_hz": round(shift_err, 2) if shift_err is not None else None,
                "classification": cls,
                "rationale": rationale,
            }
        )

    ext_list = [f for f in features if f["classification"] == "external_rf"]
    spur_list = [f for f in features if f["classification"] == "internal_baseband_spur"]
    other_list = [f for f in features if f["classification"] not in ("external_rf", "internal_baseband_spur")]

    if ext_list and spur_list:
        dominant = "mixed_external_and_spur"
    elif ext_list:
        dominant = "external_rf"
    elif spur_list:
        dominant = "internal_baseband_spur"
    elif other_list:
        dominant = other_list[0]["classification"]
    else:
        dominant = "no_peaks_detected"

    return {
        "schema_version": LO_SHIFT_CLASSIFY_SCHEMA,
        "delta_f_mhz": round(df_mhz, 6),
        "delta_f_hz": round(df_hz, 2),
        "sample_rate_hz": fs_hz,
        "fft_size": int(spec_a["fft_size"]),
        "bin_hz": round(bin_hz, 2),
        "freq_tol_hz": round(tol_hz, 2),
        "capture_a_freq_mhz": spec_a.get("freq_mhz"),
        "capture_b_freq_mhz": spec_b.get("freq_mhz"),
        "noise_floor_a_db": round(floor_a, 3),
        "noise_floor_b_db": round(floor_b, 3),
        "features": features,
        "external_signals": ext_list,
        "internal_spurs": spur_list,
        "other_features": other_list,
        "counts": counts,
        "dominant_classification": dominant,
    }


def _load_run_for_comparison(run_path: Path) -> dict[str, Any]:
    """Load an observatory bundle directory or summary JSON into a normalized comparison record."""
    p = Path(run_path)
    if p.is_file():
        bdir = p.parent
        summary = json.loads(p.read_text(encoding="utf-8"))
    elif p.is_dir():
        bdir = p
        sum_p = bdir / "observatory_summary.json"
        if sum_p.is_file():
            summary = json.loads(sum_p.read_text(encoding="utf-8"))
        elif (bdir / "segments_index.json").is_file():
            idx = json.loads((bdir / "segments_index.json").read_text(encoding="utf-8"))
            summary = {
                "run_id": idx.get("run_id", bdir.name),
                "source": idx.get("source", "unknown"),
                "band_plan": {"band": idx.get("band", ""), "label": idx.get("band_label", "")},
                "decode_mode": idx.get("decode_mode", "unknown"),
                "phase_mode": idx.get("phase_mode", "fixed"),
                "experiment_metadata": idx.get("experiment_metadata") or {},
                "segmentation": idx,
                "totals": {"bursts_captured": idx.get("total_bursts", 0), "failures_count": 0},
                "captures": {"candidates": [], "bursts": []},
                "candidate_selection": {"noise_floor_db": None, "selected": [], "filtered_spurs": []},
            }
        else:
            raise FileNotFoundError(f"neither observatory_summary.json nor segments_index.json found in {bdir}")
    else:
        raise FileNotFoundError(f"run path does not exist: {p}")

    exp = dict(summary.get("experiment_metadata") or {})
    totals = dict(summary.get("totals") or {})
    dp = dict(summary.get("decode_pipeline") or {})
    seg = dict(summary.get("segmentation") or {})
    phase = dict(summary.get("phase_diagnostics") or {})
    gmod_20 = (phase.get("gap_mod_us") or {}).get("20000") or {}
    cands = list((summary.get("captures") or {}).get("candidates") or [])
    bursts = list((summary.get("captures") or {}).get("bursts") or [])
    sel = dict(summary.get("candidate_selection") or {})

    snrs = [float(b["spectrum"]["snr_db"]) for b in bursts if isinstance(b.get("spectrum"), dict) and b["spectrum"].get("segments", 0) > 0]
    dcs = [float(b["iq_explorer"]["dc_offset_mag"]) for b in bursts if isinstance(b.get("iq_explorer"), dict)]
    clips = [float(b["noise_spur_clipping"]["clipping_pct"]) for b in bursts if isinstance(b.get("noise_spur_clipping"), dict)]

    return {
        "bundle_dir": bdir,
        "run_id": str(summary.get("run_id") or bdir.name),
        "dir_name": bdir.name,
        "source": str(summary.get("source") or "unknown"),
        "band": str((summary.get("band_plan") or {}).get("band") or ""),
        "experiment_id": str(exp.get("experiment_id") or ""),
        "env_label": exp.get("env_label"),
        "antenna_orientation": str(exp.get("antenna_orientation") or ""),
        "gain": exp.get("gain", "auto"),
        "gain_list": list(exp.get("gain_list") or []),
        "center_shift_mhz": float(exp.get("center_shift_mhz") or 0.0),
        "enclosure_state": exp.get("enclosure_state"),
        "decode_mode": str(dp.get("decode_mode") or summary.get("decode_mode") or "unknown"),
        "decode_queue_high_water": int(dp.get("decode_queue_high_water", summary.get("decode_queue_high_water", 0))),
        "decode_backpressure_waits": int(dp.get("decode_backpressure_waits", summary.get("decode_backpressure_waits", 0))),
        "decode_backpressure_deferred": int(dp.get("decode_backpressure_deferred", summary.get("decode_backpressure_deferred", 0))),
        "phase_mode": str(phase.get("phase_mode") or summary.get("phase_mode") or "fixed"),
        "phase_uniformity_20ms": gmod_20.get("uniformity_score"),
        "phase_occupancy_20ms": gmod_20.get("bin_occupancy"),
        "phase_aliasing_risk": phase.get("overall_aliasing_risk"),
        "segments_count": int(seg.get("segments_count", totals.get("segments_count", 0))),
        "disk_used_mb": float(seg.get("disk_used_mb", 0.0)),
        "elapsed_s": float(seg.get("elapsed_s", 0.0)),
        "sweep_noise_floor_db": sel.get("noise_floor_db"),
        "selected_candidates_mhz": [int(c["tune_freq_mhz"]) for c in (sel.get("selected") or [])],
        "captured_freqs_mhz": sorted({int(c["freq_mhz"]) for c in cands} | {int(b["freq_mhz"]) for b in bursts}),
        "filtered_spurs_count": len(sel.get("filtered_spurs") or []),
        "bursts_captured": int(totals.get("bursts_captured", len(bursts))),
        "failures_count": int(totals.get("failures_count", 0)),
        "eta_capture_overall": float(totals.get("eta_capture_overall", 0.0)),
        "mean_snr_db": round(statistics.fmean(snrs), 3) if snrs else None,
        "max_snr_db": round(max(snrs), 3) if snrs else None,
        "mean_dc_offset_mag": round(statistics.fmean(dcs), 3) if dcs else None,
        "max_clipping_pct": round(max(clips), 5) if clips else 0.0,
        "lte_pci_detected": int(totals.get("lte_pci_detected", 0)),
        "lte_mib_decoded": int(totals.get("lte_mib_decoded", 0)),
        "nr_pci_detected": int(totals.get("nr_pci_detected", 0)),
        "nr_mib_decoded": int(totals.get("nr_mib_decoded", 0)),
    }


def compare_observatory_runs(
    run_dirs: Sequence[str | Path],
    *,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Compare controlled RF experiment runs (A1-A5) and emit JSON + Markdown tables."""
    if not run_dirs:
        raise ValueError("compare_observatory_runs requires at least one run directory")

    loaded = [_load_run_for_comparison(Path(d)) for d in run_dirs]
    base = loaded[0]

    # Identify which A1-A5 controlled dimensions vary across the compared runs.
    varied_axes: list[str] = []
    if len({r["env_label"] for r in loaded if r["env_label"] is not None}) >= 2:
        varied_axes.append("A1_location_env_label")
    if len({r["antenna_orientation"] for r in loaded if r["antenna_orientation"]}) >= 2:
        varied_axes.append("A2_antenna_orientation")
    if len({(str(r["gain"]), tuple(str(x) for x in r["gain_list"])) for r in loaded}) >= 2 or any(r["gain_list"] for r in loaded):
        varied_axes.append("A3_gain_sweep")
    if len({r["center_shift_mhz"] for r in loaded}) >= 2:
        varied_axes.append("A4_center_shift_lo")
    if len({r["enclosure_state"] for r in loaded if r["enclosure_state"] is not None}) >= 2:
        varied_axes.append("A5_enclosure_state")
    if len({r["phase_mode"] for r in loaded}) >= 2:
        varied_axes.append("phase_mode")
    if len({r["decode_mode"] for r in loaded}) >= 2:
        varied_axes.append("decode_mode")

    rows_json: list[dict[str, Any]] = []
    deltas: list[dict[str, Any]] = []
    for r in loaded:
        rec = {k: v for k, v in r.items() if k != "bundle_dir"}
        rows_json.append(rec)

        def _delta(a: float | None, b: float | None) -> float | None:
            if a is None or b is None:
                return None
            return round(float(a) - float(b), 4)

        deltas.append(
            {
                "run_id": r["run_id"],
                "baseline_run_id": base["run_id"],
                "delta_mean_snr_db": _delta(r["mean_snr_db"], base["mean_snr_db"]),
                "delta_noise_floor_db": _delta(r["sweep_noise_floor_db"], base["sweep_noise_floor_db"]),
                "delta_lte_mib": r["lte_mib_decoded"] - base["lte_mib_decoded"],
                "delta_nr_mib": r["nr_mib_decoded"] - base["nr_mib_decoded"],
                "delta_phase_uniformity_20ms": _delta(r["phase_uniformity_20ms"], base["phase_uniformity_20ms"]),
                "delta_failures": r["failures_count"] - base["failures_count"],
            }
        )

    # Automatic A4 LO-shift classification when runs differ in center_shift_mhz.
    lo_shift_comparisons: list[dict[str, Any]] = []
    if len(loaded) >= 2 and "A4_center_shift_lo" in varied_axes:
        ref = loaded[0]
        for other in loaded[1:]:
            df_mhz = float(other["center_shift_mhz"]) - float(ref["center_shift_mhz"])
            if abs(df_mhz) >= 1e-3:
                try:
                    cls = classify_external_vs_spur_by_lo_shift(
                        ref["bundle_dir"],
                        other["bundle_dir"],
                        df_mhz,
                    )
                    lo_shift_comparisons.append(
                        {
                            "run_a": ref["run_id"],
                            "run_b": other["run_id"],
                            "delta_f_mhz": round(df_mhz, 4),
                            "classification": cls,
                        }
                    )
                except Exception as exc:
                    lo_shift_comparisons.append(
                        {
                            "run_a": ref["run_id"],
                            "run_b": other["run_id"],
                            "delta_f_mhz": round(df_mhz, 4),
                            "error": str(exc),
                        }
                    )

    # Render concise self-contained Markdown comparison report.
    md_lines: list[str] = []
    md_lines.append("# Controlled RF Experiment Cross-Run Comparison (A1-A5)")
    md_lines.append("")
    axes_s = ", ".join(f"`{a}`" for a in varied_axes) if varied_axes else "`none_detected`"
    md_lines.append(
        f"Compared `{len(rows_json)}` observatory run(s) against baseline `{base['run_id']}`. "
        f"Detected varying experiment factor(s): {axes_s}."
    )
    md_lines.append("")
    md_lines.append("## 1. Run-by-Run RF, Decode, Phase & Queue Summary")
    md_lines.append("")
    md_lines.append(
        "| Run ID | Experiment | Env | Orientation | Enclosure | Gain | Shift (MHz) | Phase / U20ms | Decode / Q-HW / Def | Bursts (Fail) | Mean SNR (dB) | Floor (dB) | LTE PCI/MIB | NR PCI/MIB |"
    )
    md_lines.append(
        "| --- | --- | --- | --- | --- | --- | ---: | --- | --- | --- | ---: | ---: | ---: | ---: |"
    )
    for r in rows_json:
        gain_s = ",".join(str(x) for x in r["gain_list"]) if r["gain_list"] else str(r["gain"])
        u20 = "n/a" if r["phase_uniformity_20ms"] is None else f"{r['phase_uniformity_20ms']:.3f}"
        snr_s = "n/a" if r["mean_snr_db"] is None else f"{r['mean_snr_db']:.2f}"
        flr_s = "n/a" if r["sweep_noise_floor_db"] is None else f"{r['sweep_noise_floor_db']:.2f}"
        md_lines.append(
            f"| `{r['run_id']}` | `{r['experiment_id'] or '-'}` | `{r['env_label'] or '-'}` | "
            f"`{r['antenna_orientation'] or '-'}` | `{r['enclosure_state'] or '-'}` | `{gain_s}` | "
            f"`{r['center_shift_mhz']:+.2f}` | `{r['phase_mode']}` / `{u20}` | "
            f"`{r['decode_mode']}` / `{r['decode_queue_high_water']}` / `{r['decode_backpressure_deferred']}` | "
            f"`{r['bursts_captured']}` (`{r['failures_count']}`) | `{snr_s}` | `{flr_s}` | "
            f"`{r['lte_pci_detected']}/{r['lte_mib_decoded']}` | `{r['nr_pci_detected']}/{r['nr_mib_decoded']}` |"
        )
    md_lines.append("")

    md_lines.append("## 2. Deltas vs Baseline")
    md_lines.append("")
    md_lines.append("| Run ID | $\\Delta$ Mean SNR (dB) | $\\Delta$ Floor (dB) | $\\Delta$ LTE MIB | $\\Delta$ NR MIB | $\\Delta$ Phase U20ms | $\\Delta$ Failures |")
    md_lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for d in deltas:
        dsnr = "n/a" if d["delta_mean_snr_db"] is None else f"{d['delta_mean_snr_db']:+.2f}"
        dflr = "n/a" if d["delta_noise_floor_db"] is None else f"{d['delta_noise_floor_db']:+.2f}"
        du20 = "n/a" if d["delta_phase_uniformity_20ms"] is None else f"{d['delta_phase_uniformity_20ms']:+.3f}"
        md_lines.append(
            f"| `{d['run_id']}` | `{dsnr}` | `{dflr}` | `{d['delta_lte_mib']:+d}` | "
            f"`{d['delta_nr_mib']:+d}` | `{du20}` | `{d['delta_failures']:+d}` |"
        )
    md_lines.append("")

    if lo_shift_comparisons:
        md_lines.append("## 3. Experiment A4 LO-Shift External-vs-Spur Classification")
        md_lines.append("")
        for item in lo_shift_comparisons:
            md_lines.append(
                f"### `{item['run_a']}` -> `{item['run_b']}` ($\\Delta f_{{\\text{{LO}}}} = {item['delta_f_mhz']:+.3f}$ MHz)"
            )
            md_lines.append("")
            if "error" in item:
                md_lines.append(f"Classification skipped: `{item['error']}`.")
                md_lines.append("")
                continue
            cls = item["classification"]
            md_lines.append(
                f"Dominant classification: `{cls['dominant_classification']}` "
                f"(external=`{cls['counts']['external_rf']}`, "
                f"internal_spur=`{cls['counts']['internal_baseband_spur']}`, "
                f"total_peaks_a=`{cls['counts']['total_peaks_a']}`)."
            )
            md_lines.append("")
            if cls["features"]:
                md_lines.append("| Peak A BB (MHz) | SNR A (dB) | Observed Shift (kHz) | Expected Ext Shift (kHz) | Classification |")
                md_lines.append("| ---: | ---: | ---: | ---: | --- |")
                for f in cls["features"]:
                    obs_s = "n/a" if f["observed_shift_hz"] is None else f"{f['observed_shift_hz'] / 1e3:+.1f}"
                    md_lines.append(
                        f"| `{f['peak_a_bb_mhz']:+.4f}` | `{f['peak_a_snr_db']:.2f}` | `{obs_s}` | "
                        f"`{f['expected_shift_hz'] / 1e3:+.1f}` | `{f['classification']}` |"
                    )
                md_lines.append("")

    markdown = "\n".join(md_lines)
    result_doc = {
        "schema_version": COMPARE_RUNS_SCHEMA,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runs_count": len(rows_json),
        "baseline_run_id": base["run_id"],
        "varied_axes": varied_axes,
        "runs": rows_json,
        "deltas_vs_baseline": deltas,
        "lo_shift_comparisons": lo_shift_comparisons,
        "markdown": markdown,
    }

    if out_dir is not None:
        out_p = Path(out_dir)
        out_p.mkdir(parents=True, exist_ok=True)
        json_doc = {k: v for k, v in result_doc.items() if k != "markdown"}
        _atomic_write_json(out_p / "comparison_summary.json", json_doc)
        _atomic_write_text(out_p / "comparison_report.md", markdown)
        result_doc["written_files"] = {
            "json": str(out_p / "comparison_summary.json"),
            "markdown": str(out_p / "comparison_report.md"),
        }

    return result_doc
