#!/usr/bin/env python3
"""Analyze FlipperGotchi raw logs and JSONL telemetry.

The input can be a pulled Flipper app-data directory, a telemetry JSONL file,
or a raw log file. The script intentionally uses only the Python standard
library so it can run in the uFBT toolchain Python or a normal local Python.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fgutil  # noqa: E402



AP_LINE_RE = re.compile(
    r"^\s*>?\s*(?P<rssi>-?\d+)\s+Ch:\s*(?P<channel>\d+)\s+"
    r"(?P<bssid>(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})\s+ESSID:\s*(?P<ssid>.*)$"
)
CSI_LINE_RE = re.compile(
    r"^\s*>?\s*CSI_SUM\s+CH:(?P<channel>\d+)\s+RSSI:(?P<rssi>-?\d+)\s+"
    r"MAC:(?P<bssid>(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})\s+LEN:(?P<csi_len>\d+)\s+"
    r"AMP_MEAN_X100:(?P<csi_amp_mean_x100>-?\d+)\s+"
    r"AMP_STD_X100:(?P<csi_amp_std_x100>-?\d+)"
    r"(?:\s+NF:(?P<noise_floor>-?\d+))?"
    r"(?:\s+FWI:(?P<first_word_invalid>[01]))?"
    r"(?:\s+SRC:(?P<csi_source>[A-Za-z0-9_-]+))?\s*$",
    re.IGNORECASE,
)
DATA_LINE_RE = re.compile(
    r"^\s*>?\s*\d+:\s+"
    r"(?P<src_role>ap|sta):\s+(?P<src>(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})\s+->\s+"
    r"(?P<dst_role>ap|sta):\s+(?P<dst>(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})",
    re.IGNORECASE,
)
CHANNEL_CMD_RE = re.compile(r"#channel\s+-s\s+(?P<channel>\d+)")
THROUGHPUT_CMD_RE = re.compile(
    r"#wifi\s+-throughput\s+-proto\s+(?P<proto>\w+)\s+-target\s+(?P<target>[^\s]+)\s+"
    r"-port\s+(?P<port>\d+)\s+-duration\s+(?P<duration>\d+)",
    re.IGNORECASE,
)
HEX_TRAILER_RE = re.compile(r"\s+(?:[0-9a-fA-F]{2}\s+){1,4}$")

@dataclass
class Observation:
    source: str
    kind: str
    mode: str
    module: str
    strategy: str
    transport_kind: str
    output_kind: str
    channel: int
    reported_channel: int | None
    rssi: int
    bssid: str
    ssid: str
    tick: int | None = None
    cycle: int | None = None
    active_channel: int | None = None
    dwell_ms: int | None = None
    csi_len: int | None = None
    csi_amp_mean_x100: int | None = None
    csi_amp_std_x100: int | None = None
    noise_floor: int | None = None
    first_word_invalid: bool | None = None
    csi_source: str | None = None


@dataclass
class WindowRecord:
    source: str
    session_id: str
    outer_mode: str
    transport_kind: str
    action: str
    strategy: str
    mode: str
    cycle: int | None
    tick: int | None
    channel: int
    active_channel: int | None
    dwell_s: float
    aps_seen: int
    new_aps: int
    new_in_window: int
    new_in_session: int
    known_repeat: int
    beacons: int
    probes: int
    mgmt_frames: int
    ctrl_frames: int
    data_frames: int
    eapol: int
    fcs_fail_reported: int
    unique_transmitter_count: int
    unique_receiver_count: int
    rssi_mean: float | None
    rssi_min: int | None
    rssi_max: int | None
    score: float | None
    score_x100: int | None
    reason: str
    choice_reason: str
    policy_reason: str


@dataclass
class RawMetrics:
    commands: Counter[str] = field(default_factory=Counter)
    data_frames: int = 0
    ap_data_frames: Counter[str] = field(default_factory=Counter)
    selected_channels: Counter[int] = field(default_factory=Counter)
    throughput_commands: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class TelemetryMetrics:
    kinds: Counter[str] = field(default_factory=Counter)
    mode_families: Counter[str] = field(default_factory=Counter)
    wifi_states: Counter[str] = field(default_factory=Counter)
    wifi_events: Counter[str] = field(default_factory=Counter)
    link_rssi_values: list[int] = field(default_factory=list)
    link_ping_rtt_ms: list[int] = field(default_factory=list)
    link_ping_loss_pct: list[int] = field(default_factory=list)
    packet_summaries: list[dict[str, int]] = field(default_factory=list)
    speed_tests: list[dict[str, Any]] = field(default_factory=list)
    session_ids: Counter[str] = field(default_factory=Counter)


@dataclass
class ModuleRecord:
    source: str
    run_name: str
    record_type: str
    action: str
    phase: str
    transport_kind: str
    output_kind: str
    risk_level: str
    raw_frame_bytes: int
    raw_frame_truncated: bool
    raw_log: str
    raw_frame_log: str
    telemetry_log: str
    windows_log: str


@dataclass
class OutcomeRecord:
    """One `{"type":"outcome"}` record from the module log.

    Written by the auto-agent loop after each action; the first real replacement
    for the old `success = !stop_requested` feedback.
    """

    source: str
    run_name: str
    action: str
    execution: str
    observation: str
    cycle: int
    tick: int
    policy_reason: str


@dataclass
class RunInfoRecord:
    source: str
    run_name: str
    action: str
    control_port: str | None
    stream_port: str | None
    wait_seconds: float | None
    delay_ms: int | None
    channel: int | None
    capture_stream: bool
    stream_error: str | None


def run_name_for_path(path: Path) -> str:
    for candidate in [path, *path.parents]:
        if candidate.name.startswith("devrun_") or candidate.name.startswith("repeatability_"):
            return candidate.name
        if candidate.name == "flippergotchi" and candidate.parent.name:
            return candidate.parent.name
    return path.parent.name


def discover_files(
    paths: list[Path],
) -> tuple[list[Path], list[Path], list[Path], list[Path], list[Path], list[Path]]:
    telemetry_files: set[Path] = set()
    window_files: set[Path] = set()
    raw_files: set[Path] = set()
    raw_pcap_files: set[Path] = set()
    module_files: set[Path] = set()
    run_info_files: set[Path] = set()

    for path in paths:
        if path.is_dir():
            telemetry_root = path / "flippergotchi" / "telemetry"
            window_root = path / "flippergotchi" / "windows"
            raw_root = path / "flippergotchi" / "logs"
            raw_frame_root = path / "flippergotchi" / "raw_frames"
            module_root = path / "flippergotchi" / "modules"
            run_info_path = path / "run_info.json"
            if telemetry_root.exists():
                telemetry_files.update(telemetry_root.glob("*.jsonl"))
            else:
                telemetry_files.update(path.rglob("*.jsonl"))

            if window_root.exists():
                window_files.update(window_root.glob("*.jsonl"))
            else:
                window_files.update(
                    candidate
                    for candidate in path.rglob("*.jsonl")
                    if candidate.parent.name == "windows"
                )

            if raw_root.exists():
                raw_files.update(raw_root.glob("*.log"))
            elif path.name == "logs":
                raw_files.update(path.glob("*.log"))
            else:
                raw_files.update(
                    candidate
                    for candidate in path.rglob("*.log")
                    if candidate.parent.name == "logs"
                )

            if raw_frame_root.exists():
                raw_pcap_files.update(raw_frame_root.glob("*.pcap"))
            else:
                raw_pcap_files.update(
                    candidate
                    for candidate in path.rglob("*.pcap")
                    if candidate.parent.name == "raw_frames"
                )
            if module_root.exists():
                module_files.update(module_root.glob("*.jsonl"))
            else:
                module_files.update(
                    candidate
                    for candidate in path.rglob("*.jsonl")
                    if candidate.parent.name == "modules"
                )
            if run_info_path.exists():
                run_info_files.add(run_info_path)
            else:
                run_info_files.update(path.rglob("run_info.json"))
        elif path.suffix.lower() == ".jsonl":
            if path.parent.name == "windows":
                window_files.add(path)
            elif path.parent.name == "modules":
                module_files.add(path)
            else:
                telemetry_files.add(path)
        elif path.suffix.lower() == ".log":
            raw_files.add(path)
        elif path.suffix.lower() == ".pcap":
            raw_pcap_files.add(path)
        elif path.name == "run_info.json":
            run_info_files.add(path)

    telemetry_files.difference_update(window_files)
    telemetry_files.difference_update(module_files)
    return (
        sorted(telemetry_files),
        sorted(window_files),
        sorted(raw_files),
        sorted(raw_pcap_files),
        sorted(module_files),
        sorted(run_info_files),
    )


def summarize_raw_pcap(path: Path) -> dict[str, Any]:
    linktype, packets = fgutil.read_pcap(path)
    summary: dict[str, Any] = {
        "path": str(path),
        "linktype": linktype,
        "total_packets": len(packets),
        "mgmt_frames": 0,
        "ctrl_frames": 0,
        "data_frames": 0,
        "protected_data_frames": 0,
        "eapol_like_frames": 0,
        "short_packets": 0,
    }

    for packet in packets:
        if len(packet) < 2:
            summary["short_packets"] += 1
            continue

        frame_control = packet[0] | (packet[1] << 8)
        frame_type = (frame_control >> 2) & 0x3
        subtype = (frame_control >> 4) & 0xF
        flags = packet[1]

        if frame_type == 0:
            summary["mgmt_frames"] += 1
            continue
        if frame_type == 1:
            summary["ctrl_frames"] += 1
            continue
        if frame_type != 2:
            continue

        summary["data_frames"] += 1
        protected = (flags & 0x40) != 0
        if protected:
            summary["protected_data_frames"] += 1
            continue

        header_len = fgutil.data_header_length(packet, subtype)
        if len(packet) < header_len + 8:
            continue
        llc = packet[header_len : header_len + 8]
        if llc[:6] == b"\xaa\xaa\x03\x00\x00\x00":
            ethertype = (llc[6] << 8) | llc[7]
            if ethertype == 0x888E:
                summary["eapol_like_frames"] += 1

    return summary


def clean_ssid(value: str) -> str:
    return HEX_TRAILER_RE.sub("", value.strip())


def parse_jsonl_file(path: Path) -> tuple[list[Observation], TelemetryMetrics, int]:
    observations: list[Observation] = []
    metrics = TelemetryMetrics()
    malformed = 0

    with path.open("r", encoding="utf-8", errors="replace") as file:
        for line in file:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                malformed += 1
                continue

            if event.get("type") and event.get("type") != "event":
                continue

            kind = str(event.get("kind") or "unknown")
            metrics.kinds[kind] += 1
            mode_family = str(
                event.get("outer_mode")
                or event.get("transport_kind")
                or event.get("mode_family")
                or event.get("mode")
                or "unknown"
            )
            metrics.mode_families[mode_family] += 1
            session_id = str(event.get("session_id") or "")
            if session_id:
                metrics.session_ids[session_id] += 1

            if kind == "wifi_status":
                metrics.wifi_states[str(event.get("status") or "unknown")] += 1
                continue
            if kind == "wifi_event":
                metrics.wifi_events[str(event.get("status") or "unknown")] += 1
                continue
            if kind == "link_rssi":
                if "rssi" in event:
                    metrics.link_rssi_values.append(int(event["rssi"]))
                continue
            if kind == "link_ping":
                if "rtt_ms" in event:
                    metrics.link_ping_rtt_ms.append(int(event["rtt_ms"]))
                if "loss_pct" in event:
                    metrics.link_ping_loss_pct.append(int(event["loss_pct"]))
                continue
            if kind == "packet_summary":
                metrics.packet_summaries.append(
                    {
                        "channel": int(event.get("channel") or 0),
                        "mgmt_frames": int(event.get("mgmt_frames") or 0),
                        "ctrl_frames": int(event.get("ctrl_frames") or 0),
                        "data_frames": int(event.get("data_frames") or 0),
                        "eapol_frames": int(event.get("eapol_frames") or 0),
                        "unique_transmitter_count": int(
                            event.get("unique_transmitter_count") or 0
                        ),
                        "unique_receiver_count": int(
                            event.get("unique_receiver_count") or 0
                        ),
                    }
                )
                continue
            if kind == "speed_test":
                metrics.speed_tests.append(
                    {
                        "test": str(event.get("result") or event.get("test") or ""),
                        "throughput_mbps_x100": int(event.get("throughput_mbps_x100") or 0),
                        "rssi": int(event.get("rssi") or 0),
                        "duration_ms": int(event.get("duration_ms") or 0),
                        "bytes": int(event.get("bytes") or 0),
                        "target_ip": str(event.get("target_ip") or ""),
                        "target_port": int(event.get("target_port") or 0),
                    }
                )
                continue
            if kind == "fgcap":
                continue

            bssid = str(event.get("bssid", "")).lower()
            reported_channel = int(
                event.get("reported_channel") or event.get("channel") or 0
            )
            channel = int(event.get("channel") or event.get("active_channel") or 0)
            rssi = int(event.get("rssi") or 0)
            if channel <= 0 or not bssid:
                malformed += 1
                continue

            observations.append(
                Observation(
                    source=str(path),
                    kind=kind,
                    mode=str(event.get("stage") or event.get("mode") or "telemetry"),
                    module=str(event.get("action") or event.get("module") or ""),
                    strategy=str(event.get("strategy") or ""),
                    transport_kind=str(event.get("transport_kind") or ""),
                    output_kind=str(event.get("output_kind") or ""),
                    channel=channel,
                    reported_channel=reported_channel or None,
                    rssi=rssi,
                    bssid=bssid,
                    ssid=str(event.get("ssid") or ""),
                    tick=int(event["tick"]) if "tick" in event else None,
                    cycle=int(event["cycle"]) if "cycle" in event else None,
                    active_channel=int(event["active_channel"])
                    if "active_channel" in event
                    else None,
                    dwell_ms=int(event["dwell_ms"]) if "dwell_ms" in event else None,
                    csi_len=int(event["csi_len"]) if "csi_len" in event else None,
                    csi_amp_mean_x100=int(event["csi_amp_mean_x100"])
                    if "csi_amp_mean_x100" in event
                    else None,
                    csi_amp_std_x100=int(event["csi_amp_std_x100"])
                    if "csi_amp_std_x100" in event
                    else None,
                    noise_floor=int(event["noise_floor"]) if "noise_floor" in event else None,
                    first_word_invalid=bool(event["first_word_invalid"])
                    if "first_word_invalid" in event
                    else None,
                    csi_source=str(event.get("csi_source") or "") or None,
                )
            )

    return observations, metrics, malformed


def parse_window_jsonl_file(path: Path) -> tuple[list[WindowRecord], int]:
    records: list[WindowRecord] = []
    malformed = 0

    with path.open("r", encoding="utf-8", errors="replace") as file:
        for line in file:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                malformed += 1
                continue

            if event.get("type") != "window":
                continue

            channel = int(event.get("ch") or event.get("channel") or event.get("active_channel") or 0)
            if channel <= 0:
                malformed += 1
                continue

            rssi_mean = float(event["rssi_mean"]) if "rssi_mean" in event else None
            rssi_min = int(event["rssi_min"]) if "rssi_min" in event else None
            rssi_max = int(event["rssi_max"]) if "rssi_max" in event else None
            if (
                rssi_mean == 0.0
                and rssi_min == 0
                and rssi_max == 0
                and int(event.get("aps_seen") or 0) == 0
                and int(event.get("beacons") or 0) == 0
            ):
                rssi_mean = None
                rssi_min = None
                rssi_max = None

            records.append(
                WindowRecord(
                    source=str(path),
                    session_id=str(event.get("session_id") or ""),
                    outer_mode=str(event.get("outer_mode") or ""),
                    transport_kind=str(event.get("transport_kind") or ""),
                    action=str(event.get("action") or ""),
                    strategy=str(event.get("strategy") or ""),
                    mode=str(event.get("mode") or "window"),
                    cycle=int(event["cycle"]) if "cycle" in event else None,
                    tick=int(event["tick"]) if "tick" in event else None,
                    channel=channel,
                    active_channel=int(event["active_channel"])
                    if "active_channel" in event
                    else None,
                    dwell_s=float(event.get("dwell_s") or 0.0),
                    aps_seen=int(event.get("aps_seen") or 0),
                    new_aps=int(event.get("new_aps") or 0),
                    new_in_window=int(event.get("new_in_window") or 0),
                    new_in_session=int(event.get("new_in_session") or 0),
                    known_repeat=int(event.get("known_repeat") or 0),
                    beacons=int(event.get("beacons") or 0),
                    probes=int(event.get("probes") or 0),
                    mgmt_frames=int(event.get("mgmt_frames") or 0),
                    ctrl_frames=int(event.get("ctrl_frames") or 0),
                    data_frames=int(event.get("data_frames") or 0),
                    eapol=int(event.get("eapol") or 0),
                    fcs_fail_reported=int(event.get("fcs_fail_reported") or 0),
                    unique_transmitter_count=int(event.get("unique_transmitter_count") or 0),
                    unique_receiver_count=int(event.get("unique_receiver_count") or 0),
                    rssi_mean=rssi_mean,
                    rssi_min=rssi_min,
                    rssi_max=rssi_max,
                    score=float(event["score"]) if "score" in event else None,
                    score_x100=int(event["score_x100"]) if "score_x100" in event else None,
                    reason=str(event.get("reason") or ""),
                    choice_reason=str(event.get("choice_reason") or ""),
                    policy_reason=str(event.get("policy_reason") or ""),
                )
            )

    return records, malformed


def parse_module_jsonl_file(
    path: Path,
) -> tuple[list[ModuleRecord], list[OutcomeRecord], int]:
    records: list[ModuleRecord] = []
    outcomes: list[OutcomeRecord] = []
    malformed = 0
    run_name = run_name_for_path(path)

    def extract_string(key: str) -> str:
        match = re.search(rf'"{re.escape(key)}":"([^"]*)"', line)
        return match.group(1) if match else ""

    def extract_int(key: str) -> int:
        match = re.search(rf'"{re.escape(key)}":(-?\d+)', line)
        return int(match.group(1)) if match else 0

    def extract_bool(key: str) -> bool:
        match = re.search(rf'"{re.escape(key)}":(true|false)', line)
        return bool(match and match.group(1) == "true")

    with path.open("r", encoding="utf-8", errors="replace") as file:
        for line in file:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                malformed += 1
                if '"type":"action"' not in line:
                    continue
                records.append(
                    ModuleRecord(
                        source=str(path),
                        run_name=run_name,
                        record_type=extract_string("type"),
                        action=extract_string("action"),
                        phase=extract_string("phase"),
                        transport_kind=extract_string("transport_kind"),
                        output_kind=extract_string("output_kind"),
                        risk_level=extract_string("risk_level"),
                        raw_frame_bytes=extract_int("raw_frame_bytes"),
                        raw_frame_truncated=extract_bool("raw_frame_truncated"),
                        raw_log=extract_string("raw_log"),
                        raw_frame_log=extract_string("raw_frame_log"),
                        telemetry_log=extract_string("telemetry_log"),
                        windows_log=extract_string("windows_log"),
                    )
                )
                continue

            record_type = str(event.get("type") or "")
            if record_type == "outcome":
                outcomes.append(
                    OutcomeRecord(
                        source=str(path),
                        run_name=run_name,
                        action=str(event.get("action") or ""),
                        execution=str(event.get("execution") or ""),
                        observation=str(event.get("observation") or ""),
                        cycle=int(event.get("cycle") or 0),
                        tick=int(event.get("tick") or 0),
                        policy_reason=str(event.get("policy_reason") or ""),
                    )
                )
                continue
            if record_type != "action":
                continue

            records.append(
                ModuleRecord(
                    source=str(path),
                    run_name=run_name,
                    record_type=record_type,
                    action=str(event.get("action") or ""),
                    phase=str(event.get("phase") or ""),
                    transport_kind=str(event.get("transport_kind") or ""),
                    output_kind=str(event.get("output_kind") or ""),
                    risk_level=str(event.get("risk_level") or ""),
                    raw_frame_bytes=int(event.get("raw_frame_bytes") or 0),
                    raw_frame_truncated=bool(event.get("raw_frame_truncated") or False),
                    raw_log=str(event.get("raw_log") or ""),
                    raw_frame_log=str(event.get("raw_frame_log") or ""),
                    telemetry_log=str(event.get("telemetry_log") or ""),
                    windows_log=str(event.get("windows_log") or ""),
                )
            )

    return records, outcomes, malformed


def parse_run_info_file(path: Path) -> RunInfoRecord | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    return RunInfoRecord(
        source=str(path),
        run_name=run_name_for_path(path),
        action=str(payload.get("action") or ""),
        control_port=payload.get("control_port"),
        stream_port=payload.get("stream_port"),
        wait_seconds=float(payload["wait_seconds"]) if payload.get("wait_seconds") is not None else None,
        delay_ms=int(payload["delay_ms"]) if payload.get("delay_ms") is not None else None,
        channel=int(payload["channel"]) if payload.get("channel") is not None else None,
        capture_stream=bool(payload.get("capture_stream") or False),
        stream_error=str(payload.get("stream_error")) if payload.get("stream_error") is not None else None,
    )


def parse_raw_file(path: Path) -> tuple[list[Observation], RawMetrics]:
    observations: list[Observation] = []
    metrics = RawMetrics()
    mode = "raw"

    with path.open("r", encoding="utf-8", errors="replace") as file:
        for line in file:
            stripped = line.strip()
            if not stripped:
                continue

            if "#scanall" in stripped:
                mode = "scanall"
                metrics.commands["scanall"] += 1
            elif "#sniffbeacon" in stripped:
                mode = "sniffbeacon"
                metrics.commands["sniffbeacon"] += 1
            elif "#stopscan" in stripped:
                metrics.commands["stopscan"] += 1
            elif match := CHANNEL_CMD_RE.search(stripped):
                channel = int(match.group("channel"))
                metrics.commands["channel"] += 1
                metrics.selected_channels[channel] += 1
            elif match := THROUGHPUT_CMD_RE.search(stripped):
                metrics.commands["wifi-throughput"] += 1
                metrics.throughput_commands.append(
                    {
                        "proto": match.group("proto").lower(),
                        "target_ip": match.group("target"),
                        "port": int(match.group("port")),
                        "duration_ms": int(match.group("duration")),
                    }
                )

            if match := AP_LINE_RE.match(stripped):
                observations.append(
                    Observation(
                        source=str(path),
                        kind="beacon",
                        mode=f"raw_{mode}",
                        module="raw",
                        strategy="raw",
                        transport_kind="raw",
                        output_kind="telemetry",
                        channel=int(match.group("channel")),
                        reported_channel=int(match.group("channel")),
                        rssi=int(match.group("rssi")),
                        bssid=match.group("bssid").lower(),
                        ssid=clean_ssid(match.group("ssid")),
                    )
                )
                continue

            if match := CSI_LINE_RE.match(stripped):
                observations.append(
                    Observation(
                        source=str(path),
                        kind="csi_summary",
                        mode=f"raw_{mode}",
                        module="raw",
                        strategy="raw",
                        transport_kind="raw",
                        output_kind="csi_summary",
                        channel=int(match.group("channel")),
                        reported_channel=int(match.group("channel")),
                        rssi=int(match.group("rssi")),
                        bssid=match.group("bssid").lower(),
                        ssid="",
                        csi_len=int(match.group("csi_len")),
                        csi_amp_mean_x100=int(match.group("csi_amp_mean_x100")),
                        csi_amp_std_x100=int(match.group("csi_amp_std_x100")),
                        noise_floor=int(match.group("noise_floor"))
                        if match.group("noise_floor") is not None
                        else None,
                        first_word_invalid=bool(int(match.group("first_word_invalid")))
                        if match.group("first_word_invalid") is not None
                        else None,
                        csi_source=(match.group("csi_source") or "").lower() or None,
                    )
                )
                continue

            if match := DATA_LINE_RE.match(stripped):
                metrics.data_frames += 1
                if match.group("src_role").lower() == "ap":
                    metrics.ap_data_frames[match.group("src").lower()] += 1
                if match.group("dst_role").lower() == "ap":
                    metrics.ap_data_frames[match.group("dst").lower()] += 1

    return observations, metrics


def mean(values: list[float]) -> float:
    return statistics.mean(values) if values else 0.0


def pstdev(values: list[float]) -> float:
    return statistics.pstdev(values) if len(values) > 1 else 0.0


def dwell_seconds(events: list[Observation]) -> float:
    windows: set[tuple[int | None, int, str, int]] = set()
    for event in events:
        if event.dwell_ms:
            active_channel = event.active_channel or event.channel
            windows.add((event.cycle, active_channel, event.mode, event.dwell_ms))

    if windows:
        return sum(window[3] for window in windows) / 1000.0

    ticks = [event.tick for event in events if event.tick is not None]
    if len(ticks) >= 2:
        return max(0.001, (max(ticks) - min(ticks)) / 1000.0)

    return 0.0


def score_channel(
    beacon_rate: float,
    new_ap_rate: float,
    unique_aps: int,
    rssi_stddev: float,
    data_frames: int,
) -> float:
    return round(
        beacon_rate * 0.25
        + new_ap_rate * 8.0
        + unique_aps * 0.35
        + min(data_frames, 50) * 0.03
        - min(rssi_stddev, 25.0) * 0.03,
        2,
    )


def window_packet_total(window: WindowRecord) -> int:
    return window.mgmt_frames + window.ctrl_frames + window.data_frames


def window_derived_record(window: WindowRecord) -> dict[str, Any]:
    dwell_s = window.dwell_s if window.dwell_s > 0 else 0.0
    packet_total = window_packet_total(window)
    rssi_spread = None
    if window.rssi_min is not None and window.rssi_max is not None:
        rssi_spread = window.rssi_max - window.rssi_min

    return {
        "t": window.tick,
        "cycle": window.cycle,
        "mode": window.mode,
        "ch": window.channel,
        "dwell_s": round(dwell_s, 3),
        "aps_seen": window.aps_seen,
        "new_aps": window.new_aps,
        "beacons": window.beacons,
        "probes": window.probes,
        "mgmt_frames": window.mgmt_frames,
        "ctrl_frames": window.ctrl_frames,
        "data_frames": window.data_frames,
        "eapol": window.eapol,
        "packet_total": packet_total,
        "unique_transmitter_count": window.unique_transmitter_count,
        "unique_receiver_count": window.unique_receiver_count,
        "rssi_mean": round(window.rssi_mean, 2) if window.rssi_mean is not None else None,
        "rssi_min": window.rssi_min,
        "rssi_max": window.rssi_max,
        "rssi_spread": rssi_spread,
        "beacon_yield_per_s": round(window.beacons / dwell_s, 3) if dwell_s > 0 else 0.0,
        "packet_yield_per_s": round(packet_total / dwell_s, 3) if dwell_s > 0 else 0.0,
        "data_yield_per_s": round(window.data_frames / dwell_s, 3) if dwell_s > 0 else 0.0,
        "eapol_yield_per_s": round(window.eapol / dwell_s, 3) if dwell_s > 0 else 0.0,
        "score": window.score,
        "score_x100": window.score_x100,
        "reason": window.reason,
        "choice_reason": window.choice_reason,
        "policy_reason": window.policy_reason,
        "transport_kind": window.transport_kind,
        "action": window.action,
        "strategy": window.strategy,
    }


def csi_bucket_name(event: Observation) -> str:
    transport = (event.transport_kind or event.csi_source or "").lower()
    if transport.startswith("router"):
        left = "router"
    elif transport.startswith("passive"):
        left = "passive"
    else:
        left = "unknown"

    output = (event.output_kind or "").lower()
    mode = (event.mode or "").lower()
    module = (event.module or "").lower()
    if output == "csi_raw" or "raw" in mode or "raw" in module:
        right = "raw"
    else:
        right = "summary"

    return f"{left}_{right}"


def summarize_csi_bucket(events: list[Observation]) -> dict[str, Any]:
    rssi_values = [float(event.rssi) for event in events]
    amp_means = [
        float(event.csi_amp_mean_x100) / 100.0
        for event in events
        if event.csi_amp_mean_x100 is not None
    ]
    amp_stds = [
        float(event.csi_amp_std_x100) / 100.0
        for event in events
        if event.csi_amp_std_x100 is not None
    ]
    noise_floors = [float(event.noise_floor) for event in events if event.noise_floor is not None]

    return {
        "events": len(events),
        "channels": sorted({event.channel for event in events if event.channel > 0}),
        "unique_macs": len({event.bssid for event in events if event.bssid}),
        "rssi_mean": round(mean(rssi_values), 2) if rssi_values else None,
        "csi_event_count": len(events),
        "csi_amp_mean_x100_mean": round(mean([value * 100.0 for value in amp_means]), 2)
        if amp_means
        else None,
        "csi_amp_std_x100_mean": round(mean([value * 100.0 for value in amp_stds]), 2)
        if amp_stds
        else None,
        "noise_floor_mean": round(mean(noise_floors), 2) if noise_floors else None,
        "first_word_invalid_count": sum(1 for event in events if event.first_word_invalid),
    }


def build_signal_model(
    windows: list[WindowRecord],
    telemetry_metrics: TelemetryMetrics,
    raw_metrics: RawMetrics,
    ap_events: list[Observation],
    csi_events: list[Observation],
) -> dict[str, Any]:
    passive_windows = [window for window in windows if window.transport_kind.lower() == "passive"]
    passive_dwell_s = sum(window.dwell_s for window in passive_windows)
    passive_packet_total = sum(window_packet_total(window) for window in passive_windows)
    passive_rssi_means = [
        float(window.rssi_mean) for window in passive_windows if window.rssi_mean is not None
    ]
    if not passive_rssi_means:
        passive_rssi_means = [
            float(event.rssi)
            for event in ap_events
            if event.transport_kind.lower() == "passive" and event.rssi != 0
        ]
    passive_rssi_spreads = [
        float(window.rssi_max - window.rssi_min)
        for window in passive_windows
        if window.rssi_min is not None and window.rssi_max is not None
    ]

    csi_buckets: dict[str, list[Observation]] = defaultdict(list)
    for event in csi_events:
        csi_buckets[csi_bucket_name(event)].append(event)

    speed_values = [
        float(record["throughput_mbps_x100"]) / 100.0
        for record in telemetry_metrics.speed_tests
        if record["throughput_mbps_x100"] > 0
    ]
    speed_reported_durations = [
        float(record["duration_ms"])
        for record in telemetry_metrics.speed_tests
        if record["duration_ms"] > 0
    ]
    speed_requested_durations = [
        float(record["duration_ms"])
        for record in raw_metrics.throughput_commands
        if record["duration_ms"] > 0
    ]
    speed_bytes = [
        float(record["bytes"])
        for record in telemetry_metrics.speed_tests
        if record["bytes"] > 0
    ]

    return {
        "passive": {
            "window_count": len(passive_windows),
            "dwell_s_total": round(passive_dwell_s, 3),
            "passive_rssi_mean": round(mean(passive_rssi_means), 2)
            if passive_rssi_means
            else None,
            "passive_rssi_min": min(
                (window.rssi_min for window in passive_windows if window.rssi_min is not None),
                default=None,
            ),
            "passive_rssi_max": max(
                (window.rssi_max for window in passive_windows if window.rssi_max is not None),
                default=None,
            ),
            "rssi_spread_mean": round(mean(passive_rssi_spreads), 2)
            if passive_rssi_spreads
            else None,
            "beacon_yield_per_s": round(
                sum(window.beacons for window in passive_windows) / passive_dwell_s, 3
            )
            if passive_dwell_s > 0
            else None,
            "packet_yield_per_s": round(passive_packet_total / passive_dwell_s, 3)
            if passive_dwell_s > 0
            else None,
            "data_yield_per_s": round(
                sum(window.data_frames for window in passive_windows) / passive_dwell_s, 3
            )
            if passive_dwell_s > 0
            else None,
            "eapol_yield_per_s": round(
                sum(window.eapol for window in passive_windows) / passive_dwell_s, 3
            )
            if passive_dwell_s > 0
            else None,
            "total_beacons": sum(window.beacons for window in passive_windows),
            "total_packets": passive_packet_total,
            "total_eapol": sum(window.eapol for window in passive_windows),
        },
        "csi": {
            "passive_summary": summarize_csi_bucket(csi_buckets["passive_summary"])
            if csi_buckets.get("passive_summary")
            else None,
            "passive_raw": summarize_csi_bucket(csi_buckets["passive_raw"])
            if csi_buckets.get("passive_raw")
            else None,
            "router_summary": summarize_csi_bucket(csi_buckets["router_summary"])
            if csi_buckets.get("router_summary")
            else None,
            "router_raw": summarize_csi_bucket(csi_buckets["router_raw"])
            if csi_buckets.get("router_raw")
            else None,
        },
        "router_link": {
            "link_rssi_events": len(telemetry_metrics.link_rssi_values),
            "link_rssi_mean": round(
                mean([float(value) for value in telemetry_metrics.link_rssi_values]), 2
            )
            if telemetry_metrics.link_rssi_values
            else None,
            "link_rssi_stddev": round(
                pstdev([float(value) for value in telemetry_metrics.link_rssi_values]), 2
            )
            if telemetry_metrics.link_rssi_values
            else None,
            "link_ping_events": len(telemetry_metrics.link_ping_rtt_ms),
            "link_ping_rtt_mean_ms": round(
                mean([float(value) for value in telemetry_metrics.link_ping_rtt_ms]), 2
            )
            if telemetry_metrics.link_ping_rtt_ms
            else None,
            "link_ping_loss_mean_pct": round(
                mean([float(value) for value in telemetry_metrics.link_ping_loss_pct]), 2
            )
            if telemetry_metrics.link_ping_loss_pct
            else None,
            "speed_test_command_count": len(raw_metrics.throughput_commands),
            "speed_test_events": len(telemetry_metrics.speed_tests),
            "speed_test_mean_mbps": round(mean(speed_values), 2) if speed_values else None,
            "speed_test_max_mbps": round(max(speed_values), 2) if speed_values else None,
            "speed_test_requested_duration_ms_mean": round(mean(speed_requested_durations), 2)
            if speed_requested_durations
            else None,
            "speed_test_reported_duration_ms_mean": round(mean(speed_reported_durations), 2)
            if speed_reported_durations
            else None,
            "speed_test_bytes_mean": round(mean(speed_bytes), 2) if speed_bytes else None,
        },
    }


def build_stability_runs(
    module_records: list[ModuleRecord],
    run_infos: list[RunInfoRecord],
    raw_pcap_summaries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_run: dict[str, dict[str, Any]] = {}

    for info in run_infos:
        by_run[info.run_name] = {
            "run_name": info.run_name,
            "action": info.action,
            "capture_stream": info.capture_stream,
            "stream_port": info.stream_port,
            "stream_error": info.stream_error,
            "wait_seconds": info.wait_seconds,
            "channel": info.channel,
            "transport_kind": None,
            "output_kind": None,
            "risk_level": None,
            "raw_frame_bytes": 0,
            "raw_frame_truncated": False,
            "raw_pcap_total_packets": 0,
            "raw_pcap_data_frames": 0,
            "raw_pcap_protected_data_frames": 0,
            "raw_pcap_eapol_like_frames": 0,
        }

    for record in module_records:
        bucket = by_run.setdefault(
            record.run_name,
            {
                "run_name": record.run_name,
                "action": record.action,
                "capture_stream": False,
                "stream_port": None,
                "stream_error": None,
                "wait_seconds": None,
                "channel": None,
                "transport_kind": None,
                "output_kind": None,
                "risk_level": None,
                "raw_frame_bytes": 0,
                "raw_frame_truncated": False,
                "raw_pcap_total_packets": 0,
                "raw_pcap_data_frames": 0,
                "raw_pcap_protected_data_frames": 0,
                "raw_pcap_eapol_like_frames": 0,
            },
        )
        if record.phase == "stop":
            bucket["action"] = record.action or bucket["action"]
            bucket["transport_kind"] = record.transport_kind or bucket["transport_kind"]
            bucket["output_kind"] = record.output_kind or bucket["output_kind"]
            bucket["risk_level"] = record.risk_level or bucket["risk_level"]
            bucket["raw_frame_bytes"] = record.raw_frame_bytes
            bucket["raw_frame_truncated"] = record.raw_frame_truncated

    for summary in raw_pcap_summaries:
        run_name = run_name_for_path(Path(summary["path"]))
        bucket = by_run.setdefault(
            run_name,
            {
                "run_name": run_name,
                "action": "",
                "capture_stream": False,
                "stream_port": None,
                "stream_error": None,
                "wait_seconds": None,
                "channel": None,
                "transport_kind": None,
                "output_kind": None,
                "risk_level": None,
                "raw_frame_bytes": 0,
                "raw_frame_truncated": False,
                "raw_pcap_total_packets": 0,
                "raw_pcap_data_frames": 0,
                "raw_pcap_protected_data_frames": 0,
                "raw_pcap_eapol_like_frames": 0,
            },
        )
        bucket["raw_pcap_total_packets"] += int(summary.get("total_packets", 0))
        bucket["raw_pcap_data_frames"] += int(summary.get("data_frames", 0))
        bucket["raw_pcap_protected_data_frames"] += int(summary.get("protected_data_frames", 0))
        bucket["raw_pcap_eapol_like_frames"] += int(summary.get("eapol_like_frames", 0))

    return sorted(by_run.values(), key=lambda item: item["run_name"])


def build_summary(
    telemetry: list[Observation],
    telemetry_metrics: TelemetryMetrics,
    window_records: list[WindowRecord],
    outcome_records: list["OutcomeRecord"],
    raw_observations: list[Observation],
    raw_metrics: RawMetrics,
    raw_pcap_summaries: list[dict[str, Any]],
    module_records: list[ModuleRecord],
    run_infos: list[RunInfoRecord],
    malformed_jsonl: int,
    telemetry_files: list[Path],
    window_files: list[Path],
    raw_files: list[Path],
    raw_pcap_files: list[Path],
    module_files: list[Path],
    run_info_files: list[Path],
) -> dict[str, Any]:
    ap_telemetry = [event for event in telemetry if event.kind != "csi_summary"]
    csi_telemetry = [event for event in telemetry if event.kind == "csi_summary"]
    ap_raw_observations = [event for event in raw_observations if event.kind != "csi_summary"]
    csi_raw_observations = [event for event in raw_observations if event.kind == "csi_summary"]

    timed = [event for event in ap_telemetry if event.tick is not None]
    all_observations = ap_telemetry + ap_raw_observations
    max_tick = max((event.tick for event in timed if event.tick is not None), default=None)
    channel_mismatches = sum(
        1
        for event in ap_telemetry
        if event.active_channel
        and event.reported_channel
        and event.active_channel != event.reported_channel
    )
    modules = Counter(event.module or "unknown" for event in telemetry)

    first_seen_tick: dict[str, int] = {}
    for event in sorted(timed, key=lambda item: item.tick or 0):
        first_seen_tick.setdefault(event.bssid, event.tick or 0)

    first_seen_channel: dict[str, int] = {}
    for event in all_observations:
        first_seen_channel.setdefault(event.bssid, event.channel)

    telemetry_by_channel: dict[int, list[Observation]] = defaultdict(list)
    raw_by_channel: dict[int, list[Observation]] = defaultdict(list)
    for event in ap_telemetry:
        telemetry_by_channel[event.channel].append(event)
    for event in ap_raw_observations:
        raw_by_channel[event.channel].append(event)

    channel_ids = sorted(set(telemetry_by_channel) | set(raw_by_channel))
    windows_by_channel: dict[int, list[WindowRecord]] = defaultdict(list)
    for window in window_records:
        windows_by_channel[window.channel].append(window)
        if window.channel not in channel_ids:
            channel_ids.append(window.channel)
    channel_ids = sorted(set(channel_ids))

    channels: list[dict[str, Any]] = []
    for channel in channel_ids:
        channel_events = telemetry_by_channel.get(channel, [])
        raw_events = raw_by_channel.get(channel, [])
        channel_windows = windows_by_channel.get(channel, [])
        combined = channel_events + raw_events
        rssi_values = [event.rssi for event in combined]
        telemetry_rssi = [event.rssi for event in channel_events]
        dwell_s = sum(window.dwell_s for window in channel_windows)
        if dwell_s <= 0:
            dwell_s = dwell_seconds(channel_events)
        beacon_count = (
            sum(window.beacons for window in channel_windows)
            if channel_windows
            else sum(1 for event in channel_events if "beacon" in event.mode)
        )
        unique_bssids = {event.bssid for event in combined}
        telemetry_bssids = {event.bssid for event in channel_events}
        new_aps = sum(1 for bssid in telemetry_bssids if first_seen_channel.get(bssid) == channel)
        beacon_rate = beacon_count / dwell_s if dwell_s > 0 else 0.0
        new_ap_rate = new_aps / dwell_s if dwell_s > 0 else 0.0
        window_rssi_means = [
            float(window.rssi_mean) for window in channel_windows if window.rssi_mean is not None
        ]
        rssi_stddev = pstdev([float(value) for value in telemetry_rssi or rssi_values])
        if window_rssi_means:
            rssi_stddev = pstdev(window_rssi_means)
        data_frames = (
            sum(window.data_frames for window in channel_windows)
            if channel_windows
            else sum(raw_metrics.ap_data_frames.get(bssid, 0) for bssid in unique_bssids)
        )
        packet_frames = (
            sum(window_packet_total(window) for window in channel_windows)
            if channel_windows
            else data_frames
        )
        eapol_frames = sum(window.eapol for window in channel_windows)
        unique_tx_mean = (
            round(
                mean([float(window.unique_transmitter_count) for window in channel_windows]),
                2,
            )
            if channel_windows
            else None
        )
        unique_rx_mean = (
            round(
                mean([float(window.unique_receiver_count) for window in channel_windows]),
                2,
            )
            if channel_windows
            else None
        )

        ticks = sorted({event.tick for event in channel_events if event.tick is not None})
        span_s = (ticks[-1] - ticks[0]) / 1000.0 if len(ticks) > 1 else 0.0

        channels.append(
            {
                "channel": channel,
                "score": score_channel(
                    beacon_rate, new_ap_rate, len(unique_bssids), rssi_stddev, data_frames
                ),
                "telemetry_events": len(channel_events),
                "raw_ap_observations": len(raw_events),
                "unique_aps": len(unique_bssids),
                "new_aps": new_aps,
                "beacons": beacon_count,
                "probes": sum(window.probes for window in channel_windows),
                "mgmt_frames": sum(window.mgmt_frames for window in channel_windows),
                "ctrl_frames": sum(window.ctrl_frames for window in channel_windows),
                "packet_frames": packet_frames,
                "data_frames": data_frames,
                "eapol_frames": eapol_frames,
                "dwell_s": round(dwell_s, 3),
                "event_span_s": round(span_s, 3),
                "beacons_per_s": round(beacon_rate, 3),
                "new_aps_per_s": round(new_ap_rate, 3),
                "packet_yield_per_s": round(packet_frames / dwell_s, 3) if dwell_s > 0 else 0.0,
                "data_yield_per_s": round(data_frames / dwell_s, 3) if dwell_s > 0 else 0.0,
                "eapol_yield_per_s": round(eapol_frames / dwell_s, 3) if dwell_s > 0 else 0.0,
                "rssi_mean": round(
                    mean(window_rssi_means or [float(value) for value in rssi_values]), 2
                ),
                "rssi_stddev": round(rssi_stddev, 2),
                "unique_tx_mean": unique_tx_mean,
                "unique_rx_mean": unique_rx_mean,
                "window_count": len(channel_windows),
            }
        )

    channels.sort(key=lambda item: (-item["score"], item["channel"]))

    ap_groups: dict[str, list[Observation]] = defaultdict(list)
    for event in all_observations:
        ap_groups[event.bssid].append(event)

    aps: list[dict[str, Any]] = []
    for bssid, events in ap_groups.items():
        ticks = [event.tick for event in events if event.tick is not None]
        rssi_values = [event.rssi for event in events]
        channels_seen = sorted({event.channel for event in events})
        last_tick = max(ticks) if ticks else None
        aps.append(
            {
                "bssid": bssid,
                "ssid": next((event.ssid for event in events if event.ssid), ""),
                "channels": channels_seen,
                "observations": len(events),
                "telemetry_observations": sum(1 for event in events if event.tick is not None),
                "data_frames": raw_metrics.ap_data_frames.get(bssid, 0),
                "rssi_mean": round(mean([float(value) for value in rssi_values]), 2),
                "rssi_stddev": round(pstdev([float(value) for value in rssi_values]), 2),
                "rssi_min": min(rssi_values) if rssi_values else None,
                "rssi_max": max(rssi_values) if rssi_values else None,
                "first_tick": min(ticks) if ticks else None,
                "last_tick": last_tick,
                "age_s": round((max_tick - last_tick) / 1000.0, 3)
                if max_tick is not None and last_tick is not None
                else None,
            }
        )

    aps.sort(key=lambda item: (-item["observations"], item["bssid"]))

    windows = (
        [window_derived_record(window) for window in window_records]
        if window_records
        else build_windows(ap_telemetry, first_seen_tick)
    )

    csi_events = csi_telemetry + csi_raw_observations
    csi_by_channel: dict[int, list[Observation]] = defaultdict(list)
    for event in csi_events:
        csi_by_channel[event.channel].append(event)

    csi_channels: list[dict[str, Any]] = []
    for channel in sorted(csi_by_channel):
        events = csi_by_channel[channel]
        sources = Counter(event.csi_source or "legacy" for event in events)
        rssi_values = [event.rssi for event in events]
        amp_means = [
            float(event.csi_amp_mean_x100) / 100.0
            for event in events
            if event.csi_amp_mean_x100 is not None
        ]
        amp_stds = [
            float(event.csi_amp_std_x100) / 100.0
            for event in events
            if event.csi_amp_std_x100 is not None
        ]
        csi_lengths = [event.csi_len for event in events if event.csi_len is not None]
        noise_floors = [event.noise_floor for event in events if event.noise_floor is not None]
        invalid_count = sum(1 for event in events if event.first_word_invalid)
        csi_channels.append(
            {
                "channel": channel,
                "events": len(events),
                "unique_macs": len({event.bssid for event in events if event.bssid}),
                "rssi_mean": round(mean([float(value) for value in rssi_values]), 2),
                "amp_mean": round(mean(amp_means), 2) if amp_means else None,
                "amp_std_mean": round(mean(amp_stds), 2) if amp_stds else None,
                "csi_len_mean": round(mean([float(value) for value in csi_lengths]), 2)
                if csi_lengths
                else None,
                "noise_floor_mean": round(mean([float(value) for value in noise_floors]), 2)
                if noise_floors
                else None,
                "first_word_invalid_events": invalid_count,
                "sources": dict(sources),
            }
        )

    csi_sources = Counter(event.csi_source or "legacy" for event in csi_events)
    signal_model = build_signal_model(
        window_records, telemetry_metrics, raw_metrics, ap_telemetry, csi_events
    )
    stability_runs = build_stability_runs(module_records, run_infos, raw_pcap_summaries)

    return {
        "input": {
            "telemetry_files": [str(path) for path in telemetry_files],
            "window_files": [str(path) for path in window_files],
            "raw_files": [str(path) for path in raw_files],
            "raw_pcap_files": [str(path) for path in raw_pcap_files],
            "module_files": [str(path) for path in module_files],
            "run_info_files": [str(path) for path in run_info_files],
            "malformed_jsonl_lines": malformed_jsonl,
        },
        "totals": {
            "telemetry_events": sum(telemetry_metrics.kinds.values()),
            "window_records": len(window_records),
            "telemetry_kinds": dict(telemetry_metrics.kinds),
            "mode_families": dict(telemetry_metrics.mode_families),
            "raw_ap_observations": len(ap_raw_observations),
            "unique_aps": len(ap_groups),
            "raw_data_frames": raw_metrics.data_frames,
            "channel_mismatches": channel_mismatches,
            "csi_events": len(csi_events),
            "csi_channels": len(csi_channels),
            "csi_first_word_invalid_events": sum(
                channel["first_word_invalid_events"] for channel in csi_channels
            ),
            "csi_sources": dict(csi_sources),
            "modules": dict(modules),
            "commands": dict(raw_metrics.commands),
            "action_outcomes": summarize_outcome_records(outcome_records),
            "selected_channels": dict(raw_metrics.selected_channels),
            "raw_pcap_artifacts": len(raw_pcap_summaries),
            "raw_pcap_total_packets": sum(
                int(summary.get("total_packets", 0)) for summary in raw_pcap_summaries
            ),
            "raw_pcap_eapol_like_frames": sum(
                int(summary.get("eapol_like_frames", 0)) for summary in raw_pcap_summaries
            ),
            "raw_pcap_protected_data_frames": sum(
                int(summary.get("protected_data_frames", 0)) for summary in raw_pcap_summaries
            ),
            "tick_start": min((event.tick for event in timed), default=None),
            "tick_end": max_tick,
        },
        "signal_model": signal_model,
        "sensing": {
            "wifi_states": dict(telemetry_metrics.wifi_states),
            "wifi_events": dict(telemetry_metrics.wifi_events),
            "session_ids": dict(telemetry_metrics.session_ids),
            "active_scan_ap_events": telemetry_metrics.kinds.get("active_scan_ap", 0),
            "packet_summary_events": len(telemetry_metrics.packet_summaries),
            "packet_summary_mean_data_frames": round(
                mean(
                    [
                        float(record["data_frames"])
                        for record in telemetry_metrics.packet_summaries
                    ]
                ),
                2,
            )
            if telemetry_metrics.packet_summaries
            else None,
            "packet_summary_mean_unique_tx": round(
                mean(
                    [
                        float(record["unique_transmitter_count"])
                        for record in telemetry_metrics.packet_summaries
                    ]
                ),
                2,
            )
            if telemetry_metrics.packet_summaries
            else None,
            "link_rssi_events": len(telemetry_metrics.link_rssi_values),
            "link_rssi_mean": round(
                mean([float(value) for value in telemetry_metrics.link_rssi_values]), 2
            )
            if telemetry_metrics.link_rssi_values
            else None,
            "link_rssi_stddev": round(
                pstdev([float(value) for value in telemetry_metrics.link_rssi_values]), 2
            )
            if telemetry_metrics.link_rssi_values
            else None,
            "link_ping_events": len(telemetry_metrics.link_ping_rtt_ms),
            "link_ping_rtt_mean_ms": round(
                mean([float(value) for value in telemetry_metrics.link_ping_rtt_ms]), 2
            )
            if telemetry_metrics.link_ping_rtt_ms
            else None,
            "link_ping_loss_mean_pct": round(
                mean([float(value) for value in telemetry_metrics.link_ping_loss_pct]), 2
            )
            if telemetry_metrics.link_ping_loss_pct
            else None,
            "speed_test_events": len(telemetry_metrics.speed_tests),
            "speed_test_mean_mbps": round(
                mean(
                    [
                        float(record["throughput_mbps_x100"]) / 100.0
                        for record in telemetry_metrics.speed_tests
                        if record["throughput_mbps_x100"] > 0
                    ]
                ),
                2,
            )
            if any(
                record["throughput_mbps_x100"] > 0 for record in telemetry_metrics.speed_tests
            )
            else None,
            "speed_test_requested_duration_ms_mean": round(
                mean(
                    [
                        float(record["duration_ms"])
                        for record in raw_metrics.throughput_commands
                        if record["duration_ms"] > 0
                    ]
                ),
                2,
            )
            if any(record["duration_ms"] > 0 for record in raw_metrics.throughput_commands)
            else None,
            "speed_test_reported_duration_ms_mean": round(
                mean(
                    [
                        float(record["duration_ms"])
                        for record in telemetry_metrics.speed_tests
                        if record["duration_ms"] > 0
                    ]
                ),
                2,
            )
            if any(record["duration_ms"] > 0 for record in telemetry_metrics.speed_tests)
            else None,
            "speed_test_bytes_mean": round(
                mean(
                    [
                        float(record["bytes"])
                        for record in telemetry_metrics.speed_tests
                        if record["bytes"] > 0
                    ]
                ),
                2,
            )
            if any(record["bytes"] > 0 for record in telemetry_metrics.speed_tests)
            else None,
        },
        "channels": channels,
        "csi_channels": csi_channels,
        "top_aps_by_observations": aps[:20],
        "windows": windows,
        "raw_pcaps": raw_pcap_summaries,
        "stability_runs": stability_runs,
        "recommendation": recommend_next_channel(channels),
    }


def build_windows(
    telemetry: list[Observation], first_seen_tick: dict[str, int]
) -> list[dict[str, Any]]:
    grouped: dict[tuple[int | None, str, int], list[Observation]] = defaultdict(list)
    for event in telemetry:
        active_channel = event.active_channel or event.channel
        grouped[(event.cycle, event.mode, active_channel)].append(event)

    windows: list[dict[str, Any]] = []
    for (cycle, mode, channel), events in sorted(
        grouped.items(), key=lambda item: min(event.tick or 0 for event in item[1])
    ):
        rssi_values = [event.rssi for event in events]
        dwell_s = dwell_seconds(events)
        event_ticks = [event.tick for event in events if event.tick is not None]
        first_tick = min(event_ticks) if event_ticks else None
        new_aps = {
            event.bssid
            for event in events
            if first_tick is not None and first_seen_tick.get(event.bssid) == event.tick
        }
        beacons = sum(1 for event in events if "beacon" in event.mode)
        unique_aps = {event.bssid for event in events}
        beacon_rate = beacons / dwell_s if dwell_s > 0 else 0.0
        new_ap_rate = len(new_aps) / dwell_s if dwell_s > 0 else 0.0
        rssi_stddev = pstdev([float(value) for value in rssi_values])

        windows.append(
            {
                "t": first_tick,
                "cycle": cycle,
                "mode": "sniff" if "beacon" in mode else mode,
                "ch": channel,
                "dwell_s": round(dwell_s, 3),
                "aps_seen": len(unique_aps),
                "new_aps": len(new_aps),
                "beacons": beacons,
                "probes": 0,
                "mgmt_frames": 0,
                "ctrl_frames": 0,
                "data_frames": 0,
                "eapol": 0,
                "packet_total": 0,
                "unique_transmitter_count": 0,
                "unique_receiver_count": 0,
                "rssi_mean": round(mean([float(value) for value in rssi_values]), 2),
                "rssi_min": min(rssi_values) if rssi_values else None,
                "rssi_max": max(rssi_values) if rssi_values else None,
                "rssi_spread": (max(rssi_values) - min(rssi_values)) if rssi_values else None,
                "rssi_stddev": round(rssi_stddev, 2),
                "beacon_yield_per_s": round(beacon_rate, 3),
                "packet_yield_per_s": 0.0,
                "data_yield_per_s": 0.0,
                "eapol_yield_per_s": 0.0,
                "score": score_channel(
                    beacon_rate, new_ap_rate, len(unique_aps), rssi_stddev, 0
                ),
                "score_x100": int(
                    round(
                        score_channel(
                            beacon_rate, new_ap_rate, len(unique_aps), rssi_stddev, 0
                        )
                        * 100
                    )
                ),
                "reason": "derived-from-events",
                "choice_reason": "",
                "policy_reason": "",
                "transport_kind": "passive",
                "action": "",
                "strategy": "",
            }
        )

    return windows


def recommend_next_channel(channels: list[dict[str, Any]]) -> dict[str, Any]:
    if not channels:
        return {"next_channel": 1, "reason": "no observations yet", "dwell_s": 6}

    sniffed = [
        channel
        for channel in channels
        if channel["telemetry_events"] > 0
        or channel.get("window_count", 0) > 0
        or channel.get("packet_frames", 0) > 0
    ]
    coarse_only = [
        channel
        for channel in channels
        if channel["telemetry_events"] == 0
        and channel.get("window_count", 0) == 0
        and channel.get("packet_frames", 0) == 0
    ]
    if coarse_only:
        best = max(
            coarse_only,
            key=lambda item: (item["raw_ap_observations"], item["unique_aps"], -item["channel"]),
        )
        return {
            "next_channel": best["channel"],
            "dwell_s": 6 if best["unique_aps"] < 5 else 10,
            "reason": "coarse scan saw APs but sniffer has not sampled this channel",
        }

    least_sampled = min(sniffed, key=lambda item: (item["dwell_s"], -item["score"]))
    best_scored = max(sniffed, key=lambda item: item["score"])
    if least_sampled["dwell_s"] < best_scored["dwell_s"] * 0.5:
        return {
            "next_channel": least_sampled["channel"],
            "dwell_s": 6,
            "reason": "exploration: channel has much less sniff dwell than the current best",
        }

    return {
        "next_channel": best_scored["channel"],
        "dwell_s": 15 if best_scored["beacons_per_s"] >= 8 else 10,
        "reason": "exploitation: highest useful-information score",
    }


def summarize_outcome_records(records: list["OutcomeRecord"]) -> dict[str, Any]:
    """Aggregate action-outcome records into per-action counts.

    The point of the outcome stream is that `empty` is a *result*, not a fault, so
    it is counted separately from `fault`. A report that only says "N actions ran"
    hides the distinction the firmware was fixed to make.
    """
    if not records:
        return {"outcome_records": 0, "by_action": [], "faults": 0, "empty": 0, "valid": 0}

    by_action: dict[str, dict[str, int]] = {}
    for record in records:
        bucket = by_action.setdefault(
            record.action or "?",
            {"total": 0, "valid": 0, "empty": 0, "unknown": 0, "fault": 0},
        )
        bucket["total"] += 1
        if record.observation == "valid":
            bucket["valid"] += 1
        elif record.observation == "empty":
            bucket["empty"] += 1
        elif record.observation == "failed" or record.execution in ("timeout", "error"):
            bucket["fault"] += 1
        else:
            bucket["unknown"] += 1

    totals = {
        "outcome_records": len(records),
        "by_action": [
            {"action": action, **counts} for action, counts in sorted(by_action.items())
        ],
        "valid": sum(c["valid"] for c in by_action.values()),
        "empty": sum(c["empty"] for c in by_action.values()),
        "fault": sum(c["fault"] for c in by_action.values()),
        "unknown": sum(c["unknown"] for c in by_action.values()),
    }
    return totals


def print_markdown(summary: dict[str, Any], top: int) -> str:
    lines: list[str] = []
    totals = summary["totals"]
    recommendation = summary["recommendation"]
    signal_model = summary.get("signal_model", {})

    lines.append("# FlipperGotchi Capture Analysis")
    lines.append("")
    lines.append("## Totals")
    lines.append("")
    lines.append(f"- Telemetry events: {totals['telemetry_events']}")
    lines.append(f"- Window records: {totals.get('window_records', 0)}")
    lines.append(f"- Raw AP observations: {totals['raw_ap_observations']}")
    lines.append(f"- Unique APs/BSSIDs: {totals['unique_aps']}")
    lines.append(f"- Raw AP/client frame lines: {totals['raw_data_frames']}")
    lines.append(f"- Channel mismatches: {totals.get('channel_mismatches', 0)}")
    lines.append(
        f"- Raw frame PCAPs: {totals.get('raw_pcap_artifacts', 0)}, "
        f"total packets {totals.get('raw_pcap_total_packets', 0)}, "
        f"EAPOL-like {totals.get('raw_pcap_eapol_like_frames', 0)}, "
        f"protected data {totals.get('raw_pcap_protected_data_frames', 0)}"
    )
    lines.append(
        f"- CSI events: {totals.get('csi_events', 0)} across "
        f"{totals.get('csi_channels', 0)} channels "
        f"({totals.get('csi_first_word_invalid_events', 0)} first-word-invalid)"
    )
    if totals.get("csi_sources"):
        lines.append(f"- CSI sources: {totals['csi_sources']}")
    if totals.get("mode_families"):
        lines.append(f"- Mode families: {totals['mode_families']}")
    lines.append(f"- Modules: {totals.get('modules', {})}")
    lines.append(
        f"- Action outcomes: {totals.get('action_outcomes', {}).get('outcome_records', 0)} "
        f"({totals.get('action_outcomes', {}).get('valid', 0)} valid, "
        f"{totals.get('action_outcomes', {}).get('empty', 0)} empty, "
        f"{totals.get('action_outcomes', {}).get('fault', 0)} fault)"
    )
    lines.append(f"- Commands seen: {totals['commands']}")
    lines.append("")
    if signal_model:
        passive = signal_model.get("passive", {})
        router_link = signal_model.get("router_link", {})
        csi = signal_model.get("csi", {})
        lines.append("## Signal Model")
        lines.append("")
        lines.append(
            f"- Passive RSSI: {passive.get('passive_rssi_mean')} dBm mean, "
            f"range {passive.get('passive_rssi_min')}..{passive.get('passive_rssi_max')}, "
            f"spread mean {passive.get('rssi_spread_mean')}"
        )
        lines.append(
            f"- Passive yields: beacon {passive.get('beacon_yield_per_s')}/s, "
            f"packet {passive.get('packet_yield_per_s')}/s, "
            f"data {passive.get('data_yield_per_s')}/s, "
            f"EAPOL {passive.get('eapol_yield_per_s')}/s"
        )
        lines.append(
            f"- Router link: RSSI_LINK mean {router_link.get('link_rssi_mean')} dBm "
            f"(sd {router_link.get('link_rssi_stddev')}), ping RTT mean "
            f"{router_link.get('link_ping_rtt_mean_ms')} ms, loss mean "
            f"{router_link.get('link_ping_loss_mean_pct')}%, throughput mean "
            f"{router_link.get('speed_test_mean_mbps')} Mbps, requested duration mean "
            f"{router_link.get('speed_test_requested_duration_ms_mean')} ms, reported duration mean "
            f"{router_link.get('speed_test_reported_duration_ms_mean')} ms"
        )
        lines.append("")
        lines.append("### CSI Buckets")
        lines.append("")
        lines.append(
            "| bucket | events | chans | MACs | RSSI mean | amp mean x100 | amp std x100 | noise floor | invalid |"
        )
        lines.append("|---|---:|---|---:|---:|---:|---:|---:|---:|")
        for bucket_name in (
            "passive_summary",
            "passive_raw",
            "router_summary",
            "router_raw",
        ):
            bucket = csi.get(bucket_name)
            if not bucket:
                continue
            channels = ",".join(str(channel) for channel in bucket.get("channels", []))
            lines.append(
                f"| {bucket_name} | {bucket.get('events', 0)} | {channels} | "
                f"{bucket.get('unique_macs')} | {bucket.get('rssi_mean')} | "
                f"{bucket.get('csi_amp_mean_x100_mean')} | {bucket.get('csi_amp_std_x100_mean')} | "
                f"{bucket.get('noise_floor_mean')} | {bucket.get('first_word_invalid_count')} |"
            )
        lines.append("")
    sensing = summary.get("sensing", {})
    if sensing:
        lines.append("## Router And CSI Session")
        lines.append("")
        lines.append(f"- Wi-Fi states: {sensing.get('wifi_states', {})}")
        lines.append(f"- Wi-Fi events: {sensing.get('wifi_events', {})}")
        lines.append(f"- Session ids: {sensing.get('session_ids', {})}")
        lines.append(
            f"- Link RSSI: {sensing.get('link_rssi_events', 0)} events, "
            f"mean {sensing.get('link_rssi_mean')}, sd {sensing.get('link_rssi_stddev')}"
        )
        lines.append(
            f"- Active scan AP discoveries: {sensing.get('active_scan_ap_events', 0)}; "
            f"packet summaries: {sensing.get('packet_summary_events', 0)} "
            f"(mean data frames {sensing.get('packet_summary_mean_data_frames')}, "
            f"mean unique tx {sensing.get('packet_summary_mean_unique_tx')})"
        )
        lines.append(
            f"- Link ping: {sensing.get('link_ping_events', 0)} events, "
            f"RTT mean {sensing.get('link_ping_rtt_mean_ms')} ms, "
            f"loss mean {sensing.get('link_ping_loss_mean_pct')}%"
        )
        lines.append(
            f"- Speed tests: {sensing.get('speed_test_events', 0)} events, "
            f"throughput mean {sensing.get('speed_test_mean_mbps')} Mbps, "
            f"requested duration mean {sensing.get('speed_test_requested_duration_ms_mean')} ms, "
            f"reported duration mean {sensing.get('speed_test_reported_duration_ms_mean')} ms, "
            f"bytes mean {sensing.get('speed_test_bytes_mean')}"
        )
    lines.append("")
    lines.append("## Channel Scores")
    lines.append("")
    lines.append(
        "| ch | score | APs | new | beacons | packets | data | EAPOL | dwell s | pkt/s | data/s | RSSI mean |"
    )
    lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for channel in summary["channels"]:
        lines.append(
            "| {channel} | {score} | {unique_aps} | {new_aps} | {beacons} | "
            "{packet_frames} | {data_frames} | {eapol_frames} | {dwell_s} | "
            "{packet_yield_per_s} | {data_yield_per_s} | {rssi_mean} |".format(**channel)
        )

    lines.append("")
    lines.append("## Recommendation")
    lines.append("")
    lines.append(
        f"- Next channel: {recommendation['next_channel']} for about {recommendation['dwell_s']}s"
    )
    lines.append(f"- Reason: {recommendation['reason']}")
    lines.append("")
    if summary.get("csi_channels"):
        lines.append("## CSI Summary")
        lines.append("")
        lines.append(
            "| ch | events | MACs | RSSI mean | amp mean | amp std mean | csi len mean | noise floor | invalid |"
        )
        lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for channel in summary["csi_channels"]:
            lines.append(
                "| {channel} | {events} | {unique_macs} | {rssi_mean} | {amp_mean} | "
                "{amp_std_mean} | {csi_len_mean} | {noise_floor_mean} | "
                "{first_word_invalid_events} |".format(**channel)
            )
        lines.append("")
    if summary.get("raw_pcaps"):
        lines.append("## Raw Frame PCAPs")
        lines.append("")
        lines.append(
            "| packets | mgmt | ctrl | data | protected | EAPOL-like | linktype | path |"
        )
        lines.append("|---:|---:|---:|---:|---:|---:|---:|---|")
        for pcap in summary["raw_pcaps"]:
            lines.append(
                f"| {pcap['total_packets']} | {pcap['mgmt_frames']} | {pcap['ctrl_frames']} | "
                f"{pcap['data_frames']} | {pcap['protected_data_frames']} | "
                f"{pcap['eapol_like_frames']} | {pcap['linktype']} | {pcap['path']} |"
            )
        lines.append("")
    if summary.get("stability_runs"):
        lines.append("## Stability Runs")
        lines.append("")
        lines.append(
            "| run | action | stream | wait s | ch | transport | raw bytes | trunc | packets | data | protected | EAPOL-like | stream error |"
        )
        lines.append("|---|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---|")
        for run in summary["stability_runs"]:
            lines.append(
                f"| {run['run_name']} | {run['action'] or ''} | "
                f"{'yes' if run['capture_stream'] else 'no'} | "
                f"{run['wait_seconds'] if run['wait_seconds'] is not None else ''} | "
                f"{run['channel'] if run['channel'] is not None else ''} | "
                f"{run['transport_kind'] or ''} | {run['raw_frame_bytes']} | "
                f"{'yes' if run['raw_frame_truncated'] else 'no'} | "
                f"{run['raw_pcap_total_packets']} | {run['raw_pcap_data_frames']} | "
                f"{run['raw_pcap_protected_data_frames']} | "
                f"{run['raw_pcap_eapol_like_frames']} | "
                f"{run['stream_error'] or ''} |"
            )
        lines.append("")
    lines.append("## Session Windows")
    lines.append("")
    for window in summary["windows"][:top]:
        lines.append(
            "- "
            + json.dumps(
                {
                    "t": window["t"],
                    "mode": window["mode"],
                    "ch": window["ch"],
                    "dwell_s": window["dwell_s"],
                    "aps_seen": window["aps_seen"],
                    "new_aps": window["new_aps"],
                    "beacons": window["beacons"],
                    "probes": window["probes"],
                    "mgmt_frames": window.get("mgmt_frames"),
                    "ctrl_frames": window.get("ctrl_frames"),
                    "data_frames": window["data_frames"],
                    "eapol": window.get("eapol"),
                    "rssi_mean": window["rssi_mean"],
                    "rssi_spread": window.get("rssi_spread"),
                    "packet_yield_per_s": window.get("packet_yield_per_s"),
                    "data_yield_per_s": window.get("data_yield_per_s"),
                    "eapol_yield_per_s": window.get("eapol_yield_per_s"),
                    "score": window["score"],
                },
                separators=(",", ":"),
            )
        )

    lines.append("")
    lines.append("## Top APs")
    lines.append("")
    lines.append("| observations | ch | RSSI mean | RSSI sd | age s | BSSID | SSID |")
    lines.append("|---:|---:|---:|---:|---:|---|---|")
    for ap in summary["top_aps_by_observations"][:top]:
        channels = ",".join(str(channel) for channel in ap["channels"])
        lines.append(
            f"| {ap['observations']} | {channels} | {ap['rssi_mean']} | "
            f"{ap['rssi_stddev']} | {ap['age_s']} | {ap['bssid']} | {ap['ssid']} |"
        )

    return "\n".join(lines) + "\n"


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        for record in records:
            file.write(json.dumps(record, separators=(",", ":")) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="Pulled app-data dir or direct .jsonl/.log/.pcap files",
    )
    parser.add_argument("--json-out", type=Path, help="Write machine-readable summary JSON")
    parser.add_argument("--md-out", type=Path, help="Write Markdown report")
    parser.add_argument("--windows-out", type=Path, help="Write aggregate window JSONL")
    parser.add_argument("--top", type=int, default=12, help="Number of AP/window rows to print")
    args = parser.parse_args()

    telemetry_files, window_files, raw_files, raw_pcap_files, module_files, run_info_files = (
        discover_files(args.paths)
    )

    telemetry: list[Observation] = []
    telemetry_metrics = TelemetryMetrics()
    window_records: list[WindowRecord] = []
    malformed_jsonl = 0
    for path in telemetry_files:
        parsed, metrics, malformed = parse_jsonl_file(path)
        telemetry.extend(parsed)
        telemetry_metrics.kinds.update(metrics.kinds)
        telemetry_metrics.mode_families.update(metrics.mode_families)
        telemetry_metrics.wifi_states.update(metrics.wifi_states)
        telemetry_metrics.wifi_events.update(metrics.wifi_events)
        telemetry_metrics.link_rssi_values.extend(metrics.link_rssi_values)
        telemetry_metrics.link_ping_rtt_ms.extend(metrics.link_ping_rtt_ms)
        telemetry_metrics.link_ping_loss_pct.extend(metrics.link_ping_loss_pct)
        telemetry_metrics.packet_summaries.extend(metrics.packet_summaries)
        telemetry_metrics.speed_tests.extend(metrics.speed_tests)
        telemetry_metrics.session_ids.update(metrics.session_ids)
        malformed_jsonl += malformed

    for path in window_files:
        parsed, malformed = parse_window_jsonl_file(path)
        window_records.extend(parsed)
        malformed_jsonl += malformed

    module_records: list[ModuleRecord] = []
    outcome_records: list[OutcomeRecord] = []
    for path in module_files:
        parsed, outcomes, malformed = parse_module_jsonl_file(path)
        module_records.extend(parsed)
        outcome_records.extend(outcomes)
        malformed_jsonl += malformed

    run_infos: list[RunInfoRecord] = []
    for path in run_info_files:
        parsed = parse_run_info_file(path)
        if parsed is not None:
            run_infos.append(parsed)

    telemetry_stems = {path.stem for path in telemetry_files}
    raw_observations: list[Observation] = []
    raw_metrics = RawMetrics()
    for path in raw_files:
        parsed, metrics = parse_raw_file(path)
        raw_observations.extend(
            event for event in parsed if Path(event.source).stem not in telemetry_stems
        )
        raw_metrics.commands.update(metrics.commands)
        raw_metrics.data_frames += metrics.data_frames
        raw_metrics.ap_data_frames.update(metrics.ap_data_frames)
        raw_metrics.selected_channels.update(metrics.selected_channels)
        raw_metrics.throughput_commands.extend(metrics.throughput_commands)

    raw_pcap_summaries: list[dict[str, Any]] = []
    for path in raw_pcap_files:
        try:
            raw_pcap_summaries.append(summarize_raw_pcap(path))
        except Exception as exc:
            raw_pcap_summaries.append(
                {
                    "path": str(path),
                    "linktype": None,
                    "total_packets": 0,
                    "mgmt_frames": 0,
                    "ctrl_frames": 0,
                    "data_frames": 0,
                    "protected_data_frames": 0,
                    "eapol_like_frames": 0,
                    "short_packets": 0,
                    "error": str(exc),
                }
            )

    summary = build_summary(
        telemetry,
        telemetry_metrics,
        window_records,
        outcome_records,
        raw_observations,
        raw_metrics,
        raw_pcap_summaries,
        module_records,
        run_infos,
        malformed_jsonl,
        telemetry_files,
        window_files,
        raw_files,
        raw_pcap_files,
        module_files,
        run_info_files,
    )
    markdown = print_markdown(summary, args.top)
    print(markdown)

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(markdown, encoding="utf-8")

    if args.windows_out:
        write_jsonl(args.windows_out, summary["windows"])

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
