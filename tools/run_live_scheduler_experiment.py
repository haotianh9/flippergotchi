#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""CLI runner for live and mock paired multi-protocol autonomous scheduler trials.

Wires WP6 policies (``FixedScan``, ``RoundRobin``, ``EDF``, ``UCB``, and
``ucb_fair`` / ``UCB-Fair``) to ``LiveMultiprotocolRunner`` over either:

- ``--source mock``: deterministic offline ``MockObservationExecutor`` (never
  opens COM ports; safe for CI and offline development), or
- ``--source live``: strictly passive RX-only ``LiveHardwareExecutor`` driving
  ESP32-S3 (``--s3-port COM12`` via ``tools/s3_iq_capture.py:open_s3_serial``)
  for passive Wi-Fi/BLE/SDR IQ/Cellular RX plus optional Flipper Zero
  (``--flipper-port COM5`` via pure-MITNC ``tools/flipper_serial_cli.py``) for
  CC1101 Sub-GHz RX.

Executes randomized paired policy trials, records complete per-step decision
ledgers and actual measured per-modality ``t_total_s`` timings, exports a
``HardwareResourceModel.from_calibration_json()``-compatible calibration JSON
(``--calibration-out``) separating ``total_provenance`` from ``split_provenance``,
and writes concise JSON + Markdown paired comparison reports.

Usage:
    python -B tools/run_live_scheduler_experiment.py --selftest
    python -B tools/run_live_scheduler_experiment.py --source mock \\
        --policies fixed_scan,edf,ucb_fair --duration-s 30 --trials 2 --seed 42 \\
        --calibration-out mock_cal.json --json-out out.json --md-out out.md
    python -B tools/run_live_scheduler_experiment.py --source live --s3-port COM12 \\
        --flipper-port COM5 --policies fixed_scan,edf,ucb_fair --duration-s 30 \\
        --calibration-out private/live_cal.json --json-out private/live_sched.json \\
        --md-out private/live_sched.md
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "analysis") not in sys.path:
    sys.path.insert(0, str(ROOT / "analysis"))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import multiprotocol_scheduler as mp  # noqa: E402


