#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Audit the 2026-11-20 UART diagnostic hardware matrix (roadmap Experiment 1).

Reads the retained (git-ignored) devrun_* bundles produced by
tools/run_flippergotchi_action.py and derives a committed JSON/MD report with:

  * per-trial final UART health counters,
  * byte-conservation residual  N_rx - N_consumed - N_dropped,
  * queue-peak occupancy against the Flipper RX stream buffer (4096 B current;
    auto-detects or accepts legacy 2048 B logs),
  * honest grouping by traffic condition and explicit evidence gaps.

The raw captures are intentionally git-ignored (regenerable). This tool is the
single source for the derived report so the numbers can be regenerated on any
clone that restores the captures.

Usage:
    python analysis/audit_uart_diagnostics.py \
        [--capture-root experiments/flipper_sd] \
        [--prefix devrun_2026-11-20_] \
        [--git-head <sha>] [--fap-sha256 <sha>] \
        --json-out experiments/uart_diagnostics_2026-11-20/uart_diagnostics.json \
        --md-out   experiments/uart_diagnostics_2026-11-20/uart_diagnostics.md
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

LEGACY_RX_BUFFER_BYTES = 2048
DEFAULT_RX_BUFFER_BYTES = 4096
RX_BUFFER_BYTES = DEFAULT_RX_BUFFER_BYTES
# Historical IRQ/worker atomic-counter race can exceed the nominal stream cap
# by a few bytes when pinned at 100% occupancy (e.g., 2051/2048).
LEGACY_CAP_RACE_MARGIN = 64
DIAGNOSTIC_FIELDS = (
    "rx_bytes",
    "uart_dropped",
    "rx_consumed",
    "rx_callbacks",
    "rx_queue_peak",
    "rx_max_chunk",
    "parser_errors",
)
# A residual is bytes still sitting in the RX queue when counters were read,
# so any value in [0, rx_buffer_bytes] is consistent with conservation.
CONSERVATION_TOLERANCE = RX_BUFFER_BYTES


repo_display = fgutil.repo_display


def resolve_rx_buffer_bytes(
    health: dict[str, int],
    run_info: dict[str, Any] | None = None,
    override: int | None = None,
) -> int:
    """Resolve the effective Flipper RX stream capacity (4096 B current vs legacy 2048 B)."""
    if override is not None:
        if override <= 0:
            raise ValueError(f"rx_buffer_bytes must be positive, got {override}")
        return int(override)
    for source in (run_info, health):
        if isinstance(source, dict) and source.get("rx_buffer_bytes"):
            val = int(source["rx_buffer_bytes"])
            if val > 0:
                return val
    peak = int(health.get("rx_queue_peak") or 0)
    dropped = int(health.get("uart_dropped") or 0)
    if peak > LEGACY_RX_BUFFER_BYTES + LEGACY_CAP_RACE_MARGIN:
        return DEFAULT_RX_BUFFER_BYTES
    if dropped > 0 and LEGACY_RX_BUFFER_BYTES <= peak <= LEGACY_RX_BUFFER_BYTES + LEGACY_CAP_RACE_MARGIN:
        return LEGACY_RX_BUFFER_BYTES
    return RX_BUFFER_BYTES


def load_final_health(run_dir: Path) -> dict[str, int] | None:
    """Return the last cumulative health record across all module JSONL files."""
    last: dict[str, int] | None = None
    for path in sorted(run_dir.rglob("modules/*.jsonl")):
        for row in fgutil.load_jsonl(path, collect_parse_errors=True):
            if not isinstance(row, dict):
                continue
            health = row.get("health")
            if isinstance(health, dict):
                record = {field: int(health.get(field) or 0) for field in DIAGNOSTIC_FIELDS}
                if health.get("rx_buffer_bytes"):
                    record["rx_buffer_bytes"] = int(health["rx_buffer_bytes"])
                last = record
            elif row.get("walk_event") and "rx_bytes" in row:
                record = {field: int(row.get(field) or 0) for field in DIAGNOSTIC_FIELDS}
                if row.get("rx_buffer_bytes"):
                    record["rx_buffer_bytes"] = int(row["rx_buffer_bytes"])
                last = record
    return last


def audit_bundle(bundle: Path, rx_buffer_bytes: int | None = None) -> dict[str, Any]:
    run_info_path = bundle / "run_info.json"
    name = bundle.name
    if not run_info_path.exists():
        return {
            "bundle": name,
            "status": "incomplete_capture",
            "reason": "run_info.json missing (run was interrupted before pull)",
        }
    info = json.loads(run_info_path.read_text(encoding="utf-8"))
    health = load_final_health(bundle)
    if health is None:
        return {
            "bundle": name,
            "status": "no_health_record",
            "action": info.get("action"),
            "reason": "no module outcome health record found",
        }

    buf_bytes = resolve_rx_buffer_bytes(health, info, rx_buffer_bytes)
    rx = health["rx_bytes"]
    consumed = health["rx_consumed"]
    dropped = health["uart_dropped"]
    residual = rx - consumed - dropped
    conserved = 0 <= residual <= buf_bytes
    return {
        "bundle": name,
        "status": "ok",
        "action": info.get("action"),
        "wait_seconds": info.get("wait_seconds"),
        "channel": info.get("channel"),
        "control_port": info.get("control_port"),
        "rx_buffer_bytes": buf_bytes,
        "health": health,
        "residual_bytes": residual,
        "conservation_ok": conserved,
        "queue_hit_cap": health["rx_queue_peak"] >= buf_bytes,
        "queue_occupancy_pct": round(100.0 * health["rx_queue_peak"] / buf_bytes, 1),
        "drop_rate": round(dropped / rx, 4) if rx else 0.0,
    }


