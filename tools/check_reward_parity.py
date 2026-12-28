#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Verify analysis/reward_config.py still matches the shipped C scheduler."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import reward_config as rc  # noqa: E402

APP_CONFIG = ROOT / "firmware" / "flipper_app" / "services" / "app_config.h"
SCHEDULER = ROOT / "firmware" / "flipper_app" / "services" / "channel_scheduler.c"

MACROS = {
    "FLIPPERGOTCHI_SCHEDULER_EXPLORATION_BONUS_X100": rc.EXPLORATION_BONUS_X100,
    "FLIPPERGOTCHI_SCHEDULER_THROUGHPUT_IN_REWARD_PCT": rc.THROUGHPUT_IN_REWARD_PCT,
}
FORMULAS = [
    ("discovery", r"\((\d+)U \* window->new_in_session\)", rc.DISCOVERY_PER_S_X100),
    ("refinement", r"\((\d+)U \* refinement_count\)", rc.REFINEMENT_PER_S_X100),
    ("diversity", r"\((\d+)U \* \(window->unique_transmitter_count", rc.DIVERSITY_PER_S_X100),
    ("coverage", r"\((\d+)U \* window->aps_seen\)", rc.COVERAGE_PER_S_X100),
]


def main() -> int:
    problems: list[str] = []
    header = APP_CONFIG.read_text(encoding="utf-8")
    for name, expected in MACROS.items():
        match = re.search(rf"#define\s+{name}\s+\((\d+)U\)", header)
        if not match:
            problems.append(f"{APP_CONFIG.name}: {name} not found")
        elif int(match.group(1)) != expected:
            problems.append(f"{name}: C={match.group(1)} Python={expected}")

    source = SCHEDULER.read_text(encoding="utf-8")
    for label, pattern, expected in FORMULAS:
        match = re.search(pattern, source)
        if not match:
            problems.append(f"{SCHEDULER.name}: {label} term not found")
        elif int(match.group(1)) != expected:
            problems.append(f"{label}: C={match.group(1)} Python={expected}")

    if problems:
        print("reward parity FAILED; update analysis/reward_config.py deliberately:")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print(f"reward parity OK ({len(MACROS)} config macros, {len(FORMULAS)} score terms)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
