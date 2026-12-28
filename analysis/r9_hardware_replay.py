#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""R9 hardware-grounded 4-service coexistence replay benchmark (SIMULATED).

LicenseRef-MITNC-1.0, stdlib-only. Reuses ``analysis/radio_os_scheduler.py``
primitives with measured ESP32-S3 M7-M13 live-silicon transition, capture, and
on-chip DSP timings to quantify 4-service (Wi-Fi RX, SDR RX, BLE RX, Wi-Fi CSI)
and 6-service (+ LTE/NR passive scan) duty cycle, switch-overhead tax, revisit
latency (mean/p95/max), and deadline misses under single-RF-chain exclusivity.

Every output is explicitly stamped:
  ``"simulated": true``
  ``"parameter_source": "measured_s3_hardware"``

These are deterministic discrete-event replay metrics parameterized by measured
ESP32-S3 hardware timings — NOT live simultaneous RF captures.

Usage:
    python -B analysis/r9_hardware_replay.py --selftest
    python -B analysis/r9_hardware_replay.py --budget-s 60 --seeds 5 --json
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from radio_os_scheduler import (  # noqa: E402
    LeaseEvent,
    TaskSlot,
    _poisson_sample,
    _verify_exclusive_non_overlap,
)

# Measured ESP32-S3 exclusive-lease overheads (milliseconds) from M7-M13 reports.
# Format: modality -> (acquire_ms, release_ms).
MEASURED_S3_OVERHEAD_MS: dict[str, tuple[float, float]] = {
    # r2_unified_2026-12-25.md line 88: first UWIFI after USDR release (8432/3096 us).
    "wifi_rx": (8.432, 3.096),
    # r7_s3_hw_validation_2026-12-25.md line 80: warm UCYCLE SDR acquire 3.73-3.86 ms, release 0.28-0.32 ms.
    "sdr_rx": (3.850, 0.310),
    # r8_2_s3_hw_validation_2026-12-25.md line 54: UBLE ms=2000 -> capture_us=2050835 (~40.8 ms start + 10 ms deinit yield).
    "ble_rx": (40.835, 10.000),
    # Same ESP-IDF Wi-Fi RX lifecycle + negligible (<1 us) REG_CLR_BIT(0x6001cd0c, 0xc00).
    "wifi_csi": (8.432, 3.096),
    # Single SDR lease per multi-burst cellular scan (r8_2_s3_hw_validation_2026-12-25.md lines 60-61).
    "lte_scan": (3.850, 0.310),
    "nr_scan": (3.850, 0.310),
}

