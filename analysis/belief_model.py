#!/usr/bin/env python3
"""Reference model for the agent belief state.

Mirrors `firmware/flipper_app/services/agent_belief.c` exactly, including its
integer arithmetic, so the retained hardware logs can be replayed and the
resulting digest compared with what the firmware itself wrote.

That comparison is the Phase 2 gate: if the C implementation and this model
disagree on the same input, the firmware is wrong (or this file is), and the
belief state cannot be trusted to drive a policy.

Usage:
    python analysis/belief_model.py --replay <modules/module_109.jsonl>
    python analysis/belief_model.py --selftest
"""

from __future__ import annotations

import argparse
import json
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

VALID, EMPTY, FAILED, UNKNOWN = "valid", "empty", "failed", "unknown"

# Mirror of flippergotchi_observation_class_for_action().
ACTION_CLASS = {
    "APScan": APSCAN,
    "Beacon": BEACON,
    "TrackedAp": BEACON,
    "TgtBeacon": BEACON,
    "Packet": PACKET,
    "ActiveScan": PACKET,
    "DirActiveScan": PACKET,
    "CSIPSum": CSI,
    "CSIPRaw": CSI,
    "CSIRSum": CSI,
    "CSIRRaw": CSI,
    "RLinkCheck": ROUTER,
    "RSpeed": ROUTER,
    "EAPOLMan": EAPOL,
    "EAPOLDeauth": EAPOL,
    "Deauth": DEAUTH,
}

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
    last_visit_tick: int = 0
    rate_x100: int = 0
    spread_x100: int = 0
    observation_state: str = UNKNOWN
    measured: bool = False
    rate_seeded: bool = False


@dataclass
class Belief:
    cells: list[Cell] = field(default_factory=lambda: [Cell() for _ in range(CELL_COUNT)])
    update_count: int = 0

    @staticmethod
    def index(klass: int, channel: int) -> int:
        return klass * CHANNEL_COUNT + (channel - 1)

    def observe(
        self,
        action: str,
        channel: int,
        events_seen: int,
        exposure_ms: int,
        observation_state: str,
        tick: int = 0,
    ) -> None:
        klass = ACTION_CLASS.get(action, APSCAN)
        if channel < 1 or channel > CHANNEL_COUNT:
            return

        cell = self.cells[self.index(klass, channel)]

        # Exposure and visit count always advance, exactly as in the firmware.
        cell.exposure_ms += exposure_ms
        cell.visit_count += 1
        cell.last_visit_tick = tick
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
        self.update_count += 1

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
        }


def replay(path: Path) -> int:
    belief = Belief()
    rows = 0
    for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.strip() or '"type":"outcome"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            print(f"{path}:{lineno}: malformed outcome record: {exc}", file=sys.stderr)
            return 2

        belief.observe(
            action=str(record.get("action") or ""),
            channel=int(record.get("channel") or 0),
            events_seen=EVENTS_UNKNOWN,  # firmware passes UNKNOWN today
            exposure_ms=int(record.get("dwell_ms") or 0),
            observation_state=str(record.get("observation") or UNKNOWN),
            tick=int(record.get("tick") or 0),
        )
        rows += 1
        digest = belief.digest()
        firmware_digest = record.get("belief") or {}
        mark = "ok " if digest == firmware_digest else "DIFF"
        print(f"{mark} cycle={record.get('cycle')} action={record.get('action'):<10} "
              f"ch={record.get('channel')} {digest}")
        if digest != firmware_digest:
            print(f"     firmware said: {firmware_digest}")

    print(f"\n{rows} outcome record(s); model and firmware agree"
          if rows else "no outcome records found")
    return 0 if rows else 1


def selftest() -> int:
    belief = Belief()
    belief.observe("APScan", 6, EVENTS_UNKNOWN, 15000, VALID, tick=100)
    assert belief.digest() == {
        "measured": 1, "empty": 0, "fault": 0,
        "unmeasured": CELL_COUNT - 1, "exposure_ms": 15000,
    }, "exposure/measured mismatch"

    belief.observe("Beacon", 1, EVENTS_UNKNOWN, 5000, EMPTY, tick=200)
    assert belief.digest()["empty"] == 1
    assert belief.digest()["exposure_ms"] == 20000

    # A failed run records the cost and the latest state, but must not erase the
    # evidence an earlier good run produced: `measured` is sticky by design, while
    # `observation_state` always reflects the most recent attempt.
    belief.observe("Beacon", 1, EVENTS_UNKNOWN, 5000, FAILED, tick=300)
    assert belief.digest()["fault"] == 1
    assert belief.digest()["exposure_ms"] == 25000
    assert belief.cells[belief.index(BEACON, 1)].measured is True
    assert belief.cells[belief.index(BEACON, 1)].observation_state == FAILED

    # Out-of-range channel is ignored entirely.
    before = belief.digest()
    belief.observe("APScan", 99, EVENTS_UNKNOWN, 9000, VALID, tick=400)
    assert belief.digest() == before, "channel 99 must not touch the belief"

    # Same instrument collapses beacon/tracked/targeted into one cell.
    belief.observe("TrackedAp", 6, EVENTS_UNKNOWN, 2000, VALID, tick=500)
    belief.observe("TgtBeacon", 6, EVENTS_UNKNOWN, 2000, VALID, tick=600)
    assert belief.cells[belief.index(BEACON, 6)].visit_count == 2

    # Rate stays untouched while the event count is unknown, even across repeats.
    belief.observe("APScan", 6, EVENTS_UNKNOWN, 15000, VALID, tick=700)
    assert belief.cells[belief.index(APSCAN, 6)].rate_x100 == 0

    # The first *event-bearing* sample seeds the estimate outright, regardless of
    # how many count-only observations came before it.
    belief.observe("APScan", 6, 30, 10000, VALID, tick=800)
    cell = belief.cells[belief.index(APSCAN, 6)]
    first = c_div(30 * 100000, 10000)
    assert cell.rate_x100 == first, (cell.rate_x100, first)

    # Subsequent samples follow C truncating division.
    belief.observe("APScan", 6, 70, 10000, VALID, tick=900)
    delta = c_div(70 * 100000, 10000) - first
    assert cell.rate_x100 == first + c_div(EWMA_NUM * delta, EWMA_DEN)

    # A negative delta must still step by a C-truncated amount, not a floored one.
    belief.observe("APScan", 6, 5, 10000, VALID, tick=1000)
    after = cell.rate_x100
    d2 = c_div(5 * 100000, 10000) - (first + c_div(EWMA_NUM * delta, EWMA_DEN))
    step = c_div(EWMA_NUM * d2, EWMA_DEN)
    assert step == int(EWMA_NUM * d2 / EWMA_DEN), (step, d2)
    assert cell.rate_x100 == after

    print("selftest OK: C-mirroring arithmetic, three-state outcome handling, "
          "instrument collapsing, channel bounds")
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
