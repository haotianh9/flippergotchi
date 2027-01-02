#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""WP6 multi-protocol autonomous observation model, resource model & offline replay.

Realizes Section 8 / Section 9.7 of ``docs/sdr_lte_integration_plan.md`` and the
3-state belief & evaluation principles of ``AUTONOMOUS_AGENT_OPTIMIZATION.md``:

1. Unified receive-only observation task tuple ``a = (m, f, B, tau)`` across all
   five FlipperGotchi modalities: ``wifi``, ``ble``, ``sdr_iq``, ``cellular``,
   and ``subghz``.
2. Explicit 3-state observation semantics separating valid observations
   (``signal`` / ``no_signal``), ``unsampled``, and ``invalid_data`` (CRC error,
   ADC clipping, UART overflow, parser fault, timeout). ``unsampled`` and
   ``invalid_data`` are never folded into ``no_signal``.
3. Calibrated hardware resource model ``(t_setup_s, t_obs_s, t_restore_s,
   bytes_out, energy_j)`` grounded in measured ESP32-S3 M26 and ``develop``
   timings (including ``115200`` vs ``1,000,000`` baud ``USDR_CAP`` transfer
   costs), with modeled CC1101 Sub-GHz timings explicitly tagged as pending
   live hardware calibration.
4. Constrained expected information-rate objective:
       J(a) = E[Delta I(a)] / (t_setup(a) + t_obs(a) + t_restore(a))
   subject to hard passive-only (``rx_only=True``), time, energy, and byte
   budget feasibility constraints.
5. Complete per-step decision ledger and deterministic offline replay comparing
   ``FixedScan``, ``RoundRobin``, ``EDF``, and ``UCB`` on identical paired
   environment traces (stationary, non-stationary/bursty, bandwidth-constrained,
   and uniform negative-control regimes), plus an adapter for exported Walk
   Survey JSONL / summary traces.

Important methodological boundary: offline replay validates software mechanics,
3-state belief accounting, and hardware resource modeling. It is NOT live RF
evidence and does NOT replace randomized multi-location paired field trials
under ``AUTONOMOUS_AGENT_OPTIMIZATION.md``.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import random
import re
import statistics
import sys
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterable

MODALITIES: tuple[str, ...] = ("wifi", "ble", "sdr_iq", "cellular", "subghz")
POLICIES: tuple[str, ...] = ("FixedScan", "RoundRobin", "EDF", "UCB", "ucb_fair")
POLICY_ALIASES: dict[str, str] = {
    "fixed_scan": "FixedScan",
    "fixedscan": "FixedScan",
    "FixedScan": "FixedScan",
    "round_robin": "RoundRobin",
    "roundrobin": "RoundRobin",
    "RoundRobin": "RoundRobin",
    "edf": "EDF",
    "EDF": "EDF",
    "ucb": "UCB",
    "UCB": "UCB",
    "ucb_fair": "ucb_fair",
    "ucb-fair": "ucb_fair",
    "UCB-Fair": "ucb_fair",
    "UCB_Fair": "ucb_fair",
    "UCB-Constrained": "ucb_fair",
    "ucb-constrained": "ucb_fair",
    "ucb_constrained": "ucb_fair",
}
REGIMES: tuple[str, ...] = (
    "stationary",
    "nonstationary_bursty",
    "bandwidth_constrained",
    "uniform_control",
    "uniform_matched_overhead",
)
VALID_PROVENANCE: tuple[str, ...] = ("measured", "modeled")
VALID_TOTAL_PROVENANCE: tuple[str, ...] = ("measured", "modeled")
VALID_SPLIT_PROVENANCE: tuple[str, ...] = ("measured", "estimated_from_total", "modeled")


def normalize_policy_name(policy: str) -> str:
    """Resolve CLI/report policy names (e.g. ``fixed_scan``, ``UCB-Fair``) to canonical ``POLICIES``."""
    raw = str(policy).strip()
    if raw in POLICIES:
        return raw
    if raw in POLICY_ALIASES:
        return POLICY_ALIASES[raw]
    low = raw.lower()
    if low in POLICY_ALIASES:
        return POLICY_ALIASES[low]
    raise ValueError(f"unknown policy {policy!r}; expected one of {POLICIES}")


class ObsState(str, Enum):
    """Explicit 3-state observation model (valid [signal|no_signal] vs unsampled vs invalid)."""

    OBSERVED_SIGNAL = "signal"
    OBSERVED_NO_SIGNAL = "no_signal"
    UNSAMPLED = "unsampled"
    INVALID_DATA = "invalid_data"


def obs_state_category(state: ObsState | str) -> str:
    """Collapse ObsState into its 3 epistemic classes without merging unsampled/invalid into no_signal."""
    val = state.value if isinstance(state, ObsState) else str(state)
    if val in (ObsState.OBSERVED_SIGNAL.value, ObsState.OBSERVED_NO_SIGNAL.value):
        return "observed"
    if val == ObsState.UNSAMPLED.value:
        return "unsampled"
    if val == ObsState.INVALID_DATA.value:
        return "invalid_data"
    raise ValueError(f"unknown ObsState: {state!r}")


# Fixed a priori per-modality value weights on a common normalized discovery scale.
MODALITY_VALUE_WEIGHTS: dict[str, float] = {
    "wifi": 1.00,
    "ble": 0.85,
    "sdr_iq": 1.15,
    "cellular": 1.35,
    "subghz": 1.00,
}

# Hardware provenance for the calibrated resource model.
# Explicitly separates ``total_overhead_provenance`` ("measured" | "modeled") from
# ``split_provenance`` ("measured" | "estimated_from_total" | "modeled") so total
# round-trip measurements without direct sub-ms split probes are never conflated
# with directly timed setup/restore splits.
RESOURCE_MODEL_PROVENANCE: dict[str, dict[str, Any]] = {
    "wifi": {
        "rf_chain": "esp32s3",
        "provenance": "measured",
        "total_overhead_provenance": "measured",
        "total_provenance": "measured",
        "split_provenance": "measured",
        "calibration_status": "measured_s3_hardware",
        "measured_total_s": 1.011523,
        "measured_overhead_s": 0.011528,
        "obs_s": 0.999995,
        "setup_s": 0.008432,
        "restore_s": 0.003096,
        "setup_base_s": 0.008432,
        "channel_settle_s": 0.300,
        "restore_base_s": 0.003096,
        "same_slot_setup_s": 0.002000,
        "same_slot_restore_s": 0.001000,
        "power_active_w": 0.55,
        "power_overhead_w": 0.35,
        "split_note": (
            "S3 UWIFI acquire_us=8432 / capture_us=999995 / release_us=3096 directly timed "
            "in firmware; channel_settle_s=0.300 from Flipper app_config.h."
        ),
        "source": "experiments/sdr_integration/r2_unified_2026-12-25.md; firmware/flipper_app/services/app_config.h",
    },
    "ble": {
        "rf_chain": "esp32s3",
        "provenance": "measured",
        "total_overhead_provenance": "measured",
        "total_provenance": "measured",
        "split_provenance": "estimated_from_total",
        "calibration_status": "measured_s3_hardware",
        "measured_total_s": 2.050835,
        "measured_overhead_s": 0.050835,
        "obs_s": 2.000000,
        "setup_s": 0.040835,
        "restore_s": 0.010000,
        "setup_base_s": 0.040835,
        "restore_base_s": 0.010000,
        "same_slot_setup_s": 0.008000,
        "same_slot_restore_s": 0.004000,
        "power_active_w": 0.48,
        "power_overhead_w": 0.35,
        "split_note": (
            "Total 50.835 ms overhead measured via UBLE ms=2000 -> capture_us=2050835; "
            "40.835/10.000 ms setup/restore split is estimated_from_total (UBLE lacks "
            "separate acquire_us/release_us firmware timers)."
        ),
        "source": "experiments/sdr_integration/r8_2_s3_hw_validation_2026-12-25.md",
    },
    "sdr_iq": {
        "rf_chain": "esp32s3",
        "provenance": "measured",
        "total_overhead_provenance": "measured",
        "total_provenance": "measured",
        "split_provenance": "measured",
        "calibration_status": "measured_s3_hardware",
        "measured_total_s": 0.004218,
        "measured_overhead_s": 0.004160,
        "obs_s": 0.000058,
        "setup_s": 0.003850,
        "restore_s": 0.000310,
        "setup_base_s": 0.003850,
        "restore_base_s": 0.000310,
        "same_slot_setup_s": 0.001200,
        "same_slot_restore_s": 0.000310,
        "default_samples": 16380,
        "uart_115200_effective_Bps": 10780.0,
        "uart_1mbaud_effective_Bps": 92000.0,
        "power_active_w": 0.62,
        "power_overhead_w": 0.42,
        "split_note": (
            "S3 USDR acquire_us=3850 / release_us=310 directly timed in firmware; "
            "115200 baud transfer (32,760 B in 3.039 s) directly measured on hardware."
        ),
        "source": "experiments/sdr_integration/develop_alpha2_walk_iq_qual_2026-12-28.md (32,760 B in 3.039 s @ 115200)",
    },
    "cellular": {
        "rf_chain": "esp32s3",
        "provenance": "measured",
        "total_overhead_provenance": "measured",
        "total_provenance": "measured",
        "split_provenance": "estimated_from_total",
        "calibration_status": "measured_s3_hardware",
        "measured_total_s": 0.423988,
        "measured_overhead_s": 0.004160,
        "obs_s": 0.419828,
        "setup_s": 0.003850,
        "restore_s": 0.000310,
        "setup_base_s": 0.003850,
        "restore_base_s": 0.000310,
        "same_slot_setup_s": 0.001500,
        "same_slot_restore_s": 0.000310,
        "power_active_w": 0.65,
        "power_overhead_w": 0.42,
        "split_note": (
            "Total 423.988 ms measured via ULTE_SCAN elapsed_us; 3.850/0.310 ms "
            "setup/restore split estimated from shared sdr_rx lease open/close timers."
        ),
        "source": "experiments/sdr_integration/r8_2_s3_hw_validation_2026-12-25.md (ULTE_SCAN 423.988 ms, UNR_SCAN 127.589 ms)",
    },
    "subghz": {
        "rf_chain": "flipper_cc1101",
        "provenance": "modeled",
        "total_overhead_provenance": "modeled",
        "total_provenance": "modeled",
        "split_provenance": "modeled",
        "calibration_status": "modeled_pending_hw_calibration",
        "measured_total_s": None,
        "measured_overhead_s": None,
        "obs_s": None,
        "setup_s": 0.002500,
        "restore_s": 0.001000,
        "setup_base_s": 0.002500,
        "restore_base_s": 0.001000,
        "same_slot_setup_s": 0.001000,
        "same_slot_restore_s": 0.001000,
        "power_active_w": 0.09,
        "power_overhead_w": 0.07,
        "split_note": (
            "Modeled CC1101 datasheet wake/PLL settle + idle/sleep estimate; "
            "pending live Flipper CC1101 reference measurement."
        ),
        "source": "CC1101 datasheet wake/PLL settle + idle/sleep estimate; pending Flipper CC1101 reference measurement",
    },
}


@dataclass(frozen=True)
class ObsTask:
    """Unified passive observation task a = (m, f, B, tau) with optional deadline."""

    task_id: str
    modality: str
    freq_mhz: float
    bandwidth_mhz: float
    duration_s: float
    deadline_s: float | None = None
    priority: int = 1
    samples: int = 0
    uart_baud: int = 115200
    rx_only: bool = True
    label: str = ""

    def __post_init__(self) -> None:
        if not self.task_id:
            raise ValueError("task_id must be non-empty")
        if self.modality not in MODALITIES:
            raise ValueError(f"unsupported modality {self.modality!r}; expected one of {MODALITIES}")
        if self.freq_mhz <= 0.0:
            raise ValueError(f"freq_mhz must be > 0, got {self.freq_mhz}")
        if self.bandwidth_mhz <= 0.0:
            raise ValueError(f"bandwidth_mhz must be > 0, got {self.bandwidth_mhz}")
        if self.duration_s <= 0.0:
            raise ValueError(f"duration_s must be > 0, got {self.duration_s}")
        if self.deadline_s is not None and self.deadline_s <= 0.0:
            raise ValueError(f"deadline_s must be > 0 when set, got {self.deadline_s}")
        if self.samples < 0:
            raise ValueError(f"samples must be >= 0, got {self.samples}")
        if self.uart_baud <= 0:
            raise ValueError(f"uart_baud must be > 0, got {self.uart_baud}")

    @property
    def rf_chain(self) -> str:
        return str(RESOURCE_MODEL_PROVENANCE[self.modality]["rf_chain"])


@dataclass(frozen=True)
class ResourceCost:
    """Calibrated hardware resource expenditure for one executed task."""

    t_setup_s: float
    t_obs_s: float
    t_restore_s: float
    bytes_out: int
    energy_j: float

    @property
    def total_time_s(self) -> float:
        return self.t_setup_s + self.t_obs_s + self.t_restore_s

    @property
    def overhead_time_s(self) -> float:
        return self.t_setup_s + self.t_restore_s

    def to_dict(self) -> dict[str, Any]:
        return {
            "t_setup_s": round(self.t_setup_s, 6),
            "t_obs_s": round(self.t_obs_s, 6),
            "t_restore_s": round(self.t_restore_s, 6),
            "total_time_s": round(self.total_time_s, 6),
            "bytes_out": int(self.bytes_out),
            "energy_j": round(self.energy_j, 6),
        }


@dataclass(frozen=True)
class ResourceBudget:
    """Hard feasibility bounds checked before every autonomous scheduling step."""

    max_time_s: float = 120.0
    max_energy_j: float | None = None
    max_bytes_out: int | None = None
    uart_baud_override: int | None = None

    def __post_init__(self) -> None:
        if self.max_time_s <= 0.0:
            raise ValueError("max_time_s must be > 0")
        if self.max_energy_j is not None and self.max_energy_j <= 0.0:
            raise ValueError("max_energy_j must be > 0")
        if self.max_bytes_out is not None and self.max_bytes_out <= 0:
            raise ValueError("max_bytes_out must be > 0")


def _extract_seconds(entry: dict[str, Any], s_keys: tuple[str, ...], ms_keys: tuple[str, ...]) -> float | None:
    for k in s_keys:
        if k in entry and entry[k] is not None:
            val = float(entry[k])
            if val < 0.0:
                raise ValueError(f"{k} must be >= 0, got {val}")
            return val
    for k in ms_keys:
        if k in entry and entry[k] is not None:
            val = float(entry[k])
            if val < 0.0:
                raise ValueError(f"{k} must be >= 0, got {val}")
            return val / 1000.0
    return None