MEASURED_S3_PROVENANCE: dict[str, dict[str, Any]] = {
    "wifi_rx": {
        "acquire_ms": 8.432,
        "release_ms": 3.096,
        "source": "experiments/sdr_integration/r2_unified_2026-12-25.md",
        "detail": "UWIFI warm acquire 7.6-8.5 ms (logged 8432 us), release 3096 us.",
    },
    "sdr_rx": {
        "acquire_ms": 3.850,
        "release_ms": 0.310,
        "cold_boot_acquire_ms": 33.119,
        "iq_capture_4096_80msps_ms": 0.057,
        "source": "experiments/sdr_integration/r7_s3_hw_validation_2026-12-25.md",
        "detail": "Warm UCYCLE acquire 3.729-3.862 ms, release 0.280-0.317 ms, capture_us=57 us.",
    },
    "ble_rx": {
        "acquire_ms": 40.835,
        "release_ms": 10.000,
        "measured_total_overhead_ms": 50.835,
        "measured_adv_per_s": 52.0,
        "source": "experiments/sdr_integration/r8_2_s3_hw_validation_2026-12-25.md",
        "detail": "UBLE ms=2000 capture_us=2050835 (r8-0: 2050750), 104-108 adv/2s; NimBLE deinit yields 10 ms.",
    },
    "wifi_csi": {
        "acquire_ms": 8.432,
        "release_ms": 3.096,
        "measured_frames_per_s": 5.0,
        "ramp_hits_after_fix": 0,
        "source": "experiments/sdr_integration/r8_2_s3_hw_validation_2026-12-25.md",
        "detail": "Wi-Fi RX lifecycle with REG_CLR_BIT(0x6001cd0c, 0x00000c00); 0 ramp hits across 57/57 CSI_SUM (M13).",
    },
    "lte_scan": {
        "acquire_ms": 3.850,
        "release_ms": 0.310,
        "burst_12_elapsed_ms": 423.988,
        "burst_12_capture_ms": 6.438,
        "selftest_pss_ms": 69.180,
        "selftest_cell_ms": 87.526,
        "selftest_mib_ms": 82.556,
        "source": "experiments/sdr_integration/r8_2_s3_hw_validation_2026-12-25.md",
        "detail": "ULTE_SCAN freq=2140 bursts=12 single-lease elapsed_us=423988, capture_us=6438.",
    },
    "nr_scan": {
        "acquire_ms": 3.850,
        "release_ms": 0.310,
        "burst_8_elapsed_ms": 127.589,
        "burst_8_capture_ms": 2.153,
        "selftest_sync_ms": 73.320,
        "selftest_mib_ms": 42.987,
        "source": "experiments/sdr_integration/r8_2_s3_hw_validation_2026-12-25.md",
        "detail": "UNR_SCAN freq=2140 bursts=8 single-lease elapsed_us=127589, capture_us=2153.",
    },
}

# Measured S3 memory envelope for the 4-service BLE firmware (r8-2 live + r8-3 build).
MEASURED_S3_MEMORY_ENVELOPE: dict[str, Any] = {
    "r8_3_ble_bin_bytes": 822016,
    "r8_3_ble_diram_used_bytes": 107549,
    "r8_3_ble_bss_margin_bytes": 56112,
    "r8_3_ble_iram_margin_bytes": 99072,
    "r8_2_live_heap_int_free_bytes": 122800,
    "r8_2_live_heap_int_min_bytes": 57952,
    "r8_2_live_stack_hwm_bytes": 2504,
    "r8_2_warm_ucycle3_heap_delta_bytes": 0,
}

PROFILES = ("4service", "6service_cell")
POLICIES = ("fixed_cycle3", "round_robin", "deadline_edf", "adaptive_ucb")


@dataclass(frozen=True)
class ReplayTask:
    slot: TaskSlot
    deadline_ms: float
    min_overhead_note: str = ""


