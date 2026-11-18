#!/usr/bin/env python3
"""Audit retained A/B outcomes for UART-drop attribution.

This tool uses only committed manifests and locally retained outcome records.
It reports what the records prove, and lists missing evidence explicitly instead
of guessing at burst-level causes.

Usage:
    python analysis/audit_uart_health.py <ab_bundle_dir> \
        [--json-out experiments/ab_multilocation/uart_health_audit.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import fgutil  # noqa: E402

ARMS = ("adaptive", "baseline")

EVIDENCE_GAPS = [
    "health counters are cumulative per outcome; exact burst timing is not retained",
    "no per-byte sequence numbers, CRC failures or RX-buffer occupancy in these logs",
    "SD write rate and USB host-stream state were not recorded per trial",
    "novelty after a drop cannot be recovered from the dropped telemetry bytes",
]


def repo_display(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def load_records(run_dir: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted(run_dir.rglob("modules/*.jsonl")):
        for row in fgutil.load_jsonl(path, collect_parse_errors=True):
            if isinstance(row, dict) and row.get("type") in {"action", "outcome"}:
                records.append(row)
    return records


def audit_trial(bundle: Path, trial: dict[str, Any], budget: float) -> dict[str, Any]:
    run_dir = fgutil.resolve_bundle_run_dir(trial.get("run_dir"), bundle)
    if run_dir is None:
        return {
            "index": trial.get("index"),
            "arm": trial.get("arm"),
            "action": trial.get("action"),
            "available": False,
            "reason": "run_dir not available locally",
        }

    records = load_records(run_dir)
    actions = [
        r
        for r in records
        if r.get("type") == "action" and r.get("phase") == "cycle"
    ]
    outcomes = sorted(
        (r for r in records if r.get("type") == "outcome"),
        key=lambda r: int(r.get("tick") or 0),
    )

    rows: list[dict[str, Any]] = []
    prev_rx = 0
    prev_drop = 0
    for outcome in outcomes:
        health = outcome.get("health") or {}
        rx = int(health.get("rx_bytes") or 0)
        dropped = int(health.get("uart_dropped") or 0)
        rx_delta = max(0, rx - prev_rx)
        drop_delta = max(0, dropped - prev_drop)
        prev_rx = max(prev_rx, rx)
        prev_drop = max(prev_drop, dropped)

        tick = int(outcome.get("tick") or 0)
        preceding = max(
            (a for a in actions if int(a.get("tick") or 0) <= tick),
            key=lambda a: int(a.get("tick") or 0),
            default={},
        )
        dwell_ms = int(outcome.get("dwell_ms") or 0)
        rate = round(rx_delta / (dwell_ms / 1000.0), 1) if dwell_ms else None
        rows.append(
            {
                "cycle": outcome.get("cycle"),
                "action": outcome.get("action"),
                "preceding_action": preceding.get("action"),
                "policy_reason": preceding.get("policy_reason") or outcome.get("policy_reason"),
                "execution": outcome.get("execution"),
                "observation": outcome.get("observation"),
                "dwell_ms": dwell_ms,
                "rx_bytes_delta": rx_delta,
                "rx_bytes_per_s": rate,
                "uart_dropped_delta": drop_delta,
                "parser_errors": int(health.get("parser_errors") or 0),
                "events": int(outcome.get("events") or 0),
                "novelty": int(outcome.get("novelty") or 0),
                "raw_frame_bytes": int(preceding.get("raw_frame_bytes") or 0),
                "raw_frame_truncated": bool(preceding.get("raw_frame_truncated")),
            }
        )

    first_drop = next((row for row in rows if row["uart_dropped_delta"] > 0), None)
    return {
        "index": trial.get("index"),
        "arm": trial.get("arm"),
        "action": trial.get("action"),
        "available": True,
        "run_dir": str(trial.get("run_dir")),
        "budget_seconds": budget,
        "outcome_records": len(rows),
        "uart_dropped_total": max((int((r.get("health") or {}).get("uart_dropped") or 0) for r in outcomes), default=0),
        "first_drop": first_drop,
        "rows": rows,
    }


def summarize(trials: list[dict[str, Any]]) -> dict[str, Any]:
    by_arm: dict[str, Any] = {}
    by_action: dict[str, dict[str, float]] = defaultdict(
        lambda: {"cycles": 0, "rx_bytes": 0, "uart_dropped": 0, "max_rx_bytes_per_s": 0.0}
    )
    for arm in ARMS:
        arm_trials = [t for t in trials if t.get("arm") == arm and t.get("available")]
        by_arm[arm] = {
            "trials": len(arm_trials),
            "trials_with_uart_drops": sum(1 for t in arm_trials if t["uart_dropped_total"] > 0),
            "uart_dropped_total": sum(t["uart_dropped_total"] for t in arm_trials),
            "first_drop_actions": [
                t["first_drop"]["preceding_action"]
                for t in arm_trials
                if t.get("first_drop")
            ],
        }
    for trial in trials:
        for row in trial.get("rows", []):
            action = row["preceding_action"] or row["action"] or "unknown"
            stats = by_action[action]
            stats["cycles"] += 1
            stats["rx_bytes"] += row["rx_bytes_delta"]
            stats["uart_dropped"] += row["uart_dropped_delta"]
            stats["max_rx_bytes_per_s"] = max(
                stats["max_rx_bytes_per_s"], row["rx_bytes_per_s"] or 0.0
            )
    return {"by_arm": by_arm, "by_action": dict(sorted(by_action.items()))}


def render_markdown(bundle: Path, audit: dict[str, Any]) -> str:
    lines = [
        "# UART health audit (retained A/B)",
        "",
        f"Bundle: `{repo_display(bundle)}`",
        "",
        "This audit reports only what the retained outcome records prove. Burst-level",
        "timing, sequence gaps, RX-buffer occupancy, SD rate and host-stream state are",
        "not available in these logs.",
        "",
        "## By arm",
        "",
        "| Arm | Trials | Trials with drops | Dropped bytes | First-drop action(s) |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for arm in ARMS:
        stats = audit["summary"]["by_arm"][arm]
        actions = ", ".join(stats["first_drop_actions"]) or "none"
        lines.append(
            f"| {arm} | {stats['trials']} | {stats['trials_with_uart_drops']} | "
            f"{stats['uart_dropped_total']} | {actions} |"
        )
    lines += ["", "## By action", "", "| Action | Cycles | RX bytes | Drops | Max RX bytes/s |", "| --- | ---: | ---: | ---: | ---: |"]
    for action, stats in audit["summary"]["by_action"].items():
        lines.append(
            f"| {action} | {stats['cycles']} | {stats['rx_bytes']} | "
            f"{stats['uart_dropped']} | {stats['max_rx_bytes_per_s']:.1f} |"
        )
    lines += ["", "## Per-trial first drop", "", "| Trial | Arm | First-drop cycle | Action | RX bytes/s | Drops in cycle | Novelty |", "| --- | --- | ---: | --- | ---: | ---: | ---: |"]
    for trial in audit["trials"]:
        if not trial.get("available") or not trial.get("first_drop"):
            continue
        drop = trial["first_drop"]
        lines.append(
            f"| {trial['index']} | {trial['arm']} | {drop['cycle']} | "
            f"{drop['preceding_action']} | {drop['rx_bytes_per_s'] or 0:.1f} | "
            f"{drop['uart_dropped_delta']} | {drop['novelty']} |"
        )
    lines += ["", "## Evidence gaps", ""]
    lines += [f"- {gap}" for gap in EVIDENCE_GAPS]
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("bundle", type=Path, help="ab_* bundle dir")
    parser.add_argument("--json-out", type=Path, help="write audit JSON")
    args = parser.parse_args()

    bundle = args.bundle
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    budget = float(manifest.get("budget_seconds") or 0.0)
    trials = [audit_trial(bundle, trial, budget) for trial in manifest.get("trials", [])]
    audit = {
        "bundle": repo_display(bundle),
        "summary": summarize(trials),
        "trials": trials,
        "evidence_gaps": EVIDENCE_GAPS,
    }

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(audit, indent=2), encoding="utf-8")
        report_path = args.json_out.with_suffix(".md")
        report_path.write_text(render_markdown(bundle, audit), encoding="utf-8")
        print(f"wrote {args.json_out}")
        print(f"wrote {report_path}")
    else:
        print(render_markdown(bundle, audit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
