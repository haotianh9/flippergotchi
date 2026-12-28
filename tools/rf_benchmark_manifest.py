# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Shared manifest schema for the S2/S3 RF characterization campaign.

One JSON manifest per run. Manifests are sanitized: they keep configuration,
provenance and derived metrics, but never raw IQ/log/PCAP payloads. Raw evidence
stays outside Git under docs/evidence_policy.md.
"""

from __future__ import annotations

import json
import math
import statistics
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "rf-bench-v1"
BOARDS = ("S2", "S3")
TRANSPORTS = ("usb", "flipper")
REQUIRED_TOP = (
    "schema", "run_id", "experiment_id", "board", "chip", "firmware",
    "transport", "source", "conditions", "timestamps", "metrics",
    "failures", "raw_evidence",
)


def new_manifest(
    run_id: str,
    experiment_id: str,
    board: str,
    chip: str,
    firmware: dict[str, Any],
    transport: str,
    source: dict[str, Any],
    conditions: dict[str, Any],
    timestamps: dict[str, Any],
    metrics: dict[str, Any],
    raw_evidence: dict[str, Any] | None = None,
    failures: list[str] | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """Build a validated manifest dict. Raises ValueError on bad input."""
    manifest: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "run_id": run_id,
        "experiment_id": experiment_id,
        "board": board,
        "chip": chip,
        "firmware": dict(firmware),
        "transport": transport,
        "source": dict(source),
        "conditions": dict(conditions),
        "timestamps": dict(timestamps),
        "metrics": dict(metrics),
        "failures": list(failures or []),
        "raw_evidence": dict(raw_evidence or {"available": False, "location": None}),
        "notes": notes,
    }
    errors = validate_manifest(manifest)
    if errors:
        raise ValueError("; ".join(errors))
    return manifest


def validate_manifest(manifest: dict[str, Any]) -> list[str]:
    """Return a list of validation errors; empty list means valid."""
    errors: list[str] = []
    for key in REQUIRED_TOP:
        if key not in manifest:
            errors.append(f"missing field: {key}")
    if manifest.get("schema") != SCHEMA_VERSION:
        errors.append(f"unsupported schema: {manifest.get('schema')!r}")
    if manifest.get("board") not in BOARDS:
        errors.append(f"board must be one of {BOARDS}")
    if manifest.get("transport") not in TRANSPORTS:
        errors.append(f"transport must be one of {TRANSPORTS}")
    for key in ("firmware", "source", "conditions", "timestamps", "metrics", "raw_evidence"):
        if key in manifest and not isinstance(manifest[key], dict):
            errors.append(f"{key} must be an object")
    for key in ("failures",):
        if key in manifest and not isinstance(manifest[key], list):
            errors.append(f"{key} must be a list")
    for key, value in manifest.get("metrics", {}).items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            errors.append(f"metric {key!r} must be numeric")
        elif isinstance(value, float) and not math.isfinite(value):
            errors.append(f"metric {key!r} must be finite")
    return errors


def load_manifests(directory: str | Path) -> list[dict[str, Any]]:
    """Load every *.json manifest in a directory (non-recursive)."""
    root = Path(directory)
    if not root.is_dir():
        raise NotADirectoryError(str(root))
    manifests: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema") != SCHEMA_VERSION:
            # Analysis outputs and unrelated JSON can live beside manifests.
            continue
        errors = validate_manifest(data)
        if errors:
            raise ValueError(f"{path.name}: {'; '.join(errors)}")
        manifests.append(data)
    return manifests


def summarize(values: list[float]) -> dict[str, float | int]:
    """Dependency-free robust summary: count, median, MAD, min, max, mean."""
    if not values:
        return {"count": 0, "median": 0.0, "mad": 0.0, "min": 0.0, "max": 0.0, "mean": 0.0}
    ordered = sorted(float(v) for v in values)
    median = statistics.median(ordered)
    return {
        "count": len(ordered),
        "median": median,
        "mad": statistics.median([abs(v - median) for v in ordered]),
        "min": ordered[0],
        "max": ordered[-1],
        "mean": statistics.fmean(ordered),
    }


def condition_key(manifest: dict[str, Any], fields: list[str]) -> str:
    """Stable string key for a group of conditions, e.g. channel + distance."""
    parts: list[str] = []
    for field in fields:
        value = manifest.get("conditions", {}).get(field, "-")
        parts.append(f"{field}={value}")
    return "|".join(parts)
