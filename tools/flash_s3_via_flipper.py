#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Flash Unified ESP32-S3 firmware through Flipper Zero (bridge or ESP Flasher).

Supports two methods:
- ``--method bridge`` (default): opens FlipperGotchi's transparent dual-CDC
  UART bridge (``bridge=1,baud=115200``), triggers ``UBOOTLOADER confirm=1``,
  flashes via ``python -m esptool --chip esp32s3 --before no-reset --after
  no-reset``, power-cycles 5V OTG to clear sticky ``FORCE_DOWNLOAD_BOOT``, and
  optionally verifies ``UINFO`` + ``fgcap``.
- ``--method esp-flasher``: enters bootloader via FlipperGotchi ``ESPBoot``
  (keeping 5V OTG enabled on exit), parses ``storage list`` dynamically, drives
  the installed ``esp_flasher.fap`` (0xchocolate, 34,048 B) using verified
  ``_refresh_submenu`` Browse indices ``(0, 2, 3, 6, 8, 9)`` with explicit
  cursor tracking (no ``up`` wrap-around, no Part Table No/Yes dialog), and
  power-cycles 5V OTG.

Refuses to run when a CH343 USB-UART bridge (``1A86:55D3``) is attached unless
``--allow-ch343`` or ``--dry-run`` is specified.

Usage:
    python tools/flash_s3_via_flipper.py --dry-run
    python tools/flash_s3_via_flipper.py --port COM5 --mode app-only
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fgflipper  # noqa: E402

FAP_PATH = "/ext/apps/GPIO/flippergotchi.fap"
ESP_FLASHER_PATH = "/ext/apps/GPIO/esp_flasher.fap"
REMOTE_BUNDLE_DIR = "/ext/apps_data/esp_flasher/flippergotchi_s3_unified"

CH343_VID = 0x1A86
CH343_PID = 0x55D3

# Disassembly-verified installed esp_flasher.fap (34,048 B, 0xchocolate)
# _refresh_submenu Browse indices:
#   0: [ ] Select for S3, C3 or C6 (toggles Bootloader 0x1000 -> 0x0)
#   1: Select for ESP32-C5
#   2: Bootloader (0x0)
#   3: Part Table (0x8000)  (NO No/Yes confirmation dialog)
#   4: NVS (0x9000)
#   5: boot_app0 (0xE000)
#   6: FirmwareA(0x10000)
#   7: FirmwareB(0x150000)
#   8: FLASH - fast (0x0)
#   9: FLASH - slow (0x0)
ESP_FLASHER_BROWSE = {
    "select_s3": 0,
    "select_c5": 1,
    "bootloader": 2,
    "partitions": 3,
    "nvs": 4,
    "boot_app0": 5,
    "firmware_a": 6,
    "firmware_b": 7,
    "flash_fast": 8,
    "flash_slow": 9,
}

STORAGE_FILE_RE = re.compile(r"\[F\]\s+(.+?)\s+(\d+)b\b")
STORAGE_DIR_RE = re.compile(r"\[D\]\s+(.+?)\s*$")


@dataclass
class CursorTracker:
    """Explicit cursor tracker avoiding fragile ``up`` wrap-around guesses."""

    position: int = 0

    def move_to(self, target: int) -> list[str]:
        if target < 0:
            raise ValueError(f"target index must be >= 0, got {target}")
        delta = target - self.position
        self.position = target
        if delta > 0:
            return ["down"] * delta
        if delta < 0:
            return ["up"] * (-delta)
        return []


def detect_ch343_ports(ports: Iterable[Any] | None = None) -> list[str]:
    """Return device names of any attached CH343 (``1A86:55D3``) adapters."""
    if ports is None:
        from serial.tools import list_ports  # type: ignore

        ports = list_ports.comports()
    hits: list[str] = []
    for port in ports:
        vid = getattr(port, "vid", None)
        pid = getattr(port, "pid", None)
        hwid = (getattr(port, "hwid", "") or "").upper()
        if (vid == CH343_VID and pid == CH343_PID) or "VID:PID=1A86:55D3" in hwid:
            hits.append(str(port.device))
    return hits


