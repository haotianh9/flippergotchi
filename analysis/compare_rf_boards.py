#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Compare paired S2/S3 RF benchmark conditions and draw a dependency-free SVG.

Pairs are formed by identical experiment_id + condition key. Only conditions with
at least one run per board are compared; unpaired conditions are reported but not
used for a delta. The SVG is a first-pass figure for review, not a publication plot.

Usage:
    python analysis/compare_rf_boards.py <manifest_dir> \
        --metric rssi_dbm --json-out compare.json --svg-out compare.svg
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import rf_benchmark_manifest as schema  # noqa: E402


def paired_rows(
    manifests: list[dict[str, Any]], metric: str, condition_fields: list[str]
) -> tuple[list[dict[str, Any]], list[str]]:
    groups: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for manifest in manifests:
        key = (manifest["experiment_id"], schema.condition_key(manifest, condition_fields))
        groups[key][manifest["board"]].append(manifest)

    rows: list[dict[str, Any]] = []
    unpaired: list[str] = []
    for (experiment_id, conditions), by_board in sorted(groups.items()):
        s2 = [run["metrics"][metric] for run in by_board.get("S2", []) if metric in run["metrics"]]
        s3 = [run["metrics"][metric] for run in by_board.get("S3", []) if metric in run["metrics"]]
        if not s2 or not s3:
            unpaired.append(f"{experiment_id}|{conditions}")
            continue
        s2_stats = schema.summarize(s2)
        s3_stats = schema.summarize(s3)
        deltas = [float(s3_value) - float(s2_value) for s2_value in s2 for s3_value in s3]
        rows.append(
            {
                "experiment_id": experiment_id,
                "conditions": conditions,
                "metric": metric,
                "s2": s2_stats,
                "s3": s3_stats,
                "delta_s3_minus_s2": schema.summarize(deltas),
                "run_ids": {
                    "S2": [run["run_id"] for run in by_board["S2"]],
                    "S3": [run["run_id"] for run in by_board["S3"]],
                },
            }
        )
    return rows, unpaired


def render_svg(rows: list[dict[str, Any]], metric: str) -> str:
    width, height, left, right, top, bottom = 900, 420, 70, 30, 50, 90
    plot_w = width - left - right
    plot_h = height - top - bottom
    if not rows:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}"><rect width="100%" height="100%" fill="white"/>'
            f'<text x="20" y="40" fill="#111">No paired S2/S3 conditions for {html.escape(metric)}</text></svg>'
        )
    all_values = [value for row in rows for value in (row["s2"]["median"], row["s3"]["median"])]
    low, high = min(all_values), max(all_values)
    if high == low:
        high = low + 1.0

    def x(index: int) -> float:
        return left + (index + 0.5) * plot_w / len(rows)

    def y(value: float) -> float:
        return top + plot_h - (value - low) * plot_h / (high - low)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{left}" y="26" font-family="sans-serif" font-size="16" fill="#111">'
        f'S2 vs S3 — {html.escape(metric)} (paired medians)</text>',
    ]
    for tick in range(5):
        value = low + (high - low) * tick / 4
        ty = y(value)
        parts.append(
            f'<line x1="{left}" y1="{ty:.1f}" x2="{width-right}" y2="{ty:.1f}" '
            f'stroke="#ddd" stroke-width="1"/>'
            f'<text x="{left-8}" y="{ty+4:.1f}" text-anchor="end" font-family="sans-serif" '
            f'font-size="11" fill="#333">{value:.3g}</text>'
        )
    for index, row in enumerate(rows):
        label = html.escape(row["conditions"].replace("|", " "))
        px = x(index)
        parts.append(
            f'<text x="{px:.1f}" y="{height-bottom+16}" text-anchor="end" transform="rotate(-35 {px:.1f} {height-bottom+16})" '
            f'font-family="sans-serif" font-size="10" fill="#333">{label}</text>'
        )
    for series, color in (("s2", "#1f77b4"), ("s3", "#d62728")):
        coords = [(x(index), y(row[series]["median"])) for index, row in enumerate(rows)]
        points = " ".join(f"{px:.1f},{py:.1f}" for px, py in coords)
        parts.append(
            f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2"/>'
        )
        for px, py in coords:
            parts.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3" fill="{color}"/>'
            )
    parts += [
        f'<rect x="{left}" y="{height-40}" width="14" height="14" fill="#1f77b4"/>',
        f'<text x="{left+20}" y="{height-28}" font-family="sans-serif" font-size="12" fill="#111">S2</text>',
        f'<rect x="{left+70}" y="{height-40}" width="14" height="14" fill="#d62728"/>',
        f'<text x="{left+90}" y="{height-28}" font-family="sans-serif" font-size="12" fill="#111">S3</text>',
        "</svg>",
    ]
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest_dir")
    parser.add_argument("--metric", default="rssi_dbm")
    parser.add_argument("--condition-fields", default="channel,distance_m,antenna")
    parser.add_argument("--json-out", required=True)
    parser.add_argument("--svg-out", required=True)
    args = parser.parse_args(argv)

    manifests = schema.load_manifests(args.manifest_dir)
    fields = [field.strip() for field in args.condition_fields.split(",") if field.strip()]
    rows, unpaired = paired_rows(manifests, args.metric, fields)
    payload = {
        "schema": "rf-bench-compare-v1",
        "metric": args.metric,
        "condition_fields": fields,
        "paired_conditions": rows,
        "unpaired_conditions": unpaired,
    }
    json_path = Path(args.json_out)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    svg_path = Path(args.svg_out)
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    svg_path.write_text(render_svg(rows, args.metric) + "\n", encoding="utf-8")
    print(f"Wrote {json_path} and {svg_path} ({len(rows)} paired, {len(unpaired)} unpaired)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
