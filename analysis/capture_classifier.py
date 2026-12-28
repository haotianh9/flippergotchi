#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Airgorah-style crackable-material classification for captured 802.11 frames.

This module classifies whether a capture contains material that *could* be
taken offline for WPA password recovery:

  * a 4-way handshake carrying M2 plus M1 or M3 for the same (BSSID, station),
  * a PMKID KDE in an EAPOL-Key frame with descriptor version 1, 2 or 3.

It deliberately does no password recovery and emits no hashcat lines. It is
offline, dependency-free, and safe to run on pseudonymous exports.

The state transitions mirror Airgorah's ``handshake.rs``: per-pair M1-M4
bitmasks are monotonic, PMKID is tracked independently, and the first valid
non-hidden ESSID wins. Unlike Airgorah, this module keeps pcap timestamps so
FlipperGotchi can place "first crackable material" on a Walk Survey timeline.

Usage:
    python analysis/capture_classifier.py <bundle_or_pcap> --json-out report.json
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import extract_handshake  # noqa: E402

LINKTYPE_IEEE802_11 = 105
LINKTYPE_RADIOTAP = 127
PMKID_OUI = bytes.fromhex("000fac") + b"\x04"

KEY_PAIRWISE = 0x0008
KEY_ACK = 0x0080
KEY_MIC = 0x0100
KEY_SECURE = 0x0200

CLASSIFIER_ID = "airgorah-style-bitmask-v1"
CRACKABLE_RULE = (
    "handshake: M2 plus M1 or M3 for the same (bssid, station); "
    "pmkid: nonzero PMKID KDE with EAPOL-Key descriptor version 1..3"
)


def classify_message(key_info: int) -> int | None:
    """Return the 4-way handshake message number from EAPOL-Key bits."""
    if not key_info & KEY_PAIRWISE:
        return None
    ack = bool(key_info & KEY_ACK)
    mic = bool(key_info & KEY_MIC)
    secure = bool(key_info & KEY_SECURE)
    if ack and not mic:
        return 1
    if not ack and mic and not secure:
        return 2
    if ack and mic:
        return 3
    if not ack and mic and secure:
        return 4
    return None


def has_crackable_pmkid(key_info: int, key_data: bytes) -> bool:
    """True when a PMKID KDE is present and WPA3-SAE is excluded."""
    descriptor_version = key_info & 0x0007
    if descriptor_version not in (1, 2, 3):
        return False
    index = key_data.find(PMKID_OUI)
    if index < 0 or len(key_data) < index + 20:
        return False
    return any(key_data[index + 4 : index + 20])


def read_pcap_records(path: Path) -> tuple[int | None, list[tuple[int, bytes]]]:
    """Return (linktype, [(timestamp_ms, frame)]) for a classic libpcap file.

    Accepts both byte orders and microsecond/nanosecond magic values. A
    truncated trailing record is treated as end-of-capture, matching fgutil.
    """
    raw = Path(path).read_bytes()
    if len(raw) < 24:
        return None, []
    little = struct.unpack("<I", raw[:4])[0]
    big = struct.unpack(">I", raw[:4])[0]
    if little in (0xA1B2C3D4, 0xA1B23C4D):
        endian, divisor = "<", 1000
    elif big in (0xA1B2C3D4, 0xA1B23C4D):
        endian, divisor = ">", 1000
    elif little == 0x4D3CB2A1 or big == 0x4D3CB2A1:
        endian, divisor = ("<", 1000000) if little == 0x4D3CB2A1 else (">", 1000000)
    else:
        return None, []

    _magic, _vmaj, _vmin, _tz, _sig, _snaplen, linktype = struct.unpack(
        f"{endian}IHHIIII", raw[:24]
    )
    offset = 24
    records: list[tuple[int, bytes]] = []
    while offset + 16 <= len(raw):
        ts_sec, ts_fraction, incl_len, _orig_len = struct.unpack(
            f"{endian}IIII", raw[offset : offset + 16]
        )
        offset += 16
        if offset + incl_len > len(raw):
            break
        timestamp_ms = ts_sec * 1000 + ts_fraction // divisor
        records.append((timestamp_ms, raw[offset : offset + incl_len]))
        offset += incl_len
    return linktype, records