def build_replay_tasks(
    profile: str,
    seed: int,
    *,
    deadline_scale: float = 1.0,
) -> list[ReplayTask]:
    """Construct deterministic hardware-grounded task definitions for a profile."""
    if profile not in PROFILES:
        raise ValueError(f"unknown profile: {profile!r}")
    if deadline_scale <= 0.0:
        raise ValueError("deadline_scale must be > 0")

    rng = random.Random(seed * 31 + 7)
    base: list[ReplayTask] = [
        # Dwells match UCYCLE3 defaults / M11-M13 live validation windows.
        ReplayTask(
            TaskSlot("wifi_rx_ch6", "wifi_rx", 2437, 300.0, 20.0, 1.0, burst_prob=0.15, burst_mult=2.0),
            deadline_ms=2500.0 * deadline_scale,
        ),
        ReplayTask(
            TaskSlot("sdr_rx_2437", "sdr_rx", 2437, 1.0, 5.0, 1.2, burst_prob=0.20, burst_mult=2.5),
            deadline_ms=1500.0 * deadline_scale,
            min_overhead_note="4096@80MS/s raw burst capture_us=57; 1.0 ms includes CRC32/FFT summary.",
        ),
        ReplayTask(
            TaskSlot("ble_rx_adv", "ble_rx", 2402, 400.0, 52.0, 0.25, burst_prob=0.10, burst_mult=1.5),
            deadline_ms=4000.0 * deadline_scale,
        ),
        ReplayTask(
            TaskSlot("wifi_csi_ch6", "wifi_csi", 2437, 500.0, 5.0, 1.1, burst_prob=0.20, burst_mult=2.0),
            deadline_ms=3000.0 * deadline_scale,
        ),
    ]
    if profile == "6service_cell":
        base.extend([
            ReplayTask(
                TaskSlot("lte_scan_b1", "lte_scan", 2140, 419.828, 0.5, 2.5, burst_prob=0.05, burst_mult=2.0),
                deadline_ms=10000.0 * deadline_scale,
                min_overhead_note="419.828 ms dwell + 4.160 ms lease overhead = 423.988 ms measured 12-burst ULTE_SCAN.",
            ),
            ReplayTask(
                TaskSlot("nr_scan_b1", "nr_scan", 2140, 123.429, 0.5, 2.5, burst_prob=0.05, burst_mult=2.0),
                deadline_ms=10000.0 * deadline_scale,
                min_overhead_note="123.429 ms dwell + 4.160 ms lease overhead = 127.589 ms measured 8-burst UNR_SCAN.",
            ),
        ])

    # Small deterministic jitter across paired seeds.
    out: list[ReplayTask] = []
    for t in base:
        factor = 1.0 + rng.uniform(-0.08, 0.08)
        s = t.slot
        out.append(ReplayTask(
            slot=TaskSlot(
                slot_id=s.slot_id,
                modality=s.modality,
                freq_mhz=s.freq_mhz,
                dwell_ms=s.dwell_ms,
                base_rate=round(s.base_rate * factor, 4),
                info_value=s.info_value,
                burst_prob=s.burst_prob,
                burst_mult=s.burst_mult,
            ),
            deadline_ms=t.deadline_ms,
            min_overhead_note=t.min_overhead_note,
        ))
    return out


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    idx = (len(xs) - 1) * (p / 100.0)
    lo = int(math.floor(idx))
    hi = min(len(xs) - 1, lo + 1)
    frac = idx - lo
    return xs[lo] + (xs[hi] - xs[lo]) * frac


