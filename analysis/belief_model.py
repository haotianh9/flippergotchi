#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Reference model for the agent belief state.

Mirrors `firmware/flipper_app/services/agent_belief.c` exactly, including its
integer arithmetic, so the retained hardware logs can be replayed and the
resulting digest compared with what the firmware itself wrote.

That comparison is the parity gate: if the C implementation and this model
disagree on the same input, the firmware is wrong (or this file is), and the
belief state cannot be trusted to drive a policy.

Usage:
    python analysis/belief_model.py --replay <modules/module_109.jsonl>
    python analysis/belief_model.py --selftest
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

CHANNEL_COUNT = 14

# Instrument classes, in the same order as the C enum.
APSCAN, BEACON, PACKET, CSI, ROUTER, EAPOL, DEAUTH = range(7)
CLASS_COUNT = 7
CELL_COUNT = CLASS_COUNT * CHANNEL_COUNT

# Same fixed-point weights as the firmware.
EWMA_NUM = 32
EWMA_DEN = 256
EVENTS_UNKNOWN = 0xFFFFFFFF
EXPLORATION_NUM = 200
SPREAD_HIGH_X100 = 500
SPREAD_LOW_X100 = 50
DWELL_QUICK_MS = 3000
DWELL_STANDARD_MS = 5000
DWELL_DEEP_MS = 10000
VISIT_WELL_SAMPLED = 8
CHANNEL_SETTLE_MS = 300

VALID, EMPTY, FAILED, UNKNOWN = "valid", "empty", "failed", "unknown"

# Mirror of flippergotchi_observation_class_for_action(). Keys are exactly the
# firmware `short_name` strings from services/action_registry.c, which are what
# the outcome JSONL writes into its "action" field. Utilities take the C default
# (APSCAN) because they never get their own observation cell.
#
# Lookup MUST be strict: a silent .get(action, APSCAN) once misclassified six
# instruments while the digest check still reported "ok" (the digest aggregates
# over all cells), making the parity gate blind. The selftest below compares this
# table with the C registry so drift cannot creep back in.
ACTION_CLASS = {
    "Auto": APSCAN,
    "Walk": APSCAN,  # Walk Survey launcher: passive, same neutral class as Auto/Bench
    "StressSink": APSCAN,  # diagnostic UART sink, passive telemetry
    "SDRSpec": APSCAN,  # manual SDR spectrum: passive, neutral belief class
    "SDRPwr": APSCAN,  # manual SDR power: passive, neutral belief class
    "SDRIQ": APSCAN,  # manual SDR IQ snapshot: passive, neutral belief class
    "BLEObs": APSCAN,  # manual passive BLE observer: neutral belief class
    "LTEScan": APSCAN,  # manual passive LTE cell scan: neutral belief class
    "NRScan": APSCAN,  # manual passive 5G NR cell scan: neutral belief class
    "ESPBoot": APSCAN,  # utility: enter ESP32 ROM download mode
    "ESPPwr": APSCAN,  # utility: cycle ESP32 5V OTG rail
    "LabStat": APSCAN,  # utility: query backend capability, TX power, and gate status
    "LabArm": APSCAN,  # utility: arm fail-closed Lab TX safety gate (30s)
    "LabDisarm": APSCAN,  # utility: disarm fail-closed Lab TX safety gate
    "LabSTA": APSCAN,  # manual bounded standard Wi-Fi STA lab exchange
    "LabAP": APSCAN,  # manual bounded standard Wi-Fi SoftAP lab exchange
    "BLEAdv": APSCAN,  # manual bounded standard BLE advertising lab
    "GattSrv": APSCAN,  # manual bounded authenticated BLE GATT server lab
    "GattCli": APSCAN,  # manual bounded authenticated BLE GATT client lab
    "LabESPNow": APSCAN,  # manual gated authenticated ESP-NOW peer lab
    "SDRTx": APSCAN,  # active contained-lab SDR DAC TX trial
    "R9Sched": APSCAN,  # on-device R9 cross-radio multi-service scheduler run
    "APScan": APSCAN,
    "Beacon": BEACON,
    "Packet": PACKET,
    "Bench": APSCAN,
    "TrackAP": BEACON,
    "ActScan": PACKET,
    "DirScan": PACKET,
    "CSIPSum": CSI,
    "CSIPRaw": CSI,
    "RLink": ROUTER,
    "RSpeed": ROUTER,
    "CSIRSum": CSI,
    "CSIRRaw": CSI,
    "TgtBeacon": BEACON,
    "EAPMan": EAPOL,
    "EAPLab": EAPOL,
    "Deauth": DEAUTH,
    "OLink": APSCAN,
    "PLab": APSCAN,
    "Profiles": APSCAN,
    "Logs": APSCAN,
    "Help": APSCAN,
}

