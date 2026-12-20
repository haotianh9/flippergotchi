#!/usr/bin/env python3
"""Build one honest offline review report for an operator-selected Walk bundle.

The command deliberately composes the existing tools instead of inventing a
second analysis path:

* ``tools/verify_walk_manifest.py`` checks portable manifest integrity.
* ``analysis/analyze_walk_survey.py`` derives discovery, reliability, RF
  context, MARK and crossover evidence.
* ``analysis/replay_scheduler.py`` supplies scheduler replay and the retained
  ``choice_reason`` branch tally.

Usage:
    python tools/report_walk_bundle.py <bundle_or_parent> [<bundle> ...] \
        [--out-dir DIR] [--json-out PATH] [--md-out PATH]

A bundle is a directory containing ``run_info.json`` or ``flippergotchi/``.
Passing a parent directory discovers its immediate and second-level bundles,
which makes a retained validation folder reviewable in one command.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for _folder in ("analysis", "tools"):
    _path = str(ROOT / _folder)
    if _path not in sys.path:
        sys.path.insert(0, _path)

import analyze_walk_survey as walk_analysis  # noqa: E402
import fgutil  # noqa: E402
import replay_scheduler as scheduler_replay  # noqa: E402
import verify_walk_manifest as manifest_verify  # noqa: E402

REPORT_VERSION = "walk-bundle-report-v1"
SCORE_BRANCH_REASONS = {"score-coverage", "coverage-rotation"}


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


def _is_bundle(path: Path) -> bool:
    return path.is_dir() and (
        (path / "run_info.json").is_file() or (path / "flippergotchi").is_dir()
    )


def discover_bundles(inputs: list[str]) -> list[Path]:
    """Resolve operator-selected paths to unique bundle directories."""
    found: list[Path] = []
    for raw in inputs:
        path = Path(raw).resolve()
        if not path.exists():
            raise ValueError(f"path not found: {path}")
        if _is_bundle(path):
            found.append(path)
            continue
        if not path.is_dir():
            raise ValueError(f"not a Walk bundle directory: {path}")

        children = sorted(p for p in path.iterdir() if p.is_dir())
        for child in children:
            if _is_bundle(child):
                found.append(child)
                continue
            for grandchild in sorted(p for p in child.iterdir() if p.is_dir()):
                if _is_bundle(grandchild):
                    found.append(grandchild)
        if not found:
            raise ValueError(
                f"no Walk bundle found under {path}; expected run_info.json or flippergotchi/"
            )

    unique: list[Path] = []
    seen: set[Path] = set()
    for bundle in found:
        if bundle not in seen:
            seen.add(bundle)
            unique.append(bundle)
    return unique


def manifest_status(bundle: Path) -> dict[str, Any]:
    """Classify manifest verification without treating absent checksums as corruption."""
    ok, errors = manifest_verify.verify(bundle)
    no_checksums = ["manifest has no artifact_sha256 entries"]
    if ok:
        return {"status": "verified", "errors": [], "note": "manifest checksums verified"}
    if errors == no_checksums:
        return {
            "status": "unavailable",
            "errors": errors,
            "note": (
                "run_info.json predates portable checksums; raw artifacts are "
                "covered by evidence-policy ignore rules, not verified here"
            ),
        }
    return {"status": "failed", "errors": errors, "note": "manifest verification failed"}


def _count_json_parse_errors(bundle: Path) -> int:
    count = 0
    root = bundle / "flippergotchi"
    if not root.is_dir():
        return count
    for path in sorted(root.rglob("*.jsonl")):
        rows = fgutil.load_jsonl(path, collect_parse_errors=True)
        count += sum(1 for row in rows if row.get("type") == "parse_error")
    return count


def _channel_set(rows: list[dict[str, Any]], keys: tuple[str, ...]) -> list[int]:
    channels: set[int] = set()
    for row in rows:
        for key in keys:
            channel = _as_int(row.get(key))
            if scheduler_replay.valid_channel(channel):
                channels.add(channel)
    return sorted(channels)


def review_metrics(
    bundle: Path,
    records: dict[str, list[dict[str, Any]]],
    window_rows: list[dict[str, Any]],
    analysis: dict[str, Any],
) -> dict[str, Any]:
    """Metrics an operator needs before trusting a walk for scheduler decisions."""
    all_rows = (
        records["walk"]
        + records["walk_window"]
        + records["window"]
        + records["outcome"]
        + records["radio_state"]
        + records["telemetry"]
    )
    ticks = [_as_int(row.get("tick")) for row in all_rows if _as_int(row.get("tick")) > 0]
    start_tick = _as_int(analysis.get("session", {}).get("walk_start_tick"))
    if start_tick <= 0:
        start_tick = min(ticks) if ticks else 0
    end_tick = max(ticks) if ticks else start_tick
    duration_ms = max(0, end_tick - start_tick)

    unique_bssids = _as_int(analysis.get("discovery", {}).get("unique_bssids_total"))
    walk_channels = _channel_set(records["walk_window"], ("ch", "channel"))
    window_channels = _channel_set(window_rows, ("ch", "channel"))
    telemetry_channels = _channel_set(records["telemetry"], ("ch", "channel"))

    reliability = analysis.get("reliability", {})
    parse_errors = _count_json_parse_errors(bundle)
    missing_choice_reason = sum(
        1 for row in window_rows if row.get("choice_reason") is None
    )
    missing_walk_time = sum(
        1
        for row in records["walk_window"]
        if _as_int(row.get("tick")) <= 0
        or (_as_int(row.get("actual_dwell_ms")) <= 0 and _as_int(row.get("requested_dwell_ms")) <= 0)
    )
    discovery_record_types = {"ap", "beacon", "probe", "station", "eapol", "pmkid"}
    telemetry_missing_bssid = sum(
        1
        for row in records["telemetry"]
        if row.get("record_type") in discovery_record_types
        and not str(row.get("bssid") or "")
    )
    incomplete = {
        "json_parse_errors": parse_errors,
        "window_records_missing_choice_reason": missing_choice_reason,
        "walk_windows_missing_time": missing_walk_time,
        "telemetry_rows_missing_bssid": telemetry_missing_bssid,
    }

    return {
        "start_tick": start_tick,
        "end_tick": end_tick,
        "duration_ms": duration_ms,
        "unique_bssids": unique_bssids,
        "discoveries_per_minute": (
            round(unique_bssids * 60000.0 / duration_ms, 3) if duration_ms > 0 else None
        ),
        "channel_coverage": {
            "walk_windows": walk_channels,
            "scheduler_windows": window_channels,
            "telemetry": telemetry_channels,
            "union": sorted(set(walk_channels) | set(window_channels) | set(telemetry_channels)),
        },
        "uart_dropped_max_cumulative": _as_int(
            reliability.get("uart_dropped_max_cumulative")
        ),
        "rx_queue_peak_max": _as_int(reliability.get("rx_queue_peak_max")),
        "parser_errors_max": _as_int(reliability.get("parser_errors_max")),
        "incomplete_records": incomplete,
        "incomplete_records_total": sum(incomplete.values()),
        "cleanup_observed": bool(reliability.get("radio_cleanup_logged")),
        "radio_startup_recovery_events": _as_int(
            reliability.get("radio_startup_recovery_events")
        ),
        "radio_disconnect_commands": list(reliability.get("radio_disconnect_commands", [])),
    }


def scheduler_summary(window_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare retained device branches with replay, or say why it is unavailable."""
    if not window_rows:
        return {
            "status": "unavailable",
            "reason": "no scheduler-window records found; branch usage cannot be inferred",
            "window_records": 0,
            "on_device_status": "unavailable",
            "on_device_branch_usage": {},
            "on_device_score_branch_windows": None,
            "replay_status": "unavailable",
            "replay_branch_usage": {},
            "replay_score_branch_windows": None,
        }

    replay = scheduler_replay.replay(window_rows, "new")
    device_usage = scheduler_replay.on_device_branch_usage(window_rows)
    replay_usage = replay.get("branch_use", {})
    device_score = sum(
        count
        for reason, count in device_usage.items()
        if reason in SCORE_BRANCH_REASONS
    )
    replay_score = sum(
        count
        for reason, count in replay_usage.items()
        if reason in SCORE_BRANCH_REASONS
    )
    has_device_branches = bool(device_usage)
    return {
        "status": "available",
        "reason": None,
        "window_records": len(window_rows),
        "scheduler_driven_windows": replay.get("scheduler_driven_windows", 0),
        "on_device_status": "available" if has_device_branches else "unavailable",
        "on_device_branch_usage": device_usage,
        "on_device_score_branch_windows": device_score if has_device_branches else None,
        "replay_status": "available" if replay_usage else "unavailable",
        "replay_policy": "new",
        "replay_branch_usage": replay_usage,
        "replay_score_branch_windows": replay_score if replay_usage else None,
        "replay_comparable_decisions": replay.get("comparable_decisions", 0),
        "replay_agreement_pct": replay.get("agreement_pct"),
        "note": (
            "Device counts come from retained choice_reason values; replay counts "
            "come from the Python port. No policy tuning is performed by this report."
        ),
    }


