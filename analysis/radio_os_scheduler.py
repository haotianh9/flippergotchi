#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline R9 multi-protocol passive sensing scheduler simulator (SIMULATED).

Stdlib-only discrete-event simulator grounded in the FlipperGotchi Radio OS
roadmap (§8.9). Models a single shared ESP32-S3 RF chain with exclusive leases
and measured switch overheads:

- ``wifi_rx``: acquire 8.0 ms, release 3.0 ms (11.0 ms total overhead)
- ``sdr_rx``:  acquire 4.0 ms, release 0.2 ms (4.2 ms total overhead)
- ``lte_pss``: acquire 5.0 ms, release 0.5 ms (5.5 ms total overhead)

Compares an adaptive utility-per-second scheduler (decayed-belief novelty +
UCB exploration over ``(modality, slot)``) against ``round_robin`` and
``wifi_only`` baselines at matched wall-clock budgets across seeded synthetic
environments. Every output record is explicitly stamped ``"simulated": true``;
these are synthetic model results, NOT live RF measurements.

Usage:
    python analysis/radio_os_scheduler.py --budget-s 60 --seeds 5
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Measured/modeled S3 exclusive-lease transition overheads (milliseconds).
SWITCH_OVERHEAD_MS: dict[str, tuple[float, float]] = {
    "wifi_rx": (8.0, 3.0),
    "sdr_rx": (4.0, 0.2),
    "lte_pss": (5.0, 0.5),
}


@dataclass(frozen=True)
class TaskSlot:
    slot_id: str
    modality: str
    freq_mhz: int
    dwell_ms: float
    # True latent event rate (events per second) in the synthetic world
    base_rate: float
    info_value: float
    burst_prob: float = 0.0
    burst_mult: float = 1.0


@dataclass(frozen=True)
class LeaseEvent:
    seq: int
    slot_id: str
    modality: str
    freq_mhz: int
    start_ms: float
    acquire_end_ms: float
    dwell_end_ms: float
    end_ms: float
    info_gain: float
    novelty: int
    busy_detected: bool


def build_environment(env_kind: str, seed: int) -> list[TaskSlot]:
    """Create a deterministic synthetic multi-protocol RF environment."""
    rng = random.Random(seed)
    slots: list[TaskSlot] = []

    if env_kind == "mixed_dynamic":
        # 3 Wi-Fi channels (one busy, one bursty, one quiet), 2 SDR bands, 2 LTE PSS bands.
        slots += [
            TaskSlot("wifi_ch1", "wifi_rx", 2412, 120.0, 0.6, 1.0, burst_prob=0.10, burst_mult=3.0),
            TaskSlot("wifi_ch6", "wifi_rx", 2437, 120.0, 3.2, 1.0, burst_prob=0.25, burst_mult=2.5),
            TaskSlot("wifi_ch11", "wifi_rx", 2462, 120.0, 0.3, 1.0, burst_prob=0.05, burst_mult=2.0),
            TaskSlot("sdr_2437", "sdr_rx", 2437, 60.0, 2.8, 1.15, burst_prob=0.35, burst_mult=3.0),
            TaskSlot("sdr_2462", "sdr_rx", 2462, 60.0, 0.25, 1.15, burst_prob=0.05, burst_mult=2.0),
            TaskSlot("lte_b3", "lte_pss", 1842, 40.0, 2.6, 1.5, burst_prob=0.20, burst_mult=2.5),
            TaskSlot("lte_b1", "lte_pss", 2140, 40.0, 0.15, 1.5, burst_prob=0.05, burst_mult=1.5),
        ]
    elif env_kind == "lte_sparse":
        slots += [
            TaskSlot("wifi_ch1", "wifi_rx", 2412, 120.0, 0.4, 0.9),
            TaskSlot("wifi_ch6", "wifi_rx", 2437, 120.0, 0.5, 0.9),
            TaskSlot("wifi_ch11", "wifi_rx", 2462, 120.0, 0.2, 0.9),
            TaskSlot("sdr_2437", "sdr_rx", 2437, 60.0, 0.6, 1.1, burst_prob=0.15, burst_mult=3.0),
            TaskSlot("sdr_2462", "sdr_rx", 2462, 60.0, 0.1, 1.1),
            TaskSlot("lte_b3", "lte_pss", 1842, 40.0, 4.2, 1.8, burst_prob=0.30, burst_mult=2.5),
            TaskSlot("lte_b7", "lte_pss", 2655, 40.0, 0.1, 1.8),
        ]
    elif env_kind == "uniform_control":
        # Negative control: identical rate/value/dwell across all slots (little gain for adaptation).
        for idx, (mod, freq, dwell) in enumerate([
            ("wifi_rx", 2412, 80.0),
            ("wifi_rx", 2437, 80.0),
            ("wifi_rx", 2462, 80.0),
            ("sdr_rx", 2437, 80.0),
            ("sdr_rx", 2462, 80.0),
            ("lte_pss", 1842, 80.0),
            ("lte_pss", 2140, 80.0),
        ]):
            slots.append(TaskSlot(f"slot_{idx}_{mod}", mod, freq, dwell, 1.5, 1.0))
    else:
        raise ValueError(f"unknown environment kind: {env_kind!r}")

    # Small per-seed jitter so paired seeds differ while staying strictly reproducible.
    if env_kind != "uniform_control":
        jittered: list[TaskSlot] = []
        for s in slots:
            factor = 1.0 + rng.uniform(-0.12, 0.12)
            jittered.append(TaskSlot(
                slot_id=s.slot_id,
                modality=s.modality,
                freq_mhz=s.freq_mhz,
                dwell_ms=s.dwell_ms,
                base_rate=round(s.base_rate * factor, 4),
                info_value=s.info_value,
                burst_prob=s.burst_prob,
                burst_mult=s.burst_mult,
            ))
        return jittered
    return slots