def render_experiment_markdown(
    result: dict[str, Any],
    *,
    command_line: str = "",
) -> str:
    """Render a concise paired comparison Markdown report following AGENTS.md style."""
    is_sim = bool(result.get("simulated", True))
    mode_banner = (
        "OFFLINE MOCK SIMULATION (`--source mock`) — NOT live RF evidence"
        if is_sim
        else f"LIVE PASSIVE HARDWARE RUN (`{result['source_label']}`, `rx_only_verified={result['rx_only_verified']}`)"
    )
    policies: list[str] = list(result["policies"])
    ps = result["policy_summary"]
    base_pol = result["baseline_policy"]
    cal = result["exported_calibration"]

    lead_bits: list[str] = []
    for pol in policies:
        row = ps[pol]
        lead_bits.append(
            f"`{pol}` achieved `{row['info_gain_per_s_mean']:.4f}` info/s, "
            f"`{row['deadline_miss_rate_pct_mean']:.2f}%` deadline misses, "
            f"`{row['valid_capture_coverage_pct_mean']:.1f}%` valid coverage, and "
            f"Jain `{row['jain_fairness_index_mean']:.4f}`"
        )

    lines = [
        f"# Multi-Protocol Scheduler Paired Experiment Report ({'Mock' if is_sim else 'Live Hardware'})",
        "",
        f"**{mode_banner}.** Across `{result['trials']}` randomized paired trial block(s) "
        f"(`duration_s = {result['duration_s']:.1f} s`, `seed = {result['seed']}`, "
        f"modalities `{', '.join(result['available_modalities'])}`), "
        + "; ".join(lead_bits)
        + ".",
        "",
        "> **Methodological scope:** Short engineering runs or `--source mock` trials verify "
        "scheduler execution, 3-state observation accounting, RX-only enforcement, and timing "
        "calibration. Establishing comparative field superiority still requires randomized "
        "multi-location paired hardware trials under `AUTONOMOUS_AGENT_OPTIMIZATION.md`.",
        "",
        "## 1. Paired Policy Summary",
        "",
        "| Policy | Trials | Mean Steps | Mean Elapsed (s) | Info Rate (ΔI/s) | Valid Cov % | Deadline Miss % (Misses/Checks) | Jain Fairness | `signal / no_signal / invalid_data` |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for pol in policies:
        r = ps[pol]
        st = r["observation_states_totals"]
        lines.append(
            f"| `{pol}` | `{r['trials']}` | `{r['steps_mean']:.1f}` | `{r['elapsed_s_mean']:.2f}` "
            f"| `{r['info_gain_per_s_mean']:.4f}` | `{r['valid_capture_coverage_pct_mean']:.1f}%` "
            f"| `{r['deadline_miss_rate_pct_mean']:.2f}%` (`{r['deadline_misses_total']}/{r['deadline_checks_total']}`) "
            f"| `{r['jain_fairness_index_mean']:.4f}` "
            f"| `{st['signal']} / {st['no_signal']} / {st['invalid_data']}` |"
        )

    if result.get("paired_deltas"):
        lines += [
            "",
            f"### Paired Deltas vs `{base_pol}`",
            "",
            "| Comparison | Mean Δ | Std | Per-Trial Values |",
            "| --- | ---: | ---: | --- |",
        ]
        for label, dstat in result["paired_deltas"].items():
            vals_str = ", ".join(f"`{v:+.4f}`" for v in dstat["per_trial"])
            lines.append(
                f"| `{label}` | `{dstat['mean']:+.4f}` | `{dstat['std']:.4f}` | {vals_str} |"
            )

    lines += [
        "",
        "## 2. Randomized Trial Orders",
        "",
        "| Trial | Seed | Policy Execution Order |",
        "| ---: | ---: | --- |",
    ]
    for blk in result["trial_blocks"]:
        ord_str = " -> ".join(f"`{p}`" for p in blk["randomized_policy_order"])
        lines.append(f"| `{blk['trial_index']}` | `{blk['trial_seed']}` | {ord_str} |")

    lines += [
        "",
        "## 3. Per-Modality Timing Calibration Export (`total_provenance` vs `split_provenance`)",
        "",
        "| Modality | RF Chain | Samples | `total_provenance` | `split_provenance` | Median Total (ms) | Median Obs (ms) | Median Overhead (ms) | `t_setup` / `t_restore` (ms) | Split Note |",
        "| --- | --- | ---: | --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for mod, mdata in cal.get("modalities", {}).items():
        lines.append(
            f"| `{mod}` | `{mdata['rf_chain']}` | `{mdata.get('samples_measured', 0)}` "
            f"| `{mdata['total_provenance']}` | `{mdata['split_provenance']}` "
            f"| `{float(mdata['measured_total_s']) * 1000.0:.2f}` "
            f"| `{float(mdata['obs_s']) * 1000.0:.2f}` "
            f"| `{float(mdata['measured_overhead_s']) * 1000.0:.2f}` "
            f"| `{float(mdata['setup_s']) * 1000.0:.2f} / {float(mdata['restore_s']) * 1000.0:.2f}` "
            f"| {mdata.get('split_note', '')} |"
        )

    lines += [
        "",
        "## 4. Per-Modality Valid Coverage Share",
        "",
        "| Policy | " + " | ".join(f"`{m}`" for m in result["available_modalities"]) + " |",
        "| --- | " + " | ".join("---:" for _ in result["available_modalities"]) + " |",
    ]
    for pol in policies:
        cov_m = ps[pol]["per_modality_coverage_ratio_mean"]
        cells = [f"`{100.0 * cov_m.get(m, 0.0):.1f}%`" for m in result["available_modalities"]]
        lines.append(f"| `{pol}` | " + " | ".join(cells) + " |")

    if result.get("replay_parity"):
        rp = result["replay_parity"]
        lines += [
            "",
            "## 4b. Deterministic Offline Replay Parity",
            "",
            f"- Runs checked: `{rp['runs_checked']}` | All parity OK: **`{rp['all_parity_ok']}`** | "
            f"Action agreement: **`{rp['total_action_matches']}/{rp['total_steps_compared']}`** "
            f"(`{100.0 * rp['total_action_matches'] / max(1, rp['total_steps_compared']):.2f}%`)",
        ]

    if command_line:
        lines += [
            "",
            "## 5. Reproduction Command",
            "",
            "```powershell",
            command_line,
            "```",
        ]
    lines.append("")
    return "\n".join(lines)


def _run_selftest() -> dict[str, Any]:
    ex = mp.MockObservationExecutor(regime="stationary", seed=20261230, duration_s=20.0)
    res = mp.run_paired_live_experiment(
        ex,
        policies=("fixed_scan", "edf", "ucb_fair"),
        duration_s=20.0,
        trials=2,
        seed=20261230,
    )
    cal = res["exported_calibration"]
    loaded = mp.HardwareResourceModel.from_calibration_dict(cal)
    parity_checks = [mp.verify_live_ledger_replay_parity(r) for r in res["runs_with_ledgers"]]
    return {
        "selftest_ok": all(p["parity_ok"] for p in parity_checks),
        "policies": res["policies"],
        "trials": res["trials"],
        "rx_only_verified": res["rx_only_verified"],
        "replay_parity_ok": all(p["parity_ok"] for p in parity_checks),
        "exported_modalities": sorted(cal["modalities"].keys()),
        "loaded_subghz_total_prov": loaded.modality_total_provenance("subghz"),
        "loaded_subghz_split_prov": loaded.modality_split_provenance("subghz"),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--source",
        choices=("mock", "live"),
        default="mock",
        help="Execution backend: mock (offline deterministic) or live (S3 + optional Flipper RX-only)",
    )
    ap.add_argument(
        "--policies",
        default="fixed_scan,edf,ucb_fair",
        help="Comma-separated scheduling policies (FixedScan, RoundRobin, EDF, UCB, ucb_fair/UCB-Fair)",
    )
    ap.add_argument("--duration-s", type=float, default=30.0, help="Budget duration per policy run in seconds")
    ap.add_argument("--trials", type=int, default=1, help="Number of randomized paired trial blocks (default: 1)")
    ap.add_argument("--seed", type=int, default=20261230, help="Deterministic seed for trial order and mock traces")
    ap.add_argument(
        "--regime",
        choices=mp.REGIMES,
        default="stationary",
        help="Mock RF trace regime when --source mock (default: stationary)",
    )
    ap.add_argument("--s3-port", default=None, help="Live ESP32-S3 COM port (e.g. COM12) when --source live")
    ap.add_argument("--s3-baud", type=int, default=115200, help="ESP32-S3 serial baud rate (default: 115200)")
    ap.add_argument("--flipper-port", default=None, help="Optional Flipper Zero COM port (e.g. COM5) for Sub-GHz RX")
    ap.add_argument(
        "--flipper-cli-mode",
        choices=("auto", "rx_carrier", "rx"),
        default="auto",
        help="Flipper Sub-GHz CLI RX mode when --flipper-port is set (default: auto)",
    )
    ap.add_argument(
        "--calibration-json",
        type=Path,
        default=None,
        help="Optional prior calibration JSON loaded via HardwareResourceModel.from_calibration_json()",
    )
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Optional output directory for JSON, Markdown, and calibration JSON outputs",
    )
    ap.add_argument(
        "--calibration-out",
        type=Path,
        default=None,
        help="Optional output path for exported hardware calibration JSON",
    )
    ap.add_argument("--json-out", type=Path, default=None, help="Optional output path for full paired JSON report")
    ap.add_argument("--md-out", type=Path, default=None, help="Optional output path for paired Markdown report")
    ap.add_argument(
        "--verify-replay-parity",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Verify 100%% deterministic offline ledger replay parity across all runs (default: True)",
    )
    ap.add_argument("--selftest", action="store_true", help="Run built-in deterministic offline self-test")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.selftest:
        print(json.dumps(_run_selftest(), indent=2))
        return 0

    policies = [p.strip() for p in args.policies.split(",") if p.strip()]
    prior_model: mp.HardwareResourceModel | None = None
    if args.calibration_json is not None:
        prior_model = mp.HardwareResourceModel.from_calibration_json(args.calibration_json)

    executor: mp.ObservationExecutor
    if args.source == "mock":
        executor = mp.MockObservationExecutor(
            regime=args.regime,
            seed=args.seed,
            duration_s=args.duration_s,
            resource_model=prior_model,
        )
    else:
        if not args.s3_port and not args.flipper_port:
            print("error: --source live requires --s3-port <COMx> and/or --flipper-port <COMx>", file=sys.stderr)
            return 2
        executor = mp.LiveHardwareExecutor(
            s3_port=args.s3_port,
            s3_baud=args.s3_baud,
            flipper_port=args.flipper_port,
            flipper_cli_mode=args.flipper_cli_mode,
        )

    result = mp.run_paired_live_experiment(
        executor,
        policies=policies,
        duration_s=args.duration_s,
        trials=args.trials,
        seed=args.seed,
        resource_model=prior_model,
    )

    if args.verify_replay_parity:
        per_run_parity = [
            mp.verify_live_ledger_replay_parity(run_rec, resource_model=prior_model)
            for run_rec in result["runs_with_ledgers"]
        ]
        result["replay_parity"] = {
            "runs_checked": len(per_run_parity),
            "all_parity_ok": all(p["parity_ok"] for p in per_run_parity),
            "total_steps_compared": sum(p["steps_compared"] for p in per_run_parity),
            "total_action_matches": sum(p["action_matches"] for p in per_run_parity),
            "per_run": per_run_parity,
        }

    cal_out = args.calibration_out
    json_out = args.json_out
    md_out = args.md_out
    if args.out_dir is not None:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        if cal_out is None:
            cal_out = args.out_dir / "live_scheduler_calibration.json"
        if json_out is None:
            json_out = args.out_dir / "live_scheduler_report.json"
        if md_out is None:
            md_out = args.out_dir / "live_scheduler_report.md"

    if cal_out is not None:
        cal_out.parent.mkdir(parents=True, exist_ok=True)
        cal_out.write_text(
            json.dumps(result["exported_calibration"], indent=2) + "\n",
            encoding="utf-8",
        )

    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    if md_out is not None:
        cmd_line = (
            f"python -B tools/run_live_scheduler_experiment.py --source {args.source} "
            f"--policies {','.join(policies)} --duration-s {args.duration_s:.1f} "
            f"--trials {args.trials} --seed {args.seed}"
        )
        if args.s3_port:
            cmd_line += f" --s3-port {args.s3_port}"
        if args.flipper_port:
            cmd_line += f" --flipper-port {args.flipper_port}"
        md = render_experiment_markdown(result, command_line=cmd_line)
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text(md, encoding="utf-8")

    if json_out is None and md_out is None:
        compact = {k: v for k, v in result.items() if k != "runs_with_ledgers"}
        print(json.dumps(compact, indent=2))
    return 0 if result["rx_only_verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
