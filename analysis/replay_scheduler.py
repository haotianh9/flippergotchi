#!/usr/bin/env python3
"""Replay retained window data through the channel-scheduler policy.

The Flipper app's channel scheduler is C code that only runs on device, and this
machine has no host C compiler or ARM emulator, so this module carries a
line-by-line Python port of ``firmware/flipper_app/services/channel_scheduler.c``
to answer policy questions offline:

* how often did the on-device policy agree with its own replay (sanity check
  that the port is faithful)?
* how do two candidate policies differ on the same retained window sequence?
* what information gain and per-channel dwell allocation would each produce?

Limitations to keep in mind: the port's candidate set comes only from channels
that appear as window ``ch`` values, because the retained window records do not
list every channel the app observed. The real app also adds candidates from
telemetry via ``observe()``, so the port's unvisited pool drains faster than the
device's. For what the device actually did, read the on-device ``choice_reason``
tally, which this script prints directly from the logs rather than simulating.

Each function names the C routine it mirrors. The inline `# C line N` comments come from the
original 2026-06 transcription and are NOT maintained — use function names, not line numbers,
to check drift.

Usage
-----
    python analysis/replay_scheduler.py <pull_dir_or_jsonl> [--json-out out.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Mirrors FLIPPERGOTCHI_SCHEDULER_EXPLORATION_BONUS_X100 in app_config.h.
EXPLORATION_BONUS_X100 = 400

MAX_CHANNELS = 16
ARRAY_LEN = 15  # per-channel arrays are [15]; valid channels are 1..14


def valid_channel(channel: int) -> bool:
    """C line 6-8: channel > 0 && channel < 15."""
    return 0 < channel < 15


def count_of(n: int) -> int:
    return n


@dataclass
class ScoreBreakdown:
    """C lines 28-37: FlipperGotchiScoreBreakdown."""
    yield_x100: int = 0
    novelty_x100: int = 0
    rssi_x100: int = 0
    exploration_x100: int = 0
    coverage_x100: int = 0
    recent_penalty_x100: int = 0
    repeat_penalty_x100: int = 0
    total_x100: int = 0


@dataclass
class Scheduler:
    """C lines 39-54: FlipperGotchiChannelScheduler."""
    policy: str = "new"      # "old" = pre-Step-1 selection, "new" = current selection
    reward: str = "v2"       # "v1" = throughput-first, "v2" = information-gain

    channels: list[int] = field(default_factory=list)
    observations: dict[int, int] = field(default_factory=dict)
    visits: dict[int, int] = field(default_factory=dict)
    score_x100: dict[int, int] = field(default_factory=dict)
    last_score_x100: dict[int, int] = field(default_factory=dict)
    breakdown: dict[int, ScoreBreakdown] = field(default_factory=dict)
    spent_ms: dict[int, int] = field(default_factory=dict)

    current_index: int = 0
    previous_channel: int = 0
    decisions: int = 0
    dwell_ms: int = 5000
    last_choice_reason: str = "no-candidates"

    def _slot(self, table: dict[int, Any], channel: int, default):
        if channel not in table:
            table[channel] = default
        return table[channel]

    def init(self) -> None:  # C lines 68-75
        self.channels = []
        self.observations = {}
        self.visits = {}
        self.score_x100 = {}
        self.last_score_x100 = {}
        self.breakdown = {}
        self.spent_ms = {}
        self.current_index = 0
        self.dwell_ms = 5000
        self.last_choice_reason = "no-candidates"

    def add_candidate(self, channel: int) -> None:  # C lines 10-22
        if not valid_channel(channel):
            return
        if channel in self.channels:
            return
        if len(self.channels) < MAX_CHANNELS:
            self.channels.append(channel)

    def current(self) -> int:  # C lines 77-80
        if not self.channels:
            return 0
        return self.channels[self.current_index]

    def window_score(self, window: dict[str, Any]) -> ScoreBreakdown:  # C lines 24-66
        b = ScoreBreakdown()
        dwell_s = max(1, int(window.get("dwell_ms", 0)) // 1000)

        rssi_strength = 0
        rssi_mean = int(window.get("rssi_mean", 0))
        if rssi_mean < 0:
            rssi_strength = max(0, min(60, rssi_mean + 95))

        b.rssi_x100 = (rssi_strength * 100) // 60

        if self.reward == "v1":
            # Pre-Step-2: throughput-first composition.
            b.novelty_x100 = (
                225 * int(window.get("new_in_session", 0))
                + 100 * int(window.get("new_in_window", 0))
                + 25 * int(window.get("aps_seen", 0))
            ) // dwell_s
            b.yield_x100 = (
                100 * int(window.get("beacons", 0))
                + 100 * int(window.get("probes", 0))
                + 60 * int(window.get("mgmt_frames", 0))
                + 40 * int(window.get("ctrl_frames", 0))
                + 100 * int(window.get("data_frames", 0))
                + 150 * int(window.get("eapol", 0))
                + 20 * (int(window.get("unique_transmitter_count", 0))
                        + int(window.get("unique_receiver_count", 0)))
            ) // dwell_s
        else:
            # Current C: information-gain first; throughput contributes
            # FLIPPERGOTCHI_SCHEDULER_THROUGHPUT_IN_REWARD_PCT (currently 0U)
            # percent of the reward.
            new_in_window = int(window.get("new_in_window", 0))
            new_in_session = int(window.get("new_in_session", 0))
            refinement = max(0, new_in_window - new_in_session)
            b.discovery_x100 = (1000 * new_in_session) // dwell_s
            b.refinement_x100 = (400 * refinement) // dwell_s
            b.diversity_x100 = (
                60 * (int(window.get("unique_transmitter_count", 0))
                      + int(window.get("unique_receiver_count", 0)))
            ) // dwell_s
            b.coverage_info_x100 = (25 * int(window.get("aps_seen", 0))) // dwell_s
            b.novelty_x100 = (b.discovery_x100 + b.refinement_x100
                              + b.diversity_x100 + b.coverage_info_x100)
            # throughput at the historical weight, logged but excluded from the total
            b.yield_x100 = (
                100 * int(window.get("beacons", 0))
                + 100 * int(window.get("probes", 0))
                + 60 * int(window.get("mgmt_frames", 0))
                + 40 * int(window.get("ctrl_frames", 0))
                + 100 * int(window.get("data_frames", 0))
                + 150 * int(window.get("eapol", 0))
            ) // dwell_s

        b.repeat_penalty_x100 = (int(window.get("known_repeat", 0)) * 10) // dwell_s
        b.repeat_penalty_x100 += (int(window.get("fcs_fail_reported", 0)) * 5) // dwell_s

        channel = int(window.get("ch", 0))
        if valid_channel(channel):
            spent_s = self._slot(self.spent_ms, channel, 0) // 1000
            b.exploration_x100 = (150 - min(spent_s * 10, 150)) if spent_s < 15 else 0
            dwell_ms = int(window.get("dwell_ms", 0))
            b.coverage_x100 = 100 if self._slot(self.spent_ms, channel, 0) <= dwell_ms else 0
            b.recent_penalty_x100 = 100 if self.previous_channel == channel else 0

        total = b.novelty_x100 + (50 * b.rssi_x100) // 100
        total += b.exploration_x100 + b.coverage_x100
        penalties = b.recent_penalty_x100 + b.repeat_penalty_x100
        b.total_x100 = max(0, total - penalties)
        return b

    def record_window(self, window: dict[str, Any]) -> int:  # C lines 214-236
        channel = int(window.get("ch", 0))
        if not valid_channel(channel):
            return 0
        self.add_candidate(channel)
        breakdown = self.window_score(window)
        score = breakdown.total_x100
        old = self._slot(self.score_x100, channel, 0)
        self.last_score_x100[channel] = score
        self.breakdown[channel] = breakdown
        self.score_x100[channel] = ((old * 3) + score) // 4 if old else score
        self.spent_ms[channel] = self._slot(self.spent_ms, channel, 0) + int(
            window.get("dwell_ms", 0)
        )
        return score

    def mark_visit(self, channel: int) -> None:  # C lines 193-198
        if not valid_channel(channel) or channel >= ARRAY_LEN:
            return
        self.visits[channel] = self._slot(self.visits, channel, 0) + 1

    def next_channel(self) -> int:  # C lines 82-172
        if not self.channels:
            return 0

        self.decisions += 1
        self.previous_channel = self.current()

        # --- unvisited pass (C lines 88-110) ---
        best_unvisited_index: int | None = None
        best_unvisited_score = 0
        for i, channel in enumerate(self.channels):
            obs = self._slot(self.observations, channel, 0)
            visits = self._slot(self.visits, channel, 0)
            if visits == 0:
                s = (obs + 1000) if obs else 1
                if s >= best_unvisited_score:
                    best_unvisited_score = s
                    best_unvisited_index = i

        if best_unvisited_index is not None:
            self.current_index = best_unvisited_index
            self.last_choice_reason = "unvisited-observed"
        else:
            best_index = self.current_index
            best_score = 0
            lowest_spent_ms = min(
                self._slot(self.spent_ms, c, 0) for c in self.channels
            )

            # Old policy: every third decision rotated instead of scoring (C line 111).
            if self.policy == "old" and (self.decisions % 3) == 0:
                self.current_index = (self.current_index + 1) % len(self.channels)
                self.last_choice_reason = "coverage-rotation"
            else:
                for offset in range(1, len(self.channels) + 1):
                    index = (self.current_index + offset) % len(self.channels)
                    channel = self.channels[index]
                    obs = self._slot(self.observations, channel, 0)
                    visits = self._slot(self.visits, channel, 0)
                    score = self._slot(self.score_x100, channel, 0)
                    score += (obs * 25) // (visits + 1)
                    score += 150 if self._slot(self.spent_ms, channel, 0) <= lowest_spent_ms + 1000 else 0
                    if self.policy == "new":
                        score += EXPLORATION_BONUS_X100 // (visits + 1)
                    spent_penalty = (self._slot(self.spent_ms, channel, 0) // 1000) * 5
                    score = max(0, score - spent_penalty)
                    if (score > best_score) if self.policy == "new" else (score >= best_score):
                        best_score = score
                        best_index = index

                self.current_index = best_index
                self.last_choice_reason = "score-coverage"

        # --- dwell selection (C lines 155-169) ---
        channel = self.current()
        obs = self._slot(self.observations, channel, 0)
        visits = self._slot(self.visits, channel, 0)
        score = self._slot(self.score_x100, channel, 0)
        if visits == 0:
            self.dwell_ms = 5000
        elif score >= 750 or obs >= 8:
            self.dwell_ms = 10000
        elif score >= 250 or obs >= 3:
            self.dwell_ms = 5000
        else:
            self.dwell_ms = 3000

        return self.current()


def load_windows(paths: list[Path]) -> list[dict[str, Any]]:
    """Load window records from a pull dir or direct JSONL files."""
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted((p / "windows").glob("*.jsonl")))
            files.extend(sorted(p.rglob("*.jsonl")))
        elif p.is_file():
            files.append(p)
    seen: set[Path] = set()
    rows: list[dict[str, Any]] = []
    for f in files:
        if f in seen:
            continue
        seen.add(f)
        for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            # only genuine window records: module records and telemetry events
            # also carry a channel field and would double-count
            if d.get("type") == "window":
                rows.append(d)
    rows.sort(key=lambda d: d.get("tick", 0))
    return rows


def _pearson(a: list[float], b: list[float]) -> float:
    """Pearson correlation; returned as NaN when either series is constant."""
    if len(a) < 3:
        return float("nan")
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    da = sum((x - ma) ** 2 for x in a)
    db = sum((y - mb) ** 2 for y in b)
    return num / ((da * db) ** 0.5) if da > 0 and db > 0 else float("nan")


def validate_reward(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Score candidate reward compositions against information proxies.

    Uses the state-free reward terms only (no exploration / coverage / recent
    penalty). Those terms depend on scheduler history, so including them here
    would confound the comparison: with a different row ordering they can flip
    the sign of the result.

    Proxies, all per second of dwell:
      info      - new entities (new_in_session + new_in_window)
      stations  - distinct transmitters + receivers
      throughput- management + data frames
    """
    def rate(d: dict[str, Any], key: str) -> float:
        ds = max(1, int(d.get("dwell_s", 0)))
        return d.get(key, 0) / ds

    def terms(r: dict[str, Any]) -> dict[str, int]:
        ds = max(1, int(r.get("dwell_s", 0)))
        niw, nis = int(r.get("new_in_window", 0)), int(r.get("new_in_session", 0))
        uniq = int(r.get("unique_transmitter_count", 0)) + int(r.get("unique_receiver_count", 0))
        aps = int(r.get("aps_seen", 0))
        return {
            "discovery": 1000 * nis // ds,
            "refinement": 400 * max(0, niw - nis) // ds,
            "diversity": 60 * uniq // ds,
            "coverage_ap": 25 * aps // ds,
            "v1_novelty": (225 * nis + 100 * niw + 25 * aps) // ds,
            "v1_yield": (100 * int(r.get("beacons", 0)) + 100 * int(r.get("probes", 0))
                        + 60 * int(r.get("mgmt_frames", 0)) + 40 * int(r.get("ctrl_frames", 0))
                        + 100 * int(r.get("data_frames", 0)) + 150 * int(r.get("eapol", 0))
                        + 20 * uniq) // ds,
        }

    T = [terms(r) for r in rows]
    p_info = [rate(r, "new_in_session") + rate(r, "new_in_window") for r in rows]
    p_stn = [rate(r, "unique_transmitter_count") + rate(r, "unique_receiver_count") for r in rows]
    p_thr = [rate(r, "mgmt_frames") + rate(r, "data_frames") for r in rows]

    def combine(weights: dict[str, float]) -> list[float]:
        return [sum(w * T[i][k] for k, w in weights.items()) for i in range(len(T))]

    candidates = {
        "v1 (pre-Step-2: novelty + throughput)":
            combine({"v1_novelty": 1, "v1_yield": 1}),
        "v2 (current C: information only)":
            combine({"discovery": 1, "refinement": 1, "diversity": 1, "coverage_ap": 1}),
        "v1 novelty + 0.5 diversity":
            combine({"v1_novelty": 1, "diversity": 0.5}),
        "v1 novelty only":
            combine({"v1_novelty": 1}),
    }
    out = {}
    for name, series in candidates.items():
        out[name] = {
            "corr_new_entities": round(_pearson(series, p_info), 3),
            "corr_stations": round(_pearson(series, p_stn), 3),
            "corr_throughput": round(_pearson(series, p_thr), 3),
        }
    return out

