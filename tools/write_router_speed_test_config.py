#!/usr/bin/env python3
"""Write FlipperGotchi router speed-test config onto Flipper storage."""

from __future__ import annotations

import argparse
import sys
import tempfile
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


REMOTE_DIR = "/ext/apps_data/flippergotchi"
REMOTE_FILE = f"{REMOTE_DIR}/router_speed_test.txt"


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
    parser.add_argument("--target-ip", help="Local LAN receiver IP")
    parser.add_argument("--udp-port", type=int, default=5001, help="UDP target port")
    parser.add_argument("--tcp-port", type=int, default=5001, help="TCP target port")
    parser.add_argument("--duration-ms", type=int, default=5000, help="Test duration in ms")
    parser.add_argument(
        "--tcp-enabled",
        action="store_true",
        help="Enable the TCP stage after UDP throughput",
    )
    parser.add_argument(
        "--clear",
        action="store_true",
        help="Remove the current config so Router Speed Test uses gateway-ping-only mode",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    port = args.port or detect_flipper_control_port()
    if not port:
        raise SystemExit("Unable to detect Flipper control port")

    if not args.clear and not args.target_ip:
        raise SystemExit("--target-ip is required unless --clear is used")

    storage = open_storage(port)
    try:
        if args.clear:
            try:
                storage.remove(REMOTE_FILE)
            except Exception:
                pass
            print(f"Cleared {REMOTE_FILE} via {port}")
            return 0

        content = (
            f"target_ip={args.target_ip}\n"
            f"udp_port={args.udp_port}\n"
            f"tcp_port={args.tcp_port}\n"
            f"duration_ms={args.duration_ms}\n"
            f"tcp_enabled={'true' if args.tcp_enabled else 'false'}\n"
        )

        try:
            storage.mkdir("/ext/apps_data")
        except Exception:
            pass
        try:
            storage.mkdir(REMOTE_DIR)
        except Exception:
            pass

        with tempfile.TemporaryDirectory() as tempdir:
            local_path = Path(tempdir) / "router_speed_test.txt"
            local_path.write_text(content, encoding="utf-8")
            storage.send_file(str(local_path), REMOTE_FILE)

        print(f"Wrote {REMOTE_FILE} via {port}")
        return 0
    finally:
        storage.stop()


if __name__ == "__main__":
    raise SystemExit(main())