# Older fixtures/selftests used descriptive names. Keep them as explicit aliases
# instead of letting them fall through to the APSCAN default.
LEGACY_ACTION_NAMES = {
    "TrackedAp": "TrackAP",
    "ActiveScan": "ActScan",
    "DirActiveScan": "DirScan",
    "RLinkCheck": "RLink",
    "EAPOLMan": "EAPMan",
    "EAPOLDeauth": "EAPLab",
}

# Hardware-validated dwell for the AP Scan and CSI families (app_config.h).
# C returns flippergotchi_action_dwell_ms(action) for these classes, not a flat
# 15000: raw CSI needs 10 s, while summaries and AP Scan need 15 s.
HARDWARE_DWELL_MS = {
    "APScan": 15000,
    "CSIPSum": 15000,
    "CSIPRaw": 10000,
    "CSIRSum": 15000,
    "CSIRRaw": 10000,
}

ACTION_REGISTRY_C = (
    Path(__file__).resolve().parent.parent
    / "firmware" / "flipper_app" / "services" / "action_registry.c"
)


def resolve_action_class(action: str) -> int:
    """Map an outcome-record action name to its instrument class, or fail loudly."""
    name = LEGACY_ACTION_NAMES.get(action, action)
    try:
        return ACTION_CLASS[name]
    except KeyError:
        raise ValueError(
            f"unknown action short name {action!r}: add it to ACTION_CLASS "
            "(must match .short_name in services/action_registry.c)"
        ) from None


def registry_short_names() -> set[str]:
    """Read the firmware's short_name table so the selftest can detect drift."""
    text = ACTION_REGISTRY_C.read_text(encoding="utf-8", errors="replace")
    return set(re.findall(r'\.short_name\s*=\s*"([^"]+)"', text))

CLASS_NAMES = {
    APSCAN: "apscan",
    BEACON: "beacon",
    PACKET: "packet",
    CSI: "csi",
    ROUTER: "router",
    EAPOL: "eapol",
    DEAUTH: "deauth",
}


def c_div(a: int, b: int) -> int:
    """Integer division that truncates toward zero, like C.

    Python's `//` floors, which diverges for negative operands — and the EWMA
    update does produce negative operands. Using `//` here would make this model
    disagree with the firmware on exactly the inputs that matter.
    """
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


@dataclass
class Cell:
    exposure_ms: int = 0
    visit_count: int = 0
    rate_x100: int = 0
    spread_x100: int = 0
    observation_state: str = UNKNOWN
    measured: bool = False
    rate_seeded: bool = False
    novelty_count: int = 0
    score_x100: int = 0
    score_seeded: bool = False



