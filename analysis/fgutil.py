#!/usr/bin/env python3
"""Shared helpers for the FlipperGotchi host-side analysis scripts.

The PCAP reader and the 802.11 frame helpers below were previously copy-pasted
into several scripts. They live here now so there is a single, tested
implementation. Bodies were taken verbatim from
``analysis/inspect_raw_80211_pcap.py`` and ``analysis/analyze_flippergotchi.py``
so behaviour is unchanged.

The scripts that use it are standalone command-line tools, so each one adds its
own directory to ``sys.path`` before importing::

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import fgutil

Only the Python standard library is used, so this runs under the uFBT toolchain
Python as well as a normal local Python.
"""

from __future__ import annotations

import struct
from pathlib import Path

# Wireshark/Linux LINKTYPE values.
DLT_IEEE802_11 = 105
DLT_IEEE802_11_RADIO = 127

PCAP_MAGIC_LE = 0xA1B2C3D4


def read_pcap(path: Path) -> tuple[int, list[bytes]]:
    """Return ``(linktype, [frame_bytes])`` for a classic libpcap file.

    Accepts both byte orders and stops cleanly at a truncated final record,
    which is what the Flipper app can leave behind if power is lost mid-write.
    Raises ``ValueError`` when the file is not a readable PCAP.
    """
    raw = Path(path).read_bytes()
    if len(raw) < 24:
        raise ValueError(f"{path} is too short to be a PCAP file")

    magic = struct.unpack("<I", raw[:4])[0]
    if magic == PCAP_MAGIC_LE:
        endian = "<"
    else:
        magic_be = struct.unpack(">I", raw[:4])[0]
        if magic_be != PCAP_MAGIC_LE:
            raise ValueError(f"{path} does not have a valid PCAP header")
        endian = ">"

    _magic, _vmaj, _vmin, _tz, _sig, _snaplen, linktype = struct.unpack(
        f"{endian}IHHIIII", raw[:24]
    )

    offset = 24
    packets: list[bytes] = []
    while offset + 16 <= len(raw):
        _ts_sec, _ts_usec, incl_len, _orig_len = struct.unpack(
            f"{endian}IIII", raw[offset : offset + 16]
        )
        offset += 16
        if offset + incl_len > len(raw):
            break
        packets.append(raw[offset : offset + incl_len])
        offset += incl_len

    return linktype, packets


def is_qos_data_subtype(subtype: int) -> bool:
    """True for QoS data subtypes, which carry a 2-byte QoS control field."""
    return subtype in {8, 9, 10, 11, 12, 14, 15}


def data_header_length(frame: bytes, subtype: int) -> int:
    """Length of the 802.11 MAC header for a data frame."""
    if len(frame) < 24:
        return 24

    flags = frame[1]
    to_ds = (flags & 0x01) != 0
    from_ds = (flags & 0x02) != 0

    header_len = 30 if (to_ds and from_ds) else 24
    if is_qos_data_subtype(subtype):
        header_len += 2
    return header_len


def executable_exists(path: str | Path | None) -> str | None:
    """Return the string form of ``path`` if it is an existing file, else None."""
    if not path:
        return None
    candidate = Path(path).expanduser()
    return str(candidate) if candidate.is_file() else None
