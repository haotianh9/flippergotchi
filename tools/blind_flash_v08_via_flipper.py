#!/usr/bin/env python3
"""Best-effort blind ESP32 flashing via Flipper ESP Flasher.

SPDX-License-Identifier: LicenseRef-MITNC-1.0

NOTE: This helper targets legacy ESP32-S2 Marauder v0.8 only. For ESP32-S3
Unified Radio OS flashing via Flipper Zero, use ``tools/flash_s3_via_flipper.py``.

This script assumes:
1. Flipper is on the control port.
2. ESP Flasher is installed on Flipper.
3. The three firmware images were staged directly under:
   /ext/apps_data/esp_flasher/
   - 00_flippergotchi_boot.bin
   - 01_flippergotchi_partitions.bin
   - 02_flippergotchi_firmware.bin
   Use:
   `python tools/push_v08_release_to_flipper.py --stage-blind-root`
   to prepare that layout.
4. The browse scene starts from its default top item.

It drives the Flipper CLI `loader` + `input send` commands to open ESP Flasher,
optionally reset the board, enter bootloader, select Bootloader / Partitions /
FirmwareA, then trigger `FLASH - slow`.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fgflipper  # noqa: E402
from flipper_serial_cli import FlipperSerialClient  # noqa: E402

APP_PATH = "/ext/apps/GPIO/esp_flasher.fap"

def send_cli(storage: FlipperSerialClient, command: str, pause_s: float = 0.3) -> str:
    # The GUI can re-enumerate or briefly stop answering while a scene changes.
    # Missing a prompt echo must not abort a whole flash sequence; the following
    # command re-sends on the same handle after the same pause.
    try:
        result = storage.send_and_wait_prompt(command + "\r")
    except Exception:
        result = ""
    time.sleep(pause_s)
    if isinstance(result, (bytes, bytearray)):
        return result.decode("utf-8", errors="ignore")
    return str(result)

def send_key(storage: FlipperSerialClient, key: str, press_type: str = "short", pause_s: float = 0.35) -> None:
    """Inject a key press.

    The Flipper GUI discards a Short/Long event unless that key is already
    "ongoing" (see gui_input()'s non-complementary input check in the firmware),
    so a synthetic short press must be framed as press -> short -> release.
    Sending only "short" is silently dropped.
    """
    if press_type in ("short", "long"):
        send_cli(storage, f"input send {key} press", 0.05)
        send_cli(storage, f"input send {key} {press_type}", 0.05)
        send_cli(storage, f"input send {key} release", pause_s)
    else:
        send_cli(storage, f"input send {key} {press_type}", pause_s)

def send_down(storage: FlipperSerialClient, count: int, pause_s: float = 0.35) -> None:
    for _ in range(max(0, count)):
        send_key(storage, "down", "short", pause_s)

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Flipper control port (auto-detected if omitted)")
    parser.add_argument("--open-wait", type=float, default=1.0, help="Seconds to wait after opening app")
    parser.add_argument("--scene-wait", type=float, default=0.8, help="Seconds to wait after entering a new scene")
    parser.add_argument(
        "--bootloader-wait",
        type=float,
        default=3.0,
        help="Seconds to wait after sending the board into bootloader mode",
    )
    parser.add_argument("--flash-wait", type=float, default=150.0, help="Seconds to wait after starting flash")
    return parser.parse_args()

def main() -> int:
    args = parse_args()
    port = args.port or fgflipper.detect_flipper_control_port()
    if not port:
        raise SystemExit("Unable to detect Flipper control port")

    storage = fgflipper.open_storage(port)
    try:
        send_cli(storage, "loader close", 0.4)
        send_cli(storage, f'loader open "{APP_PATH}"', args.open_wait)
        print(send_cli(storage, "loader info", 0.3).strip())

        # Start scene order in the upstream ESP Flasher app:
        # 0 Flash ESP, 1 Switch A, 2 Switch B, 3 Reset Board,
        # 4 Enter Bootloader, 5 About.
        def menu_top() -> None:
            for _ in range(8):
                send_key(storage, "up", "short", 0.12)

        # Reset first, then put the attached ESP board into bootloader mode.
        menu_top()
        send_down(storage, 3)
        send_key(storage, "ok", "short", args.scene_wait)
        time.sleep(1.5)

        send_cli(storage, "loader close", 0.5)
        send_cli(storage, f'loader open "{APP_PATH}"', args.open_wait)

        menu_top()
        send_down(storage, 4)
        send_key(storage, "ok", "short", args.scene_wait)
        time.sleep(args.bootloader_wait)

        # Re-open the app so we reliably start from the top-level menu again.
        send_cli(storage, "loader close", 0.5)
        send_cli(storage, f'loader open "{APP_PATH}"', args.open_wait)

        menu_top()
        send_key(storage, "ok", "short", args.scene_wait)

        # Browse scene order:
        # 0 Bootloader, 1 Part Table, 2 NVS, 3 boot_app0, 4 FirmwareA,
        # 5 FirmwareB, 6 FLASH-fast, 7 FLASH-slow.
        # The file browser starts on the staged 00/01/02 files; force its top
        # item before each selection so a previous choice cannot shift indices.
        menu_top()
        send_key(storage, "ok", "short", args.scene_wait)  # Bootloader
        menu_top()
        send_key(storage, "ok", "short", args.scene_wait)  # 00 bootloader

        menu_top()
        send_down(storage, 1)
        send_key(storage, "ok", "short", args.scene_wait)  # Part Table
        menu_top()
        send_down(storage, 1)
        send_key(storage, "ok", "short", args.scene_wait)  # 01 partitions
        # Selecting a partition table opens a "No / Yes" address confirmation.
        send_key(storage, "right", "short", args.scene_wait)  # focus Yes
        send_key(storage, "ok", "short", args.scene_wait)  # activate Yes

        menu_top()
        send_down(storage, 4)
        send_key(storage, "ok", "short", args.scene_wait)  # FirmwareA
        menu_top()
        send_down(storage, 2)
        send_key(storage, "ok", "short", args.scene_wait)  # 02 firmware

        menu_top()
        send_down(storage, 7)
        send_key(storage, "ok", "short", 0.5)  # FLASH - slow

        print(f"Flash started; waiting {args.flash_wait:.0f}s for ESP Flasher to finish...")
        time.sleep(args.flash_wait)
        print(send_cli(storage, "loader info", 0.3).strip())
    finally:
        storage.stop()

    return 0

if __name__ == "__main__":
    raise SystemExit(main())