def simulate_replay(
    policy: str,
    tasks: list[ReplayTask],
    *,
    budget_ms: float = 60_000.0,
    seed: int = 0,
    decay: float = 0.85,
    explore_c: float = 0.5,
) -> dict[str, Any]:
    """Run one scheduling policy against measured ESP32-S3 lease overheads."""
    if policy not in POLICIES:
        raise ValueError(f"unknown policy: {policy!r}")
    if not tasks:
        raise ValueError("tasks must be non-empty")

    rng = random.Random(seed * 997 + 41)
    task_map = {t.slot.slot_id: t for t in tasks}
    visits = {t.slot.slot_id: 0 for t in tasks}
    ema_info = {t.slot.slot_id: 0.0 for t in tasks}
    last_end_ms = {t.slot.slot_id: 0.0 for t in tasks}
    revisit_latencies: dict[str, list[float]] = {t.slot.slot_id: [] for t in tasks}
    deadline_misses: dict[str, int] = {t.slot.slot_id: 0 for t in tasks}
    modality_time_ms: dict[str, float] = {t.slot.modality: 0.0 for t in tasks}
    modality_dwell_ms: dict[str, float] = {t.slot.modality: 0.0 for t in tasks}
    modality_overhead_ms: dict[str, float] = {t.slot.modality: 0.0 for t in tasks}
    modality_leases: dict[str, int] = {t.slot.modality: 0 for t in tasks}

    now_ms = 0.0
    rr_idx = 0
    seq = 0
    events: list[LeaseEvent] = []
    total_info = 0.0
    total_events = 0
    total_overhead_ms = 0.0
    total_dwell_ms = 0.0
    last_slot_id: str | None = None

    while True:
        if policy in ("fixed_cycle3", "round_robin"):
            chosen_task = tasks[rr_idx % len(tasks)]
            rr_idx += 1
        elif policy == "deadline_edf":
            # Earliest-deadline among unvisited tasks first, then highest revisit urgency
            # (ready when elapsed >= 0.5 * deadline_ms; prevents back-to-back spinning on 1 ms SDR bursts).
            unvisited = [t for t in tasks if visits[t.slot.slot_id] == 0]
            if unvisited:
                chosen_task = min(unvisited, key=lambda t: t.deadline_ms)
            else:
                ready = [
                    t for t in tasks
                    if (now_ms - last_end_ms[t.slot.slot_id]) >= 0.5 * t.deadline_ms
                ]
                if ready:
                    chosen_task = min(
                        ready,
                        key=lambda t: (
                            (last_end_ms[t.slot.slot_id] + t.deadline_ms)
                            - (
                                now_ms
                                + MEASURED_S3_OVERHEAD_MS[t.slot.modality][0]
                                + t.slot.dwell_ms
                                + MEASURED_S3_OVERHEAD_MS[t.slot.modality][1]
                            )
                        ),
                    )
                else:
                    # Wait-free work-conserving fallback: pick stalest normalized revisit ratio.
                    chosen_task = max(
                        tasks,
                        key=lambda t: (now_ms - last_end_ms[t.slot.slot_id]) / t.deadline_ms,
                    )
        else:  # adaptive_ucb
            unvisited = [t for t in tasks if visits[t.slot.slot_id] == 0]
            if unvisited:
                chosen_task = unvisited[0]
            else:
                total_visits = max(1, sum(visits.values()))
                best_score = -1.0
                chosen_task = tasks[0]
                for t in tasks:
                    s = t.slot
                    acq, rel = MEASURED_S3_OVERHEAD_MS[s.modality]
                    step_s = (s.dwell_ms + acq + rel) / 1000.0
                    age_ms = max(0.0, now_ms - last_end_ms[s.slot_id])
                    # Soft deadline pressure avoids starving slower or lower-utility radios.
                    pressure = max(0.0, (age_ms / max(t.deadline_ms, 1.0)) - 0.5) * 4.0
                    ucb = explore_c * math.sqrt(math.log(total_visits + 1.0) / visits[s.slot_id])
                    score = (ema_info[s.slot_id] + ucb + pressure) / step_s
                    if score > best_score:
                        best_score = score
                        chosen_task = t

        s = chosen_task.slot
        acq_ms, rel_ms = MEASURED_S3_OVERHEAD_MS[s.modality]
        if policy == "fixed_cycle3" or last_slot_id != s.slot_id:
            acq_eff, rel_eff = acq_ms, rel_ms
        else:
            # Same-slot consecutive lease skips PHY teardown (modeled minimal settle).
            acq_eff, rel_eff = 0.5, 0.0

        step_ms = acq_eff + s.dwell_ms + rel_eff
        if now_ms + step_ms > budget_ms + 1e-9:
            break

        start_ms = now_ms
        acquire_end_ms = start_ms + acq_eff
        dwell_end_ms = acquire_end_ms + s.dwell_ms
        end_ms = dwell_end_ms + rel_eff

        revisit_ms = end_ms - last_end_ms[s.slot_id]
        revisit_latencies[s.slot_id].append(revisit_ms)
        if revisit_ms > chosen_task.deadline_ms + 1e-6:
            deadline_misses[s.slot_id] += 1

        rate = s.base_rate * (s.burst_mult if rng.random() < s.burst_prob else 1.0)
        hits = _poisson_sample(rate * (s.dwell_ms / 1000.0), rng)
        info_gain = hits * s.info_value

        events.append(LeaseEvent(
            seq=seq,
            slot_id=s.slot_id,
            modality=s.modality,
            freq_mhz=s.freq_mhz,
            start_ms=start_ms,
            acquire_end_ms=acquire_end_ms,
            dwell_end_ms=dwell_end_ms,
            end_ms=end_ms,
            info_gain=info_gain,
            novelty=hits,
            busy_detected=hits > 0,
        ))

        visits[s.slot_id] += 1
        ema_info[s.slot_id] = decay * ema_info[s.slot_id] + (1.0 - decay) * info_gain
        last_end_ms[s.slot_id] = end_ms
        last_slot_id = s.slot_id

        now_ms = end_ms
        seq += 1
        total_info += info_gain
        total_events += hits
        total_overhead_ms += acq_eff + rel_eff
        total_dwell_ms += s.dwell_ms
        modality_time_ms[s.modality] += step_ms
        modality_dwell_ms[s.modality] += s.dwell_ms
        modality_overhead_ms[s.modality] += acq_eff + rel_eff
        modality_leases[s.modality] += 1

    _verify_exclusive_non_overlap(events)
    elapsed_s = max(now_ms / 1000.0, 1e-9)
    total_leases = max(1, len(events))
    total_misses = sum(deadline_misses.values())

    per_service: dict[str, Any] = {}
    for sid, t in task_map.items():
        lats = revisit_latencies[sid]
        mod = t.slot.modality
        per_service[sid] = {
            "modality": mod,
            "leases": modality_leases[mod],
            "duty_cycle_pct": round(100.0 * modality_time_ms[mod] / max(now_ms, 1e-9), 2),
            "dwell_pct": round(100.0 * modality_dwell_ms[mod] / max(now_ms, 1e-9), 2),
            "overhead_pct": round(100.0 * modality_overhead_ms[mod] / max(now_ms, 1e-9), 2),
            "deadline_ms": round(t.deadline_ms, 2),
            "deadline_misses": deadline_misses[sid],
            "revisit_mean_ms": round(statistics.mean(lats), 2) if lats else 0.0,
            "revisit_p95_ms": round(_percentile(lats, 95.0), 2),
            "revisit_max_ms": round(max(lats), 2) if lats else 0.0,
        }

    return {
        "policy": policy,
        "simulated": True,
        "parameter_source": "measured_s3_hardware",
        "elapsed_ms": round(now_ms, 3),
        "budget_ms": budget_ms,
        "leases": len(events),
        "dwell_ms": round(total_dwell_ms, 3),
        "overhead_ms": round(total_overhead_ms, 3),
        "active_duty_pct": round(100.0 * total_dwell_ms / max(now_ms, 1e-9), 3),
        "overhead_tax_pct": round(100.0 * total_overhead_ms / max(now_ms, 1e-9), 3),
        "total_events": total_events,
        "utility_per_sec": round(total_info / elapsed_s, 4),
        "deadline_misses": total_misses,
        "deadline_miss_rate_pct": round(100.0 * total_misses / total_leases, 3),
        "exclusive_non_overlap_ok": True,
        "per_service": per_service,
    }


