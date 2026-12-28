#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Package Flipper Zero ESP Flasher bundles for ESP32-S3 unified images.

Stages Flipper ESP Flasher bundles under ``release/esp_flasher/`` (never flashes):
  - ``flippergotchi_s3_unified/`` — unified Radio OS + Flipper compatibility
    image (bootloader 0x0, partitions 0x8000, app 0x10000).
  - Optional standalone ESP-SDR restore bundle ONLY when ``--include-espsdr`` is
    explicitly passed and the optional ``vendor/esp-sdr`` tree exists (public
    clean-checkout builds keep all 9 ``vendor/`` submodules uninitialized).

Validates build-time provenance and rejects stale or mixed-profile build dirs
using ``tools/package_rc1_release.py``.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fgflipper  # noqa: E402
import package_rc1_release as rc1_pkg  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FAP_PATH = ROOT / "firmware" / "flipper_app" / "dist" / "flippergotchi.fap"
DEFAULT_UNIFIED_BUILD_DIR = ROOT / "build" / "s3_public_unified"
BUNDLE_NAMES = (
    ("0x0", "bootloader/bootloader.bin", "bootloader.bin"),
    ("0x8000", "partition_table/partition-table.bin", "partitions.bin"),
)


def _detect_firmware_version(
    build_dir: Path,
    fallback: str | None = None,
    *,
    app_main_path: Path | None = None,
) -> str:
    base = fallback if fallback is not None else rc1_pkg.detect_fw_version(app_main_path)
    flags = rc1_pkg.parse_sdkconfig_flags(build_dir)
    if flags.get("FG_LAB_TX_ENABLE"):
        return f"{base} (lab_tx=1)"
    return base


def _detect_profile(build_dir: Path) -> str:
    name = build_dir.name.lower()
    if "espsdr" in name or "build-s3" in name:
        return "standalone_espsdr"
    if (build_dir / "sdkconfig").exists() or (build_dir / "config" / "sdkconfig.json").exists():
        _flags, profile = rc1_pkg.validate_sdkconfig_consistency(build_dir)
        return profile
    if "lab" in name:
        return "private_lab"
    if "rx_only" in name:
        return "rx_only"
    if "public" in name or "ble" in name:
        return "public_unified"
    return "unified_s3"


def _submodule_revision_or_uninitialized(submodule_dir: Path) -> str:
    """Return submodule HEAD only when the submodule itself is initialized."""
    if not (submodule_dir / ".git").exists():
        return "uninitialized"
    return fgflipper.git_revision(submodule_dir)


def _find_app_bin(build_dir: Path, preferred: str) -> Path:
    return rc1_pkg.find_app_bin(build_dir, preferred)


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


def _default_title_and_notes(profile: str) -> tuple[str, list[str]]:
    if profile == "rx_only":
        return (
            "FlipperGotchi ESP32-S3 Unified Radio OS Bundle (COMPILE-TIME RX-ONLY)",
            [
                "Console: UART0 (GPIO43/44) at 115200 8N1.",
                "Profile: rx_only (compile-time receive-only, zero TX symbols linked).",
                "Supports unified diagnostics and passive FlipperGotchi surface.",
                "See THIRD_PARTY_NOTICES.md and docs/first_public_release.md before redistribution.",
            ],
        )
    if profile == "public_unified":
        return (
            "FlipperGotchi ESP32-S3 Unified Radio OS Bundle (PUBLIC UNIFIED — BOOTS DISARMED)",
            [
                "Console: UART0 (GPIO43/44) at 115200 8N1.",
                "Profile: public_unified (boots DISARMED; explicit bounded authorization required for low-power standard Wi-Fi/BLE lab TX; SDR TX excluded).",
                "See THIRD_PARTY_NOTICES.md and docs/first_public_release.md before redistribution.",
            ],
        )
    if profile == "private_lab":
        return (
            "FlipperGotchi ESP32-S3 Unified Radio OS Bundle (PRIVATE LAB BENCH ONLY — DO NOT DISTRIBUTE PUBLICLY)",
            [
                "Console: UART0 (GPIO43/44) at 115200 8N1.",
                "WARNING: private_lab bench image (AUTO_ARM + experimental SDR DAC TX). Not eligible for public release.",
            ],
        )
    return (
        "FlipperGotchi ESP32-S3 Unified Radio OS Bundle",
        [
            "Console: UART0 (GPIO43/44) at 115200 8N1.",
            "See THIRD_PARTY_NOTICES.md and docs/first_public_release.md for current release status.",
        ],
    )