class HardwareResourceModel:
    """Calibrated resource cost model for Flipper Zero + ESP32-S3 unified runtime.

    Supports both built-in M26/``develop`` hardware measurements and external
    measured calibration JSON files loaded via :meth:`from_calibration_json`,
    tracking explicit ``total_overhead_provenance: "measured" | "modeled"``
    separately from ``split_provenance: "measured" | "estimated_from_total" | "modeled"``.
    """

    def __init__(
        self,
        *,
        modality_params: dict[str, dict[str, Any]] | None = None,
        uart_effective_bps: dict[int, float] | None = None,
        calibration_source: str | None = None,
        symmetric_override: dict[str, float] | None = None,
    ) -> None:
        self._modality_params: dict[str, dict[str, Any]] = {
            mod: dict(RESOURCE_MODEL_PROVENANCE[mod]) for mod in MODALITIES
        }
        if modality_params:
            for mod, overrides in modality_params.items():
                if mod not in MODALITIES:
                    raise ValueError(f"unsupported modality {mod!r}; expected one of {MODALITIES}")
                merged = dict(self._modality_params[mod])
                merged.update(overrides)
                total_prov = str(
                    merged.get("total_overhead_provenance")
                    or merged.get("total_provenance")
                    or merged.get("provenance")
                    or ""
                ).strip().lower()
                if total_prov not in VALID_TOTAL_PROVENANCE:
                    raise ValueError(
                        f"modality {mod!r} total_overhead_provenance must be one of "
                        f"{VALID_TOTAL_PROVENANCE}, got {total_prov!r}"
                    )
                split_prov_raw = merged.get("split_provenance")
                if split_prov_raw is None:
                    split_prov = "modeled" if total_prov == "modeled" else "measured"
                else:
                    split_prov = str(split_prov_raw).strip().lower()
                if split_prov not in VALID_SPLIT_PROVENANCE:
                    raise ValueError(
                        f"modality {mod!r} split_provenance must be one of "
                        f"{VALID_SPLIT_PROVENANCE}, got {split_prov_raw!r}"
                    )
                if total_prov == "modeled" and split_prov == "measured":
                    raise ValueError(
                        f"modality {mod!r} cannot have split_provenance='measured' when "
                        "total_overhead_provenance='modeled'"
                    )
                merged["provenance"] = total_prov
                merged["total_overhead_provenance"] = total_prov
                merged["total_provenance"] = total_prov
                merged["split_provenance"] = split_prov
                merged["setup_s"] = float(merged["setup_base_s"])
                merged["restore_s"] = float(merged["restore_base_s"])
                self._modality_params[mod] = merged

        sdr_p = self._modality_params["sdr_iq"]
        self._uart_effective_bps: dict[int, float] = {
            115200: float(sdr_p.get("uart_115200_effective_Bps", 10_780.0)),
            1_000_000: float(sdr_p.get("uart_1mbaud_effective_Bps", 92_000.0)),
        }
        if uart_effective_bps:
            for baud_k, bps_v in uart_effective_bps.items():
                b_int = int(baud_k)
                r_flt = float(bps_v)
                if b_int <= 0 or r_flt <= 0.0:
                    raise ValueError(f"invalid uart_effective_bps entry ({baud_k!r}: {bps_v!r})")
                self._uart_effective_bps[b_int] = r_flt
        self._modality_params["sdr_iq"]["uart_115200_effective_Bps"] = self._uart_effective_bps[115200]
        self._modality_params["sdr_iq"]["uart_1mbaud_effective_Bps"] = self._uart_effective_bps[1_000_000]

        self.calibration_source = calibration_source
        self._symmetric_override = dict(symmetric_override) if symmetric_override is not None else None

    @classmethod
    def matched_symmetric(
        cls,
        *,
        setup_s: float = 0.020,
        restore_s: float = 0.010,
        bytes_out: int = 512,
        power_active_w: float = 0.50,
        power_overhead_w: float = 0.35,
    ) -> HardwareResourceModel:
        """Build a strictly symmetric matched-overhead model for negative controls.

        Every modality pays identical setup, restore, byte, and power costs
        with zero differential switching-overhead or same-slot fastpath advantage.
        """
        if setup_s < 0.0 or restore_s < 0.0 or bytes_out < 0 or power_active_w <= 0.0 or power_overhead_w <= 0.0:
            raise ValueError("matched_symmetric requires non-negative timings/bytes and positive power")
        mod_params: dict[str, dict[str, Any]] = {}
        for mod in MODALITIES:
            mod_params[mod] = {
                "provenance": "modeled",
                "total_overhead_provenance": "modeled",
                "total_provenance": "modeled",
                "split_provenance": "modeled",
                "calibration_status": "synthetic_matched_negative_control",
                "measured_total_s": None,
                "measured_overhead_s": None,
                "obs_s": None,
                "setup_s": setup_s,
                "restore_s": restore_s,
                "setup_base_s": setup_s,
                "restore_base_s": restore_s,
                "same_slot_setup_s": setup_s,
                "same_slot_restore_s": restore_s,
                "power_active_w": power_active_w,
                "power_overhead_w": power_overhead_w,
                "split_note": "Synthetic matched-overhead symmetric negative control (modeled).",
                "source": "Synthetic matched-overhead symmetric negative control",
            }
            if mod == "wifi":
                mod_params[mod]["channel_settle_s"] = 0.0
        return cls(
            modality_params=mod_params,
            calibration_source="synthetic_matched_negative_control",
            symmetric_override={
                "setup_s": float(setup_s),
                "restore_s": float(restore_s),
                "bytes_out": float(bytes_out),
                "power_active_w": float(power_active_w),
                "power_overhead_w": float(power_overhead_w),
            },
        )

    @classmethod
    def from_calibration_dict(
        cls,
        data: dict[str, Any],
        *,
        source_label: str | None = None,
    ) -> HardwareResourceModel:
        """Build a ``HardwareResourceModel`` from a validated calibration JSON dict.

        Supports both direct setup/restore split timings and round-trip total
        measurements (``measured_total_s`` / ``measured_overhead_s`` + ``obs_s``)
        where ``total_overhead_provenance="measured"`` while the internal
        setup/restore allocation is transparently marked
        ``split_provenance="estimated_from_total"``.
        """
        if not isinstance(data, dict):
            raise ValueError("calibration payload must be a JSON object")

        top_source = str(data.get("source") or data.get("calibration_source") or source_label or "calibration_json")
        uart_rates: dict[int, float] = {}
        raw_uart = data.get("uart_effective_Bps") or data.get("uart_effective_bps")
        if raw_uart is not None:
            if not isinstance(raw_uart, dict):
                raise ValueError("uart_effective_Bps must be a JSON object mapping baud -> bytes/s")
            for k, v in raw_uart.items():
                b_int = int(k)
                r_flt = float(v)
                if b_int <= 0 or r_flt <= 0.0:
                    raise ValueError(f"uart_effective_Bps[{k!r}] must have positive baud and rate")
                uart_rates[b_int] = r_flt

        if "modalities" in data:
            raw_mods = data["modalities"]
            if not isinstance(raw_mods, dict):
                raise ValueError("'modalities' must be a JSON object")
        else:
            raw_mods = {k: v for k, v in data.items() if k in MODALITIES}

        mod_overrides: dict[str, dict[str, Any]] = {}
        for mod, entry in raw_mods.items():
            if mod not in MODALITIES:
                raise ValueError(f"unknown modality in calibration JSON: {mod!r}; expected one of {MODALITIES}")
            if not isinstance(entry, dict):
                raise ValueError(f"calibration entry for {mod!r} must be a JSON object")

            prov_raw = (
                entry.get("total_overhead_provenance")
                if entry.get("total_overhead_provenance") is not None
                else (
                    entry.get("total_provenance")
                    if entry.get("total_provenance") is not None
                    else entry.get("provenance")
                )
            )
            if prov_raw is None:
                cs = str(entry.get("calibration_status") or "").lower()
                if cs.startswith("measured"):
                    total_prov = "measured"
                elif cs.startswith("modeled") or cs.startswith("simulated"):
                    total_prov = "modeled"
                else:
                    raise ValueError(
                        f"modality {mod!r} must specify explicit provenance/total_overhead_provenance "
                        "('measured' or 'modeled')"
                    )
            else:
                total_prov = str(prov_raw).strip().lower()
                if total_prov not in VALID_TOTAL_PROVENANCE:
                    raise ValueError(
                        f"modality {mod!r} total_overhead_provenance must be one of "
                        f"{VALID_TOTAL_PROVENANCE}, got {prov_raw!r}"
                    )

            setup_s = _extract_seconds(entry, ("setup_base_s", "t_setup_s", "setup_s"), ("setup_base_ms", "t_setup_ms", "setup_ms"))
            restore_s = _extract_seconds(entry, ("restore_base_s", "t_restore_s", "restore_s"), ("restore_base_ms", "t_restore_ms", "restore_ms"))
            obs_s = _extract_seconds(entry, ("obs_s", "t_obs_s", "dwell_s"), ("obs_ms", "t_obs_ms", "dwell_ms"))
            measured_total_s = _extract_seconds(
                entry,
                ("measured_total_s", "t_total_s", "total_s"),
                ("measured_total_ms", "t_total_ms", "total_ms"),
            )
            measured_overhead_s = _extract_seconds(
                entry,
                ("measured_overhead_s", "overhead_s"),
                ("measured_overhead_ms", "overhead_ms"),
            )
            settle_s = _extract_seconds(entry, ("channel_settle_s",), ("channel_settle_ms",))
            same_setup_s = _extract_seconds(entry, ("same_slot_setup_s",), ("same_slot_setup_ms",))
            same_restore_s = _extract_seconds(entry, ("same_slot_restore_s",), ("same_slot_restore_ms",))

            setup_frac_raw = entry.get("setup_fraction", 0.5)
            setup_frac = float(setup_frac_raw)
            if not (0.0 <= setup_frac <= 1.0):
                raise ValueError(f"{mod}.setup_fraction must be in [0, 1], got {setup_frac_raw!r}")

            has_total_spec = (measured_total_s is not None) or (measured_overhead_s is not None)
            if measured_total_s is not None and obs_s is not None:
                derived_ov = measured_total_s - obs_s
                if derived_ov < -1e-6:
                    raise ValueError(
                        f"{mod}.measured_total_s ({measured_total_s:.6f}) < obs_s ({obs_s:.6f})"
                    )
                derived_ov = max(0.0, derived_ov)
                if measured_overhead_s is not None and abs(measured_overhead_s - derived_ov) > 0.002:
                    raise ValueError(
                        f"{mod}.measured_overhead_s ({measured_overhead_s:.6f}) disagrees with "
                        f"measured_total_s - obs_s ({derived_ov:.6f})"
                    )
                measured_overhead_s = derived_ov
            elif measured_total_s is not None and measured_overhead_s is None:
                if setup_s is not None and restore_s is not None:
                    # Caller supplied total alongside explicit setup & restore.
                    if (setup_s + restore_s) <= measured_total_s + 0.002:
                        measured_overhead_s = setup_s + restore_s
                        obs_s = max(0.0, measured_total_s - measured_overhead_s)
                    else:
                        raise ValueError(
                            f"{mod}: setup_s + restore_s ({setup_s + restore_s:.6f}) exceeds "
                            f"measured_total_s ({measured_total_s:.6f})"
                        )
                else:
                    # Total represents round-trip command overhead when obs_s is omitted.
                    obs_s = 0.0
                    measured_overhead_s = measured_total_s
            elif measured_overhead_s is not None and measured_total_s is None:
                measured_total_s = measured_overhead_s + (obs_s or 0.0)

            split_raw = entry.get("split_provenance")
            if split_raw is not None:
                split_prov = str(split_raw).strip().lower()
                if split_prov not in VALID_SPLIT_PROVENANCE:
                    raise ValueError(
                        f"modality {mod!r} split_provenance must be one of "
                        f"{VALID_SPLIT_PROVENANCE}, got {split_raw!r}"
                    )
            elif total_prov == "modeled":
                split_prov = "modeled"
            elif has_total_spec:
                split_prov = "estimated_from_total"
            else:
                split_prov = "measured"

            if total_prov == "modeled" and split_prov == "measured":
                raise ValueError(
                    f"modality {mod!r} cannot have split_provenance='measured' when "
                    "total_overhead_provenance='modeled'"
                )

            if measured_overhead_s is not None:
                if setup_s is None and restore_s is None:
                    setup_s = round(measured_overhead_s * setup_frac, 6)
                    restore_s = round(max(0.0, measured_overhead_s - setup_s), 6)
                elif setup_s is not None and restore_s is None:
                    if setup_s > measured_overhead_s + 1e-6:
                        raise ValueError(
                            f"{mod}.setup_s ({setup_s:.6f}) exceeds measured_overhead_s ({measured_overhead_s:.6f})"
                        )
                    restore_s = round(max(0.0, measured_overhead_s - setup_s), 6)
                elif setup_s is None and restore_s is not None:
                    if restore_s > measured_overhead_s + 1e-6:
                        raise ValueError(
                            f"{mod}.restore_s ({restore_s:.6f}) exceeds measured_overhead_s ({measured_overhead_s:.6f})"
                        )
                    setup_s = round(max(0.0, measured_overhead_s - restore_s), 6)
                else:
                    # Both setup_s and restore_s supplied: reconcile against measured_overhead_s.
                    sum_sr = setup_s + restore_s
                    settle_chk = settle_s or 0.0
                    if (
                        abs(sum_sr - measured_overhead_s) > 0.002
                        and abs((sum_sr + settle_chk) - measured_overhead_s) > 0.002
                    ):
                        raise ValueError(
                            f"{mod}: setup_s + restore_s ({sum_sr:.6f}s) does not match "
                            f"measured_overhead_s ({measured_overhead_s:.6f}s)"
                        )
            elif setup_s is not None and restore_s is not None:
                measured_overhead_s = round(setup_s + restore_s, 6)

            default_split_note = ""
            if split_prov == "estimated_from_total" and measured_overhead_s is not None:
                pct_setup = int(round(100.0 * (setup_s / measured_overhead_s))) if measured_overhead_s > 0.0 else 50
                pct_rest = 100 - pct_setup
                if obs_s is not None and obs_s > 0.0 and measured_total_s is not None:
                    default_split_note = (
                        f"Exact measured total {measured_total_s * 1000.0:.2f} ms "
                        f"(obs {obs_s * 1000.0:.2f} ms, overhead {measured_overhead_s * 1000.0:.2f} ms); "
                        f"{pct_setup}/{pct_rest} setup/restore split estimated_from_total without sub-ms split probes."
                    )
                else:
                    default_split_note = (
                        f"Exact measured overhead {measured_overhead_s * 1000.0:.2f} ms; "
                        f"{pct_setup}/{pct_rest} setup/restore split estimated_from_total without sub-ms split probes."
                    )
            elif split_prov == "measured":
                default_split_note = "Setup and restore timings supplied from direct split measurement."
            else:
                default_split_note = "Modeled timing parameters (not directly measured on live hardware)."

            upd: dict[str, Any] = {
                "provenance": total_prov,
                "total_overhead_provenance": total_prov,
                "total_provenance": total_prov,
                "split_provenance": split_prov,
                "calibration_status": str(
                    entry.get("calibration_status")
                    or ("measured_calibration_json" if total_prov == "measured" else "modeled_calibration_json")
                ),
                "measured_total_s": round(measured_total_s, 6) if measured_total_s is not None else None,
                "measured_overhead_s": round(measured_overhead_s, 6) if measured_overhead_s is not None else None,
                "obs_s": round(obs_s, 6) if obs_s is not None else None,
                "split_note": str(entry.get("split_note") or default_split_note),
                "source": str(entry.get("source") or top_source),
            }
            if "rf_chain" in entry and entry["rf_chain"]:
                upd["rf_chain"] = str(entry["rf_chain"])
            if setup_s is not None:
                upd["setup_base_s"] = setup_s
                upd["setup_s"] = setup_s
            if restore_s is not None:
                upd["restore_base_s"] = restore_s
                upd["restore_s"] = restore_s

            # When loaded from round-trip measured_total_s/measured_overhead_s without an
            # explicit channel_settle_s, avoid silently adding Flipper's 300 ms channel
            # settle or synthetic UART tails on top of the exact measured round-trip total.
            includes_rt = entry.get("includes_roundtrip_overhead")
            if includes_rt is None:
                includes_rt = bool(has_total_spec and settle_s is None)
            upd["includes_roundtrip_overhead"] = bool(includes_rt)

            if settle_s is not None:
                upd["channel_settle_s"] = settle_s
            elif mod == "wifi" and upd["includes_roundtrip_overhead"]:
                upd["channel_settle_s"] = 0.0

            if same_setup_s is not None:
                upd["same_slot_setup_s"] = same_setup_s
            if same_restore_s is not None:
                upd["same_slot_restore_s"] = same_restore_s

            for p_key in ("power_active_w", "power_overhead_w"):
                if p_key in entry and entry[p_key] is not None:
                    pval = float(entry[p_key])
                    if pval <= 0.0:
                        raise ValueError(f"{mod}.{p_key} must be > 0, got {pval}")
                    upd[p_key] = pval

            if "default_samples" in entry and entry["default_samples"] is not None:
                ds = int(entry["default_samples"])
                if ds <= 0:
                    raise ValueError(f"{mod}.default_samples must be > 0, got {ds}")
                upd["default_samples"] = ds

            # Support direct effective B/s or measured transfer duration for 115200 / 1 Mbaud.
            default_burst_bytes = int(entry.get("bytes_per_burst") or (int(upd.get("default_samples", 16380)) * 2 + 140))
            for baud_int, bps_key, t_s_key, t_ms_key in (
                (115200, "uart_115200_effective_Bps", "transfer_115200_s", "transfer_115200_ms"),
                (1_000_000, "uart_1mbaud_effective_Bps", "transfer_1mbaud_s", "transfer_1mbaud_ms"),
            ):
                if bps_key in entry and entry[bps_key] is not None:
                    rate = float(entry[bps_key])
                    if rate <= 0.0:
                        raise ValueError(f"{mod}.{bps_key} must be > 0, got {rate}")
                    upd[bps_key] = rate
                    uart_rates[baud_int] = rate
                else:
                    tx_s = _extract_seconds(entry, (t_s_key,), (t_ms_key,))
                    if tx_s is not None:
                        if tx_s <= 0.0:
                            raise ValueError(f"{mod}.{t_s_key} must be > 0, got {tx_s}")
                        rate = float(default_burst_bytes) / tx_s
                        upd[bps_key] = round(rate, 2)
                        uart_rates[baud_int] = round(rate, 2)

            mod_overrides[mod] = upd

        return cls(
            modality_params=mod_overrides,
            uart_effective_bps=uart_rates or None,
            calibration_source=top_source,
        )

    @classmethod
    def from_calibration_json(cls, path: str | Path) -> HardwareResourceModel:
        """Load measured/modeled hardware timings & UART rates from a JSON file."""
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"calibration JSON not found: {p}")
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls.from_calibration_dict(data, source_label=p.as_posix())

    def provenance_table(self) -> dict[str, dict[str, Any]]:
        """Return per-modality parameter, ``total_provenance``, and ``split_provenance`` table."""
        out: dict[str, dict[str, Any]] = {}
        for mod in MODALITIES:
            p = dict(self._modality_params[mod])
            total_p = str(p.get("total_overhead_provenance") or p.get("provenance") or "modeled")
            split_p = str(p.get("split_provenance") or ("modeled" if total_p == "modeled" else "measured"))
            p["provenance"] = total_p
            p["total_overhead_provenance"] = total_p
            p["total_provenance"] = total_p
            p["split_provenance"] = split_p
            p["setup_s"] = float(p.get("setup_s", p.get("setup_base_s", 0.0)))
            p["restore_s"] = float(p.get("restore_s", p.get("restore_base_s", 0.0)))
            p.setdefault("measured_total_s", None)
            p.setdefault("measured_overhead_s", None)
            p.setdefault("obs_s", None)
            p.setdefault("split_note", "")
            out[mod] = p
        return out

    def modality_provenance(self, modality: str) -> str:
        """Return total overhead provenance (``'measured'`` or ``'modeled'``) for ``modality``."""
        if modality not in self._modality_params:
            raise ValueError(f"unsupported modality {modality!r}")
        return str(self._modality_params[modality]["total_overhead_provenance"])

    def modality_total_provenance(self, modality: str) -> str:
        """Return ``total_overhead_provenance`` (``'measured'`` or ``'modeled'``) for ``modality``."""
        return self.modality_provenance(modality)

    def modality_split_provenance(self, modality: str) -> str:
        """Return ``split_provenance`` (``'measured'``, ``'estimated_from_total'``, or ``'modeled'``)."""
        if modality not in self._modality_params:
            raise ValueError(f"unsupported modality {modality!r}")
        return str(self._modality_params[modality]["split_provenance"])

    def to_calibration_dict(self) -> dict[str, Any]:
        """Serialize the active calibrated model with explicit total & split provenance."""
        return {
            "schema": "fg-hw-calibration-v2",
            "source": self.calibration_source or "built_in_s3_m26_develop_defaults",
            "uart_effective_Bps": {str(k): v for k, v in sorted(self._uart_effective_bps.items())},
            "modalities": self.provenance_table(),
        }

    def effective_uart_bytes_per_s(self, baud: int) -> float:
        if baud in self._uart_effective_bps:
            return self._uart_effective_bps[baud]
        # 8N1 = 10 bits/byte with ~6.5% protocol framing & host pacing overhead.
        return max(100.0, baud * 0.0935)

    def estimate_cost(
        self,
        task: ObsTask,
        *,
        prev_task: ObsTask | None = None,
        allow_same_slot_fastpath: bool = True,
        uart_baud_override: int | None = None,
    ) -> ResourceCost:
        """Compute (t_setup_s, t_obs_s, t_restore_s, bytes_out, energy_j) for ``task``."""
        t_obs = float(task.duration_s)
        if self._symmetric_override is not None:
            t_setup = self._symmetric_override["setup_s"]
            t_restore = self._symmetric_override["restore_s"]
            bytes_out = int(self._symmetric_override["bytes_out"])
            energy_j = (
                self._symmetric_override["power_active_w"] * t_obs
                + self._symmetric_override["power_overhead_w"] * (t_setup + t_restore)
            )
            return ResourceCost(
                t_setup_s=t_setup,
                t_obs_s=t_obs,
                t_restore_s=t_restore,
                bytes_out=bytes_out,
                energy_j=energy_j,
            )

        baud = uart_baud_override if uart_baud_override is not None else task.uart_baud
        uart_bps = self.effective_uart_bytes_per_s(baud)
        same_slot = (
            allow_same_slot_fastpath
            and prev_task is not None
            and prev_task.modality == task.modality
            and abs(prev_task.freq_mhz - task.freq_mhz) < 1e-6
        )
        same_modality = (
            allow_same_slot_fastpath
            and prev_task is not None
            and prev_task.modality == task.modality
        )

        prov = self._modality_params[task.modality]
        includes_rt = bool(prov.get("includes_roundtrip_overhead", False))

        if task.modality == "wifi":
            if same_slot:
                t_setup = float(prov.get("same_slot_setup_s", 0.0020))
                t_restore = float(prov.get("same_slot_restore_s", 0.0010))
            elif same_modality:
                # Switching Wi-Fi channel requires channel settle (app_config.h).
                t_setup = (
                    float(prov["setup_base_s"])
                    if includes_rt
                    else float(prov.get("channel_settle_s", 0.300))
                )
                t_restore = float(prov["restore_base_s"])
            else:
                t_setup = float(prov["setup_base_s"]) + float(prov.get("channel_settle_s", 0.300))
                t_restore = float(prov["restore_base_s"])
            bytes_out = int(round(128 + 320.0 * t_obs))
            if not includes_rt:
                t_restore += min(0.05, bytes_out / uart_bps * 0.15)
        elif task.modality == "ble":
            if same_slot:
                t_setup = float(prov.get("same_slot_setup_s", 0.0080))
                t_restore = float(prov.get("same_slot_restore_s", 0.0040))
            else:
                t_setup = float(prov["setup_base_s"])
                t_restore = float(prov["restore_base_s"])
            bytes_out = int(round(96 + 180.0 * t_obs))
            if not includes_rt:
                t_restore += min(0.04, bytes_out / uart_bps * 0.10)
        elif task.modality == "sdr_iq":
            samples = task.samples if task.samples > 0 else int(prov.get("default_samples", 16380))
            bytes_out = samples * 2 + 140  # IQ8 payload + USDR_CAP_HDR/END framing
            t_setup = float(prov.get("same_slot_setup_s", 0.0012)) if same_slot else float(prov["setup_base_s"])
            transfer_s = bytes_out / uart_bps
            base_rest = float(prov.get("same_slot_restore_s", prov["restore_base_s"])) if same_slot else float(prov["restore_base_s"])
            t_restore = base_rest + transfer_s
        elif task.modality == "cellular":
            t_setup = float(prov.get("same_slot_setup_s", 0.0015)) if same_slot else float(prov["setup_base_s"])
            if task.samples > 0:
                bytes_out = task.samples * 2 + 180
                transfer_s = bytes_out / uart_bps
            else:
                bytes_out = 240  # Compact CELL_SUM telemetry summary
                transfer_s = 0.0 if includes_rt else (bytes_out / uart_bps)
            base_rest = float(prov.get("same_slot_restore_s", prov["restore_base_s"])) if same_slot else float(prov["restore_base_s"])
            t_restore = base_rest + transfer_s
        elif task.modality == "subghz":
            # Local Flipper CC1101 path: zero ESP32 UART bottleneck.
            t_setup = float(prov.get("same_slot_setup_s", 0.0010)) if same_slot else float(prov["setup_base_s"])
            t_restore = float(prov.get("same_slot_restore_s", prov["restore_base_s"])) if same_slot else float(prov["restore_base_s"])
            approx_bins = max(1, int(round(t_obs / 0.011)))
            bytes_out = 160 + approx_bins * 48
        else:
            raise ValueError(f"unhandled modality: {task.modality!r}")

        p_act = float(prov["power_active_w"])
        p_ov = float(prov["power_overhead_w"])
        energy_j = p_act * t_obs + p_ov * (t_setup + t_restore)
        return ResourceCost(
            t_setup_s=t_setup,
            t_obs_s=t_obs,
            t_restore_s=t_restore,
            bytes_out=bytes_out,
            energy_j=energy_j,
        )


def jain_fairness_index(values: list[float] | tuple[float, ...]) -> float:
    """Compute Jain's fairness index J(x) = (sum x_i)^2 / (N * sum x_i^2) in [0, 1]."""
    n = len(values)
    if n == 0:
        return 0.0
    xs = [max(0.0, float(v)) for v in values]
    s1 = sum(xs)
    s2 = sum(v * v for v in xs)
    if s1 <= 0.0 or s2 <= 0.0:
        return 0.0
    return min(1.0, max(0.0, (s1 * s1) / (float(n) * s2)))


def _binary_entropy_bits(p: float) -> float:
    if p <= 0.0 or p >= 1.0:
        return 0.0
    return -(p * math.log2(p) + (1.0 - p) * math.log2(1.0 - p))


def expected_beta_entropy_reduction(alpha: float, beta: float) -> float:
    """Exact expected reduction in predictive Bernoulli entropy from one valid observation."""
    n = alpha + beta
    if n <= 0.0:
        return 0.0
    p_hat = alpha / n
    h_now = _binary_entropy_bits(p_hat)
    h_if_sig = _binary_entropy_bits((alpha + 1.0) / (n + 1.0))
    h_if_quiet = _binary_entropy_bits(alpha / (n + 1.0))
    expected_post = p_hat * h_if_sig + (1.0 - p_hat) * h_if_quiet
    return max(0.0, h_now - expected_post)


@dataclass
class TaskBelief:
    """Per-task online belief preserving the 3-state observation distinction."""

    task_id: str
    modality: str
    alpha: float = 1.0
    beta: float = 1.0
    ewma_discovery: float = 0.35
    valid_visits: int = 0
    signal_visits: int = 0
    no_signal_visits: int = 0
    invalid_visits: int = 0
    fault_streak: int = 0
    last_valid_end_s: float | None = None
    last_attempt_end_s: float | None = None
    last_state: ObsState = ObsState.UNSAMPLED
    valid_obs_time_s: float = 0.0
    total_wall_time_s: float = 0.0
    seen_entities: int = 0

    def apply_staleness_decay(self, now_s: float, half_life_s: float = 45.0) -> tuple[float, float]:
        """Return effective (alpha, beta) decayed gently toward Beta(1,1) for non-stationarity."""
        if self.last_valid_end_s is None or half_life_s <= 0.0:
            return self.alpha, self.beta
        age_s = max(0.0, now_s - self.last_valid_end_s)
        gamma = 0.5 ** (age_s / half_life_s)
        eff_a = 1.0 + (self.alpha - 1.0) * gamma
        eff_b = 1.0 + (self.beta - 1.0) * gamma
        return eff_a, eff_b

    def predicted_delta_i(
        self,
        now_s: float,
        *,
        total_valid_visits: int,
        explore_c: float = 0.55,
        epistemic_scale: float = 4.5,
        half_life_s: float = 45.0,
        include_ucb: bool = True,
        modality_weight: float | None = None,
    ) -> float:
        """Compute E[Delta I(a)] combining normalized discovery, epistemic gain, and UCB."""
        eff_a, eff_b = self.apply_staleness_decay(now_s, half_life_s=half_life_s)
        epistemic_gain = epistemic_scale * expected_beta_entropy_reduction(eff_a, eff_b)
        weight = MODALITY_VALUE_WEIGHTS[self.modality] if modality_weight is None else float(modality_weight)

        if self.valid_visits == 0:
            base_disc = 0.50 * weight
        else:
            # Mild staleness recovery toward neutral prior allows fast re-discovery after shifts.
            age_s = max(0.0, now_s - (self.last_valid_end_s or 0.0))
            freshness = 1.0 - (0.5 ** (age_s / max(half_life_s, 1.0)))
            base_disc = (1.0 - 0.35 * freshness) * self.ewma_discovery + (0.35 * freshness) * (0.45 * weight)

        expected_di = base_disc + epistemic_gain
        if include_ucb:
            ucb_term = explore_c * math.sqrt(
                math.log(total_valid_visits + 2.0) / float(self.valid_visits + 1)
            )
            expected_di += ucb_term

        # Fault backoff for consecutive INVALID_DATA without altering signal/no_signal belief.
        if self.fault_streak > 0:
            expected_di /= 1.0 + 0.75 * float(self.fault_streak)
        return max(0.0, expected_di)

    def update(
        self,
        obs_state: ObsState,
        *,
        realized_discovery: float,
        cost: ResourceCost,
        end_s: float,
        novel_entities: int = 0,
        ewma_decay: float = 0.70,
        epistemic_scale: float = 4.5,
        half_life_s: float = 45.0,
    ) -> float:
        """Update belief from one outcome and return realized Delta I.

        Strict 3-state invariant:
        - ``INVALID_DATA`` never increments ``no_signal_visits`` or ``beta``,
          never lowers ``ewma_discovery``, and returns ``0.0`` realized Delta I.
        - ``UNSAMPLED`` is not an executed observation and raises ``ValueError``.
        """
        if obs_state == ObsState.UNSAMPLED:
            raise ValueError("cannot update belief with UNSAMPLED as an executed outcome")

        self.total_wall_time_s += cost.total_time_s
        self.last_attempt_end_s = end_s
        self.last_state = obs_state

        if obs_state == ObsState.INVALID_DATA:
            self.invalid_visits += 1
            self.fault_streak += 1
            return 0.0

        # Valid observation (OBSERVED_SIGNAL or OBSERVED_NO_SIGNAL).
        eff_a, eff_b = self.apply_staleness_decay(end_s, half_life_s=half_life_s)
        epistemic_realized = epistemic_scale * expected_beta_entropy_reduction(eff_a, eff_b)

        self.fault_streak = 0
        self.valid_visits += 1
        self.valid_obs_time_s += cost.t_obs_s
        self.last_valid_end_s = end_s

        if obs_state == ObsState.OBSERVED_SIGNAL:
            self.signal_visits += 1
            self.alpha = eff_a + 1.0
            self.beta = eff_b
            self.seen_entities += max(0, novel_entities)
            disc_value = max(0.0, realized_discovery)
        else:
            # OBSERVED_NO_SIGNAL: genuine quiet observation.
            self.no_signal_visits += 1
            self.alpha = eff_a
            self.beta = eff_b + 1.0
            disc_value = 0.0

        if self.valid_visits == 1:
            self.ewma_discovery = disc_value
        else:
            self.ewma_discovery = ewma_decay * self.ewma_discovery + (1.0 - ewma_decay) * disc_value

        return disc_value + epistemic_realized


