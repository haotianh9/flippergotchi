#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Push FlipperGotchi FAP and Unified ESP32-S3 flash bundle to Flipper SD.

Verifies per-file MD5 checksums on Flipper storage. Optionally removes only
the three legacy S2 root staging files under ``/ext/apps_data/esp_flasher/``
with ``--clean-legacy-s2-root``.

Usage:
    python tools/push_unified_s3_to_flipper.py --port COM5 --clean-legacy-s2-root
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fgflipper  # noqa: E402

REMOTE_APP_DIR = "/ext/apps/GPIO"
REMOTE_APP = f"{REMOTE_APP_DIR}/flippergotchi.fap"
REMOTE_FLASHER_ROOT = "/ext/apps_data/esp_flasher"
REMOTE_BUNDLE_DIR = f"{REMOTE_FLASHER_ROOT}/flippergotchi_s3_unified"

LEGACY_S2_ROOT_FILES: tuple[str, ...] = (
    f"{REMOTE_FLASHER_ROOT}/00_flippergotchi_boot.bin",
    f"{REMOTE_FLASHER_ROOT}/01_flippergotchi_partitions.bin",
    f"{REMOTE_FLASHER_ROOT}/02_flippergotchi_firmware.bin",
)

EXPECTED_BUNDLE_FILES: tuple[str, ...] = (
    "bootloader.bin",
    "partitions.bin",
    "Firmware.bin",
    "README.txt",
)


def ensure_dir(storage: Any, path: str) -> None:
    current = ""
    for part in [segment for segment in path.split("/") if segment]:
        current += f"/{part}"
        try:
            storage.mkdir(current)
        except Exception:
            pass


def push_file_verified(storage: Any, local_path: Path, remote_path: str) -> str:
    """Upload ``local_path`` to ``remote_path`` and verify MD5 matches."""
    try:
        storage.remove(remote_path)
    except Exception:
        pass
    storage.send_file(str(local_path), remote_path)
    local_md5 = str(storage.hash_local(str(local_path))).strip().lower()
    remote_md5 = str(storage.hash_flipper(remote_path)).strip().lower()
    if remote_md5 != local_md5:
        raise RuntimeError(
            f"MD5 mismatch for {remote_path}: local={local_md5} remote={remote_md5}"
        )
    return remote_md5


def stage_to_storage(
    storage: Any,
    fap: Path,
    bundle_dir: Path,
    *,
    clean_legacy_s2_root: bool = False,
) -> dict[str, Any]:
    """Push FAP + bundle files onto ``storage`` and return a verification summary."""
    try:
        storage.send_and_wait_prompt("loader close\r")
    except Exception:
        pass

    ensure_dir(storage, REMOTE_APP_DIR)
    ensure_dir(storage, REMOTE_FLASHER_ROOT)
    ensure_dir(storage, REMOTE_BUNDLE_DIR)

    pushed: dict[str, str] = {}
    pushed[REMOTE_APP] = push_file_verified(storage, fap, REMOTE_APP)

    for local_file in sorted(bundle_dir.iterdir()):
        if not local_file.is_file():
            continue
        remote_path = f"{REMOTE_BUNDLE_DIR}/{local_file.name}"
        pushed[remote_path] = push_file_verified(storage, local_file, remote_path)

    removed: list[str] = []
    if clean_legacy_s2_root:
        for legacy_path in LEGACY_S2_ROOT_FILES:
            try:
                storage.remove(legacy_path)
                removed.append(legacy_path)
            except Exception:
                pass

    return {"pushed_md5": pushed, "removed_legacy_s2_root": removed}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Flipper control port (auto-detected if omitted)")
    parser.add_argument(
        "--fap",
        type=Path,
        default=Path("firmware") / "flipper_app" / "dist" / "flippergotchi.fap",
        help="Built FlipperGotchi FAP artifact",
    )
    parser.add_argument(
        "--bundle-dir",
        type=Path,
        default=Path("release") / "esp_flasher" / "flippergotchi_s3_unified",
        help="Local Unified S3 flash bundle directory",
    )
    parser.add_argument(
        "--clean-legacy-s2-root",
        action="store_true",
        help="Remove only the 3 stale S2 root copies (00/01/02_flippergotchi_*.bin)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate local files and print planned operations without opening serial ports",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    fap = args.fap.resolve()
    bundle_dir = args.bundle_dir.resolve()
    if not fap.exists():
        raise SystemExit(f"Missing FAP: {fap}")
    if not bundle_dir.exists():
        raise SystemExit(f"Missing bundle dir: {bundle_dir}")

    missing = [name for name in EXPECTED_BUNDLE_FILES if not (bundle_dir / name).is_file()]
    if missing:
        raise SystemExit(f"Incomplete bundle dir {bundle_dir}; missing: {', '.join(missing)}")

    if args.dry_run:
        print(f"[dry-run] Would push {fap} -> {REMOTE_APP}")
        for local_file in sorted(bundle_dir.iterdir()):
            if local_file.is_file():
                print(f"[dry-run] Would push {local_file} -> {REMOTE_BUNDLE_DIR}/{local_file.name}")
        if args.clean_legacy_s2_root:
            for legacy_path in LEGACY_S2_ROOT_FILES:
                print(f"[dry-run] Would remove legacy S2 root file {legacy_path}")
        return 0

    port = args.port or fgflipper.detect_flipper_control_port()
    if not port:
        raise SystemExit("Unable to detect Flipper control port")

    storage = fgflipper.open_storage(port)
    try:
        summary = stage_to_storage(
            storage,
            fap,
            bundle_dir,
            clean_legacy_s2_root=args.clean_legacy_s2_root,
        )
    finally:
        storage.stop()

    print(
        f"Verified {len(summary['pushed_md5'])} files on Flipper ({port}); "
        f"removed {len(summary['removed_legacy_s2_root'])} legacy S2 root files."
    )
    for path, md5 in summary["pushed_md5"].items():
        print(f"  OK {path} md5={md5}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
