#!/usr/bin/env python3
"""Regenerate the synthetic, credential-free minimal evidence fixture.

The fixture exists so a fresh clone can run analysis tools and manifest checks
without the gitignored hardware captures. Every BSSID/SSID below is synthetic.
"""

from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import belief_model as bm  # noqa: E402
OUT = ROOT / "tests" / "fixtures" / "minimal_run"
TEXT_SUFFIXES = {".json", ".jsonl", ".log", ".txt", ".csv", ".md"}


def canonical_bytes(path: Path) -> bytes:
    """Hash text artifacts with LF endings so Windows and Linux agree."""
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return data


def write_jsonl(name: str, rows: list[dict]) -> None:
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as file:
        for row in rows:
            file.write(json.dumps(row, separators=(",", ":")) + "\n")


def make_pcap() -> None:
    # Classic libpcap, little endian, LINKTYPE_IEEE802_11 (105).
    header = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 105)
    # Minimal 802.11 beacon: FC=0x0080, duration, synthetic BSSID, seq ctl.
    frame = bytes.fromhex(
        "80000000" "ffffffffffff" "020000000001" "020000000001" "1000"
    ) + b"FG-TEST"
    record = struct.pack("<IIII", 1, 0, len(frame), len(frame)) + frame
    path = OUT / "raw_frames" / "session_901.pcap"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + record)


def artifact_path(name: str) -> Path:
    for sub in ("", "modules", "telemetry", "windows", "raw_frames", "logs"):
        candidate = OUT / sub / name
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(name)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    expected_belief = bm.Belief()
    expected_belief.observe("Beacon", 6, 2, 2, 5000, bm.VALID)

    write_jsonl(
        "modules/module_901.jsonl",
        [
            {
                "type": "action",
                "outer_mode": "Discovery",
                "mission": "survey",
                "transport_kind": "passive",
                "output_kind": "telemetry",
                "risk_level": "low",
                "session_id": "passive_1",
                "tick": 1000,
                "cycle": 0,
                "action": "Beacon Sniffer",
                "strategy": "scheduler-dwell",
                "manual_allowed": True,
                "runnable": True,
                "requires_profile": False,
                "requires_router_session": False,
                "requires_allowlist": False,
                "allowlist_ok": True,
                "policy_reason": "fixture",
                "raw_frame_bytes": len(b"FG-TEST"),
                "raw_frame_truncated": False,
                "raw_log": "session_901.log",
                "raw_frame_log": "session_901.pcap",
                "telemetry_log": "session_901.jsonl",
                "windows_log": "windows_901.jsonl",
            },
            {
                "type": "outcome",
                "session_id": "passive_1",
                "tick": 6000,
                "cycle": 0,
                "action": "Beacon",
                "execution": "completed",
                "observation": "valid",
                "channel": 6,
                "dwell_ms": 5000,
                "policy_reason": "fixture",
                "events": 2,
                "novelty": 2,
                "health": {"rx_bytes": 64, "uart_dropped": 0, "parser_errors": 0},
                "belief": expected_belief.digest(),
            },
        ],
    )

    write_jsonl(
        "telemetry/session_901.jsonl",
        [
            {
                "type": "event",
                "record_type": "fgcap",
                "kind": "fgcap",
                "outer_mode": "Discovery",
                "transport_kind": "passive",
                "output_kind": "telemetry",
                "risk_level": "low",
                "api_version": 2,
                "session_id": "passive_1",
                "tick": 2000,
                "cycle": 0,
                "action": "Beacon Sniffer",
                "strategy": "scheduler-dwell",
                "stage": "fgcap",
                "active_channel": 6,
                "reported_channel": 6,
                "channel": 6,
                "channel_mismatch": False,
                "rssi": -55,
                "bssid": "02:00:00:00:00:01",
                "ssid": "FG-TEST",
                "dwell_ms": 5000,
                "status": "ok",
                "detail": "synthetic fixture",
            }
        ],
    )

    write_jsonl(
        "windows/windows_901.jsonl",
        [
            {
                "type": "window",
                "outer_mode": "Discovery",
                "transport_kind": "passive",
                "session_id": "passive_1",
                "tick": 5000,
                "cycle": 0,
                "action": "Beacon Sniffer",
                "strategy": "scheduler-dwell",
                "mode": "sniff",
                "ch": 6,
                "active_channel": 6,
                "dwell_s": 5,
                "aps_seen": 1,
                "new_aps": 1,
                "new_in_window": 1,
                "new_in_session": 1,
                "known_repeat": 0,
                "beacons": 2,
                "probes": 0,
                "mgmt_frames": 2,
                "ctrl_frames": 0,
                "data_frames": 0,
                "eapol": 0,
                "fcs_fail_reported": 0,
                "unique_transmitter_count": 1,
                "unique_receiver_count": 0,
                "rssi_mean": -55,
                "rssi_min": -60,
                "rssi_max": -50,
            }
        ],
    )

    log_path = OUT / "logs" / "session_901.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", encoding="utf-8", newline="\n") as file:
        file.write("[fixture] synthetic beacon sniffer run\n[fixture] 2 beacons on channel 6\n")
    with (OUT / "start_debug.txt").open("w", encoding="utf-8", newline="\n") as file:
        file.write("[fixture] no device state\n")
    make_pcap()

    artifacts = {
        "session_log": "session_901.log",
        "session_jsonl": "session_901.jsonl",
        "module_jsonl": "module_901.jsonl",
        "window_jsonl": "windows_901.jsonl",
        "raw_frame_pcap": "session_901.pcap",
        "start_debug": "start_debug.txt",
    }
    run_info = {
        "run_id": "synthetic-minimal-901",
        "canonical_source": "tests/fixtures/minimal_run",
        "action": "Beacon Sniffer",
        "control_port": None,
        "wait_seconds": 5.0,
        "artifacts": artifacts,
        "checksums": {
            name: hashlib.sha256(canonical_bytes(artifact_path(name))).hexdigest()
            for name in artifacts.values()
        },
    }
    with (OUT / "run_info.json").open("w", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(run_info, indent=2) + "\n")
    print(f"fixture written to {OUT}")


if __name__ == "__main__":
    main()
