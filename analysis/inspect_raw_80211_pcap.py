#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Inspect bounded raw-ish 802.11 PCAP artifacts retained by FlipperGotchi."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fgutil  # noqa: E402


def summarize_80211_packets(path: Path) -> dict[str, Any]:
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
        "data_subtypes": {},
    }

    subtype_counts: Counter[int] = Counter()

    for packet in packets:
        if len(packet) < 2:
            summary["short_packets"] += 1
            continue

        frame_control = packet[0] | (packet[1] << 8)
        frame_type = (frame_control >> 2) & 0x3
        subtype = (frame_control >> 4) & 0xF
        flags = packet[1]
        protected = (flags & 0x40) != 0

        if frame_type == 0:
            summary["mgmt_frames"] += 1
            continue
        if frame_type == 1:
            summary["ctrl_frames"] += 1
            continue
        if frame_type != 2:
            continue

        summary["data_frames"] += 1
        subtype_counts[subtype] += 1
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

    summary["data_subtypes"] = {
        str(subtype): count for subtype, count in sorted(subtype_counts.items())
    }
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap_paths", nargs="+", type=Path, help="Raw-ish 802.11 PCAP path(s)")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    args = parser.parse_args()

    summaries = [summarize_80211_packets(path) for path in args.pcap_paths]
    if args.json:
        print(json.dumps(summaries if len(summaries) > 1 else summaries[0], indent=2))
        return 0

    for summary in summaries:
        print(summary["path"])
        print(f"- Linktype: {summary['linktype']}")
        print(f"- Total packets: {summary['total_packets']}")
        print(f"- Mgmt: {summary['mgmt_frames']}")
        print(f"- Ctrl: {summary['ctrl_frames']}")
        print(f"- Data: {summary['data_frames']}")
        print(f"- Protected data: {summary['protected_data_frames']}")
        print(f"- EAPOL-like: {summary['eapol_like_frames']}")
        print(f"- Short packets: {summary['short_packets']}")
        print(f"- Data subtypes: {summary['data_subtypes']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
