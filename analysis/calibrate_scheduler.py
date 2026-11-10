#!/usr/bin/env python3
"""Phase 1 calibration for the autonomous agent scheduler (offline).

Reads retained FlipperGotchi ``windows/*.jsonl`` evidence and derives the initial
parameters for an information-gain-driven scheduler:

  * per-channel information rate and its variance  -> dwell bounds + UCB constant
  * marginal gain vs dwell length                  -> diminishing-returns curve
  * per-channel event prior (EAPOL/PMKID/deauth)   -> event-hunting allocation
  * score-term renormalization                     -> weights that do not let a
                                                      saturated term dominate

This makes no firmware change. It is the offline evidence step behind the
information-gain-driven scheduler now built into the firmware.

Usage
-----
    python analysis/calibrate_scheduler.py experiments/flipper_sd/<pull>/flippergotchi \
        --json-out calib.json --md-out calib.md
"""

from __future__ import annotations

import argparse
import glob
import json
import statistics as st
from collections import defaultdict
from pathlib import Path

# SUPERSEDED v1 yield/novelty weights, kept only so this report stays reproducible
# against the 2026-06 retained windows. The shipped `channel_scheduler.c` scores
# information gain (discovery 1000 / refinement 400 / diversity 60 / coverage 25
# per second of dwell), not these weights. Do NOT use these numbers to tune the
# current firmware: any "suggested weights" below describe a formula that no
# longer runs on the device.
CURRENT_YIELD_WEIGHTS = {"beacons": 100, "probes": 100, "mgmt": 60, "ctrl": 40,
                         "data": 100, "eapol": 150, "unique": 20}
CURRENT_NOVELTY_WEIGHTS = {"new_in_session": 225, "new_in_window": 100, "aps_seen": 25}
CURRENT_RSSI_SCALE = 0.5

EVENT_KEYS = ("eapol", "eapol_frames", "pmkid", "deauth")


def num(d, key) -> float:
    v = d.get(key, 0)
    return v if isinstance(v, (int, float)) else 0


def load_windows(root: Path) -> list[dict]:
    rows: list[dict] = []
    for pattern in (root / "windows" / "*.jsonl", root / "**" / "windows" / "*.jsonl"):
        for f in glob.glob(str(pattern), recursive=True):
            for line in open(f, encoding="utf-8", errors="ignore"):
                if not line.strip():
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("type") == "window":
                    rows.append(d)
    return rows


