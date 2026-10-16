#!/usr/bin/env python3
"""Convert a raw 802.11 pcap (FlipperGotchi / Marauder captures) to hashcat mode 22000.

This removes the hcxtools dependency for the Lesson 21 audit: the FlipperGotchi
`raw_frames/*.pcap` files are raw 802.11 (linktype 105) and can be converted
directly.

It handles the things that silently break naive parsers:

  * QoS data frames      -> the 2-byte QoS control field must be skipped
                            (+4 more if the Order bit is set)
  * the 802.11 FCS       -> Marauder captures keep the 4-byte FCS; feeding it
                            into the MIC computation produces a hash that never
                            validates. The EAPOL length field is authoritative,
                            so the frame is truncated to 4 + length.
  * WDS / 4-address      -> extra 6-byte address field
  * SSID                 -> taken from a beacon for the same BSSID in the capture

Output records:
  * ``WPA*02*`` for a complete 4-way handshake (message 1/3 ANonce + message 2 MIC)
  * ``WPA*01*`` PMKID when a message-1 key-data KDE carries one

Usage
-----
    python analysis/extract_handshake.py raw_frames/session_25.pcap -o out.hc22000
    python analysis/extract_handshake.py raw_frames/*.pcap -o out.hc22000 --ssid <redacted-target>
"""

from __future__ import annotations

import argparse
import glob
import struct
import sys
from pathlib import Path

LINKTYPE_IEEE802_11 = 105
LINKTYPE_RADIOTAP = 127
LLC_SNAP = b"\xaa\xaa\x03\x00\x00\x00"
ETHERTYPE_EAPOL = b"\x88\x8e"
PMKID_OUI = bytes.fromhex("000fac") + b"\x04"  # OUI 00:0f:ac, data type 4


def mac_hex(b: bytes) -> str:
    return b.hex()


def read_pcap(path: Path):
    """Return (linktype, [frame_bytes])."""
    data = path.read_bytes()
    if len(data) < 24:
        return None, []
    if data[:4] in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
        endian = "<"
    elif data[:4] in (b"\xa1\xb2\xc3\xd4", b"\xa1\xb2\x3c\x4d"):
        endian = ">"
    else:
        return None, []
    linktype = struct.unpack(endian + "I", data[20:24])[0]
    off, frames = 24, []
    while off + 16 <= len(data):
        _ts, _tu, incl, _orig = struct.unpack(endian + "IIII", data[off:off + 16])
        off += 16
        frames.append(data[off:off + incl])
        off += incl
    return linktype, frames


def strip_link_layer(linktype: int, frame: bytes) -> bytes:
    if linktype == LINKTYPE_RADIOTAP:
        if len(frame) < 4:
            return b""
        rt_len = struct.unpack("<H", frame[2:4])[0]
        return frame[rt_len:]
    return frame


def parse_eapol(frame: bytes):
    """Return a dict describing an EAPOL-Key frame, or None."""
    if len(frame) < 30:
        return None
    fc = frame[0] | (frame[1] << 8)
    ftype = (fc >> 2) & 3
    subtype = (fc >> 4) & 15
    to_ds = (fc >> 8) & 1
    from_ds = (fc >> 9) & 1
    order = (fc >> 15) & 1
    if ftype != 2:
        return None

    hdr = 24
    if to_ds and from_ds:
        hdr += 6
    if subtype & 0x08:          # QoS data
        hdr += 2
        if order:
            hdr += 4            # HT control

    body = frame[hdr:]
    if len(body) < 8 or body[:6] != LLC_SNAP or body[6:8] != ETHERTYPE_EAPOL:
        return None

    eapol = body[8:]
    if len(eapol) < 4:
        return None
    # Authoritative length: strip any trailing FCS / padding.
    declared = 4 + (eapol[2] << 8 | eapol[3])
    if len(eapol) > declared:
        eapol = eapol[:declared]
    if len(eapol) < 99 or eapol[1] != 3:    # type 3 == EAPOL-Key
        return None

    a1, a2, a3 = frame[4:10], frame[10:16], frame[16:22]
    if to_ds and not from_ds:
        bssid, sta = a1, a2
    elif from_ds and not to_ds:
        bssid, sta = a2, a1
    else:
        bssid, sta = a3, a2

    key_info = eapol[5] << 8 | eapol[6]
    return {
        "bssid": bssid,
        "sta": sta,
        "eapol": eapol,
        "key_info": key_info,
        "replay": eapol[9:17],
        "nonce": eapol[17:49],
        "mic": eapol[81:97],
        "key_data": eapol[99:],
        "ack": (key_info >> 7) & 1,
        "mic_set": (key_info >> 8) & 1,
    }