def stage_s3_bundle(
    build_dir: Path,
    out_dir: Path,
    title: str | None = None,
    app_filename: str = "unified_r2.bin",
    notes: list[str] | None = None,
    *,
    firmware_version: str | None = None,
    profile: str | None = None,
    fap_path: Path | None = None,
    fap_provenance_path: Path | None = None,
    app_main_path: Path | None = None,
    require_provenance: bool = False,
    allow_stale_commit: bool = False,
    partitions_csv_path: Path | None = None,
    repo_root: Path = ROOT,
) -> dict[str, dict[str, object]]:
    """Copy bootloader, partitions, and app into a Flipper ESP Flasher bundle."""
    build_dir = build_dir.resolve()
    out_dir = out_dir.resolve()
    repo_root = repo_root.resolve()

    has_sdkconfig = (build_dir / "sdkconfig").exists() or (
        build_dir / "config" / "sdkconfig.json"
    ).exists()
    if has_sdkconfig:
        tx_flags, detected_profile = rc1_pkg.validate_sdkconfig_consistency(
            build_dir, expected_profile=profile
        )
        resolved_profile = detected_profile
    else:
        tx_flags = rc1_pkg.parse_sdkconfig_flags(build_dir)
        resolved_profile = profile or _detect_profile(build_dir)

    app_src = _find_app_bin(build_dir, app_filename)
    mapping: list[tuple[str, Path, str]] = [
        (off, build_dir / rel, dst_name) for off, rel, dst_name in BUNDLE_NAMES
    ]
    mapping.append(("0x10000", app_src, "Firmware.bin"))

    # Pre-validate artifacts and build-time provenance before writing staged files.
    meta: dict[str, dict[str, object]] = {}
    staged_sources: list[tuple[Path, str]] = []
    for off, src, dst_name in mapping:
        if not src.exists():
            raise FileNotFoundError(f"missing build artifact: {src}")
        meta[dst_name] = {
            "offset": off,
            "size": src.stat().st_size,
            "sha256": fgflipper.sha256_file(src),
            "source": src.name,
        }
        staged_sources.append((src, dst_name))

    packaging_git_head = fgflipper.git_revision(repo_root)
    packaging_git_dirty = rc1_pkg.git_is_dirty(repo_root)

    build_prov = rc1_pkg.validate_build_provenance(
        build_dir,
        detected_profile=resolved_profile,
        files_meta=meta,
        packaging_git_head=packaging_git_head,
        require_provenance=require_provenance,
        allow_stale_commit=allow_stale_commit,
        partitions_csv_path=partitions_csv_path,
    )
    build_git_commit = (
        str(build_prov.get("build_git_commit") or "unrecorded")
        if build_prov is not None
        else "unrecorded"
    )

    fap_candidate = fap_path if fap_path is not None else DEFAULT_FAP_PATH
    fap_prov: dict[str, object] | None = None
    if fap_candidate.exists() and fap_provenance_path is not None:
        expected_fap_commit = (
            build_git_commit
            if rc1_pkg._is_valid_git_ref(build_git_commit)
            else packaging_git_head
        )
        fap_prov = rc1_pkg.validate_fap_provenance(
            fap_candidate.resolve(),
            fap_provenance_path.resolve(),
            expected_commit=expected_fap_commit,
            allow_stale_commit=allow_stale_commit,
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    for src, dst_name in staged_sources:
        shutil.copy2(src, out_dir / dst_name)

    esp_sdr_pin = _submodule_revision_or_uninitialized(repo_root / "vendor" / "esp-sdr")
    resolved_version = _detect_firmware_version(
        build_dir,
        firmware_version
        or (str(build_prov.get("firmware_version")) if build_prov and build_prov.get("firmware_version") else None),
        app_main_path=app_main_path,
    )
    flipper_fap_meta: dict[str, object] | None = None
    if fap_candidate.exists():
        flipper_fap_meta = {
            "path": str(fap_candidate.name),
            "size": fap_candidate.stat().st_size,
            "sha256": fgflipper.sha256_file(fap_candidate),
        }
        if fap_prov is not None:
            flipper_fap_meta["fap_profile"] = fap_prov.get("fap_profile")
            flipper_fap_meta["sdk"] = fap_prov.get("sdk")
            flipper_fap_meta["build_git_commit"] = fap_prov.get("build_git_commit")

    default_title, default_notes = _default_title_and_notes(resolved_profile)
    effective_title = title if title is not None else default_title
    effective_notes = notes if notes is not None else default_notes

    manifest = {
        "schema_version": rc1_pkg.PROFILE_MANIFEST_SCHEMA_VERSION,
        "firmware_version": resolved_version,
        "profile": resolved_profile,
        "git_head": packaging_git_head,
        "provenance": {
            "build_provenance_present": build_prov is not None,
            "build_git_commit": build_git_commit,
            "build_git_dirty": build_prov.get("build_git_dirty") if build_prov is not None else None,
            "built_at_utc": build_prov.get("built_at_utc") if build_prov is not None else None,
            "packaging_git_head": packaging_git_head,
            "packaging_git_dirty": packaging_git_dirty,
            "build_matches_packaging_head": (
                rc1_pkg._is_valid_git_ref(build_git_commit)
                and rc1_pkg._is_valid_git_ref(packaging_git_head)
                and build_git_commit == packaging_git_head
            ),
        },
        "esp_sdr_pin": esp_sdr_pin,
        "boot_policy": rc1_pkg.build_boot_policy(resolved_profile, tx_flags),
        "power_policy": rc1_pkg.build_power_policy_metadata(resolved_profile),
        "supported_features": rc1_pkg.build_supported_features(resolved_profile, tx_flags),
        "notices_and_sbom": rc1_pkg.build_notices_and_sbom_metadata(repo_root=repo_root),
        "files": meta,
        "flipper_fap": flipper_fap_meta,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )

    flags = _read_flash_flags(build_dir)
    lines = [
        effective_title,
        f"Profile: {resolved_profile}",
        f"Firmware version: {resolved_version}",
        f"Build git commit: {build_git_commit}",
        f"Packaging git HEAD: {packaging_git_head}",
        f"esp-sdr checkout: {esp_sdr_pin}",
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
    if effective_notes:
        lines.append("")
        lines.extend(effective_notes)

    (out_dir / "README.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return meta


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--unified-build-dir", type=Path, default=DEFAULT_UNIFIED_BUILD_DIR)
    ap.add_argument("--espsdr-build-dir", type=Path, default=ROOT / "vendor" / "esp-sdr" / "build-s3")
    ap.add_argument("--out-root", type=Path, default=ROOT / "release" / "esp_flasher")
    ap.add_argument("--profile", default=None, help="Expected profile (fails if build dir mismatches)")
    ap.add_argument("--require-build-provenance", action="store_true")
    ap.add_argument("--allow-stale-commit", action="store_true")
    ap.add_argument("--skip-unified", action="store_true")
    ap.add_argument("--skip-espsdr", action="store_true", help="Skip standalone ESP-SDR bundle (default unless --include-espsdr)")
    ap.add_argument("--include-espsdr", action="store_true", help="Opt in to staging optional standalone ESP-SDR restore bundle")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.skip_unified:
        meta = stage_s3_bundle(
            build_dir=args.unified_build_dir,
            out_dir=args.out_root / "flippergotchi_s3_unified",
            title=None,
            app_filename="unified_r2.bin",
            notes=None,
            profile=args.profile,
            require_provenance=args.require_build_provenance,
            allow_stale_commit=args.allow_stale_commit,
        )
        print(f"Staged {args.out_root / 'flippergotchi_s3_unified'}: Firmware.bin={meta['Firmware.bin']['sha256']}")

    if args.include_espsdr and not args.skip_espsdr:
        meta = stage_s3_bundle(
            build_dir=args.espsdr_build_dir,
            out_dir=args.out_root / "flippergotchi_s3_espsdr",
            title="Standalone ESP-SDR ESP32-S3 Restore Bundle (RECEIVE-ONLY)",
            app_filename="esp_sdr.bin",
            notes=[
                "Standalone ESP-SDR reference/restore image (optional developer reference; not a public alpha bundle).",
            ],
            allow_stale_commit=args.allow_stale_commit,
        )
        print(f"Staged {args.out_root / 'flippergotchi_s3_espsdr'}: Firmware.bin={meta['Firmware.bin']['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
