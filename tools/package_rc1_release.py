#!/usr/bin/env python3
"""Cross-platform release packager for Unified ESP32-S3 Radio OS (RC1+).

Stdlib-only (Windows/Linux), SPDX-License-Identifier: LicenseRef-MITNC-1.0.
Never flashes hardware and never includes a standalone ``esp_sdr`` bundle.

Auto-reads:
  - ``FW_VERSION`` from ``firmware/esp32_firmware/unified/main/app_main.c``
  - profile (``public_unified`` / ``rx_only`` / ``private_lab``) and TX flags
    from ``<build_dir>/sdkconfig`` (falling back to ``config/sdkconfig.json``)
  - linker margins (``_iram_end``, ``_data_end``, ``_bss_end``) from
    ``<build_dir>/unified_r2.map``
  - git commit SHA
  - SHA-256 and byte sizes of ``bootloader.bin``, ``partitions.bin``,
    ``Firmware.bin`` (+ optional ``--fap``)

Outputs ``bootloader.bin``, ``partitions.bin``, ``Firmware.bin`` (plus FAP if
given), ``manifest.json``, and ``SHA256SUMS.txt`` under ``--out-dir``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_APP_MAIN = ROOT / "firmware" / "esp32_firmware" / "unified" / "main" / "app_main.c"

# ESP32-S3 fixed SRAM dump-bank limits (matches components/sdr_rx/radio_guard.ld).
IRAM_LIMIT = 0x403A0000
DATA_LIMIT = 0x3FCB0000
BSS_LIMIT = 0x3FCB0000

BUNDLE_ARTIFACTS = (
    ("0x0", "bootloader/bootloader.bin", "bootloader.bin"),
    ("0x8000", "partition_table/partition-table.bin", "partitions.bin"),
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def git_revision(repo_dir: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def detect_fw_version(app_main_path: Path | None = None, fallback: str = "unified-rc1-0") -> str:
    """Read ``FW_VERSION`` macro or ``UINFO fw=...`` banner from ``app_main.c``."""
    target = app_main_path if app_main_path is not None else DEFAULT_APP_MAIN
    if not target.exists():
        return fallback
    text = target.read_text(encoding="utf-8", errors="replace")
    m_macro = re.search(r'#define\s+FW_VERSION\s+"([^"]+)"', text)
    if m_macro:
        return m_macro.group(1).strip()
    m_uinfo = re.search(r'UINFO\s+fw=([^\s"\\]+)', text)
    if m_uinfo:
        val = m_uinfo.group(1).strip()
        if not val.startswith("%"):
            return val
    return fallback


def parse_sdkconfig_flags(build_dir: Path) -> dict[str, bool]:
    """Read key ``FG_*`` booleans from ``sdkconfig`` or ``config/sdkconfig.json``."""
    flags: dict[str, bool] = {
        "FG_ENABLE_BLE_RX": False,
        "FG_LAB_TX_ENABLE": False,
        "FG_LAB_SDR_TX_ENABLE": False,
        "FG_LAB_TX_AUTO_ARM": False,
    }
    sdkconfig = build_dir / "sdkconfig"
    if sdkconfig.exists():
        for raw in sdkconfig.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            for key in flags:
                prefix = f"CONFIG_{key}="
                if line.startswith(prefix):
                    flags[key] = line[len(prefix) :].strip().lower() in ("y", "1", "true")
        return flags

    cfg_json = build_dir / "config" / "sdkconfig.json"
    if cfg_json.exists():
        try:
            data = json.loads(cfg_json.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for key in flags:
                    if key in data:
                        flags[key] = bool(data[key])
        except (OSError, json.JSONDecodeError):
            pass
    return flags


def classify_profile(flags: dict[str, bool], build_dir: Path | None = None) -> str:
    """Classify unified profile strictly from ``sdkconfig`` flags."""
    lab_tx = bool(flags.get("FG_LAB_TX_ENABLE"))
    sdr_tx = bool(flags.get("FG_LAB_SDR_TX_ENABLE"))
    auto_arm = bool(flags.get("FG_LAB_TX_AUTO_ARM"))
    if lab_tx and (sdr_tx or auto_arm):
        return "private_lab"
    if lab_tx and not sdr_tx:
        return "public_unified"
    if not lab_tx and not sdr_tx:
        if build_dir is not None:
            name = build_dir.name.lower()
            if "espsdr" in name or "build-s3" in name:
                return "standalone_espsdr"
        return "rx_only"
    return "unknown"


def parse_linker_margins(map_path: Path) -> dict[str, Any]:
    """Parse ``_iram_end``, ``_data_end``, and ``_bss_end`` margins from linker map."""
    if not map_path.exists():
        return {"map_present": False}
    text = map_path.read_text(encoding="utf-8", errors="ignore")
    limits = {
        "iram_end": IRAM_LIMIT,
        "data_end": DATA_LIMIT,
        "bss_end": BSS_LIMIT,
    }
    found: dict[str, int] = {}
    for name in limits:
        m = re.search(rf"\b(0x[0-9a-fA-F]+)\s+_{name}\s*=", text)
        if m:
            found[name] = int(m.group(1), 16)
    result: dict[str, Any] = {"map_present": bool(found)}
    for name, limit in limits.items():
        if name in found:
            addr = found[name]
            result[f"_{name}"] = f"0x{addr:08x}"
            result[f"{name}_limit"] = f"0x{limit:08x}"
            result[f"{name}_margin_bytes"] = limit - addr
    return result


def find_app_bin(build_dir: Path, preferred: str = "unified_r2.bin") -> Path:
    cand = build_dir / preferred
    if cand.exists():
        return cand
    flash_args = build_dir / "flash_args"
    if flash_args.exists():
        for line in flash_args.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.strip().split()
            if len(parts) == 2 and parts[0].lower() == "0x10000":
                path = build_dir / parts[1]
                if path.exists():
                    return path
    raise FileNotFoundError(f"app binary not found in {build_dir} (preferred={preferred})")


def package_rc1_release(
    build_dir: Path,
    out_dir: Path,
    *,
    app_filename: str = "unified_r2.bin",
    fap_path: Path | None = None,
    app_main_path: Path | None = None,
    map_filename: str = "unified_r2.map",
) -> dict[str, Any]:
    """Stage a single-profile RC1+ release bundle with ``manifest.json`` and ``SHA256SUMS.txt``."""
    build_dir = build_dir.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    app_src = find_app_bin(build_dir, app_filename)
    mapping: list[tuple[str, Path, str]] = [
        (off, build_dir / rel, dst_name) for off, rel, dst_name in BUNDLE_ARTIFACTS
    ]
    mapping.append(("0x10000", app_src, "Firmware.bin"))

    files_meta: dict[str, dict[str, Any]] = {}
    checksum_lines: list[str] = []
    for off, src, dst_name in mapping:
        if not src.exists():
            raise FileNotFoundError(f"missing build artifact: {src}")
        dst = out_dir / dst_name
        shutil.copy2(src, dst)
        digest = sha256_file(dst)
        files_meta[dst_name] = {
            "offset": off,
            "size": dst.stat().st_size,
            "sha256": digest,
            "source": src.name,
        }
        checksum_lines.append(f"{digest}  {dst_name}")

    flipper_fap_meta: dict[str, Any] | None = None
    if fap_path is not None:
        fap_src = fap_path.resolve()
        if not fap_src.exists():
            raise FileNotFoundError(f"missing FAP artifact: {fap_src}")
        fap_dst = out_dir / fap_src.name
        shutil.copy2(fap_src, fap_dst)
        fap_digest = sha256_file(fap_dst)
        flipper_fap_meta = {
            "path": fap_dst.name,
            "size": fap_dst.stat().st_size,
            "sha256": fap_digest,
        }
        checksum_lines.append(f"{fap_digest}  {fap_dst.name}")

    fw_version = detect_fw_version(app_main_path)
    tx_flags = parse_sdkconfig_flags(build_dir)
    profile = classify_profile(tx_flags, build_dir=build_dir)
    linker_margins = parse_linker_margins(build_dir / map_filename)
    git_head = git_revision(ROOT)

    manifest: dict[str, Any] = {
        "firmware_version": fw_version,
        "profile": profile,
        "git_head": git_head,
        "tx_flags": {
            "ble_rx": tx_flags["FG_ENABLE_BLE_RX"],
            "lab_tx": tx_flags["FG_LAB_TX_ENABLE"],
            "sdr_tx": tx_flags["FG_LAB_SDR_TX_ENABLE"],
            "auto_arm": tx_flags["FG_LAB_TX_AUTO_ARM"],
        },
        "linker_margins": linker_margins,
        "files": files_meta,
        "flipper_fap": flipper_fap_meta,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "SHA256SUMS.txt").write_text(
        "\n".join(checksum_lines) + "\n", encoding="utf-8"
    )
    return manifest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--build-dir", type=Path, required=True, help="ESP-IDF build directory")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output release staging directory")
    ap.add_argument("--app-filename", default="unified_r2.bin", help="App binary name inside build dir")
    ap.add_argument("--map-filename", default="unified_r2.map", help="Linker map filename inside build dir")
    ap.add_argument("--fap", type=Path, default=None, help="Optional flippergotchi.fap to include")
    ap.add_argument("--app-main", type=Path, default=None, help="Override path to app_main.c")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    manifest = package_rc1_release(
        build_dir=args.build_dir,
        out_dir=args.out_dir,
        app_filename=args.app_filename,
        fap_path=args.fap,
        app_main_path=args.app_main,
        map_filename=args.map_filename,
    )
    print(
        f"Packaged {manifest['firmware_version']} ({manifest['profile']}) -> {args.out_dir}: "
        f"Firmware.bin={manifest['files']['Firmware.bin']['sha256']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
