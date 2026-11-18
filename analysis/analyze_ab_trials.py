#!/usr/bin/env python3
"""Aggregate randomised multi-location A/B manifests into a comparison report.

Reads one or more ``ab_<ts>_<location>`` bundles produced by
``tools/run_ab_trials.py`` and writes ``ab_summary.json`` + ``ab_report.md``
inside each bundle (and, when several bundles are given, an overall report).

Metrics per trial come straight from the device's ``{"type":"outcome"}``
records: cycles, telemetry events, new BSSIDs (``novelty``), and the Phase-1
``health`` object. The primary discovery metric is **new BSSIDs per minute** at
a fixed wall-clock budget.

Honest reporting rule
---------------------
A win is claimed only when the bootstrap 95% confidence interval of
(adaptive - baseline) excludes zero, the trials cover at least three locations,
and the arms do not differ in UART reliability. A positive CI from an arm that
dropped bytes while the other did not is reported as reliability-confounded,
not as a pure discovery-policy win.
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fgutil  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ARMS = ("adaptive", "baseline")


def repo_display(path: Path) -> str:
    """Prefer a repo-relative path so committed summaries are relocatable."""
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def load_outcomes(run_dir: Path) -> list[dict[str, Any]]:
    outcomes: list[dict[str, Any]] = []
    for path in sorted(run_dir.rglob("modules/*.jsonl")):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except Exception:
                continue
            if record.get("type") == "outcome":
                outcomes.append(record)
    return outcomes


def trial_metrics(run_dir: Path, budget_seconds: float) -> dict[str, Any]:
    outcomes = load_outcomes(run_dir)
    cycles = max((int(o.get("cycle") or 0) for o in outcomes), default=0)
    events = sum(int(o.get("events") or 0) for o in outcomes)
    new_bssids = sum(int(o.get("novelty") or 0) for o in outcomes)

    health = [o.get("health") or {} for o in outcomes]
    rx_bytes = max((int(h.get("rx_bytes") or 0) for h in health), default=0)
    uart_dropped = max((int(h.get("uart_dropped") or 0) for h in health), default=0)
    parser_errors = max((int(h.get("parser_errors") or 0) for h in health), default=0)

    executions: dict[str, int] = {}
    observations: dict[str, int] = {}
    for o in outcomes:
        e = str(o.get("execution") or "")
        v = str(o.get("observation") or "")
        executions[e] = executions.get(e, 0) + 1
        observations[v] = observations.get(v, 0) + 1

    minutes = budget_seconds / 60.0 if budget_seconds > 0 else 0.0
    rate = new_bssids / minutes if minutes > 0 else 0.0

    return {
        "outcome_records": len(outcomes),
        "cycles": cycles,
        "events": events,
        "new_bssids": new_bssids,
        "rate_per_min": rate,
        "rx_bytes": rx_bytes,
        "uart_dropped": uart_dropped,
        "parser_errors": parser_errors,
        "executions": executions,
        "observations": observations,
    }


def summarize(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "mean": statistics.mean(values),
        "median": statistics.median(values),
        "sd": statistics.stdev(values) if len(values) > 1 else 0.0,
        "min": min(values),
        "max": max(values),
    }


def reliability_summary(trials: list[dict[str, Any]]) -> dict[str, Any]:
    """Describe whether the arms shared the same transport reliability.

    UART drops are the dominant observed fault in the first pilot. When one arm
    drops bytes and the other does not, the discovery-rate difference mixes
    policy quality with RX-overflow avoidance and must not be read as a pure
    algorithm win.
    """
    per_arm: dict[str, Any] = {}
    for arm in ARMS:
        arm_trials = [
            t for t in trials if t.get("arm") == arm and "rate_per_min" in t
        ]
        dropped = [t for t in arm_trials if int(t.get("uart_dropped") or 0) > 0]
        per_arm[arm] = {
            "trials": len(arm_trials),
            "trials_with_uart_drops": len(dropped),
            "uart_dropped_total": sum(int(t.get("uart_dropped") or 0) for t in arm_trials),
        }
    confounded = any(
        per_arm[a]["trials_with_uart_drops"] > 0
        and per_arm[b]["trials_with_uart_drops"] == 0
        for a, b in (("adaptive", "baseline"), ("baseline", "adaptive"))
    )
    per_arm["confounded"] = confounded
    return per_arm


def reliability_strata(trials: list[dict[str, Any]]) -> dict[str, Any]:
    """Split trials by UART drops so policy-only and fault-affected views coexist."""
    strata: dict[str, Any] = {}
    for label, wants_drops in (("drop_free", False), ("with_drops", True)):
        subset = [
            t
            for t in trials
            if "rate_per_min" in t
            and (int(t.get("uart_dropped") or 0) > 0) == wants_drops
        ]
        rates = {
            arm: [float(t["rate_per_min"]) for t in subset if t.get("arm") == arm]
            for arm in ARMS
        }
        strata[label] = {
            arm: {"trials": len(values), "rate_per_min": summarize(values)}
            for arm, values in rates.items()
        }
        strata[label]["comparison"] = bootstrap_diff(rates["adaptive"], rates["baseline"])
    return strata


def paired_differences(trials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pair the k-th adaptive trial with the k-th baseline trial within a bundle."""
    counts = {"adaptive": 0, "baseline": 0}
    for trial in trials:
        arm = trial.get("arm")
        if not trial.get("pair_id") and arm in counts:
            counts[arm] += 1
            trial["pair_id"] = counts[arm]

    pairs: dict[int, dict[str, float]] = defaultdict(dict)
    for trial in trials:
        if trial.get("arm") not in ARMS or "rate_per_min" not in trial:
            continue
        pairs[int(trial.get("pair_id") or 0)][trial["arm"]] = float(trial["rate_per_min"])
    return [
        {
            "pair_id": pair_id,
            "adaptive": values["adaptive"],
            "baseline": values["baseline"],
            "diff": values["adaptive"] - values["baseline"],
        }
        for pair_id, values in sorted(pairs.items())
        if "adaptive" in values and "baseline" in values
    ]


