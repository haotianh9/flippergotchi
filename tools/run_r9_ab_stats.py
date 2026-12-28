#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Statistical multi-block R9 scheduler A/B runner and analyzer.

LicenseRef-MITNC-1.0, stdlib-only (lazy ``pyserial``).
Runs ``--blocks`` randomized matched blocks of ``rr``, ``edf``, ``ucb``
(``profile=6service``, ``budget_ms=15000``) over Flipper bridge (``--port``)
or an already-open port (``--direct-port``; NEVER calls ``power 5v 0``).
Computes median, IQR, mean, 95% bootstrap CI (``seed=20261226``), and exact
paired permutation tests for ``duty_pct``, ``ov_pct``, ``misses``, and
``utility_per_s``. Outputs sanitized aggregates only (``r9_ab_stats.json``
+ ``r9_ab_stats.md``).

Usage:
    python -B tools/run_r9_ab_stats.py --dry-run
    python -B tools/run_r9_ab_stats.py --log tmp/runs/.../usched.log --out-dir tmp/runs/.../stats
    python -B tools/run_r9_ab_stats.py --port COM5 --blocks 5 --out-dir tmp/runs/.../r9_ab
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from test_unified_r2 import _coerce_value  # noqa: E402

POLICIES = ("rr", "edf", "ucb")
METRICS = ("duty_pct", "ov_pct", "misses", "utility_per_s")
BOOTSTRAP_SEED = 20261226
BOOTSTRAP_ITERS = 2000


def parse_usched_records(lines: list[str], *, profile_filter: str | None = None) -> list[dict[str, Any]]:
    """Parse ``USCHED`` lines into normalized metric dicts."""
    out: list[dict[str, Any]] = []
    for line in lines:
        text = line.strip()
        if text.startswith("< "):
            text = text[2:].lstrip()
        if not text.startswith("USCHED "):
            continue
        fields: dict[str, Any] = {}
        for tok in text.split()[1:]:
            if "=" in tok:
                k, v = tok.split("=", 1)
                fields[k] = _coerce_value(v)
        pol = str(fields.get("policy", ""))
        prof = str(fields.get("profile", ""))
        if pol not in POLICIES:
            continue
        if profile_filter and prof != profile_filter:
            continue
        elapsed_ms = float(fields.get("elapsed_ms", 0) or 0)
        elapsed_s = max(elapsed_ms / 1000.0, 1e-6)
        duty_pct = float(fields.get("duty_pct_x10", 0) or 0) / 10.0
        ov_pct = float(fields.get("ov_pct_x10", 0) or 0) / 10.0
        misses = float(fields.get("misses", 0) or 0)
        util_per_s = (float(fields.get("utility_x100", 0) or 0) / 100.0) / elapsed_s
        out.append({
            "policy": pol,
            "profile": prof,
            "ok": int(fields.get("ok", 0) or 0),
            "guard_ok": int(fields.get("guard_ok", 0) or 0),
            "ramp_hits": int(fields.get("ramp_hits", 0) or 0),
            "heap_delta": int(fields.get("heap_delta", 0) or 0),
            "duty_pct": duty_pct,
            "ov_pct": ov_pct,
            "misses": misses,
            "utility_per_s": util_per_s,
        })
    return out


def _percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    idx = (len(sorted_vals) - 1) * p
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)


def summarize_series(vals: list[float], *, seed: int = BOOTSTRAP_SEED) -> dict[str, float]:
    """Compute mean, median, IQR, and 95% percentile bootstrap CI of the mean."""
    if not vals:
        return {"n": 0, "mean": 0.0, "median": 0.0, "iqr": 0.0, "ci95_lo": 0.0, "ci95_hi": 0.0}
    s = sorted(vals)
    q1 = _percentile(s, 0.25)
    q3 = _percentile(s, 0.75)
    rng = random.Random(seed)
    boot: list[float] = []
    n = len(vals)
    for _ in range(BOOTSTRAP_ITERS):
        sample = [vals[rng.randrange(n)] for _ in range(n)]
        boot.append(sum(sample) / n)
    boot.sort()
    return {
        "n": n,
        "mean": round(statistics.fmean(vals), 4),
        "median": round(statistics.median(vals), 4),
        "iqr": round(q3 - q1, 4),
        "ci95_lo": round(_percentile(boot, 0.025), 4),
        "ci95_hi": round(_percentile(boot, 0.975), 4),
    }


