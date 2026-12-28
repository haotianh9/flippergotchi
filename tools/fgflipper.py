#!/usr/bin/env python3
"""Shared helpers for the FlipperGotchi host-side tools in ``tools/``.

SPDX-License-Identifier: LicenseRef-MITNC-1.0

Uses the independent MITNC ``flipper_serial_cli`` transport (pure ``pyserial``
Flipper CLI plus external-process ``storage.py`` invocation for binary file
transfers) with zero in-process ``import flipper`` coupling.

Each script adds its own directory to ``sys.path`` before importing::

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import fgflipper

Requires ``pyserial``. Binary file transfers additionally use the user's
separately installed uFBT ``storage.py`` CLI as an external subprocess.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from flipper_serial_cli import (  # noqa: E402
    FlipperSerialClient,
    detect_flipper_control_port as _detect_flipper_control_port,
    open_flipper_cli,
)

UFBT_SCRIPTS = Path.home() / ".ufbt" / "current" / "scripts"
FILE_INDEX_RE = re.compile(r"(\d+)")
CANONICAL_TEXT_SUFFIXES = {".json", ".jsonl", ".log", ".txt", ".csv", ".md"}


def ensure_ufbt_scripts() -> None:
    """Deprecated compatibility no-op retained for callers.

    Flipper CLI access now uses ``flipper_serial_cli`` directly over
    ``pyserial`` with zero ``sys.path`` injection or in-process ``flipper.*``
    imports.
    """
    return None


def detect_flipper_control_port() -> str | None:
    """Return the Flipper Zero USB CDC control-port device name, if present.

    Matches on the STM32 VID/PID the Flipper's USB serial interface uses, and
    only accepts the CDC "control" interface (``MI_00`` / ``...X.0``) so the
    other USB serial interfaces and Bluetooth links are ignored.
    """
    return _detect_flipper_control_port()


def open_storage(port: str, attempts: int = 12, delay_s: float = 0.5) -> FlipperSerialClient:
    """Open and start a :class:`FlipperSerialClient` on ``port``, retrying briefly.

    The Flipper's CDC port re-enumerates when an app takes over the link, so the
    first few opens can fail. Raises ``RuntimeError`` after ``attempts`` tries.
    """
    return open_flipper_cli(port, attempts=attempts, delay_s=delay_s)


def filename_index(name: str) -> int:
    """Return the last integer run found in ``name``, or -1 when none exists."""
    matches = FILE_INDEX_RE.findall(name)
    return int(matches[-1]) if matches else -1


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    """Return the hex SHA-256 digest of ``path`` streamed in chunks."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_bytes(path: Path) -> bytes:
    """Hash text artifacts with LF endings so Windows and Linux checkouts agree."""
    data = Path(path).read_bytes()
    if Path(path).suffix.lower() in CANONICAL_TEXT_SUFFIXES:
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return data


def git_revision(repo: Path) -> str:
    """Return ``HEAD`` commit hash for ``repo``, or ``'unavailable'``."""
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return "unavailable"
    return result.stdout.strip() if result.returncode == 0 else "unavailable"
