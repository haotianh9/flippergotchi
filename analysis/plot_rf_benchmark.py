#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Render dependency-free SVG figures from rf-bench-v1 manifests.

Two modes:
  * ``runs``   — one point per run (optionally with a per-run error-bar field,
                 e.g. rssi_mad), ordered by a numeric or lexicographic x field.
  * ``groups`` — aggregate runs by a condition field, plotting the median with
                 MAD error bars and min/max whiskers.

Input is sanitized manifests under experiments/sdr_integration/rf_benchmark/.
Output SVG + JSON sidecar contain only derived statistics, never raw IQ/log/PCAP
payloads. This is a first-pass review figure, not a publication plot.

Examples:
    python analysis/plot_rf_benchmark.py <manifest_dir> --experiment E05 \
        --metric rssi_median --mode runs --x-field repeat --yerr-field rssi_mad \
        --title "Fig. 2 - S2 E05 RSSI" --svg-out fig2.svg --json-out fig2.json

    python analysis/plot_rf_benchmark.py <manifest_dir> --experiment E15 \
        --metric passband_mean_code --mode groups --x-field gain_index \
        --title "Fig. 5 - S2 E15 gain response" --svg-out fig5.svg --json-out fig5.json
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

DEFAULT_COLOR = "#1f77b4"
GRID_COLOR = "#e0e0e0"
TEXT_COLOR = "#222222"
MUTED_COLOR = "#555555"


def _field_value(manifest: dict[str, Any], field: str) -> Any:
    """Look up a field in conditions, timestamps or metrics (in that order)."""
    for section in ("conditions", "timestamps", "metrics"):
        if field in manifest.get(section, {}):
            return manifest[section][field]
    return None


def _sort_key(value: Any) -> tuple[int, float | str]:
    """Sort numeric values numerically and non-numeric values lexicographically."""
    if isinstance(value, bool) or value is None:
        return (1, str(value))
    if isinstance(value, (int, float)):
        return (0, float(value))
    return (1, str(value))


