#!/usr/bin/env python3
"""Push the latest FlipperGotchi .fap onto Flipper storage over USB."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

try:
    from serial.tools import list_ports  # type: ignore
except ImportError as exc:  # pragma: no cover
    raise SystemExit("pyserial is required: pip install pyserial") from exc


REPO_ROOT = Path(__file__).resolve().parents[1]
UFBT_SCRIPTS = Path.home() / ".ufbt" / "current" / "scripts"
if not UFBT_SCRIPTS.exists():
    raise SystemExit(f"UFBT scripts not found at {UFBT_SCRIPTS}")
sys.path.insert(0, str(UFBT_SCRIPTS))

from flipper.storage import FlipperStorage  # type: ignore  # noqa: E402


DEFAULT_LOCAL_FILE = REPO_ROOT / "firmware" / "flipper_app" / "dist" / "flippergotchi.fap"
REMOTE_DIR = "/ext/apps/GPIO"
REMOTE_FILE = f"{REMOTE_DIR}/flippergotchi.fap"


def detect_flipper_control_port() -> str | None:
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


def open_storage(port: str) -> FlipperStorage:
    last_error: Exception | None = None
    for _ in range(12):
        try:
            storage = FlipperStorage(port)
            storage.start()
            return storage
        except Exception as exc:  # pragma: no cover
            last_error = exc
            time.sleep(0.5)
    raise RuntimeError(f"Unable to open Flipper storage on {port}: {last_error}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Flipper control port (auto-detected if omitted)")
    parser.add_argument(
        "--local-file",
        type=Path,
        default=DEFAULT_LOCAL_FILE,
        help=f"Path to local .fap (default: {DEFAULT_LOCAL_FILE})",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    local_file = args.local_file.resolve()
    if not local_file.exists():
        raise SystemExit(f"Local .fap not found: {local_file}")

    port = args.port or detect_flipper_control_port()
    if not port:
        raise SystemExit("Unable to detect Flipper control port")

    storage = open_storage(port)
    try:
        for path in ("/ext/apps", REMOTE_DIR):
            try:
                storage.mkdir(path)
            except Exception:
                pass
        try:
            storage.remove(REMOTE_FILE)
        except Exception:
            pass
        storage.send_file(str(local_file), REMOTE_FILE)
        print(f"Uploaded {local_file} -> {REMOTE_FILE} via {port}")
        return 0
    finally:
        storage.stop()


if __name__ == "__main__":
    raise SystemExit(main())
