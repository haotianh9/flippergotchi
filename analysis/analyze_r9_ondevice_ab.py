#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Compare live on-silicon ESP32-S3 USCHED A/B logs against R9 replay predictions.

LicenseRef-MITNC-1.0, stdlib-only.
Explicitly distinguishes ``"measured_on_silicon"`` records parsed from live
``USCHED`` UART transcripts from ``"simulated": true`` predictions produced by
``analysis/r9_hardware_replay.py``.

Usage:
    python -B analysis/analyze_r9_ondevice_ab.py --selftest
    python -B analysis/analyze_r9_ondevice_ab.py --log tmp/r9_lab_validation_2026-12-26/r9_usched_ab.log --markdown
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import r9_hardware_replay as replay  # noqa: E402

POLICY_TO_SIM: dict[str, str] = {
    "rr": "round_robin",
    "edf": "deadline_edf",
    "ucb": "adaptive_ucb",
}
PROFILE_TO_SIM: dict[str, str] = {
    "4service": "4service",
    "6service": "6service_cell",
}


def _parse_int(val: str, default: int = 0) -> int:
    try:
        return int(val, 0)
    except ValueError:
        return default


def parse_usched_lines(lines: list[str]) -> list[dict[str, Any]]:
    """Parse all ``USCHED ...`` summary lines from a UART transcript."""
    records: list[dict[str, Any]] = []
    for raw in lines:
        text = raw.strip()
        if text.startswith("< "):
            text = text[2:].lstrip()
        if not text.startswith("USCHED "):
            continue
        kv: dict[str, str] = {}
        for tok in text.split()[1:]:
            if "=" in tok:
                k, v = tok.split("=", 1)
                kv[k] = v
        if "policy" not in kv or "profile" not in kv:
            continue

        elapsed_ms = _parse_int(kv.get("elapsed_ms", "0"))
        dwell_ms = _parse_int(kv.get("dwell_ms", "0"))
        overhead_ms = _parse_int(kv.get("overhead_ms", "0"))
        if "duty_pct_x10" in kv:
            dwell_pct = _parse_int(kv["duty_pct_x10"]) / 10.0
        elif elapsed_ms > 0:
            dwell_pct = round(100.0 * dwell_ms / elapsed_ms, 1)
        else:
            dwell_pct = 0.0
        if "ov_pct_x10" in kv:
            overhead_pct = _parse_int(kv["ov_pct_x10"]) / 10.0
        elif elapsed_ms > 0:
            overhead_pct = round(100.0 * overhead_ms / elapsed_ms, 1)
        else:
            overhead_pct = 0.0

        svc_steps_raw = kv.get("svc_steps", "")
        svc_steps = [_parse_int(x) for x in svc_steps_raw.split(",") if x != ""] if svc_steps_raw else []
        leases = _parse_int(kv.get("steps", kv.get("leases", "0")))
        heap_delta = _parse_int(kv.get("heap_delta", kv.get("heap_int_delta", "0")))
        utility_x100 = _parse_int(kv.get("utility_x100", "0"))
        util_per_s = round((utility_x100 / 100.0) / max(elapsed_ms / 1000.0, 1e-6), 2) if elapsed_ms > 0 else 0.0

        records.append({
            "source": "measured_on_silicon",
            "simulated": False,
            "ok": _parse_int(kv.get("ok", "0")) == 1,
            "guard_ok": _parse_int(kv.get("guard_ok", "0")) == 1,
            "policy": kv["policy"],
            "profile": kv["profile"],
            "budget_ms": _parse_int(kv.get("budget_ms", "0")),
            "elapsed_ms": elapsed_ms,
            "leases": leases,
            "dwell_ms": dwell_ms,
            "overhead_ms": overhead_ms,
            "dwell_pct": round(dwell_pct, 2),
            "overhead_pct": round(overhead_pct, 2),
            "misses": _parse_int(kv.get("misses", "0")),
            "utility_x100": utility_x100,
            "utility_per_sec": util_per_s,
            "ramp_hits": _parse_int(kv.get("ramp_hits", "0")),
            "svc_steps": svc_steps,
            "heap_start": _parse_int(kv.get("heap_start", "0")),
            "heap_end": _parse_int(kv.get("heap_end", "0")),
            "heap_delta": heap_delta,
        })
    return records


def _agg(values: list[float]) -> dict[str, float]:
    return {
        "mean": round(statistics.mean(values), 2),
        "min": round(min(values), 2),
        "max": round(max(values), 2),
    }