def detect_flipper_cdc1_port(ports: Iterable[Any] | None = None) -> str | None:
    """Return the Flipper Zero secondary USB CDC port (``MI_02`` / ``X.2``)."""
    if ports is None:
        from serial.tools import list_ports  # type: ignore

        ports = list_ports.comports()
    for port in ports:
        vid = getattr(port, "vid", None)
        pid = getattr(port, "pid", None)
        hwid = (getattr(port, "hwid", "") or "").upper()
        location = (getattr(port, "location", "") or "").upper()
        if not ((vid == 0x0483 and pid == 0x5740) or "VID:PID=0483:5740" in hwid):
            continue
        if location.endswith("X.2") or "MI_02" in hwid:
            return str(port.device)
    return None


def parse_storage_list(text: str) -> list[str]:
    """Parse ``storage list`` output into sorted-as-listed entry names (dirs first)."""
    dirs: list[str] = []
    files: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m_dir = STORAGE_DIR_RE.match(line)
        if m_dir:
            dirs.append(m_dir.group(1).strip())
            continue
        m_file = STORAGE_FILE_RE.match(line)
        if m_file:
            files.append(m_file.group(1).strip())
    return dirs + files


RTC_CNTL_OPTION1_REG = "0x6000812C"


def build_clear_force_dl_cmd(
    cdc1_port: str,
    *,
    after: str = "watchdog-reset",
    no_stub: bool = False,
    python_exe: str = sys.executable,
) -> list[str]:
    """Clear ``RTC_CNTL_FORCE_DOWNLOAD_BOOT`` (bit 0 of ``0x6000812C``)."""
    cmd = [
        python_exe,
        "-m",
        "esptool",
        "--chip",
        "esp32s3",
        "-p",
        cdc1_port,
        "-b",
        str(CONSOLE_BAUD),
    ]
    if no_stub:
        cmd.append("--no-stub")
    return cmd + [
        "--before",
        "no-reset",
        "--after",
        after,
        "write-mem",
        RTC_CNTL_OPTION1_REG,
        "0x0",
        "0x1",
    ]


def build_esptool_cmd(
    cdc1_port: str,
    baud: int,
    mode: str,
    bundle_dir: Path,
    *,
    after: str = "watchdog-reset",
    python_exe: str = sys.executable,
) -> list[str]:
    """Build the ``python -m esptool`` command line for ``app-only`` or ``full``."""
    base = [
        python_exe,
        "-m",
        "esptool",
        "--chip",
        "esp32s3",
        "-p",
        cdc1_port,
        "-b",
        str(baud),
        "--before",
        "no-reset",
        "--after",
        after,
        "write-flash",
        "--flash-mode",
        "dio",
        "--flash-freq",
        "80m",
        "--flash-size",
        "4MB",
    ]
    if mode == "app-only":
        return base + ["0x10000", str(bundle_dir / "Firmware.bin")]
    if mode == "full":
        return base + [
            "0x0",
            str(bundle_dir / "bootloader.bin"),
            "0x8000",
            str(bundle_dir / "partitions.bin"),
            "0x10000",
            str(bundle_dir / "Firmware.bin"),
        ]
    raise ValueError(f"Unsupported mode: {mode!r} (expected 'app-only' or 'full')")


def send_cli(storage: Any, command: str, pause_s: float = 0.25) -> str:
    try:
        out = storage.send_and_wait_prompt(command + "\r")
    except Exception:
        out = ""
    if pause_s > 0:
        time.sleep(pause_s)
    if isinstance(out, (bytes, bytearray)):
        return out.decode("utf-8", errors="ignore")
    return str(out)


def send_key(storage: Any, key: str, press_type: str = "short", pause_s: float = 0.25) -> None:
    if press_type in ("short", "long"):
        send_cli(storage, f"input send {key} press", 0.05)
        send_cli(storage, f"input send {key} {press_type}", 0.05)
        send_cli(storage, f"input send {key} release", pause_s)
    else:
        send_cli(storage, f"input send {key} {press_type}", pause_s)