def run_replay_benchmark(
    *,
    budget_s: float = 60.0,
    seeds: int = 5,
    profiles: tuple[str, ...] = PROFILES,
    deadline_scale: float = 1.0,
) -> dict[str, Any]:
    """Run paired multi-seed hardware-grounded replay benchmarks."""
    budget_ms = budget_s * 1000.0
    profile_results: dict[str, Any] = {}

    for profile in profiles:
        per_policy: dict[str, list[dict[str, Any]]] = {p: [] for p in POLICIES}
        for seed in range(seeds):
            tasks = build_replay_tasks(profile, seed, deadline_scale=deadline_scale)
            for policy in POLICIES:
                per_policy[policy].append(
                    simulate_replay(policy, tasks, budget_ms=budget_ms, seed=seed)
                )

        summary: dict[str, Any] = {}
        for policy, runs in per_policy.items():
            summary[policy] = {
                "mean_leases": round(statistics.mean(r["leases"] for r in runs), 2),
                "mean_active_duty_pct": round(statistics.mean(r["active_duty_pct"] for r in runs), 3),
                "mean_overhead_tax_pct": round(statistics.mean(r["overhead_tax_pct"] for r in runs), 3),
                "mean_utility_per_sec": round(statistics.mean(r["utility_per_sec"] for r in runs), 4),
                "total_deadline_misses": sum(r["deadline_misses"] for r in runs),
                "mean_deadline_miss_rate_pct": round(
                    statistics.mean(r["deadline_miss_rate_pct"] for r in runs), 3
                ),
                "max_revisit_ms": round(
                    max(
                        svc["revisit_max_ms"]
                        for r in runs
                        for svc in r["per_service"].values()
                    ),
                    2,
                ),
                "all_exclusive_non_overlap_ok": all(r["exclusive_non_overlap_ok"] for r in runs),
                "runs": runs,
            }
        profile_results[profile] = summary

    return {
        "schema": "fg-r9-hardware-replay-v1",
        "simulated": True,
        "parameter_source": "measured_s3_hardware",
        "disclaimer": (
            "Discrete-event replay driven by measured ESP32-S3 M7-M13 timings; "
            "NOT live simultaneous RF capture."
        ),
        "budget_s": budget_s,
        "seeds": seeds,
        "deadline_scale": deadline_scale,
        "measured_switch_overhead_ms": MEASURED_S3_PROVENANCE,
        "measured_memory_envelope": MEASURED_S3_MEMORY_ENVELOPE,
        "profiles": profile_results,
    }