@dataclass(frozen=True)
class ObservationOutcome:
    """Result returned by an environment trace for one task execution."""

    obs_state: ObsState
    signal_events: int
    novel_entities: int
    realized_discovery: float
    fault_reason: str | None = None


@dataclass(frozen=True)
class DecisionRecord:
    """Complete per-step decision ledger entry."""

    step: int
    timestamp_s: float
    policy: str
    chosen_task_id: str
    chosen_modality: str
    chosen_freq_mhz: float
    chosen_bandwidth_mhz: float
    chosen_duration_s: float
    candidate_scores: dict[str, float]
    predicted_delta_i: float
    predicted_j: float
    rationale: str
    cost: ResourceCost
    obs_state: str
    fault_reason: str | None
    realized_delta_i: float
    deadline_met: bool | None
    signal_events: int
    novel_entities: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "timestamp_s": round(self.timestamp_s, 6),
            "policy": self.policy,
            "chosen": {
                "task_id": self.chosen_task_id,
                "modality": self.chosen_modality,
                "freq_mhz": self.chosen_freq_mhz,
                "bandwidth_mhz": self.chosen_bandwidth_mhz,
                "duration_s": self.chosen_duration_s,
            },
            "candidate_scores": {k: round(v, 6) for k, v in self.candidate_scores.items()},
            "predicted_delta_i": round(self.predicted_delta_i, 6),
            "predicted_j": round(self.predicted_j, 6),
            "rationale": self.rationale,
            "cost": self.cost.to_dict(),
            "obs_state": self.obs_state,
            "fault_reason": self.fault_reason,
            "realized_delta_i": round(self.realized_delta_i, 6),
            "deadline_met": self.deadline_met,
            "signal_events": self.signal_events,
            "novel_entities": self.novel_entities,
        }


@dataclass(frozen=True)
class LatentBandProfile:
    """Latent synthetic RF activity profile for one task across regimes."""

    task_id: str
    signal_prob_phases: tuple[float, float, float]  # 3 temporal phases across [0, T]
    event_rate_hz: float
    novelty_pool: int
    fault_prob: float = 0.02
    fault_kind: str = "crc_fail"


class EnvironmentTrace:
    """Deterministic, policy-independent synthetic multi-protocol RF trace.

    All policies evaluated on the same ``(regime, seed)`` query the exact same
    time-bucketed latent RF world, enabling paired comparisons without policy
    PRNG drift.
    """

    def __init__(
        self,
        regime: str,
        seed: int,
        *,
        duration_s: float = 120.0,
        bucket_s: float = 0.5,
    ) -> None:
        if regime not in REGIMES:
            raise ValueError(f"unknown regime {regime!r}; expected one of {REGIMES}")
        self.regime = regime
        self.seed = seed
        self.duration_s = duration_s
        self.bucket_s = bucket_s
        self.tasks, self.profiles, self.budget = self._build_scenario(regime, seed, duration_s)
        self._profile_by_id = {p.task_id: p for p in self.profiles}
        self.modality_weights: dict[str, float] = (
            {m: 1.0 for m in MODALITIES}
            if regime == "uniform_matched_overhead"
            else dict(MODALITY_VALUE_WEIGHTS)
        )
        self.default_resource_model: HardwareResourceModel | None = (
            HardwareResourceModel.matched_symmetric()
            if regime == "uniform_matched_overhead"
            else None
        )
        # Pre-generate deterministic fault injection windows for non-stationary/BW regimes.
        self._fault_windows = self._build_fault_windows(regime, seed, duration_s)

    @staticmethod
    def _build_fault_windows(
        regime: str, seed: int, duration_s: float
    ) -> dict[str, list[tuple[float, float, str]]]:
        rng = random.Random(seed * 7919 + 13)
        windows: dict[str, list[tuple[float, float, str]]] = {}
        if regime == "nonstationary_bursty":
            t1 = duration_s * rng.uniform(0.22, 0.32)
            t2 = duration_s * rng.uniform(0.60, 0.72)
            windows["sdr_iq_2437"] = [(t1, t1 + 8.0, "crc_fail")]
            windows["wifi_ch6"] = [(t2, t2 + 6.0, "uart_drop")]
            windows["subghz_433"] = [(duration_s * 0.48, duration_s * 0.48 + 4.0, "adc_clipped")]
        elif regime == "bandwidth_constrained":
            t1 = duration_s * rng.uniform(0.30, 0.45)
            windows["sdr_iq_2437"] = [(t1, t1 + 10.0, "uart_drop")]
            windows["sdr_iq_2140"] = [(duration_s * 0.65, duration_s * 0.65 + 8.0, "crc_fail")]
        return windows

    @staticmethod
    def _build_scenario(
        regime: str, seed: int, duration_s: float
    ) -> tuple[list[ObsTask], list[LatentBandProfile], ResourceBudget]:
        rng = random.Random(seed * 4099 + 101)
        uart_baud = 115200 if regime == "bandwidth_constrained" else 1_000_000

        if regime in ("uniform_control", "uniform_matched_overhead"):
            # uniform_control: identical dwell/RF activity under REAL heterogeneous S3/CC1101 switching costs & modality weights.
            # uniform_matched_overhead: identical dwell/RF activity AND matched symmetric overhead & unit weights (true zero-gain negative control).
            tasks = [
                ObsTask("wifi_ch6", "wifi", 2437.0, 20.0, 0.50, deadline_s=10.0, uart_baud=1_000_000),
                ObsTask("ble_adv", "ble", 2402.0, 2.0, 0.50, deadline_s=10.0, uart_baud=1_000_000),
                ObsTask("sdr_iq_2437", "sdr_iq", 2437.0, 16.0, 0.50, deadline_s=10.0, samples=2048, uart_baud=1_000_000),
                ObsTask("cell_lte_b1", "cellular", 2140.0, 10.0, 0.50, deadline_s=10.0, uart_baud=1_000_000),
                ObsTask("subghz_433", "subghz", 433.92, 0.25, 0.50, deadline_s=10.0, uart_baud=1_000_000),
            ]
            profiles = [
                LatentBandProfile(t.task_id, (0.50, 0.50, 0.50), event_rate_hz=4.0, novelty_pool=25, fault_prob=0.02)
                for t in tasks
            ]
            budget = ResourceBudget(max_time_s=duration_s)
            return tasks, profiles, budget

        # Heterogeneous 8-task multi-protocol mission spanning all 5 modalities.
        tasks = [
            ObsTask("wifi_ch1", "wifi", 2412.0, 20.0, 0.80, deadline_s=12.0, uart_baud=uart_baud, label="Wi-Fi ch1"),
            ObsTask("wifi_ch6", "wifi", 2437.0, 20.0, 0.80, deadline_s=10.0, uart_baud=uart_baud, label="Wi-Fi ch6"),
            ObsTask("wifi_ch11", "wifi", 2462.0, 20.0, 0.80, deadline_s=16.0, uart_baud=uart_baud, label="Wi-Fi ch11"),
            ObsTask("ble_adv", "ble", 2402.0, 2.0, 0.60, deadline_s=12.0, uart_baud=uart_baud, label="BLE Adv"),
            ObsTask(
                "sdr_iq_2437",
                "sdr_iq",
                2437.0,
                16.0,
                0.05,
                deadline_s=14.0,
                samples=16380,
                uart_baud=uart_baud,
                label="SDR IQ 2437",
            ),
            ObsTask(
                "sdr_iq_2140",
                "sdr_iq",
                2140.0,
                16.0,
                0.05,
                deadline_s=20.0,
                samples=16380,
                uart_baud=uart_baud,
                label="SDR IQ 2140",
            ),
            ObsTask(
                "cell_lte_b1",
                "cellular",
                2140.0,
                10.0,
                0.42,
                deadline_s=18.0,
                uart_baud=uart_baud,
                label="LTE B1 Scan",
            ),
            ObsTask(
                "subghz_433",
                "subghz",
                433.92,
                1.74,
                0.35,
                deadline_s=9.0,
                uart_baud=uart_baud,
                label="Sub-GHz 433 ISM",
            ),
            ObsTask(
                "subghz_868",
                "subghz",
                868.30,
                0.60,
                0.28,
                deadline_s=14.0,
                uart_baud=uart_baud,
                label="Sub-GHz 868 EU",
            ),
        ]

        if regime == "stationary":
            raw_profiles = [
                ("wifi_ch1", (0.25, 0.25, 0.25), 2.0, 12, 0.02, "uart_drop"),
                ("wifi_ch6", (0.85, 0.85, 0.85), 11.0, 45, 0.02, "uart_drop"),
                ("wifi_ch11", (0.10, 0.10, 0.10), 1.0, 6, 0.02, "uart_drop"),
                ("ble_adv", (0.78, 0.78, 0.78), 16.0, 40, 0.02, "parser_error"),
                ("sdr_iq_2437", (0.72, 0.72, 0.72), 8.0, 28, 0.03, "crc_fail"),
                ("sdr_iq_2140", (0.08, 0.08, 0.08), 0.8, 5, 0.03, "crc_fail"),
                ("cell_lte_b1", (0.65, 0.65, 0.65), 4.0, 24, 0.02, "crc_fail"),
                ("subghz_433", (0.88, 0.88, 0.88), 10.0, 38, 0.01, "adc_clipped"),
                ("subghz_868", (0.18, 0.18, 0.18), 1.5, 8, 0.01, "adc_clipped"),
            ]
            budget = ResourceBudget(max_time_s=duration_s, max_energy_j=80.0)
        elif regime == "nonstationary_bursty":
            # Sharp mid-run regime shifts: hotspots migrate across bands between phases!
            raw_profiles = [
                ("wifi_ch1", (0.15, 0.88, 0.20), 9.5, 36, 0.03, "uart_drop"),
                ("wifi_ch6", (0.90, 0.15, 0.25), 10.0, 36, 0.03, "uart_drop"),
                ("wifi_ch11", (0.10, 0.12, 0.85), 8.5, 34, 0.03, "uart_drop"),
                ("ble_adv", (0.75, 0.30, 0.82), 14.0, 35, 0.03, "parser_error"),
                ("sdr_iq_2437", (0.80, 0.20, 0.65), 7.5, 25, 0.05, "crc_fail"),
                ("sdr_iq_2140", (0.10, 0.78, 0.12), 6.0, 22, 0.05, "crc_fail"),
                ("cell_lte_b1", (0.30, 0.85, 0.75), 5.0, 26, 0.04, "crc_fail"),
                ("subghz_433", (0.92, 0.18, 0.85), 11.0, 40, 0.02, "adc_clipped"),
                ("subghz_868", (0.12, 0.90, 0.22), 9.0, 34, 0.02, "adc_clipped"),
            ]
            budget = ResourceBudget(max_time_s=duration_s, max_energy_j=80.0)
        else:  # bandwidth_constrained
            # 115200 baud UART + hard bytes & energy cap.
            raw_profiles = [
                ("wifi_ch1", (0.35, 0.35, 0.35), 3.0, 18, 0.03, "uart_drop"),
                ("wifi_ch6", (0.85, 0.85, 0.85), 10.5, 42, 0.03, "uart_drop"),
                ("wifi_ch11", (0.15, 0.15, 0.15), 1.5, 8, 0.03, "uart_drop"),
                ("ble_adv", (0.80, 0.80, 0.80), 15.0, 38, 0.02, "parser_error"),
                ("sdr_iq_2437", (0.75, 0.75, 0.75), 7.0, 24, 0.06, "crc_fail"),
                ("sdr_iq_2140", (0.15, 0.15, 0.15), 1.0, 6, 0.06, "crc_fail"),
                ("cell_lte_b1", (0.72, 0.72, 0.72), 4.5, 25, 0.03, "crc_fail"),
                ("subghz_433", (0.88, 0.88, 0.88), 10.5, 38, 0.01, "adc_clipped"),
                ("subghz_868", (0.65, 0.65, 0.65), 6.5, 26, 0.01, "adc_clipped"),
            ]
            budget = ResourceBudget(
                max_time_s=duration_s,
                max_energy_j=55.0,
                max_bytes_out=450_000,
                uart_baud_override=115200,
            )

        profiles: list[LatentBandProfile] = []
        for tid, probs, rate, pool, fp, fk in raw_profiles:
            jitter = 1.0 + rng.uniform(-0.10, 0.10)
            p_jit = tuple(max(0.02, min(0.98, p * jitter)) for p in probs)
            profiles.append(
                LatentBandProfile(
                    task_id=tid,
                    signal_prob_phases=(p_jit[0], p_jit[1], p_jit[2]),
                    event_rate_hz=round(rate * jitter, 3),
                    novelty_pool=pool,
                    fault_prob=fp,
                    fault_kind=fk,
                )
            )
        return tasks, profiles, budget

    def observe(
        self,
        task: ObsTask,
        start_s: float,
        end_s: float,
        *,
        seen_entities: int,
    ) -> ObservationOutcome:
        """Query deterministic latent RF observation for ``task`` in ``[start_s, end_s]``."""
        prof = self._profile_by_id[task.task_id]
        mid_s = 0.5 * (start_s + end_s)
        bucket = int(mid_s / self.bucket_s)

        # Deterministic per-(seed, task, bucket) PRNG so every policy sees the same world.
        key_seed = (
            self.seed * 1_000_003
            + sum((i + 1) * ord(ch) for i, ch in enumerate(task.task_id)) * 97
            + bucket * 31
        )
        rng = random.Random(key_seed)

        # 1. Explicit fault windows (e.g., burst UART drop / CRC failure / clipping).
        for f_lo, f_hi, f_reason in self._fault_windows.get(task.task_id, ()):
            if f_lo <= mid_s <= f_hi:
                return ObservationOutcome(
                    obs_state=ObsState.INVALID_DATA,
                    signal_events=0,
                    novel_entities=0,
                    realized_discovery=0.0,
                    fault_reason=f_reason,
                )

        # 2. Stochastic baseline fault rate.
        if rng.random() < prof.fault_prob:
            return ObservationOutcome(
                obs_state=ObsState.INVALID_DATA,
                signal_events=0,
                novel_entities=0,
                realized_discovery=0.0,
                fault_reason=prof.fault_kind,
            )

        # 3. Determine active temporal phase [0, 1, 2].
        phase_idx = min(2, max(0, int(3.0 * mid_s / max(self.duration_s, 1e-6))))
        p_sig = prof.signal_prob_phases[phase_idx]
        if rng.random() >= p_sig:
            return ObservationOutcome(
                obs_state=ObsState.OBSERVED_NO_SIGNAL,
                signal_events=0,
                novel_entities=0,
                realized_discovery=0.0,
                fault_reason=None,
            )

        # 4. Signal present: sample event count and diminishing-returns novel discovery.
        lam = max(0.5, prof.event_rate_hz * max(task.duration_s, 0.05))
        # Bounded Poisson draw (stdlib-only).
        limit = math.exp(-min(lam, 30.0))
        k = 0
        prod = 1.0
        while prod > limit and k < 64:
            k += 1
            prod *= rng.random()
        events = max(1, k - 1)

        rem_frac = max(0.10, math.exp(-float(seen_entities) / max(float(prof.novelty_pool), 1.0)))
        novel = max(1, int(round(events * 0.35 * rem_frac)))
        weight = self.modality_weights[task.modality]
        # Normalized discovery score in (0, ~1.5 * weight].
        norm_disc = weight * (0.30 + 0.70 * rem_frac) * min(1.0, math.log1p(events) / math.log1p(10.0))
        return ObservationOutcome(
            obs_state=ObsState.OBSERVED_SIGNAL,
            signal_events=events,
            novel_entities=novel,
            realized_discovery=norm_disc,
            fault_reason=None,
        )


class WalkSurveyTraceAdapter:
    """Adapter that replays real exported Walk Survey JSONL or summary JSON files.

    Maps retained per-channel Walk Survey / FlipperGotchi window & outcome
    records into ``ObsTask`` candidates and per-window empirical outcomes while
    preserving the 3-state model (``failed`` / UART drop / parser error ->
    ``INVALID_DATA``, clean zero-event -> ``OBSERVED_NO_SIGNAL``, positive
    activity -> ``OBSERVED_SIGNAL``).
    """

    def __init__(
        self,
        source_path: Path,
        tasks: list[ObsTask],
        channel_outcomes: dict[str, list[ObservationOutcome]],
        *,
        duration_s: float,
        source_records_count: int,
    ) -> None:
        self.source_path = Path(source_path)
        self.tasks = tasks
        self.channel_outcomes = channel_outcomes
        self.duration_s = duration_s
        self.source_records_count = source_records_count
        self.budget = ResourceBudget(max_time_s=duration_s)
        self._cursor: dict[str, int] = {t.task_id: 0 for t in tasks}

    def reset(self) -> None:
        self._cursor = {t.task_id: 0 for t in self.tasks}

    def observe(
        self,
        task: ObsTask,
        start_s: float,
        end_s: float,
        *,
        seen_entities: int,
    ) -> ObservationOutcome:
        del start_s, end_s
        series = self.channel_outcomes.get(task.task_id, [])
        if not series:
            return ObservationOutcome(
                obs_state=ObsState.OBSERVED_NO_SIGNAL,
                signal_events=0,
                novel_entities=0,
                realized_discovery=0.0,
            )
        idx = self._cursor[task.task_id]
        self._cursor[task.task_id] = idx + 1
        base = series[idx % len(series)]
        if base.obs_state != ObsState.OBSERVED_SIGNAL:
            return base
        # Apply realistic repeat attenuation when replaying a finite trace past one cycle.
        decay = 1.0 / (1.0 + 0.08 * seen_entities)
        return ObservationOutcome(
            obs_state=base.obs_state,
            signal_events=base.signal_events,
            novel_entities=base.novel_entities if idx < len(series) else max(0, base.novel_entities // 2),
            realized_discovery=round(base.realized_discovery * decay, 6),
            fault_reason=None,
        )


def _wifi_channel_to_mhz(ch: int) -> float:
    if 1 <= ch <= 13:
        return 2407.0 + 5.0 * ch
    if ch == 14:
        return 2484.0
    return 2437.0


def load_walk_survey_trace(path: Path, *, budget_s: float | None = None) -> WalkSurveyTraceAdapter:
    """Load an exported Walk Survey directory, windows JSONL, or summary JSON."""
    p = Path(path)
    window_rows: list[dict[str, Any]] = []
    outcome_rows: list[dict[str, Any]] = []

    if p.is_file() and p.suffix.lower() == ".json":
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("windows"), list):
            window_rows.extend(r for r in data["windows"] if isinstance(r, dict))
        elif isinstance(data, dict) and isinstance(data.get("channels"), list):
            for ch_row in data["channels"]:
                if isinstance(ch_row, dict):
                    window_rows.append(
                        {
                            "ch": ch_row.get("channel", 6),
                            "dwell_s": ch_row.get("dwell_s", 5.0),
                            "beacons": ch_row.get("beacons", 0),
                            "new_aps": ch_row.get("new_aps", 0),
                            "aps_seen": ch_row.get("unique_aps", 0),
                        }
                    )
    elif p.is_file():
        for raw in p.read_text(encoding="utf-8", errors="replace").splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                rec = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(rec, dict):
                continue
            if rec.get("type") in ("window", "walk_window") or "ch" in rec:
                window_rows.append(rec)
            elif rec.get("type") == "outcome":
                outcome_rows.append(rec)
    elif p.is_dir():
        jsonl_files = sorted(p.rglob("*.jsonl"))
        for jf in jsonl_files:
            for raw in jf.read_text(encoding="utf-8", errors="replace").splitlines():
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    rec = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(rec, dict):
                    continue
                if rec.get("type") in ("window", "walk_window"):
                    window_rows.append(rec)
                elif rec.get("type") == "outcome":
                    outcome_rows.append(rec)
    else:
        raise FileNotFoundError(f"Walk Survey input not found: {p}")

    if not window_rows and not outcome_rows:
        raise ValueError(f"no Walk Survey window or outcome records found in {p}")

    # Group outcomes by Wi-Fi channel into deterministic replay queues.
    by_task: dict[str, list[ObservationOutcome]] = {}
    dwell_by_task: dict[str, list[float]] = {}
    freq_by_task: dict[str, float] = {}

    for row in window_rows:
        ch = int(row.get("ch") or row.get("channel") or 6)
        tid = f"wifi_ch{ch}"
        freq_by_task[tid] = _wifi_channel_to_mhz(ch)
        dwell_s = float(row.get("dwell_s") or (float(row.get("actual_dwell_ms", 5000)) / 1000.0))
        dwell_s = max(0.5, min(15.0, dwell_s))
        dwell_by_task.setdefault(tid, []).append(dwell_s)

        obs_label = str(row.get("observation") or "").lower()
        rx_dropped = int(row.get("rx_dropped_delta") or row.get("uart_dropped") or 0)
        parser_err = int(row.get("parser_errors") or 0)
        if obs_label == "failed" or rx_dropped > 0 or parser_err > 0:
            reason = "uart_drop" if rx_dropped > 0 else ("parser_error" if parser_err > 0 else "failed_window")
            out = ObservationOutcome(
                obs_state=ObsState.INVALID_DATA,
                signal_events=0,
                novel_entities=0,
                realized_discovery=0.0,
                fault_reason=reason,
            )
        else:
            events = int(row.get("beacons", 0)) + int(row.get("mgmt_frames", 0)) + int(row.get("data_frames", 0))
            novel = int(row.get("new_in_session", row.get("new_aps", row.get("new_in_window", 0))))
            if obs_label == "empty" or (events == 0 and int(row.get("aps_seen", 0)) == 0):
                out = ObservationOutcome(
                    obs_state=ObsState.OBSERVED_NO_SIGNAL,
                    signal_events=0,
                    novel_entities=0,
                    realized_discovery=0.0,
                )
            else:
                ev_eff = max(1, events)
                disc = min(1.2, 0.35 * novel + 0.25 * math.log1p(ev_eff) / math.log1p(20.0))
                out = ObservationOutcome(
                    obs_state=ObsState.OBSERVED_SIGNAL,
                    signal_events=ev_eff,
                    novel_entities=max(0, novel),
                    realized_discovery=disc,
                )
        by_task.setdefault(tid, []).append(out)

    # Also capture outcome faults/valid runs if no window rows existed for a channel.
    for row in outcome_rows:
        ch = int(row.get("channel") or 6)
        tid = f"wifi_ch{ch}"
        if tid in by_task:
            continue
        freq_by_task[tid] = _wifi_channel_to_mhz(ch)
        dwell_s = max(0.5, min(15.0, float(row.get("dwell_ms", 5000)) / 1000.0))
        dwell_by_task.setdefault(tid, []).append(dwell_s)
        health = row.get("health") if isinstance(row.get("health"), dict) else {}
        obs_label = str(row.get("observation") or "").lower()
        if obs_label == "failed" or int(health.get("uart_dropped", 0)) > 0 or int(health.get("parser_errors", 0)) > 0:
            out = ObservationOutcome(ObsState.INVALID_DATA, 0, 0, 0.0, fault_reason="uart_drop")
        elif obs_label == "empty" or int(row.get("events", 0)) == 0:
            out = ObservationOutcome(ObsState.OBSERVED_NO_SIGNAL, 0, 0, 0.0)
        else:
            ev = int(row.get("events", 1))
            nov = int(row.get("novelty", 0))
            out = ObservationOutcome(
                ObsState.OBSERVED_SIGNAL,
                ev,
                nov,
                min(1.2, 0.35 * nov + 0.25 * math.log1p(ev) / math.log1p(20.0)),
            )
        by_task.setdefault(tid, []).append(out)

    tasks: list[ObsTask] = []
    for tid in sorted(by_task):
        mean_dwell = statistics.fmean(dwell_by_task[tid])
        tasks.append(
            ObsTask(
                task_id=tid,
                modality="wifi",
                freq_mhz=freq_by_task[tid],
                bandwidth_mhz=20.0,
                duration_s=round(mean_dwell, 3),
                deadline_s=round(max(12.0, mean_dwell * 3.0), 3),
                label=f"Walk {tid}",
            )
        )

    total_dwell = sum(sum(v) for v in dwell_by_task.values())
    eff_budget = budget_s if budget_s is not None else max(30.0, total_dwell * 2.0)
    return WalkSurveyTraceAdapter(
        source_path=p,
        tasks=tasks,
        channel_outcomes=by_task,
        duration_s=eff_budget,
        source_records_count=len(window_rows) + len(outcome_rows),
    )