def _poisson_sample(lam: float, rng: random.Random) -> int:
    """Knuth Poisson sampler for modest rates (stdlib only)."""
    if lam <= 0.0:
        return 0
    limit = math.exp(-lam)
    k = 0
    p = 1.0
    while p > limit:
        k += 1
        p *= rng.random()
    return k - 1


def _verify_exclusive_non_overlap(events: list[LeaseEvent]) -> None:
    """Assert strict single-RF-chain non-overlap across every lease transition."""
    prev_end = 0.0
    for ev in events:
        if ev.start_ms + 1e-9 < prev_end:
            raise AssertionError(
                f"RF lease overlap detected: seq={ev.seq} start={ev.start_ms} < prev_end={prev_end}"
            )
        if not (ev.start_ms <= ev.acquire_end_ms <= ev.dwell_end_ms <= ev.end_ms):
            raise AssertionError(f"invalid lease timestamps on seq={ev.seq}")
        prev_end = ev.end_ms


def simulate_policy(
    policy: str,
    slots: list[TaskSlot],
    *,
    budget_ms: float = 60_000.0,
    seed: int = 0,
    decay: float = 0.90,
    explore_c: float = 0.65,
) -> dict[str, Any]:
    """Run one policy over ``slots`` for ``budget_ms`` with exclusive RF leases."""
    if policy not in {"adaptive", "round_robin", "wifi_only"}:
        raise ValueError(f"unknown policy: {policy!r}")

    rng = random.Random(seed * 997 + 17)
    eligible = [s for s in slots if s.modality == "wifi_rx"] if policy == "wifi_only" else list(slots)
    if not eligible:
        raise ValueError(f"policy {policy!r} has no eligible slots")

    # Per-slot online belief state (used by adaptive policy).
    visits = {s.slot_id: 0 for s in eligible}
    ema_info = {s.slot_id: 0.0 for s in eligible}
    last_end_ms = {s.slot_id: 0.0 for s in eligible}
    seen_novel_pool: dict[str, int] = {s.slot_id: 0 for s in eligible}

    now_ms = 0.0
    rr_idx = 0
    seq = 0
    events: list[LeaseEvent] = []
    total_info = 0.0
    total_novel = 0
    total_overhead_ms = 0.0
    total_dwell_ms = 0.0
    modality_time_ms: dict[str, float] = {"wifi_rx": 0.0, "sdr_rx": 0.0, "lte_pss": 0.0}
    modality_leases: dict[str, int] = {"wifi_rx": 0, "sdr_rx": 0, "lte_pss": 0}
    last_slot_id: str | None = None

    while True:
        if policy == "adaptive":
            # Ensure every slot is probed once before greedy UCB scoring.
            unvisited = [s for s in eligible if visits[s.slot_id] == 0]
            if unvisited:
                chosen = unvisited[0]
            else:
                total_visits = max(1, sum(visits.values()))
                best_score = -1.0
                chosen = eligible[0]
                for s in eligible:
                    acq, rel = SWITCH_OVERHEAD_MS[s.modality]
                    # Skip switching overhead if already tuned to same modality & freq.
                    step_ov = 0.5 if (last_slot_id == s.slot_id) else (acq + rel)
                    step_total_s = (s.dwell_ms + step_ov) / 1000.0
                    # Small staleness bonus encourages revisiting quiet slots occasionally.
                    age_s = max(0.0, (now_ms - last_end_ms[s.slot_id]) / 1000.0)
                    staleness = min(0.6, 0.08 * age_s)
                    ucb = explore_c * math.sqrt(math.log(total_visits + 1.0) / visits[s.slot_id])
                    score = (ema_info[s.slot_id] + staleness + ucb) / step_total_s
                    if score > best_score:
                        best_score = score
                        chosen = s
        else:
            chosen = eligible[rr_idx % len(eligible)]
            rr_idx += 1

        acq_ms, rel_ms = SWITCH_OVERHEAD_MS[chosen.modality]
        if policy == "adaptive" and last_slot_id == chosen.slot_id:
            # Stay tuned on same slot: minimal settle instead of full teardown/reacquire.
            acq_eff, rel_eff = 0.5, 0.0
        else:
            acq_eff, rel_eff = acq_ms, rel_ms

        total_step_ms = acq_eff + chosen.dwell_ms + rel_eff
        if now_ms + total_step_ms > budget_ms + 1e-9:
            break

        # Sample synthetic observation yield for this dwell window.
        rate = chosen.base_rate
        burst = rng.random() < chosen.burst_prob
        if burst:
            rate *= chosen.burst_mult
        dwell_s = chosen.dwell_ms / 1000.0
        hits = _poisson_sample(rate * dwell_s, rng)
        # Mild diminishing return when repeatedly hammering the exact same slot.
        sat = 1.0 / (1.0 + 0.015 * seen_novel_pool[chosen.slot_id])
        info_gain = hits * chosen.info_value * (0.65 + 0.35 * sat)

        start_ms = now_ms
        acquire_end_ms = start_ms + acq_eff
        dwell_end_ms = acquire_end_ms + chosen.dwell_ms
        end_ms = dwell_end_ms + rel_eff

        events.append(LeaseEvent(
            seq=seq,
            slot_id=chosen.slot_id,
            modality=chosen.modality,
            freq_mhz=chosen.freq_mhz,
            start_ms=start_ms,
            acquire_end_ms=acquire_end_ms,
            dwell_end_ms=dwell_end_ms,
            end_ms=end_ms,
            info_gain=info_gain,
            novelty=hits,
            busy_detected=hits > 0,
        ))

        visits[chosen.slot_id] += 1
        seen_novel_pool[chosen.slot_id] += hits
        ema_info[chosen.slot_id] = decay * ema_info[chosen.slot_id] + (1.0 - decay) * info_gain
        last_end_ms[chosen.slot_id] = end_ms
        last_slot_id = chosen.slot_id

        now_ms = end_ms
        seq += 1
        total_info += info_gain
        total_novel += hits
        total_overhead_ms += acq_eff + rel_eff
        total_dwell_ms += chosen.dwell_ms
        modality_time_ms[chosen.modality] += total_step_ms
        modality_leases[chosen.modality] += 1

    _verify_exclusive_non_overlap(events)
    elapsed_s = max(now_ms / 1000.0, 1e-9)
    return {
        "policy": policy,
        "simulated": True,
        "elapsed_ms": round(now_ms, 3),
        "budget_ms": budget_ms,
        "leases": len(events),
        "overhead_ms": round(total_overhead_ms, 3),
        "dwell_ms": round(total_dwell_ms, 3),
        "coverage_pct": round(100.0 * total_dwell_ms / max(now_ms, 1e-9), 3),
        "total_info_gain": round(total_info, 4),
        "total_events": total_novel,
        "utility_per_sec": round(total_info / elapsed_s, 4),
        "events_per_sec": round(total_novel / elapsed_s, 4),
        "modality_time_pct": {
            k: round(100.0 * v / max(now_ms, 1e-9), 2)
            for k, v in modality_time_ms.items()
        },
        "modality_leases": modality_leases,
        "exclusive_non_overlap_ok": True,
    }


