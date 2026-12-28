#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Run repeated Packet Sniffer experiments and collect a grouped Lesson 19 bundle."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
RUNNER = REPO_ROOT / "tools" / "run_flippergotchi_action.py"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=5, help="Number of repeated packet runs")
    parser.add_argument("--wait-seconds", type=int, default=12, help="Per-run wait time")
    parser.add_argument(
        "--label",
        default="same_location",
        help="Short label for the grouped repeatability experiment",
    )
    parser.add_argument(
        "--out-root",
        type=Path,
        default=REPO_ROOT / "experiments" / "flipper_sd" / "supplemental" / "lesson_19",
        help="Directory that will receive the grouped experiment bundle",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    out_dir = (args.out_root / f"repeatability_{timestamp}_{args.label}").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest: list[dict[str, object]] = []
    for index in range(1, args.count + 1):
        cmd = [
            sys.executable,
            str(RUNNER),
            "--action",
            "Packet",
            "--wait-seconds",
            str(args.wait_seconds),
            "--destination-root",
            str(out_dir / f"run_{index:02d}"),
        ]
        subprocess.run(cmd, check=True, cwd=str(REPO_ROOT))
        manifest.append(
            {
                "run_index": index,
                "action": "Packet",
                "wait_seconds": args.wait_seconds,
                "output_dir": f"run_{index:02d}",
            }
        )

    (out_dir / "repeatability_manifest.json").write_text(
        json.dumps(
            {
                "label": args.label,
                "count": args.count,
                "wait_seconds": args.wait_seconds,
                "runs": manifest,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Wrote repeatability bundle to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
