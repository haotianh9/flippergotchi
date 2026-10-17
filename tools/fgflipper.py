#!/usr/bin/env python3
"""Shared helpers for the FlipperGotchi host-side tools in ``tools/``.

``detect_flipper_control_port`` and ``open_storage`` were previously
copy-pasted into four scripts. Both bodies are taken verbatim from
``tools/push_flippergotchi_fap.py`` so behaviour is unchanged.

Each script adds its own directory to ``sys.path`` before importing::

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import fgflipper

Requires ``pyserial`` and the uFBT CLI scripts (``~/.ufbt/current/scripts``).
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

UFBT_SCRIPTS = Path.home() / ".ufbt" / "current" / "scripts"


def ensure_ufbt_scripts() -> None:
    """Put the uFBT CLI scripts on ``sys.path`` so ``flipper.*`` imports work.

    Callers that already did this are unaffected (idempotent), so this module
    stays usable even when imported from a script that has not set up the path.
    """
    if not UFBT_SCRIPTS.exists():
        raise SystemExit(f"UFBT scripts not found at {UFBT_SCRIPTS}")
    if str(UFBT_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(UFBT_SCRIPTS))


def detect_flipper_control_port() -> str | None:
    """Return the Flipper Zero USB CDC control-port device name, if present.

    Matches on the STM32 VID/PID the Flipper's USB serial interface uses, and
    only accepts the CDC "control" interface (``MI_00`` / ``...X.0``) so the
    other USB serial interfaces and Bluetooth links are ignored.
    """
    try:
        from serial.tools import list_ports  # type: ignore
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("pyserial is required: pip install pyserial") from exc

    for port in list_ports.comports():
        vid = getattr(port, "vid", None)
        pid = getattr(port, "pid", None)
        hwid = (port.hwid or "").upper()
        location = (port.location or "").upper()
        if not ((vid == 0x0483 and pid == 0x5740) or ("VID:PID=0483:5740" in hwid)):
            continue
        if location.endswith("X.0") or "MI_00" in hwid:
            return port.device
    return None


def open_storage(port: str, attempts: int = 12, delay_s: float = 0.5):
    """Open and start a ``FlipperStorage`` on ``port``, retrying briefly.

    The Flipper's CDC port re-enumerates when an app takes over the link, so the
    first few opens can fail. Raises ``RuntimeError`` after ``attempts`` tries.
    """
    ensure_ufbt_scripts()
    from flipper.storage import FlipperStorage  # type: ignore  # noqa: E402

    last_error: Exception | None = None
    for _ in range(attempts):
        try:
            storage = FlipperStorage(port)
            storage.start()
            return storage
        except Exception as exc:  # pragma: no cover
            last_error = exc
            time.sleep(delay_s)
    raise RuntimeError(f"Unable to open Flipper storage on {port}: {last_error}")


def repo_root() -> Path:
    """Repository root, resolved from this file's location (``tools/``)."""
    return Path(__file__).resolve().parents[1]
