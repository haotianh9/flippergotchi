#!/usr/bin/env python3
"""Stage an ESP-SDR (ESP32-S2) flash bundle from an ESP-IDF build directory.

Phase 1 bring-up prep. This only STAGES artifacts and writes the exact esptool
command + checksums; it never flashes. Flashing requires explicit user approval
(AGENTS.md) and the board must first be recovered into the bootloader manually
(BOOT/RESET). ESP-SDR is receive-only; this bundle carries no transmit firmware.

Default source is the read-only vendor/esp-sdr submodule build (build-s2). The
ESP-IDF flash layout is read from the build's flash_args so offsets stay correct.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_revision(repo: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=False,
        )
    except OSError:
        return "unavailable"
    return result.stdout.strip() if result.returncode == 0 else "unavailable"


def parse_flash_args(build_dir: Path) -> tuple[list[str], list[tuple[str, Path]]]:
    """Return (flash option flags, [(offset, absolute bin path)]) from flash_args."""
    text = (build_dir / "flash_args").read_text(encoding="utf-8")
    flags: list[str] = []
    images: list[tuple[str, Path]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("--"):
            flags.extend(line.split())
        else:
            offset, rel = line.split(None, 1)
            images.append((offset, build_dir / rel.strip()))
    return flags, images


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path,
                        default=ROOT / "vendor" / "esp-sdr" / "build-s2")
    parser.add_argument("--out-dir", type=Path,
                        default=ROOT / "tmp" / "esp_flasher" / "espsdr_s2")
    parser.add_argument("--port", default="COM7",
                        help="ESP32-S2 native-USB port placeholder for the README command")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    build_dir = args.build_dir.resolve()
    out_dir = args.out_dir.resolve()
    if not (build_dir / "flash_args").exists():
        raise SystemExit(f"no flash_args in {build_dir}; build first (tools/build_espsdr_s2.ps1)")
    out_dir.mkdir(parents=True, exist_ok=True)

    flags, images = parse_flash_args(build_dir)
    staged: list[tuple[str, Path]] = []
    for offset, src in images:
        if not src.exists():
            raise SystemExit(f"missing build artifact: {src}")
        dst = out_dir / src.name
        shutil.copy2(src, dst)
        staged.append((offset, dst))

    flash_cmd = "esptool.py --chip esp32s2 -p " + args.port + " -b 460800 " + " ".join(flags)
    flash_cmd += " write_flash " + " ".join(f"{off} {dst.name}" for off, dst in staged)

    lines = [
        "ESP-SDR ESP32-S2 flash bundle (Phase 1, RECEIVE-ONLY)",
        f"Build source: {build_dir}",
        f"esp-sdr submodule pin: {git_revision(ROOT / 'vendor' / 'esp-sdr')}",
        f"FlipperGotchi repo HEAD: {git_revision(ROOT)}",
        "",
        "Flash layout (offset -> file, SHA-256):",
    ]
    for offset, dst in staged:
        lines.append(f"  {offset}  {dst.name}  {sha256(dst)}")
    lines += [
        "",
        "Flash over ESP32-S2 native USB (board must be in bootloader: hold BOOT,",
        "tap RESET, release BOOT). Flashing requires explicit user approval.",
        "  " + flash_cmd,
        "",
        "After flash, validate receive-only with: python tools/espsdr_probe.py --port " + args.port,
        "Rollback to Marauder: tmp/esp_flasher/marauder_restore_stage/ (see baseline.md).",
    ]
    (out_dir / "README.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Bundle staged at {out_dir}")
    for offset, dst in staged:
        print(f"  {offset}  {dst.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())