def paired_bootstrap(
    by_location: dict[str, list[float]],
    iters: int = 5000,
    seed: int = 0,
) -> dict[str, Any]:
    """Cluster bootstrap: resample locations, then pairs within each location."""
    locations = sorted(loc for loc, diffs in by_location.items() if diffs)
    if not locations:
        return {
            "n_locations": 0,
            "n_pairs": 0,
            "mean_diff": None,
            "ci_low": None,
            "ci_high": None,
            "iters": iters,
        }
    all_diffs = [d for loc in locations for d in by_location[loc]]
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(iters):
        sampled: list[float] = []
        for location in (rng.choice(locations) for _ in locations):
            diffs = by_location[location]
            sampled.extend(rng.choice(diffs) for _ in diffs)
        means.append(statistics.mean(sampled))
    means.sort()
    lo = means[max(0, int(0.025 * len(means)))]
    hi = means[min(len(means) - 1, int(0.975 * len(means)))]
    return {
        "n_locations": len(locations),
        "n_pairs": len(all_diffs),
        "mean_diff": statistics.mean(all_diffs),
        "ci_low": lo,
        "ci_high": hi,
        "iters": iters,
    }


def bootstrap_diff(a: list[float], b: list[float], iters: int = 5000, seed: int = 0) -> dict[str, Any]:
    """Bootstrap 95% CI for mean(a) - mean(b)."""
    if not a or not b:
        return {"n_a": len(a), "n_b": len(b), "mean_diff": None, "ci_low": None, "ci_high": None}
    rng = random.Random(seed)
    diffs: list[float] = []
    for _ in range(iters):
        sample_a = [rng.choice(a) for _ in a]
        sample_b = [rng.choice(b) for _ in b]
        diffs.append(statistics.mean(sample_a) - statistics.mean(sample_b))
    diffs.sort()
    lo = diffs[max(0, int(0.025 * len(diffs)))]
    hi = diffs[min(len(diffs) - 1, int(0.975 * len(diffs)))]
    return {
        "n_a": len(a),
        "n_b": len(b),
        "mean_diff": statistics.mean(a) - statistics.mean(b),
        "ci_low": lo,
        "ci_high": hi,
        "iters": iters,
    }


MIN_TRIALS_PER_ARM = 3
MIN_LOCATIONS_FOR_WIN = 3


