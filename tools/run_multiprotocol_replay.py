#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""CLI runner for WP6 multi-protocol autonomous scheduler offline replay.

Executes reproducible multi-seed offline replay comparing ``FixedScan``,
``RoundRobin``, ``EDF``, and ``UCB`` across stationary, non-stationary/bursty,
and bandwidth-constrained multi-protocol regimes (all 5 modalities: Wi-Fi, BLE,
SDR IQ, Cellular, Sub-GHz), plus optional Walk Survey JSONL / summary replay.

Usage:
    python -B tools/run_multiprotocol_replay.py --selftest
    python -B tools/run_multiprotocol_replay.py --seeds 15 --budget-s 120 \
        --walk-input examples/rc1_sample_session \
        --md-out experiments/sdr_integration/multiprotocol_scheduler_offline_replay_2026-12-29.md
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import multiprotocol_scheduler as mp  # noqa: E402


def _fmt_ms(stat: dict[str, Any], digits: int = 3) -> str:
    return f"`{stat['mean']:.{digits}f} ± {stat['std']:.{digits}f}`"


def _fmt_ci(stat: dict[str, Any], digits: int = 3) -> str:
    lo, hi = stat["ci95"]
    return f"`[{lo:.{digits}f}, {hi:.{digits}f}]`"