def analyze_ab_records(
    records: list[dict[str, Any]],
    *,
    sim_seeds: int = 5,
) -> dict[str, Any]:
    """Aggregate live USCHED runs and compare side-by-side against R9 replay."""
    if not records:
        raise ValueError("no USCHED records found")

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for rec in records:
        key = (rec["profile"], rec["policy"])
        grouped.setdefault(key, []).append(rec)

    sim_cache: dict[tuple[str, int], dict[str, Any]] = {}
    comparisons: dict[str, Any] = {}

    for (profile, policy), runs in sorted(grouped.items()):
        budget_ms = max(r["budget_ms"] for r in runs) or 15000
        sim_profile = PROFILE_TO_SIM.get(profile)
        sim_policy = POLICY_TO_SIM.get(policy)

        sim_block: dict[str, Any] | None = None
        delta_dwell_pct: float | None = None
        delta_misses: float | None = None
        meas_dwell_mean = round(statistics.mean(r["dwell_pct"] for r in runs), 2)
        meas_misses_mean = round(statistics.mean(r["misses"] for r in runs), 2)

        if sim_profile and sim_policy:
            ckey = (sim_profile, budget_ms)
            if ckey not in sim_cache:
                sim_cache[ckey] = replay.run_replay_benchmark(
                    budget_s=budget_ms / 1000.0,
                    seeds=sim_seeds,
                    profiles=(sim_profile,),
                )["profiles"][sim_profile]
            sp = sim_cache[ckey][sim_policy]
            sim_mean_misses = round(sp["total_deadline_misses"] / sim_seeds, 2)
            sim_block = {
                "simulated": True,
                "parameter_source": "measured_s3_hardware",
                "seeds": sim_seeds,
                "budget_ms": budget_ms,
                "mean_leases": sp["mean_leases"],
                "mean_dwell_pct": round(sp["mean_active_duty_pct"], 2),
                "mean_overhead_pct": round(sp["mean_overhead_tax_pct"], 2),
                "mean_misses_per_run": sim_mean_misses,
                "mean_utility_per_sec": sp["mean_utility_per_sec"],
            }
            delta_dwell_pct = round(meas_dwell_mean - sim_block["mean_dwell_pct"], 2)
            delta_misses = round(meas_misses_mean - sim_mean_misses, 2)

        meas_block = {
            "source": "measured_on_silicon",
            "simulated": False,
            "runs": len(runs),
            "all_ok": all(r["ok"] and r["guard_ok"] for r in runs),
            "budget_ms": budget_ms,
            "leases": _agg([float(r["leases"]) for r in runs]),
            "dwell_pct": _agg([r["dwell_pct"] for r in runs]),
            "overhead_pct": _agg([r["overhead_pct"] for r in runs]),
            "misses": _agg([float(r["misses"]) for r in runs]),
            "utility_x100": _agg([float(r["utility_x100"]) for r in runs]),
            "utility_per_sec": _agg([r["utility_per_sec"] for r in runs]),
            "heap_delta_bytes": _agg([float(r["heap_delta"]) for r in runs]),
            "ramp_hits_total": sum(r["ramp_hits"] for r in runs),
        }

        comparisons.setdefault(profile, {})[policy] = {
            "measured_on_silicon": meas_block,
            "simulated_replay": sim_block,
            "delta_dwell_pct": delta_dwell_pct,
            "delta_misses": delta_misses,
        }

    return {
        "schema": "fg-r9-sim-vs-silicon-ab-v1",
        "total_runs": len(records),
        "all_runs_ok": all(r["ok"] and r["guard_ok"] for r in records),
        "total_ramp_hits": sum(r["ramp_hits"] for r in records),
        "any_heap_drift": any(r["heap_delta"] != 0 for r in records),
        "profiles": comparisons,
    }


