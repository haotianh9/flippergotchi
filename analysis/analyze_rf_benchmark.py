#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Aggregate RF benchmark manifests into sanitized per-condition statistics.

Dependency-free and offline. Input is a directory of rf-bench-v1 manifests
created under experiments/sdr_integration/rf_benchmark/. Output JSON and Markdown
contain only run IDs, configuration, derived statistics and failure counts —
never raw IQ, logs or PCAP payloads.

Usage:
    python analysis/analyze_rf_benchmark.py <manifest_dir> \
        --metric rssi_dbm --json-out summary.json --md-out summary.md
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import rf_benchmark_manifest as schema  # noqa: E402


def group_stats(
    manifests: list[dict[str, Any]],
    metric: str,
    condition_fields: list[str],
) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for manifest in manifests:
        groups[
            (
                manifest["experiment_id"],
                manifest["board"],
                schema.condition_key(manifest, condition_fields),
            )
        ].append(manifest)

    rows: list[dict[str, Any]] = []
    for (experiment_id, board, conditions), runs in sorted(groups.items()):
        values = [run["metrics"][metric] for run in runs if metric in run["metrics"]]
        summary = schema.summarize(values)
        rows.append(
            {
                "experiment_id": experiment_id,
                "board": board,
                "conditions": conditions,
                "metric": metric,
                "statistics": summary,
                "run_ids": [run["run_id"] for run in runs],
                "failure_runs": [run["run_id"] for run in runs if run.get("failures")],
                "transports": sorted({run["transport"] for run in runs}),
            }
        )
    return rows


def render_markdown(rows: list[dict[str, Any]], manifests: list[dict[str, Any]]) -> str:
    lines = [
        "# RF benchmark — per-condition summary",
        "",
        f"Manifests: {len(manifests)}. Conditions: {len(rows)}.",
        "",
        "| Experiment | Board | Conditions | n | median | MAD | min | max | failed runs |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        stats = row["statistics"]
        lines.append(
            "| {experiment_id} | {board} | {conditions} | {count} | {median:.3g} | {mad:.3g} | "
            "{min:.3g} | {max:.3g} | {failures} |".format(
                experiment_id=row["experiment_id"],
                board=row["board"],
                conditions=row["conditions"].replace("|", " "),
                count=stats["count"],
                median=stats["median"],
                mad=stats["mad"],
                min=stats["min"],
                max=stats["max"],
                failures=len(row["failure_runs"]),
            )
        )
    lines += [
        "",
        "Statistics are descriptive only. Use the paired comparison report for "
        "S2/S3 differences; keep raw values in the run manifests.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest_dir", help="directory containing rf-bench-v1 *.json manifests")
    parser.add_argument("--metric", default="rssi_dbm", help="numeric metric to summarize")
    parser.add_argument("--condition-fields", default="channel,distance_m,antenna")
    parser.add_argument("--json-out", required=True)
    parser.add_argument("--md-out", required=True)
    args = parser.parse_args(argv)

    manifests = schema.load_manifests(args.manifest_dir)
    fields = [field.strip() for field in args.condition_fields.split(",") if field.strip()]
    rows = group_stats(manifests, args.metric, fields)
    payload = {
        "schema": "rf-bench-summary-v1",
        "manifest_count": len(manifests),
        "metric": args.metric,
        "condition_fields": fields,
        "rows": rows,
    }
    json_path = Path(args.json_out)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path = Path(args.md_out)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(render_markdown(rows, manifests), encoding="utf-8")
    print(f"Wrote {json_path} and {md_path} ({len(rows)} condition groups)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