def verdict(
    ci: dict[str, Any],
    location_count: int = 1,
    reliability: dict[str, Any] | None = None,
) -> str:
    confounded = bool(reliability and reliability.get("confounded"))
    n_a, n_b = int(ci.get("n_a") or 0), int(ci.get("n_b") or 0)
    if n_a < MIN_TRIALS_PER_ARM or n_b < MIN_TRIALS_PER_ARM:
        result = f"insufficient data (need >= {MIN_TRIALS_PER_ARM} trials per arm)"
    else:
        lo, hi = ci.get("ci_low"), ci.get("ci_high")
        if lo is None or hi is None:
            result = "insufficient data"
        elif lo > 0:
            direction = "adaptive leads, CI > 0"
            result = (
                f"pilot signal only ({direction}; "
                f"{location_count}/{MIN_LOCATIONS_FOR_WIN} locations) — not a discovery win"
                if location_count < MIN_LOCATIONS_FOR_WIN
                else "adaptive wins (CI > 0)"
            )
        elif hi < 0:
            direction = "baseline leads, CI < 0"
            result = (
                f"pilot signal only ({direction}; "
                f"{location_count}/{MIN_LOCATIONS_FOR_WIN} locations) — not a discovery win"
                if location_count < MIN_LOCATIONS_FOR_WIN
                else "baseline wins (CI < 0)"
            )
        else:
            result = "inconclusive — not yet a win"

    if confounded:
        if "wins (" in result:
            return result + " — not claimed: UART reliability confounded"
        return result + " (UART reliability confounded)"
    return result


def analyze_bundle(
    bundle: Path,
    seed: int,
    data_root: Path | None = None,
) -> dict[str, Any]:
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    budget = float(manifest.get("budget_seconds") or 0.0)
    location = str(manifest.get("location") or bundle.name)

    trials: list[dict[str, Any]] = []
    for trial in manifest.get("trials", []):
        arm = str(trial.get("arm") or "")
        raw_run_dir = trial.get("run_dir")
        resolved = fgutil.resolve_bundle_run_dir(raw_run_dir, bundle, data_root)
        record: dict[str, Any] = {
            "index": trial.get("index"),
            "arm": arm,
            "action": trial.get("action"),
            "run_dir": raw_run_dir,
            "ok": resolved is not None,
        }
        if resolved is not None:
            record.update(trial_metrics(resolved, budget))
        else:
            record["error"] = trial.get("error")
            record["missing_run_dir"] = raw_run_dir
        trials.append(record)

    by_arm: dict[str, dict[str, Any]] = {}
    for arm in ARMS:
        arm_trials = [t for t in trials if t["arm"] == arm and t.get("ok") and "rate_per_min" in t]
        rates = [float(t["rate_per_min"]) for t in arm_trials]
        new_bssids = [float(t["new_bssids"]) for t in arm_trials]
        events = [float(t["events"]) for t in arm_trials]
        cycles = [float(t["cycles"]) for t in arm_trials]
        by_arm[arm] = {
            "trials": len(arm_trials),
            "rate_per_min": summarize(rates),
            "new_bssids": summarize(new_bssids),
            "events": summarize(events),
            "cycles": summarize(cycles),
            "uart_dropped_total": sum(int(t.get("uart_dropped") or 0) for t in arm_trials),
            "parser_errors_total": sum(int(t.get("parser_errors") or 0) for t in arm_trials),
            "rx_bytes_total": sum(int(t.get("rx_bytes") or 0) for t in arm_trials),
        }

    adaptive_rates = [float(t["rate_per_min"]) for t in trials if t["arm"] == "adaptive" and t.get("ok") and "rate_per_min" in t]
    baseline_rates = [float(t["rate_per_min"]) for t in trials if t["arm"] == "baseline" and t.get("ok") and "rate_per_min" in t]
    ci = bootstrap_diff(adaptive_rates, baseline_rates, seed=seed)
    reliability = reliability_summary(trials)
    pairs = paired_differences(trials)
    paired_ci = paired_bootstrap({location: [p["diff"] for p in pairs]}, seed=seed)

    return {
        "bundle": repo_display(bundle),
        "location": location,
        "budget_seconds": budget,
        "comparison_scope": str(manifest.get("comparison_scope") or "not declared"),
        "source": manifest.get("source"),
        "trials": trials,
        "by_arm": by_arm,
        "comparison": ci,
        "paired": {"pairs": pairs, "bootstrap": paired_ci},
        "reliability": reliability,
        "reliability_strata": reliability_strata(trials),
        "verdict": verdict(ci, 1, reliability),  # one bundle = one location
    }