def exact_paired_perm_pvalue(a: list[float], b: list[float]) -> dict[str, float]:
    """Exact two-sided paired sign-flip permutation test on ``b - a``."""
    n = min(len(a), len(b))
    if n == 0:
        return {"n": 0, "mean_diff": 0.0, "p_exact": 1.0}
    diffs = [b[i] - a[i] for i in range(n)]
    obs = abs(sum(diffs) / n)
    if n <= 12:
        extreme = 0
        total = 1 << n
        for signs in itertools.product((-1.0, 1.0), repeat=n):
            val = abs(sum(s * d for s, d in zip(signs, diffs)) / n)
            if val >= obs - 1e-12:
                extreme += 1
        p_val = extreme / total
    else:
        rng = random.Random(BOOTSTRAP_SEED)
        extreme = 0
        total = 4096
        for _ in range(total):
            val = abs(sum((1.0 if rng.random() < 0.5 else -1.0) * d for d in diffs) / n)
            if val >= obs - 1e-12:
                extreme += 1
        p_val = extreme / total
    return {
        "n": n,
        "mean_diff": round(sum(diffs) / n, 4),
        "p_exact": round(p_val, 6),
    }


def analyze_ab_records(records: list[dict[str, Any]], *, profile: str = "6service") -> dict[str, Any]:
    """Compute per-policy summaries and pairwise exact paired comparisons."""
    by_pol: dict[str, list[dict[str, Any]]] = {p: [] for p in POLICIES}
    for r in records:
        if r["policy"] in by_pol:
            by_pol[r["policy"]].append(r)

    per_policy: dict[str, dict[str, dict[str, float]]] = {}
    for pol in POLICIES:
        per_policy[pol] = {
            m: summarize_series([float(r[m]) for r in by_pol[pol]], seed=BOOTSTRAP_SEED + hash(m) % 1000)
            for m in METRICS
        }

    pairwise: dict[str, dict[str, dict[str, float]]] = {}
    for a_pol, b_pol in (("rr", "edf"), ("rr", "ucb"), ("edf", "ucb")):
        pair_key = f"{b_pol}_vs_{a_pol}"
        pairwise[pair_key] = {
            m: exact_paired_perm_pvalue(
                [float(r[m]) for r in by_pol[a_pol]],
                [float(r[m]) for r in by_pol[b_pol]],
            )
            for m in METRICS
        }

    return {
        "profile": profile,
        "total_runs": len(records),
        "counts": {p: len(by_pol[p]) for p in POLICIES},
        "all_ok": all(r["ok"] == 1 and r["guard_ok"] == 1 and r["ramp_hits"] == 0 for r in records),
        "seed": BOOTSTRAP_SEED,
        "per_policy": per_policy,
        "pairwise_exact_perm": pairwise,
    }


