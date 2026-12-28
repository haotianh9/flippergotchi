#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Analyse an exported Walk Survey bundle (Issue #1).

Dependency-free and offline: reads a bundle produced by
``tools/export_walk_survey.py`` and derives:

  * a cumulative unique-BSSID discovery curve over elapsed survey time,
  * RF-context segments from the strategy-independent reference scans (BSSID
    fingerprint change, Jaccard overlap) — advisory, not proof of a new physical
    location,
  * MARK events aligned to time and segment,
  * device reliability from the periodic health records and outcome records
    (UART drops, queue peak, parser errors, battery, SD free space),
  * an explicit exploratory-only A/B note when per-cycle policy reasons exist.

The report never claims a multi-location result: a Walk Survey is continuous
movement, so any strategy comparison is confounded by time and environment.

Usage:
    python analysis/analyze_walk_survey.py <bundle_dir> \
        --json-out <path> --md-out <path> [--overlap-threshold 0.5]
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import capture_classifier  # noqa: E402
import dependency_policy  # noqa: E402
import fgutil  # noqa: E402


repo_display = fgutil.repo_display
_as_int = fgutil.as_int


def load_records(bundle: Path) -> dict[str, list[dict[str, Any]]]:
    """Load walk events, outcomes, telemetry and windows from a bundle."""
    root = bundle / "flippergotchi"
    result: dict[str, list[dict[str, Any]]] = {
        "walk": [],
        "walk_window": [],
        "window": [],
        "outcome": [],
        "radio_state": [],
        "telemetry": [],
    }
    for path in sorted((root / "modules").glob("*.jsonl")):
        for row in fgutil.load_jsonl(path, collect_parse_errors=True):
            if not isinstance(row, dict):
                continue
            if row.get("phase") == "walk" and row.get("walk_event"):
                result["walk"].append(row)
            elif row.get("type") == "walk_window":
                result["walk_window"].append(row)
            elif row.get("type") == "outcome":
                result["outcome"].append(row)
            elif row.get("type") == "radio_state":
                result["radio_state"].append(row)
    for path in sorted((root / "telemetry").glob("session_*.jsonl")):
        for row in fgutil.load_jsonl(path, collect_parse_errors=True):
            if isinstance(row, dict):
                result["telemetry"].append(row)
    for path in sorted((root / "windows").glob("windows_*.jsonl")):
        for row in fgutil.load_jsonl(path, collect_parse_errors=True):
            if isinstance(row, dict):
                result["window"].append(row)

    for rows in result.values():
        rows.sort(key=lambda r: _as_int(r.get("tick")))
    return result


def discovery_curve(telemetry: list[dict[str, Any]]) -> dict[str, Any]:
    """Cumulative unique BSSID count over the first-seen time of each BSSID."""
    seen: set[str] = set()
    points: list[dict[str, Any]] = []
    first_tick = min((_as_int(r.get("tick")) for r in telemetry), default=0)
    for row in telemetry:
        bssid = str(row.get("bssid") or "")
        if not bssid or bssid in seen:
            continue
        seen.add(bssid)
        points.append(
            {
                "tick": _as_int(row.get("tick")),
                "elapsed_ms": max(0, _as_int(row.get("tick")) - first_tick),
                "unique_bssids": len(seen),
            }
        )
    return {
        "unique_bssids_total": len(seen),
        "points": points,
        "rationale": (
            "Cumulative unique BSSIDs by first observation. Elapsed time uses "
            "device ticks; this is a discovery curve, not a policy comparison."
        ),
    }


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    union = a | b
    return len(a & b) / len(union) if union else 1.0


def _is_reference_telemetry(row: dict[str, Any]) -> bool:
    """True for telemetry produced by a strategy-independent reference scan."""
    if row.get("walk_reference") in (True, "true", 1):
        return True
    return str(row.get("policy_reason", "")).startswith("walk-reference:")


