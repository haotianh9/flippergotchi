#!/usr/bin/env python3
"""Copy the FlipperGotchi v0.7 app and ESP flasher bundle onto Flipper storage."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

try:
    from serial.tools import list_ports  # type: ignore
except ImportError as exc:  # pragma: no cover
    raise SystemExit("pyserial is required: pip install pyserial") from exc


UFBT_SCRIPTS = Path.home() / ".ufbt" / "current" / "scripts"
if not UFBT_SCRIPTS.exists():
    raise SystemExit(f"UFBT scripts not found at {UFBT_SCRIPTS}")
sys.path.insert(0, str(UFBT_SCRIPTS))

from flipper.storage import FlipperStorage  # type: ignore  # noqa: E402


REMOTE_APP_DIR = "/ext/apps/GPIO"
REMOTE_APP = f"{REMOTE_APP_DIR}/flippergotchi.fap"
REMOTE_FLASHER_ROOT = "/ext/apps_data/esp_flasher"
REMOTE_BUNDLE_DIR = "/ext/apps_data/esp_flasher/flippergotchi_v0_8"
REMOTE_BLIND_BOOT = f"{REMOTE_FLASHER_ROOT}/00_flippergotchi_boot.bin"
REMOTE_BLIND_PART = f"{REMOTE_FLASHER_ROOT}/01_flippergotchi_partitions.bin"
REMOTE_BLIND_FW = f"{REMOTE_FLASHER_ROOT}/02_flippergotchi_firmware.bin"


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


def ensure_dir(storage: FlipperStorage, path: str) -> None:
    current = ""
    for part in [segment for segment in path.split("/") if segment]:
        current += f"/{part}"
        try:
            storage.mkdir(current)
        except Exception:
            pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Flipper control port (auto-detected if omitted)")
    parser.add_argument(
        "--fap",
        type=Path,
        default=Path("firmware") / "flipper_app" / "dist" / "flippergotchi.fap",
        help="Built Flipper app artifact",
    )
    parser.add_argument(
        "--bundle-dir",
        type=Path,
        default=Path("release") / "esp_flasher" / "flippergotchi_v0_8",
        help="Local ESP flasher bundle directory",
    )
    parser.add_argument(
        "--stage-blind-root",
        action="store_true",
        help=(
            "Also copy 00/01/02 firmware files to /ext/apps_data/esp_flasher/ for the "
            "blind ESP Flasher helper"
        ),
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    port = args.port or detect_flipper_control_port()
    if not port:
        raise SystemExit("Unable to detect Flipper control port")

    fap = args.fap.resolve()
    bundle_dir = args.bundle_dir.resolve()
    if not fap.exists():
        raise SystemExit(f"Missing FAP: {fap}")
    if not bundle_dir.exists():
        raise SystemExit(f"Missing bundle dir: {bundle_dir}")

    storage = open_storage(port)
    try:
        try:
            storage.send_and_wait_prompt("loader close\r")
        except Exception:
            pass
        ensure_dir(storage, REMOTE_APP_DIR)
        ensure_dir(storage, REMOTE_FLASHER_ROOT)
        ensure_dir(storage, REMOTE_BUNDLE_DIR)
        try:
            storage.remove(REMOTE_APP)
        except Exception:
            pass
        if args.stage_blind_root:
            for remote_path in (REMOTE_BLIND_BOOT, REMOTE_BLIND_PART, REMOTE_BLIND_FW):
                try:
                    storage.remove(remote_path)
                except Exception:
                    pass
        storage.send_file(str(fap), REMOTE_APP)
        local_md5 = storage.hash_local(str(fap))
        remote_md5 = storage.hash_flipper(REMOTE_APP).strip()
        if remote_md5 != local_md5:
            raise RuntimeError(
                f"Remote app hash mismatch after push: local={local_md5} remote={remote_md5}"
            )
        blind_map = (
            {
                "esp32_marauder.ino.bootloader.bin": REMOTE_BLIND_BOOT,
                "esp32_marauder.ino.partitions.bin": REMOTE_BLIND_PART,
                "Firmware.bin": REMOTE_BLIND_FW,
            }
            if args.stage_blind_root
            else {}
        )
        for local_file in sorted(bundle_dir.iterdir()):
            if not local_file.is_file():
                continue
            storage.send_file(str(local_file), f"{REMOTE_BUNDLE_DIR}/{local_file.name}")
            remote_blind_path = blind_map.get(local_file.name)
            if remote_blind_path:
                storage.send_file(str(local_file), remote_blind_path)
    finally:
        storage.stop()

    blind_suffix = " with blind-root staging" if args.stage_blind_root else ""
    print(f"Pushed {fap.name} and ESP bundle to Flipper via {port}{blind_suffix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