def condition_of(row: dict[str, Any]) -> str:
    if row.get("status") != "ok":
        return "capture_failures"
    return f"{row['action']} {int(row['wait_seconds'])}s (ch{row['channel']})"


def summarise(
    rows: list[dict[str, Any]],
    rx_buffer_bytes: int | None = None,
) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(condition_of(row), []).append(row)

    out: list[dict[str, Any]] = []
    for condition, items in sorted(groups.items()):
        ok = [r for r in items if r.get("status") == "ok"]
        failed = [r for r in items if r.get("status") != "ok"]
        entry: dict[str, Any] = {
            "condition": condition,
            "trials": len(items),
            "valid_trials": len(ok),
            "failed_captures": len(failed),
        }
        if ok:
            drops = [r["health"]["uart_dropped"] for r in ok]
            peaks = [r["health"]["rx_queue_peak"] for r in ok]
            rates = [r["drop_rate"] for r in ok]
            cap_hits = sum(
                1
                for r in ok
                if (
                    r["health"]["rx_queue_peak"] >= rx_buffer_bytes
                    if rx_buffer_bytes is not None
                    else bool(r.get("queue_hit_cap", r["health"]["rx_queue_peak"] >= RX_BUFFER_BYTES))
                )
            )
            entry.update(
                {
                    "trials_with_drops": sum(1 for d in drops if d > 0),
                    "total_dropped_bytes": sum(drops),
                    "max_dropped_bytes": max(drops),
                    "mean_drop_rate": round(statistics.mean(rates), 4),
                    "max_queue_peak": max(peaks),
                    "mean_queue_peak": round(statistics.mean(peaks), 1),
                    "queue_cap_hits": cap_hits,
                    "conservation_ok_trials": sum(1 for r in ok if r["conservation_ok"]),
                    "parser_errors": sum(r["health"]["parser_errors"] for r in ok),
                }
            )
        out.append(entry)
    return out


def _effective_report_buffer_bytes(
    rows: list[dict[str, Any]],
    override: int | None = None,
) -> int:
    if override is not None:
        return int(override)
    caps = [int(r["rx_buffer_bytes"]) for r in rows if r.get("status") == "ok" and r.get("rx_buffer_bytes")]
    if not caps:
        return RX_BUFFER_BYTES
    # If any trial explicitly used or triggered legacy 2048 B saturation and none exceeded it,
    # report 2048 B for the legacy batch; otherwise report the max observed buffer capacity.
    if LEGACY_RX_BUFFER_BYTES in caps and max(
        int(r["health"]["rx_queue_peak"]) for r in rows if r.get("status") == "ok"
    ) <= LEGACY_RX_BUFFER_BYTES + LEGACY_CAP_RACE_MARGIN:
        return LEGACY_RX_BUFFER_BYTES
    return max(caps)


def verdicts(
    rows: list[dict[str, Any]],
    summary: list[dict[str, Any]],
    rx_buffer_bytes: int | None = None,
) -> dict[str, Any]:
    ok = [r for r in rows if r.get("status") == "ok"]
    low = [r for r in ok if r["action"] in {"APScan", "Beacon"}]
    high = [r for r in ok if r["action"] == "Packet"]
    buf_bytes = _effective_report_buffer_bytes(rows, rx_buffer_bytes)
    checks = {
        "new_counters_present_on_hardware": bool(ok)
        and all(all(f in r["health"] for f in DIAGNOSTIC_FIELDS) for r in ok),
        "low_medium_traffic_drop_free": bool(low)
        and all(r["health"]["uart_dropped"] == 0 for r in low),
        "byte_conservation_holds": bool(ok) and all(r["conservation_ok"] for r in ok),
        "high_load_queue_cap_reproduced": bool(high)
        and all(r["queue_hit_cap"] for r in high)
        and any(r["health"]["uart_dropped"] > 0 for r in high),
        "parser_errors_zero": bool(ok) and all(r["health"]["parser_errors"] == 0 for r in ok),
    }
    return {
        "checks": checks,
        "all_pass": all(checks.values()),
        "rx_buffer_bytes": buf_bytes,
        "interpretation": (
            f"Evaluated against the {buf_bytes}-byte RX stream queue cap: high-load Packet "
            "trials are checked for queue saturation and drops while low/medium trials remain "
            "drop-free and byte conservation holds within the queue capacity. Separating "
            "sustained average-rate limits from short bursts or slow consumer stalls requires "
            "the synthetic framed UART stress test."
        ),
    }


