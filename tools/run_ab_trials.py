#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Randomised multi-location A/B harness for the FlipperGotchi survey policy.

Arms
----
    adaptive -> action "Auto"   belief-driven survey policy
    baseline -> action "Bench"  v0.8 periodic scheduler (benchmark_mode)

The harness builds a balanced, seeded-randomised order of trials at ONE
location and runs them back-to-back through ``tools/run_flippergotchi_action.py``.
Randomising the order is the point: time-of-day traffic drift would otherwise
masquerade as a policy difference. Run this once per location, then aggregate
all manifests with ``analysis/analyze_ab_trials.py``.

Example
-------
    python tools/run_ab_trials.py --location "home-living-room" \
        --trials-per-arm 5 --budget-seconds 120 --seed 7

    python analysis/analyze_ab_trials.py experiments/ab_multilocation/ab_<ts>_home-living-room
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
import fgutil  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
RUN_TOOL = REPO_ROOT / "tools" / "run_flippergotchi_action.py"

ARMS = {"adaptive": "Auto", "baseline": "Bench"}
SAVED_RE = re.compile(r"Run saved to (.+)")
CONFIG_FILES = (
    "firmware/flipper_app/services/app_config.h",
    "firmware/flipper_app/services/action_registry.c",
    "firmware/flipper_app/services/auto_policy.c",
    "firmware/flipper_app/services/channel_scheduler.c",
)


def source_metadata() -> dict[str, str]:
    """Record what actually ran, without inventing firmware version details."""
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
    )
    digest = hashlib.sha256()
    for rel in CONFIG_FILES:
        path = ROOT / rel
        if path.is_file():
            digest.update(rel.encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
    return {
        "git_head": head.stdout.strip() if head.returncode == 0 else "unavailable",
        "config_sha256": digest.hexdigest(),
        "firmware_version": "not recorded by harness",
    }


def run_trial(
    arm: str,
    action: str,
    budget_seconds: float,
    control_port: str,
    destination_root: Path,
) -> dict:
    """Run one trial through the existing single-action launcher."""
    cmd = [
        sys.executable,
        str(RUN_TOOL),
        "--action",
        action,
        "--control-port",
        control_port,
        "--wait-seconds",
        str(budget_seconds),
        "--destination-root",
        str(destination_root),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    match = SAVED_RE.search(combined)
    run_dir = match.group(1).strip() if match else None
    return {
        "arm": arm,
        "action": action,
        "run_dir": run_dir,
        "returncode": proc.returncode,
        "error": None if run_dir else combined.strip()[-600:],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--trials-per-arm", type=int, default=5, help="trials per arm at this location")
    parser.add_argument("--budget-seconds", type=float, default=120.0, help="fixed wall-clock budget per trial")
    parser.add_argument("--location", required=True, help="human-readable location label")
    parser.add_argument("--seed", type=int, default=0, help="RNG seed for the randomised order")
    parser.add_argument("--control-port", default="COM5", help="Flipper control CDC port")
    parser.add_argument(
        "--destination-root",
        type=Path,
        default=REPO_ROOT / "experiments" / "ab_multilocation",
        help="where the ab_<ts>_<location> bundle is written",
    )
    args = parser.parse_args()

    if args.trials_per_arm < 1:
        raise SystemExit("--trials-per-arm must be >= 1")

    order = ["adaptive"] * args.trials_per_arm + ["baseline"] * args.trials_per_arm
    random.Random(args.seed).shuffle(order)

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    safe_location = re.sub(r"[^A-Za-z0-9_.-]+", "_", args.location).strip("_") or "location"
    ab_dir = args.destination_root / f"ab_{stamp}_{safe_location}"
    ab_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "schema_version": 1,
        "run_dir_style": "bundle-relative",
        "harness_version": 2,
        "comparison_scope": "end-to-end mode comparison (Auto vs Bench); algorithm-only isolation requires a firmware experiment policy",
        "control_port": args.control_port,
        "source": source_metadata(),
        "location": args.location,
        "budget_seconds": args.budget_seconds,
        "seed": args.seed,
        "trials_per_arm": args.trials_per_arm,
        "arms": ARMS,
        "order": order,
        "trials": [],
    }
    manifest_path = ab_dir / "manifest.json"

    print(f"A/B bundle : {ab_dir}")
    print(f"Location   : {args.location}")
    print(f"Budget     : {args.budget_seconds}s per trial")
    print(f"Seed       : {args.seed}")
    print(f"Order      : {' -> '.join(order)}")
    print()

    pair_counts = {"adaptive": 0, "baseline": 0}
    for index, arm in enumerate(order, start=1):
        action = ARMS[arm]
        print(f"[{index}/{len(order)}] {arm} ({action}) ...", flush=True)
        trial = run_trial(arm, action, args.budget_seconds, args.control_port, ab_dir)
        if trial["run_dir"]:
            trial["run_dir"] = fgutil.bundle_relative_run_dir(trial["run_dir"], ab_dir)
        trial["index"] = index
        pair_counts[arm] += 1
        trial["pair_id"] = pair_counts[arm]
        trial["started_at"] = datetime.now().isoformat(timespec="seconds")
        manifest["trials"].append(trial)
        if trial["run_dir"]:
            print(f"    saved -> {trial['run_dir']}")
        else:
            print(f"    FAILED (rc={trial['returncode']}): {trial['error']}")
        # Persist after every trial so a mid-run crash still leaves a usable manifest.
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    print()
    print(f"Manifest   : {manifest_path}")
    print("Next       : python analysis/analyze_ab_trials.py " + str(ab_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
