#!/usr/bin/env python3
"""Calibrate the optional low-marginal-value stop rule from retained runs.

The firmware stop rule is *disabled by default* (``AUTO_MARGINAL_FLOOR_X100=0``).
This tool does not turn it on. It measures how discovery decays in existing
trials and simulates what would have happened under candidate floor/streak
settings, so a threshold can be chosen from evidence instead of intuition.

Important limits:

* ``belief.best_score_x100`` is the agent's reward proxy, not physical
  information in bits. The simulation tests the proxy against retained
  discovery, not against a proven information-theoretic optimum.
* A single environment and a small number of trials cannot establish that a
  stop rule preserves rare-event discovery. The report always includes the
  worst-case retained coverage and a conservative gate.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_ab_trials as ab  # noqa: E402
import fgutil  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FLOORS = (0, 20, 45, 50, 55, 60)
DEFAULT_STREAKS = (2, 4, 8)
MIN_RETAINED_COVERAGE = 0.90
MIN_MEDIAN_TIME_SAVED_PCT = 10.0


def repo_display(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def discovery_curve(outcomes: list[dict[str, Any]]) -> dict[str, Any]:
    """Return cumulative discovery and agent score ordered by firmware tick."""
    ordered = sorted(
        (o for o in outcomes if isinstance(o.get("tick"), (int, float))),
        key=lambda o: float(o["tick"]),
    )
    if not ordered:
        return {"points": [], "budget_s": 0.0, "total_novelty": 0}

    start_tick = float(ordered[0]["tick"])
    cumulative = 0
    points: list[dict[str, Any]] = []
    for outcome in ordered:
        belief = outcome.get("belief") or {}
        reported = belief.get("novelty_count")
        cumulative = int(reported) if isinstance(reported, (int, float)) else cumulative + int(
            outcome.get("novelty") or 0
        )
        points.append(
            {
                "cycle": int(outcome.get("cycle") or 0),
                "elapsed_s": (float(outcome["tick"]) - start_tick) / 1000.0,
                "novelty_cumulative": cumulative,
                "best_score_x100": int(belief.get("best_score_x100") or 0),
            }
        )

    return {
        "points": points,
        "budget_s": points[-1]["elapsed_s"],
        "total_novelty": cumulative,
    }


def coverage_at(curve: dict[str, Any], fraction: float) -> float | None:
    """Fraction of final discoveries present at ``fraction`` of the run."""
    total = int(curve.get("total_novelty") or 0)
    budget = float(curve.get("budget_s") or 0.0)
    if total <= 0 or budget <= 0:
        return None
    target_time = budget * fraction
    last = 0
    for point in curve["points"]:
        if point["elapsed_s"] <= target_time:
            last = int(point["novelty_cumulative"])
        else:
            break
    return last / total


def time_to_fraction(curve: dict[str, Any], fraction: float) -> float | None:
    total = int(curve.get("total_novelty") or 0)
    if total <= 0:
        return None
    target = total * fraction
    for point in curve["points"]:
        if int(point["novelty_cumulative"]) >= target:
            return float(point["elapsed_s"])
    return None


def simulate_stop_rule(
    curve: dict[str, Any],
    floor_x100: int,
    streak_limit: int,
) -> dict[str, Any]:
    """Apply the firmware's low-value streak rule to one existing run."""
    points = curve.get("points") or []
    total = int(curve.get("total_novelty") or 0)
    budget = float(curve.get("budget_s") or 0.0)
    result = {
        "floor_x100": int(floor_x100),
        "streak_limit": int(streak_limit),
        "stopped": False,
        "stop_cycle": None,
        "time_saved_s": 0.0,
        "time_saved_pct": 0.0,
        "retained_coverage": 1.0 if total > 0 else None,
    }
    if floor_x100 <= 0 or streak_limit <= 0 or not points or total <= 0 or budget <= 0:
        return result

    streak = 0
    for point in points:
        if int(point["best_score_x100"]) < int(floor_x100):
            streak += 1
        else:
            streak = 0
        if streak >= int(streak_limit):
            novelty_at_stop = int(point["novelty_cumulative"])
            elapsed_at_stop = float(point["elapsed_s"])
            result.update(
                {
                    "stopped": True,
                    "stop_cycle": int(point["cycle"]),
                    "time_saved_s": max(0.0, budget - elapsed_at_stop),
                    "time_saved_pct": max(0.0, (budget - elapsed_at_stop) / budget * 100.0),
                    "retained_coverage": novelty_at_stop / total,
                }
            )
            return result
    return result


