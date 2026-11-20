#!/usr/bin/env python3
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
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import fgutil  # noqa: E402


def repo_display(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def load_records(bundle: Path) -> dict[str, list[dict[str, Any]]]:
    """Load walk events, outcomes, telemetry and windows from a bundle."""
    root = bundle / "flippergotchi"
    result: dict[str, list[dict[str, Any]]] = {
        "walk": [],
        "outcome": [],
        "telemetry": [],
        "window": [],
    }
    for path in sorted((root / "modules").glob("*.jsonl")):
        for row in fgutil.load_jsonl(path, collect_parse_errors=True):
            if not isinstance(row, dict):
                continue
            if row.get("phase") == "walk" and row.get("walk_event"):
                result["walk"].append(row)
            elif row.get("type") == "outcome":
                result["outcome"].append(row)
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


def segment_rf_context(
    walk: list[dict[str, Any]],
    telemetry: list[dict[str, Any]],
    overlap_threshold: float,
) -> dict[str, Any]:
    """Segment RF contexts using reference-scan BSSID fingerprints.

    Each reference scan's fingerprint is the set of BSSIDs observed between it
    and the previous reference scan. Consecutive fingerprints with Jaccard
    overlap below `overlap_threshold` start a new segment. This detects *RF
    environment change*, which is not the same as proving a physical move.
    """
    refs = [r for r in walk if r.get("walk_event") == "reference"]
    if not refs:
        return {
            "segments": [],
            "method": "reference-scan BSSID fingerprint Jaccard overlap",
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
            if lo < _as_int(row.get("tick")) <= hi and row.get("bssid")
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
        "method": "reference-scan BSSID fingerprint Jaccard overlap",
        "note": (
            "RF context change is not proof of a distinct physical location. "
            "Channel changes, occlusion and AP load can also alter fingerprints; "
            "confirm sites with MARK or an independent time/location label."
        ),
    }


def reliability(
    walk: list[dict[str, Any]], outcome: list[dict[str, Any]]
) -> dict[str, Any]:
    health = [r for r in walk if r.get("walk_event") in {"start", "health", "stop", "reference"}]
    dropped = [_as_int(r.get("uart_dropped")) for r in health]
    peaks = [_as_int(r.get("rx_queue_peak")) for r in health]
    battery = [_as_int(r.get("battery_pct")) for r in health if _as_int(r.get("battery_pct")) > 0]
    sd_free = [_as_int(r.get("sd_free_bytes")) for r in health if _as_int(r.get("sd_free_bytes")) > 0]
    parser = [_as_int(r.get("parser_errors")) for r in health]

    final_drop = max(dropped, default=0)
    final_peak = max(peaks, default=0)
    return {
        "health_records": len(health),
        "outcome_records": len(outcome),
        "uart_dropped_max_cumulative": final_drop,
        "rx_queue_peak_max": final_peak,
        "parser_errors_max": max(parser, default=0),
        "battery_pct_min": min(battery) if battery else None,
        "battery_pct_max": max(battery) if battery else None,
        "sd_free_bytes_min": min(sd_free) if sd_free else None,
        "queue_cap_bytes": 2048,
        "queue_cap_hit": final_peak >= 2048,
        "note": (
            "Counters are cumulative per record. A rising uart_dropped and a "
            "2048-byte queue peak indicate RX saturation, which confounds any "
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


def render_md(report: dict[str, Any]) -> str:
    disc = report["discovery"]
    seg = report["rf_context"]
    rel = report["reliability"]
    lines = [
        "# Walk Survey analysis",
        "",
        f"Bundle: `{report['bundle']}` · exported {report['exported_at']} · device {report['control_port']}",
        "",
        "**Exploratory only.** A Walk Survey is continuous movement with a single strategy "
        "stream; it is not a controlled A/B. Any baseline/adaptive comparison here is "
        "confounded by time and environment and must not be reported as a discovery win.",
        "",
        "## Discovery",
        "",
        f"- Unique BSSIDs observed: **{disc['unique_bssids_total']}**",
        f"- Discovery curve points: {len(disc['points'])}",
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
        f"- UART dropped (cumulative max): {rel['uart_dropped_max_cumulative']}",
        f"- RX queue peak: {rel['rx_queue_peak_max']} / {rel['queue_cap_bytes']} "
        f"({'cap hit' if rel['queue_cap_hit'] else 'below cap'})",
        f"- Parser errors (max): {rel['parser_errors_max']}",
        f"- Battery: {rel['battery_pct_min']}–{rel['battery_pct_max']} %",
        f"- SD free (min): {rel['sd_free_bytes_min']} bytes",
        "",
        rel["note"],
        "",
    ]
    return "\n".join(lines)


def analyse(bundle: Path, overlap_threshold: float = 0.5) -> dict[str, Any]:
    records = load_records(bundle)
    manifest_path = bundle / "run_info.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    report = {
        "type": "walk_survey_analysis",
        "bundle": repo_display(bundle),
        "exported_at": manifest.get("exported_at"),
        "control_port": manifest.get("control_port"),
        "overlap_threshold": overlap_threshold,
        "discovery": discovery_curve(records["telemetry"]),
        "rf_context": segment_rf_context(records["walk"], records["telemetry"], overlap_threshold),
        "reliability": reliability(records["walk"], records["outcome"]),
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
    p.add_argument("--json-out", required=True)
    p.add_argument("--md-out", required=True)
    args = p.parse_args(argv)

    bundle = Path(args.bundle).resolve()
    if not bundle.is_dir():
        print(f"error: bundle not found: {bundle}", file=sys.stderr)
        return 2
    report = analyse(bundle, args.overlap_threshold)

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
