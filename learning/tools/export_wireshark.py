#!/usr/bin/env python3
"""Export FlipperGotchi telemetry into Wireshark-openable pseudo-PCAP files.

Current FlipperGotchi logs contain text telemetry, not raw 802.11 frame bytes.
This script therefore does not try to reconstruct real Wi-Fi packets. Instead,
it wraps each telemetry/analysis record as a small Ethernet/IPv4/UDP packet
whose UDP payload is JSON. Wireshark can open the PCAP, preserve timing, filter
by UDP port, and inspect/follow the JSON payloads.
"""

from __future__ import annotations

import argparse
import csv
import json
import socket
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


PCAP_MAGIC_USEC = 0xA1B2C3D4
LINKTYPE_ETHERNET = 1
ETHERTYPE_IPV4 = 0x0800
IP_PROTOCOL_UDP = 17
UDP_PORT_TELEMETRY = 57770
UDP_PORT_WINDOWS = 57771
UDP_PORT_CHANNELS = 57772
UDP_PORT_APS = 57773


@dataclass
class PacketRecord:
    timestamp_ms: int
    src_ip: str
    dst_ip: str
    src_port: int
    dst_port: int
    payload: bytes


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows

    with path.open("r", encoding="utf-8", errors="replace") as file:
        for line_no, line in enumerate(file, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                rows.append(
                    {
                        "type": "parse_error",
                        "source": str(path),
                        "line": line_no,
                        "error": str(error),
                        "raw": line,
                    }
                )
                continue

            row.setdefault("source", str(path))
            rows.append(row)

    return rows


def discover_pull_root(path: Path) -> tuple[Path, Path]:
    """Return (pull_root, app_data_dir)."""
    path = path.resolve()
    if (path / "telemetry").is_dir() and (path / "logs").is_dir():
        return path.parent, path
    if (path / "flippergotchi" / "telemetry").is_dir():
        return path, path / "flippergotchi"
    return path, path


def load_telemetry(app_data_dir: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted((app_data_dir / "telemetry").glob("*.jsonl")):
        rows.extend(load_jsonl(path))

    rows.sort(key=lambda row: int(row.get("tick") or row.get("t") or 0))
    return rows


def load_analysis_summary(pull_root: Path) -> dict[str, Any]:
    path = pull_root / "analysis_summary.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def load_analysis_windows(pull_root: Path) -> list[dict[str, Any]]:
    return load_jsonl(pull_root / "analysis_windows.jsonl")


def load_on_device_windows(app_data_dir: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted((app_data_dir / "windows").glob("*.jsonl")):
        rows.extend(load_jsonl(path))

    rows.sort(key=lambda row: int(row.get("tick") or row.get("t") or 0))
    return rows


def safe_channel(row: dict[str, Any]) -> int:
    for key in ("channel", "ch", "active_channel"):
        try:
            channel = int(row.get(key) or 0)
        except (TypeError, ValueError):
            channel = 0
        if 0 < channel <= 255:
            return channel

    channels = row.get("channels")
    if isinstance(channels, list) and channels:
        try:
            channel = int(channels[0])
        except (TypeError, ValueError):
            channel = 0
        if 0 < channel <= 255:
            return channel

    return 0


def timestamp_ms(row: dict[str, Any], fallback_index: int) -> int:
    for key in ("tick", "t"):
        try:
            value = row.get(key)
            if value is not None:
                return int(float(value))
        except (TypeError, ValueError):
            pass
    return fallback_index * 1000


def normalize_record(record_type: str, row: dict[str, Any], index: int) -> dict[str, Any]:
    normalized = dict(row)
    normalized["fg_type"] = record_type
    normalized["fg_index"] = index
    normalized.setdefault("channel", safe_channel(row))
    return normalized


def json_payload(record: dict[str, Any]) -> bytes:
    return (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
        "utf-8", errors="replace"
    )


def ipv4_checksum(header: bytes) -> int:
    if len(header) % 2:
        header += b"\x00"

    total = 0
    for i in range(0, len(header), 2):
        total += (header[i] << 8) + header[i + 1]
        total = (total & 0xFFFF) + (total >> 16)

    return (~total) & 0xFFFF


def mac_for_record(prefix: int, channel: int) -> bytes:
    return bytes([0x02, 0x46, 0x47, prefix & 0xFF, channel & 0xFF, 0x01])


def build_ipv4_udp_frame(record: PacketRecord, channel: int, mac_prefix: int) -> bytes:
    dst_mac = b"\x02\x46\x47\xff\xff\xff"
    src_mac = mac_for_record(mac_prefix, channel)
    ethernet = dst_mac + src_mac + struct.pack("!H", ETHERTYPE_IPV4)

    src_ip = socket.inet_aton(record.src_ip)
    dst_ip = socket.inet_aton(record.dst_ip)
    udp_length = 8 + len(record.payload)
    ip_total_length = 20 + udp_length

    ip_header_without_checksum = struct.pack(
        "!BBHHHBBH4s4s",
        0x45,
        0,
        ip_total_length,
        0,
        0,
        64,
        IP_PROTOCOL_UDP,
        0,
        src_ip,
        dst_ip,
    )
    checksum = ipv4_checksum(ip_header_without_checksum)
    ip_header = struct.pack(
        "!BBHHHBBH4s4s",
        0x45,
        0,
        ip_total_length,
        0,
        0,
        64,
        IP_PROTOCOL_UDP,
        checksum,
        src_ip,
        dst_ip,
    )

    udp_header = struct.pack(
        "!HHHH", record.src_port, record.dst_port, udp_length, 0
    )
    frame = ethernet + ip_header + udp_header + record.payload

    if len(frame) < 60:
        frame += b"\x00" * (60 - len(frame))

    return frame


def write_pcap(path: Path, records: Iterable[PacketRecord], base_epoch_s: int) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0

    with path.open("wb") as file:
        file.write(
            struct.pack(
                "<IHHIIII",
                PCAP_MAGIC_USEC,
                2,
                4,
                0,
                0,
                65535,
                LINKTYPE_ETHERNET,
            )
        )

        for count, record in enumerate(records, start=1):
            timestamp_ms_value = max(0, record.timestamp_ms)
            ts_sec = base_epoch_s + timestamp_ms_value // 1000
            ts_usec = (timestamp_ms_value % 1000) * 1000
            channel = int(record.src_ip.split(".")[2])
            mac_prefix = record.dst_port & 0xFF
            frame = build_ipv4_udp_frame(record, channel, mac_prefix)
            file.write(struct.pack("<IIII", ts_sec, ts_usec, len(frame), len(frame)))
            file.write(frame)

    return count


def build_records(
    rows: list[dict[str, Any]],
    record_type: str,
    dst_port: int,
    src_host: int,
) -> list[PacketRecord]:
    records: list[PacketRecord] = []

    for index, row in enumerate(rows, start=1):
        channel = safe_channel(row)
        normalized = normalize_record(record_type, row, index)
        records.append(
            PacketRecord(
                timestamp_ms=timestamp_ms(row, index),
                src_ip=f"10.70.{channel}.{src_host}",
                dst_ip="10.70.255.1",
                src_port=40000 + min(channel, 255),
                dst_port=dst_port,
                payload=json_payload(normalized),
            )
        )

    return records


def write_tsv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        for index, row in enumerate(rows, start=1):
            normalized = dict(row)
            normalized.setdefault("fg_index", index)
            normalized.setdefault("channel", safe_channel(row))
            writer.writerow(normalized)


def write_notes(path: Path, outputs: dict[str, int]) -> None:
    path.write_text(
        "\n".join(
            [
                "# FlipperGotchi Wireshark Export",
                "",
                "These PCAP files are pseudo-packets for analysis. They are not raw 802.11 captures.",
                "Each Ethernet/IPv4/UDP packet contains one JSON telemetry record as UDP payload.",
                "",
                "## Files",
                "",
                f"- `telemetry_events.pcap`: {outputs.get('telemetry_events.pcap', 0)} event packets",
                f"- `analysis_windows.pcap`: {outputs.get('analysis_windows.pcap', 0)} aggregate-window packets",
                f"- `channel_summary.pcap`: {outputs.get('channel_summary.pcap', 0)} channel-summary packets",
                f"- `top_aps.pcap`: {outputs.get('top_aps.pcap', 0)} AP-summary packets",
                "- `*.tsv`: spreadsheet-friendly indexes with the same data",
                "",
                "FlipperGotchi v0.4 writes on-device dwell windows under `/ext/apps_data/flippergotchi/windows/windows_N.jsonl`.",
                "When present in a fresh SD pull, those records are exported into `analysis_windows.pcap` on UDP port `57771`.",
                "",
                "## Wireshark Filters",
                "",
                "- Telemetry events: `udp.dstport == 57770`",
                "- Aggregate windows: `udp.dstport == 57771`",
                "- Channel summaries: `udp.dstport == 57772`",
                "- AP summaries: `udp.dstport == 57773`",
                "- Channel 1 pseudo-source: `ip.src == 10.70.1.1`",
                "- Channel 6 pseudo-source: `ip.src == 10.70.6.1`",
                "- Payload contains an SSID/BSSID text: `frame contains \"NUMERICABLE\"`",
                "",
                "Tip: right-click a UDP packet and use Follow -> UDP Stream to read the JSON payloads.",
                "",
                "## Manual GUI Workflow",
                "",
                "Wireshark GUI and tshark use the same dissectors and display-filter semantics.",
                "Open `telemetry_events.pcap`, filter with `udp.dstport == 57770`, then narrow by channel with filters such as `ip.src == 10.70.6.1`.",
                "Use Follow -> UDP Stream to inspect JSON records, and Statistics -> I/O Graphs to graph channel/window activity over time.",
                "",
                "## Python Workflow",
                "",
                "Python automation uses tshark through pyshark, not the GUI process itself.",
                "Verify setup with:",
                "",
                "```powershell",
                "python .\\tools\\verify_wireshark_setup.py .\\experiments\\flipper_sd\\pull_<timestamp>\\wireshark",
                "```",
                "",
                "Inspect packets with:",
                "",
                "```powershell",
                "python .\\tools\\inspect_wireshark.py .\\experiments\\flipper_sd\\pull_<timestamp>\\wireshark --backend auto --display-filter \"udp.dstport == 57770\"",
                "```",
                "",
                "If tshark is installed but not on PATH, pass `--tshark-path \"C:\\Program Files\\Wireshark\\tshark.exe\"`.",
                "",
            ]
        ),
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Pulled flippergotchi dir or pull root")
    parser.add_argument(
        "--out-dir",
        type=Path,
        help="Output directory, default: <pull_root>/wireshark",
    )
    parser.add_argument(
        "--base-epoch",
        type=int,
        default=int(time.time()),
        help="Unix timestamp used as PCAP base time for Flipper tick offsets",
    )
    args = parser.parse_args()

    pull_root, app_data_dir = discover_pull_root(args.input)
    out_dir = args.out_dir or pull_root / "wireshark"
    out_dir.mkdir(parents=True, exist_ok=True)

    telemetry_rows = load_telemetry(app_data_dir)
    windows_rows = load_analysis_windows(pull_root) + load_on_device_windows(app_data_dir)
    summary = load_analysis_summary(pull_root)
    channels_rows = list(summary.get("channels") or [])
    aps_rows = list(summary.get("top_aps_by_observations") or [])

    outputs: dict[str, int] = {}
    exports = [
        (
            "telemetry_events.pcap",
            build_records(telemetry_rows, "telemetry_event", UDP_PORT_TELEMETRY, 1),
            telemetry_rows,
            [
                "fg_index",
                "tick",
                "cycle",
                "stage",
                "active_channel",
                "channel",
                "rssi",
                "bssid",
                "ssid",
                "dwell_ms",
                "source",
            ],
            "telemetry_events.tsv",
        ),
        (
            "analysis_windows.pcap",
            build_records(windows_rows, "analysis_window", UDP_PORT_WINDOWS, 2),
            windows_rows,
            [
                "fg_index",
                "t",
                "cycle",
                "mode",
                "ch",
                "dwell_s",
                "aps_seen",
                "new_aps",
                "beacons",
                "probes",
                "data_frames",
                "eapol",
                "rssi_mean",
                "rssi_stddev",
                "score",
                "score_x100",
                "reason",
                "source",
            ],
            "analysis_windows.tsv",
        ),
        (
            "channel_summary.pcap",
            build_records(channels_rows, "channel_summary", UDP_PORT_CHANNELS, 3),
            channels_rows,
            [
                "fg_index",
                "channel",
                "score",
                "telemetry_events",
                "raw_ap_observations",
                "unique_aps",
                "new_aps",
                "beacons",
                "probes",
                "data_frames",
                "dwell_s",
                "beacons_per_s",
                "new_aps_per_s",
                "rssi_mean",
                "rssi_stddev",
            ],
            "channel_summary.tsv",
        ),
        (
            "top_aps.pcap",
            build_records(aps_rows, "ap_summary", UDP_PORT_APS, 4),
            aps_rows,
            [
                "fg_index",
                "bssid",
                "ssid",
                "channels",
                "observations",
                "telemetry_observations",
                "data_frames",
                "rssi_mean",
                "rssi_stddev",
                "rssi_min",
                "rssi_max",
                "first_tick",
                "last_tick",
                "age_s",
            ],
            "top_aps.tsv",
        ),
    ]

    for pcap_name, records, rows, fields, tsv_name in exports:
        outputs[pcap_name] = write_pcap(out_dir / pcap_name, records, args.base_epoch)
        write_tsv(out_dir / tsv_name, rows, fields)

    write_notes(out_dir / "README.md", outputs)

    print(f"Wrote Wireshark export to {out_dir}")
    for name, count in outputs.items():
        print(f"- {name}: {count} packets")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