def summarize_values(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"n": 0, "mean": None, "median": None, "min": None, "max": None}
    return {
        "n": len(values),
        "mean": statistics.mean(values),
        "median": statistics.median(values),
        "min": min(values),
        "max": max(values),
    }


def load_trial_curves(
    bundle: Path,
    data_root: Path | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    curves: list[dict[str, Any]] = []
    missing: list[str] = []
    for trial in manifest.get("trials", []):
        resolved = fgutil.resolve_bundle_run_dir(trial.get("run_dir"), bundle, data_root)
        if not resolved or not resolved.is_dir():
            missing.append(str(trial.get("run_dir") or trial.get("index") or "unknown"))
            continue
        curve = discovery_curve(ab.load_outcomes(resolved))
        if curve["points"]:
            curve.update(
                {
                    "arm": trial.get("arm"),
                    "index": trial.get("index"),
                    "run_dir": trial.get("run_dir"),
                }
            )
            curves.append(curve)
    return curves, missing


def evaluate_rules(
    curves: list[dict[str, Any]],
    floors: tuple[int, ...] = DEFAULT_FLOORS,
    streaks: tuple[int, ...] = DEFAULT_STREAKS,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for floor in floors:
        for streak in streaks:
            sims = [simulate_stop_rule(curve, floor, streak) for curve in curves]
            stopped = [s for s in sims if s["stopped"]]
            coverage = [float(s["retained_coverage"]) for s in stopped if s["retained_coverage"] is not None]
            saved = [float(s["time_saved_pct"]) for s in stopped]
            coverage_summary = summarize_values(coverage)
            saved_summary = summarize_values(saved)
            passes = bool(
                stopped
                and coverage_summary["min"] is not None
                and coverage_summary["min"] >= MIN_RETAINED_COVERAGE
                and saved_summary["median"] is not None
                and saved_summary["median"] >= MIN_MEDIAN_TIME_SAVED_PCT
            )
            rows.append(
                {
                    "floor_x100": int(floor),
                    "streak_limit": int(streak),
                    "trials": len(curves),
                    "trials_stopped": len(stopped),
                    "retained_coverage": coverage_summary,
                    "time_saved_pct": saved_summary,
                    "passes_conservative_gate": passes,
                }
            )
    return rows


def build_report(
    bundle: Path,
    curves: list[dict[str, Any]],
    missing: list[str],
    data_root: Path | None,
) -> dict[str, Any]:
    rules = evaluate_rules(curves)
    quarters = {
        f"{int(q * 100)}pct": summarize_values(
            [v for v in (coverage_at(c, q) for c in curves) if v is not None]
        )
        for q in (0.25, 0.50, 0.75)
    }
    t90 = summarize_values([v for v in (time_to_fraction(c, 0.90) for c in curves) if v is not None])
    scores = [int(p["best_score_x100"]) for c in curves for p in c["points"]]
    return {
        "schema_version": 1,
        "source": {
            "bundle": repo_display(bundle),
            "data_root": str(data_root) if data_root else None,
            "trials": len(curves),
            "missing_run_dirs": missing,
        },
        "decay": {
            "retained_discovery_by_time_fraction": quarters,
            "seconds_to_90pct_discovery": t90,
            "observed_best_score_x100": summarize_values([float(s) for s in scores]),
        },
        "stop_rules": rules,
        "gate": {
            "min_retained_coverage": MIN_RETAINED_COVERAGE,
            "min_median_time_saved_pct": MIN_MEDIAN_TIME_SAVED_PCT,
            "note": (
                "A candidate rule must stop in at least one trial, retain at least "
                "90% of discovered BSSIDs in every stopped trial, and save a median "
                "of at least 10% of the run. This is a screening gate, not proof "
                "about rare events."
            ),
        },
        "caveats": [
            "best_score_x100 is a reward proxy, not measured information in bits.",
            "Only retained trials are replayed; no new hardware run was performed.",
            "A stop that preserves aggregate novelty can still miss rare events in a new environment.",
            "The firmware default remains AUTO_MARGINAL_FLOOR_X100=0; this report does not enable it.",
        ],
    }


def fmt(value: float | int | None, suffix: str = "", digits: int = 3) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}{suffix}"
    return f"{value}{suffix}"


def render_markdown(report: dict[str, Any]) -> str:
    source = report["source"]
    decay = report["decay"]
    lines = [
        "# Marginal-value stop calibration",
        "",
        f"Source bundle: `{source['bundle']}`; trials replayed: **{source['trials']}**.",
        "",
        "This is an offline simulation of the existing firmware rule. "
        "It does **not** enable the rule, which remains disabled by default.",
        "",
        "## Discovery decay",
        "",
        "| Elapsed fraction | Retained discoveries (median) | min | max |",
        "|---|---:|---:|---:|",
    ]
    for label, stat in decay["retained_discovery_by_time_fraction"].items():
        lines.append(
            f"| {label} | {fmt(stat.get('median'))} | {fmt(stat.get('min'))} | {fmt(stat.get('max'))} |"
        )
    t90 = decay["seconds_to_90pct_discovery"]
    scores = decay["observed_best_score_x100"]
    lines.extend(
        [
            "",
            f"Median time to 90% of final discoveries: **{fmt(t90.get('median'), ' s')}** "
            f"(min {fmt(t90.get('min'), ' s')}, max {fmt(t90.get('max'), ' s')}).",
            "",
            f"Observed `best_score_x100`: min {fmt(scores.get('min'))}, "
            f"median {fmt(scores.get('median'))}, max {fmt(scores.get('max'))}. "
            "Candidate floors below the minimum cannot trigger a stop.",
            "",
            "## Candidate stop rules",
            "",
            "| floor x100 | streak | stopped | retained coverage min / median | time saved median | gate |",
            "|---:|---:|---:|---:|---:|---|",
        ]
    )
    for row in report["stop_rules"]:
        cov = row["retained_coverage"]
        saved = row["time_saved_pct"]
        lines.append(
            f"| {row['floor_x100']} | {row['streak_limit']} | "
            f"{row['trials_stopped']}/{row['trials']} | "
            f"{fmt(cov.get('min'))} / {fmt(cov.get('median'))} | "
            f"{fmt(saved.get('median'), '%', 1)} | "
            f"{'pass' if row['passes_conservative_gate'] else 'no'} |"
        )
    gate = report["gate"]
    passing = [r for r in report["stop_rules"] if r["passes_conservative_gate"]]
    conclusion = (
        "No candidate rule passes the conservative gate on this pilot; the default-off policy stays."
        if not passing
        else "Candidate rules passing the screening gate: "
        + ", ".join(f"floor {r['floor_x100']}/streak {r['streak_limit']}" for r in passing)
        + ". They still need a fresh multi-location run before enabling."
    )
    lines.extend(
        [
            "",
            f"Gate: retain >= {gate['min_retained_coverage']:.0%} of discoveries in every "
            f"stopped trial and save >= {gate['min_median_time_saved_pct']:.0f}% median time. "
            "It screens candidates only.",
            "",
            f"**Conclusion:** {conclusion}",
            "",
            "## Limits",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in report["caveats"])
    if source["missing_run_dirs"]:
        lines.append(f"- Missing run dirs skipped: {source['missing_run_dirs']}")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, help="ab_<timestamp>_<location> bundle")
    parser.add_argument("--data-root", type=Path, default=None)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--md-out", type=Path, default=None)
    args = parser.parse_args()

    curves, missing = load_trial_curves(args.bundle, args.data_root)
    report = build_report(args.bundle, curves, missing, args.data_root)
    json_out = args.json_out or args.bundle / "marginal_floor_calibration.json"
    md_out = args.md_out or args.bundle / "marginal_floor_calibration.md"
    json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md_out.write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {repo_display(json_out)}")
    print(f"wrote {repo_display(md_out)}")
    if not curves:
        print("no trial outcomes were available; report is a not-available result", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
