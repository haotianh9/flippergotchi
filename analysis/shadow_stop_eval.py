#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Shadow evaluation of the marginal-value stop rule on Walk Survey logs (P3).

This tool never changes firmware behaviour. It replays candidate `(floor, streak)`
settings over per-window walk records and compares an early stop with the
fixed-budget reference. The preregistered gate from the 2026-11-20 calibration
is unchanged: every early-stopped session must retain >=90% of discoveries and
save >=10% of observation time, with no skipped environment change.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def evaluate_session(
    windows: list[dict[str, Any]], floor: int, streak_limit: int
) -> dict[str, Any]:
    """Return shadow stop outcome for one session. Pure and deterministic."""
    if not windows:
        return {"stopped": False, "reason": "no windows"}
    ordered = sorted(windows, key=lambda r: int(r.get("tick") or 0))
    full_discoveries = sum(int(r.get("new_in_session") or 0) for r in ordered)
    total_ms = sum(int(r.get("actual_dwell_ms") or 0) for r in ordered)
    streak = 0
    stop_index: int | None = None
    for idx, row in enumerate(ordered):
        value = int(row.get("decision_value_x100") or 0)
        if value < floor:
            streak += 1
        else:
            streak = 0
        if streak >= streak_limit and idx < len(ordered) - 1:
            stop_index = idx + 1
            break
    if stop_index is None:
        return {
            "stopped": False,
            "full_discoveries": full_discoveries,
            "full_ms": total_ms,
            "informative": full_discoveries > 0,
        }
    kept = ordered[:stop_index]
    tail = ordered[stop_index:]
    kept_discoveries = sum(int(r.get("new_in_session") or 0) for r in kept)
    kept_ms = sum(int(r.get("actual_dwell_ms") or 0) for r in kept)
    retention = kept_discoveries / full_discoveries if full_discoveries else 1.0
    saved = (total_ms - kept_ms) / total_ms if total_ms else 0.0
    skipped_env_change = sum(
        1
        for r in tail
        if str(r.get("observation") or "") == "environment_change" or r.get("segment_evidence")
    )
    return {
        "stopped": True,
        "kept_windows": len(kept),
        "full_windows": len(ordered),
        "discoveries_kept": kept_discoveries,
        "full_discoveries": full_discoveries,
        "retention": round(retention, 4),
        "saved_time_fraction": round(saved, 4),
        "skipped_env_change_windows": skipped_env_change,
        # An all-zero session makes retention 1.0 by definition. That is the
        # old zero-counter bug, not evidence that an early stop is safe.
        "informative": full_discoveries > 0,
        "gate_passed": (
            full_discoveries > 0
            and retention >= 0.90
            and saved >= 0.10
            and skipped_env_change == 0
        ),
    }


def sweep(sessions: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    rows = []
    for floor in (30, 45, 50, 60, 70):
        for streak in (2, 4, 6):
            outcomes = [evaluate_session(s, floor, streak) for s in sessions]
            stopped = [o for o in outcomes if o["stopped"]]
            passed = all(o["gate_passed"] for o in stopped)
            rows.append(
                {
                    "floor_x100": floor,
                    "streak": streak,
                    "stopped_sessions": len(stopped),
                    "min_retention": min((o["retention"] for o in stopped), default=None),
                    "median_time_saved": sorted(
                        (o["saved_time_fraction"] for o in stopped)
                    )[len(stopped) // 2] if stopped else 0.0,
                    "gate_passed": (
                        passed
                        and bool(stopped)
                        and all(o.get("informative", False) for o in stopped)
                    ),
                }
            )
    return rows


def load_walk_windows(bundle: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted((bundle / "flippergotchi" / "modules").glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict) and row.get("type") == "walk_window":
                rows.append(row)
    return rows


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", help="Walk Survey export bundle")
    p.add_argument("--json-out", required=True)
    p.add_argument("--md-out", required=True)
    args = p.parse_args(argv)
    bundle = Path(args.bundle).resolve()
    rows = sweep([load_walk_windows(bundle)])
    report = {
        "type": "shadow_stop_evaluation",
        "bundle": str(bundle),
        "gate": "all early stops keep >=90% discoveries, save >=10% time, skip no environment change",
        "candidates": rows,
        "recommendation": (
            "keep firmware floor OFF"
            if not any(r["gate_passed"] for r in rows)
            else "candidate passed shadow gate; still requires independent confirmation"
        ),
        "evidence_note": (
            "Sessions with zero recorded discoveries cannot pass: retention would "
            "be 1.0 by definition. Re-run after the per-window counter fix."
        ),
    }
    json_out = ROOT / args.json_out
    md_out = ROOT / args.md_out
    json_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Shadow stop-rule evaluation",
        "",
        f"Bundle: `{report['bundle']}`",
        "",
        f"Gate: {report['gate']}",
        "",
        "| floor×100 | streak | early stops | min retention | median saved | pass |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['floor_x100']} | {r['streak']} | {r['stopped_sessions']} | "
            f"{r['min_retention']} | {r['median_time_saved']} | {r['gate_passed']} |"
        )
    lines += [
        "",
        report["evidence_note"],
        "",
        f"Recommendation: **{report['recommendation']}**",
        "",
    ]
    md_out.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {json_out} and {md_out}: {report['recommendation']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