def run_policy_replay(
    policy: str,
    trace: EnvironmentTrace | WalkSurveyTraceAdapter,
    *,
    resource_model: HardwareResourceModel | None = None,
    budget_override: ResourceBudget | None = None,
    explore_c: float = 0.55,
    half_life_s: float = 45.0,
    fairness_floor: float = 0.65,
) -> dict[str, Any]:
    """Execute one scheduling policy deterministically over ``trace``.

    Enforces hard ``rx_only=True`` admission and ``(time, energy, bytes)``
    budgets prior to utility optimization, records every step in the decision
    ledger, and strictly separates ``signal``, ``no_signal``, ``invalid_data``,
    and ``unsampled`` states.
    """
    policy = normalize_policy_name(policy)

    if resource_model is not None:
        model = resource_model
    elif isinstance(trace, EnvironmentTrace) and trace.default_resource_model is not None:
        model = trace.default_resource_model
    else:
        model = HardwareResourceModel()

    modality_weights = (
        trace.modality_weights
        if isinstance(trace, EnvironmentTrace)
        else MODALITY_VALUE_WEIGHTS
    )
    budget = budget_override or trace.budget
    if isinstance(trace, WalkSurveyTraceAdapter):
        trace.reset()

    # Hard admission filter: autonomous scheduler is strictly receive-only.
    admitted_tasks = [t for t in trace.tasks if t.rx_only]
    rejected_non_rx = [t.task_id for t in trace.tasks if not t.rx_only]
    if not admitted_tasks:
        raise ValueError("no rx_only=True tasks admitted for autonomous observation")

    trace_modalities = [m for m in MODALITIES if any(t.modality == m for t in admitted_tasks)]
    mod_task_counts = {
        m: sum(1 for t in admitted_tasks if t.modality == m) for m in trace_modalities
    }
    worst_case_switch_time_s = {
        t.task_id: model.estimate_cost(
            t,
            prev_task=None,
            allow_same_slot_fastpath=False,
            uart_baud_override=budget.uart_baud_override,
        ).total_time_s
        for t in admitted_tasks
    }

    beliefs: dict[str, TaskBelief] = {
        t.task_id: TaskBelief(task_id=t.task_id, modality=t.modality) for t in admitted_tasks
    }
    ledger: list[DecisionRecord] = []

    now_s = 0.0
    used_energy_j = 0.0
    used_bytes = 0
    step = 0
    rr_cursor = 0
    prev_task: ObsTask | None = None
    total_valid_visits = 0
    stop_reason = "budget_time_exhausted"

    total_realized_di = 0.0
    total_setup_s = 0.0
    total_obs_s = 0.0
    total_restore_s = 0.0
    valid_obs_s = 0.0
    total_overhead_s = 0.0
    task_switches = 0
    modality_switches = 0
    deadline_checks = 0
    deadline_misses = 0
    fault_reason_counts: dict[str, int] = {}

    while True:
        # 1. Compute feasible set A_feas under hard time, energy, and byte budgets.
        feasible: list[tuple[ObsTask, ResourceCost]] = []
        blocked_by = {"time": 0, "energy": 0, "bytes": 0}
        for task in admitted_tasks:
            cost = model.estimate_cost(
                task,
                prev_task=prev_task,
                allow_same_slot_fastpath=(policy != "FixedScan"),
                uart_baud_override=budget.uart_baud_override,
            )
            if now_s + cost.total_time_s > budget.max_time_s + 1e-9:
                blocked_by["time"] += 1
                continue
            if budget.max_energy_j is not None and used_energy_j + cost.energy_j > budget.max_energy_j + 1e-9:
                blocked_by["energy"] += 1
                continue
            if budget.max_bytes_out is not None and used_bytes + cost.bytes_out > budget.max_bytes_out:
                blocked_by["bytes"] += 1
                continue
            feasible.append((task, cost))

        if not feasible:
            if blocked_by["bytes"] > 0 and blocked_by["time"] == 0 and blocked_by["energy"] == 0:
                stop_reason = "budget_bytes_exhausted"
            elif blocked_by["energy"] > 0 and blocked_by["time"] == 0:
                stop_reason = "budget_energy_exhausted"
            else:
                stop_reason = "budget_time_exhausted"
            break

        feas_map = {t.task_id: (t, c) for t, c in feasible}

        # 2. Score every feasible candidate under J(a) = E[Delta I(a)] / T_total(a).
        j_scores: dict[str, float] = {}
        pred_di_map: dict[str, float] = {}
        for task, cost in feasible:
            b = beliefs[task.task_id]
            pred_di = b.predicted_delta_i(
                now_s,
                total_valid_visits=total_valid_visits,
                explore_c=explore_c,
                half_life_s=half_life_s,
                include_ucb=(policy in ("UCB", "ucb_fair")),
                modality_weight=modality_weights[task.modality],
            )
            pred_di_map[task.task_id] = pred_di
            j_scores[task.task_id] = pred_di / max(cost.total_time_s, 1e-9)

        # 3. Select action according to policy.
        chosen_task: ObsTask
        chosen_cost: ResourceCost
        candidate_scores: dict[str, float]
        rationale: str

        if policy in ("FixedScan", "RoundRobin"):
            # Advance deterministically in static scan/cyclic order among feasible tasks.
            chosen_pair: tuple[ObsTask, ResourceCost] | None = None
            for offset in range(len(admitted_tasks)):
                cand = admitted_tasks[(rr_cursor + offset) % len(admitted_tasks)]
                if cand.task_id in feas_map:
                    chosen_pair = feas_map[cand.task_id]
                    rr_cursor = (rr_cursor + offset + 1) % len(admitted_tasks)
                    break
            assert chosen_pair is not None
            chosen_task, chosen_cost = chosen_pair
            candidate_scores = dict(j_scores)
            rationale = (
                "fixed_sweep_order" if policy == "FixedScan" else "round_robin_cyclic_order"
            )
        elif policy == "EDF":
            # Earliest-Deadline-First with unvisited-first + anti-thrashing ready guard.
            edf_scores: dict[str, float] = {}
            unvisited = [(t, c) for t, c in feasible if beliefs[t.task_id].valid_visits == 0]
            if unvisited:
                for t, _c in feasible:
                    dl = t.deadline_s if t.deadline_s is not None else 1e6
                    edf_scores[t.task_id] = -dl if beliefs[t.task_id].valid_visits == 0 else -1e9
                chosen_task, chosen_cost = min(
                    unvisited,
                    key=lambda tc: (tc[0].deadline_s if tc[0].deadline_s is not None else 1e6, tc[0].task_id),
                )
                rationale = "edf_unvisited_shortest_deadline"
            else:
                ready: list[tuple[ObsTask, ResourceCost, float]] = []
                for t, c in feasible:
                    b = beliefs[t.task_id]
                    dl = t.deadline_s if t.deadline_s is not None else 60.0
                    last_t = b.last_valid_end_s if b.last_valid_end_s is not None else 0.0
                    age = now_s - last_t
                    slack = (last_t + dl) - (now_s + c.total_time_s)
                    # Higher score = more urgent (negative slack).
                    edf_scores[t.task_id] = -slack
                    # Fault backoff prevents retry-storming a faulting task during an outage window.
                    if b.fault_streak > 0 and b.last_attempt_end_s is not None:
                        retry_wait = min(dl, 2.0 * float(b.fault_streak))
                        if (now_s - b.last_attempt_end_s) < retry_wait:
                            continue
                    if age >= 0.45 * dl:
                        ready.append((t, c, slack))
                if ready:
                    chosen_task, chosen_cost, slack_val = min(ready, key=lambda item: (item[2], item[0].task_id))
                    rationale = f"edf_min_slack({slack_val:.2f}s)"
                else:
                    # Work-conserving fallback: pick highest normalized staleness ratio.
                    chosen_task, chosen_cost = max(
                        feasible,
                        key=lambda tc: (
                            (now_s - (beliefs[tc[0].task_id].last_valid_end_s or 0.0))
                            / (tc[0].deadline_s or 60.0)
                        ),
                    )
                    rationale = "edf_work_conserving_staleness"
            candidate_scores = edf_scores
        elif policy == "ucb_fair":
            # Deadline- & coverage-constrained UCB (UCB-Constrained):
            # 1) Cold-start probe unsampled tasks in earliest-deadline order.
            # 2) Exact EDF slack-stealing admissibility filter across all non-backoff
            #    deadline tasks so no opportunistic UCB dwell induces a deadline miss.
            # 3) Per-modality coverage fairness floor so no modality is starved.
            def _in_fault_backoff(task_obj: ObsTask) -> bool:
                b_obj = beliefs[task_obj.task_id]
                if b_obj.fault_streak <= 0 or b_obj.last_attempt_end_s is None:
                    return False
                dl_v = task_obj.deadline_s if task_obj.deadline_s is not None else 60.0
                retry_wait = min(dl_v, 2.0 * float(b_obj.fault_streak))
                return (now_s - b_obj.last_attempt_end_s) < retry_wait

            unsampled_feas = [
                (t, c)
                for t, c in feasible
                if beliefs[t.task_id].last_state == ObsState.UNSAMPLED
            ]
            if unsampled_feas:
                chosen_task, chosen_cost = min(
                    unsampled_feas,
                    key=lambda tc: (
                        tc[0].deadline_s if tc[0].deadline_s is not None else 1e6,
                        -j_scores[tc[0].task_id],
                        tc[0].task_id,
                    ),
                )
                rationale = "ucb_fair_initial_probe"
            else:
                # Check whether nominal deadlines exceed remaining byte budget rate.
                byte_overload_scale = 1.0
                heavy_byte_thresh = 0.0
                if budget.max_bytes_out is not None:
                    rem_time = max(budget.max_time_s - now_s, 1.0)
                    rem_bytes = max(float(budget.max_bytes_out - used_bytes), 0.0)
                    avail_bps = rem_bytes / rem_time
                    total_nom_bps = sum(
                        float(c.bytes_out) / float(t.deadline_s)
                        for t, c in feasible
                        if t.deadline_s is not None
                    )
                    if avail_bps > 0.0 and total_nom_bps > 0.85 * avail_bps:
                        byte_overload_scale = total_nom_bps / max(0.80 * avail_bps, 1.0)
                        heavy_byte_thresh = 0.02 * float(budget.max_bytes_out)

                dl_obligations: list[tuple[ObsTask, ResourceCost, float, float]] = []
                for t, c in feasible:
                    if t.deadline_s is None or _in_fault_backoff(t):
                        continue
                    b = beliefs[t.task_id]
                    ref_t = b.last_valid_end_s if b.last_valid_end_s is not None else 0.0
                    c_sw = worst_case_switch_time_s[t.task_id]
                    eff_period = float(t.deadline_s)
                    if byte_overload_scale > 1.0 and float(c.bytes_out) >= heavy_byte_thresh:
                        eff_period = float(t.deadline_s) * byte_overload_scale
                    # Reserve a one-retry fault cushion when healthy so a transient INVALID_DATA
                    # fault still leaves time for backoff + retry before the true deadline.
                    retry_cushion = (
                        min(0.28 * eff_period, 2.1 + c_sw)
                        if b.fault_streak == 0 and byte_overload_scale <= 1.0
                        else 0.0
                    )
                    eff_abs_dl = ref_t + max(c_sw, eff_period - retry_cushion)
                    dl_obligations.append((t, c, eff_abs_dl, c_sw))
                dl_obligations.sort(key=lambda item: (item[2], item[0].task_id))

                if dl_obligations:
                    def _is_deadline_safe(cand_t: ObsTask, cand_c: ResourceCost) -> bool:
                        rem_cum = cand_c.total_time_s
                        for t_dl, _c_dl, abs_dl, c_sw in dl_obligations:
                            if t_dl.task_id == cand_t.task_id:
                                continue
                            rem_cum += c_sw
                            if now_s + rem_cum > abs_dl - 1e-6:
                                return False
                        return True

                    safe_pool = [(t, c) for t, c in feasible if _is_deadline_safe(t, c)]
                else:
                    safe_pool = list(feasible)

                if not safe_pool:
                    # Slack already tight/negative: dispatch earliest-deadline task to recover.
                    chosen_task, chosen_cost = dl_obligations[0][0], dl_obligations[0][1]
                    slack_now = dl_obligations[0][2] - (now_s + chosen_cost.total_time_s)
                    rationale = f"ucb_fair_edf_slack_guard({slack_now:.2f}s)"
                elif len(safe_pool) == 1:
                    chosen_task, chosen_cost = safe_pool[0]
                    rationale = "ucb_fair_edf_only_safe_candidate"
                else:
                    # Per-modality coverage fairness floor over admissible deadline-safe pool.
                    fair_pool = safe_pool
                    fair_triggered = False
                    if len(trace_modalities) > 1 and total_valid_visits >= len(admitted_tasks):
                        mod_rates = {
                            m: (
                                sum(
                                    beliefs[t.task_id].valid_visits
                                    for t in admitted_tasks
                                    if t.modality == m
                                )
                                / float(mod_task_counts[m])
                            )
                            for m in trace_modalities
                        }
                        mean_rate = statistics.fmean(mod_rates.values())
                        if mean_rate > 0.0:
                            lagging_mods = {
                                m
                                for m, r_val in mod_rates.items()
                                if r_val < fairness_floor * mean_rate
                            }
                            lag_candidates = [
                                (t, c)
                                for t, c in safe_pool
                                if t.modality in lagging_mods and not _in_fault_backoff(t)
                            ]
                            if lag_candidates:
                                fair_pool = lag_candidates
                                fair_triggered = True

                    chosen_task, chosen_cost = max(
                        fair_pool, key=lambda tc: (j_scores[tc[0].task_id], tc[0].task_id)
                    )
                    if fair_triggered:
                        rationale = f"ucb_fair_coverage_floor({chosen_task.modality})"
                    else:
                        rationale = f"ucb_fair_max_J({j_scores[chosen_task.task_id]:.3f}/s)"
            candidate_scores = dict(j_scores)
        else:  # UCB
            # Cold-start: probe every feasible unsampled task once (highest J(a) first)
            # so no modality starts permanently blind.
            unsampled_feas = [
                (t, c)
                for t, c in feasible
                if beliefs[t.task_id].last_state == ObsState.UNSAMPLED
            ]
            if unsampled_feas:
                chosen_task, chosen_cost = max(
                    unsampled_feas, key=lambda tc: (j_scores[tc[0].task_id], tc[0].task_id)
                )
                rationale = "ucb_initial_probe_max_J"
            else:
                chosen_task, chosen_cost = max(
                    feasible, key=lambda tc: (j_scores[tc[0].task_id], tc[0].task_id)
                )
                rationale = f"ucb_max_J({j_scores[chosen_task.task_id]:.3f}/s)"
            candidate_scores = dict(j_scores)

        # 4. Execute observation against the shared deterministic trace.
        start_s = now_s
        end_s = start_s + chosen_cost.total_time_s
        belief = beliefs[chosen_task.task_id]

        # Deadline check relative to last valid completion (or t=0 for first visit).
        deadline_met: bool | None = None
        if chosen_task.deadline_s is not None:
            deadline_checks += 1
            ref_t = belief.last_valid_end_s if belief.last_valid_end_s is not None else 0.0
            revisit_s = end_s - ref_t
            deadline_met = revisit_s <= chosen_task.deadline_s + 1e-6
            if not deadline_met:
                deadline_misses += 1

        outcome = trace.observe(
            chosen_task,
            start_s,
            end_s,
            seen_entities=belief.seen_entities,
        )
        realized_di = belief.update(
            outcome.obs_state,
            realized_discovery=outcome.realized_discovery,
            cost=chosen_cost,
            end_s=end_s,
            novel_entities=outcome.novel_entities,
            half_life_s=half_life_s,
        )

        if outcome.obs_state == ObsState.INVALID_DATA:
            reason_key = outcome.fault_reason or "unknown_fault"
            fault_reason_counts[reason_key] = fault_reason_counts.get(reason_key, 0) + 1
        else:
            total_valid_visits += 1
            valid_obs_s += chosen_cost.t_obs_s

        if prev_task is not None:
            if prev_task.task_id != chosen_task.task_id:
                task_switches += 1
            if prev_task.modality != chosen_task.modality:
                modality_switches += 1

        ledger.append(
            DecisionRecord(
                step=step,
                timestamp_s=start_s,
                policy=policy,
                chosen_task_id=chosen_task.task_id,
                chosen_modality=chosen_task.modality,
                chosen_freq_mhz=chosen_task.freq_mhz,
                chosen_bandwidth_mhz=chosen_task.bandwidth_mhz,
                chosen_duration_s=chosen_task.duration_s,
                candidate_scores=candidate_scores,
                predicted_delta_i=pred_di_map[chosen_task.task_id],
                predicted_j=j_scores[chosen_task.task_id],
                rationale=rationale,
                cost=chosen_cost,
                obs_state=outcome.obs_state.value,
                fault_reason=outcome.fault_reason,
                realized_delta_i=realized_di,
                deadline_met=deadline_met,
                signal_events=outcome.signal_events,
                novel_entities=outcome.novel_entities,
            )
        )

        now_s = end_s
        used_energy_j += chosen_cost.energy_j
        used_bytes += chosen_cost.bytes_out
        total_realized_di += realized_di
        total_setup_s += chosen_cost.t_setup_s
        total_obs_s += chosen_cost.t_obs_s
        total_restore_s += chosen_cost.t_restore_s
        total_overhead_s += chosen_cost.overhead_time_s
        prev_task = chosen_task
        step += 1

    # Verify strict non-overlap and budget compliance across the entire ledger.
    prev_end = 0.0
    for rec in ledger:
        if rec.timestamp_s + 1e-9 < prev_end:
            raise AssertionError(f"schedule overlap at step {rec.step}")
        prev_end = rec.timestamp_s + rec.cost.total_time_s

    # Aggregate 3-state observation accounting (unsampled & invalid never merged into no_signal).
    signal_count = sum(b.signal_visits for b in beliefs.values())
    no_signal_count = sum(b.no_signal_visits for b in beliefs.values())
    invalid_count = sum(b.invalid_visits for b in beliefs.values())
    unsampled_tasks = sorted(
        tid for tid, b in beliefs.items() if b.last_state == ObsState.UNSAMPLED
    )

    elapsed_s = max(now_s, 1e-9)
    total_steps = max(len(ledger), 1)
    setup_frac = total_setup_s / elapsed_s
    obs_frac = total_obs_s / elapsed_s
    restore_frac = total_restore_s / elapsed_s

    per_modality: dict[str, dict[str, Any]] = {}
    for mod in trace_modalities:
        mod_recs = [r for r in ledger if r.chosen_modality == mod]
        mod_valid_obs_s = sum(
            r.cost.t_obs_s for r in mod_recs if r.obs_state != ObsState.INVALID_DATA.value
        )
        mod_valid_visits = sum(
            1 for r in mod_recs if r.obs_state != ObsState.INVALID_DATA.value
        )
        t_cnt = mod_task_counts[mod]
        per_modality[mod] = {
            "steps": len(mod_recs),
            "valid_visits": mod_valid_visits,
            "task_count": t_cnt,
            "visits_per_task": round(mod_valid_visits / float(max(t_cnt, 1)), 4),
            "wall_time_s": round(sum(r.cost.total_time_s for r in mod_recs), 4),
            "setup_time_s": round(sum(r.cost.t_setup_s for r in mod_recs), 4),
            "obs_time_s": round(sum(r.cost.t_obs_s for r in mod_recs), 4),
            "valid_obs_time_s": round(mod_valid_obs_s, 4),
            "restore_time_s": round(sum(r.cost.t_restore_s for r in mod_recs), 4),
            "coverage_ratio": round(mod_valid_obs_s / elapsed_s, 5),
            "obs_share": round(mod_valid_obs_s / max(valid_obs_s, 1e-9), 5),
            "step_share": round(len(mod_recs) / float(total_steps), 5),
            "bytes_out": sum(r.cost.bytes_out for r in mod_recs),
            "energy_j": round(sum(r.cost.energy_j for r in mod_recs), 4),
            "realized_delta_i": round(sum(r.realized_delta_i for r in mod_recs), 4),
            "signal": sum(1 for r in mod_recs if r.obs_state == ObsState.OBSERVED_SIGNAL.value),
            "no_signal": sum(1 for r in mod_recs if r.obs_state == ObsState.OBSERVED_NO_SIGNAL.value),
            "invalid_data": sum(1 for r in mod_recs if r.obs_state == ObsState.INVALID_DATA.value),
            "provenance": model.modality_provenance(mod),
            "total_provenance": model.modality_total_provenance(mod),
            "split_provenance": model.modality_split_provenance(mod),
        }

    per_modality_coverage_ratio = {
        mod: per_modality[mod]["coverage_ratio"] for mod in trace_modalities
    }
    per_modality_step_share = {
        mod: per_modality[mod]["step_share"] for mod in trace_modalities
    }
    jain_visits = jain_fairness_index(
        [per_modality[m]["visits_per_task"] for m in trace_modalities]
    )
    jain_obs = jain_fairness_index(
        [per_modality[m]["valid_obs_time_s"] for m in trace_modalities]
    )
    jain_wall = jain_fairness_index(
        [per_modality[m]["wall_time_s"] for m in trace_modalities]
    )
    switch_rate = task_switches / float(max(len(ledger) - 1, 1))

    return {
        "policy": policy,
        "simulated": True,
        "source_type": (
            "offline_walk_replay" if isinstance(trace, WalkSurveyTraceAdapter) else "synthetic_trace"
        ),
        "counterfactual_caveat": isinstance(trace, WalkSurveyTraceAdapter),
        "stop_reason": stop_reason,
        "rejected_non_rx_tasks": rejected_non_rx,
        "steps": len(ledger),
        "elapsed_s": round(now_s, 4),
        "budget": asdict(budget),
        "total_realized_delta_i": round(total_realized_di, 4),
        "info_gain_per_s": round(total_realized_di / elapsed_s, 5),
        "info_gain_per_j": round(total_realized_di / max(used_energy_j, 1e-9), 5),
        "valid_obs_time_s": round(valid_obs_s, 4),
        "valid_capture_coverage_pct": round(100.0 * valid_obs_s / elapsed_s, 3),
        "overhead_time_s": round(total_overhead_s, 4),
        "overhead_tax_pct": round(100.0 * total_overhead_s / elapsed_s, 3),
        "setup_frac": round(setup_frac, 5),
        "obs_frac": round(obs_frac, 5),
        "restore_frac": round(restore_frac, 5),
        "task_switches": task_switches,
        "modality_switches": modality_switches,
        "switch_rate": round(switch_rate, 5),
        "overhead_breakdown": {
            "setup_s": round(total_setup_s, 4),
            "obs_s": round(total_obs_s, 4),
            "restore_s": round(total_restore_s, 4),
            "setup_frac": round(setup_frac, 5),
            "obs_frac": round(obs_frac, 5),
            "restore_frac": round(restore_frac, 5),
            "task_switches": task_switches,
            "modality_switches": modality_switches,
            "switch_rate": round(switch_rate, 5),
        },
        "jain_fairness_index": round(jain_visits, 5),
        "jain_fairness_obs_time": round(jain_obs, 5),
        "jain_fairness_wall_time": round(jain_wall, 5),
        "per_modality_coverage_ratio": per_modality_coverage_ratio,
        "per_modality_step_share": per_modality_step_share,
        "fairness": {
            "jain_index": round(jain_visits, 5),
            "jain_index_obs_time": round(jain_obs, 5),
            "jain_index_wall_time": round(jain_wall, 5),
            "min_modality_step_share": round(min(per_modality_step_share.values(), default=0.0), 5),
            "min_modality_coverage_ratio": round(
                min(per_modality_coverage_ratio.values(), default=0.0), 5
            ),
        },
        "resource_model_provenance": {
            mod: model.modality_provenance(mod) for mod in trace_modalities
        },
        "resource_model_split_provenance": {
            mod: model.modality_split_provenance(mod) for mod in trace_modalities
        },
        "energy_used_j": round(used_energy_j, 4),
        "bytes_out_total": used_bytes,
        "deadline_checks": deadline_checks,
        "deadline_misses": deadline_misses,
        "deadline_miss_rate_pct": round(
            100.0 * deadline_misses / max(1, deadline_checks), 3
        ),
        "observation_states": {
            "signal": signal_count,
            "no_signal": no_signal_count,
            "invalid_data": invalid_count,
            "unsampled_tasks_count": len(unsampled_tasks),
            "unsampled_tasks": unsampled_tasks,
            "fault_reasons": fault_reason_counts,
        },
        "per_modality": per_modality,
        "per_task_beliefs": {
            tid: {
                "modality": b.modality,
                "last_state": b.last_state.value,
                "signal_visits": b.signal_visits,
                "no_signal_visits": b.no_signal_visits,
                "invalid_visits": b.invalid_visits,
                "valid_obs_time_s": round(b.valid_obs_time_s, 4),
                "total_wall_time_s": round(b.total_wall_time_s, 4),
                "posterior_signal_prob": round(b.alpha / (b.alpha + b.beta), 4),
            }
            for tid, b in sorted(beliefs.items())
        },
        "ledger": [rec.to_dict() for rec in ledger],
    }