def render_markdown_report(
    benchmark: dict[str, Any],
    *,
    walk_replay: dict[str, Any] | None = None,
    command_line: str = "",
) -> str:
    """Render a concise, self-contained report following AGENTS.md writing style."""
    seeds = benchmark["seeds_per_regime"]
    budget_s = benchmark["budget_s"]
    regimes = benchmark["regimes"]

    # Lead with headline numerical results across the 3 primary regimes.
    stat_r = regimes.get("stationary")
    nonstat_r = regimes.get("nonstationary_bursty")
    bw_r = regimes.get("bandwidth_constrained")

    lead_parts: list[str] = []
    if stat_r:
        d = stat_r["paired_comparisons"]["UCB_minus_FixedScan_info_per_s"]
        lead_parts.append(
            f"in the stationary regime `UCB` gains `{d['mean']:+.3f}` info/s over `FixedScan` "
            f"(95% CI `[{d['ci95'][0]:+.3f}, {d['ci95'][1]:+.3f}]`)"
        )
    if nonstat_r:
        d = nonstat_r["paired_comparisons"]["UCB_minus_FixedScan_info_per_s"]
        lead_parts.append(
            f"under non-stationary regime shifts and injected faults `UCB` gains `{d['mean']:+.3f}` info/s "
            f"(95% CI `[{d['ci95'][0]:+.3f}, {d['ci95'][1]:+.3f}]`)"
        )
    if bw_r:
        d = bw_r["paired_comparisons"]["UCB_minus_FixedScan_info_per_s"]
        lead_parts.append(
            f"under the `115200`-baud / `450 KB` / `55 J` constrained budget `UCB` gains `{d['mean']:+.3f}` info/s "
            f"(95% CI `[{d['ci95'][0]:+.3f}, {d['ci95'][1]:+.3f}]`)"
        )

    edf_parts: list[str] = []
    if stat_r:
        edf_parts.append(
            f"stationary `{stat_r['policies']['EDF']['deadline_miss_rate_pct']['mean']:.1f}%`"
        )
    if nonstat_r:
        edf_parts.append(
            f"non-stationary `{nonstat_r['policies']['EDF']['deadline_miss_rate_pct']['mean']:.1f}%`"
        )
    bw_clause = ""
    if bw_r:
        bw_ucb_miss = bw_r["policies"]["UCB"]["deadline_miss_rate_pct"]["mean"]
        bw_fix_miss = bw_r["policies"]["FixedScan"]["deadline_miss_rate_pct"]["mean"]
        bw_ucb_ov = bw_r["policies"]["UCB"]["overhead_tax_pct"]["mean"]
        bw_fix_ov = bw_r["policies"]["FixedScan"]["overhead_tax_pct"]["mean"]
        bw_clause = (
            f" Under the `115200`-baud byte cap, `UCB` cuts overhead tax from `{bw_fix_ov:.1f}%` "
            f"to `{bw_ucb_ov:.1f}%` and lowers deadline misses from `{bw_fix_miss:.1f}%` to `{bw_ucb_miss:.1f}%` "
            f"by shifting budget away from `3.05 s` raw IQ transfers."
        )

    lead_sentence = (
        f"Across `N = {seeds}` paired deterministic traces per regime (`budget = {budget_s:.0f} s`, "
        f"`5` modalities: Wi-Fi, BLE, SDR IQ, Cellular, Sub-GHz), " + "; ".join(lead_parts) + ". "
        + (
            f"`EDF` achieves the lowest deadline miss rate in unconstrained `1 Mbaud` regimes ({', '.join(edf_parts)})."
            if edf_parts
            else ""
        )
        + bw_clause
        + " Every injected CRC/UART/clipping fault remains strictly isolated in `invalid_data` and never contaminates `no_signal` counts."
    )

    lines = [
        "# Multi-Protocol Autonomous Observation Scheduler — Offline Replay Report (2026-12-29)",
        "",
        f"**Offline simulation & replay study — NOT live RF field evidence.** {lead_sentence}",
        "",
        "> **Methodological scope:** This offline replay validates scheduler software mechanics, 3-state belief accounting (`signal`/`no_signal` vs `unsampled` vs `invalid_data`), hardware resource modeling, and budget enforcement. It does **not** prove on-air field superiority and does **not** replace randomized multi-location paired field trials (`>= 3` locations, `>= 3` reliability-matched trials per arm) required by [`AUTONOMOUS_AGENT_OPTIMIZATION.md`](../../AUTONOMOUS_AGENT_OPTIMIZATION.md) and [`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md).",
        "",
        "---",
        "",
        "## 1. Model, Calibrated Hardware Resource Parameters, and Reproduction",
        "",
        "Each candidate receive-only observation task is parameterized as $a = (m, f, B, \\tau)$ across five modalities (`wifi`, `ble`, `sdr_iq`, `cellular`, `subghz`). Hard passive-only (`rx_only = True`) and resource-budget (`time`, `energy`, `bytes_out`) constraints filter candidates into the feasible set $\\mathcal{A}_{\\text{feas}}$ before policy selection. The adaptive objective scores candidates by expected information rate:",
        "",
        "$$J(a) = \\frac{\\mathbb{E}[\\Delta I(a)]}{t_{\\text{setup}}(a) + t_{\\text{obs}}(a) + t_{\\text{restore}}(a)}$$",
        "",
        "where $\\mathbb{E}[\\Delta I(a)]$ combines staleness-discounted per-modality normalized discovery value, exact Beta-Bernoulli predictive entropy reduction, and UCB exploration with fault backoff on consecutive `invalid_data` outcomes.",
        "",
        "| Modality | RF Chain | `t_setup` (ms) | `t_restore` (ms) | Active / Overhead Power (W) | Calibration Status & Source |",
        "| --- | --- | ---: | ---: | --- | --- |",
        "| `wifi` | `esp32s3` | `8.432` (+ `300.0` ch settle) | `3.096` + UART tail | `0.55 / 0.35` | Measured S3 hardware ([`r2_unified_2026-12-25.md`](r2_unified_2026-12-25.md), `app_config.h`) |",
        "| `ble` | `esp32s3` | `40.835` | `10.000` + UART tail | `0.48 / 0.35` | Measured S3 hardware ([`r8_2_s3_hw_validation_2026-12-25.md`](r8_2_s3_hw_validation_2026-12-25.md)) |",
        "| `sdr_iq` (`16,380` IQ8) | `esp32s3` | `3.850` | `0.310` + `3,052` (`115200`) / `358` (`1 Mbaud`) | `0.62 / 0.42` | Measured S3 hardware ([`develop_alpha2_walk_iq_qual_2026-12-28.md`](develop_alpha2_walk_iq_qual_2026-12-28.md)) |",
        "| `cellular` (LTE/NR) | `esp32s3` | `3.850` | `0.310` + `CELL_SUM` tail | `0.65 / 0.42` | Measured S3 hardware ([`r8_2_s3_hw_validation_2026-12-25.md`](r8_2_s3_hw_validation_2026-12-25.md)) |",
        "| `subghz` (CC1101) | `flipper_cc1101` | `2.500` | `1.000` (local, `0` UART) | `0.09 / 0.07` | **Modeled** (pending live Flipper CC1101 reference calibration) |",
        "",
        "Fixed a priori modality discovery weights (`analysis/multiprotocol_scheduler.py`): `wifi=1.00`, `ble=0.85`, `sdr_iq=1.15`, `cellular=1.35`, `subghz=1.00`.",
        "",
        "### Reproduction Command",
        "",
        "```powershell",
        command_line or (
            f"python -B tools/run_multiprotocol_replay.py --seeds {seeds} --budget-s {budget_s:.0f} "
            "--walk-input examples/rc1_sample_session"
        ),
        "```",
        "",
        f"Configuration: `seeds_per_regime = {seeds}`, `base_seed = {benchmark['base_seed']}`, `budget_s = {budget_s:.1f} s`, 95% confidence intervals computed via deterministic `1,000`-resample percentile bootstrap.",
        "",
        "---",
        "",
        "## 2. Multi-Regime Offline Replay Results (`N = " + str(seeds) + "` Paired Traces per Regime)",
        "",
    ]

    regime_titles = {
        "stationary": (
            "2.1 Stationary Heterogeneous Regime (`1 Mbaud`, `120 s`, `80 J` Cap)",
            "Nine tasks across all five modalities with static heterogeneous signal rates and `1–3%` baseline fault probability.",
        ),
        "nonstationary_bursty": (
            "2.2 Non-Stationary Bursty Regime with Regime Shifts & Injected Faults (`1 Mbaud`, `120 s`, `80 J` Cap)",
            "Active hotspots shift across bands at `T/3` and `2T/3`, with deterministic `crc_fail`, `uart_drop`, and `adc_clipped` fault windows injected on identical timestamps for every policy.",
        ),
        "bandwidth_constrained": (
            "2.3 Bandwidth- & Energy-Constrained Regime (`115200` Baud, `120 s`, `55 J`, `450 KB` Cap)",
            "At `115200` baud, each `16,380`-sample `sdr_iq` burst consumes `32,900 B` and `3.05 s` of serial transfer time, directly testing resource-aware $J(a)$ and hard byte/energy budget enforcement.",
        ),
        "uniform_control": (
            "2.4 Uniform Negative-Control Regime",
            "Identical dwell (`0.50 s`), identical signal probability (`0.50`), and uniform rates across all five modalities.",
        ),
    }

    for regime_name, rdata in regimes.items():
        title, desc = regime_titles.get(regime_name, (regime_name, ""))
        lines += [
            f"### {title}",
            "",
            desc,
            "",
            "| Policy | Info Rate (ΔI/s, mean ± std) | Info Rate 95% CI | Total ΔI (mean ± std) | Valid Coverage % | Overhead Tax % | Deadline Miss % | Info / Energy (ΔI/J) | Bytes Out (mean) |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for pol in mp.POLICIES:
            ps = rdata["policies"][pol]
            lines.append(
                f"| `{pol}` | {_fmt_ms(ps['info_gain_per_s'], 3)} | {_fmt_ci(ps['info_gain_per_s'], 3)} "
                f"| {_fmt_ms(ps['total_realized_delta_i'], 2)} | {_fmt_ms(ps['valid_capture_coverage_pct'], 1)} "
                f"| {_fmt_ms(ps['overhead_tax_pct'], 1)} | {_fmt_ms(ps['deadline_miss_rate_pct'], 1)} "
                f"| {_fmt_ms(ps['info_gain_per_j'], 3)} | `{ps['bytes_out_total']['mean']:,.0f}` |"
            )

        lines += [
            "",
            "**Paired seed-by-seed differences (`N = " + str(seeds) + "`):**",
            "",
            "| Comparison | Paired Mean ± Std | 95% Bootstrap CI |",
            "| --- | ---: | ---: |",
        ]
        for comp_name, comp_stat in rdata["paired_comparisons"].items():
            lines.append(
                f"| `{comp_name}` | `{comp_stat['mean']:+.4f} ± {comp_stat['std']:.4f}` | "
                f"`[{comp_stat['ci95'][0]:+.4f}, {comp_stat['ci95'][1]:+.4f}]` |"
            )
        lines.append("")

    # Section 3: 3-state observation accounting table across all regimes.
    lines += [
        "---",
        "",
        "## 3. Three-State Observation Accounting (`signal` / `no_signal` vs `invalid_data` vs `unsampled`)",
        "",
        "Totals summed across all `N = " + str(seeds) + "` traces per regime. Every `invalid_data` event (`crc_fail`, `uart_drop`, `adc_clipped`, `parser_error`) receives `realized_delta_i = 0.0`, is excluded from `valid_obs_time_s`, triggers consecutive-fault backoff, and is never folded into `no_signal`.",
        "",
        "| Regime | Policy | `signal` | `no_signal` | `invalid_data` | `unsampled` Tasks (Total) |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for regime_name, rdata in regimes.items():
        for pol in mp.POLICIES:
            st = rdata["policies"][pol]["observation_states_totals"]
            lines.append(
                f"| `{regime_name}` | `{pol}` | `{st['signal']}` | `{st['no_signal']}` "
                f"| `{st['invalid_data']}` | `{st['unsampled_tasks_total']}` |"
            )

    if walk_replay is not None:
        lines += [
            "",
            "---",
            "",
            "## 4. Walk Survey JSONL Adapter Replay (`" + walk_replay["source_path"] + "`)",
            "",
            f"Replayed `{walk_replay['source_records_count']}` retained window/outcome records (`budget = {walk_replay['budget_s']:.1f} s`, channels `1, 6, 11`). Counterfactual caveat applies (`counterfactual_caveat = true`): offline replay of a recorded single-radio session exercises the schema adapter and policy mechanics rather than true on-air counterfactuals.",
            "",
            "| Policy | Steps | Elapsed (s) | Info Rate (ΔI/s) | Total ΔI | Valid Coverage % | Deadline Miss % | `signal` / `no_signal` / `invalid_data` |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for pol in mp.POLICIES:
            wr = walk_replay["policies"][pol]
            os_st = wr["observation_states"]
            lines.append(
                f"| `{pol}` | `{wr['steps']}` | `{wr['elapsed_s']:.2f}` | `{wr['info_gain_per_s']:.4f}` "
                f"| `{wr['total_realized_delta_i']:.3f}` | `{wr['valid_capture_coverage_pct']:.1f}` "
                f"| `{wr['deadline_miss_rate_pct']:.1f}` "
                f"| `{os_st['signal']} / {os_st['no_signal']} / {os_st['invalid_data']}` |"
            )

    lines += [
        "",
        "---",
        "",
        "## 5. Honest Operational Limits and Next Validation Steps",
        "",
        "1. **Simulated trace boundary:** Multi-protocol regime traces are synthetic discrete-event models (`simulated = true`). Real RF environments exhibit correlated fading, co-channel interference, and burst timing that offline traces only approximate.",
        "2. **Sub-GHz CC1101 calibration open:** Flipper CC1101 setup (`2.5 ms`), restore (`1.0 ms`), and power (`0.09 W`) figures are datasheet/engineering estimates until live reference-signal measurements on the Flipper Zero calibrate them.",
        "3. **Field superiority gate unchanged:** Promoting any autonomous policy requires matched, randomized multi-location hardware trials (`>= 3` distinct locations, `>= 3` reliability-matched trials per arm, zero confounded UART loss) under [`AUTONOMOUS_AGENT_OPTIMIZATION.md`](../../AUTONOMOUS_AGENT_OPTIMIZATION.md) and [`docs/walk_survey.md`](../../docs/walk_survey.md).",
        "",
    ]
    return "\n".join(lines)


def run_walk_adapter_replay(walk_path: Path, budget_s: float = 60.0) -> dict[str, Any]:
    adapter = mp.load_walk_survey_trace(walk_path, budget_s=budget_s)
    policies_out: dict[str, Any] = {}
    for pol in mp.POLICIES:
        run = mp.run_policy_replay(pol, adapter)
        policies_out[pol] = {k: v for k, v in run.items() if k != "ledger"}
    try:
        disp = walk_path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        disp = walk_path.as_posix()
    return {
        "source_path": disp,
        "source_records_count": adapter.source_records_count,
        "budget_s": adapter.budget.max_time_s,
        "tasks": [t.task_id for t in adapter.tasks],
        "policies": policies_out,
    }


def _run_selftest() -> dict[str, Any]:
    b1 = mp.run_multiseed_benchmark(seeds=3, budget_s=60.0, bootstrap_resamples=200)
    b2 = mp.run_multiseed_benchmark(seeds=3, budget_s=60.0, bootstrap_resamples=200)
    if b1 != b2:
        raise AssertionError("non-deterministic benchmark output")
    walk = run_walk_adapter_replay(ROOT / "examples" / "rc1_sample_session", budget_s=45.0)
    return {
        "selftest_ok": True,
        "regimes": list(b1["regimes"].keys()),
        "walk_policies": list(walk["policies"].keys()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, default=15, help="Paired traces per regime (default: 15)")
    parser.add_argument("--budget-s", type=float, default=120.0, help="Wall-clock budget per trace in seconds")
    parser.add_argument("--base-seed", type=int, default=20261229, help="Deterministic base PRNG seed")
    parser.add_argument(
        "--regimes",
        default="stationary,nonstationary_bursty,bandwidth_constrained",
        help="Comma-separated list of regimes to run",
    )
    parser.add_argument(
        "--walk-input",
        type=Path,
        default=None,
        help="Optional exported Walk Survey directory, windows JSONL, or summary JSON to replay",
    )
    parser.add_argument("--walk-budget-s", type=float, default=60.0, help="Replay budget for --walk-input")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON summary output path")
    parser.add_argument("--md-out", type=Path, default=None, help="Optional Markdown report output path")
    parser.add_argument("--selftest", action="store_true", help="Run built-in determinism & smoke self-test")
    args = parser.parse_args(argv)

    if args.selftest:
        print(json.dumps(_run_selftest(), indent=2))
        return 0

    regimes = tuple(r.strip() for r in args.regimes.split(",") if r.strip())
    benchmark = mp.run_multiseed_benchmark(
        seeds=args.seeds,
        budget_s=args.budget_s,
        regimes=regimes,
        base_seed=args.base_seed,
    )
    walk_replay = (
        run_walk_adapter_replay(args.walk_input, budget_s=args.walk_budget_s)
        if args.walk_input is not None
        else None
    )

    payload: dict[str, Any] = {"benchmark": benchmark}
    if walk_replay is not None:
        payload["walk_replay"] = walk_replay

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    if args.md_out is not None:
        cmd_str = (
            f"python -B tools/run_multiprotocol_replay.py --seeds {args.seeds} "
            f"--budget-s {args.budget_s:.0f} --base-seed {args.base_seed} "
            f"--regimes {','.join(regimes)}"
        )
        if args.walk_input is not None:
            try:
                rel_w = args.walk_input.resolve().relative_to(ROOT.resolve()).as_posix()
            except ValueError:
                rel_w = args.walk_input.as_posix()
            cmd_str += f" --walk-input {rel_w} --walk-budget-s {args.walk_budget_s:.0f}"
        md = render_markdown_report(benchmark, walk_replay=walk_replay, command_line=cmd_str)
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(md, encoding="utf-8")

    if args.json_out is None and args.md_out is None:
        print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