def info_proxy(d) -> float:
    """Information-rate proxy for one window (per second of dwell).

    Mirrors the firmware's yield+novelty notion but keeps the terms separate so
    the calibration can renormalize them.
    """
    ds = max(1.0, num(d, "dwell_s"))
    yield_terms = (
        CURRENT_YIELD_WEIGHTS["beacons"] * num(d, "beacons") +
        CURRENT_YIELD_WEIGHTS["probes"] * num(d, "probes") +
        CURRENT_YIELD_WEIGHTS["mgmt"] * num(d, "mgmt_frames") +
        CURRENT_YIELD_WEIGHTS["ctrl"] * num(d, "ctrl_frames") +
        CURRENT_YIELD_WEIGHTS["data"] * num(d, "data_frames") +
        CURRENT_YIELD_WEIGHTS["eapol"] * num(d, "eapol") +
        CURRENT_YIELD_WEIGHTS["unique"] *
        (num(d, "unique_transmitter_count") + num(d, "unique_receiver_count"))
    )
    novelty_terms = (
        CURRENT_NOVELTY_WEIGHTS["new_in_session"] * num(d, "new_in_session") +
        CURRENT_NOVELTY_WEIGHTS["new_in_window"] * num(d, "new_in_window") +
        CURRENT_NOVELTY_WEIGHTS["aps_seen"] * num(d, "aps_seen")
    )
    return (yield_terms + novelty_terms) / ds / 100.0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", help="pull directory containing windows/*.jsonl")
    ap.add_argument("--json-out", help="write machine-readable calibration")
    ap.add_argument("--md-out", help="write a markdown report")
    args = ap.parse_args()

    root = Path(args.root)
    rows = load_windows(root)
    if not rows:
        print(f"no window records found under {root}")
        return 1

    per_ch: dict[int, list[dict]] = defaultdict(list)
    for d in rows:
        ch = int(num(d, "ch"))
        per_ch[ch].append({
            "dwell": max(1.0, num(d, "dwell_s")),
            "info": info_proxy(d),
            "eapol": num(d, "eapol"),
            "new": num(d, "new_in_window") + num(d, "new_in_session"),
            "novelty": (CURRENT_NOVELTY_WEIGHTS["new_in_session"] * num(d, "new_in_session") +
                        CURRENT_NOVELTY_WEIGHTS["new_in_window"] * num(d, "new_in_window")) /
                       max(1.0, num(d, "dwell_s")) / 100.0,
        })

    allw = [w for lst in per_ch.values() for w in lst]
    rates = [w["info"] for w in allw]
    global_mean = st.mean(rates) if rates else 0.0
    global_sd = st.pstdev(rates) if len(rates) > 1 else 0.0

    # UCB constant: a standard exploration constant is reasonable; scale
    # slightly with the observed spread of per-window rates.
    c0 = round(0.5 * (1.0 + (global_sd / global_mean if global_mean else 0.0)) , 2)

    # Dwell bounds from the observed dwell spread and rate spread.
    dwells = [w["dwell"] for w in allw]
    dwell_min = max(1.5, round(min(dwells) * 0.5, 1)) if dwells else 1.5
    dwell_max = round(max(dwells) * 1.5, 1) if dwells else 15.0

    # Diminishing returns: bin info rate by dwell length.
    bins: dict[float, list[float]] = defaultdict(list)
    for w in allw:
        bins[round(w["dwell"])].append(w["info"])
    curve = {k: round(st.mean(v), 2) for k, v in sorted(bins.items())}

    # Event prior per channel (fraction of windows that saw an EAPOL-like event).
    event_prior = {}
    for ch, lst in per_ch.items():
        event_prior[ch] = round(sum(1 for w in lst if w["eapol"] > 0) / len(lst), 4)

    # Novelty share: how much of the reward is novelty vs yield.
    nov = sum(w["novelty"] for w in allw)
    tot = sum(w["info"] for w in allw) or 1.0

    calib = {
        "windows": len(rows),
        "channels": sorted(per_ch),
        "global_mean_info_per_s": round(global_mean, 2),
        "global_sd_info_per_s": round(global_sd, 2),
        "reward_cv": round(global_sd / global_mean, 3) if global_mean else None,
        "ucb_c0_suggested": c0,
        "dwell_bounds_s": [dwell_min, dwell_max],
        "marginal_gain_by_dwell_s": curve,
        "event_prior_by_channel": event_prior,
        "novelty_share_of_reward": round(nov / tot, 4),
        "per_channel": {
            str(ch): {
                "windows": len(lst),
                "mean_dwell_s": round(st.mean(w["dwell"] for w in lst), 1),
                "mean_info_per_s": round(st.mean(w["info"] for w in lst), 2),
                "sd_info_per_s": round(st.pstdev([w["info"] for w in lst]), 2) if len(lst) > 1 else 0.0,
                "event_prior": event_prior[ch],
            }
            for ch, lst in sorted(per_ch.items())
        },
        "weight_model": "superseded v1 yield/novelty formula — NOT the shipped channel_scheduler.c information-gain score",
        "legacy_weights": {
            "yield": CURRENT_YIELD_WEIGHTS,
            "novelty": CURRENT_NOVELTY_WEIGHTS,
            "rssi_scale": CURRENT_RSSI_SCALE,
        },
    }

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(calib, indent=2), encoding="utf-8")
        print(f"wrote {args.json_out}")

    lines = ["# Scheduler calibration (Phase 1)", "",
             "> **Historical model.** These figures use the superseded v1 yield/novelty reward, "
             "not the information-gain score in the shipped `channel_scheduler.c`. Use them to "
             "reason about the retained 2026-06 windows only, not to tune the current firmware.",
             "",
             f"Windows analysed: **{len(rows)}** across channels {sorted(per_ch)}", "",
             f"- mean information rate: **{global_mean:.1f}** /s (sd {global_sd:.1f}, "
             f"CV {calib['reward_cv']})",
             f"- suggested UCB constant `c0` = **{c0}**",
             f"- suggested dwell bounds: **{dwell_min} – {dwell_max} s**",
             f"- novelty share of reward: **{nov/tot:.1%}**", "",
             "| ch | windows | mean dwell | info/s | sd | event prior |",
             "|---|---|---|---|---|---|"]
    for ch, v in calib["per_channel"].items():
        lines.append(f"| {ch} | {v['windows']} | {v['mean_dwell_s']} s | {v['mean_info_per_s']} | "
                     f"{v['sd_info_per_s']} | {v['event_prior']} |")
    lines += ["", "## Marginal gain vs dwell", "",
              "| dwell (s) | mean info/s |", "|---|---|"]
    for k, v in curve.items():
        lines.append(f"| {k} | {v} |")
    lines += ["", "## Suggested actions", ""]
    if calib["reward_cv"] and calib["reward_cv"] > 0.5:
        lines.append(f"- Reward is high-variance (CV {calib['reward_cv']}): adaptive allocation has "
                     "large upside over a fixed schedule.")
    if nov / tot < 0.15:
        lines.append(f"- Novelty is only {nov/tot:.1%} of reward: decay the novelty weights after "
                     "the first pass and renormalize.")
    hot = sorted(event_prior.items(), key=lambda kv: -kv[1])[:2]
    if hot and hot[0][1] > 0:
        lines.append(f"- Event priors favour channels {[c for c, p in hot if p > 0]}: revisit them "
                     "periodically for EAPOL/PMKID even when raw traffic is low.")
    if args.md_out:
        Path(args.md_out).write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {args.md_out}")

    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
