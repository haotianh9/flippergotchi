#!/usr/bin/env python3
"""Package Flipper Zero ESP Flasher bundles for ESP32-S3 images.

Stages two receive-only bundles under ``release/esp_flasher/`` (never flashes):
  1. ``flippergotchi_s3_unified/`` — unified R2 + Flipper compatibility image
     from ``C:\\fg\\b_unified_s3`` (bootloader 0x0, partitions 0x8000, app 0x10000).
  2. ``flippergotchi_s3_espsdr/`` — standalone ESP-SDR S3 restore image from
     ``vendor/esp-sdr/build-s3/`` (bootloader 0x0, partitions 0x8000, app 0x10000).

Each bundle contains ``bootloader.bin`` (0x0), ``partitions.bin`` (0x8000),
``Firmware.bin`` (0x10000), and ``README.txt`` with exact ESP32-S3 offsets and
SHA-256 checksums. Reuses ``tools/fgflipper.py`` helpers.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fgflipper  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FAP_PATH = ROOT / "firmware" / "flipper_app" / "dist" / "flippergotchi.fap"
BUNDLE_NAMES = (
    ("0x0", "bootloader/bootloader.bin", "bootloader.bin"),
    ("0x8000", "partition_table/partition-table.bin", "partitions.bin"),
)


def _detect_firmware_version(build_dir: Path, fallback: str) -> str:
    cfg = build_dir / "config" / "sdkconfig.json"
    if cfg.exists():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("FG_LAB_TX_ENABLE"):
                return f"{fallback} (lab_tx=1)"
        except (OSError, json.JSONDecodeError):
            pass
    return fallback


def _detect_profile(build_dir: Path) -> str:
    cfg = build_dir / "config" / "sdkconfig.json"
    if cfg.exists():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                ble = bool(data.get("FG_ENABLE_BLE_RX"))
                lab = bool(data.get("FG_LAB_TX_ENABLE"))
                if ble and lab:
                    return "ble_lab_tx"
                if ble:
                    return "ble_field_rx"
                if lab:
                    return "core_lab_tx"
                return "core_field_rx"
        except (OSError, json.JSONDecodeError):
            pass
    name = build_dir.name.lower()
    if "lab" in name:
        return "ble_lab_tx"
    if "ble" in name:
        return "ble_field_rx"
    if "espsdr" in name or "build-s3" in name:
        return "standalone_espsdr"
    return "unified_s3"


def _find_app_bin(build_dir: Path, preferred: str) -> Path:
    cand = build_dir / preferred
    if cand.exists():
        return cand
    flash_args = build_dir / "flash_args"
    if flash_args.exists():
        for line in flash_args.read_text(encoding="utf-8").splitlines():
            parts = line.strip().split()
            if len(parts) == 2 and parts[0].lower() == "0x10000":
                path = build_dir / parts[1]
                if path.exists():
                    return path
    raise FileNotFoundError(f"app binary not found in {build_dir} (preferred={preferred})")


def _read_flash_flags(build_dir: Path) -> str:
    flash_args = build_dir / "flash_args"
    if not flash_args.exists():
        return "--flash-mode dio --flash-freq 80m --flash-size 4MB"
    flags: list[str] = []
    for line in flash_args.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("--"):
            flags.extend(s.split())
    return " ".join(flags) if flags else "--flash-mode dio --flash-freq 80m --flash-size 4MB"


def stage_s3_bundle(
    build_dir: Path,
    out_dir: Path,
    title: str,
    app_filename: str,
    notes: list[str] | None = None,
    *,
    firmware_version: str = "unified-r9-4",
    profile: str | None = None,
    fap_path: Path | None = None,
) -> dict[str, dict[str, object]]:
    """Copy bootloader, partitions, and app into a Flipper ESP Flasher bundle."""
    build_dir = build_dir.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    app_src = _find_app_bin(build_dir, app_filename)
    mapping: list[tuple[str, Path, str]] = [
        (off, build_dir / rel, dst_name) for off, rel, dst_name in BUNDLE_NAMES
    ]
    mapping.append(("0x10000", app_src, "Firmware.bin"))

    meta: dict[str, dict[str, object]] = {}
    for off, src, dst_name in mapping:
        if not src.exists():
            raise FileNotFoundError(f"missing build artifact: {src}")
        dst = out_dir / dst_name
        shutil.copy2(src, dst)
        meta[dst_name] = {
            "offset": off,
            "size": dst.stat().st_size,
            "sha256": fgflipper.sha256_file(dst),
            "source": src.name,
        }

    git_head = fgflipper.git_revision(ROOT)
    esp_sdr_pin = fgflipper.git_revision(ROOT / "vendor" / "esp-sdr")
    resolved_profile = profile or _detect_profile(build_dir)
    resolved_version = _detect_firmware_version(build_dir, firmware_version)
    fap_candidate = fap_path if fap_path is not None else DEFAULT_FAP_PATH
    flipper_fap_meta: dict[str, object] | None = None
    if fap_candidate.exists():
        flipper_fap_meta = {
            "path": str(fap_candidate.name),
            "size": fap_candidate.stat().st_size,
            "sha256": fgflipper.sha256_file(fap_candidate),
        }

    manifest = {
        "firmware_version": resolved_version,
        "profile": resolved_profile,
        "git_head": git_head,
        "esp_sdr_pin": esp_sdr_pin,
        "files": meta,
        "flipper_fap": flipper_fap_meta,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )

    flags = _read_flash_flags(build_dir)
    lines = [
        title,
        f"Build source: {build_dir}",
        f"FlipperGotchi HEAD: {git_head}",
        f"esp-sdr pin: {esp_sdr_pin}",
        "",
        "ESP32-S3 Flipper ESP Flasher layout (offset  file  size  SHA-256):",
    ]
    for dst_name in ("bootloader.bin", "partitions.bin", "Firmware.bin"):
        info = meta[dst_name]
        lines.append(f"  {info['offset']:<7}  {dst_name:<14}  {info['size']:>7} B  {info['sha256']}")

    lines += [
        "",
        "ESP32-S3 esptool command (hold BOOT, tap RESET if needed):",
        f"  esptool --chip esp32s3 -p <COM_PORT> -b 921600 {flags} write-flash "
        "0x0 bootloader.bin 0x8000 partitions.bin 0x10000 Firmware.bin",
        "",
        "Flipper ESP Flasher app: enter Manual Flash, select Bootloader (0x0),",
        "Part Table (0x8000), FirmwareA (0x10000) from this folder.",
    ]
    if notes:
        lines.append("")
        lines.extend(notes)

    (out_dir / "README.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return meta


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--unified-build-dir", type=Path, default=Path(r"C:\fg\b_unified_s3"))
    ap.add_argument("--espsdr-build-dir", type=Path, default=ROOT / "vendor" / "esp-sdr" / "build-s3")
    ap.add_argument("--out-root", type=Path, default=ROOT / "release" / "esp_flasher")
    ap.add_argument("--skip-unified", action="store_true")
    ap.add_argument("--skip-espsdr", action="store_true")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.skip_unified:
        meta = stage_s3_bundle(
            build_dir=args.unified_build_dir,
            out_dir=args.out_root / "flippergotchi_s3_unified",
            title="FlipperGotchi ESP32-S3 Unified R2 + Flipper Compat Bundle (RECEIVE-ONLY)",
            app_filename="unified_r2.bin",
            notes=[
                "Console: UART0 (GPIO43/44) at 115200 8N1.",
                "Supports R2 diagnostics (UINFO/USTATUS/UMEM/UWIFI/USDR/UCYCLE/ULEASE_TEST/URESET)",
                "and FlipperGotchi surface (fgcap/fgradio/fgsdr/stopscan/channel/sniffbeacon/scanall/sniffraw).",
                "Strictly receive-only; license gate (§8.13) open before redistribution.",
            ],
        )
        print(f"Staged {args.out_root / 'flippergotchi_s3_unified'}: Firmware.bin={meta['Firmware.bin']['sha256']}")

    if not args.skip_espsdr:
        meta = stage_s3_bundle(
            build_dir=args.espsdr_build_dir,
            out_dir=args.out_root / "flippergotchi_s3_espsdr",
            title="Standalone ESP-SDR ESP32-S3 Restore Bundle (RECEIVE-ONLY)",
            app_filename="esp_sdr.bin",
            notes=[
                "Standalone ESP-SDR reference/restore image (S3SDR 6 burst 16380, UART 2 Mbaud).",
            ],
        )
        print(f"Staged {args.out_root / 'flippergotchi_s3_espsdr'}: Firmware.bin={meta['Firmware.bin']['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