def bootstrap_mean_ci95(values: list[float], *, seed: int = 20261229, resamples: int = 1000) -> tuple[float, float]:
    """Deterministic percentile 95% bootstrap confidence interval for the mean."""
    if not values:
        return (0.0, 0.0)
    if len(values) == 1:
        v = round(values[0], 5)
        return (v, v)
    rng = random.Random(seed)
    n = len(values)
    means = sorted(statistics.fmean(rng.choices(values, k=n)) for _ in range(resamples))
    lo = means[int(0.025 * (resamples - 1))]
    hi = means[int(0.975 * (resamples - 1))]
    return (round(lo, 5), round(hi, 5))


def _summarize_metric(values: list[float], seed: int, *, resamples: int = 1000) -> dict[str, float | list[float]]:
    mean_v = statistics.fmean(values) if values else 0.0
    std_v = statistics.stdev(values) if len(values) >= 2 else 0.0
    lo, hi = bootstrap_mean_ci95(values, seed=seed, resamples=resamples)
    return {
        "mean": round(mean_v, 5),
        "std": round(std_v, 5),
        "ci95": [lo, hi],
        "min": round(min(values), 5) if values else 0.0,
        "max": round(max(values), 5) if values else 0.0,
    }


def run_multiseed_benchmark(
    *,
    seeds: int = 15,
    budget_s: float = 120.0,
    regimes: tuple[str, ...] = REGIMES,
    base_seed: int = 20261229,
    include_ledgers: bool = False,
    bootstrap_resamples: int = 1000,
    resource_model: HardwareResourceModel | None = None,
    calibration_json: str | None = None,
) -> dict[str, Any]:
    """Run paired multi-seed offline replay across regimes and all policies."""
    if seeds < 1:
        raise ValueError("seeds must be >= 1")

    active_model = resource_model or HardwareResourceModel()
    regime_reports: dict[str, Any] = {}
    for r_idx, regime in enumerate(regimes):
        per_policy_runs: dict[str, list[dict[str, Any]]] = {p: [] for p in POLICIES}
        for s_offset in range(seeds):
            trace_seed = base_seed + r_idx * 1000 + s_offset
            trace = EnvironmentTrace(regime, trace_seed, duration_s=budget_s)
            # Keep uniform_matched_overhead strictly symmetric even when an external
            # hardware calibration JSON is active for calibrated regimes.
            rm_for_regime = None if regime == "uniform_matched_overhead" else active_model
            for pol in POLICIES:
                run = run_policy_replay(pol, trace, resource_model=rm_for_regime)
                if not include_ledgers:
                    run = {k: v for k, v in run.items() if k != "ledger"}
                per_policy_runs[pol].append(run)

        policy_summaries: dict[str, Any] = {}
        for p_idx, pol in enumerate(POLICIES):
            runs = per_policy_runs[pol]
            seed_base = base_seed + r_idx * 100 + p_idx * 20
            cov_mods = list(runs[0]["per_modality_coverage_ratio"].keys()) if runs else []
            per_mod_cov_mean = {
                m: round(statistics.fmean(r["per_modality_coverage_ratio"][m] for r in runs), 5)
                for m in cov_mods
            }
            per_mod_step_mean = {
                m: round(statistics.fmean(r["per_modality_step_share"][m] for r in runs), 5)
                for m in cov_mods
            }
            policy_summaries[pol] = {
                "n": len(runs),
                "info_gain_per_s": _summarize_metric(
                    [r["info_gain_per_s"] for r in runs], seed_base + 1, resamples=bootstrap_resamples
                ),
                "total_realized_delta_i": _summarize_metric(
                    [r["total_realized_delta_i"] for r in runs], seed_base + 2, resamples=bootstrap_resamples
                ),
                "info_gain_per_j": _summarize_metric(
                    [r["info_gain_per_j"] for r in runs], seed_base + 3, resamples=bootstrap_resamples
                ),
                "valid_capture_coverage_pct": _summarize_metric(
                    [r["valid_capture_coverage_pct"] for r in runs], seed_base + 4, resamples=bootstrap_resamples
                ),
                "overhead_tax_pct": _summarize_metric(
                    [r["overhead_tax_pct"] for r in runs], seed_base + 5, resamples=bootstrap_resamples
                ),
                "setup_frac": _summarize_metric(
                    [r["setup_frac"] for r in runs], seed_base + 10, resamples=bootstrap_resamples
                ),
                "obs_frac": _summarize_metric(
                    [r["obs_frac"] for r in runs], seed_base + 11, resamples=bootstrap_resamples
                ),
                "restore_frac": _summarize_metric(
                    [r["restore_frac"] for r in runs], seed_base + 12, resamples=bootstrap_resamples
                ),
                "task_switches": _summarize_metric(
                    [float(r["task_switches"]) for r in runs], seed_base + 13, resamples=bootstrap_resamples
                ),
                "modality_switches": _summarize_metric(
                    [float(r["modality_switches"]) for r in runs], seed_base + 14, resamples=bootstrap_resamples
                ),
                "jain_fairness_index": _summarize_metric(
                    [r["jain_fairness_index"] for r in runs], seed_base + 15, resamples=bootstrap_resamples
                ),
                "jain_fairness_obs_time": _summarize_metric(
                    [r["jain_fairness_obs_time"] for r in runs], seed_base + 16, resamples=bootstrap_resamples
                ),
                "per_modality_coverage_ratio_mean": per_mod_cov_mean,
                "per_modality_step_share_mean": per_mod_step_mean,
                "deadline_miss_rate_pct": _summarize_metric(
                    [r["deadline_miss_rate_pct"] for r in runs], seed_base + 6, resamples=bootstrap_resamples
                ),
                "bytes_out_total": _summarize_metric(
                    [float(r["bytes_out_total"]) for r in runs], seed_base + 7, resamples=bootstrap_resamples
                ),
                "energy_used_j": _summarize_metric(
                    [r["energy_used_j"] for r in runs], seed_base + 8, resamples=bootstrap_resamples
                ),
                "steps": _summarize_metric(
                    [float(r["steps"]) for r in runs], seed_base + 9, resamples=bootstrap_resamples
                ),
                "observation_states_totals": {
                    "signal": sum(r["observation_states"]["signal"] for r in runs),
                    "no_signal": sum(r["observation_states"]["no_signal"] for r in runs),
                    "invalid_data": sum(r["observation_states"]["invalid_data"] for r in runs),
                    "unsampled_tasks_total": sum(
                        r["observation_states"]["unsampled_tasks_count"] for r in runs
                    ),
                },
            }

        # Paired seed-by-seed differences (policy A - policy B).
        paired_comparisons: dict[str, Any] = {}
        for label, pol_a, pol_b, metric in (
            ("UCB_minus_FixedScan_info_per_s", "UCB", "FixedScan", "info_gain_per_s"),
            ("UCB_minus_RoundRobin_info_per_s", "UCB", "RoundRobin", "info_gain_per_s"),
            ("UCB_minus_EDF_info_per_s", "UCB", "EDF", "info_gain_per_s"),
            ("UCB_minus_FixedScan_info_per_j", "UCB", "FixedScan", "info_gain_per_j"),
            ("UCB_minus_FixedScan_miss_rate_pct", "UCB", "FixedScan", "deadline_miss_rate_pct"),
            ("ucb_fair_minus_FixedScan_info_per_s", "ucb_fair", "FixedScan", "info_gain_per_s"),
            ("ucb_fair_minus_RoundRobin_info_per_s", "ucb_fair", "RoundRobin", "info_gain_per_s"),
            ("ucb_fair_minus_EDF_info_per_s", "ucb_fair", "EDF", "info_gain_per_s"),
            ("ucb_fair_minus_UCB_info_per_s", "ucb_fair", "UCB", "info_gain_per_s"),
            ("ucb_fair_minus_UCB_miss_rate_pct", "ucb_fair", "UCB", "deadline_miss_rate_pct"),
            ("ucb_fair_minus_UCB_jain_fairness", "ucb_fair", "UCB", "jain_fairness_index"),
            ("ucb_fair_minus_FixedScan_info_per_j", "ucb_fair", "FixedScan", "info_gain_per_j"),
            ("EDF_minus_FixedScan_miss_rate_pct", "EDF", "FixedScan", "deadline_miss_rate_pct"),
            ("EDF_minus_RoundRobin_miss_rate_pct", "EDF", "RoundRobin", "deadline_miss_rate_pct"),
        ):
            diffs = [
                per_policy_runs[pol_a][i][metric] - per_policy_runs[pol_b][i][metric]
                for i in range(seeds)
            ]
            paired_comparisons[label] = _summarize_metric(
                diffs,
                base_seed + r_idx * 50 + len(paired_comparisons),
                resamples=bootstrap_resamples,
            )

        regime_reports[regime] = {
            "policies": policy_summaries,
            "paired_comparisons": paired_comparisons,
            "runs": per_policy_runs if include_ledgers else None,
        }

    return {
        "schema": "fg-wp6-multiprotocol-replay-v2",
        "simulated": True,
        "note": (
            "Deterministic offline replay over synthetic multi-protocol traces with "
            "hardware-calibrated ESP32-S3 timings and modeled CC1101 Sub-GHz timings. "
            "Validates software mechanics, fairness constraints, switching overhead, and "
            "resource modeling; NOT live RF field evidence."
        ),
        "seeds_per_regime": seeds,
        "budget_s": budget_s,
        "base_seed": base_seed,
        "modalities": list(MODALITIES),
        "policies": list(POLICIES),
        "modality_value_weights": MODALITY_VALUE_WEIGHTS,
        "calibration_source": active_model.calibration_source or "built_in_s3_m26_develop_defaults",
        "calibration_json": calibration_json,
        "resource_model_provenance": active_model.provenance_table(),
        "regimes": regime_reports,
    }


# ---------------------------------------------------------------------------
# Live & Pluggable Multi-Protocol Scheduler Runner (Sprint 4 WP6)
# ---------------------------------------------------------------------------

S3_ALLOWED_PASSIVE_PREFIXES: frozenset[str] = frozenset({
    "UINFO",
    "USTATUS",
    "USTAT",
    "UMEM",
    "STOP",
    "UWIFI",
    "UBLE",
    "USDR",
    "USDR_CAP",
    "ULTE_SCAN",
    "UNR_SCAN",
})

S3_FORBIDDEN_COMMAND_PREFIXES: tuple[str, ...] = (
    "UTX",
    "FGLAB",
    "USDR_TX",
    "UWIFI_TX",
    "UBLE_ADV",
    "UBOOTLOADER",
    "UFAULT_INJECT",
    "REBOOT",
    "ERASE",
)

_S3_SHELL_META_RE = re.compile(r"[;&|`$\r\n\x00]")


class S3RxOnlyViolationError(ValueError):
    """Raised whenever an S3 command violates the strictly passive RX-only allowlist."""


def validate_s3_passive_command(command: str) -> str:
    """Validate an ESP32-S3 unified CLI command against a strict passive RX-only allowlist."""
    if not isinstance(command, str):
        raise S3RxOnlyViolationError(f"S3 command must be str, got {type(command).__name__}")
    stripped = command.strip()
    if not stripped:
        raise S3RxOnlyViolationError("empty S3 CLI command rejected")
    if _S3_SHELL_META_RE.search(stripped):
        raise S3RxOnlyViolationError(f"control/chaining characters forbidden in S3 command: {command!r}")

    tokens = stripped.split()
    head = tokens[0].upper()
    for bad in S3_FORBIDDEN_COMMAND_PREFIXES:
        if head == bad or head.startswith(bad):
            raise S3RxOnlyViolationError(f"forbidden S3 transmit/control command: {command!r}")
    for tok in tokens[1:]:
        up_tok = tok.upper()
        if any(bad in up_tok for bad in ("TX_ARM", "SDR_TX", "WIFI_TX", "BLE_ADV", "FGLAB")):
            raise S3RxOnlyViolationError(f"forbidden transmit token {tok!r} in S3 command: {command!r}")

    if head not in S3_ALLOWED_PASSIVE_PREFIXES:
        raise S3RxOnlyViolationError(
            f"S3 command {head!r} not in strictly passive RX-only allowlist {sorted(S3_ALLOWED_PASSIVE_PREFIXES)}"
        )
    return stripped


def is_allowed_s3_passive_command(command: str) -> bool:
    """Return ``True`` iff ``command`` passes :func:`validate_s3_passive_command`."""
    try:
        validate_s3_passive_command(command)
        return True
    except S3RxOnlyViolationError:
        return False


def _wifi_mhz_to_channel(freq_mhz: float) -> int:
    if abs(freq_mhz - 2484.0) <= 2.0:
        return 14
    ch = int(round((freq_mhz - 2407.0) / 5.0))
    return max(1, min(13, ch))


