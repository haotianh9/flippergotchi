# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Dependency-free definitions for FlipperGotchi framed file export."""

from __future__ import annotations

import re
import zlib

PROTOCOL_VERSION = "fgc-file-v2"

HELLO_RE = re.compile(r"^@FGC:FILE HELLO version=(\S+)$")
BEGIN_RE = re.compile(
    r"^@FGC:FILE BEGIN path=(\S+) bytes=(\d+) crc32=(\w+)"
    r"(?: version=(\S+) offset=(\d+) prefix_crc32=([0-9a-fA-F]{8}))?$"
)
DATA_RE = re.compile(r"^@FGC:FILE DATA (\d+) (\S+)$")
END_RE = re.compile(
    r"^@FGC:FILE END path=(\S+) bytes=(\d+) crc32=([0-9a-fA-F]{8}) status=(\w+)$"
)
ERROR_RE = re.compile(r"^@FGC:FILE ERROR path=(\S+) code=(\S+)$")


def crc32(data: bytes, value: int = 0) -> int:
    """Return the finalized IEEE CRC32 used by the firmware streamer."""
    return zlib.crc32(data, value) & 0xFFFFFFFF