def render_markdown(stats: dict[str, Any]) -> str:
    lines = [
        f"# R9 Multi-Block A/B Statistics (`profile={stats['profile']}`, n={stats['total_runs']})",
        "",
        f"All runs clean (`ok=1`, `guard_ok=1`, `ramp_hits=0`): `{stats['all_ok']}` | Bootstrap seed: `{stats['seed']}`",
        "",
        "## Per-Policy Summary",
        "",
        "| Policy | Metric | n | Mean | Median | IQR | 95% Boot CI |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for pol in POLICIES:
        for m in METRICS:
            s = stats["per_policy"][pol][m]
            lines.append(
                f"| `{pol}` | `{m}` | {s['n']} | {s['mean']:.2f} | {s['median']:.2f} | {s['iqr']:.2f} | [{s['ci95_lo']:.2f}, {s['ci95_hi']:.2f}] |"
            )
    lines.extend([
        "",
        "## Paired Exact Sign-Flip Permutation Tests",
        "",
        "| Comparison | Metric | n | Mean Diff | Exact p |",
        "| --- | --- | ---: | ---: | ---: |",
    ])
    for pair_key, metrics_map in stats["pairwise_exact_perm"].items():
        for m in METRICS:
            r = metrics_map[m]
            lines.append(f"| `{pair_key}` | `{m}` | {r['n']} | {r['mean_diff']:+.3f} | {r['p_exact']:.4f} |")
    return "\n".join(lines) + "\n"


def _send_and_collect(ser: Any, cmd: str, wait_s: float) -> list[str]:
    ser.write((cmd + "\r\n").encode("ascii"))
    ser.flush()
    deadline = time.monotonic() + wait_s
    out: list[str] = []
    while time.monotonic() < deadline:
        raw = ser.readline()
        if not raw:
            continue
        text = raw.decode("utf-8", errors="replace").strip()
        if text:
            out.append(text)
    return out


def run_live_ab(
    *,
    port: str | None,
    direct_port: str | None,
    blocks: int,
    budget_ms: int,
    profile: str,
    baud: int,
    out_dir: Path,
) -> dict[str, Any]:
    import serial  # type: ignore[import-not-found]
    import flash_s3_via_flipper as fs3  # noqa: E402

    rng = random.Random(BOOTSTRAP_SEED)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_lines: list[str] = []

    def _run_on_port(dev: str) -> None:
        with serial.Serial(dev, baud, timeout=0.25) as ser:
            ser.write(b"\r\n")
            ser.flush()
            time.sleep(0.2)
            ser.reset_input_buffer()
            for blk in range(blocks):
                order = list(POLICIES)
                rng.shuffle(order)
                for pol in order:
                    cmd = f"USCHED policy={pol} budget_ms={budget_ms} profile={profile}"
                    raw_lines.append(f"> [block={blk}] {cmd}")
                    for line in _send_and_collect(ser, cmd, max(20.0, budget_ms / 1000.0 + 9.0)):
                        raw_lines.append(f"  < {line}")

    if direct_port:
        _run_on_port(direct_port)
    else:
        st = fs3.reopen_control_storage(port=port)
        opened_bridge = False
        try:
            fs3.send_cli(st, f'loader open "{fs3.FAP_PATH}" bridge=1,baud={baud}')
            opened_bridge = True
            fs3._safe_stop_storage(st)
            st = None
            cdc1 = fs3.wait_for_cdc1(timeout_s=10.0)
            _run_on_port(cdc1)
        finally:
            if opened_bridge:
                try:
                    if st is None:
                        st = fs3.reopen_control_storage(port=port)
                    fs3.send_cli(st, "loader close")
                except Exception:
                    pass
            if st is not None:
                fs3._safe_stop_storage(st)

    (out_dir / "r9_ab_transcript.log").write_text("\n".join(raw_lines) + "\n", encoding="utf-8")
    recs = parse_usched_records(raw_lines, profile_filter=profile)
    return analyze_ab_records(recs, profile=profile)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Statistical multi-block R9 A/B runner & analyzer.")
    ap.add_argument("--port", default="COM5", help="Flipper control port (default: COM5).")
    ap.add_argument("--direct-port", help="Already-open UART bridge port (e.g. COM6).")
    ap.add_argument("--baud", type=int, default=115200, help="UART baud rate (default: 115200).")
    ap.add_argument("--blocks", type=int, default=5, help="Matched randomized blocks (default: 5).")
    ap.add_argument("--budget-ms", type=int, default=15000, help="Per-run USCHED budget ms (default: 15000).")
    ap.add_argument("--profile", default="6service", help="Service profile (default: 6service).")
    ap.add_argument("--log", type=Path, help="Offline USCHED transcript log to analyze.")
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=Path("tmp/runs/2026-12-s3-unified/r9_ab_stats"),
        help="Output directory for r9_ab_stats.json and r9_ab_stats.md.",
    )
    ap.add_argument("--dry-run", action="store_true", help="Print planned randomized block schedule and exit 0.")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.dry_run:
        rng = random.Random(BOOTSTRAP_SEED)
        print(f"[dry-run] R9 multi-block A/B: {args.blocks} blocks x 3 policies = {args.blocks * 3} runs ({args.profile}, {args.budget_ms} ms)")
        for b in range(args.blocks):
            order = list(POLICIES)
            rng.shuffle(order)
            print(f"  block {b}: {order}")
        print("[dry-run] Never calls `power 5v 0`; closes Flipper app cleanly in finally.")
        return 0

    if args.log is not None:
        lines = args.log.read_text(encoding="utf-8", errors="replace").splitlines()
        recs = parse_usched_records(lines, profile_filter=args.profile)
        stats = analyze_ab_records(recs, profile=args.profile)
    else:
        stats = run_live_ab(
            port=args.port,
            direct_port=args.direct_port,
            blocks=args.blocks,
            budget_ms=args.budget_ms,
            profile=args.profile,
            baud=args.baud,
            out_dir=args.out_dir,
        )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "r9_ab_stats.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    (args.out_dir / "r9_ab_stats.md").write_text(render_markdown(stats), encoding="utf-8")
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