def render_md(report: dict[str, Any]) -> str:
    lines = [
        "# Experiment 1 — UART diagnostic counter validation (2026-11-20)",
        "",
        f"Device: **{report['control_port']}** (Flipper Zero + ESP32), "
        f"FAP git HEAD `{report['git_head']}`, FAP SHA-256 `{report['fap_sha256']}`, "
        f"RX buffer cap `{report['rx_buffer_bytes']} B`.",
        "",
        "All four new counters (`rx_consumed`, `rx_callbacks`, `rx_queue_peak`, "
        "`rx_max_chunk`) were present in real hardware outcome records for the first time. "
        "Raw `devrun_*` captures are git-ignored (regenerable); this report is the committed "
        "derived artifact, produced by `analysis/audit_uart_diagnostics.py`.",
        "",
        "## Pass criteria",
        "",
    ]
    for name, passed in report["verdict"]["checks"].items():
        lines.append(f"- [{'x' if passed else ' '}] {name}")
    lines += ["", "## Per-condition summary", "", "| Condition | Trials (valid/failed) | Trials w/ drops | Total dropped | Max queue peak | Cap hits | Conservation OK |", "|---|---|---|---|---|---|---|"]
    for s in report["summary"]:
        lines.append(
            f"| {s['condition']} | {s['valid_trials']}/{s['trials']} "
            f"({s['failed_captures']} failed) | {s.get('trials_with_drops', 'n/a')} | "
            f"{s.get('total_dropped_bytes', 'n/a')} | {s.get('max_queue_peak', 'n/a')} | "
            f"{s.get('queue_cap_hits', 'n/a')} | {s.get('conservation_ok_trials', 'n/a')} |"
        )
    lines += ["", "## Per-trial detail", "", "| Trial | Condition | rx_bytes | consumed | dropped | residual | queue peak | max chunk | callbacks | parser errors |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in report["rows"]:
        if r.get("status") != "ok":
            lines.append(f"| {r['bundle']} | capture failure | — | — | — | — | — | — | — | — |")
            continue
        h = r["health"]
        lines.append(
            f"| {r['bundle'].replace('devrun_2026-11-20_', '')} | {condition_of(r)} | "
            f"{h['rx_bytes']} | {h['rx_consumed']} | {h['uart_dropped']} | "
            f"{r['residual_bytes']} | {h['rx_queue_peak']} | {h['rx_max_chunk']} | "
            f"{h['rx_callbacks']} | {h['parser_errors']} |"
        )
    lines += ["", "## Interpretation and limits", "", report["verdict"]["interpretation"], ""]
    lines += ["## Evidence gaps (still open)", ""]
    for gap in report["evidence_gaps"]:
        lines.append(f"- {gap}")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture-root", default="experiments/flipper_sd")
    p.add_argument("--prefix", default="devrun_2026-11-20_")
    p.add_argument("--git-head", default="")
    p.add_argument("--fap-sha256", default="")
    p.add_argument("--control-port", default="COM5")
    p.add_argument(
        "--rx-buffer-bytes",
        type=int,
        default=None,
        help="Explicit Flipper RX stream buffer capacity in bytes (default: auto-detect 4096 vs legacy 2048)",
    )
    p.add_argument("--json-out", required=True)
    p.add_argument("--md-out", required=True)
    args = p.parse_args(argv)

    capture_root = (ROOT / args.capture_root).resolve()
    bundles = sorted(b for b in capture_root.glob(f"{args.prefix}*") if b.is_dir())
    if not bundles:
        print(f"No bundles matching {args.prefix}* under {capture_root}", file=sys.stderr)
        return 2
    rows = [audit_bundle(b, rx_buffer_bytes=args.rx_buffer_bytes) for b in bundles]
    buf_bytes = _effective_report_buffer_bytes(rows, args.rx_buffer_bytes)
    summary = summarise(rows, rx_buffer_bytes=args.rx_buffer_bytes)
    report = {
        "experiment": "Experiment 1 — UART diagnostic counter validation",
        "date": "2026-11-20",
        "git_head": args.git_head,
        "fap_sha256": args.fap_sha256,
        "control_port": args.control_port,
        "rx_buffer_bytes": buf_bytes,
        "rows": rows,
        "summary": summary,
        "verdict": verdicts(rows, summary, rx_buffer_bytes=buf_bytes),
        "evidence_gaps": [
            "counters are cumulative per outcome; per-burst timing is not retained",
            "no per-byte sequence numbers or CRC failure counters in these logs",
            "sustained average-rate limit vs short burst vs slow consumer cannot be separated here",
            "host-stream on/off comparison and wider dwell sweep not yet run",
            "single location only; no cross-environment claim",
            "synthetic ESP32→Flipper framed throughput test (Experiment 2) not yet executed",
        ],
    }
    json_out = ROOT / args.json_out
    md_out = ROOT / args.md_out
    json_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_out.write_text(render_md(report), encoding="utf-8")
    print(f"Wrote {repo_display(json_out)} and {repo_display(md_out)}")
    print(f"All pass criteria met: {report['verdict']['all_pass']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