def build_bundle_report(
    bundle: Path,
    overlap_threshold: float = 0.5,
    annotations: list[dict[str, Any]] | None = None,
    check_recovery_tools: bool = False,
    check_tshark: bool = False,
) -> dict[str, Any]:
    analysis = walk_analysis.analyse(
        bundle,
        overlap_threshold,
        annotations,
        check_recovery_tools=check_recovery_tools,
        check_tshark=check_tshark,
    )
    records = walk_analysis.load_records(bundle)
    window_rows = scheduler_replay.load_windows([bundle])
    return {
        "bundle": repo_display(bundle),
        "manifest": manifest_status(bundle),
        "review": review_metrics(bundle, records, window_rows, analysis),
        "scheduler": scheduler_summary(window_rows),
        "analysis": analysis,
    }


def _fmt(value: Any) -> str:
    if value is None:
        return "unavailable"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def render_markdown(report: dict[str, Any]) -> str:
    bundles = report["bundles"]
    lines = [
        "# Walk bundle report",
        "",
        f"Report version: `{report['report_version']}` · bundles: {len(bundles)}",
        "",
        "This report is offline and exploratory. It does not tune the scheduler, "
        "claim a multi-location result, or treat missing evidence as a zero.",
        "",
    ]
    if not bundles:
        lines.append("No bundles were selected.")
        return "\n".join(lines) + "\n"

    for item in bundles:
        review = item["review"]
        scheduler = item["scheduler"]
        analysis = item["analysis"]
        manifest = item["manifest"]
        coverage = review["channel_coverage"]
        crossover = analysis.get("crossover", {})
        lines += [
            "## " + item["bundle"],
            "",
            f"- Manifest: **{manifest['status']}** — {manifest['note']}",
            f"- Duration: {_fmt(review['duration_ms'])} ms "
            f"(ticks {review['start_tick']}–{review['end_tick']})",
            f"- Discoveries: {review['unique_bssids']} unique BSSIDs · "
            f"**{_fmt(review['discoveries_per_minute'])} per minute**",
            f"- Channel coverage: walk {coverage['walk_windows']} · "
            f"scheduler {coverage['scheduler_windows']} · "
            f"telemetry {coverage['telemetry']} · union {coverage['union']}",
            f"- UART: dropped {review['uart_dropped_max_cumulative']} cumulative · "
            f"queue peak {review['rx_queue_peak_max']} · "
            f"parser errors {review['parser_errors_max']}",
            f"- Incomplete records: **{review['incomplete_records_total']}** — "
            f"{_fmt(review['incomplete_records'])}",
            f"- Radio cleanup observed: **{_fmt(review['cleanup_observed'])}** · "
            f"startup recovery {review['radio_startup_recovery_events']} · "
            f"commands {_fmt(review['radio_disconnect_commands'])}",
            "",
            "### Scheduler decisions",
            "",
            f"- Status: **{scheduler['status']}**",
        ]
        if scheduler["status"] == "unavailable":
            lines.append(f"- Reason: {scheduler['reason']}")
        else:
            lines += [
                f"- Window records: {scheduler['window_records']} "
                f"(scheduler-driven: {scheduler['scheduler_driven_windows']})",
                f"- On-device branch usage: {_fmt(scheduler['on_device_status'])} — "
                f"{_fmt(scheduler['on_device_branch_usage'])}",
                f"- Score-branch windows: on-device "
                f"{_fmt(scheduler['on_device_score_branch_windows'])} · "
                f"replay {_fmt(scheduler['replay_score_branch_windows'])}",
                f"- Replay branch usage: {_fmt(scheduler['replay_branch_usage'])}",
                f"- Replay agreement: {_fmt(scheduler['replay_agreement_pct'])}% "
                f"over {scheduler['replay_comparable_decisions']} comparable decisions",
                "",
                scheduler.get("note", ""),
            ]
        lines += [
            "",
            "### Analyzer highlights",
            "",
            f"- RF context segments: "
            f"{analysis.get('rf_context', {}).get('segment_count', 0)} · "
            f"MARK events: {len(analysis.get('marks', []))}",
            f"- First crackable material available: "
            f"{_fmt(analysis.get('capture_material', {}).get('available', False))} · "
            f"tick-aligned: "
            f"{_fmt(analysis.get('capture_material', {}).get('aligned_to_walk_ticks', False))}",
            f"- A/B decision: **{crossover.get('decision', 'insufficient-data')}** · "
            f"classification: {crossover.get('classification', 'n/a')}",
            f"- Reliability gate: {_fmt(crossover.get('reliability_gate_passed', False))} · "
            f"co-primary gate: {_fmt(crossover.get('co_primary_gate_passed'))}",
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"


def _resolve_output(value: str | None, default: Path) -> Path:
    path = Path(value) if value else default
    if not path.is_absolute():
        path = ROOT / path
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundles", nargs="+", help="Walk bundle or parent directory")
    parser.add_argument("--overlap-threshold", type=float, default=0.5)
    parser.add_argument(
        "--annotations",
        help="Optional JSON list of post-hoc stable-site annotations",
    )
    parser.add_argument("--out-dir", "--output-dir", dest="out_dir")
    parser.add_argument("--json-out")
    parser.add_argument("--md-out")
    parser.add_argument("--check-recovery-tools", action="store_true")
    parser.add_argument("--check-tshark", action="store_true")
    args = parser.parse_args(argv)

    try:
        bundles = discover_bundles(args.bundles)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    annotations: list[dict[str, Any]] = []
    if args.annotations:
        ann_path = Path(args.annotations)
        try:
            loaded = json.loads(ann_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"error: cannot read annotations: {exc}", file=sys.stderr)
            return 2
        if not isinstance(loaded, list):
            print("error: annotations must be a JSON list", file=sys.stderr)
            return 2
        annotations = [row for row in loaded if isinstance(row, dict)]

    bundle_reports = [
        build_bundle_report(
            bundle,
            args.overlap_threshold,
            annotations,
            check_recovery_tools=args.check_recovery_tools,
            check_tshark=args.check_tshark,
        )
        for bundle in bundles
    ]
    report = {
        "type": "walk_bundle_report",
        "report_version": REPORT_VERSION,
        "inputs": args.bundles,
        "bundles": bundle_reports,
    }

    default_out_dir = bundles[0].parent / "reports" if len(bundles) > 1 else bundles[0] / "reports"
    out_dir = _resolve_output(args.out_dir, default_out_dir)
    json_out = _resolve_output(args.json_out, out_dir / "walk_bundle_report.json")
    md_out = _resolve_output(args.md_out, out_dir / "walk_bundle_report.md")
    json_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_out.write_text(render_markdown(report), encoding="utf-8")

    print(f"Wrote {repo_display(json_out)} and {repo_display(md_out)}")
    for item in bundle_reports:
        review = item["review"]
        scheduler = item["scheduler"]
        print(
            f"{item['bundle']}: discoveries/min={_fmt(review['discoveries_per_minute'])} "
            f"uart_drops={review['uart_dropped_max_cumulative']} "
            f"cleanup={_fmt(review['cleanup_observed'])} "
            f"scheduler={scheduler['status']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