def segment_rf_context(
    walk: list[dict[str, Any]],
    telemetry: list[dict[str, Any]],
    overlap_threshold: float,
) -> dict[str, Any]:
    """Segment RF contexts using reference-scan BSSID fingerprints.

    Each reference scan's fingerprint is the set of BSSIDs produced by that
    standard passive scan (explicit `walk_reference` telemetry, falling back to
    the `walk-reference:` policy reason for older logs). Non-reference action
    telemetry is excluded so an adaptive/baseline dwell cannot masquerade as an
    environment change. Consecutive fingerprints with Jaccard overlap below
    `overlap_threshold` start a new segment. This detects *RF environment
    change*, which is not the same as proving a physical move.
    """
    refs = [r for r in walk if r.get("walk_event") == "reference"]
    if not refs:
        return {
            "segments": [],
            "method": "reference-scan telemetry BSSID fingerprint Jaccard overlap",
            "fingerprint_source": "reference-scan telemetry only",
            "note": "no reference scans found; run with the Walk Survey firmware",
        }

    ref_ticks = [_as_int(r.get("tick")) for r in refs]
    segments: list[dict[str, Any]] = []
    prev_fp: set[str] | None = None
    segment_index = 0
    for i, ref in enumerate(refs):
        lo = 0 if i == 0 else ref_ticks[i - 1]
        hi = ref_ticks[i]
        fp = {
            str(row.get("bssid"))
            for row in telemetry
            if lo < _as_int(row.get("tick")) <= hi
            and row.get("bssid")
            and _is_reference_telemetry(row)
        }
        overlap = None if prev_fp is None else round(_jaccard(prev_fp, fp), 4)
        if prev_fp is not None and overlap is not None and overlap < overlap_threshold:
            segment_index += 1
        segments.append(
            {
                "reference_tick": hi,
                "bssid_count": len(fp),
                "overlap_with_previous": overlap,
                "rf_context_segment": segment_index,
                "walk_segment_tag": _as_int(ref.get("walk_segment")),
            }
        )
        prev_fp = fp

    boundaries = sum(1 for s in segments if s["walk_segment_tag"] > 0)
    return {
        "segments": segments,
        "segment_count": segment_index + 1,
        "on_device_segment_tags": boundaries,
        "method": "reference-scan telemetry BSSID fingerprint Jaccard overlap",
        "fingerprint_source": "reference-scan telemetry only",
        "note": (
            "RF context change is not proof of a distinct physical location. "
            "Channel changes, occlusion and AP load can also alter fingerprints; "
            "confirm sites with MARK or an independent time/location label."
        ),
    }


def reliability(
    walk: list[dict[str, Any]],
    outcome: list[dict[str, Any]],
    radio_state: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    health = [r for r in walk if r.get("walk_event") in {"start", "health", "stop", "reference"}]
    dropped = [_as_int(r.get("uart_dropped")) for r in health]
    peaks = [_as_int(r.get("rx_queue_peak")) for r in health]
    battery = [_as_int(r.get("battery_pct")) for r in health if _as_int(r.get("battery_pct")) > 0]
    sd_free = [_as_int(r.get("sd_free_bytes")) for r in health if _as_int(r.get("sd_free_bytes")) > 0]
    parser = [_as_int(r.get("parser_errors")) for r in health]
    heap_free = [_as_int(r.get("heap_free_bytes")) for r in health if _as_int(r.get("heap_free_bytes")) > 0]
    heap_block = [
        _as_int(r.get("heap_max_block_bytes")) for r in health if _as_int(r.get("heap_max_block_bytes")) > 0
    ]

    final_drop = max(dropped, default=0)
    final_peak = max(peaks, default=0)
    explicit_caps = [_as_int(r.get("rx_buffer_bytes")) for r in health if _as_int(r.get("rx_buffer_bytes")) > 0]
    if explicit_caps:
        queue_cap = max(explicit_caps)
    elif final_drop > 0 and 2048 <= final_peak <= 2048 + 64:
        queue_cap = 2048
    else:
        queue_cap = 4096
    radio = radio_state or []
    stop_events = [
        r for r in radio if r.get("event") in {"stop-command", "worker-idle"}
    ]
    return {
        "health_records": len(health),
        "outcome_records": len(outcome),
        "radio_state_records": len(radio),
        "radio_startup_recovery_events": sum(
            1 for r in radio if r.get("event") == "startup-recovery"
        ),
        "radio_stop_command_events": sum(
            1 for r in radio if r.get("event") == "stop-command"
        ),
        "radio_worker_idle_events": sum(
            1 for r in radio if r.get("event") == "worker-idle"
        ),
        "radio_router_teardown_events": sum(
            1 for r in radio if r.get("router_teardown_by_worker") is True
        ),
        "radio_disconnect_commands": sorted(
            {
                str(r.get("disconnect_command"))
                for r in radio
                if r.get("disconnect_command")
            }
        ),
        "radio_cleanup_logged": len(stop_events) >= 2,
        "uart_dropped_max_cumulative": final_drop,
        "rx_queue_peak_max": final_peak,
        "parser_errors_max": max(parser, default=0),
        "battery_pct_min": min(battery) if battery else None,
        "battery_pct_max": max(battery) if battery else None,
        "sd_free_bytes_min": min(sd_free) if sd_free else None,
        "heap_free_bytes_min": min(heap_free) if heap_free else None,
        "heap_max_block_bytes_min": min(heap_block) if heap_block else None,
        "queue_cap_bytes": queue_cap,
        "queue_cap_hit": final_peak >= queue_cap,
        "note": (
            f"Counters are cumulative per record. A rising uart_dropped and a "
            f"{queue_cap}-byte queue peak indicate RX saturation, which confounds any "
            "discovery-rate comparison for the affected windows."
        ),
    }


def marks(walk: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "tick": _as_int(r.get("tick")),
            "elapsed_ms": _as_int(r.get("elapsed_ms")),
            "segment": _as_int(r.get("walk_segment")),
            "detail": str(r.get("detail") or ""),
        }
        for r in walk
        if r.get("walk_event") == "mark"
    ]


