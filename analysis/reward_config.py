# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Single Python-side source of truth for scheduler reward constants.

The C firmware remains authoritative; `tools/check_reward_parity.py` verifies
that these numbers still match `app_config.h` and `channel_scheduler.c`.
Analysis scripts must import from here instead of redefining the constants.
"""

from __future__ import annotations

# Shipped v0.8 information-gain scheduler.
EXPLORATION_BONUS_X100 = 400
THROUGHPUT_IN_REWARD_PCT = 0
DISCOVERY_PER_S_X100 = 1000
REFINEMENT_PER_S_X100 = 400
DIVERSITY_PER_S_X100 = 60
COVERAGE_PER_S_X100 = 25

SHIPPED = {
    "FLIPPERGOTCHI_SCHEDULER_EXPLORATION_BONUS_X100": EXPLORATION_BONUS_X100,
    "FLIPPERGOTCHI_SCHEDULER_THROUGHPUT_IN_REWARD_PCT": THROUGHPUT_IN_REWARD_PCT,
    "discovery_per_s_x100": DISCOVERY_PER_S_X100,
    "refinement_per_s_x100": REFINEMENT_PER_S_X100,
    "diversity_per_s_x100": DIVERSITY_PER_S_X100,
    "coverage_per_s_x100": COVERAGE_PER_S_X100,
}

# Superseded v1 formula, only for reproducing the retained 2026-06 windows.
LEGACY_V1_YIELD_WEIGHTS = {
    "beacons": 100, "probes": 100, "mgmt": 60, "ctrl": 40,
    "data": 100, "eapol": 150, "unique": 20,
}
LEGACY_V1_NOVELTY_WEIGHTS = {
    "new_in_session": 225, "new_in_window": 100, "aps_seen": 25,
}
LEGACY_V1_RSSI_SCALE = 0.5