def power_cycle_s3(storage: Any, off_s: float = 0.8, boot_s: float = 1.8) -> None:
    send_cli(storage, "power 5v 0", off_s)
    send_cli(storage, "power 5v 1", boot_s)


def wait_for_cdc1(timeout_s: float = 8.0, poll_s: float = 0.2) -> str:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        dev = detect_flipper_cdc1_port()
        if dev:
            return dev
        time.sleep(poll_s)
    raise RuntimeError(f"Flipper secondary CDC port (MI_02) did not enumerate within {timeout_s:.1f}s")


def trigger_bootloader_over_cdc1(cdc1_port: str, baud: int = 115200, wait_s: float = 2.0) -> str:
    import serial  # type: ignore

    transcript = ""
    with serial.Serial(cdc1_port, baudrate=baud, timeout=0.15) as ser:
        ser.write(b"stopscan\n")
        ser.flush()
        time.sleep(0.25)
        ser.write(b"UBOOTLOADER confirm=1\n")
        ser.flush()
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            chunk = ser.read(2048)
            if chunk:
                text = chunk.decode("utf-8", errors="ignore")
                transcript += text
                if "UBOOTLOADER ok=1" in transcript or "waiting for download" in transcript:
                    break
            else:
                time.sleep(0.05)
    # Tolerate already-in-DL-mode (no app reply) as esptool will confirm sync.
    return transcript


def verify_app_over_cdc1(cdc1_port: str, baud: int = 115200, wait_s: float = 2.0) -> dict[str, Any]:
    import serial  # type: ignore

    out = ""
    with serial.Serial(cdc1_port, baudrate=baud, timeout=0.15) as ser:
        # Flush boot/echo noise before sending UINFO so the first line stays clean.
        ser.write(b"\r\n")
        ser.flush()
        drain_end = time.monotonic() + 0.15
        while time.monotonic() < drain_end:
            _ = ser.read(2048)
        for cmd in (b"UINFO\n", b"fgcap\n"):
            ser.write(cmd)
            ser.flush()
            deadline = time.monotonic() + (wait_s / 2.0)
            while time.monotonic() < deadline:
                chunk = ser.read(2048)
                if chunk:
                    out += chunk.decode("utf-8", errors="ignore")
                else:
                    time.sleep(0.05)
    return {
        "uinfo_ok": "UINFO " in out,
        "fgcap_ok": "FGCAP " in out,
        "raw": out,
    }


def _safe_stop_storage(storage: Any) -> None:
    try:
        storage.stop()
    except Exception:
        pass


def reopen_control_storage(
    port: str,
    *,
    settle_s: float = 0.7,
    attempts: int = 16,
    delay_s: float = 0.4,
) -> Any:
    """Wait for Flipper CDC control port re-enumeration and reopen storage."""
    time.sleep(settle_s)
    return fgflipper.open_storage(port, attempts=attempts, delay_s=delay_s)


CONSOLE_BAUD = 115200
REMOTE_FLASHER_ROOT = "/ext/apps_data/esp_flasher"
REMOTE_BUNDLE_NAME = "flippergotchi_s3_unified"


def parse_storage_dirs_and_files(text: str) -> tuple[list[str], list[str]]:
    """Return ``(dirs, files)`` preserving exact order emitted by ``storage list``."""
    dirs: list[str] = []
    files: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m_dir = STORAGE_DIR_RE.match(line)
        if m_dir:
            dirs.append(m_dir.group(1).strip())
            continue
        m_file = STORAGE_FILE_RE.match(line)
        if m_file:
            files.append(m_file.group(1).strip())
    return dirs, files