def write_report(bundle: Path, results: list[dict[str, Any]], overall: dict[str, Any] | None) -> None:
    lines: list[str] = []
    lines.append("# A/B multi-location report")
    lines.append("")
    lines.append(f"Bundles analysed: {len(results)}")
    scopes = sorted({str(r.get("comparison_scope") or "not declared") for r in results})
    if scopes:
        lines.append(f"Comparison scope: {'; '.join(scopes)}")
    lines.append("")
    lines.append("Discovery metric: **new BSSIDs per minute** at a fixed wall-clock budget.")
    lines.append("A win is claimed only when the pooled 95% CI of (adaptive − baseline) excludes zero")
    lines.append(
        f"**and** the trials cover at least {MIN_LOCATIONS_FOR_WIN} distinct locations with "
        "comparable UART reliability."
    )
    lines.append("")

    for result in results:
        lines.append(f"## {result['location']}")
        lines.append("")
        lines.append(f"Budget per trial: {result['budget_seconds']:.0f}s")
        lines.append("")
        lines.append("| Arm | Trials | New BSSIDs/min (mean ± sd) | New BSSIDs | Cycles | Events |")
        lines.append("| --- | ---: | --- | ---: | ---: | ---: |")
        for arm in ARMS:
            stats = result["by_arm"][arm]
            rate = stats["rate_per_min"]
            if rate.get("n"):
                rate_text = f"{rate['mean']:.2f} ± {rate['sd']:.2f}"
            else:
                rate_text = "—"
            nb = stats["new_bssids"]
            ev = stats["events"]
            cy = stats["cycles"]
            lines.append(
                f"| {arm} | {stats['trials']} | {rate_text} | "
                f"{nb.get('mean', 0):.1f} | {cy.get('mean', 0):.1f} | {ev.get('mean', 0):.1f} |"
            )
        comp = result["comparison"]
        if comp.get("mean_diff") is not None:
            lines.append("")
            lines.append(
                f"Difference (adaptive − baseline): **{comp['mean_diff']:+.2f} BSSID/min**, "
                f"95% CI [{comp['ci_low']:+.2f}, {comp['ci_high']:+.2f}] → **{result['verdict']}**"
            )
        lines.append("")

    if overall is not None:
        lines.append("## Overall (all locations pooled)")
        lines.append("")
        comp = overall["comparison"]
        lines.append(
            f"- adaptive: {overall['by_arm']['adaptive']['trials']} trials, "
            f"{overall['by_arm']['adaptive']['rate_per_min'].get('mean', 0):.2f} BSSID/min mean"
        )
        lines.append(
            f"- baseline: {overall['by_arm']['baseline']['trials']} trials, "
            f"{overall['by_arm']['baseline']['rate_per_min'].get('mean', 0):.2f} BSSID/min mean"
        )
        if comp.get("mean_diff") is not None:
            lines.append(
                f"- difference **{comp['mean_diff']:+.2f} BSSID/min**, "
                f"95% CI [{comp['ci_low']:+.2f}, {comp['ci_high']:+.2f}]"
            )
        paired = overall.get("paired", {})
        if paired.get("n_pairs"):
            lines.append(
                f"- paired within-location difference: {paired['n_pairs']} pair(s) across "
                f"{paired['n_locations']} location(s), {paired['mean_diff']:+.2f} BSSID/min, "
                f"cluster 95% CI [{paired['ci_low']:+.2f}, {paired['ci_high']:+.2f}]"
            )
        lines.append(f"- **verdict: {overall['verdict']}**")
        lines.append("")
        lines.append("## System health")
        lines.append("")
        for arm in ARMS:
            stats = overall["by_arm"][arm]
            lines.append(
                f"- {arm}: UART dropped {stats['uart_dropped_total']}, "
                f"parser errors {stats['parser_errors_total']}, "
                f"rx bytes {stats['rx_bytes_total']}"
            )
        lines.append("")
        reliability = overall.get("reliability")
        if reliability and reliability.get("confounded"):
            lines.append("## Reliability confound")
            lines.append("")
            for arm in ARMS:
                stats = reliability[arm]
                lines.append(
                    f"- {arm}: {stats['trials_with_uart_drops']}/{stats['trials']} trials had UART "
                    f"drops ({stats['uart_dropped_total']} bytes dropped in total)"
                )
            lines.append("")
            lines.append(
                "The arms did not share the same transport reliability. The observed rate difference "
                "therefore mixes policy quality with RX-overflow avoidance; it is **not** a pure "
                "measure of algorithm benefit. Re-run with matched drop-free transport before "
                "claiming a discovery win."
            )
            lines.append("")

        strata = overall.get("reliability_strata", {}).get("drop_free", {})
        if strata:
            lines.append("## Policy-only view (drop-free trials)")
            lines.append("")
            for arm in ARMS:
                arm_stats = strata[arm]
                mean = arm_stats["rate_per_min"].get("mean")
                lines.append(
                    f"- {arm}: {arm_stats['trials']} drop-free trial(s)"
                    + (f", {mean:.2f} BSSID/min mean" if mean is not None else "")
                )
            clean_ci = strata.get("comparison", {})
            if clean_ci.get("mean_diff") is None:
                lines.append("- comparison: insufficient drop-free trials in one or both arms")
            else:
                lines.append(
                    f"- difference **{clean_ci['mean_diff']:+.2f} BSSID/min**, "
                    f"95% CI [{clean_ci['ci_low']:+.2f}, {clean_ci['ci_high']:+.2f}]"
                )
            lines.append("")

    lines.append("## Honest conclusion")
    lines.append("")
    if overall is not None:
        lines.append(f"**{overall['verdict']}**")
    else:
        lines.append("**Insufficient bundles for an overall verdict.**")
    lines.append("")
    lines.append(
        f"This report does not claim a discovery win unless the pooled 95% CI excludes zero, "
        f"at least {MIN_LOCATIONS_FOR_WIN} locations contributed randomised trials, and the arms "
        "were UART-reliability-matched. A single location is a pilot, not proof."
    )
    lines.append("")

    (bundle / "ab_report.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="+", type=Path, help="ab_* bundle dirs (or a parent containing them)")
    parser.add_argument("--seed", type=int, default=0, help="bootstrap RNG seed")
    parser.add_argument(
        "--data-root",
        type=Path,
        help="relocated capture root for manifests whose run_dir is no longer at its recorded path",
    )
    args = parser.parse_args()

    bundles: list[Path] = []
    for path in args.paths:
        if (path / "manifest.json").exists():
            bundles.append(path)
        else:
            bundles.extend(sorted(p for p in path.glob("ab_*") if (p / "manifest.json").exists()))
    if not bundles:
        raise SystemExit("No ab_* bundle with manifest.json found")

    results = [
        analyze_bundle(bundle, args.seed, args.data_root) for bundle in bundles
    ]

    # Pool every trial across bundles for the overall comparison.
    pooled_adaptive: list[float] = []
    pooled_baseline: list[float] = []
    overall_by_arm: dict[str, dict[str, Any]] = {}
    for result in results:
        for trial in result["trials"]:
            if not trial.get("ok") or "rate_per_min" not in trial:
                continue
            (pooled_adaptive if trial["arm"] == "adaptive" else pooled_baseline).append(
                float(trial["rate_per_min"])
            )
    for arm, rates in (("adaptive", pooled_adaptive), ("baseline", pooled_baseline)):
        arm_trials = [t for r in results for t in r["trials"] if t["arm"] == arm and t.get("ok") and "rate_per_min" in t]
        overall_by_arm[arm] = {
            "trials": len(rates),
            "rate_per_min": summarize(rates),
            "uart_dropped_total": sum(int(t.get("uart_dropped") or 0) for t in arm_trials),
            "parser_errors_total": sum(int(t.get("parser_errors") or 0) for t in arm_trials),
            "rx_bytes_total": sum(int(t.get("rx_bytes") or 0) for t in arm_trials),
        }
    pooled_trials = [t for r in results for t in r["trials"]]
    overall_reliability = reliability_summary(pooled_trials)
    overall_ci = bootstrap_diff(pooled_adaptive, pooled_baseline, seed=args.seed)
    paired_by_location = {
        str(r["location"]): [p["diff"] for p in r["paired"]["pairs"]] for r in results
    }
    overall_paired = paired_bootstrap(paired_by_location, seed=args.seed)
    locations = {str(r["location"]) for r in results}
    overall = {
        "by_arm": overall_by_arm,
        "comparison": overall_ci,
        "paired": overall_paired,
        "reliability": overall_reliability,
        "reliability_strata": reliability_strata(pooled_trials),
        "locations": sorted(locations),
        "verdict": verdict(overall_ci, len(locations), overall_reliability),
    }

    summary = {
        "bundles": [r["bundle"] for r in results],
        "comparison_scopes": sorted(
            {str(r.get("comparison_scope") or "not declared") for r in results}
        ),
        "per_bundle": results,
        "overall": overall,
    }
    out_dir = bundles[0].parent
    (out_dir / "ab_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    write_report(bundles[0], results, overall)

    print(f"Overall verdict: {overall['verdict']}")
    if overall_ci.get("mean_diff") is not None:
        print(
            f"  adaptive − baseline = {overall_ci['mean_diff']:+.2f} BSSID/min "
            f"[{overall_ci['ci_low']:+.2f}, {overall_ci['ci_high']:+.2f}] 95% CI"
        )
    print(f"  summary: {out_dir / 'ab_summary.json'}")
    print(f"  report : {bundles[0] / 'ab_report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