def on_device_branch_usage(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Tally the branch the on-device scheduler actually took, from its own log.

    Read directly from the retained ``choice_reason`` field rather than
    simulated, so it is independent of how faithful the port below is.
    """
    usage: dict[str, int] = {}
    for row in rows:
        reason = row.get("choice_reason")
        if reason is None:
            continue
        usage[reason] = usage.get(reason, 0) + 1
    return usage


def is_scheduler_driven(row: dict[str, Any]) -> bool:
    """True for the strategies that drive channel choice through the scheduler.

    `channels_scheduler_next()` is only reached when `use_scheduler_channel` is
    set, which corresponds to the `activity-counters` (Packet Sniffer) and
    `auto-policy` (Auto Agent) strategies in the retained data.
    """
    return row.get("strategy") in ("activity-counters", "auto-policy")


def replay(rows: list[dict[str, Any]], policy: str, reward: str = "v2") -> dict[str, Any]:
    """Drive the scheduler through the retained sequence, one decision per step.

    The real app builds a fresh scheduler per app start, so the port re-inits on
    every ``session_id`` change. Dwell allocation is reported separately for
    scheduler-driven windows only: non-scheduler actions (EAPOL manual, deauth
    lab) pick their channel from the owned-target allowlist, so mixing them in
    would attribute target-selection behaviour to the scheduler.
    """
    sched = Scheduler(policy=policy, reward=reward)
    sched.init()

    decisions: list[dict[str, Any]] = []
    agreements = 0
    comparable = 0
    reward_x100 = 0
    per_channel_windows: dict[int, int] = {}
    scheduled_spent: dict[int, int] = {}
    branch_use: dict[str, int] = {}
    last_session = None

    for i, row in enumerate(rows):
        ch = int(row.get("ch", 0))
        dwell_ms = int(round(float(row.get("dwell_s", 0)) * 1000))
        window = dict(row)
        window["dwell_ms"] = dwell_ms
        driven = is_scheduler_driven(row)
        session = row.get("session_id")

        if session != last_session:
            sched.init()  # C: flippergotchi_channel_scheduler_init on app start
            last_session = session

        if driven:
            sched.mark_visit(ch)  # C flippergotchi.c:4012
        reward_x100 += sched.record_window(window)
        per_channel_windows[ch] = per_channel_windows.get(ch, 0) + 1

        if driven and i + 1 < len(rows):
            predicted = sched.next_channel()
            branch_use[sched.last_choice_reason] = branch_use.get(sched.last_choice_reason, 0) + 1
            scheduled_spent[predicted] = scheduled_spent.get(predicted, 0) + sched.dwell_ms
            actual = int(rows[i + 1].get("ch", 0))
            if valid_channel(actual):
                comparable += 1
                if predicted == actual:
                    agreements += 1
            decisions.append(
                {
                    "index": i,
                    "session_id": session,
                    "from_channel": ch,
                    "predicted": predicted,
                    "actual_next": actual,
                    "reason": sched.last_choice_reason,
                    "dwell_ms": sched.dwell_ms,
                    "visits": sched._slot(sched.visits, predicted, 0),
                }
            )

    total_scheduled = sum(scheduled_spent.values()) or 1
    return {
        "policy": policy,
        "reward": reward,
        "windows": len(rows),
        "scheduler_driven_windows": sum(1 for r in rows if is_scheduler_driven(r)),
        "comparable_decisions": comparable,
        "agreements": agreements,
        "agreement_pct": round(100.0 * agreements / comparable, 1) if comparable else None,
        "reward_x100_total": reward_x100,
        "reward_x100_per_window": round(reward_x100 / len(rows), 1) if rows else 0,
        "branch_use": branch_use,
        "channels_seen": sorted(per_channel_windows),
        "windows_per_channel": dict(sorted(per_channel_windows.items())),
        "scheduler_dwell_share_pct": {
            str(c): round(100.0 * ms / total_scheduled, 1)
            for c, ms in sorted(scheduled_spent.items())
        },
        "decisions": decisions,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("paths", nargs="+", type=Path, help="pull dir(s) or windows JSONL file(s)")
    ap.add_argument("--json-out", type=Path, help="write the full comparison as JSON")
    ap.add_argument("--validate-reward", action="store_true",
                    help="compare candidate reward compositions against information proxies")
    args = ap.parse_args()

    rows = load_windows(args.paths)
    if not rows:
        print("no window records found", file=sys.stderr)
        return 1

    if args.validate_reward:
        report = validate_reward(rows)
        print(f"=== Reward validation on {len(rows)} windows (state-free terms) ===")
        print(f'{"candidate":42} {"info r":>9} {"stations r":>11} {"thru r":>9}')
        for name, r in report.items():
            print(f'{name:42} {r["corr_new_entities"]:>+9.3f} '
                  f'{r["corr_stations"]:>+11.3f} {r["corr_throughput"]:>+9.3f}')
        if args.json_out:
            args.json_out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        return 0

    old = replay(rows, "old")
    new = replay(rows, "new")

    print(f"windows replayed: {len(rows)}")
    print(f"channels seen    : {old['channels_seen']}")
    print()

    print("=== Policy comparison on the same retained sequence ===")
    print(f"{'policy':6} {'agreement':>10} {'reward/win':>12} {'dwell rot.':>12}")
    print(f"{'old':6} {str(old['agreement_pct'])+'%':>10} {old['reward_x100_per_window']:>12} "
          f"{'1-in-3 forced':>12}")
    print(f"{'new':6} {str(new['agreement_pct'])+'%':>10} {new['reward_x100_per_window']:>12} "
          f"{'bonus-decayed':>12}")
    print()

    print("=== Scheduler dwell allocation (scheduler-driven windows only) ===")
    print(f"{'ch':>4} {'old %':>8} {'new %':>8}")
    chans = sorted(set(old["scheduler_dwell_share_pct"]) | set(new["scheduler_dwell_share_pct"]))
    for c in chans:
        print(f"{c:>4} {old['scheduler_dwell_share_pct'].get(c, 0):>8} "
              f"{new['scheduler_dwell_share_pct'].get(c, 0):>8}")
    print()

    div = sum(
        1
        for a, b in zip(old["decisions"], new["decisions"])
        if a["predicted"] != b["predicted"]
    )
    print(f"decisions where old and new policies differ: {div}/{len(old['decisions'])} "
          f"({100.0*div/max(1,len(old['decisions'])):.1f}%)")
    print()
    print("=== Scheduler branch usage (new policy replay) ===")
    for reason, n in sorted(new["branch_use"].items(), key=lambda kv: -kv[1]):
        print(f"  {reason:22s} {n}")
    print(f"  scheduler-driven windows: {new['scheduler_driven_windows']}/{new['windows']}")
    print()
    print("=== On-device branch usage (read from retained choice_reason, not simulated) ===")
    od = on_device_branch_usage(rows)
    for reason, n in sorted(od.items(), key=lambda kv: -kv[1]):
        print(f"  {reason:22s} {n}")
    score_branches = sum(n for r, n in od.items() if r in ("score-coverage", "coverage-rotation"))
    print(f"  -> windows that reached the score branch: {score_branches}/{len(rows)}")

    if args.json_out:
        data = json.loads(args.json_out.read_text(encoding="utf-8"))
        data["on_device_branch_usage"] = od
        args.json_out.write_text(json.dumps(data, indent=2), encoding="utf-8")

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps({"old": old, "new": new, "divergent_decisions": div}, indent=2),
            encoding="utf-8",
        )
        print(f"\nwrote {args.json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