def utc_time_to_ms(value: str) -> int | None:
    """Parse the device's YYYY-MM-DDTHH:MM:SSZ UTC string to epoch ms."""
    if not value:
        return None
    try:
        moment = datetime.strptime(value.strip(), "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None
    return int(moment.timestamp() * 1000)


def _crackable_time(first: dict[int, int]) -> int | None:
    """First timestamp at which M2 plus M1 or M3 was available."""
    if 2 not in first or not ({1, 3} & first.keys()):
        return None
    candidates = [max(first[2], first[other]) for other in (1, 3) if other in first]
    return min(candidates)


def classify_records(
    linktype: int,
    records: list[tuple[int, bytes]],
    source: str,
    tick_epoch_offset_ms: int | None = None,
) -> dict[str, Any]:
    """Classify one capture's frames and return per-BSSID material state."""
    pairs: dict[tuple[str, str], dict[str, Any]] = {}
    pmkid_first: dict[str, int] = {}
    timeline: list[dict[str, Any]] = []
    skipped = 0

    for timestamp_ms, frame in records:
        stripped = extract_handshake.strip_link_layer(linktype, frame)
        key = extract_handshake.parse_eapol(stripped)
        if not key:
            skipped += 1
            continue
        bssid = key["bssid"].hex()
        station = key["sta"].hex()
        pair = (bssid, station)
        state = pairs.setdefault(
            pair,
            {"messages": {}, "first": {}, "sources": set()},
        )
        state["sources"].add(source)
        tick = (
            timestamp_ms - tick_epoch_offset_ms
            if tick_epoch_offset_ms is not None
            else None
        )
        message = classify_message(key["key_info"])
        if message:
            first = state["first"]
            if message not in first:
                first[message] = timestamp_ms
                timeline.append(
                    {
                        "bssid": bssid,
                        "station": station,
                        "kind": "handshake-message",
                        "message": message,
                        "timestamp_ms": timestamp_ms,
                        "tick": tick,
                        "source": source,
                    }
                )
            state["messages"][message] = first[message]

        if has_crackable_pmkid(key["key_info"], key["key_data"]):
            if bssid not in pmkid_first:
                pmkid_first[bssid] = timestamp_ms
                timeline.append(
                    {
                        "bssid": bssid,
                        "station": station,
                        "kind": "pmkid",
                        "message": 1,
                        "timestamp_ms": timestamp_ms,
                        "tick": tick,
                        "source": source,
                    }
                )

    bssids: dict[str, dict[str, Any]] = {}
    for (bssid, station), state in pairs.items():
        first = state["first"]
        handshake_ms = _crackable_time(first)
        row = bssids.setdefault(
            bssid,
            {
                "bssid": bssid,
                "handshake": False,
                "pmkid": False,
                "first_handshake_ms": None,
                "first_pmkid_ms": None,
                "first_seen_ms": None,
                "stations": [],
                "sources": set(),
            },
        )
        row["stations"].append(station)
        row["sources"].update(state["sources"])
        if handshake_ms is not None:
            row["handshake"] = True
            previous = row["first_handshake_ms"]
            if previous is None or handshake_ms < previous:
                row["first_handshake_ms"] = handshake_ms

    for bssid, timestamp_ms in pmkid_first.items():
        row = bssids.setdefault(
            bssid,
            {
                "bssid": bssid,
                "handshake": False,
                "pmkid": False,
                "first_handshake_ms": None,
                "first_pmkid_ms": None,
                "first_seen_ms": None,
                "stations": [],
                "sources": set(),
            },
        )
        row["pmkid"] = True
        row["first_pmkid_ms"] = timestamp_ms

    results: list[dict[str, Any]] = []
    material_timeline: list[dict[str, Any]] = []
    for bssid in sorted(bssids):
        row = bssids[bssid]
        candidates = [
            value
            for value in (row["first_handshake_ms"], row["first_pmkid_ms"])
            if value is not None
        ]
        first_seen = min(candidates) if candidates else None
        row["first_seen_ms"] = first_seen
        row["first_seen_tick"] = (
            first_seen - tick_epoch_offset_ms
            if first_seen is not None and tick_epoch_offset_ms is not None
            else None
        )
        row["sources"] = sorted(row["sources"])
        results.append(row)
        if row["handshake"]:
            material_timeline.append(
                {
                    "bssid": bssid,
                    "kind": "handshake",
                    "timestamp_ms": row["first_handshake_ms"],
                    "tick": row["first_handshake_ms"] - tick_epoch_offset_ms
                    if tick_epoch_offset_ms is not None
                    else None,
                }
            )
        if row["pmkid"]:
            material_timeline.append(
                {
                    "bssid": bssid,
                    "kind": "pmkid",
                    "timestamp_ms": row["first_pmkid_ms"],
                    "tick": row["first_pmkid_ms"] - tick_epoch_offset_ms
                    if tick_epoch_offset_ms is not None
                    else None,
                }
            )

    material_timeline.sort(key=lambda item: (item["timestamp_ms"], item["bssid"], item["kind"]))
    return {
        "offline_only": True,
        "no_password_recovery": True,
        "bssids": results,
        "message_timeline": timeline,
        "material_timeline": material_timeline,
        "eapol_key_frames": len(timeline),
        "non_eapol_frames_skipped": skipped,
    }


def classify_bundle(
    bundle: Path,
    tick_epoch_offset_ms: int | None = None,
) -> dict[str, Any]:
    """Classify every raw pcap in a Walk Survey bundle."""
    bundle = Path(bundle)
    raw_dirs = [bundle / "flippergotchi" / "raw_frames", bundle / "raw_frames"]
    paths: list[Path] = []
    seen: set[str] = set()
    for raw_dir in raw_dirs:
        if not raw_dir.is_dir():
            continue
        for path in sorted(raw_dir.glob("*.pcap")):
            key = str(path.resolve())
            if key not in seen:
                seen.add(key)
                paths.append(path)

    merged: dict[str, dict[str, Any]] = {}
    message_timeline: list[dict[str, Any]] = []
    material_timeline: list[dict[str, Any]] = []
    source_files: list[dict[str, Any]] = []
    eapol_total = 0
    skipped_total = 0

    for path in paths:
        linktype, records = read_pcap_records(path)
        if linktype not in (LINKTYPE_IEEE802_11, LINKTYPE_RADIOTAP):
            source_files.append({"path": path.name, "status": "skipped", "linktype": linktype})
            continue
        result = classify_records(
            linktype,
            records,
            path.name,
            tick_epoch_offset_ms,
        )
        source_files.append(
            {
                "path": path.name,
                "status": "classified",
                "linktype": linktype,
                "records": len(records),
                "eapol_key_frames": result["eapol_key_frames"],
            }
        )
        eapol_total += result["eapol_key_frames"]
        skipped_total += result["non_eapol_frames_skipped"]
        message_timeline.extend(result["message_timeline"])
        for row in result["bssids"]:
            bssid = row["bssid"]
            current = merged.get(bssid)
            if current is None:
                merged[bssid] = dict(row)
                continue
            for key in ("handshake", "pmkid"):
                current[key] = current[key] or row[key]
            for key in ("first_handshake_ms", "first_pmkid_ms"):
                prior = current[key]
                incoming = row[key]
                if incoming is not None and (prior is None or incoming < prior):
                    current[key] = incoming
            current["stations"] = sorted(set(current["stations"]) | set(row["stations"]))
            current["sources"] = sorted(set(current["sources"]) | set(row["sources"]))

    bssids: list[dict[str, Any]] = []
    for bssid in sorted(merged):
        row = merged[bssid]
        candidates = [
            value
            for value in (row["first_handshake_ms"], row["first_pmkid_ms"])
            if value is not None
        ]
        first_seen = min(candidates) if candidates else None
        row["first_seen_ms"] = first_seen
        row["first_seen_tick"] = (
            first_seen - tick_epoch_offset_ms
            if first_seen is not None and tick_epoch_offset_ms is not None
            else None
        )
        if row["handshake"]:
            material_timeline.append(
                {
                    "bssid": bssid,
                    "kind": "handshake",
                    "timestamp_ms": row["first_handshake_ms"],
                    "tick": row["first_handshake_ms"] - tick_epoch_offset_ms
                    if tick_epoch_offset_ms is not None
                    else None,
                }
            )
        if row["pmkid"]:
            material_timeline.append(
                {
                    "bssid": bssid,
                    "kind": "pmkid",
                    "timestamp_ms": row["first_pmkid_ms"],
                    "tick": row["first_pmkid_ms"] - tick_epoch_offset_ms
                    if tick_epoch_offset_ms is not None
                    else None,
                }
            )
        bssids.append(row)

    material_timeline.sort(key=lambda item: (item["timestamp_ms"], item["bssid"], item["kind"]))
    message_timeline.sort(key=lambda item: (item["timestamp_ms"], item["bssid"], item["message"]))
    available = bool(paths)
    aligned_to_ticks = tick_epoch_offset_ms is not None
    return {
        "type": "capture_material_classification",
        "classifier": CLASSIFIER_ID,
        "crackable_rule": CRACKABLE_RULE,
        "offline_only": True,
        "no_password_recovery": True,
        "available": available,
        "aligned_to_walk_ticks": aligned_to_ticks,
        "alignment": (
            "pcap epoch timestamps converted with header utc_time minus header tick"
            if aligned_to_ticks
            else "no session UTC/tick anchor; timeline is pcap-relative only"
        ),
        "source_files": source_files,
        "bssids": bssids,
        "material_timeline": material_timeline,
        "message_timeline": message_timeline,
        "summary": {
            "bssids_total": len(bssids),
            "handshake_bssids": sum(1 for row in bssids if row["handshake"]),
            "pmkid_bssids": sum(1 for row in bssids if row["pmkid"]),
            "crackable_bssids": sum(
                1 for row in bssids if row["handshake"] or row["pmkid"]
            ),
            "eapol_key_frames": eapol_total,
            "non_eapol_frames_skipped": skipped_total,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", help="Walk Survey bundle directory or raw pcap path")
    parser.add_argument("--json-out", required=True)
    args = parser.parse_args(argv)
    path = Path(args.bundle).resolve()
    if path.is_file():
        parent = path.parent
        if parent.name == "raw_frames":
            bundle = parent.parent
        else:
            bundle = parent
        result = classify_bundle(bundle)
    else:
        result = classify_bundle(path)
    out = ROOT / args.json_out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"Wrote {out}: crackable BSSIDs="
        f"{result['summary']['crackable_bssids']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
