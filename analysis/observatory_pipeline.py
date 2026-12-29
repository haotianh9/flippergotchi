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
import csv
import dataclasses
import datetime as dt
import io
import json
import math
import os
import random
import statistics
import sys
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
        for attempt in range(4):
            try:
                os.replace(tmp_path, path)
                return
            except PermissionError:
                if attempt >= 3:
                    raise
                time.sleep(0.01 * (attempt + 1))
    except BaseException:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, payload: Any) -> None:
    """Atomically persist JSON payload so concurrent UI readers never observe partial files."""
    _atomic_write_text(path, json.dumps(payload, indent=2) + "\n")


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
        gap_us = 0 if seq == 0 else int(self.cfg.mock_inter_burst_gap_us)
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
            validated = s3cap.validate_iq8_burst(header, bytes(wire_payload), footer)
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

        complex_samples = sdr.iq8_unpack(bytes(wire_payload), negate_q=True)
        validated["eta_capture"] = compute_eta_capture(cap_us, gap_us)
        validated["iq8_bytes"] = bytes(wire_payload)
        validated["complex_samples"] = complex_samples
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
            for sw in data.get("sweep", {}).get("points", []):
                mf = sw.get("meta_file")
                if mf and (base / mf).is_file():
                    self._load_one_file(base / mf, self.sweep_by_freq)
            for b in data.get("captures", {}).get("bursts", []):
                mf = b.get("meta_file")
                if mf and (base / mf).is_file():
                    self._load_one_file(base / mf, self.capture_by_freq)
            return True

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

        # Directory input: check for observatory bundle layout first.
        summary_file = p / "observatory_summary.json"
        if summary_file.is_file() and self._load_manifest_json(summary_file):
            self._finalize_loaded_buckets()
            return

        sweep_dir = p / "sweep"
        cap_dir = p / "captures"
        if sweep_dir.is_dir() or cap_dir.is_dir():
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
            if cap_dir.is_dir():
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
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        del samples, rate_msps, gain, burst_index_offset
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
        eff_deadline = (
            float(self.cfg.deadline_s)
            if self.cfg.deadline_s is not None
            else s3cap.estimate_capture_timeout_s(
                bursts, samples, eff_baud, transport=eff_transport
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
            res = self.client.capture(
                freq_mhz=freq_mhz,
                samples=samples,
                rate_msps=rate_msps,
                gain=gain,
                bursts=bursts,
                deadline_s=eff_deadline,
            )
            raw = bytes(res["payload"])
            for b_idx, b in enumerate(res["bursts"]):
                off = int(b["byte_offset"])
                nbytes = int(b["bytes"])
                chunk = raw[off : off + nbytes]
                rec = dict(b)
                rec["eta_capture"] = compute_eta_capture(int(b["capture_us"]), int(b["gap_us"]))
                rec["iq8_bytes"] = chunk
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
# End-to-end 7-step orchestrator (with adaptive escalation & live checkpoints)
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
) -> dict[str, Any]:
    """Execute the Automated Radio Observatory acquisition pipeline (single or multi-cycle)."""
    band_plan = validate_config(cfg)
    started_dt = dt.datetime.now(dt.timezone.utc)
    started_utc = started_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    bundle_dir = _make_bundle_dir(cfg, band_plan["band"], started_dt)
    run_id = bundle_dir.name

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
    captured_burst_analyses: list[dict[str, Any]] = []
    candidate_summaries: list[dict[str, Any]] = []
    cycle_records: list[dict[str, Any]] = []
    cycles_completed = 0
    current_cycle = 0
    checkpoint_seq = 0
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
    interrupted = False

    artifacts = {
        "run_config": "run_config.json",
        "device_state": "device_state.json",
        "failures": "failures.json",
        "live_status": "live_status.json",
        "summary_json": "observatory_summary.json",
        "report_md": "observatory_report.md",
        "spectrum_sweep_csv": "spectrum_sweep.csv",
        "waterfall_timeline_csv": "waterfall_timeline.csv",
        "decode_summary_csv": "decode_summary.csv",
    }

    def _compute_totals() -> dict[str, Any]:
        total_cap_us = sum(int(b["capture_us"]) for b in captured_burst_analyses)
        total_gap_us = sum(int(b["gap_us"]) for b in captured_burst_analyses)
        eta_overall = compute_eta_capture(total_cap_us, total_gap_us)
        lte_pci_cnt = sum(1 for b in captured_burst_analyses if b["lte"]["detected"])
        lte_mib_cnt = sum(1 for b in captured_burst_analyses if b["lte"]["mib_decoded"])
        nr_pci_cnt = sum(1 for b in captured_burst_analyses if b["nr"]["detected"])
        nr_mib_cnt = sum(1 for b in captured_burst_analyses if b["nr"]["mib_decoded"])
        no_dec_cnt = sum(1 for b in captured_burst_analyses if b["verdict"] == "no_decode")
        total_notches = sum(int(b.get("notches_applied", 0)) for b in captured_burst_analyses)
        max_supp = max(
            (float(b.get("spur_suppression_db", 0.0)) for b in captured_burst_analyses),
            default=0.0,
        )
        esc_cnt = sum(1 for c in candidate_summaries if c.get("escalation_triggered"))
        return {
            "bursts_captured": len(captured_burst_analyses),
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
        }

    def _build_summary_doc(*, finished_utc_val: str | None, active_dev: dict[str, Any]) -> dict[str, Any]:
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
                "candidates": candidate_summaries,
                "bursts": captured_burst_analyses,
            },
            "totals": _compute_totals(),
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
        checkpoint_seq += 1
        now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        dev_ref = active_dev if active_dev is not None else (final_device or initial_device)
        totals_now = _compute_totals()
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
            summary_snap = _build_summary_doc(finished_utc_val=finished_utc_val, active_dev=dev_ref)
            _atomic_write_json(bundle_dir / "observatory_summary.json", summary_snap)
        _atomic_write_json(bundle_dir / "live_status.json", live_doc)
        if checkpoint_callback is not None:
            checkpoint_callback(dict(live_doc))
        return live_doc

    try:
        # Step 1: Device & capability check.
        initial_device = backend.probe_device()
        capability_check = check_device_capabilities(initial_device, cfg)
        if not capability_check["passed"]:
            raise ObservatoryError(
                "Step 1 capability check failed: " + "; ".join(capability_check["errors"])
            )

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

        # Multi-cycle observation loop (cycles=1 runs once; cycles=0 runs until KeyboardInterrupt).
        while cfg.cycles == 0 or current_cycle < cfg.cycles:
            current_cycle += 1
            cyc_started_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            cyc_bursts_start = len(captured_burst_analyses)
            cyc_fails_start = len(failures)
            cycle_prefix = "" if current_cycle == 1 else f"c{current_cycle:03d}_"

            # Step 2: Wideband band spectrum sweep.
            cycle_sweep_points: list[dict[str, Any]] = []
            cycle_sweep_captures_for_pano: list[dict[str, Any]] = []
            for sw_idx, f_mhz in enumerate(sweep_centers):
                ok_sw, sw_fails = backend.capture_batch(
                    freq_mhz=f_mhz,
                    samples=cfg.sweep_samples,
                    rate_msps=cfg.rate_msps,
                    gain=cfg.gain,
                    bursts=1,
                    stage="sweep",
                )
                failures.extend(sw_fails)
                if not ok_sw:
                    continue

                first_b = ok_sw[0]
                fs_hz = float(first_b["rate_msps"]) * 1e6
                fc_hz = float(f_mhz) * 1e6
                per_burst_psds: list[list[float]] = []
                freqs_axis: list[float] = []
                for sb in ok_sw:
                    eff_fft = min(cfg.fft_size, 1 << (max(64, len(sb["complex_samples"])).bit_length() - 1))
                    sp = sdr.compute_spectrum(
                        sb["complex_samples"],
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

            # Step 4 & Step 5: Batched IQ capture (with adaptive escalation) + WP3 decoding.
            is_replay = isinstance(backend, ReplayObservatoryBackend)
            for cand in candidate_selection["selected"]:
                f_mhz = int(cand["tune_freq_mhz"])
                rank = int(cand["rank"])

                ok_init, init_fails = backend.capture_batch(
                    freq_mhz=f_mhz,
                    samples=cfg.capture_samples,
                    rate_msps=cfg.rate_msps,
                    gain=cfg.gain,
                    bursts=cfg.bursts_per_candidate,
                    stage="capture",
                    burst_index_offset=0,
                )
                failures.extend(init_fails)

                initial_analyses: list[dict[str, Any]] = []
                for b_idx, burst in enumerate(ok_init):
                    burst["burst_index"] = b_idx
                    iq_rel, meta_rel = _persist_single_burst(
                        burst,
                        bundle_dir=bundle_dir,
                        subdir="captures",
                        stem=f"{cycle_prefix}cand_{rank:02d}_{f_mhz}mhz_b{b_idx:02d}_seq{int(burst['seq']):04d}",
                        source=cfg.source,
                        write_npz=cfg.write_npz,
                    )
                    burst["iq_file"] = iq_rel
                    burst["meta_file"] = meta_rel
                    analysis = analyze_single_burst(
                        burst, cfg, candidate_rank=rank, cycle_index=current_cycle
                    )
                    initial_analyses.append(analysis)
                    captured_burst_analyses.append(analysis)

                # Adaptive burst escalation on candidate signal hit.
                initial_req = (
                    len(ok_init) + len(init_fails)
                    if is_replay
                    else cfg.bursts_per_candidate
                )
                extra_req = 0
                extra_fails: list[dict[str, Any]] = []
                extra_analyses: list[dict[str, Any]] = []

                if is_replay:
                    esc_triggered = False
                    esc_reason = "replay_source_fixed_archive"
                elif cfg.escalate_on == "none":
                    esc_triggered = False
                    esc_reason = "escalation_disabled"
                elif cfg.escalate_bursts <= cfg.bursts_per_candidate:
                    esc_triggered = False
                    esc_reason = "target_bursts_already_met"
                else:
                    esc_triggered, esc_reason = _evaluate_escalation(
                        initial_analyses, cand, cfg
                    )
                    if esc_triggered:
                        extra_req = cfg.escalate_bursts - cfg.bursts_per_candidate
                        ok_extra, extra_fails = backend.capture_batch(
                            freq_mhz=f_mhz,
                            samples=cfg.capture_samples,
                            rate_msps=cfg.rate_msps,
                            gain=cfg.gain,
                            bursts=extra_req,
                            stage="capture",
                            burst_index_offset=len(ok_init),
                        )
                        failures.extend(extra_fails)
                        for rel_i, burst in enumerate(ok_extra):
                            b_idx = len(ok_init) + rel_i
                            burst["burst_index"] = b_idx
                            iq_rel, meta_rel = _persist_single_burst(
                                burst,
                                bundle_dir=bundle_dir,
                                subdir="captures",
                                stem=f"{cycle_prefix}cand_{rank:02d}_{f_mhz}mhz_b{b_idx:02d}_seq{int(burst['seq']):04d}",
                                source=cfg.source,
                                write_npz=cfg.write_npz,
                            )
                            burst["iq_file"] = iq_rel
                            burst["meta_file"] = meta_rel
                            analysis = analyze_single_burst(
                                burst, cfg, candidate_rank=rank, cycle_index=current_cycle
                            )
                            extra_analyses.append(analysis)
                            captured_burst_analyses.append(analysis)

                cand_analyses = initial_analyses + extra_analyses
                esc_info = {
                    "policy": cfg.escalate_on,
                    "target_bursts": int(cfg.escalate_bursts),
                    "triggered": esc_triggered,
                    "reason": esc_reason,
                    "initial_bursts_requested": int(initial_req),
                    "initial_bursts_captured": len(initial_analyses),
                    "escalated_bursts_requested": int(extra_req),
                    "escalated_bursts_captured": len(extra_analyses),
                    "total_bursts_requested": int(initial_req + extra_req),
                    "total_bursts_captured": len(cand_analyses),
                }
                cand_summary = aggregate_candidate_statistics(
                    cand,
                    cand_analyses,
                    bursts_requested=initial_req + extra_req,
                    burst_failures=len(init_fails) + len(extra_fails),
                    cfg=cfg,
                    escalation=esc_info,
                    cycle_index=current_cycle,
                )
                candidate_summaries.append(cand_summary)

                # Atomic live checkpoint immediately after every candidate batch.
                _write_waterfall_timeline_csv(
                    bundle_dir / "waterfall_timeline.csv", captured_burst_analyses
                )
                _write_decode_summary_csv(
                    bundle_dir / "decode_summary.csv", captured_burst_analyses
                )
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
            cyc_bursts = captured_burst_analyses[cyc_bursts_start:]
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

            more_cycles = (cfg.cycles == 0) or (current_cycle < cfg.cycles)
            if more_cycles and cfg.interval_s > 0.0:
                _write_live_checkpoint(
                    status="sleeping",
                    phase="interval_wait",
                    last_event=f"waiting_{cfg.interval_s:.2f}s_before_cycle_{current_cycle + 1}",
                    write_summary=False,
                    active_dev=initial_device,
                )
                _sleep_interruptible(cfg.interval_s)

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
        final_device = backend.finalize()
        if interrupted and failures:
            failures[-1]["device_state_after_recovery"] = {
                "rf_owner": final_device.get("rf_owner"),
                "armed": final_device.get("armed"),
                "baud": final_device.get("baud"),
            }

    finished_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    summary = _build_summary_doc(finished_utc_val=finished_utc, active_dev=final_device)

    # Step 6 & 7: Atomically persist run config, device state, failures, CSVs, summary, live status, and report.
    run_config_doc = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "started_at_utc": started_utc,
        "finished_at_utc": finished_utc,
        "config": cfg.to_serializable_dict(),
        "band_plan": band_plan,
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