def run_benchmark(
    *,
    budget_s: float = 60.0,
    seeds: int = 5,
    environments: tuple[str, ...] = ("mixed_dynamic", "lte_sparse", "uniform_control"),
) -> dict[str, Any]:
    """Run paired multi-seed comparisons across all configured environments."""
    budget_ms = budget_s * 1000.0
    env_results: dict[str, Any] = {}

    for env_kind in environments:
        per_policy: dict[str, list[dict[str, Any]]] = {
            "adaptive": [],
            "round_robin": [],
            "wifi_only": [],
        }
        for seed in range(seeds):
            slots = build_environment(env_kind, seed)
            for policy in ("adaptive", "round_robin", "wifi_only"):
                per_policy[policy].append(
                    simulate_policy(policy, slots, budget_ms=budget_ms, seed=seed)
                )

        summary: dict[str, Any] = {}
        for policy, runs in per_policy.items():
            utils = [r["utility_per_sec"] for r in runs]
            covs = [r["coverage_pct"] for r in runs]
            summary[policy] = {
                "mean_utility_per_sec": round(statistics.mean(utils), 4),
                "stdev_utility_per_sec": round(statistics.pstdev(utils), 4) if len(utils) > 1 else 0.0,
                "min_utility_per_sec": round(min(utils), 4),
                "max_utility_per_sec": round(max(utils), 4),
                "mean_coverage_pct": round(statistics.mean(covs), 2),
                "runs": runs,
            }

        rr_mean = summary["round_robin"]["mean_utility_per_sec"]
        wifi_mean = summary["wifi_only"]["mean_utility_per_sec"]
        ad_mean = summary["adaptive"]["mean_utility_per_sec"]
        summary["adaptive_vs_round_robin_pct"] = round(
            100.0 * (ad_mean - rr_mean) / max(rr_mean, 1e-9), 2
        )
        summary["adaptive_vs_wifi_only_pct"] = round(
            100.0 * (ad_mean - wifi_mean) / max(wifi_mean, 1e-9), 2
        )
        env_results[env_kind] = summary

    return {
        "schema": "fg-r9-scheduler-sim-v1",
        "simulated": True,
        "note": "Synthetic discrete-event simulation using measured S3 switch overheads; NOT live RF data.",
        "budget_s": budget_s,
        "seeds": seeds,
        "switch_overhead_ms": {
            k: {"acquire_ms": v[0], "release_ms": v[1], "total_ms": round(v[0] + v[1], 3)}
            for k, v in SWITCH_OVERHEAD_MS.items()
        },
        "environments": env_results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budget-s", type=float, default=60.0, help="Observation budget per run (seconds)")
    parser.add_argument("--seeds", type=int, default=5, help="Number of paired random seeds per environment")
    parser.add_argument("--json-out", type=Path, help="Optional path to write full JSON summary")
    args = parser.parse_args(argv)

    result = run_benchmark(budget_s=args.budget_s, seeds=args.seeds)
    text = json.dumps(result, indent=2)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
