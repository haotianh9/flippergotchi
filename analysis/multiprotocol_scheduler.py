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

import json
import math
import random
import statistics
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

MODALITIES: tuple[str, ...] = ("wifi", "ble", "sdr_iq", "cellular", "subghz")
POLICIES: tuple[str, ...] = ("FixedScan", "RoundRobin", "EDF", "UCB")
REGIMES: tuple[str, ...] = (
    "stationary",
    "nonstationary_bursty",
    "bandwidth_constrained",
    "uniform_control",
)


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
RESOURCE_MODEL_PROVENANCE: dict[str, dict[str, Any]] = {
    "wifi": {
        "rf_chain": "esp32s3",
        "calibration_status": "measured_s3_hardware",
        "setup_base_s": 0.008432,
        "channel_settle_s": 0.300,
        "restore_base_s": 0.003096,
        "power_active_w": 0.55,
        "power_overhead_w": 0.35,
        "source": "experiments/sdr_integration/r2_unified_2026-12-25.md; firmware/flipper_app/services/app_config.h",
    },
    "ble": {
        "rf_chain": "esp32s3",
        "calibration_status": "measured_s3_hardware",
        "setup_base_s": 0.040835,
        "restore_base_s": 0.010000,
        "power_active_w": 0.48,
        "power_overhead_w": 0.35,
        "source": "experiments/sdr_integration/r8_2_s3_hw_validation_2026-12-25.md",
    },
    "sdr_iq": {
        "rf_chain": "esp32s3",
        "calibration_status": "measured_s3_hardware",
        "setup_base_s": 0.003850,
        "restore_base_s": 0.000310,
        "default_samples": 16380,
        "uart_115200_effective_Bps": 10780.0,
        "uart_1mbaud_effective_Bps": 92000.0,
        "power_active_w": 0.62,
        "power_overhead_w": 0.42,
        "source": "experiments/sdr_integration/develop_alpha2_walk_iq_qual_2026-12-28.md (32,760 B in 3.039 s @ 115200)",
    },
    "cellular": {
        "rf_chain": "esp32s3",
        "calibration_status": "measured_s3_hardware",
        "setup_base_s": 0.003850,
        "restore_base_s": 0.000310,
        "power_active_w": 0.65,
        "power_overhead_w": 0.42,
        "source": "experiments/sdr_integration/r8_2_s3_hw_validation_2026-12-25.md (ULTE_SCAN 423.988 ms, UNR_SCAN 127.589 ms)",
    },
    "subghz": {
        "rf_chain": "flipper_cc1101",
        "calibration_status": "modeled_pending_hw_calibration",
        "setup_base_s": 0.002500,
        "restore_base_s": 0.001000,
        "power_active_w": 0.09,
        "power_overhead_w": 0.07,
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


class HardwareResourceModel:
    """Calibrated resource cost model for Flipper Zero + ESP32-S3 unified runtime."""

    @staticmethod
    def effective_uart_bytes_per_s(baud: int) -> float:
        if baud == 115200:
            return 10_780.0
        if baud == 1_000_000:
            return 92_000.0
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

        prov = RESOURCE_MODEL_PROVENANCE[task.modality]
        t_obs = float(task.duration_s)

        if task.modality == "wifi":
            if same_slot:
                t_setup = 0.0020
                t_restore = 0.0010
            elif same_modality:
                # Switching Wi-Fi channel requires 300 ms settle (app_config.h).
                t_setup = float(prov["channel_settle_s"])
                t_restore = float(prov["restore_base_s"])
            else:
                t_setup = float(prov["setup_base_s"]) + float(prov["channel_settle_s"])
                t_restore = float(prov["restore_base_s"])
            bytes_out = int(round(128 + 320.0 * t_obs))
            t_restore += min(0.05, bytes_out / uart_bps * 0.15)
        elif task.modality == "ble":
            if same_slot:
                t_setup = 0.0080
                t_restore = 0.0040
            else:
                t_setup = float(prov["setup_base_s"])
                t_restore = float(prov["restore_base_s"])
            bytes_out = int(round(96 + 180.0 * t_obs))
            t_restore += min(0.04, bytes_out / uart_bps * 0.10)
        elif task.modality == "sdr_iq":
            samples = task.samples if task.samples > 0 else int(prov["default_samples"])
            bytes_out = samples * 2 + 140  # IQ8 payload + USDR_CAP_HDR/END framing
            t_setup = 0.0012 if same_slot else float(prov["setup_base_s"])
            transfer_s = bytes_out / uart_bps
            t_restore = float(prov["restore_base_s"]) + transfer_s
        elif task.modality == "cellular":
            t_setup = 0.0015 if same_slot else float(prov["setup_base_s"])
            if task.samples > 0:
                bytes_out = task.samples * 2 + 180
                transfer_s = bytes_out / uart_bps
            else:
                bytes_out = 240  # Compact CELL_SUM telemetry summary
                transfer_s = bytes_out / uart_bps
            t_restore = float(prov["restore_base_s"]) + transfer_s
        elif task.modality == "subghz":
            # Local Flipper CC1101 path: zero ESP32 UART bottleneck.
            t_setup = 0.0010 if same_slot else float(prov["setup_base_s"])
            t_restore = float(prov["restore_base_s"])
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
    ) -> float:
        """Compute E[Delta I(a)] combining normalized discovery, epistemic gain, and UCB."""
        eff_a, eff_b = self.apply_staleness_decay(now_s, half_life_s=half_life_s)
        epistemic_gain = epistemic_scale * expected_beta_entropy_reduction(eff_a, eff_b)
        weight = MODALITY_VALUE_WEIGHTS[self.modality]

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

        if regime == "uniform_control":
            # Negative control: identical cost/dwell/activity across all 5 modalities.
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
        weight = MODALITY_VALUE_WEIGHTS[task.modality]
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
) -> dict[str, Any]:
    """Execute one scheduling policy deterministically over ``trace``.

    Enforces hard ``rx_only=True`` admission and ``(time, energy, bytes)``
    budgets prior to utility optimization, records every step in the decision
    ledger, and strictly separates ``signal``, ``no_signal``, ``invalid_data``,
    and ``unsampled`` states.
    """
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r}; expected one of {POLICIES}")

    model = resource_model or HardwareResourceModel()
    budget = budget_override or trace.budget
    if isinstance(trace, WalkSurveyTraceAdapter):
        trace.reset()

    # Hard admission filter: autonomous scheduler is strictly receive-only.
    admitted_tasks = [t for t in trace.tasks if t.rx_only]
    rejected_non_rx = [t.task_id for t in trace.tasks if not t.rx_only]
    if not admitted_tasks:
        raise ValueError("no rx_only=True tasks admitted for autonomous observation")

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
    total_obs_s = 0.0
    valid_obs_s = 0.0
    total_overhead_s = 0.0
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
                include_ucb=(policy == "UCB"),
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
        total_obs_s += chosen_cost.t_obs_s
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

    per_modality: dict[str, dict[str, Any]] = {}
    for mod in MODALITIES:
        mod_recs = [r for r in ledger if r.chosen_modality == mod]
        if not mod_recs:
            continue
        per_modality[mod] = {
            "steps": len(mod_recs),
            "wall_time_s": round(sum(r.cost.total_time_s for r in mod_recs), 4),
            "obs_time_s": round(sum(r.cost.t_obs_s for r in mod_recs), 4),
            "bytes_out": sum(r.cost.bytes_out for r in mod_recs),
            "energy_j": round(sum(r.cost.energy_j for r in mod_recs), 4),
            "realized_delta_i": round(sum(r.realized_delta_i for r in mod_recs), 4),
            "signal": sum(1 for r in mod_recs if r.obs_state == ObsState.OBSERVED_SIGNAL.value),
            "no_signal": sum(1 for r in mod_recs if r.obs_state == ObsState.OBSERVED_NO_SIGNAL.value),
            "invalid_data": sum(1 for r in mod_recs if r.obs_state == ObsState.INVALID_DATA.value),
        }

    elapsed_s = max(now_s, 1e-9)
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
    regimes: tuple[str, ...] = ("stationary", "nonstationary_bursty", "bandwidth_constrained"),
    base_seed: int = 20261229,
    include_ledgers: bool = False,
    bootstrap_resamples: int = 1000,
) -> dict[str, Any]:
    """Run paired multi-seed offline replay across regimes and all 4 policies."""
    if seeds < 1:
        raise ValueError("seeds must be >= 1")

    regime_reports: dict[str, Any] = {}
    for r_idx, regime in enumerate(regimes):
        per_policy_runs: dict[str, list[dict[str, Any]]] = {p: [] for p in POLICIES}
        for s_offset in range(seeds):
            trace_seed = base_seed + r_idx * 1000 + s_offset
            trace = EnvironmentTrace(regime, trace_seed, duration_s=budget_s)
            for pol in POLICIES:
                run = run_policy_replay(pol, trace)
                if not include_ledgers:
                    run = {k: v for k, v in run.items() if k != "ledger"}
                per_policy_runs[pol].append(run)

        policy_summaries: dict[str, Any] = {}
        for p_idx, pol in enumerate(POLICIES):
            runs = per_policy_runs[pol]
            seed_base = base_seed + r_idx * 100 + p_idx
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
        "schema": "fg-wp6-multiprotocol-replay-v1",
        "simulated": True,
        "note": (
            "Deterministic offline replay over synthetic multi-protocol traces with "
            "hardware-calibrated ESP32-S3 timings and modeled CC1101 Sub-GHz timings. "
            "Validates software mechanics and resource modeling; NOT live RF field evidence."
        ),
        "seeds_per_regime": seeds,
        "budget_s": budget_s,
        "base_seed": base_seed,
        "modalities": list(MODALITIES),
        "policies": list(POLICIES),
        "modality_value_weights": MODALITY_VALUE_WEIGHTS,
        "resource_model_provenance": RESOURCE_MODEL_PROVENANCE,
        "regimes": regime_reports,
    }