def _parse_kv_line(line: str) -> tuple[str, dict[str, str]]:
    parts = line.strip().split()
    if not parts:
        return "", {}
    kv: dict[str, str] = {}
    for tok in parts[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            kv[k] = v
    return parts[0], kv


def _percentile_sorted(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


@dataclass(frozen=True)
class ExecutionResult:
    """Realized execution outcome and measured wall-clock timings for one task step."""

    outcome: ObservationOutcome
    actual_total_s: float
    actual_obs_s: float
    actual_setup_s: float | None = None
    actual_restore_s: float | None = None
    bytes_out: int = 0
    energy_j: float | None = None
    rx_only_verified: bool = True
    cli_command: str = ""
    raw_metrics: dict[str, Any] = field(default_factory=dict)

    @property
    def actual_overhead_s(self) -> float:
        return max(0.0, float(self.actual_total_s) - float(self.actual_obs_s))


class ObservationExecutor:
    """Pluggable passive observation backend for :class:`LiveMultiprotocolRunner`."""

    is_live: bool = False
    source_label: str = "abstract"

    def available_modalities(self) -> tuple[str, ...]:
        return MODALITIES

    def open(self) -> None:
        return None

    def close(self) -> None:
        return None

    def reset_for_trial(self, trial_seed: int) -> None:
        del trial_seed

    def __enter__(self) -> ObservationExecutor:
        self.open()
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.close()

    def execute(
        self,
        task: ObsTask,
        *,
        now_s: float,
        seen_entities: int,
        prev_task: ObsTask | None = None,
    ) -> ExecutionResult:
        raise NotImplementedError

    def device_health(self) -> dict[str, Any]:
        return {"is_live": self.is_live, "source": self.source_label}


class MockObservationExecutor(ObservationExecutor):
    """Deterministic offline ``ObservationExecutor`` backed by ``EnvironmentTrace``.

    Never touches host COM ports. Simulates realistic measured wall-clock
    execution durations (with optional deterministic jitter and configurable
    direct split-probe availability per modality) so tests exercise both
    direct ``measured`` splits and ``estimated_from_total`` splits.
    """

    is_live: bool = False

    def __init__(
        self,
        *,
        regime: str = "stationary",
        seed: int = 20261230,
        duration_s: float = 30.0,
        resource_model: HardwareResourceModel | None = None,
        timing_jitter_frac: float = 0.03,
        split_probes_by_modality: dict[str, bool] | None = None,
        modalities: tuple[str, ...] = MODALITIES,
    ) -> None:
        self.regime = regime
        self.base_seed = int(seed)
        self.duration_s = float(duration_s)
        self.resource_model = resource_model or HardwareResourceModel()
        self.timing_jitter_frac = max(0.0, min(0.25, float(timing_jitter_frac)))
        self._split_probes = dict(
            split_probes_by_modality
            if split_probes_by_modality is not None
            else {
                "wifi": True,
                "ble": False,
                "sdr_iq": True,
                "cellular": False,
                "subghz": True,
            }
        )
        self._modalities = tuple(m for m in modalities if m in MODALITIES)
        self.source_label = f"mock:{regime}"
        self._trace = EnvironmentTrace(regime, self.base_seed, duration_s=max(duration_s, 10.0))
        self._step_counter = 0

    def available_modalities(self) -> tuple[str, ...]:
        return self._modalities

    @property
    def default_tasks(self) -> list[ObsTask]:
        return [t for t in self._trace.tasks if t.modality in self._modalities]

    @property
    def default_budget(self) -> ResourceBudget:
        return ResourceBudget(
            max_time_s=self.duration_s,
            max_energy_j=self._trace.budget.max_energy_j,
            max_bytes_out=self._trace.budget.max_bytes_out,
            uart_baud_override=self._trace.budget.uart_baud_override,
        )

    def reset_for_trial(self, trial_seed: int) -> None:
        self._trace = EnvironmentTrace(
            self.regime, int(trial_seed), duration_s=max(self.duration_s, 10.0)
        )
        self._step_counter = 0

    def execute(
        self,
        task: ObsTask,
        *,
        now_s: float,
        seen_entities: int,
        prev_task: ObsTask | None = None,
    ) -> ExecutionResult:
        if not task.rx_only:
            raise ValueError(f"MockObservationExecutor refuses non-RX task {task.task_id!r}")
        if task.modality not in self._modalities:
            raise ValueError(f"modality {task.modality!r} unavailable on executor")

        est = self.resource_model.estimate_cost(task, prev_task=prev_task)
        rng = random.Random(
            self._trace.seed * 65537
            + sum((i + 1) * ord(ch) for i, ch in enumerate(task.task_id)) * 131
            + int(round(now_s * 100.0)) * 17
        )
        jitter = 1.0 + rng.uniform(-self.timing_jitter_frac, self.timing_jitter_frac)
        actual_setup = max(0.0001, est.t_setup_s * jitter)
        actual_restore = max(0.0001, est.t_restore_s * jitter)
        actual_obs = est.t_obs_s
        actual_total = actual_setup + actual_obs + actual_restore

        if task.task_id in self._trace._profile_by_id:
            outcome = self._trace.observe(
                task, now_s, now_s + actual_total, seen_entities=seen_entities
            )
        else:
            # Fallback deterministic outcome for custom user-supplied tasks.
            p_sig = 0.55 if (hash(task.task_id) & 1) == 0 else 0.35
            if rng.random() < 0.02:
                outcome = ObservationOutcome(ObsState.INVALID_DATA, 0, 0, 0.0, fault_reason="mock_fault")
            elif rng.random() < p_sig:
                w = MODALITY_VALUE_WEIGHTS[task.modality]
                outcome = ObservationOutcome(ObsState.OBSERVED_SIGNAL, 4, 1, round(0.45 * w, 4))
            else:
                outcome = ObservationOutcome(ObsState.OBSERVED_NO_SIGNAL, 0, 0, 0.0)

        self._step_counter += 1
        has_split = bool(self._split_probes.get(task.modality, False))
        return ExecutionResult(
            outcome=outcome,
            actual_total_s=round(actual_total, 6),
            actual_obs_s=round(actual_obs, 6),
            actual_setup_s=round(actual_setup, 6) if has_split else None,
            actual_restore_s=round(actual_restore, 6) if has_split else None,
            bytes_out=est.bytes_out,
            energy_j=round(est.energy_j * jitter, 6),
            rx_only_verified=True,
            cli_command=f"MOCK_RX {task.modality} {task.freq_mhz:.2f}MHz {task.duration_s:.3f}s",
            raw_metrics={"simulated": True, "step_idx": self._step_counter},
        )

    def device_health(self) -> dict[str, Any]:
        return {
            "is_live": False,
            "simulated": True,
            "source": self.source_label,
            "rx_only_verified": True,
            "steps_executed": self._step_counter,
        }


class LiveHardwareExecutor(ObservationExecutor):
    """Strictly passive RX-only live hardware executor for ESP32-S3 + optional Flipper Zero.

    - Connects to ESP32-S3 (Native USB ``COM12`` or UART0) via
      ``tools/s3_iq_capture.py:open_s3_serial`` for passive ``UWIFI``, ``UBLE``,
      ``USDR``, and ``ULTE_SCAN``/``UNR_SCAN`` observations.
    - Optionally connects to Flipper Zero (``COM5``) via pure-MITNC
      ``tools/flipper_serial_cli.py`` and ``tools/run_subghz_passive_test.py``
      for strictly passive CC1101 ``subghz rx_carrier`` / ``subghz rx`` sweeps.
    - Enforces hard RX-only command allowlists on both links, checks
      ``tx_armed=0`` and ``rf_uncertain=0`` on open, and sends ``STOP`` +
      ``USTATUS`` on close inside ``finally``.
    """

    is_live: bool = True

    def __init__(
        self,
        *,
        s3_port: str | None = None,
        s3_baud: int = 115200,
        flipper_port: str | None = None,
        flipper_cli_mode: str = "auto",
        s3_ser: Any = None,
        flipper_serial_factory: Callable[..., Any] | None = None,
        clock_fn: Callable[[], float] = time.perf_counter,
        sleep_fn: Callable[[float], None] = time.sleep,
        command_timeout_s: float = 15.0,
    ) -> None:
        if not s3_port and s3_ser is None and not flipper_port and flipper_serial_factory is None:
            raise ValueError("LiveHardwareExecutor requires s3_port/s3_ser and/or flipper_port")
        self.s3_port = s3_port
        self.s3_baud = int(s3_baud)
        self.flipper_port = flipper_port
        self.flipper_cli_mode = flipper_cli_mode
        self._injected_s3_ser = s3_ser
        self._flipper_serial_factory = flipper_serial_factory
        self._clock = clock_fn
        self._sleep = sleep_fn
        self.command_timeout_s = max(1.0, float(command_timeout_s))

        self._s3_ser: Any = None
        self._owns_s3_ser = False
        self._s3_buf = bytearray()
        self._flipper_client: Any = None
        self._flipper_transport: Any = None
        self._flipper_mode = "rx_carrier" if flipper_cli_mode in ("auto", "rx_carrier") else "rx"
        self.s3_commands_sent: list[str] = []
        self.s3_uinfo: dict[str, str] = {}
        self.s3_last_ustatus: dict[str, str] = {}
        self.s3_last_umem: dict[str, str] = {}
        self.flipper_idle_ok = True
        self._open_complete = False

        parts: list[str] = []
        if s3_port or s3_ser is not None:
            parts.append(f"s3:{s3_port or 'injected'}")
        if flipper_port or flipper_serial_factory is not None:
            parts.append(f"flipper:{flipper_port or 'injected'}")
        self.source_label = "live:" + "+".join(parts)

    def available_modalities(self) -> tuple[str, ...]:
        mods: list[str] = []
        if self.s3_port or self._injected_s3_ser is not None:
            mods.extend(["wifi", "ble", "sdr_iq", "cellular"])
        if self.flipper_port or self._flipper_serial_factory is not None:
            mods.append("subghz")
        return tuple(mods)

    def _s3_send_and_expect(self, command: str, expected_prefixes: tuple[str, ...], *, timeout_s: float | None = None) -> tuple[str | None, list[str]]:
        canonical = validate_s3_passive_command(command)
        if self._s3_ser is None:
            raise RuntimeError("S3 serial link is not open")
        self.s3_commands_sent.append(canonical)

        reset_fn = getattr(self._s3_ser, "reset_input_buffer", None)
        if callable(reset_fn):
            try:
                reset_fn()
            except Exception:
                pass
        self._s3_buf.clear()
        self._s3_ser.write((canonical + "\n").encode("ascii"))
        flush_fn = getattr(self._s3_ser, "flush", None)
        if callable(flush_fn):
            flush_fn()

        deadline = self._clock() + (self.command_timeout_s if timeout_s is None else float(timeout_s))
        seen_lines: list[str] = []
        while True:
            idx = self._s3_buf.find(b"\n")
            if idx >= 0:
                line = bytes(self._s3_buf[:idx]).decode("ascii", errors="replace").strip()
                del self._s3_buf[: idx + 1]
                if not line:
                    continue
                seen_lines.append(line)
                if line.startswith("UERR"):
                    return line, seen_lines
                for pref in expected_prefixes:
                    if line.startswith(pref):
                        return line, seen_lines
                continue

            if self._clock() >= deadline:
                return None, seen_lines

            avail = int(getattr(self._s3_ser, "in_waiting", 0) or 0)
            if avail > 0:
                chunk = self._s3_ser.read(min(avail, 65536))
            else:
                chunk = self._s3_ser.read(4096) if not hasattr(self._s3_ser, "in_waiting") else b""
            if chunk:
                self._s3_buf.extend(chunk)
            else:
                if self._injected_s3_ser is not None and not hasattr(self._s3_ser, "in_waiting"):
                    return None, seen_lines
                self._sleep(0.005)

    def open(self) -> None:
        if self._open_complete:
            return
        tools_dir = str(Path(__file__).resolve().parents[1] / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)

        try:
            if self._injected_s3_ser is not None:
                self._s3_ser = self._injected_s3_ser
                self._owns_s3_ser = False
            elif self.s3_port:
                import s3_iq_capture as s3cap

                self._s3_ser = s3cap.open_s3_serial(self.s3_port, self.s3_baud, timeout_s=0.05)
                self._owns_s3_ser = True

            if self._s3_ser is not None:
                uinfo_line, _ = self._s3_send_and_expect("UINFO", ("UINFO ",), timeout_s=3.0)
                if uinfo_line and uinfo_line.startswith("UINFO "):
                    _, self.s3_uinfo = _parse_kv_line(uinfo_line)
                ustatus_line, _ = self._s3_send_and_expect("USTATUS", ("USTATUS ",), timeout_s=3.0)
                if ustatus_line and ustatus_line.startswith("USTATUS "):
                    _, self.s3_last_ustatus = _parse_kv_line(ustatus_line)
                    if self.s3_last_ustatus.get("tx_armed", "0") != "0":
                        raise S3RxOnlyViolationError(
                            f"S3 reports tx_armed={self.s3_last_ustatus.get('tx_armed')} — refusing live passive run"
                        )
                    if self.s3_last_ustatus.get("rf_uncertain", "0") != "0":
                        raise RuntimeError("S3 reports rf_uncertain=1 before experiment start")

            if self.flipper_port or self._flipper_serial_factory is not None:
                import flipper_serial_cli as fcli
                import run_subghz_passive_test as sgtest

                self._flipper_client = fcli.FlipperSerialClient(
                    self.flipper_port or "injected_flipper",
                    serial_factory=self._flipper_serial_factory,
                    sleep_fn=self._sleep,
                    startup_timeout_s=4.0,
                )
                self._flipper_client.start()
                self._flipper_transport = sgtest.RxOnlyFlipperSubGhzTransport(
                    self._flipper_client,
                    clock_fn=self._clock,
                    sleep_fn=self._sleep,
                    poll_interval_s=0.0 if self._flipper_serial_factory is not None else 0.01,
                )

            self._open_complete = True
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        self._open_complete = False
        if self._s3_ser is not None:
            try:
                self._s3_send_and_expect("STOP", ("USTOP ",), timeout_s=2.0)
                ustatus_line, _ = self._s3_send_and_expect("USTATUS", ("USTATUS ",), timeout_s=2.0)
                if ustatus_line and ustatus_line.startswith("USTATUS "):
                    _, self.s3_last_ustatus = _parse_kv_line(ustatus_line)
                umem_line, _ = self._s3_send_and_expect("UMEM", ("UMEM ",), timeout_s=2.0)
                if umem_line and umem_line.startswith("UMEM "):
                    _, self.s3_last_umem = _parse_kv_line(umem_line)
            except Exception:
                pass
            if self._owns_s3_ser:
                try:
                    self._s3_ser.close()
                except Exception:
                    pass
            self._s3_ser = None

        if self._flipper_client is not None:
            try:
                if self._flipper_transport is not None:
                    self.flipper_idle_ok = bool(self._flipper_transport.verify_idle_prompt())
            except Exception:
                self.flipper_idle_ok = False
            try:
                self._flipper_client.stop()
            except Exception:
                pass
            self._flipper_client = None
            self._flipper_transport = None

    def execute(
        self,
        task: ObsTask,
        *,
        now_s: float,
        seen_entities: int,
        prev_task: ObsTask | None = None,
    ) -> ExecutionResult:
        del now_s, prev_task
        if not task.rx_only:
            raise S3RxOnlyViolationError(f"LiveHardwareExecutor refuses non-RX task {task.task_id!r}")
        if not self._open_complete:
            self.open()

        if task.modality == "wifi":
            return self._exec_wifi(task, seen_entities=seen_entities)
        if task.modality == "ble":
            return self._exec_ble(task, seen_entities=seen_entities)
        if task.modality == "sdr_iq":
            return self._exec_sdr(task, seen_entities=seen_entities)
        if task.modality == "cellular":
            return self._exec_cellular(task, seen_entities=seen_entities)
        if task.modality == "subghz":
            return self._exec_subghz(task, seen_entities=seen_entities)
        raise ValueError(f"unsupported modality {task.modality!r}")

    def _exec_wifi(self, task: ObsTask, *, seen_entities: int) -> ExecutionResult:
        ch = _wifi_mhz_to_channel(task.freq_mhz)
        ms = max(100, min(30_000, int(round(task.duration_s * 1000.0))))
        cmd = f"UWIFI channel={ch} ms={ms}"
        t0 = self._clock()
        line, all_lines = self._s3_send_and_expect(cmd, ("UWIFI ",), timeout_s=max(5.0, ms / 1000.0 + 4.0))
        wall_s = max(0.0, self._clock() - t0)
        bytes_out = sum(len(x) + 1 for x in all_lines)
        if line is None or not line.startswith("UWIFI "):
            return ExecutionResult(
                outcome=ObservationOutcome(ObsState.INVALID_DATA, 0, 0, 0.0, fault_reason="uwifi_timeout_or_err"),
                actual_total_s=round(wall_s, 6),
                actual_obs_s=round(ms / 1000.0, 6),
                bytes_out=bytes_out,
                cli_command=cmd,
                raw_metrics={"reply": line},
            )
        _, kv = _parse_kv_line(line)
        ok = kv.get("ok") == "1"
        guard_ok = kv.get("guard_ok", "1") == "1"
        frames = int(kv.get("frames", "0"))
        acq_us = int(kv["acquire_us"]) if "acquire_us" in kv else None
        cap_us = int(kv["capture_us"]) if "capture_us" in kv else None
        rel_us = int(kv["release_us"]) if "release_us" in kv else None
        obs_s = (cap_us / 1e6) if (cap_us is not None and cap_us > 0) else (ms / 1000.0)
        fw_setup_s = (acq_us / 1e6) if (acq_us is not None and acq_us >= 0) else None
        fw_restore_s = (rel_us / 1e6) if (rel_us is not None and rel_us >= 0) else None

        if not ok or not guard_ok:
            outcome = ObservationOutcome(
                ObsState.INVALID_DATA, 0, 0, 0.0, fault_reason=f"uwifi_{kv.get('step', 'err')}"
            )
        elif frames <= 0:
            outcome = ObservationOutcome(ObsState.OBSERVED_NO_SIGNAL, 0, 0, 0.0)
        else:
            rem_frac = max(0.10, math.exp(-float(seen_entities) / 30.0))
            disc = MODALITY_VALUE_WEIGHTS["wifi"] * (0.30 + 0.70 * rem_frac) * min(1.0, math.log1p(frames) / math.log1p(15.0))
            outcome = ObservationOutcome(ObsState.OBSERVED_SIGNAL, frames, max(1, frames // 5), round(disc, 6))

        # Only expose split as directly measured if firmware timers cover wall overhead within 2 ms.
        wall_ov = max(0.0, wall_s - obs_s)
        split_covers_wall = (
            fw_setup_s is not None
            and fw_restore_s is not None
            and abs((fw_setup_s + fw_restore_s) - wall_ov) <= 0.002
        )
        return ExecutionResult(
            outcome=outcome,
            actual_total_s=round(wall_s, 6),
            actual_obs_s=round(obs_s, 6),
            actual_setup_s=round(fw_setup_s, 6) if split_covers_wall else None,
            actual_restore_s=round(fw_restore_s, 6) if split_covers_wall else None,
            bytes_out=bytes_out,
            cli_command=cmd,
            raw_metrics={
                "frames": frames,
                "guard_ok": guard_ok,
                "firmware_acquire_s": round(fw_setup_s, 6) if fw_setup_s is not None else None,
                "firmware_release_s": round(fw_restore_s, 6) if fw_restore_s is not None else None,
            },
        )

    def _exec_ble(self, task: ObsTask, *, seen_entities: int) -> ExecutionResult:
        ms = max(100, min(15_000, int(round(task.duration_s * 1000.0))))
        cmd = f"UBLE ms={ms}"
        t0 = self._clock()
        line, all_lines = self._s3_send_and_expect(cmd, ("UBLE ",), timeout_s=max(5.0, ms / 1000.0 + 4.0))
        wall_s = max(0.0, self._clock() - t0)
        bytes_out = sum(len(x) + 1 for x in all_lines)
        if line is None or not line.startswith("UBLE "):
            return ExecutionResult(
                outcome=ObservationOutcome(ObsState.INVALID_DATA, 0, 0, 0.0, fault_reason="uble_timeout_or_err"),
                actual_total_s=round(wall_s, 6),
                actual_obs_s=round(ms / 1000.0, 6),
                bytes_out=bytes_out,
                cli_command=cmd,
                raw_metrics={"reply": line},
            )
        _, kv = _parse_kv_line(line)
        ok = kv.get("ok") == "1"
        guard_ok = kv.get("guard_ok", "1") == "1"
        adv = int(kv.get("adv", "0"))
        uniq = int(kv.get("unique_addr", "0"))
        if not ok or not guard_ok:
            outcome = ObservationOutcome(
                ObsState.INVALID_DATA, 0, 0, 0.0, fault_reason=f"uble_{kv.get('step', 'err')}"
            )
        elif adv <= 0:
            outcome = ObservationOutcome(ObsState.OBSERVED_NO_SIGNAL, 0, 0, 0.0)
        else:
            rem_frac = max(0.10, math.exp(-float(seen_entities) / 30.0))
            disc = MODALITY_VALUE_WEIGHTS["ble"] * (0.30 + 0.70 * rem_frac) * min(1.0, math.log1p(adv) / math.log1p(15.0))
            outcome = ObservationOutcome(ObsState.OBSERVED_SIGNAL, adv, max(1, uniq), round(disc, 6))

        # UBLE does not emit separate acquire_us/release_us -> split stays None (estimated_from_total).
        return ExecutionResult(
            outcome=outcome,
            actual_total_s=round(wall_s, 6),
            actual_obs_s=round(ms / 1000.0, 6),
            actual_setup_s=None,
            actual_restore_s=None,
            bytes_out=bytes_out,
            cli_command=cmd,
            raw_metrics={"adv": adv, "unique_addr": uniq, "guard_ok": guard_ok},
        )

    def _exec_sdr(self, task: ObsTask, *, seen_entities: int) -> ExecutionResult:
        freq = max(1842, min(2700, int(round(task.freq_mhz))))
        samples = max(256, min(16380, task.samples if task.samples > 0 else 4096))
        rate = 16
        cmd = f"USDR freq={freq} samples={samples} rate={rate} gain=auto"
        t0 = self._clock()
        line, all_lines = self._s3_send_and_expect(cmd, ("USDR ",), timeout_s=8.0)
        wall_s = max(0.0, self._clock() - t0)
        bytes_out = sum(len(x) + 1 for x in all_lines)
        if line is None or not line.startswith("USDR "):
            return ExecutionResult(
                outcome=ObservationOutcome(ObsState.INVALID_DATA, 0, 0, 0.0, fault_reason="usdr_timeout_or_err"),
                actual_total_s=round(wall_s, 6),
                actual_obs_s=round(samples / float(rate * 1_000_000), 6),
                bytes_out=bytes_out,
                cli_command=cmd,
                raw_metrics={"reply": line},
            )
        _, kv = _parse_kv_line(line)
        ok = kv.get("ok") == "1"
        guard_ok = kv.get("guard_ok", "1") == "1"
        pll_ok = kv.get("pll_in_window", "1") == "1"
        clipped = int(kv.get("clipped", "0"))
        power_mean = float(kv.get("power_mean", "0.0"))
        acq_us = int(kv["acquire_us"]) if "acquire_us" in kv else None
        cap_us = int(kv["capture_us"]) if "capture_us" in kv else None
        rel_us = int(kv["release_us"]) if "release_us" in kv else None
        obs_s = (cap_us / 1e6) if (cap_us is not None and cap_us > 0) else (samples / float(rate * 1_000_000))
        fw_setup_s = (acq_us / 1e6) if (acq_us is not None and acq_us >= 0) else None
        fw_restore_s = (rel_us / 1e6) if (rel_us is not None and rel_us >= 0) else None

        if not ok or not guard_ok or not pll_ok:
            outcome = ObservationOutcome(
                ObsState.INVALID_DATA, 0, 0, 0.0, fault_reason="usdr_pll_or_guard_fail"
            )
        elif clipped > max(16, samples // 10):
            outcome = ObservationOutcome(ObsState.INVALID_DATA, 0, 0, 0.0, fault_reason="adc_clipped")
        elif power_mean > 250.0:
            rem_frac = max(0.10, math.exp(-float(seen_entities) / 25.0))
            disc = MODALITY_VALUE_WEIGHTS["sdr_iq"] * (0.30 + 0.70 * rem_frac) * min(1.0, math.log1p(power_mean) / math.log1p(5000.0))
            outcome = ObservationOutcome(ObsState.OBSERVED_SIGNAL, 1, 1, round(disc, 6))
        else:
            outcome = ObservationOutcome(ObsState.OBSERVED_NO_SIGNAL, 0, 0, 0.0)

        wall_ov = max(0.0, wall_s - obs_s)
        split_covers_wall = (
            fw_setup_s is not None
            and fw_restore_s is not None
            and abs((fw_setup_s + fw_restore_s) - wall_ov) <= 0.002
        )
        return ExecutionResult(
            outcome=outcome,
            actual_total_s=round(wall_s, 6),
            actual_obs_s=round(obs_s, 6),
            actual_setup_s=round(fw_setup_s, 6) if split_covers_wall else None,
            actual_restore_s=round(fw_restore_s, 6) if split_covers_wall else None,
            bytes_out=bytes_out,
            cli_command=cmd,
            raw_metrics={
                "power_mean": power_mean,
                "clipped": clipped,
                "pll_in_window": pll_ok,
                "firmware_acquire_s": round(fw_setup_s, 6) if fw_setup_s is not None else None,
                "firmware_release_s": round(fw_restore_s, 6) if fw_restore_s is not None else None,
            },
        )

    def _exec_cellular(self, task: ObsTask, *, seen_entities: int) -> ExecutionResult:
        freq = max(1842, min(2700, int(round(task.freq_mhz))))
        is_nr = "nr" in task.task_id.lower() or "nr" in task.label.lower()
        bursts = max(1, min(20, 8 if is_nr else 12))
        prefix = "UNR_SCAN" if is_nr else "ULTE_SCAN"
        cmd = f"{prefix} freq={freq} bursts={bursts}"
        t0 = self._clock()
        line, all_lines = self._s3_send_and_expect(cmd, (prefix + " ",), timeout_s=10.0)
        wall_s = max(0.0, self._clock() - t0)
        bytes_out = sum(len(x) + 1 for x in all_lines)
        if line is None or not line.startswith(prefix + " "):
            return ExecutionResult(
                outcome=ObservationOutcome(ObsState.INVALID_DATA, 0, 0, 0.0, fault_reason="cell_timeout_or_err"),
                actual_total_s=round(wall_s, 6),
                actual_obs_s=round(task.duration_s, 6),
                bytes_out=bytes_out,
                cli_command=cmd,
                raw_metrics={"reply": line},
            )
        _, kv = _parse_kv_line(line)
        ok = kv.get("ok") == "1"
        detected = kv.get("detected") == "1"
        mib_ok = kv.get("mib_ok") == "1"
        papr_db = float(kv.get("best_papr_db", "0.0"))
        cap_us = int(kv["capture_us"]) if "capture_us" in kv else None
        obs_s = (cap_us / 1e6) if (cap_us is not None and cap_us > 0) else task.duration_s

        if not ok:
            outcome = ObservationOutcome(ObsState.INVALID_DATA, 0, 0, 0.0, fault_reason="cell_scan_fail")
        elif detected:
            rem_frac = max(0.10, math.exp(-float(seen_entities) / 20.0))
            bonus = 1.0 if mib_ok else 0.65
            disc = MODALITY_VALUE_WEIGHTS["cellular"] * bonus * (0.35 + 0.65 * rem_frac)
            outcome = ObservationOutcome(ObsState.OBSERVED_SIGNAL, 1, 1 if mib_ok else 0, round(disc, 6))
        else:
            outcome = ObservationOutcome(ObsState.OBSERVED_NO_SIGNAL, 0, 0, 0.0)

        return ExecutionResult(
            outcome=outcome,
            actual_total_s=round(wall_s, 6),
            actual_obs_s=round(obs_s, 6),
            actual_setup_s=None,
            actual_restore_s=None,
            bytes_out=bytes_out,
            cli_command=cmd,
            raw_metrics={"detected": detected, "mib_ok": mib_ok, "best_papr_db": papr_db},
        )

    def _exec_subghz(self, task: ObsTask, *, seen_entities: int) -> ExecutionResult:
        if self._flipper_transport is None:
            raise RuntimeError("Flipper Sub-GHz transport not connected")
        import run_subghz_passive_test as sgtest

        freq_hz = int(round(task.freq_mhz * 1_000_000.0))
        probe = self._flipper_transport.run_passive_rx(
            self._flipper_mode,
            freq_hz,
            dwell_s=max(0.05, min(5.0, task.duration_s)),
            device=0,
        )
        parsed = sgtest.parse_flipper_subghz_output(
            probe["lines"],
            band="ism_868_eu" if freq_hz >= 800_000_000 else "ism_433",
            freq_hz=freq_hz,
            seq=1,
            dwell_ms=int(round(task.duration_s * 1000.0)),
            tick_ms=int(round(self._clock() * 1000.0)),
        )
        if (
            self.flipper_cli_mode == "auto"
            and self._flipper_mode == "rx_carrier"
            and probe["prompt_returned_early"]
            and parsed["unsupported_reason"] is not None
        ):
            self._flipper_mode = "rx"
            probe = self._flipper_transport.run_passive_rx(
                self._flipper_mode,
                freq_hz,
                dwell_s=max(0.05, min(5.0, task.duration_s)),
                device=0,
            )
            parsed = sgtest.parse_flipper_subghz_output(
                probe["lines"],
                band="ism_868_eu" if freq_hz >= 800_000_000 else "ism_433",
                freq_hz=freq_hz,
                seq=1,
                dwell_ms=int(round(task.duration_s * 1000.0)),
                tick_ms=int(round(self._clock() * 1000.0)),
            )

        if not probe["idle_recovered"]:
            outcome = ObservationOutcome(ObsState.INVALID_DATA, 0, 0, 0.0, fault_reason="flipper_teardown_err")
        elif parsed["rssi_samples_dbm"]:
            peak_dbm = max(parsed["rssi_samples_dbm"])
            if peak_dbm > -92.0:
                rem_frac = max(0.10, math.exp(-float(seen_entities) / 25.0))
                disc = MODALITY_VALUE_WEIGHTS["subghz"] * (0.35 + 0.65 * rem_frac)
                outcome = ObservationOutcome(ObsState.OBSERVED_SIGNAL, len(parsed["rssi_samples_dbm"]), 1, round(disc, 6))
            else:
                outcome = ObservationOutcome(ObsState.OBSERVED_NO_SIGNAL, 0, 0, 0.0)
        elif parsed["decoded_lines"]:
            rem_frac = max(0.10, math.exp(-float(seen_entities) / 25.0))
            disc = MODALITY_VALUE_WEIGHTS["subghz"] * (0.35 + 0.65 * rem_frac)
            outcome = ObservationOutcome(ObsState.OBSERVED_SIGNAL, len(parsed["decoded_lines"]), 1, round(disc, 6))
        else:
            outcome = ObservationOutcome(ObsState.OBSERVED_NO_SIGNAL, 0, 0, 0.0)

        tune_s = probe["tune_setup_s"]
        teardown_s = probe["teardown_s"]
        split_ok = (
            tune_s is not None
            and abs((float(tune_s) + float(teardown_s)) - float(probe["overhead_s"])) <= 0.005
        )
        return ExecutionResult(
            outcome=outcome,
            actual_total_s=float(probe["total_elapsed_s"]),
            actual_obs_s=float(probe["actual_dwell_s"]),
            actual_setup_s=round(float(tune_s), 6) if split_ok else None,
            actual_restore_s=round(float(teardown_s), 6) if split_ok else None,
            bytes_out=int(probe["raw_bytes"]),
            cli_command=str(probe["command"]),
            raw_metrics={
                "cli_mode": self._flipper_mode,
                "rssi_samples_count": len(parsed["rssi_samples_dbm"]),
                "decoded_lines_count": len(parsed["decoded_lines"]),
                "idle_recovered": probe["idle_recovered"],
            },
        )

    def device_health(self) -> dict[str, Any]:
        return {
            "is_live": True,
            "simulated": False,
            "source": self.source_label,
            "rx_only_verified": all(is_allowed_s3_passive_command(c) for c in self.s3_commands_sent),
            "s3_commands_sent_count": len(self.s3_commands_sent),
            "s3_uinfo": dict(self.s3_uinfo),
            "s3_last_ustatus": dict(self.s3_last_ustatus),
            "s3_last_umem": dict(self.s3_last_umem),
            "flipper_attached": self.flipper_port is not None or self._flipper_serial_factory is not None,
            "flipper_idle_ok": self.flipper_idle_ok,
        }


def default_live_observation_tasks(
    *,
    include_subghz: bool = True,
    uart_baud: int = 115200,
) -> list[ObsTask]:
    """Return a balanced strictly passive multi-protocol task set for live/mock experiments."""
    tasks = [
        ObsTask("wifi_ch1", "wifi", 2412.0, 20.0, 0.50, deadline_s=10.0, uart_baud=uart_baud, label="Wi-Fi ch1"),
        ObsTask("wifi_ch6", "wifi", 2437.0, 20.0, 0.50, deadline_s=8.0, uart_baud=uart_baud, label="Wi-Fi ch6"),
        ObsTask("wifi_ch11", "wifi", 2462.0, 20.0, 0.50, deadline_s=12.0, uart_baud=uart_baud, label="Wi-Fi ch11"),
        ObsTask("ble_adv", "ble", 2402.0, 2.0, 0.50, deadline_s=10.0, uart_baud=uart_baud, label="BLE Adv"),
        ObsTask(
            "sdr_iq_2437",
            "sdr_iq",
            2437.0,
            16.0,
            0.05,
            deadline_s=12.0,
            samples=4096,
            uart_baud=uart_baud,
            label="SDR IQ 2437",
        ),
        ObsTask(
            "cell_lte_b1",
            "cellular",
            2140.0,
            10.0,
            0.42,
            deadline_s=14.0,
            uart_baud=uart_baud,
            label="LTE B1 Scan",
        ),
    ]
    if include_subghz:
        tasks.extend([
            ObsTask("subghz_433", "subghz", 433.92, 1.74, 0.25, deadline_s=9.0, uart_baud=uart_baud, label="Sub-GHz 433 ISM"),
            ObsTask("subghz_868", "subghz", 868.35, 0.60, 0.25, deadline_s=12.0, uart_baud=uart_baud, label="Sub-GHz 868 EU"),
        ])
    return tasks


def _select_policy_action(
    policy: str,
    *,
    admitted_tasks: list[ObsTask],
    feasible: list[tuple[ObsTask, ResourceCost]],
    beliefs: dict[str, TaskBelief],
    j_scores: dict[str, float],
    now_s: float,
    budget: ResourceBudget,
    used_bytes: int,
    rr_cursor: int,
    total_valid_visits: int,
    trace_modalities: list[str],
    mod_task_counts: dict[str, int],
    worst_case_switch_time_s: dict[str, float],
    fairness_floor: float,
) -> tuple[ObsTask, ResourceCost, dict[str, float], str, int]:
    """Select the next observation action for ``FixedScan``, ``RoundRobin``, ``EDF``, ``UCB``, or ``ucb_fair``."""
    feas_map = {t.task_id: (t, c) for t, c in feasible}

    if policy in ("FixedScan", "RoundRobin"):
        chosen_pair: tuple[ObsTask, ResourceCost] | None = None
        next_cursor = rr_cursor
        for offset in range(len(admitted_tasks)):
            cand = admitted_tasks[(rr_cursor + offset) % len(admitted_tasks)]
            if cand.task_id in feas_map:
                chosen_pair = feas_map[cand.task_id]
                next_cursor = (rr_cursor + offset + 1) % len(admitted_tasks)
                break
        assert chosen_pair is not None
        rationale = "fixed_sweep_order" if policy == "FixedScan" else "round_robin_cyclic_order"
        return chosen_pair[0], chosen_pair[1], dict(j_scores), rationale, next_cursor

    if policy == "EDF":
        edf_scores: dict[str, float] = {}
        unvisited = [(t, c) for t, c in feasible if beliefs[t.task_id].valid_visits == 0]
        if unvisited:
            for t, _c in feasible:
                dl = t.deadline_s if t.deadline_s is not None else 1e6
                edf_scores[t.task_id] = -dl if beliefs[t.task_id].valid_visits == 0 else -1e9
            chosen_task, chosen_cost = min(
                unvisited,
                key=lambda tc: (tc[0].deadline_s if tc[0].deadline_s is not None else 1e6, tc[0].task_id),
            )
            return chosen_task, chosen_cost, edf_scores, "edf_unvisited_shortest_deadline", rr_cursor

        ready: list[tuple[ObsTask, ResourceCost, float]] = []
        for t, c in feasible:
            b = beliefs[t.task_id]
            dl = t.deadline_s if t.deadline_s is not None else 60.0
            last_t = b.last_valid_end_s if b.last_valid_end_s is not None else 0.0
            age = now_s - last_t
            slack = (last_t + dl) - (now_s + c.total_time_s)
            edf_scores[t.task_id] = -slack
            if b.fault_streak > 0 and b.last_attempt_end_s is not None:
                retry_wait = min(dl, 2.0 * float(b.fault_streak))
                if (now_s - b.last_attempt_end_s) < retry_wait:
                    continue
            if age >= 0.45 * dl:
                ready.append((t, c, slack))
        if ready:
            chosen_task, chosen_cost, slack_val = min(ready, key=lambda item: (item[2], item[0].task_id))
            return chosen_task, chosen_cost, edf_scores, f"edf_min_slack({slack_val:.2f}s)", rr_cursor

        chosen_task, chosen_cost = max(
            feasible,
            key=lambda tc: (
                (now_s - (beliefs[tc[0].task_id].last_valid_end_s or 0.0)) / (tc[0].deadline_s or 60.0)
            ),
        )
        return chosen_task, chosen_cost, edf_scores, "edf_work_conserving_staleness", rr_cursor

    if policy == "ucb_fair":
        def _in_fault_backoff(task_obj: ObsTask) -> bool:
            b_obj = beliefs[task_obj.task_id]
            if b_obj.fault_streak <= 0 or b_obj.last_attempt_end_s is None:
                return False
            dl_v = task_obj.deadline_s if task_obj.deadline_s is not None else 60.0
            retry_wait = min(dl_v, 2.0 * float(b_obj.fault_streak))
            return (now_s - b_obj.last_attempt_end_s) < retry_wait

        unsampled_feas = [
            (t, c) for t, c in feasible if beliefs[t.task_id].last_state == ObsState.UNSAMPLED
        ]
        if unsampled_feas:
            chosen_task, chosen_cost = min(
                unsampled_feas,
                key=lambda tc: (
                    tc[0].deadline_s if tc[0].deadline_s is not None else 1e6,
                    -j_scores[tc[0].task_id],
                    tc[0].task_id,
                ),
            )
            return chosen_task, chosen_cost, dict(j_scores), "ucb_fair_initial_probe", rr_cursor

        byte_overload_scale = 1.0
        heavy_byte_thresh = 0.0
        if budget.max_bytes_out is not None:
            rem_time = max(budget.max_time_s - now_s, 1.0)
            rem_bytes = max(float(budget.max_bytes_out - used_bytes), 0.0)
            avail_bps = rem_bytes / rem_time
            total_nom_bps = sum(
                float(c.bytes_out) / float(t.deadline_s)
                for t, c in feasible
                if t.deadline_s is not None
            )
            if avail_bps > 0.0 and total_nom_bps > 0.85 * avail_bps:
                byte_overload_scale = total_nom_bps / max(0.80 * avail_bps, 1.0)
                heavy_byte_thresh = 0.02 * float(budget.max_bytes_out)

        dl_obligations: list[tuple[ObsTask, ResourceCost, float, float]] = []
        for t, c in feasible:
            if t.deadline_s is None or _in_fault_backoff(t):
                continue
            b = beliefs[t.task_id]
            ref_t = b.last_valid_end_s if b.last_valid_end_s is not None else 0.0
            c_sw = worst_case_switch_time_s[t.task_id]
            eff_period = float(t.deadline_s)
            if byte_overload_scale > 1.0 and float(c.bytes_out) >= heavy_byte_thresh:
                eff_period = float(t.deadline_s) * byte_overload_scale
            retry_cushion = (
                min(0.28 * eff_period, 2.1 + c_sw)
                if b.fault_streak == 0 and byte_overload_scale <= 1.0
                else 0.0
            )
            eff_abs_dl = ref_t + max(c_sw, eff_period - retry_cushion)
            dl_obligations.append((t, c, eff_abs_dl, c_sw))
        dl_obligations.sort(key=lambda item: (item[2], item[0].task_id))

        if dl_obligations:
            def _is_deadline_safe(cand_t: ObsTask, cand_c: ResourceCost) -> bool:
                rem_cum = cand_c.total_time_s
                for t_dl, _c_dl, abs_dl, c_sw in dl_obligations:
                    if t_dl.task_id == cand_t.task_id:
                        continue
                    rem_cum += c_sw
                    if now_s + rem_cum > abs_dl - 1e-6:
                        return False
                return True

            safe_pool = [(t, c) for t, c in feasible if _is_deadline_safe(t, c)]
        else:
            safe_pool = list(feasible)

        if not safe_pool:
            chosen_task, chosen_cost = dl_obligations[0][0], dl_obligations[0][1]
            slack_now = dl_obligations[0][2] - (now_s + chosen_cost.total_time_s)
            return chosen_task, chosen_cost, dict(j_scores), f"ucb_fair_edf_slack_guard({slack_now:.2f}s)", rr_cursor
        if len(safe_pool) == 1:
            return safe_pool[0][0], safe_pool[0][1], dict(j_scores), "ucb_fair_edf_only_safe_candidate", rr_cursor

        fair_pool = safe_pool
        fair_triggered = False
        if len(trace_modalities) > 1 and total_valid_visits >= len(admitted_tasks):
            mod_rates = {
                m: (
                    sum(beliefs[t.task_id].valid_visits for t in admitted_tasks if t.modality == m)
                    / float(mod_task_counts[m])
                )
                for m in trace_modalities
            }
            mean_rate = statistics.fmean(mod_rates.values())
            if mean_rate > 0.0:
                lagging_mods = {
                    m for m, r_val in mod_rates.items() if r_val < fairness_floor * mean_rate
                }
                lag_candidates = [
                    (t, c)
                    for t, c in safe_pool
                    if t.modality in lagging_mods and not _in_fault_backoff(t)
                ]
                if lag_candidates:
                    fair_pool = lag_candidates
                    fair_triggered = True

        chosen_task, chosen_cost = max(fair_pool, key=lambda tc: (j_scores[tc[0].task_id], tc[0].task_id))
        rationale = (
            f"ucb_fair_coverage_floor({chosen_task.modality})"
            if fair_triggered
            else f"ucb_fair_max_J({j_scores[chosen_task.task_id]:.3f}/s)"
        )
        return chosen_task, chosen_cost, dict(j_scores), rationale, rr_cursor

    # Unconstrained UCB
    unsampled_feas = [
        (t, c) for t, c in feasible if beliefs[t.task_id].last_state == ObsState.UNSAMPLED
    ]
    if unsampled_feas:
        chosen_task, chosen_cost = max(
            unsampled_feas, key=lambda tc: (j_scores[tc[0].task_id], tc[0].task_id)
        )
        return chosen_task, chosen_cost, dict(j_scores), "ucb_initial_probe_max_J", rr_cursor

    chosen_task, chosen_cost = max(feasible, key=lambda tc: (j_scores[tc[0].task_id], tc[0].task_id))
    return chosen_task, chosen_cost, dict(j_scores), f"ucb_max_J({j_scores[chosen_task.task_id]:.3f}/s)", rr_cursor


class LiveMultiprotocolRunner:
    """Executes WP6 scheduling policies against any pluggable ``ObservationExecutor``.

    Wires ``FixedScan``, ``RoundRobin``, ``EDF``, ``UCB``, and ``ucb_fair``
    (``UCB-Fair``) to ``MockObservationExecutor`` or ``LiveHardwareExecutor``,
    recording full per-step decision ledgers, actual measured ``t_total_s`` per
    modality, missed deadlines, modality coverage, Jain fairness, and 3-state
    observation counts.
    """

    def __init__(
        self,
        executor: ObservationExecutor,
        *,
        resource_model: HardwareResourceModel | None = None,
        explore_c: float = 0.55,
        half_life_s: float = 45.0,
        fairness_floor: float = 0.65,
    ) -> None:
        self.executor = executor
        self.resource_model = resource_model or HardwareResourceModel()
        self.explore_c = float(explore_c)
        self.half_life_s = float(half_life_s)
        self.fairness_floor = float(fairness_floor)

    def run_policy(
        self,
        policy: str,
        tasks: Iterable[ObsTask],
        *,
        budget: ResourceBudget | None = None,
        duration_s: float = 30.0,
    ) -> dict[str, Any]:
        """Run one policy to budget exhaustion against ``self.executor``."""
        pol = normalize_policy_name(policy)
        eff_budget = budget or ResourceBudget(max_time_s=duration_s)
        task_list = list(tasks)
        avail_mods = set(self.executor.available_modalities())

        rejected_non_rx = [t.task_id for t in task_list if not t.rx_only]
        skipped_unavailable_mods = sorted({t.modality for t in task_list if t.rx_only and t.modality not in avail_mods})
        admitted_tasks = [t for t in task_list if t.rx_only and t.modality in avail_mods]
        if not admitted_tasks:
            raise ValueError("no rx_only=True tasks match executor available modalities")

        trace_modalities = [m for m in MODALITIES if any(t.modality == m for t in admitted_tasks)]
        mod_task_counts = {m: sum(1 for t in admitted_tasks if t.modality == m) for m in trace_modalities}
        worst_case_switch_time_s = {
            t.task_id: self.resource_model.estimate_cost(
                t,
                prev_task=None,
                allow_same_slot_fastpath=False,
                uart_baud_override=eff_budget.uart_baud_override,
            ).total_time_s
            for t in admitted_tasks
        }

        beliefs: dict[str, TaskBelief] = {
            t.task_id: TaskBelief(task_id=t.task_id, modality=t.modality) for t in admitted_tasks
        }
        ledger: list[dict[str, Any]] = []
        per_mod_samples: dict[str, list[dict[str, Any]]] = {m: [] for m in trace_modalities}

        now_s = 0.0
        used_energy_j = 0.0
        used_bytes = 0
        step = 0
        rr_cursor = 0
        prev_task: ObsTask | None = None
        total_valid_visits = 0
        stop_reason = "budget_time_exhausted"

        total_realized_di = 0.0
        valid_obs_s = 0.0
        total_obs_s = 0.0
        total_overhead_s = 0.0
        task_switches = 0
        modality_switches = 0
        deadline_checks = 0
        deadline_misses = 0
        fault_reason_counts: dict[str, int] = {}

        while True:
            feasible: list[tuple[ObsTask, ResourceCost]] = []
            blocked_by = {"time": 0, "energy": 0, "bytes": 0}
            for task in admitted_tasks:
                est_cost = self.resource_model.estimate_cost(
                    task,
                    prev_task=prev_task,
                    allow_same_slot_fastpath=(pol != "FixedScan"),
                    uart_baud_override=eff_budget.uart_baud_override,
                )
                if now_s + est_cost.total_time_s > eff_budget.max_time_s + 1e-9:
                    blocked_by["time"] += 1
                    continue
                if eff_budget.max_energy_j is not None and used_energy_j + est_cost.energy_j > eff_budget.max_energy_j + 1e-9:
                    blocked_by["energy"] += 1
                    continue
                if eff_budget.max_bytes_out is not None and used_bytes + est_cost.bytes_out > eff_budget.max_bytes_out:
                    blocked_by["bytes"] += 1
                    continue
                feasible.append((task, est_cost))

            if not feasible:
                if blocked_by["bytes"] > 0 and blocked_by["time"] == 0 and blocked_by["energy"] == 0:
                    stop_reason = "budget_bytes_exhausted"
                elif blocked_by["energy"] > 0 and blocked_by["time"] == 0:
                    stop_reason = "budget_energy_exhausted"
                else:
                    stop_reason = "budget_time_exhausted"
                break

            j_scores: dict[str, float] = {}
            pred_di_map: dict[str, float] = {}
            for task, cost in feasible:
                b = beliefs[task.task_id]
                pred_di = b.predicted_delta_i(
                    now_s,
                    total_valid_visits=total_valid_visits,
                    explore_c=self.explore_c,
                    half_life_s=self.half_life_s,
                    include_ucb=(pol in ("UCB", "ucb_fair")),
                )
                pred_di_map[task.task_id] = pred_di
                j_scores[task.task_id] = pred_di / max(cost.total_time_s, 1e-9)

            chosen_task, pred_cost, candidate_scores, rationale, rr_cursor = _select_policy_action(
                pol,
                admitted_tasks=admitted_tasks,
                feasible=feasible,
                beliefs=beliefs,
                j_scores=j_scores,
                now_s=now_s,
                budget=eff_budget,
                used_bytes=used_bytes,
                rr_cursor=rr_cursor,
                total_valid_visits=total_valid_visits,
                trace_modalities=trace_modalities,
                mod_task_counts=mod_task_counts,
                worst_case_switch_time_s=worst_case_switch_time_s,
                fairness_floor=self.fairness_floor,
            )

            start_s = now_s
            belief = beliefs[chosen_task.task_id]
            exec_res = self.executor.execute(
                chosen_task,
                now_s=start_s,
                seen_entities=belief.seen_entities,
                prev_task=prev_task,
            )
            if not exec_res.rx_only_verified:
                raise S3RxOnlyViolationError(
                    f"executor failed rx_only verification on step {step} ({chosen_task.task_id})"
                )

            actual_total_s = max(1e-6, float(exec_res.actual_total_s))
            actual_obs_s = max(0.0, min(actual_total_s, float(exec_res.actual_obs_s)))
            actual_overhead_s = max(0.0, actual_total_s - actual_obs_s)
            split_measured = (
                exec_res.actual_setup_s is not None and exec_res.actual_restore_s is not None
            )
            if split_measured:
                realized_setup = float(exec_res.actual_setup_s)  # type: ignore[arg-type]
                realized_restore = float(exec_res.actual_restore_s)  # type: ignore[arg-type]
            else:
                realized_setup = 0.5 * actual_overhead_s
                realized_restore = actual_overhead_s - realized_setup

            prov_entry = self.resource_model.provenance_table()[chosen_task.modality]
            energy_j = (
                float(exec_res.energy_j)
                if exec_res.energy_j is not None
                else float(prov_entry["power_active_w"]) * actual_obs_s
                + float(prov_entry["power_overhead_w"]) * actual_overhead_s
            )
            realized_cost = ResourceCost(
                t_setup_s=realized_setup,
                t_obs_s=actual_obs_s,
                t_restore_s=realized_restore,
                bytes_out=int(exec_res.bytes_out),
                energy_j=energy_j,
            )

            end_s = start_s + actual_total_s
            deadline_met: bool | None = None
            if chosen_task.deadline_s is not None:
                deadline_checks += 1
                ref_t = belief.last_valid_end_s if belief.last_valid_end_s is not None else 0.0
                revisit_s = end_s - ref_t
                deadline_met = revisit_s <= chosen_task.deadline_s + 1e-6
                if not deadline_met:
                    deadline_misses += 1

            realized_di = belief.update(
                exec_res.outcome.obs_state,
                realized_discovery=exec_res.outcome.realized_discovery,
                cost=realized_cost,
                end_s=end_s,
                novel_entities=exec_res.outcome.novel_entities,
                half_life_s=self.half_life_s,
            )

            if exec_res.outcome.obs_state == ObsState.INVALID_DATA:
                rk = exec_res.outcome.fault_reason or "unknown_fault"
                fault_reason_counts[rk] = fault_reason_counts.get(rk, 0) + 1
            else:
                total_valid_visits += 1
                valid_obs_s += actual_obs_s

            if prev_task is not None:
                if prev_task.task_id != chosen_task.task_id:
                    task_switches += 1
                if prev_task.modality != chosen_task.modality:
                    modality_switches += 1

            per_mod_samples[chosen_task.modality].append({
                "t_total_s": actual_total_s,
                "obs_s": actual_obs_s,
                "overhead_s": actual_overhead_s,
                "setup_s": exec_res.actual_setup_s,
                "restore_s": exec_res.actual_restore_s,
                "split_measured": split_measured,
                "bytes_out": int(exec_res.bytes_out),
                "raw_metrics": dict(exec_res.raw_metrics),
            })

            ledger.append({
                "step": step,
                "timestamp_s": round(start_s, 6),
                "end_s": round(end_s, 6),
                "policy": pol,
                "chosen": {
                    "task_id": chosen_task.task_id,
                    "modality": chosen_task.modality,
                    "freq_mhz": chosen_task.freq_mhz,
                    "bandwidth_mhz": chosen_task.bandwidth_mhz,
                    "duration_s": chosen_task.duration_s,
                },
                "candidate_scores": {k: round(v, 6) for k, v in candidate_scores.items()},
                "predicted_delta_i": round(pred_di_map[chosen_task.task_id], 6),
                "predicted_j": round(j_scores[chosen_task.task_id], 6),
                "predicted_cost": pred_cost.to_dict(),
                "actual_timing": {
                    "t_total_s": round(actual_total_s, 6),
                    "obs_s": round(actual_obs_s, 6),
                    "overhead_s": round(actual_overhead_s, 6),
                    "setup_s": round(exec_res.actual_setup_s, 6) if exec_res.actual_setup_s is not None else None,
                    "restore_s": round(exec_res.actual_restore_s, 6) if exec_res.actual_restore_s is not None else None,
                    "split_measured": split_measured,
                    "prediction_error_s": round(actual_total_s - pred_cost.total_time_s, 6),
                },
                "cost": realized_cost.to_dict(),
                "rationale": rationale,
                "cli_command": exec_res.cli_command,
                "rx_only_verified": exec_res.rx_only_verified,
                "obs_state": exec_res.outcome.obs_state.value,
                "fault_reason": exec_res.outcome.fault_reason,
                "realized_discovery": round(exec_res.outcome.realized_discovery, 6),
                "realized_delta_i": round(realized_di, 6),
                "deadline_met": deadline_met,
                "signal_events": exec_res.outcome.signal_events,
                "novel_entities": exec_res.outcome.novel_entities,
            })

            now_s = end_s
            used_energy_j += energy_j
            used_bytes += int(exec_res.bytes_out)
            total_realized_di += realized_di
            total_obs_s += actual_obs_s
            total_overhead_s += actual_overhead_s
            prev_task = chosen_task
            step += 1

        elapsed_s = max(now_s, 1e-9)
        total_steps = max(len(ledger), 1)
        signal_count = sum(b.signal_visits for b in beliefs.values())
        no_signal_count = sum(b.no_signal_visits for b in beliefs.values())
        invalid_count = sum(b.invalid_visits for b in beliefs.values())
        unsampled_tasks = sorted(
            tid for tid, b in beliefs.items() if b.last_state == ObsState.UNSAMPLED
        )

        per_modality: dict[str, dict[str, Any]] = {}
        actual_t_total_by_modality: dict[str, dict[str, Any]] = {}
        for mod in trace_modalities:
            mod_recs = [r for r in ledger if r["chosen"]["modality"] == mod]
            s_list = per_mod_samples[mod]
            t_vals = sorted(x["t_total_s"] for x in s_list)
            ov_vals = sorted(x["overhead_s"] for x in s_list)
            obs_vals = sorted(x["obs_s"] for x in s_list)
            mod_valid_obs_s = sum(
                r["actual_timing"]["obs_s"] for r in mod_recs if r["obs_state"] != ObsState.INVALID_DATA.value
            )
            mod_valid_visits = sum(
                1 for r in mod_recs if r["obs_state"] != ObsState.INVALID_DATA.value
            )
            t_cnt = mod_task_counts[mod]
            actual_t_total_by_modality[mod] = {
                "count": len(t_vals),
                "t_total_s_min": round(t_vals[0], 6) if t_vals else 0.0,
                "t_total_s_median": round(_percentile_sorted(t_vals, 50.0), 6) if t_vals else 0.0,
                "t_total_s_mean": round(statistics.fmean(t_vals), 6) if t_vals else 0.0,
                "t_total_s_p95": round(_percentile_sorted(t_vals, 95.0), 6) if t_vals else 0.0,
                "t_total_s_max": round(t_vals[-1], 6) if t_vals else 0.0,
                "obs_s_median": round(_percentile_sorted(obs_vals, 50.0), 6) if obs_vals else 0.0,
                "overhead_s_median": round(_percentile_sorted(ov_vals, 50.0), 6) if ov_vals else 0.0,
                "split_measured_count": sum(1 for x in s_list if x["split_measured"]),
            }
            per_modality[mod] = {
                "steps": len(mod_recs),
                "valid_visits": mod_valid_visits,
                "task_count": t_cnt,
                "visits_per_task": round(mod_valid_visits / float(max(t_cnt, 1)), 4),
                "wall_time_s": round(sum(r["actual_timing"]["t_total_s"] for r in mod_recs), 4),
                "obs_time_s": round(sum(r["actual_timing"]["obs_s"] for r in mod_recs), 4),
                "valid_obs_time_s": round(mod_valid_obs_s, 4),
                "overhead_time_s": round(sum(r["actual_timing"]["overhead_s"] for r in mod_recs), 4),
                "coverage_ratio": round(mod_valid_obs_s / elapsed_s, 5),
                "step_share": round(len(mod_recs) / float(total_steps), 5),
                "bytes_out": sum(r["cost"]["bytes_out"] for r in mod_recs),
                "energy_j": round(sum(r["cost"]["energy_j"] for r in mod_recs), 4),
                "realized_delta_i": round(sum(r["realized_delta_i"] for r in mod_recs), 4),
                "signal": sum(1 for r in mod_recs if r["obs_state"] == ObsState.OBSERVED_SIGNAL.value),
                "no_signal": sum(1 for r in mod_recs if r["obs_state"] == ObsState.OBSERVED_NO_SIGNAL.value),
                "invalid_data": sum(1 for r in mod_recs if r["obs_state"] == ObsState.INVALID_DATA.value),
                "actual_timing": actual_t_total_by_modality[mod],
            }

        per_modality_coverage_ratio = {m: per_modality[m]["coverage_ratio"] for m in trace_modalities}
        per_modality_step_share = {m: per_modality[m]["step_share"] for m in trace_modalities}
        jain_visits = jain_fairness_index([per_modality[m]["visits_per_task"] for m in trace_modalities])
        jain_obs = jain_fairness_index([per_modality[m]["valid_obs_time_s"] for m in trace_modalities])

        return {
            "policy": pol,
            "simulated": not self.executor.is_live,
            "source_label": self.executor.source_label,
            "rx_only_verified": all(r["rx_only_verified"] for r in ledger),
            "stop_reason": stop_reason,
            "rejected_non_rx_tasks": rejected_non_rx,
            "skipped_unavailable_modalities": skipped_unavailable_mods,
            "steps": len(ledger),
            "elapsed_s": round(now_s, 4),
            "budget": asdict(eff_budget),
            "total_realized_delta_i": round(total_realized_di, 4),
            "info_gain_per_s": round(total_realized_di / elapsed_s, 5),
            "info_gain_per_j": round(total_realized_di / max(used_energy_j, 1e-9), 5),
            "valid_obs_time_s": round(valid_obs_s, 4),
            "valid_capture_coverage_pct": round(100.0 * valid_obs_s / elapsed_s, 3),
            "overhead_time_s": round(total_overhead_s, 4),
            "overhead_tax_pct": round(100.0 * total_overhead_s / elapsed_s, 3),
            "task_switches": task_switches,
            "modality_switches": modality_switches,
            "jain_fairness_index": round(jain_visits, 5),
            "jain_fairness_obs_time": round(jain_obs, 5),
            "per_modality_coverage_ratio": per_modality_coverage_ratio,
            "per_modality_step_share": per_modality_step_share,
            "actual_t_total_s_by_modality": actual_t_total_by_modality,
            "energy_used_j": round(used_energy_j, 4),
            "bytes_out_total": used_bytes,
            "deadline_checks": deadline_checks,
            "deadline_misses": deadline_misses,
            "deadline_miss_rate_pct": round(100.0 * deadline_misses / max(1, deadline_checks), 3),
            "observation_states": {
                "signal": signal_count,
                "no_signal": no_signal_count,
                "invalid_data": invalid_count,
                "unsampled_tasks_count": len(unsampled_tasks),
                "unsampled_tasks": unsampled_tasks,
                "fault_reasons": fault_reason_counts,
            },
            "per_modality": per_modality,
            "tasks_snapshot": [asdict(t) for t in admitted_tasks],
            "device_health": self.executor.device_health(),
            "ledger": ledger,
        }


class LedgerReplayExecutor(ObservationExecutor):
    """Deterministic offline executor replaying a recorded step ledger."""

    is_live: bool = False

    def __init__(
        self,
        ledger: Sequence[dict[str, Any]],
        *,
        available_modalities: Sequence[str] | None = None,
        source_label: str = "ledger_replay",
    ) -> None:
        self._ledger = list(ledger)
        self._idx = 0
        self._modalities = tuple(
            available_modalities
            if available_modalities is not None
            else sorted({str(r["chosen"]["modality"]) for r in self._ledger})
        )
        self.source_label = source_label

    def available_modalities(self) -> tuple[str, ...]:
        return self._modalities

    def reset_for_trial(self, trial_seed: int) -> None:
        del trial_seed
        self._idx = 0

    def execute(
        self,
        task: ObsTask,
        *,
        now_s: float,
        seen_entities: int,
        prev_task: ObsTask | None = None,
    ) -> ExecutionResult:
        del task, now_s, seen_entities, prev_task
        if self._idx >= len(self._ledger):
            raise IndexError(f"LedgerReplayExecutor exhausted at step {self._idx}")
        rec = self._ledger[self._idx]
        self._idx += 1
        timing = rec.get("actual_timing") or {}
        cost = rec.get("cost") or {}
        obs_state = ObsState(str(rec["obs_state"]))
        raw_disc = rec.get("realized_discovery")
        if raw_disc is None:
            # Backward-compatible fallback for older ledgers without explicit realized_discovery.
            raw_disc = 0.0
        outcome = ObservationOutcome(
            obs_state=obs_state,
            signal_events=int(rec.get("signal_events", 0)),
            novel_entities=int(rec.get("novel_entities", 0)),
            realized_discovery=float(raw_disc),
            fault_reason=rec.get("fault_reason"),
        )
        return ExecutionResult(
            outcome=outcome,
            actual_total_s=float(timing.get("t_total_s", cost.get("total_time_s", 0.01))),
            actual_obs_s=float(timing.get("obs_s", cost.get("t_obs_s", 0.0))),
            actual_setup_s=timing.get("setup_s"),
            actual_restore_s=timing.get("restore_s"),
            bytes_out=int(cost.get("bytes_out", 0)),
            energy_j=float(cost["energy_j"]) if cost.get("energy_j") is not None else None,
            cli_command=str(rec.get("cli_command", "")),
            rx_only_verified=bool(rec.get("rx_only_verified", True)),
        )

    def device_health(self) -> dict[str, Any]:
        return {"is_live": False, "simulated": True, "source": self.source_label, "steps_replayed": self._idx}


def verify_live_ledger_replay_parity(
    run_result: dict[str, Any],
    *,
    tasks: Iterable[ObsTask] | None = None,
    resource_model: HardwareResourceModel | None = None,
    explore_c: float = 0.55,
    half_life_s: float = 45.0,
    fairness_floor: float = 0.65,
    j_tol: float = 1e-4,
) -> dict[str, Any]:
    """Verify deterministic offline replay parity against a recorded scheduler run ledger."""
    ledger = list(run_result.get("ledger") or [])
    pol = normalize_policy_name(str(run_result["policy"]))
    if tasks is not None:
        task_list = list(tasks)
    elif isinstance(run_result.get("tasks_snapshot"), list) and run_result["tasks_snapshot"]:
        task_list = [ObsTask(**td) for td in run_result["tasks_snapshot"]]
    else:
        raise ValueError("tasks or run_result['tasks_snapshot'] is required for replay parity verification")

    b_raw = run_result.get("budget") or {}
    budget = ResourceBudget(
        max_time_s=float(b_raw.get("max_time_s", run_result.get("elapsed_s", 30.0))),
        max_energy_j=float(b_raw["max_energy_j"]) if b_raw.get("max_energy_j") is not None else None,
        max_bytes_out=int(b_raw["max_bytes_out"]) if b_raw.get("max_bytes_out") is not None else None,
        uart_baud_override=int(b_raw["uart_baud_override"]) if b_raw.get("uart_baud_override") is not None else None,
    )
    avail_mods = sorted({t.modality for t in task_list})
    replay_exec = LedgerReplayExecutor(ledger, available_modalities=avail_mods)
    runner = LiveMultiprotocolRunner(
        replay_exec,
        resource_model=resource_model,
        explore_c=explore_c,
        half_life_s=half_life_s,
        fairness_floor=fairness_floor,
    )
    replay_res = runner.run_policy(pol, task_list, budget=budget, duration_s=budget.max_time_s)
    r_ledger = replay_res["ledger"]

    n_cmp = min(len(ledger), len(r_ledger))
    action_matches = 0
    rationale_matches = 0
    max_j_err = 0.0
    divergences: list[dict[str, Any]] = []
    for i in range(n_cmp):
        orig = ledger[i]
        rep = r_ledger[i]
        a_ok = orig["chosen"]["task_id"] == rep["chosen"]["task_id"]
        r_ok = orig.get("rationale") == rep.get("rationale")
        j_err = abs(float(orig.get("predicted_j", 0.0)) - float(rep.get("predicted_j", 0.0)))
        if j_err > max_j_err:
            max_j_err = j_err
        if a_ok:
            action_matches += 1
        if r_ok:
            rationale_matches += 1
        if not a_ok or not r_ok or j_err > float(j_tol):
            divergences.append({
                "step": i,
                "orig_task": orig["chosen"]["task_id"],
                "replay_task": rep["chosen"]["task_id"],
                "orig_rationale": orig.get("rationale"),
                "replay_rationale": rep.get("rationale"),
                "predicted_j_abs_err": round(j_err, 8),
            })

    len_ok = len(ledger) == len(r_ledger)
    rate = (float(action_matches) / float(len(ledger))) if ledger else 1.0
    parity_ok = bool(len_ok and action_matches == len(ledger) and rationale_matches == len(ledger) and max_j_err <= float(j_tol))
    return {
        "policy": pol,
        "trial_index": run_result.get("trial_index"),
        "steps_recorded": len(ledger),
        "steps_replayed": len(r_ledger),
        "steps_compared": n_cmp,
        "action_matches": action_matches,
        "action_agreement_rate": round(rate, 6),
        "rationale_matches": rationale_matches,
        "max_predicted_j_abs_err": round(max_j_err, 8),
        "parity_ok": parity_ok,
        "divergences": divergences[:10],
    }


def build_calibration_from_live_runs(
    runs: Iterable[dict[str, Any]],
    *,
    is_live: bool,
    source_label: str,
) -> dict[str, Any]:
    """Aggregate executed step timings into a ``HardwareResourceModel.from_calibration_json()`` dict."""
    samples_by_mod: dict[str, list[dict[str, Any]]] = {m: [] for m in MODALITIES}
    for run in runs:
        for rec in run.get("ledger", []):
            mod = str(rec["chosen"]["modality"])
            if mod in samples_by_mod:
                samples_by_mod[mod].append(rec["actual_timing"])

    modalities_out: dict[str, Any] = {}
    for mod in MODALITIES:
        rows = samples_by_mod[mod]
        if not rows:
            continue
        t_totals = [float(r["t_total_s"]) for r in rows]
        obs_vals = [float(r["obs_s"]) for r in rows]
        ov_vals = [float(r["overhead_s"]) for r in rows]
        med_obs = round(statistics.median(obs_vals), 6)
        med_ov = round(max(0.0, statistics.median(ov_vals)), 6)
        med_total = round(med_obs + med_ov, 6)

        split_rows = [r for r in rows if r.get("split_measured") and r.get("setup_s") is not None and r.get("restore_s") is not None]
        all_splits_measured = len(split_rows) == len(rows) and len(split_rows) > 0

        base_defaults = RESOURCE_MODEL_PROVENANCE[mod]
        if not is_live:
            total_prov = "modeled"
            split_prov = "modeled"
            cal_status = "simulated_mock_scheduler_experiment"
            if all_splits_measured:
                setup_s = round(min(med_ov, statistics.median(float(r["setup_s"]) for r in split_rows)), 6)
                restore_s = round(max(0.0, med_ov - setup_s), 6)
            else:
                setup_s = round(0.5 * med_ov, 6)
                restore_s = round(max(0.0, med_ov - setup_s), 6)
            split_note = (
                f"Simulated mock run ({len(rows)} steps; median total {med_total * 1000.0:.2f} ms, "
                f"obs {med_obs * 1000.0:.2f} ms, overhead {med_ov * 1000.0:.2f} ms); NOT live hardware calibration."
            )
        elif all_splits_measured:
            total_prov = "measured"
            split_prov = "measured"
            cal_status = "measured_live_scheduler_experiment"
            setup_s = round(min(med_ov, statistics.median(float(r["setup_s"]) for r in split_rows)), 6)
            restore_s = round(max(0.0, med_ov - setup_s), 6)
            split_note = (
                f"Directly timed across {len(rows)} live steps "
                f"(median total {med_total * 1000.0:.2f} ms = {setup_s * 1000.0:.2f} ms setup + "
                f"{med_obs * 1000.0:.2f} ms obs + {restore_s * 1000.0:.2f} ms restore)."
            )
        else:
            total_prov = "measured"
            split_prov = "estimated_from_total"
            cal_status = "measured_live_scheduler_experiment"
            setup_s = round(0.5 * med_ov, 6)
            restore_s = round(max(0.0, med_ov - setup_s), 6)
            split_note = (
                f"Exact measured total {med_total * 1000.0:.2f} ms across {len(rows)} live steps "
                f"(obs {med_obs * 1000.0:.2f} ms, overhead {med_ov * 1000.0:.2f} ms); "
                "50/50 setup/restore split estimated_from_total without sub-ms split probes."
            )

        modalities_out[mod] = {
            "rf_chain": base_defaults["rf_chain"],
            "provenance": total_prov,
            "total_overhead_provenance": total_prov,
            "total_provenance": total_prov,
            "split_provenance": split_prov,
            "calibration_status": cal_status,
            "samples_measured": len(rows),
            "measured_total_s": med_total,
            "measured_overhead_s": med_ov,
            "obs_s": med_obs,
            "setup_s": setup_s,
            "restore_s": restore_s,
            "setup_base_s": setup_s,
            "restore_base_s": restore_s,
            "power_active_w": base_defaults["power_active_w"],
            "power_overhead_w": base_defaults["power_overhead_w"],
            "split_note": split_note,
            "source": source_label,
        }

    return {
        "schema": "fg-hw-calibration-v2",
        "simulated": not is_live,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": source_label,
        "modalities": modalities_out,
    }


def run_paired_live_experiment(
    executor: ObservationExecutor,
    *,
    policies: Iterable[str] = ("FixedScan", "EDF", "ucb_fair"),
    tasks: Iterable[ObsTask] | None = None,
    duration_s: float = 30.0,
    trials: int = 1,
    seed: int = 20261230,
    resource_model: HardwareResourceModel | None = None,
    budget_template: ResourceBudget | None = None,
) -> dict[str, Any]:
    """Execute randomized paired policy trials over ``executor`` and export calibration data."""
    if trials < 1:
        raise ValueError(f"trials must be >= 1, got {trials}")
    if duration_s <= 0.0:
        raise ValueError(f"duration_s must be > 0, got {duration_s}")

    norm_policies: list[str] = []
    for raw_pol in policies:
        p = normalize_policy_name(raw_pol)
        if p not in norm_policies:
            norm_policies.append(p)
    if not norm_policies:
        raise ValueError("at least one scheduling policy is required")

    active_model = resource_model or HardwareResourceModel()
    runner = LiveMultiprotocolRunner(executor, resource_model=active_model)
    all_runs: list[dict[str, Any]] = []
    per_policy_runs: dict[str, list[dict[str, Any]]] = {p: [] for p in norm_policies}
    trial_blocks: list[dict[str, Any]] = []

    with executor:
        if tasks is not None:
            task_list = list(tasks)
        elif isinstance(executor, MockObservationExecutor):
            task_list = executor.default_tasks
        else:
            task_list = default_live_observation_tasks(
                include_subghz=("subghz" in executor.available_modalities())
            )

        base_budget = budget_template or ResourceBudget(max_time_s=duration_s)

        for trial_idx in range(trials):
            trial_seed = int(seed) + trial_idx * 997
            order_rng = random.Random(trial_seed * 31 + 7)
            order = list(norm_policies)
            order_rng.shuffle(order)

            block_runs: dict[str, dict[str, Any]] = {}
            for pol in order:
                executor.reset_for_trial(trial_seed)
                run_res = runner.run_policy(pol, task_list, budget=base_budget, duration_s=duration_s)
                run_res["trial_index"] = trial_idx
                run_res["trial_seed"] = trial_seed
                all_runs.append(run_res)
                per_policy_runs[pol].append(run_res)
                block_runs[pol] = {k: v for k, v in run_res.items() if k != "ledger"}

            trial_blocks.append({
                "trial_index": trial_idx,
                "trial_seed": trial_seed,
                "randomized_policy_order": order,
                "runs": block_runs,
            })

        final_health = executor.device_health()

    policy_summary: dict[str, Any] = {}
    for pol in norm_policies:
        runs = per_policy_runs[pol]
        mods = sorted({m for r in runs for m in r["per_modality_coverage_ratio"]})
        policy_summary[pol] = {
            "trials": len(runs),
            "steps_mean": round(statistics.fmean(r["steps"] for r in runs), 2),
            "elapsed_s_mean": round(statistics.fmean(r["elapsed_s"] for r in runs), 4),
            "info_gain_per_s_mean": round(statistics.fmean(r["info_gain_per_s"] for r in runs), 5),
            "info_gain_per_s_std": round(statistics.stdev(r["info_gain_per_s"] for r in runs), 5) if len(runs) >= 2 else 0.0,
            "valid_capture_coverage_pct_mean": round(statistics.fmean(r["valid_capture_coverage_pct"] for r in runs), 3),
            "deadline_miss_rate_pct_mean": round(statistics.fmean(r["deadline_miss_rate_pct"] for r in runs), 3),
            "deadline_misses_total": sum(r["deadline_misses"] for r in runs),
            "deadline_checks_total": sum(r["deadline_checks"] for r in runs),
            "jain_fairness_index_mean": round(statistics.fmean(r["jain_fairness_index"] for r in runs), 5),
            "per_modality_coverage_ratio_mean": {
                m: round(statistics.fmean(r["per_modality_coverage_ratio"].get(m, 0.0) for r in runs), 5)
                for m in mods
            },
            "observation_states_totals": {
                "signal": sum(r["observation_states"]["signal"] for r in runs),
                "no_signal": sum(r["observation_states"]["no_signal"] for r in runs),
                "invalid_data": sum(r["observation_states"]["invalid_data"] for r in runs),
                "unsampled_tasks_total": sum(r["observation_states"]["unsampled_tasks_count"] for r in runs),
            },
        }

    # Paired trial-by-trial deltas against baseline (FixedScan if present, else first policy).
    baseline_pol = "FixedScan" if "FixedScan" in norm_policies else norm_policies[0]
    paired_deltas: dict[str, Any] = {}
    for pol in norm_policies:
        if pol == baseline_pol:
            continue
        for metric_key, suffix in (
            ("info_gain_per_s", "info_per_s"),
            ("deadline_miss_rate_pct", "miss_rate_pct"),
            ("jain_fairness_index", "jain_fairness"),
        ):
            diffs = [
                per_policy_runs[pol][i][metric_key] - per_policy_runs[baseline_pol][i][metric_key]
                for i in range(trials)
            ]
            paired_deltas[f"{pol}_minus_{baseline_pol}_{suffix}"] = {
                "mean": round(statistics.fmean(diffs), 5),
                "std": round(statistics.stdev(diffs), 5) if len(diffs) >= 2 else 0.0,
                "per_trial": [round(d, 5) for d in diffs],
            }

    calibration_export = build_calibration_from_live_runs(
        all_runs,
        is_live=executor.is_live,
        source_label=f"tools/run_live_scheduler_experiment.py ({executor.source_label})",
    )

    return {
        "schema": "fg-wp6-live-scheduler-experiment-v1",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "simulated": not executor.is_live,
        "source_label": executor.source_label,
        "rx_only_verified": all(r["rx_only_verified"] for r in all_runs),
        "policies": norm_policies,
        "baseline_policy": baseline_pol,
        "trials": trials,
        "duration_s": duration_s,
        "seed": seed,
        "available_modalities": list(executor.available_modalities()),
        "prior_resource_model_provenance": active_model.provenance_table(),
        "policy_summary": policy_summary,
        "paired_deltas": paired_deltas,
        "exported_calibration": calibration_export,
        "device_health": final_health,
        "trial_blocks": trial_blocks,
        "runs_with_ledgers": all_runs,
    }