def run_bridge_flash(
    storage: Any,
    *,
    baud: int,
    mode: str,
    bundle_dir: Path,
    verify: bool = True,
    runner: Any = subprocess.run,
    cdc1_wait_fn: Any = wait_for_cdc1,
    bootloader_fn: Any = trigger_bootloader_over_cdc1,
    verify_fn: Any = verify_app_over_cdc1,
    sleep_fn: Any = time.sleep,
    reopen_storage_fn: Any = None,
) -> dict[str, Any]:
    """Execute the full ``--method bridge`` sequence.

    Always opens the Flipper bridge, runs ``UBOOTLOADER confirm=1``, and verifies
    ``UINFO``/``fgcap`` at ``115200`` baud (app console & ROM initial sync baud).
    Passes the user-requested ``baud`` only to ``esptool`` so it syncs at
    ``115200`` and dynamically upgrades via ``config_callback``.

    On Windows, switching Flipper between single and dual CDC re-enumerates
    the control port (``COM5``), raising ``ClearCommError`` on any previously
    open handle. When ``reopen_storage_fn`` is provided, the control handle is
    closed and reopened cleanly across every ``bridge=1`` / ``loader close``
    transition.
    """
    cur = storage

    def _reopen_after_usb_switch() -> None:
        nonlocal cur
        if reopen_storage_fn is None:
            return
        _safe_stop_storage(cur)
        cur = reopen_storage_fn()

    send_cli(cur, "loader close", 0.3)
    send_cli(cur, "power 5v 1", 1.2)
    send_cli(cur, f'loader open "{FAP_PATH}" bridge=1,baud={CONSOLE_BAUD}', 0.4)
    _reopen_after_usb_switch()
    cdc1 = cdc1_wait_fn()
    bl_text = bootloader_fn(cdc1, baud=CONSOLE_BAUD)
    sleep_fn(0.4)

    # 1. Flash FIRST with --after no-reset so the flasher stub stays alive and
    #    ROM WDT cannot reboot prematurely before write-flash runs.
    cmd = build_esptool_cmd(cdc1, baud, mode, bundle_dir, after="no-reset")
    proc = runner(cmd, check=False)
    esptool_rc = int(getattr(proc, "returncode", 1))
    if esptool_rc != 0:
        send_cli(cur, "loader close", 0.4)
        _reopen_after_usb_switch()
        raise RuntimeError(f"esptool failed with rc={esptool_rc}")

    # 2. Clear sticky RTC_CNTL_FORCE_DOWNLOAD_BOOT (0x6000812C bit 0) and trigger
    #    hardware RTC watchdog reset (without --no-stub so it talks to the live stub).
    #    Tolerate rc=2 when 'E' (0x45) of "ESP-ROM:" arrives during disconnect.
    clear_cmd = build_clear_force_dl_cmd(cdc1, after="watchdog-reset", no_stub=False)
    clear_proc = runner(clear_cmd, check=False, capture_output=True, text=True)
    clear_dl_rc = int(getattr(clear_proc, "returncode", 1))
    clear_out = (getattr(clear_proc, "stdout", "") or "") + (getattr(clear_proc, "stderr", "") or "")
    if clear_out:
        print(clear_out, end="" if clear_out.endswith("\n") else "\n")
    clear_ok = (
        clear_dl_rc == 0
        or "Wrote 0x00000000" in clear_out
        or "Hard resetting with a watchdog" in clear_out
    )
    if not clear_ok:
        send_cli(cur, "loader close", 0.4)
        _reopen_after_usb_switch()
        raise RuntimeError(f"esptool clear-force-dl failed with rc={clear_dl_rc}")

    # Allow S3 to boot cleanly from hardware RTC watchdog reset (no 5V drop).
    sleep_fn(2.0)
    reset_path = "watchdog-reset"

    verify_info: dict[str, Any] | None = None
    if verify:
        verify_info = verify_fn(cdc1, baud=CONSOLE_BAUD)
        if not verify_info.get("uinfo_ok"):
            # Fallback once to 5V power cycle if WDT boot didn't answer.
            send_cli(cur, "loader close", 0.4)
            _reopen_after_usb_switch()
            power_cycle_s3(cur, off_s=0.8, boot_s=1.8)
            send_cli(cur, f'loader open "{FAP_PATH}" bridge=1,baud={CONSOLE_BAUD}', 0.4)
            _reopen_after_usb_switch()
            cdc1_v = cdc1_wait_fn()
            verify_info = verify_fn(cdc1_v, baud=CONSOLE_BAUD)
            reset_path = "watchdog-reset+power-cycle-fallback"

    send_cli(cur, "loader close", 0.4)
    _reopen_after_usb_switch()

    return {
        "method": "bridge",
        "cdc1_port": cdc1,
        "mode": mode,
        "baud": baud,
        "bootloader_seen": (
            "UBOOTLOADER ok=1" in bl_text or "waiting for download" in bl_text
        ),
        "clear_dl_rc": clear_dl_rc,
        "esptool_rc": esptool_rc,
        "reset_path": reset_path,
        "verify": verify_info,
        "final_storage": cur,
    }