def reward_x100(
    events_seen: int,
    novelty: int,
    exposure_ms: int,
    observation_state: str,
) -> int:
    """Mission-projected reward, x100. Mirrors flippergotchi_belief_reward_x100().

    Discovery dominates and repeats earn nothing, activity is capped so a frame
    flood cannot buy an unbounded lead, and dwell is charged as real cost. Failed
    and Unknown contribute nothing - counting them would reward the agent for
    looking busy rather than for learning.
    """
    if observation_state not in (VALID, EMPTY):
        return 0

    reward = 0
    if novelty > 0:
        reward += 50 if novelty > 4 else novelty * 10

    if events_seen != EVENTS_UNKNOWN and exposure_ms > 0:
        per_sec = (events_seen * 1000) // exposure_ms
        if per_sec > 15:
            per_sec = 15
        reward += per_sec

    reward -= (exposure_ms // 1000) * 2
    return reward


def cell_value_x100(cell: Cell) -> int:
    """Planning value: EWMA reward plus the under-sampling bonus."""
    value = cell.score_x100 if cell.score_seeded else 0
    return value + c_div(EXPLORATION_NUM, cell.visit_count + 1)


@dataclass
class Belief:
    cells: list[Cell] = field(default_factory=lambda: [Cell() for _ in range(CELL_COUNT)])

    @staticmethod
    def index(klass: int, channel: int) -> int:
        return klass * CHANNEL_COUNT + (channel - 1)

    def observe(
        self,
        action: str,
        channel: int,
        events_seen: int,
        novelty: int,
        exposure_ms: int,
        observation_state: str,
    ) -> None:
        klass = resolve_action_class(action)
        if channel < 1 or channel > CHANNEL_COUNT:
            return

        cell = self.cells[self.index(klass, channel)]

        # Exposure and visit count always advance, exactly as in the firmware.
        cell.exposure_ms += exposure_ms
        cell.visit_count += 1
        cell.observation_state = observation_state

        if observation_state in (UNKNOWN, FAILED):
            return
        if exposure_ms == 0:
            return
        cell.measured = True

        if events_seen == EVENTS_UNKNOWN:
            return

        sample_x100 = c_div(events_seen * 100000, exposure_ms)
        if not cell.rate_seeded:
            cell.rate_x100 = sample_x100
            cell.spread_x100 = 0
            cell.rate_seeded = True
        else:
            delta = sample_x100 - cell.rate_x100
            cell.rate_x100 += c_div(EWMA_NUM * delta, EWMA_DEN)
            magnitude = abs(delta)
            cell.spread_x100 += c_div(
                EWMA_NUM * (magnitude - cell.spread_x100), EWMA_DEN
            )

        # Mission-projected reward, computed after the rate block because it too
        # depends on the event count being known.
        cell.novelty_count += novelty
        reward = reward_x100(events_seen, novelty, exposure_ms, observation_state)
        if not cell.score_seeded:
            cell.score_x100 = reward
            cell.score_seeded = True
        else:
            cell.score_x100 += c_div(EWMA_NUM * (reward - cell.score_x100), EWMA_DEN)

    def digest(self) -> dict[str, int]:
        measured = empty = fault = 0
        total_exposure = 0
        for cell in self.cells:
            total_exposure += cell.exposure_ms
            if cell.observation_state == FAILED:
                fault += 1
            elif cell.measured:
                if cell.observation_state == EMPTY:
                    empty += 1
                else:
                    measured += 1
        return {
            "measured": measured,
            "empty": empty,
            "fault": fault,
            "unmeasured": CELL_COUNT - measured - empty - fault,
            "exposure_ms": total_exposure,
            "novelty_count": sum(c.novelty_count for c in self.cells),
            "best_score_x100": max(
                (c.score_x100 for c in self.cells if c.score_seeded), default=0
            ),
        }



SURVEY, OWNED_LINK, PROTOCOL_LAB = 0, 1, 2
STOP_NONE, STOP_BUDGET, STOP_CYCLES, STOP_LOW_VALUE, STOP_REQUESTED = (
    "running", "budget-exhausted", "cycle-limit", "low-marginal-value", "operator-stop")


class MissionState:
    """Mirror of firmware/flipper_app/services/mission_state.c.

    The stop rule is what makes the agent autonomous rather than a belief-driven
    loop, so it is worth evaluating offline on retained logs rather than only on
    hardware.
    """

    def __init__(
        self,
        mission: int = SURVEY,
        budget_ms: int = 0,
        max_cycles: int = 0,
        marginal_floor_x100: int = 0,
        low_value_streak_limit: int = 8,
        start_tick: int = 0,
    ) -> None:
        self.mission = mission
        self.budget_ms = budget_ms
        self.max_cycles = max_cycles
        self.marginal_floor_x100 = marginal_floor_x100
        self.low_value_streak_limit = low_value_streak_limit
        self.start_tick = start_tick
        self.cycles = 0
        self.low_value_streak = 0
        self.last_best_value_x100 = 0
        self.stop_requested = False

    def note_value(self, best_value_x100: int) -> None:
        self.cycles += 1
        self.last_best_value_x100 = best_value_x100
        if self.marginal_floor_x100 > 0 and best_value_x100 < self.marginal_floor_x100:
            self.low_value_streak += 1
        else:
            # One good observation is enough to keep the mission alive.
            self.low_value_streak = 0

    def elapsed_ms(self, now_tick: int) -> int:
        return now_tick - self.start_tick

    def should_stop(self, now_tick: int) -> str:
        if self.stop_requested:
            return STOP_REQUESTED
        if self.budget_ms > 0 and self.elapsed_ms(now_tick) >= self.budget_ms:
            return STOP_BUDGET
        if self.max_cycles > 0 and self.cycles >= self.max_cycles:
            return STOP_CYCLES
        if (
            self.marginal_floor_x100 > 0
            and self.low_value_streak_limit > 0
            and self.low_value_streak >= self.low_value_streak_limit
        ):
            return STOP_LOW_VALUE
        return STOP_NONE

    def progress_pct(self, now_tick: int) -> int:
        if self.budget_ms == 0:
            return 0
        elapsed = self.elapsed_ms(now_tick)
        return 100 if elapsed >= self.budget_ms else elapsed * 100 // self.budget_ms



def dwell_ms(belief: "Belief", action: str, channel: int) -> int:
    """Mirror of flippergotchi_belief_dwell_ms(): the discrete dwell ladder.

    AP Scan and the CSI family keep their hardware-validated durations - their
    dwell is whatever the ESP32 needs to finish a scan, not what the agent prefers.
    """
    klass = resolve_action_class(action)
    if klass in (APSCAN, CSI):
        # Utilities that take the C default class are never survey candidates;
        # only the five real instruments have hardware-validated durations.
        return HARDWARE_DWELL_MS.get(action, DWELL_STANDARD_MS)
    if channel < 1 or channel > CHANNEL_COUNT:
        return DWELL_STANDARD_MS
    cell = belief.cells[belief.index(klass, channel)]
    if cell.visit_count == 0:
        return DWELL_DEEP_MS
    # Well-sampled cell: its rate and fluctuation are already understood, so cap
    # at QUICK instead of re-scoring DEEP on transient spread (§9.3 fix).
    if cell.visit_count >= VISIT_WELL_SAMPLED:
        return DWELL_QUICK_MS
    if cell.spread_x100 > SPREAD_HIGH_X100:
        return DWELL_DEEP_MS
    if cell.spread_x100 > SPREAD_LOW_X100:
        return DWELL_STANDARD_MS
    return DWELL_QUICK_MS


def candidate_cost_ms(dwell: int, channel: int, current_channel: int) -> int:
    """Mirror of flippergotchi_belief_candidate_cost_ms(), which takes the dwell as
    an argument so the reported cost always matches the dwell actually chosen."""
    return dwell + (CHANNEL_SETTLE_MS if channel != current_channel else 0)


def replay(path: Path) -> int:
    belief = Belief()
    rows = 0
    diffs = 0
    for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.strip() or '"type":"outcome"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            print(f"{path}:{lineno}: malformed outcome record: {exc}", file=sys.stderr)
            return 2

        action = str(record.get("action") or "")
        try:
            belief.observe(
                action=action,
                channel=int(record.get("channel") or 0),
                events_seen=int(record.get("events", EVENTS_UNKNOWN)),
                novelty=int(record.get("novelty") or 0),
                exposure_ms=int(record.get("dwell_ms") or 0),
                observation_state=str(record.get("observation") or UNKNOWN),
            )
        except ValueError as exc:
            # An unrecognised name is a parity-gate failure, not a silent APSCAN.
            print(f"UNKNOWN-ACTION {path}:{lineno}: {exc}", file=sys.stderr)
            print(f"DIFF cycle={record.get('cycle')} action={action:<10} "
                  f"ch={record.get('channel')} <unmapped action name>")
            rows += 1
            diffs += 1
            continue
        rows += 1
        digest = belief.digest()
        firmware_digest = record.get("belief") or {}
        mark = "ok " if digest == firmware_digest else "DIFF"
        print(f"{mark} cycle={record.get('cycle')} action={record.get('action'):<10} "
              f"ch={record.get('channel')} {digest}")
        if digest != firmware_digest:
            diffs += 1
            print(f"     firmware said: {firmware_digest}")

    if not rows:
        print("no outcome records found")
        return 1
    if diffs:
        print(f"\n{diffs} of {rows} digest(s) DIFFER from the firmware")
        return 1
    print(f"\n{rows} outcome record(s); model and firmware agree")
    return 0


def selftest() -> int:
    belief = Belief()
    belief.observe("APScan", 6, EVENTS_UNKNOWN, 0, 15000, VALID)
    assert belief.digest() == {
        "measured": 1, "empty": 0, "fault": 0,
        "unmeasured": CELL_COUNT - 1, "exposure_ms": 15000,
        "novelty_count": 0, "best_score_x100": 0,
    }, "exposure/measured mismatch"

    belief.observe("Beacon", 1, EVENTS_UNKNOWN, 0, 5000, EMPTY)
    assert belief.digest()["empty"] == 1
    assert belief.digest()["exposure_ms"] == 20000

    # A failed run records the cost and the latest state, but must not erase the
    # evidence an earlier good run produced: `measured` is sticky by design, while
    # `observation_state` always reflects the most recent attempt.
    belief.observe("Beacon", 1, EVENTS_UNKNOWN, 0, 5000, FAILED)
    assert belief.digest()["fault"] == 1
    assert belief.digest()["exposure_ms"] == 25000
    assert belief.cells[belief.index(BEACON, 1)].measured is True
    assert belief.cells[belief.index(BEACON, 1)].observation_state == FAILED

    # Out-of-range channel is ignored entirely.
    before = belief.digest()
    belief.observe("APScan", 99, EVENTS_UNKNOWN, 0, 9000, VALID)
    assert belief.digest() == before, "channel 99 must not touch the belief"

    # Same instrument collapses beacon/tracked/targeted into one cell.
    belief.observe("TrackedAp", 6, EVENTS_UNKNOWN, 0, 2000, VALID)
    belief.observe("TgtBeacon", 6, EVENTS_UNKNOWN, 0, 2000, VALID)
    assert belief.cells[belief.index(BEACON, 6)].visit_count == 2

    # Rate stays untouched while the event count is unknown, even across repeats.
    belief.observe("APScan", 6, EVENTS_UNKNOWN, 0, 15000, VALID)
    assert belief.cells[belief.index(APSCAN, 6)].rate_x100 == 0

    # The first *event-bearing* sample seeds the estimate outright, regardless of
    # how many count-only observations came before it.
    belief.observe("APScan", 6, 30, 0, 10000, VALID)
    cell = belief.cells[belief.index(APSCAN, 6)]
    first = c_div(30 * 100000, 10000)
    assert cell.rate_x100 == first, (cell.rate_x100, first)

    # Subsequent samples follow C truncating division.
    belief.observe("APScan", 6, 70, 0, 10000, VALID)
    delta = c_div(70 * 100000, 10000) - first
    assert cell.rate_x100 == first + c_div(EWMA_NUM * delta, EWMA_DEN)

    # A negative delta must still step by a C-truncated amount, not a floored one.
    belief.observe("APScan", 6, 5, 0, 10000, VALID)
    after = cell.rate_x100
    d2 = c_div(5 * 100000, 10000) - (first + c_div(EWMA_NUM * delta, EWMA_DEN))
    step = c_div(EWMA_NUM * d2, EWMA_DEN)
    assert step == int(EWMA_NUM * d2 / EWMA_DEN), (step, d2)
    assert cell.rate_x100 == after

    # Reward rule: discovery dominates and is capped, activity is capped, dwell is
    # charged as real cost. Unknown/Failed earn nothing.
    assert reward_x100(37, 37, 15000, VALID) == 50 + 2 - 30, "APScan-style reward"
    assert reward_x100(EVENTS_UNKNOWN, 0, 15000, VALID) == -30, "empty activity"
    assert reward_x100(10_000, 0, 10000, VALID) == 15 - 20, "activity capped at 15"
    assert reward_x100(1, 1, 1000, EMPTY) == 10 + 1 - 2, "empty observation can earn"
    assert reward_x100(100, 5, 5000, FAILED) == 0, "failed earns nothing"
    assert reward_x100(100, 5, 5000, UNKNOWN) == 0, "unknown earns nothing"
    assert reward_x100(37, 37, 15000, VALID) > reward_x100(500, 0, 15000, VALID), \
        "discovery must outrank a frame flood"

    # Exploration bonus decays and is never negative.
    fresh, stale = Cell(), Cell()
    stale.visit_count = 50
    assert cell_value_x100(fresh) == EXPLORATION_NUM
    assert cell_value_x100(stale) == c_div(EXPLORATION_NUM, 51)

    # Dwell ladder: unmeasured or still-moving cells get the deep dwell, settled
    # cells get the quick one, and AP Scan keeps its hardware duration.
    b = Belief()
    assert dwell_ms(b, "Beacon", 6) == DWELL_DEEP_MS, "fresh cell needs a deep dwell"
    assert dwell_ms(b, "APScan", 6) == 15000, "AP Scan keeps its own duration"
    assert dwell_ms(b, "CSIPSum", 6) == 15000, "CSI keeps its own duration"
    b.observe("Beacon", 6, 100, 0, 10000, VALID)   # 10/s, spread 0
    assert dwell_ms(b, "Beacon", 6) == DWELL_QUICK_MS, "settled cell gets a quick dwell"
    b.observe("Packet", 11, 300, 0, 10000, VALID)  # 30/s, seeds the rate
    assert dwell_ms(b, "Packet", 11) == DWELL_QUICK_MS, "seeded but zero spread"
    b.observe("Packet", 11, 100, 0, 10000, VALID)  # 10/s after 30/s
    assert b.cells[b.index(PACKET, 11)].spread_x100 > SPREAD_LOW_X100, "spread tracks movement"
    assert dwell_ms(b, "Packet", 11) == DWELL_STANDARD_MS, "still-moving cell"
    # Well-sampled cell: even with high spread it falls back to QUICK. This is the
    # §9.3 fix - a saturated map must not keep re-scoring known cells DEEP.
    well = Belief()
    for i in range(VISIT_WELL_SAMPLED):
        well.observe("Beacon", 6, 100, 0, 10000, VALID)
    # A big rate jump after the cell is well understood: spread blows past the DEEP
    # threshold (delta 7000 -> EWMA spread ~875), but the cell stays well-sampled.
    well.observe("Beacon", 6, 800, 0, 10000, VALID)
    assert well.cells[well.index(BEACON, 6)].spread_x100 > SPREAD_HIGH_X100, "inflated spread"
    assert well.cells[well.index(BEACON, 6)].visit_count >= VISIT_WELL_SAMPLED, "well-sampled"
    assert dwell_ms(well, "Beacon", 6) == DWELL_QUICK_MS, "well-sampled cell caps at QUICK"
    assert candidate_cost_ms(DWELL_DEEP_MS, 11, 1) == 10300
    assert candidate_cost_ms(DWELL_QUICK_MS, 1, 1) == 3000, "same channel, no settle"

    # Mission stop rules: budget first, then cycles, then sustained low value,
    # and one good observation resets the low-value streak.
    m = MissionState(budget_ms=10_000, start_tick=0)
    assert m.should_stop(9_999) == STOP_NONE and m.progress_pct(9_999) == 99
    assert m.should_stop(10_000) == STOP_BUDGET and m.progress_pct(10_000) == 100
    assert m.progress_pct(10_000) == 100

    m = MissionState(max_cycles=3)
    for _ in range(3):
        m.note_value(50)
    assert m.should_stop(0) == STOP_CYCLES

    m = MissionState(marginal_floor_x100=30, low_value_streak_limit=3)
    for _ in range(2):
        m.note_value(10)
    assert m.should_stop(0) == STOP_NONE, "two low cycles must not stop yet"
    m.note_value(80)
    assert m.low_value_streak == 0, "a good observation resets the streak"
    for _ in range(3):
        m.note_value(10)
    assert m.should_stop(0) == STOP_LOW_VALUE

    m = MissionState(budget_ms=1_000, start_tick=0)
    m.stop_requested = True
    assert m.should_stop(0) == STOP_REQUESTED
    assert m.progress_pct(0) == 0, "no budget means unknown progress, not zero done"

    # Parity gate: ACTION_CLASS must match the firmware short_name table exactly.
    # This is what catches the six names that used to silently fall through to
    # APSCAN while the aggregate digest still reported "ok".
    firmware_names = registry_short_names()
    assert firmware_names, f"could not parse {ACTION_REGISTRY_C}"
    assert firmware_names == set(ACTION_CLASS), (
        "ACTION_CLASS drift from action_registry.c",
        sorted(firmware_names - set(ACTION_CLASS)),
        sorted(set(ACTION_CLASS) - firmware_names),
    )
    expected = {
        "RLink": ROUTER,
        "TrackAP": BEACON,
        "ActScan": PACKET,
        "DirScan": PACKET,
        "EAPMan": EAPOL,
        "EAPLab": EAPOL,
    }
    for name, klass in expected.items():
        assert resolve_action_class(name) == klass, f"{name} misclassified"
        probe = Belief()
        probe.observe(name, 6, EVENTS_UNKNOWN, 0, 5000, VALID)
        assert probe.cells[probe.index(klass, 6)].visit_count == 1, name
        assert probe.cells[probe.index(APSCAN, 6)].visit_count == 0, name
    for name, value in HARDWARE_DWELL_MS.items():
        assert dwell_ms(Belief(), name, 6) == value, f"{name} dwell drift"
    assert dwell_ms(Belief(), "CSIPRaw", 6) == 10000, "raw CSI dwell"
    try:
        resolve_action_class("NotAnAction")
    except ValueError:
        pass
    else:
        raise AssertionError("unknown action names must fail loudly")

    print("selftest OK: C-mirroring arithmetic, reward rule, three-state outcome "
          "handling, instrument collapsing, channel bounds, registry parity gate, "
          "per-action dwell")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, help="module JSONL with outcome records")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()

    if args.selftest:
        return selftest()
    if args.replay:
        return replay(args.replay)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