def session_header(walk: list[dict[str, Any]], manifest: dict[str, Any]) -> dict[str, Any]:
    """Session/header fields from the on-device record plus export provenance."""
    header: dict[str, Any] = {}
    for row in walk:
        if row.get("walk_event") in {"header", "start", "reference", "health", "footer"}:
            if (
                row.get("walk_event") in {"header", "start"}
                and "walk_start_tick" not in header
            ):
                header["walk_start_tick"] = _as_int(row.get("tick"))
            for key in (
                "schema_version",
                "boot_id",
                "build_id",
                "config_hash",
                "utc_valid",
                "utc_time",
                "receive_only",
                "privacy_mode",
                "scan_band",
                "duration_limit_ms",
                "completion_reason",
            ):
                # The header carries the initial "running" value; the footer is
                # the authoritative final completion reason.
                if key in row and (
                    key not in header
                    or (key == "completion_reason" and row.get("walk_event") == "footer")
                ):
                    header[key] = row[key]
    header["walk_session_id"] = manifest.get("session_header", {}).get("walk_session_id")
    header["fap_sha256"] = manifest.get("fap_sha256")
    header["export_manifest_version"] = manifest.get("manifest_version")
    header["export_privacy_mode"] = manifest.get("privacy_mode")
    return header


def session_tick_epoch_offset(header: dict[str, Any]) -> int | None:
    """Map device ticks to pcap epoch ms using the session header anchor.

    The header records both ``tick`` and ``utc_time`` at essentially the same
    moment. Their difference lets raw-frame timestamps be placed on the same
    tick axis as AB/BA windows. If UTC was invalid at boot, no honest alignment
    is possible and capture-material A/B stays unavailable.
    """
    tick = _as_int(header.get("walk_start_tick"))
    if tick <= 0 or header.get("utc_valid") not in (True, "true", 1):
        return None
    utc_ms = capture_classifier.utc_time_to_ms(str(header.get("utc_time") or ""))
    if utc_ms is None:
        return None
    return utc_ms - tick


def bootstrap_ci(values: list[float], seed: int = 20261120) -> list[float]:
    """Percentile bootstrap CI for a mean; deterministic for reproducible reports."""
    if not values:
        return [0.0, 0.0]
    rng = random.Random(seed)
    means = []
    for _ in range(2000):
        sample = [rng.choice(values) for _ in values]
        means.append(statistics.fmean(sample))
    means.sort()
    lo = means[int(0.025 * (len(means) - 1))]
    hi = means[int(0.975 * (len(means) - 1))]
    return [round(lo, 4), round(hi, 4)]


def _window_observation_ms(row: dict[str, Any]) -> int | None:
    """Actual observation time, including in-window start/stop overhead."""
    ms = _as_int(row.get("actual_dwell_ms"))
    if ms <= 0:
        ms = _as_int(row.get("requested_dwell_ms"))
    return ms if ms > 0 else None