def _run_selftest() -> bool:
    r1 = run_replay_benchmark(budget_s=30.0, seeds=2, profiles=PROFILES)
    r2 = run_replay_benchmark(budget_s=30.0, seeds=2, profiles=PROFILES)
    if r1 != r2:
        raise AssertionError("non-deterministic replay output")
    if r1["simulated"] is not True or r1["parameter_source"] != "measured_s3_hardware":
        raise AssertionError("missing simulated/parameter_source provenance tags")
    for prof, pdata in r1["profiles"].items():
        for pol, s in pdata.items():
            if not s["all_exclusive_non_overlap_ok"]:
                raise AssertionError(f"overlap failure in {prof}/{pol}")
            if not (0.0 < s["mean_active_duty_pct"] < 100.0):
                raise AssertionError(f"invalid duty cycle in {prof}/{pol}")
    # Negative control: impossibly tight deadlines must trigger misses.
    tight = run_replay_benchmark(budget_s=10.0, seeds=1, profiles=("4service",), deadline_scale=0.1)
    if tight["profiles"]["4service"]["fixed_cycle3"]["total_deadline_misses"] <= 0:
        raise AssertionError("negative control failed to detect deadline misses")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budget-s", type=float, default=60.0, help="Replay wall-clock budget (seconds)")
    parser.add_argument("--seeds", type=int, default=5, help="Number of paired deterministic seeds")
    parser.add_argument(
        "--profile",
        choices=("all", *PROFILES),
        default="all",
        help="Service profile to replay",
    )
    parser.add_argument("--deadline-scale", type=float, default=1.0, help="Scale factor on revisit deadlines")
    parser.add_argument("--json", action="store_true", help="Emit JSON report to stdout")
    parser.add_argument("--json-out", type=Path, help="Optional file path to write JSON report")
    parser.add_argument("--selftest", action="store_true", help="Run built-in verification checks")
    args = parser.parse_args(argv)

    if args.selftest:
        _run_selftest()
        print("selftest OK")
        return 0

    selected = PROFILES if args.profile == "all" else (args.profile,)
    result = run_replay_benchmark(
        budget_s=args.budget_s,
        seeds=args.seeds,
        profiles=selected,
        deadline_scale=args.deadline_scale,
    )
    text = json.dumps(result, indent=2)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text + "\n", encoding="utf-8")
    if args.json or args.json_out is None:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
