#!/usr/bin/env python3
"""Create an ESP Flasher bundle for FlipperGotchi v0.8."""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINNED_ESP32_COMMIT = "fe356c4c6115899ed87237344189cdb742188dbc"


def git_revision(repo: Path) -> str:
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


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_one(build_dir: Path, suffix: str) -> Path:
    matches = sorted(build_dir.glob(f"*{suffix}"))
    if not matches:
        raise FileNotFoundError(f"Missing {suffix} in {build_dir}")
    return matches[0]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True, help="ESP32 build output directory")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("release") / "esp_flasher" / "flippergotchi_v0_8",
        help="Output bundle directory",
    )
    parser.add_argument(
        "--esp32-dir",
        type=Path,
        default=Path("firmware") / "esp32_firmware" / "ESP32Marauder",
        help="ESP32 working fork (for provenance only; it is intentionally gitignored)",
    )
    parser.add_argument(
        "--board-note",
        default="Validated Flipper-UART image: CDCOnBoot=default, UploadMode=cdc, -DMARAUDER_FLIPPER -DMARAUDER_DEBUG_USB_BOOT",
        help="Short README note stored with the bundle",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    build_dir = args.build_dir.resolve()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    bootloader = find_one(build_dir, ".bootloader.bin")
    partitions = find_one(build_dir, ".partitions.bin")
    firmware = find_one(build_dir, ".ino.bin")

    shutil.copy2(bootloader, out_dir / bootloader.name)
    shutil.copy2(partitions, out_dir / partitions.name)
    shutil.copy2(firmware, out_dir / "Firmware.bin")
    esp32_revision = git_revision(args.esp32_dir.resolve())
    provenance_note = (
        f"Pinned ESP32 fork commit: {PINNED_ESP32_COMMIT}\n"
        f"ESP32 worktree HEAD: {esp32_revision}\n"
        f"FlipperGotchi repo HEAD: {git_revision(ROOT)}\n"
        f"Firmware.bin SHA-256: {sha256(out_dir / 'Firmware.bin')}\n"
    )
    if esp32_revision not in {PINNED_ESP32_COMMIT, "unavailable"}:
        provenance_note += "WARNING: ESP32 worktree is not at the pinned commit.\n"

    (out_dir / "README.txt").write_text(
        "FlipperGotchi v0.8 ESP Flasher bundle\n"
        f"Build source: {build_dir}\n"
        f"{args.board_note}\n"
        f"{provenance_note}",
        encoding="utf-8",
    )

    print(f"Bundle written to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