def format_markdown(report: dict[str, Any]) -> str:
    """Render concise Markdown comparison tables separating measured vs simulated."""
    lines = [
        f"Total live runs: **{report['total_runs']}** | All OK/guard OK: **{report['all_runs_ok']}** | "
        f"Total ramp hits: **{report['total_ramp_hits']}** | Any heap drift: **{report['any_heap_drift']}**",
        "",
        "| Profile | Policy | Runs | Meas. Leases | Meas. Dwell % | Sim. Dwell % | Δ Dwell % | Meas. Ov % | Meas. Misses | Sim. Misses/run | Δ Misses | Meas. Util/s | Heap Δ (B) | Ramp Hits |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for profile, policies in sorted(report["profiles"].items()):
        for policy, entry in sorted(policies.items()):
            m = entry["measured_on_silicon"]
            s = entry["simulated_replay"] or {}
            sim_dwell = f"{s['mean_dwell_pct']:.2f}" if s else "n/a"
            sim_miss = f"{s['mean_misses_per_run']:.2f}" if s else "n/a"
            dd = f"{entry['delta_dwell_pct']:+.2f}" if entry["delta_dwell_pct"] is not None else "n/a"
            dm = f"{entry['delta_misses']:+.2f}" if entry["delta_misses"] is not None else "n/a"
            lines.append(
                f"| `{profile}` | `{policy}` | {m['runs']} | "
                f"{m['leases']['mean']:.1f} ({m['leases']['min']:.0f}–{m['leases']['max']:.0f}) | "
                f"{m['dwell_pct']['mean']:.2f} | {sim_dwell} | {dd} | "
                f"{m['overhead_pct']['mean']:.2f} | "
                f"{m['misses']['mean']:.2f} | {sim_miss} | {dm} | "
                f"{m['utility_per_sec']['mean']:.2f} | "
                f"{m['heap_delta_bytes']['mean']:.0f} | {m['ramp_hits_total']} |"
            )
    return "\n".join(lines) + "\n"


def _run_selftest() -> bool:
    sample = [
        "USCHED ok=1 policy=rr profile=4service budget_ms=15000 elapsed_ms=15120 steps=47 dwell_ms=14180 overhead_ms=940 duty_pct_x10=938 ov_pct_x10=62 misses=0 utility_x100=18200 ramp_hits=0 svc_steps=12,12,12,11,0,0 heap_start=122784 heap_end=122784 heap_delta=0 guard_ok=1",
        "USCHED ok=1 policy=edf profile=4service budget_ms=15000 elapsed_ms=15080 steps=58 dwell_ms=14110 overhead_ms=970 duty_pct_x10=936 ov_pct_x10=64 misses=0 utility_x100=18900 ramp_hits=0 svc_steps=15,18,10,15,0,0 heap_start=122784 heap_end=122784 heap_delta=0 guard_ok=1",
        "USCHED ok=1 policy=ucb profile=4service budget_ms=15000 elapsed_ms=15010 steps=210 dwell_ms=14490 overhead_ms=520 duty_pct_x10=965 ov_pct_x10=35 misses=4 utility_x100=28500 ramp_hits=0 svc_steps=90,100,10,10,0,0 heap_start=122784 heap_end=122784 heap_delta=0 guard_ok=1",
        "  < USCHED ok=1 policy=rr profile=6service budget_ms=15000 elapsed_ms=15200 steps=48 dwell_ms=14450 overhead_ms=750 duty_pct_x10=951 ov_pct_x10=49 misses=8 utility_x100=14000 ramp_hits=0 svc_steps=8,8,8,8,8,8 heap_start=122784 heap_end=122784 heap_delta=0 guard_ok=1",
    ]
    recs = parse_usched_lines(sample)
    if len(recs) != 4:
        raise AssertionError(f"expected 4 records, got {len(recs)}")
    rep = analyze_ab_records(recs, sim_seeds=2)
    if not rep["all_runs_ok"] or rep["total_ramp_hits"] != 0 or rep["any_heap_drift"]:
        raise AssertionError("unexpected selftest health failure")
    e = rep["profiles"]["4service"]["rr"]
    if e["measured_on_silicon"]["simulated"] is not False:
        raise AssertionError("measured record wrongly marked simulated")
    if e["simulated_replay"]["simulated"] is not True:
        raise AssertionError("replay record missing simulated=true")
    if e["delta_dwell_pct"] is None or e["delta_misses"] is None:
        raise AssertionError("missing delta metrics")
    md = format_markdown(rep)
    if "Meas. Dwell %" not in md or "Sim. Dwell %" not in md:
        raise AssertionError("markdown missing expected columns")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, help="Live USCHED UART transcript file")
    parser.add_argument("--sim-seeds", type=int, default=5, help="Paired seeds for replay baseline")
    parser.add_argument("--json-out", type=Path, help="Optional JSON report output path")
    parser.add_argument("--markdown", action="store_true", help="Print Markdown comparison table")
    parser.add_argument("--selftest", action="store_true", help="Run built-in verification checks")
    args = parser.parse_args(argv)

    if args.selftest:
        _run_selftest()
        print("selftest OK")
        return 0
    if args.log is None:
        parser.error("--log is required unless --selftest is given")

    lines = args.log.read_text(encoding="utf-8", errors="replace").splitlines()
    records = parse_usched_lines(lines)
    report = analyze_ab_records(records, sim_seeds=args.sim_seeds)
    text = json.dumps(report, indent=2)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(text + "\n", encoding="utf-8")
    if args.markdown:
        print(format_markdown(report))
    elif args.json_out is None:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