def select_file_index_in_picker(
    storage: Any,
    entries: list[str],
    filename: str,
) -> int:
    if filename not in entries:
        raise RuntimeError(f"File {filename!r} not found in storage listing: {entries}")
    idx = entries.index(filename)
    for _ in range(idx):
        send_key(storage, "down", "short", 0.2)
    send_key(storage, "ok", "short", 0.4)
    return idx


def select_bundle_bin_in_picker(
    storage: Any,
    parent_entries: list[str],
    bundle_entries: list[str],
    bundle_dir_name: str,
    filename: str,
) -> tuple[int, int]:
    """Select ``bundle_dir_name`` from parent picker, then ``filename`` inside it."""
    if bundle_dir_name not in parent_entries:
        raise RuntimeError(
            f"Bundle dir {bundle_dir_name!r} not found in {REMOTE_FLASHER_ROOT}: {parent_entries}"
        )
    dir_idx = parent_entries.index(bundle_dir_name)
    for _ in range(dir_idx):
        send_key(storage, "down", "short", 0.2)
    send_key(storage, "ok", "short", 0.5)

    bin_idx = select_file_index_in_picker(storage, bundle_entries, filename)
    return dir_idx, bin_idx


def run_esp_flasher_flow(
    storage: Any,
    *,
    mode: str,
    flash_wait_s: float = 120.0,
    verify: bool = True,
    runner: Any = subprocess.run,
    sleep_fn: Any = time.sleep,
    reopen_storage_fn: Any = None,
    cdc1_wait_fn: Any = wait_for_cdc1,
    verify_fn: Any = verify_app_over_cdc1,
) -> dict[str, Any]:
    """Drive installed ``esp_flasher.fap`` using verified Browse indices.

    ``esp_flasher.fap`` opens ``dialog_file_browser_show`` at parent
    ``/ext/apps_data/esp_flasher`` with a ``.bin`` extension filter. Each picker
    therefore enters ``flippergotchi_s3_unified`` first and then selects the
    target ``.bin`` entry.
    """
    cur = storage

    def _reopen_after_usb_switch() -> None:
        nonlocal cur
        if reopen_storage_fn is None:
            return
        _safe_stop_storage(cur)
        cur = reopen_storage_fn()

    send_cli(cur, "loader close", 0.3)
    send_cli(cur, "power 5v 1", 1.2)
    # 1. Enter ROM download mode via FlipperGotchi ESPBoot (keeps 5V OTG on exit).
    send_cli(
        cur,
        f'loader open "{FAP_PATH}" action=ESPBoot,start=1,delay=500,keep_otg=1',
        3.0,
    )
    _reopen_after_usb_switch()
    send_cli(cur, "loader close", 0.4)
    _reopen_after_usb_switch()

    # 2. Query both parent (/ext/apps_data/esp_flasher) and bundle directory order.
    parent_listing = send_cli(cur, f'storage list "{REMOTE_FLASHER_ROOT}"', 0.3)
    parent_dirs, parent_files = parse_storage_dirs_and_files(parent_listing)
    parent_bin_entries = parent_dirs + [f for f in parent_files if f.lower().endswith(".bin")]

    bundle_listing = send_cli(cur, f'storage list "{REMOTE_BUNDLE_DIR}"', 0.3)
    bundle_dirs, bundle_files = parse_storage_dirs_and_files(bundle_listing)
    bundle_bin_entries = bundle_dirs + [f for f in bundle_files if f.lower().endswith(".bin")]

    # 3. Open ESP Flasher and enter Browse menu (index 0: Flash ESP).
    send_cli(cur, f'loader open "{ESP_FLASHER_PATH}"', 1.0)
    send_key(cur, "ok", "short", 0.6)

    cursor = CursorTracker(0)

    def _move_and_ok(item_key: str, pause_s: float = 0.5) -> None:
        for k in cursor.move_to(ESP_FLASHER_BROWSE[item_key]):
            send_key(cur, k, "short", 0.22)
        send_key(cur, "ok", "short", pause_s)

    # Toggle S3/C3/C6 checkbox so Bootloader offset switches 0x1000 -> 0x0.
    _move_and_ok("select_s3", 0.35)

    selected: dict[str, tuple[int, int]] = {}
    if mode == "full":
        _move_and_ok("bootloader", 0.5)
        selected["bootloader.bin"] = select_bundle_bin_in_picker(
            cur, parent_bin_entries, bundle_bin_entries, REMOTE_BUNDLE_NAME, "bootloader.bin"
        )
        _move_and_ok("partitions", 0.5)
        # No No/Yes dialog on Part Table in 0xchocolate esp_flasher.fap.
        selected["partitions.bin"] = select_bundle_bin_in_picker(
            cur, parent_bin_entries, bundle_bin_entries, REMOTE_BUNDLE_NAME, "partitions.bin"
        )

    _move_and_ok("firmware_a", 0.5)
    selected["Firmware.bin"] = select_bundle_bin_in_picker(
        cur, parent_bin_entries, bundle_bin_entries, REMOTE_BUNDLE_NAME, "Firmware.bin"
    )

    _move_and_ok("flash_slow", flash_wait_s)
    send_cli(cur, "loader close", 0.4)

    # Clear sticky FORCE_DOWNLOAD_BOOT and trigger hardware WDT reboot over bridge
    # (tolerate non-zero if chip already rebooted on its own).
    send_cli(cur, f'loader open "{FAP_PATH}" bridge=1,baud={CONSOLE_BAUD}', 0.4)
    _reopen_after_usb_switch()
    cdc1_v = cdc1_wait_fn()
    clear_proc = runner(
        build_clear_force_dl_cmd(cdc1_v, after="watchdog-reset", no_stub=False),
        check=False,
        capture_output=True,
        text=True,
    )
    clear_dl_rc = int(getattr(clear_proc, "returncode", 1))
    clear_out = (getattr(clear_proc, "stdout", "") or "") + (getattr(clear_proc, "stderr", "") or "")
    if clear_out:
        print(clear_out, end="" if clear_out.endswith("\n") else "\n")
    sleep_fn(2.0)

    verify_info: dict[str, Any] | None = None
    if verify:
        verify_info = verify_fn(cdc1_v, baud=CONSOLE_BAUD)

    send_cli(cur, "loader close", 0.4)
    _reopen_after_usb_switch()

    return {
        "method": "esp-flasher",
        "mode": mode,
        "selected_indices": selected,
        "clear_dl_rc": clear_dl_rc,
        "verify": verify_info,
        "final_storage": cur,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Flipper control port (auto-detected if omitted)")
    parser.add_argument(
        "--method",
        choices=("bridge", "esp-flasher"),
        default="bridge",
        help="Flashing transport method (default: bridge)",
    )
    parser.add_argument(
        "--mode",
        choices=("app-only", "full"),
        default="app-only",
        help="Flash only Firmware.bin at 0x10000 or full 3-image layout (default: app-only)",
    )
    parser.add_argument("--baud", type=int, default=115200, help="Bridge/esptool baud rate")
    parser.add_argument(
        "--bundle-dir",
        type=Path,
        default=Path("release") / "esp_flasher" / "flippergotchi_s3_unified",
        help="Local Unified S3 flash bundle directory (used by --method bridge)",
    )
    parser.add_argument(
        "--allow-ch343",
        action="store_true",
        help="Override CH343 (1A86:55D3) UART0 contention check",
    )
    parser.add_argument(
        "--flash-wait",
        type=float,
        default=180.0,
        help="Seconds to wait for esp_flasher.fap FLASH - slow (default: 180.0)",
    )
    parser.add_argument(
        "--no-verify",
        action="store_true",
        help="Skip post-flash UINFO/fgcap verification over bridge",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print full flashing plan without opening any serial port",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    bundle_dir = args.bundle_dir.resolve()

    if args.method == "bridge":
        required = ("Firmware.bin",) if args.mode == "app-only" else ("bootloader.bin", "partitions.bin", "Firmware.bin")
        missing = [f for f in required if not (bundle_dir / f).is_file()]
        if missing:
            raise SystemExit(f"Missing bundle files in {bundle_dir}: {', '.join(missing)}")

    if args.dry_run:
        print(f"[dry-run] method={args.method} mode={args.mode} baud={args.baud}")
        if args.method == "bridge":
            print(f"[dry-run] 1. power 5v 1 (1.2s) && loader open \"{FAP_PATH}\" bridge=1,baud={CONSOLE_BAUD}")
            print(f"[dry-run] 2. CDC1 ({CONSOLE_BAUD}): stopscan -> UBOOTLOADER confirm=1")
            print("[dry-run] 3. " + " ".join(build_esptool_cmd("<CDC1>", args.baud, args.mode, bundle_dir, after="no-reset")))
            print("[dry-run] 4. " + " ".join(build_clear_force_dl_cmd("<CDC1>", after="watchdog-reset", no_stub=False)))
            print("[dry-run] 5. Sleep 2.0s (hardware WDT reboot; fallback 5V cycle only if verify misses)")
            if not args.no_verify:
                print(f"[dry-run] 6. Verify UINFO + fgcap over open CDC1 ({CONSOLE_BAUD}), then loader close")
        else:
            print(f"[dry-run] 1. power 5v 1 (1.2s) && FlipperGotchi ESPBoot (keep_otg=1)")
            print(f"[dry-run] 2. storage list \"{REMOTE_FLASHER_ROOT}\" + \"{REMOTE_BUNDLE_DIR}\" (.bin filter)")
            print(f"[dry-run] 3. esp_flasher.fap Browse indices {ESP_FLASHER_BROWSE} (mode={args.mode}, flash_wait={args.flash_wait}s)")
            print("[dry-run] 4. bridge=1 (115200) -> write-mem 0x6000812C 0x0 0x1 --after watchdog-reset -> sleep 2.0s")
            if not args.no_verify:
                print(f"[dry-run] 5. Verify UINFO + fgcap over bridge=1,baud={CONSOLE_BAUD}")
        return 0

    ch343_ports = detect_ch343_ports()
    if ch343_ports and not args.allow_ch343:
        raise SystemExit(
            f"CH343 USB-UART bridge detected on {', '.join(ch343_ports)} (1A86:55D3), which holds "
            "ESP32-S3 GPIO43/44 UART0. Unplug the S3 PC USB cable and retry, or pass --allow-ch343 "
            "to override."
        )

    port = args.port or fgflipper.detect_flipper_control_port()
    if not port:
        raise SystemExit("Unable to detect Flipper control port")

    storage = fgflipper.open_storage(port)
    active_storage = storage
    try:
        if args.method == "bridge":
            result = run_bridge_flash(
                storage,
                baud=args.baud,
                mode=args.mode,
                bundle_dir=bundle_dir,
                verify=not args.no_verify,
                reopen_storage_fn=lambda: reopen_control_storage(port),
            )
            active_storage = result.pop("final_storage", active_storage)
        else:
            result = run_esp_flasher_flow(
                storage,
                mode=args.mode,
                flash_wait_s=args.flash_wait,
                verify=not args.no_verify,
                reopen_storage_fn=lambda: reopen_control_storage(port),
            )
            active_storage = result.pop("final_storage", active_storage)
    finally:
        _safe_stop_storage(active_storage)

    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