def build_points(
    manifests: list[dict[str, Any]],
    experiment_id: str,
    metric: str,
    mode: str,
    x_field: str,
    yerr_field: str | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Return (points, warnings) for the requested figure.

    Each point has: x (raw value), label (str), y (median), mad, low, high,
    yerr (optional per-run error), count, run_ids.
    """
    selected = [m for m in manifests if m["experiment_id"] == experiment_id]
    warnings: list[str] = []
    if not selected:
        return [], [f"no manifests for experiment {experiment_id}"]

    points: list[dict[str, Any]] = []
    if mode == "runs":
        for manifest in selected:
            if metric not in manifest["metrics"]:
                continue
            x = _field_value(manifest, x_field)
            if x is None:
                warnings.append(f"{manifest['run_id']}: missing x field {x_field!r}")
                continue
            y = float(manifest["metrics"][metric])
            yerr = None
            if yerr_field:
                raw = _field_value(manifest, yerr_field)
                if raw is None:
                    warnings.append(f"{manifest['run_id']}: missing yerr field {yerr_field!r}")
                else:
                    yerr = float(raw)
            points.append(
                {
                    "x": x,
                    "label": str(x),
                    "y": y,
                    "mad": 0.0,
                    "low": y - yerr if yerr is not None else None,
                    "high": y + yerr if yerr is not None else None,
                    "yerr": yerr,
                    "count": 1,
                    "run_ids": [manifest["run_id"]],
                }
            )
    elif mode == "groups":
        groups: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        for manifest in selected:
            if metric not in manifest["metrics"]:
                continue
            x = _field_value(manifest, x_field)
            if x is None:
                warnings.append(f"{manifest['run_id']}: missing x field {x_field!r}")
                continue
            groups[x].append(manifest)
        for x, runs in groups.items():
            values = [float(run["metrics"][metric]) for run in runs]
            stats = schema.summarize(values)
            points.append(
                {
                    "x": x,
                    "label": str(x),
                    "y": stats["median"],
                    "mad": stats["mad"],
                    "low": stats["min"],
                    "high": stats["max"],
                    "yerr": None,
                    "count": stats["count"],
                    "run_ids": [run["run_id"] for run in runs],
                }
            )
    else:
        raise ValueError(f"unsupported mode: {mode!r}")

    points.sort(key=lambda p: _sort_key(p["x"]))
    if not points:
        warnings.append(f"no points with metric {metric!r}")
    return points, warnings


def _nice_bounds(values: list[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 1.0
    low, high = min(values), max(values)
    if high == low:
        pad = max(abs(high) * 0.1, 1.0)
        return low - pad, high + pad
    pad = (high - low) * 0.12
    return low - pad, high + pad


def render_svg(
    points: list[dict[str, Any]],
    title: str,
    x_label: str,
    y_label: str,
    metric: str,
) -> str:
    width, height = 900, 440
    left, right, top, bottom = 84, 36, 68, 86
    plot_w = width - left - right
    plot_h = height - top - bottom
    esc = html.escape

    header = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{left}" y="28" font-family="sans-serif" font-size="17" '
        f'font-weight="bold" fill="{TEXT_COLOR}">{esc(title)}</text>',
        f'<text x="{left}" y="48" font-family="sans-serif" font-size="12" '
        f'fill="{MUTED_COLOR}">metric: {esc(metric)} | n={len(points)} points | '
        f"uncalibrated, descriptive only</text>",
    ]
    if not points:
        header.append(
            f'<text x="{left}" y="{top + 40}" font-family="sans-serif" font-size="14" '
            f'fill="{TEXT_COLOR}">No data for this figure</text></svg>'
        )
        return "\n".join(header)

    y_values: list[float] = [p["y"] for p in points]
    for p in points:
        for key in ("low", "high"):
            if p[key] is not None:
                y_values.append(float(p[key]))
    low, high = _nice_bounds(y_values)

    def y_of(value: float) -> float:
        return top + plot_h - (value - low) * plot_h / (high - low)

    def x_of(index: int) -> float:
        if len(points) == 1:
            return left + plot_w / 2
        return left + index * plot_w / (len(points) - 1)

    parts = list(header)
    for tick in range(6):
        value = low + (high - low) * tick / 5
        ty = y_of(value)
        parts.append(
            f'<line x1="{left}" y1="{ty:.1f}" x2="{width - right}" y2="{ty:.1f}" '
            f'stroke="{GRID_COLOR}" stroke-width="1"/>'
            f'<text x="{left - 8}" y="{ty + 4:.1f}" text-anchor="end" '
            f'font-family="sans-serif" font-size="11" fill="{TEXT_COLOR}">{value:.4g}</text>'
        )
    parts.append(
        f'<text x="{left + plot_w / 2:.1f}" y="{height - 18}" text-anchor="middle" '
        f'font-family="sans-serif" font-size="12" fill="{TEXT_COLOR}">{esc(x_label)}</text>'
    )
    parts.append(
        f'<text x="20" y="{top + plot_h / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 20 {top + plot_h / 2:.1f})" font-family="sans-serif" '
        f'font-size="12" fill="{TEXT_COLOR}">{esc(y_label)}</text>'
    )

    for index, point in enumerate(points):
        px = x_of(index)
        py = y_of(point["y"])
        parts.append(
            f'<text x="{px:.1f}" y="{height - bottom + 20}" text-anchor="middle" '
            f'font-family="sans-serif" font-size="11" fill="{TEXT_COLOR}">'
            f'{esc(point["label"])}</text>'
        )
        # min/max whisker (group mode) or per-run error bar (runs mode)
        if point["low"] is not None and point["high"] is not None:
            y_low = y_of(float(point["low"]))
            y_high = y_of(float(point["high"]))
            parts.append(
                f'<line x1="{px:.1f}" y1="{y_low:.1f}" x2="{px:.1f}" y2="{y_high:.1f}" '
                f'stroke="{MUTED_COLOR}" stroke-width="1"/>'
                f'<line x1="{px - 5:.1f}" y1="{y_low:.1f}" x2="{px + 5:.1f}" y2="{y_low:.1f}" '
                f'stroke="{MUTED_COLOR}" stroke-width="1"/>'
                f'<line x1="{px - 5:.1f}" y1="{y_high:.1f}" x2="{px + 5:.1f}" y2="{y_high:.1f}" '
                f'stroke="{MUTED_COLOR}" stroke-width="1"/>'
            )
        mad = float(point["mad"])
        if mad > 0:
            y_mad_low = y_of(point["y"] - mad)
            y_mad_high = y_of(point["y"] + mad)
            parts.append(
                f'<line x1="{px:.1f}" y1="{y_mad_low:.1f}" x2="{px:.1f}" y2="{y_mad_high:.1f}" '
                f'stroke="{DEFAULT_COLOR}" stroke-width="3"/>'
            )
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.5" fill="{DEFAULT_COLOR}"/>')

    parts.append("</svg>")
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest_dir", help="directory containing rf-bench-v1 *.json manifests")
    parser.add_argument("--experiment", required=True, help="experiment_id, e.g. E05")
    parser.add_argument("--metric", required=True, help="numeric metric key")
    parser.add_argument("--mode", choices=("runs", "groups"), default="groups")
    parser.add_argument("--x-field", required=True, help="field in conditions/timestamps/metrics")
    parser.add_argument("--yerr-field", default=None, help="per-run error-bar field (runs mode)")
    parser.add_argument("--title", default=None)
    parser.add_argument("--x-label", default=None)
    parser.add_argument("--y-label", default=None)
    parser.add_argument("--svg-out", required=True)
    parser.add_argument("--json-out", required=True)
    args = parser.parse_args(argv)

    manifests = schema.load_manifests(args.manifest_dir)
    points, warnings = build_points(
        manifests, args.experiment, args.metric, args.mode, args.x_field, args.yerr_field
    )
    title = args.title or f"{args.experiment} - {args.metric}"
    svg = render_svg(points, title, args.x_label or args.x_field, args.y_label or args.metric, args.metric)
    payload = {
        "schema": "rf-bench-figure-v1",
        "experiment_id": args.experiment,
        "metric": args.metric,
        "mode": args.mode,
        "x_field": args.x_field,
        "yerr_field": args.yerr_field,
        "title": title,
        "points": points,
        "warnings": warnings,
    }
    svg_path = Path(args.svg_out)
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    svg_path.write_text(svg + "\n", encoding="utf-8")
    json_path = Path(args.json_out)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {svg_path} and {json_path} ({len(points)} points, {len(warnings)} warnings)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
