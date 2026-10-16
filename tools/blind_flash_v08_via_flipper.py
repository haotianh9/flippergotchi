#!/usr/bin/env python3
"""Best-effort blind ESP32 flashing via Flipper ESP Flasher.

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

try:
    from serial.tools import list_ports  # type: ignore
except ImportError as exc:  # pragma: no cover
    raise SystemExit("pyserial is required: pip install pyserial") from exc


UFBT_SCRIPTS = Path.home() / ".ufbt" / "current" / "scripts"
if not UFBT_SCRIPTS.exists():
    raise SystemExit(f"UFBT scripts not found at {UFBT_SCRIPTS}")
sys.path.insert(0, str(UFBT_SCRIPTS))

from flipper.storage import FlipperStorage  # type: ignore  # noqa: E402


APP_PATH = "/ext/apps/GPIO/esp_flasher.fap"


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


def send_cli(storage: FlipperStorage, command: str, pause_s: float = 0.3) -> str:
    result = storage.send_and_wait_prompt(command + "\r")
    time.sleep(pause_s)
    if isinstance(result, (bytes, bytearray)):
        return result.decode("utf-8", errors="ignore")
    return str(result)


def send_key(storage: FlipperStorage, key: str, press_type: str = "short", pause_s: float = 0.35) -> None:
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


def send_down(storage: FlipperStorage, count: int, pause_s: float = 0.35) -> None:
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
    port = args.port or detect_flipper_control_port()
    if not port:
        raise SystemExit("Unable to detect Flipper control port")

    storage = FlipperStorage(port)
    storage.start()
    try:
        send_cli(storage, "loader close", 0.4)
        send_cli(storage, f'loader open "{APP_PATH}"', args.open_wait)
        print(send_cli(storage, "loader info", 0.3).strip())

        # Start scene: first reset the attached ESP board, then put it into bootloader mode.
        send_down(storage, 3)
        send_key(storage, "ok", "short", args.scene_wait)
        time.sleep(1.5)

        send_cli(storage, "loader close", 0.5)
        send_cli(storage, f'loader open "{APP_PATH}"', args.open_wait)

        send_down(storage, 4)
        send_key(storage, "ok", "short", args.scene_wait)
        time.sleep(args.bootloader_wait)

        # Re-open the app so we reliably start from the top-level menu again.
        send_cli(storage, "loader close", 0.5)
        send_cli(storage, f'loader open "{APP_PATH}"', args.open_wait)

        # Start scene: default item is now "Flash ESP"
        send_key(storage, "ok", "short", args.scene_wait)

        # Browse scene default order:
        # 0 Adv, 1 S3, 2 C5, 3 Boot, 4 Part, 5 NVS, 6 boot_app0, 7 AppA, 8 AppB, 9 fast, 10 slow
        send_down(storage, 3)
        send_key(storage, "ok", "short", args.scene_wait)
        # File browser default first item: 00_flippergotchi_boot.bin
        send_key(storage, "ok", "short", args.scene_wait)

        send_down(storage, 1)
        send_key(storage, "ok", "short", args.scene_wait)
        send_down(storage, 1)
        send_key(storage, "ok", "short", args.scene_wait)

        send_down(storage, 3)
        send_key(storage, "ok", "short", args.scene_wait)
        send_down(storage, 2)
        send_key(storage, "ok", "short", args.scene_wait)

        send_down(storage, 3)
        send_key(storage, "ok", "short", 0.5)

        print(f"Flash started; waiting {args.flash_wait:.0f}s for ESP Flasher to finish...")
        time.sleep(args.flash_wait)
        print(send_cli(storage, "loader info", 0.3).strip())
    finally:
        storage.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