def _annotate_arm_discoveries(
    walk_windows: list[dict[str, Any]],
    telemetry: list[dict[str, Any]],
    capture_material: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Add per-arm discovery counts derived from telemetry, not global order.

    `new_in_session` is cumulative for the whole walk, so the first arm is
    structurally favoured. For each predeclared (pair, arm) block we walk its
    windows in tick order and count BSSIDs first seen inside that arm. The
    global counters remain available as legacy context.
    """
    annotated = [dict(row) for row in walk_windows]
    tel = sorted(
        (_as_int(row.get("tick")), str(row.get("bssid")))
        for row in telemetry
        if row.get("bssid")
    )
    capture_events: list[tuple[int, str]] = []
    if capture_material and capture_material.get("aligned_to_walk_ticks"):
        capture_events = sorted(
            (_as_int(row.get("tick")), str(row.get("bssid")))
            for row in capture_material.get("material_timeline", [])
            if row.get("tick") is not None and row.get("bssid")
        )
    groups: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
    for idx, row in enumerate(annotated):
        arm = str(row.get("arm") or "")
        if arm not in {"baseline", "adaptive"}:
            continue
        if row.get("warmup") in (True, "true") or row.get("reference") in (True, "true"):
            continue
        if str(row.get("observation") or "") == "failed":
            continue
        pair = str(row.get("pair_id") or "n/a")
        groups[pair].append((_as_int(row.get("tick")), idx, arm))

    for items in groups.values():
        seen_by_arm: dict[str, set[str]] = {"baseline": set(), "adaptive": set()}
        seen_capture_by_arm: dict[str, set[str]] = {"baseline": set(), "adaptive": set()}
        last_tick = min(tick for tick, _, _ in items) - 1
        for tick, idx, arm in sorted(items):
            interval = [bssid for t, bssid in tel if last_tick < t <= tick]
            seen = seen_by_arm[arm]
            fresh = [bssid for bssid in interval if bssid not in seen]
            annotated[idx]["_new_in_arm"] = len(fresh)
            seen.update(interval)

            capture_interval = [
                bssid for t, bssid in capture_events if last_tick < t <= tick
            ]
            capture_seen = seen_capture_by_arm[arm]
            fresh_capture = [
                bssid for bssid in capture_interval if bssid not in capture_seen
            ]
            annotated[idx]["_new_capture_material"] = len(fresh_capture)
            capture_seen.update(capture_interval)
            last_tick = max(last_tick, tick)

    for row in annotated:
        row.setdefault("_new_capture_material", 0)
        row["_observation_ms"] = _window_observation_ms(row)
    return annotated


def crossover_analysis(
    walk_windows: list[dict[str, Any]],
    telemetry: list[dict[str, Any]] | None = None,
    capture_material: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Analyse balanced AB/BA blocks without silently excluding bad windows.

    Units are predeclared `pair_id` blocks; warmup and reference windows are
    excluded by design, and every exclusion is counted. Pair comparisons use
    per-arm discoveries divided by actual observation time, so unequal dwell
    lengths cannot masquerade as a policy effect. Reliability-gated intervals
    only use pairs where neither arm lost UART bytes.

    Crackable-material first sightings are a co-primary metric: they use the same
    pairs, per-arm first-sighting rule and time normalization as BSSID discovery,
    but only when raw PCAP evidence is present and tick-aligned. Missing capture
    evidence is reported as unavailable, never as a zero discovery rate.
    """
    annotated = _annotate_arm_discoveries(walk_windows, telemetry or [], capture_material)
    pairs: dict[str, dict[str, list[dict[str, Any]]]] = {}
    exclusions = {
        "warmup": 0,
        "reference": 0,
        "failed_observation": 0,
        "unknown_arm": 0,
        "missing_time": 0,
    }
    usable: dict[str, list[dict[str, Any]]] = {"baseline": [], "adaptive": []}
    arm_rows: dict[str, list[dict[str, Any]]] = {"baseline": [], "adaptive": []}
    capture_available = bool(
        capture_material
        and capture_material.get("available")
        and capture_material.get("aligned_to_walk_ticks")
    )

    for row in annotated:
        arm = str(row.get("arm") or "")
        if arm not in usable:
            exclusions["unknown_arm"] += 1
            continue
        arm_rows[arm].append(row)
        if row.get("warmup") in (True, "true"):
            exclusions["warmup"] += 1
            continue
        if row.get("reference") in (True, "true"):
            exclusions["reference"] += 1
            continue
        if str(row.get("observation") or "") == "failed":
            exclusions["failed_observation"] += 1
            continue
        if row.get("_observation_ms") is None:
            exclusions["missing_time"] += 1
            continue
        pair = str(row.get("pair_id") or "n/a")
        pairs.setdefault(pair, {"baseline": [], "adaptive": []})[arm].append(row)
        usable[arm].append(row)

    per_arm = {}
    for arm, rows in usable.items():
        global_discoveries = [_as_int(r.get("new_in_session")) for r in rows]
        arm_discoveries = [_as_int(r.get("_new_in_arm")) for r in rows]
        capture_discoveries = [
            _as_int(r.get("_new_capture_material")) for r in rows
        ]
        observed_ms = [_as_int(r.get("_observation_ms")) for r in rows]
        total_discoveries = sum(arm_discoveries)
        total_capture = sum(capture_discoveries)
        total_ms = sum(observed_ms)
        per_arm[arm] = {
            "windows": len(rows),
            "global_new_in_session_total": sum(global_discoveries),
            "arm_new_total": total_discoveries,
            "arm_capture_material_total": total_capture,
            "observed_ms_total": total_ms,
            "arm_discoveries_per_s": round(total_discoveries * 1000.0 / total_ms, 6)
            if total_ms > 0
            else None,
            "arm_capture_material_per_s": round(total_capture * 1000.0 / total_ms, 6)
            if total_ms > 0
            else None,
            "drop_windows": sum(1 for r in rows if _as_int(r.get("rx_dropped_delta")) > 0),
            "failure_windows": sum(
                1
                for r in arm_rows[arm]
                if str(r.get("observation") or "") == "failed"
                or str(r.get("execution") or "") in {"error", "timeout"}
            ),
        }

    diffs_all: list[float] = []
    diffs_clean: list[float] = []
    capture_diffs_all: list[float] = []
    capture_diffs_clean: list[float] = []
    pair_rows = []
    for pair, arms in sorted(pairs.items()):
        if not arms["baseline"] or not arms["adaptive"]:
            continue
        b_new = sum(_as_int(r.get("_new_in_arm")) for r in arms["baseline"])
        a_new = sum(_as_int(r.get("_new_in_arm")) for r in arms["adaptive"])
        b_capture = sum(
            _as_int(r.get("_new_capture_material")) for r in arms["baseline"]
        )
        a_capture = sum(
            _as_int(r.get("_new_capture_material")) for r in arms["adaptive"]
        )
        b_ms = sum(_as_int(r.get("_observation_ms")) for r in arms["baseline"])
        a_ms = sum(_as_int(r.get("_observation_ms")) for r in arms["adaptive"])
        if b_ms <= 0 or a_ms <= 0:
            continue
        b_rate = b_new * 1000.0 / b_ms
        a_rate = a_new * 1000.0 / a_ms
        diff = round(a_rate - b_rate, 6)
        diffs_all.append(diff)
        b_capture_rate = b_capture * 1000.0 / b_ms
        a_capture_rate = a_capture * 1000.0 / a_ms
        capture_diff = round(a_capture_rate - b_capture_rate, 6)
        if capture_available:
            capture_diffs_all.append(capture_diff)
        clean = all(
            _as_int(r.get("rx_dropped_delta")) == 0
            and str(r.get("observation") or "") != "failed"
            for r in arms["baseline"] + arms["adaptive"]
        )
        if clean:
            diffs_clean.append(diff)
            if capture_available:
                capture_diffs_clean.append(capture_diff)
        time_ratio = round(max(a_ms, b_ms) / float(min(a_ms, b_ms)), 4)
        pair_rows.append(
            {
                "pair_id": pair,
                "baseline_windows": len(arms["baseline"]),
                "adaptive_windows": len(arms["adaptive"]),
                "baseline_observed_ms": b_ms,
                "adaptive_observed_ms": a_ms,
                "baseline_arm_new": b_new,
                "adaptive_arm_new": a_new,
                "baseline_capture_material_new": b_capture,
                "adaptive_capture_material_new": a_capture,
                "baseline_rate_per_s": round(b_rate, 6),
                "adaptive_rate_per_s": round(a_rate, 6),
                "adaptive_minus_baseline_rate_per_s": diff,
                "baseline_capture_material_rate_per_s": round(b_capture_rate, 6),
                "adaptive_capture_material_rate_per_s": round(a_capture_rate, 6),
                "adaptive_minus_baseline_capture_rate_per_s": capture_diff,
                "observation_time_ratio": time_ratio,
                "time_balanced": time_ratio <= 1.5,
                "reliability_clean": clean,
            }
        )

    ci_all = bootstrap_ci(diffs_all)
    ci_clean = bootstrap_ci(diffs_clean)
    capture_ci_all = bootstrap_ci(capture_diffs_all)
    capture_ci_clean = bootstrap_ci(capture_diffs_clean)
    sufficient = bool(telemetry) and len(diffs_all) >= 5 and len(diffs_clean) >= 5
    capture_sufficient = (
        capture_available
        and len(capture_diffs_all) >= 5
        and len(capture_diffs_clean) >= 5
    )
    clean_pairs = [p for p in pair_rows if p["reliability_clean"]]
    reliability_ok = (
        sufficient
        and ci_clean[0] > 0
        and sum(v["drop_windows"] for v in per_arm.values()) == 0
        and all(p["time_balanced"] for p in clean_pairs)
    )
    co_primary_gate_passed = (
        None
        if not capture_available
        else bool(
            capture_sufficient
            and capture_ci_clean[0] > 0
            and reliability_ok
        )
    )
    decision = "insufficient-data" if not sufficient else "exploratory"
    return {
        "units": "predeclared AB/BA pair blocks, per-arm discoveries per observed second",
        "comparison_metric": "arm_new_total / observed_ms_total * 1000",
        "co_primary_metric": (
            "arm_capture_material_total / observed_ms_total * 1000"
        ),
        "primary_metrics": [
            {
                "name": "bssid_discovery_rate_per_s",
                "available": bool(telemetry),
                "definition": "arm_new_total / observed_ms_total * 1000",
            },
            {
                "name": "crackable_material_rate_per_s",
                "available": capture_available,
                "definition": (
                    "arm_capture_material_total / observed_ms_total * 1000; "
                    "first crackable BSSID per arm from tick-aligned raw PCAP"
                ),
            },
        ],
        "observed_time_definition": (
            "actual_dwell_ms for each window: real observation including "
            "start/stop overhead inside that cycle; inter-cycle waits excluded"
        ),
        "discovery_definition": (
            "per-arm first sightings derived from telemetry within each "
            "predeclared (pair, arm) block; global new_in_session retained "
            "separately for legacy context"
        ),
        "telemetry_available": bool(telemetry),
        "per_arm": per_arm,
        "pairs": pair_rows,
        "paired_differences": len(diffs_all),
        "adaptive_minus_baseline_mean": round(statistics.fmean(diffs_all), 6)
        if diffs_all
        else None,
        "ci95_all_pairs": ci_all,
        "ci95_reliability_clean_pairs": ci_clean,
        "capture_material_available": capture_available,
        "capture_material_sufficient": capture_sufficient,
        "adaptive_minus_baseline_capture_mean": round(
            statistics.fmean(capture_diffs_all), 6
        )
        if capture_diffs_all
        else None,
        "ci95_capture_all_pairs": capture_ci_all,
        "ci95_capture_clean_pairs": capture_ci_clean,
        "co_primary_gate_passed": co_primary_gate_passed,
        "exclusions": exclusions,
        "reliability_gate_passed": reliability_ok,
        "decision": decision,
        "classification": (
            "insufficient paired data — cannot judge A/B effect"
            if decision == "insufficient-data"
            else "moving exploratory blocks — not a stationary multi-location result"
        ),
        "note": (
            "Rates remove unequal dwell length as a confound, and per-arm first "
            "sightings remove the global discovery-order advantage. A positive "
            "paired interval is still exploratory: action mix and RF environment "
            "vary between adjacent blocks. Confirmatory claims need stable-site "
            "ground truth, time-balanced pairs and the reliability gate."
        ),
    }


def site_ground_truth(
    walk: list[dict[str, Any]],
    annotations: list[dict[str, Any]],
    crossover: dict[str, Any],
) -> dict[str, Any]:
    """Apply optional post-hoc time/MARK annotations; never invent site labels."""
    mark_rows = [r for r in walk if r.get("walk_event") == "mark"]
    sites = {
        str(a.get("site_id"))
        for a in annotations
        if a.get("stable") and a.get("site_id")
    }
    annotated_pairs: dict[str, set[str]] = {}
    for ann in annotations:
        for pair in ann.get("pair_ids", []) or []:
            annotated_pairs.setdefault(str(pair), set()).add(str(ann.get("site_id")))
    per_site: dict[str, int] = {}
    for pair in crossover.get("pairs", []):
        for site in annotated_pairs.get(str(pair["pair_id"]), set()):
            per_site[site] = per_site.get(site, 0) + 1

    reasons = []
    if not sites:
        reasons.append("no independent stable-site annotations")
    if len(sites) < 3:
        reasons.append("fewer than 3 distinct annotated stable sites")
    if any(count < 5 for count in per_site.values()) or len(per_site) < 3:
        reasons.append("fewer than 5 balanced pairs at each of 3 sites")
    if not crossover.get("reliability_gate_passed"):
        reasons.append("UART reliability gate failed")
    co_primary = crossover.get("co_primary_gate_passed")
    if co_primary is False:
        reasons.append("co-primary crackable-material gate failed")
    return {
        "operator_marks": len(mark_rows),
        "annotation_count": len(annotations),
        "distinct_stable_sites": len(sites),
        "pairs_per_site": per_site,
        "co_primary_status": (
            "unavailable" if co_primary is None else ("pass" if co_primary else "fail")
        ),
        "confirmatory_gate_passed": not reasons,
        "reasons": reasons,
        "note": (
            "RF context segments and MARK presses are candidates, not physical "
            "site ground truth. Only operator annotations or timestamp-aligned "
            "external notes can supply that, and they remain optional."
        ),
    }


def render_md(report: dict[str, Any]) -> str:
    disc = report["discovery"]
    seg = report["rf_context"]
    rel = report["reliability"]
    hdr = report.get("session", {})
    cross = report.get("crossover", {})
    sites = report.get("site_ground_truth", {})
    capture = report.get("capture_material", {})
    deps = report.get("tool_dependencies", {})
    dep_summary = ", ".join(
        f"{tool.get('name')}={tool.get('status')}" for tool in deps.get("tools", [])
    ) or "none"
    lines = [
        "# Walk Survey analysis",
        "",
        f"Bundle: `{report['bundle']}` · exported {report['exported_at']} · device {report['control_port']}",
        "",
        "**Exploratory unless the confirmatory gate explicitly passes.** A Walk Survey is one "
        "continuous device session; any A/B here uses adjacent time blocks in a varying "
        "environment and must not be reported as a stationary multi-location discovery win.",
        "",
        "## Session and provenance",
        "",
        f"- Walk session ID: `{hdr.get('walk_session_id') or 'unknown'}`",
        f"- Schema: {hdr.get('schema_version', 'legacy')} · build: {hdr.get('build_id', 'unknown')}",
        f"- Config hash: `{hdr.get('config_hash', 'unknown')}` · FAP SHA-256: `{hdr.get('fap_sha256') or 'unavailable'}`",
        f"- Receive-only: {hdr.get('receive_only', 'unknown')} · privacy: {hdr.get('privacy_mode', 'unknown')}",
        f"- UTC valid: {hdr.get('utc_valid', 'unknown')} · time: {hdr.get('utc_time', 'n/a')}",
        f"- Export privacy: {hdr.get('export_privacy_mode') or 'legacy/unknown'}",
        "",
        "## Discovery",
        "",
        f"- Unique BSSIDs observed: **{disc['unique_bssids_total']}**",
        f"- Discovery curve points: {len(disc['points'])}",
        "",
        "## First crackable material timeline",
        "",
        f"- Raw PCAP evidence available: **{capture.get('available', False)}**",
        f"- Tick-aligned to Walk Survey: **{capture.get('aligned_to_walk_ticks', False)}**",
        f"- Handshake / PMKID BSSIDs: "
        f"{capture.get('summary', {}).get('handshake_bssids', 0)} / "
        f"{capture.get('summary', {}).get('pmkid_bssids', 0)}",
        f"- Crackable BSSIDs: **{capture.get('summary', {}).get('crackable_bssids', 0)}**",
        f"- Offline-only classifier: {capture.get('classifier', 'unavailable')}; "
        "no password recovery is performed.",
        f"- Optional tool checks: {dep_summary}",
        "",
    ]
    capture_rows = capture.get("material_timeline", [])
    if capture_rows:
        lines += [
            "| BSSID | Kind | Timestamp (ms) | Walk tick |",
            "|---|---|---|---|",
        ]
        for row in capture_rows:
            tick = row.get("tick")
            lines.append(
                f"| `{row['bssid']}` | {row['kind']} | "
                f"{row.get('timestamp_ms')} | {'n/a' if tick is None else tick} |"
            )
    else:
        lines.append("No crackable material found (or no raw PCAP was exported).")
    lines += [
        "",
        "## RF context segmentation",
        "",
        f"- Segments detected: **{seg.get('segment_count', 0)}** "
        f"(on-device tags: {seg.get('on_device_segment_tags', 0)})",
        f"- Reference scans: {len(seg.get('segments', []))}",
        f"- Method: {seg.get('method', 'n/a')}",
        "",
        seg.get("note", ""),
        "",
        "| Reference tick | BSSIDs | Overlap | Segment |",
        "|---|---|---|---|",
    ]
    for s in seg.get("segments", []):
        overlap = s["overlap_with_previous"]
        lines.append(
            f"| {s['reference_tick']} | {s['bssid_count']} | "
            f"{'—' if overlap is None else overlap} | {s['rf_context_segment']} |"
        )
    lines += [
        "",
        "## Automated AB/BA crossover (exploratory)",
        "",
        f"- Classification: **{cross.get('classification', 'no crossover data')}**",
        f"- Decision: **{cross.get('decision', 'insufficient-data')}** · "
        f"paired units: {cross.get('paired_differences', 0)}",
        f"adaptive − baseline rate: {cross.get('adaptive_minus_baseline_mean')} "
        f"discoveries/s ({cross.get('comparison_metric', 'n/a')})",
        f"- 95% CI all pairs: {cross.get('ci95_all_pairs')} · "
        f"reliability-clean: {cross.get('ci95_reliability_clean_pairs')}",
        f"- Time basis: {cross.get('observed_time_definition', 'n/a')}",
        f"- Discovery basis: {cross.get('discovery_definition', 'n/a')}",
        f"- Co-primary crackable-material metric: "
        f"{cross.get('co_primary_metric', 'n/a')} · "
        f"available: **{cross.get('capture_material_available', False)}**",
        f"adaptive − baseline capture rate: "
        f"{cross.get('adaptive_minus_baseline_capture_mean')} materials/s "
        f"(clean 95% CI: {cross.get('ci95_capture_clean_pairs')})",
        f"- Co-primary gate passed: **{cross.get('co_primary_gate_passed')}** "
        "(None = raw PCAP evidence unavailable)",
        f"- Reliability gate passed: **{cross.get('reliability_gate_passed', False)}**",
        f"- Exclusions: {cross.get('exclusions', {})}",
        "",
        cross.get("note", ""),
        "",
        "## Stable-site confirmatory gate",
        "",
        f"- Distinct annotated stable sites: {sites.get('distinct_stable_sites', 0)}",
        f"- Pairs per site: {sites.get('pairs_per_site', {})}",
        f"- Confirmatory gate passed: **{sites.get('confirmatory_gate_passed', False)}**",
    ]
    for reason in sites.get("reasons", []):
        lines.append(f"  - {reason}")
    lines.append("")
    lines.append(sites.get("note", ""))
    lines += [
        "",
        "## MARK events",
        "",
    ]
    if report["marks"]:
        lines.append("| Tick | Elapsed (ms) | Segment | Detail |")
        lines.append("|---|---|---|---|")
        for m in report["marks"]:
            lines.append(
                f"| {m['tick']} | {m['elapsed_ms']} | {m['segment']} | {m['detail']} |"
            )
    else:
        lines.append("No MARK events recorded.")
    lines += [
        "",
        "## Device reliability",
        "",
        f"- Health records: {rel['health_records']}, outcome records: {rel['outcome_records']}",
        f"- Radio startup recovery: {rel.get('radio_startup_recovery_events', 0)} "
        f"(normal stop is the cleanup contract)",
        f"- Radio cleanup logged: **{rel.get('radio_cleanup_logged', False)}** "
        f"(stop-command {rel.get('radio_stop_command_events', 0)}, "
        f"worker-idle {rel.get('radio_worker_idle_events', 0)}, "
        f"router-teardown {rel.get('radio_router_teardown_events', 0)}, "
        f"commands {', '.join(rel.get('radio_disconnect_commands', [])) or 'none'})",
        f"- UART dropped (cumulative max): {rel['uart_dropped_max_cumulative']}",
        f"- RX queue peak: {rel['rx_queue_peak_max']} / {rel['queue_cap_bytes']} "
        f"({'cap hit' if rel['queue_cap_hit'] else 'below cap'})",
        f"- Parser errors (max): {rel['parser_errors_max']}",
        f"- Battery: {rel['battery_pct_min']}–{rel['battery_pct_max']} %",
        f"- SD free (min): {rel['sd_free_bytes_min']} bytes",
        f"- Heap free (min): {rel['heap_free_bytes_min']} bytes",
        f"- Max heap block (min): {rel['heap_max_block_bytes_min']} bytes",
        "",
        rel["note"],
        "",
    ]
    return "\n".join(lines)


def analyse(
    bundle: Path,
    overlap_threshold: float = 0.5,
    annotations: list[dict[str, Any]] | None = None,
    check_recovery_tools: bool = False,
    check_tshark: bool = False,
) -> dict[str, Any]:
    records = load_records(bundle)
    manifest_path = bundle / "run_info.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    header = session_header(records["walk"], manifest)
    tick_anchor = session_tick_epoch_offset(header)
    capture = capture_classifier.classify_bundle(bundle, tick_epoch_offset_ms=tick_anchor)
    deps = dependency_policy.analysis_dependencies(
        raw_pcap_available=capture.get("available", False),
        offline_recovery_requested=check_recovery_tools,
        wireshark_inspection_requested=check_tshark,
    )
    cross = crossover_analysis(records["walk_window"], records["telemetry"], capture)
    report = {
        "type": "walk_survey_analysis",
        "bundle": repo_display(bundle),
        "exported_at": manifest.get("exported_at"),
        "control_port": manifest.get("control_port"),
        "overlap_threshold": overlap_threshold,
        "session": header,
        "capture_material": capture,
        "tool_dependencies": deps,
        "crossover": cross,
        "site_ground_truth": site_ground_truth(records["walk"], annotations or [], cross),
        "discovery": discovery_curve(records["telemetry"]),
        "rf_context": segment_rf_context(records["walk"], records["telemetry"], overlap_threshold),
        "reliability": reliability(
            records["walk"], records["outcome"], records["radio_state"]
        ),
        "marks": marks(records["walk"]),
        "record_counts": {k: len(v) for k, v in records.items()},
        "ab_note": (
            "No controlled A/B conclusion is drawn. Multi-site stationary A/B "
            "(Issue #1 stage 6) requires separate randomised AB/BA blocks with "
            "confirmed stable sites; continuous walk data is exploratory only."
        ),
    }
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", help="Walk Survey bundle directory")
    p.add_argument("--overlap-threshold", type=float, default=0.5)
    p.add_argument(
        "--annotations",
        help=(
            "Optional JSON list of post-hoc site annotations: "
            '[{"site_id":"home","stable":true,"pair_ids":["p01"]}]'
        ),
    )
    p.add_argument("--json-out", required=True)
    p.add_argument("--md-out", required=True)
    p.add_argument(
        "--check-recovery-tools",
        action="store_true",
        help="Check hashcat/aircrack-ng/hcxpcapngtool for a later offline audit; never abort",
    )
    p.add_argument(
        "--check-tshark",
        action="store_true",
        help="Check tshark for later Wireshark inspection; never abort",
    )
    args = p.parse_args(argv)

    bundle = Path(args.bundle).resolve()
    if not bundle.is_dir():
        print(f"error: bundle not found: {bundle}", file=sys.stderr)
        return 2
    annotations: list[dict[str, Any]] = []
    if args.annotations:
        ann_path = Path(args.annotations)
        loaded = json.loads(ann_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, list):
            print("error: annotations must be a JSON list", file=sys.stderr)
            return 2
        annotations = [row for row in loaded if isinstance(row, dict)]
    report = analyse(
        bundle,
        args.overlap_threshold,
        annotations,
        check_recovery_tools=args.check_recovery_tools,
        check_tshark=args.check_tshark,
    )

    json_out = ROOT / args.json_out
    md_out = ROOT / args.md_out
    json_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_out.write_text(render_md(report), encoding="utf-8")
    print(f"Wrote {repo_display(json_out)} and {repo_display(md_out)}")
    print(
        f"unique BSSIDs={report['discovery']['unique_bssids_total']} "
        f"segments={report['rf_context'].get('segment_count', 0)} "
        f"marks={len(report['marks'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