def ssid_from_beacons(linktype: int, frames: list[bytes]) -> dict[bytes, bytes]:
    """Map BSSID -> SSID by reading beacons (mgmt subtype 8)."""
    found: dict[bytes, bytes] = {}
    for frame in frames:
        f = strip_link_layer(linktype, frame)
        if len(f) < 36:
            continue
        fc = f[0] | (f[1] << 8)
        if ((fc >> 2) & 3) != 0 or ((fc >> 4) & 15) != 8:
            continue
        bssid, body = f[16:22], f[36:]
        i = 0
        while i + 2 <= len(body):
            eid, elen = body[i], body[i + 1]
            val = body[i + 2:i + 2 + elen]
            if eid == 0 and val:
                found.setdefault(bssid, val)
            i += 2 + elen
    return found


def extract(linktype: int, frames: list[bytes], ssid_override: bytes | None):
    """Return (records, skipped_reason)."""
    keys = []
    for frame in frames:
        f = strip_link_layer(linktype, frame)
        k = parse_eapol(f)
        if k:
            keys.append(k)

    ssids = ssid_from_beacons(linktype, frames)
    records = []

    # Group by (bssid, sta) so message pairs come from the same handshake.
    groups: dict[tuple[bytes, bytes], list] = {}
    for k in keys:
        groups.setdefault((k["bssid"], k["sta"]), []).append(k)

    for (bssid, sta), ks in groups.items():
        ssid = ssid_override or ssids.get(bssid)
        if not ssid:
            continue
        anonce = None
        for k in ks:
            if k["ack"] and not k["mic_set"]:
                anonce = k["nonce"]                      # message 1
                break
        if anonce is None:
            for k in ks:
                if k["ack"] and k["mic_set"]:
                    anonce = k["nonce"]                  # message 3 fallback
                    break
        msg2 = next((k for k in ks if not k["ack"] and k["mic_set"]), None)
        if anonce and msg2 and msg2["nonce"] != b"\x00" * 32:
            z = bytearray(msg2["eapol"])
            z[81:97] = b"\x00" * 16
            records.append(
                f"WPA*02*{msg2['mic'].hex()}*{bssid.hex()}*{sta.hex()}*{ssid.hex()}"
                f"*{anonce.hex()}*{bytes(z).hex()}*02")

        # PMKID: message-1 key data containing the PMKID KDE
        for k in ks:
            data = k["key_data"]
            idx = data.find(PMKID_OUI)
            if idx >= 0 and len(data) >= idx + 20:
                pmkid = data[idx + 4:idx + 20]
                records.append(
                    f"WPA*01*{pmkid.hex()}*{bssid.hex()}*{sta.hex()}*{ssid.hex()}***")
                break

    return records, len(keys)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("captures", nargs="+", help="raw 802.11 .pcap file(s) or globs")
    ap.add_argument("-o", "--out", required=True, help="output .hc22000 file")
    ap.add_argument("--ssid", help="force an SSID (hex or text) when no beacon is present")
    args = ap.parse_args()

    paths: list[Path] = []
    for pattern in args.captures:
        matches = [Path(p) for p in glob.glob(pattern)]
        paths.extend(matches or [Path(pattern)])

    ssid_override = args.ssid.encode() if args.ssid else None
    all_records: list[str] = []
    total_keys = 0
    for p in paths:
        if not p.exists():
            print(f"[skip] {p} not found", file=sys.stderr)
            continue
        linktype, frames = read_pcap(p)
        if linktype is None:
            print(f"[skip] {p} is not a pcap", file=sys.stderr)
            continue
        if linktype not in (LINKTYPE_IEEE802_11, LINKTYPE_RADIOTAP):
            print(f"[skip] {p} linktype {linktype} is not raw 802.11", file=sys.stderr)
            continue
        records, nkeys = extract(linktype, frames, ssid_override)
        total_keys += nkeys
        all_records.extend(records)
        print(f"[ok] {p.name}: {nkeys} EAPOL-Key frame(s), {len(records)} record(s)")

    if not all_records:
        print("no complete handshake or PMKID found", file=sys.stderr)
        return 1

    out = Path(args.out)
    out.write_text("\n".join(all_records) + "\n", encoding="utf-8")
    print(f"wrote {len(all_records)} record(s) to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
