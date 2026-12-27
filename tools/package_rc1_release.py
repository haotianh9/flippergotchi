#!/usr/bin/env python3
"""Cross-platform release packager and provenance validator for Unified ESP32-S3 Radio OS (RC1+).

Stdlib-only (Windows/Linux), SPDX-License-Identifier: LicenseRef-MITNC-1.0.
Never flashes hardware and never includes a standalone ``esp_sdr`` bundle.

Capabilities:
  1. Pre-build required-input check (``--check-inputs``): fails fast if
     ``partitions.csv`` or required ``sdkconfig.defaults.*`` overlays are
     missing or untracked in Git (and optionally verifies all 9 ``vendor/``
     submodules remain uninitialized).
  2. Build-time provenance recording (``--write-build-provenance`` for S3,
     ``--write-fap-provenance`` for Flipper FAP): writes immutable commit,
     SDK/toolchain, config/partition hash, and artifact SHA-256 provenance at
     build time so packaging can separate build-time provenance from
     packaging-time ``HEAD`` and reject stale or mixed-profile inputs.
  3. Single-profile release staging (default mode): copies ``bootloader.bin``
     (0x0), ``partitions.bin`` (0x8000), ``Firmware.bin`` (0x10000), optional
     ``--fap``, and emits ``manifest.json`` + ``SHA256SUMS.txt``.
  4. Single combined candidate manifest (``--combine-manifest``): links exact
     S3 profile(s) and exact FAP build(s) from the same verified source commit
     into one ``candidate_manifest.json`` + combined ``SHA256SUMS.txt`` with
     board/config/partitions hashes, boot policies, supported feature status,
     approved power-policy identity, checksums, and notices/SBOM references.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_UNIFIED_DIR = ROOT / "firmware" / "esp32_firmware" / "unified"
DEFAULT_APP_MAIN = DEFAULT_UNIFIED_DIR / "main" / "app_main.c"
DEFAULT_PARTITIONS_CSV = DEFAULT_UNIFIED_DIR / "partitions.csv"
DEFAULT_POWER_POLICY_HEADER = (
    DEFAULT_UNIFIED_DIR / "components" / "safety" / "include" / "fg_tx_power.h"
)
DEFAULT_LICENSE_PATH = ROOT / "LICENSE"
DEFAULT_NOTICES_PATH = ROOT / "THIRD_PARTY_NOTICES.md"
DEFAULT_SBOM_PATH = ROOT / "docs" / "sbom_rc1.spdx.json"

PROVENANCE_SCHEMA_VERSION = "fg-build-provenance-v1"
PROFILE_MANIFEST_SCHEMA_VERSION = "fg-rc-profile-manifest-v1"
CANDIDATE_MANIFEST_SCHEMA_VERSION = "fg-rc-candidate-manifest-v1"

# Pinned RC2 build toolchains (kept in sync with .github/workflows/build.yml).
PINNED_ESP_IDF_VERSION = "v6.1.1"
PINNED_ESP_IDF_COMMIT = "051e4c4eb20346e043cdd47bc388fde75ff8af63"
PINNED_ESP_IDF_IMAGE = (
    "espressif/idf:v6.1.1@sha256:"
    "2b4f966c37eaedc19542b0637a5f850b2eff9478d8e858192aa0073d92c2dc91"
)
PINNED_UFBT_VERSION = "0.2.6"
PINNED_FLIPPER_HW_TARGET = "f7"
PINNED_FLIPPER_SDK_VERSION = "1.4.3"
PINNED_FLIPPER_API_VERSION = "87.1"
PINNED_FLIPPER_SDK_URL = (
    "https://update.flipperzero.one/builds/firmware/1.4.3/"
    "flipper-z-f7-sdk-1.4.3.zip"
)
PINNED_FLIPPER_SDK_SHA256 = (
    "2e89e70c6b5770440cbf02f2ca01a2f8804e05ddb77f66afdd23ed2584740c7f"
)

# ESP32-S3 fixed SRAM dump-bank limits (matches components/sdr_rx/radio_guard.ld).
IRAM_LIMIT = 0x403A0000
DATA_LIMIT = 0x3FCB0000
BSS_LIMIT = 0x3FCB0000

BUNDLE_ARTIFACTS = (
    ("0x0", "bootloader/bootloader.bin", "bootloader.bin"),
    ("0x8000", "partition_table/partition-table.bin", "partitions.bin"),
)

PROFILE_DEFAULTS: dict[str, tuple[str, ...]] = {
    "public_unified": ("sdkconfig.defaults", "sdkconfig.defaults.public"),
    "rx_only": ("sdkconfig.defaults", "sdkconfig.defaults.rx_only"),
    "private_lab": ("sdkconfig.defaults", "sdkconfig.defaults.ble.lab"),
}

FG_FLAG_KEYS = (
    "FG_ENABLE_BLE_RX",
    "FG_LAB_TX_ENABLE",
    "FG_LAB_SDR_TX_ENABLE",
    "FG_LAB_TX_AUTO_ARM",
)

UNRECORDED_GIT_REFS = {"", "unknown", "unavailable", "unrecorded"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_canonical_text_file(path: Path) -> str:
    """Hash text config inputs with LF normalization so Windows and Linux match."""
    raw = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return sha256_bytes(raw)


def _is_valid_git_ref(value: str | None) -> bool:
    return bool(value and value.strip().lower() not in UNRECORDED_GIT_REFS)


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


def git_is_dirty(repo_dir: Path) -> bool | None:
    """Return True if working tree has tracked/staged modifications, None if not a git repo."""
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo_dir), "status", "--porcelain", "--untracked-files=no"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return bool(out.strip())
    except (OSError, subprocess.CalledProcessError):
        return None


def is_git_worktree(repo_dir: Path) -> bool:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo_dir), "rev-parse", "--is-inside-work-tree"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip().lower() == "true"
    except (OSError, subprocess.CalledProcessError):
        return False


def detect_vendor_submodules_status(repo_dir: Path = ROOT) -> dict[str, Any]:
    """Inspect ``.gitmodules`` vendor entries without initializing or touching them."""
    gitmodules = repo_dir / ".gitmodules"
    paths: list[str] = []
    if gitmodules.exists():
        for raw in gitmodules.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"^\s*path\s*=\s*(.+?)\s*$", raw)
            if m:
                rel = m.group(1).strip().replace("\\", "/")
                if rel.startswith("vendor/"):
                    paths.append(rel)

    initialized: list[str] = []
    uninitialized: list[str] = []
    for rel in paths:
        sub = repo_dir / rel
        is_init = False
        if (sub / ".git").exists():
            is_init = True
        elif sub.exists() and sub.is_dir():
            try:
                is_init = any(sub.iterdir())
            except OSError:
                is_init = False
        if is_init:
            initialized.append(rel)
        else:
            uninitialized.append(rel)

    return {
        "expected_count": len(paths),
        "initialized": initialized,
        "uninitialized": uninitialized,
        "all_uninitialized": len(initialized) == 0,
    }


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


def _parse_sdkconfig_file(path: Path) -> dict[str, bool]:
    flags: dict[str, bool] = {key: False for key in FG_FLAG_KEYS}
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        for key in FG_FLAG_KEYS:
            prefix = f"CONFIG_{key}="
            if line.startswith(prefix):
                flags[key] = line[len(prefix) :].strip().lower() in ("y", "1", "true")
    return flags


def _parse_sdkconfig_json(path: Path) -> dict[str, bool]:
    flags: dict[str, bool] = {key: False for key in FG_FLAG_KEYS}
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        for key in FG_FLAG_KEYS:
            if key in data:
                flags[key] = bool(data[key])
    return flags


def parse_sdkconfig_flags(build_dir: Path) -> dict[str, bool]:
    """Read key ``FG_*`` booleans from ``sdkconfig`` or ``config/sdkconfig.json``."""
    sdkconfig = build_dir / "sdkconfig"
    if sdkconfig.exists():
        return _parse_sdkconfig_file(sdkconfig)

    cfg_json = build_dir / "config" / "sdkconfig.json"
    if cfg_json.exists():
        try:
            return _parse_sdkconfig_json(cfg_json)
        except (OSError, json.JSONDecodeError):
            pass
    return {key: False for key in FG_FLAG_KEYS}


def _profile_hint_from_dir_name(build_dir: Path) -> str | None:
    name = build_dir.name.lower()
    if "espsdr" in name or "build-s3" in name:
        return "standalone_espsdr"
    if "rx_only" in name or "rxonly" in name or re.search(r"(?:^|[_-])rx(?:$|[_-])", name):
        return "rx_only"
    if "public_unified" in name or re.search(r"(?:^|[_-])public(?:$|[_-])", name):
        return "public_unified"
    if "private_lab" in name or re.search(r"(?:^|[_-])lab(?:$|[_-])", name):
        return "private_lab"
    return None


def classify_profile(flags: dict[str, bool], build_dir: Path | None = None) -> str:
    """Classify unified profile strictly from ``sdkconfig`` flags."""
    lab_tx = bool(flags.get("FG_LAB_TX_ENABLE"))
    sdr_tx = bool(flags.get("FG_LAB_SDR_TX_ENABLE"))
    auto_arm = bool(flags.get("FG_LAB_TX_AUTO_ARM"))
    if lab_tx and (sdr_tx or auto_arm):
        return "private_lab"
    if lab_tx and not sdr_tx:
        return "public_unified"
    if not lab_tx and not sdr_tx and not auto_arm:
        if build_dir is not None:
            name = build_dir.name.lower()
            if "espsdr" in name or "build-s3" in name:
                return "standalone_espsdr"
        return "rx_only"
    return "unknown"


def validate_sdkconfig_consistency(
    build_dir: Path,
    *,
    expected_profile: str | None = None,
) -> tuple[dict[str, bool], str]:
    """Validate sdkconfig flags, reject mixed-profile artifacts, and return ``(flags, profile)``."""
    sdkconfig = build_dir / "sdkconfig"
    cfg_json = build_dir / "config" / "sdkconfig.json"

    flags_cfg = _parse_sdkconfig_file(sdkconfig) if sdkconfig.exists() else None
    flags_json: dict[str, bool] | None = None
    if cfg_json.exists():
        try:
            flags_json = _parse_sdkconfig_json(cfg_json)
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"invalid sdkconfig.json in {build_dir}: {exc}") from exc

    if flags_cfg is not None and flags_json is not None and flags_cfg != flags_json:
        raise ValueError(
            f"mixed-profile build dir {build_dir}: sdkconfig flags {flags_cfg} "
            f"disagree with config/sdkconfig.json flags {flags_json}"
        )

    flags = flags_cfg if flags_cfg is not None else (flags_json or {key: False for key in FG_FLAG_KEYS})

    if not flags["FG_LAB_TX_ENABLE"] and (
        flags["FG_LAB_SDR_TX_ENABLE"] or flags["FG_LAB_TX_AUTO_ARM"]
    ):
        raise ValueError(
            f"mixed/invalid TX config flags in {build_dir}: "
            f"FG_LAB_TX_ENABLE=False with sdr_tx={flags['FG_LAB_SDR_TX_ENABLE']} "
            f"auto_arm={flags['FG_LAB_TX_AUTO_ARM']}"
        )

    profile = classify_profile(flags, build_dir=build_dir)
    if profile == "unknown":
        raise ValueError(f"unclassified/mixed profile in {build_dir}: flags={flags}")

    if flags_cfg is not None or flags_json is not None:
        hint = _profile_hint_from_dir_name(build_dir)
        if hint is not None and hint != profile:
            raise ValueError(
                f"mixed-profile build dir {build_dir}: directory name implies '{hint}' "
                f"but sdkconfig classifies as '{profile}'"
            )

    if expected_profile is not None and profile != expected_profile:
        raise ValueError(
            f"profile mismatch in {build_dir}: expected '{expected_profile}', "
            f"detected '{profile}'"
        )

    return flags, profile


def parse_flash_settings(build_dir: Path) -> dict[str, str]:
    """Read target chip and flash mode/freq/size from ``flash_args`` or ``sdkconfig``."""
    settings = {
        "target_chip": "esp32s3",
        "flash_mode": "dio",
        "flash_freq": "80m",
        "flash_size": "4MB",
    }
    flash_args = build_dir / "flash_args"
    if flash_args.exists():
        tokens = flash_args.read_text(encoding="utf-8", errors="replace").split()
        for idx, tok in enumerate(tokens[:-1]):
            nxt = tokens[idx + 1]
            if tok == "--flash-mode":
                settings["flash_mode"] = nxt
            elif tok == "--flash-freq":
                settings["flash_freq"] = nxt
            elif tok == "--flash-size":
                settings["flash_size"] = nxt
        return settings

    sdkconfig = build_dir / "sdkconfig"
    if sdkconfig.exists():
        text = sdkconfig.read_text(encoding="utf-8", errors="replace")
        m_target = re.search(r'^CONFIG_IDF_TARGET="([^"]+)"', text, re.MULTILINE)
        if m_target:
            settings["target_chip"] = m_target.group(1)
        m_mode = re.search(r'^CONFIG_ESPTOOLPY_FLASHMODE="([^"]+)"', text, re.MULTILINE)
        if m_mode:
            settings["flash_mode"] = m_mode.group(1)
        m_freq = re.search(r'^CONFIG_ESPTOOLPY_FLASHFREQ="([^"]+)"', text, re.MULTILINE)
        if m_freq:
            settings["flash_freq"] = m_freq.group(1)
        m_size = re.search(r'^CONFIG_ESPTOOLPY_FLASHSIZE="([^"]+)"', text, re.MULTILINE)
        if m_size:
            settings["flash_size"] = m_size.group(1)
    return settings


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


def parse_power_policy_header(header_path: Path | None = None) -> dict[str, Any]:
    """Extract compiled Wi-Fi/BLE power bounds and header SHA-256 from ``fg_tx_power.h``."""
    target = header_path if header_path is not None else DEFAULT_POWER_POLICY_HEADER
    values: dict[str, int] = {
        "FG_TX_PWR_WIFI_MIN_QDBM": 8,
        "FG_TX_PWR_WIFI_DEFAULT_QDBM": 8,
        "FG_TX_PWR_WIFI_CAP_QDBM": 34,
        "FG_TX_PWR_BLE_MIN_DBM": -12,
        "FG_TX_PWR_BLE_DEFAULT_DBM": -9,
        "FG_TX_PWR_BLE_CAP_DBM": 0,
    }
    header_sha: str | None = None
    if target.exists():
        text = target.read_text(encoding="utf-8", errors="replace")
        header_sha = sha256_canonical_text_file(target)
        for macro in list(values):
            m = re.search(rf"#define\s+{macro}\s+\(?\s*(-?\d+)\s*\)?", text)
            if m:
                values[macro] = int(m.group(1))
    return {
        "values": values,
        "header_path": "firmware/esp32_firmware/unified/components/safety/include/fg_tx_power.h",
        "header_sha256": header_sha,
    }


def build_boot_policy(profile: str, tx_flags: dict[str, bool]) -> dict[str, Any]:
    """Return explicit boot & authorization policy for a unified S3 profile."""
    if profile == "public_unified":
        return {
            "boot_state": "disarmed",
            "tx_compiled": True,
            "standard_lab_tx_compiled": True,
            "sdr_tx_compiled": False,
            "auto_arm_compiled": False,
            "auto_tx_on_boot": False,
            "public_release_eligible": True,
        }
    if profile == "rx_only":
        return {
            "boot_state": "compile_time_rx_only",
            "tx_compiled": False,
            "standard_lab_tx_compiled": False,
            "sdr_tx_compiled": False,
            "auto_arm_compiled": False,
            "auto_tx_on_boot": False,
            "public_release_eligible": True,
        }
    if profile == "private_lab":
        return {
            "boot_state": "auto_armed_bench_only",
            "tx_compiled": bool(tx_flags.get("FG_LAB_TX_ENABLE", True)),
            "standard_lab_tx_compiled": bool(tx_flags.get("FG_LAB_TX_ENABLE", True)),
            "sdr_tx_compiled": bool(tx_flags.get("FG_LAB_SDR_TX_ENABLE", True)),
            "auto_arm_compiled": bool(tx_flags.get("FG_LAB_TX_AUTO_ARM", True)),
            "auto_tx_on_boot": bool(tx_flags.get("FG_LAB_TX_AUTO_ARM", True)),
            "public_release_eligible": False,
        }
    return {
        "boot_state": "non_release_reference",
        "tx_compiled": bool(tx_flags.get("FG_LAB_TX_ENABLE", False)),
        "standard_lab_tx_compiled": False,
        "sdr_tx_compiled": False,
        "auto_arm_compiled": False,
        "auto_tx_on_boot": False,
        "public_release_eligible": False,
    }


def build_power_policy_metadata(
    profile: str,
    header_path: Path | None = None,
) -> dict[str, Any]:
    parsed = parse_power_policy_header(header_path)
    vals = parsed["values"]
    if profile == "rx_only":
        return {
            "policy_id": "fg-s3-rx-only-no-tx-v1",
            "tx_compiled": False,
            "sdr_tx_allowed": False,
            "sdr_calibrated": False,
            "fail_closed_on_cap_violation": True,
            "external_rf_calibration_status": "not_applicable_rx_only",
            "header_path": parsed["header_path"],
            "header_sha256": parsed["header_sha256"],
        }

    is_private = profile == "private_lab"
    return {
        "policy_id": "fg-s3-private-lab-bench-v1" if is_private else "fg-s3-low-power-std-lab-v1",
        "tx_compiled": True,
        "boot_armed": is_private,
        "wifi_qdbm": {
            "min": vals["FG_TX_PWR_WIFI_MIN_QDBM"],
            "default": vals["FG_TX_PWR_WIFI_DEFAULT_QDBM"],
            "cap": vals["FG_TX_PWR_WIFI_CAP_QDBM"],
            "default_nominal_dbm": vals["FG_TX_PWR_WIFI_DEFAULT_QDBM"] / 4.0,
            "cap_nominal_dbm": vals["FG_TX_PWR_WIFI_CAP_QDBM"] / 4.0,
        },
        "ble_dbm": {
            "min": vals["FG_TX_PWR_BLE_MIN_DBM"],
            "default": vals["FG_TX_PWR_BLE_DEFAULT_DBM"],
            "cap": vals["FG_TX_PWR_BLE_CAP_DBM"],
        },
        "sdr_tx_allowed": is_private,
        "sdr_calibrated": False,
        "fail_closed_on_cap_violation": True,
        "external_rf_calibration_status": (
            "uncalibrated_bench_only_not_for_public_release"
            if is_private
            else "uncalibrated_driver_readback_only_pending_instrument"
        ),
        "header_path": parsed["header_path"],
        "header_sha256": parsed["header_sha256"],
    }


def build_supported_features(profile: str, tx_flags: dict[str, bool]) -> dict[str, Any]:
    """Honest runtime feature status matching RC2 / first_public_release.md."""
    ble_rx = bool(tx_flags.get("FG_ENABLE_BLE_RX"))
    if profile == "public_unified":
        tx_status = "compiled_disarmed_by_default"
        opt_tx_status = "optional_lab_extension_disarmed_by_default"
        sdr_tx_status = "compiled_disabled_public"
    elif profile == "private_lab":
        tx_status = "compiled_auto_armed_bench_only"
        opt_tx_status = "compiled_auto_armed_bench_only"
        sdr_tx_status = "private_lab_bench_only"
    else:
        tx_status = "compiled_disabled"
        opt_tx_status = "compiled_disabled"
        sdr_tx_status = "compiled_disabled_public"

    return {
        "wifi_passive_rx": "core_supported",
        "ble_passive_rx": "core_supported" if ble_rx else "compiled_disabled",
        "sdr_rx_spectrum_iq": "core_supported_uncalibrated_amplitude",
        "wifi_standard_lab_tx": tx_status,
        "ble_adv_and_gatt_lab_tx": tx_status,
        "wifi_softap_lab_tx": opt_tx_status,
        "espnow_lab_tx": opt_tx_status,
        "sdr_dac_tx": sdr_tx_status,
        "legacy_intrusive_wifi_tx": "excluded_all_profiles",
        "cellular_lte_nr": "synthetic_selftest_only_no_ota_modem",
        "fgcap_lte_rx_flag": 0,
    }


def build_notices_and_sbom_metadata(
    *,
    repo_root: Path = ROOT,
    license_path: Path | None = None,
    notices_path: Path | None = None,
    sbom_path: Path | None = None,
) -> dict[str, Any]:
    lic = license_path if license_path is not None else (repo_root / "LICENSE")
    noti = notices_path if notices_path is not None else (repo_root / "THIRD_PARTY_NOTICES.md")
    sbom = sbom_path if sbom_path is not None else (repo_root / "docs" / "sbom_rc1.spdx.json")
    return {
        "license_file": "LICENSE",
        "license_spdx": "LicenseRef-MITNC-1.0",
        "license_sha256": sha256_canonical_text_file(lic) if lic.exists() else None,
        "third_party_notices": "THIRD_PARTY_NOTICES.md",
        "third_party_notices_sha256": sha256_canonical_text_file(noti) if noti.exists() else None,
        "sbom_path": "docs/sbom_rc1.spdx.json",
        "sbom_present": sbom.exists(),
        "sbom_sha256": sha256_canonical_text_file(sbom) if sbom.exists() else None,
        "vendor_submodules_bundled": False,
        "standalone_espsdr_bundled": False,
    }


def compute_config_fingerprint(
    *,
    profile: str,
    defaults_hashes: dict[str, str],
    partitions_csv_sha256: str | None,
    sdkconfig_sha256: str | None,
) -> str:
    payload = {
        "profile": profile,
        "sdkconfig_defaults_sha256": dict(sorted(defaults_hashes.items())),
        "partitions_csv_sha256": partitions_csv_sha256,
        "sdkconfig_sha256": sdkconfig_sha256,
    }
    return sha256_bytes(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))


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


def validate_unified_build_inputs(
    project_dir: Path = DEFAULT_UNIFIED_DIR,
    *,
    profile: str | None = None,
    defaults: list[str] | None = None,
    require_tracked: bool = True,
    require_uninitialized_vendor: bool = False,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Fail-fast pre-build check for partitions.csv and required sdkconfig overlays."""
    project_dir = project_dir.resolve()
    root = repo_root.resolve() if repo_root is not None else ROOT

    if defaults:
        overlay_names = [d.strip() for d in defaults if d.strip()]
    elif profile and profile != "all":
        if profile not in PROFILE_DEFAULTS:
            raise ValueError(f"unknown profile '{profile}' (expected one of {sorted(PROFILE_DEFAULTS)})")
        overlay_names = list(PROFILE_DEFAULTS[profile])
    else:
        seen: list[str] = []
        for items in PROFILE_DEFAULTS.values():
            for item in items:
                if item not in seen:
                    seen.append(item)
        overlay_names = seen

    base_defaults_path = project_dir / "sdkconfig.defaults"
    partitions_filename = "partitions.csv"
    if base_defaults_path.exists():
        m_part = re.search(
            r'^CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="([^"]+)"',
            base_defaults_path.read_text(encoding="utf-8", errors="replace"),
            re.MULTILINE,
        )
        if m_part:
            partitions_filename = m_part.group(1).strip()

    required_names = ["CMakeLists.txt", "no_tx.cmake", partitions_filename]
    for name in overlay_names:
        if name not in required_names:
            required_names.append(name)

    missing: list[str] = []
    empty: list[str] = []
    hashes: dict[str, str] = {}
    for name in required_names:
        p = project_dir / name
        if not p.is_file():
            missing.append(name)
        elif p.stat().st_size == 0:
            empty.append(name)
        else:
            hashes[name] = sha256_canonical_text_file(p)

    if missing:
        raise FileNotFoundError(
            f"pre-build required-input check FAILED in {project_dir}: "
            f"missing required file(s): {', '.join(missing)}"
        )
    if empty:
        raise ValueError(
            f"pre-build required-input check FAILED in {project_dir}: "
            f"empty required file(s): {', '.join(empty)}"
        )

    # Validate partition table structure minimally (must define nvs, phy_init, factory @ 0x10000).
    part_path = project_dir / partitions_filename
    part_rows: dict[str, tuple[str, str, str, str]] = {}
    for raw in part_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cols = [c.strip() for c in line.split(",")]
        if len(cols) < 5:
            raise ValueError(f"malformed partition table row in {part_path}: {raw!r}")
        part_rows[cols[0]] = (cols[1], cols[2], cols[3].lower(), cols[4].lower())

    for required_part in ("nvs", "phy_init", "factory"):
        if required_part not in part_rows:
            raise ValueError(
                f"partition table {part_path} missing required entry '{required_part}'"
            )
    if part_rows["factory"][2] != "0x10000":
        raise ValueError(
            f"partition table {part_path} factory offset must be 0x10000, got {part_rows['factory'][2]}"
        )

    untracked: list[str] = []
    git_checked = False
    if require_tracked and is_git_worktree(root):
        git_checked = True
        for name in required_names:
            p = project_dir / name
            try:
                rel = p.relative_to(root).as_posix()
            except ValueError:
                continue
            proc = subprocess.run(
                ["git", "-C", str(root), "ls-files", "--error-unmatch", "--", rel],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                untracked.append(rel)
        if untracked:
            raise ValueError(
                "pre-build required-input check FAILED: required build input(s) are NOT tracked "
                f"in Git (check .gitignore): {', '.join(untracked)}"
            )

    vendor_status = detect_vendor_submodules_status(root)
    if require_uninitialized_vendor and not vendor_status["all_uninitialized"]:
        raise ValueError(
            "clean-checkout check FAILED: vendor submodules must remain uninitialized, "
            f"found initialized: {', '.join(vendor_status['initialized'])}"
        )

    return {
        "ok": True,
        "project_dir": str(project_dir),
        "partitions_filename": partitions_filename,
        "partitions_csv_sha256": hashes[partitions_filename],
        "required_files": required_names,
        "file_hashes": hashes,
        "git_tracked_checked": git_checked,
        "vendor_submodules": vendor_status,
    }


def write_build_provenance(
    build_dir: Path,
    *,
    profile: str,
    defaults: list[str] | None = None,
    project_dir: Path = DEFAULT_UNIFIED_DIR,
    app_filename: str = "unified_r2.bin",
    app_main_path: Path | None = None,
    repo_root: Path = ROOT,
    idf_version: str = PINNED_ESP_IDF_VERSION,
    idf_commit: str = PINNED_ESP_IDF_COMMIT,
    idf_image: str | None = None,
    out_path: Path | None = None,
) -> dict[str, Any]:
    """Write build-time provenance metadata (``build_provenance.json``) immediately after build."""
    build_dir = build_dir.resolve()
    project_dir = project_dir.resolve()
    repo_root = repo_root.resolve()

    tx_flags, detected_profile = validate_sdkconfig_consistency(build_dir, expected_profile=profile)
    app_src = find_app_bin(build_dir, app_filename)

    artifacts: dict[str, dict[str, Any]] = {}
    for off, rel, dst_name in BUNDLE_ARTIFACTS:
        src = build_dir / rel
        if not src.exists():
            raise FileNotFoundError(f"missing build artifact: {src}")
        artifacts[dst_name] = {
            "offset": off,
            "size": src.stat().st_size,
            "sha256": sha256_file(src),
            "source": src.name,
        }
    artifacts["Firmware.bin"] = {
        "offset": "0x10000",
        "size": app_src.stat().st_size,
        "sha256": sha256_file(app_src),
        "source": app_src.name,
    }

    default_names = list(defaults) if defaults else list(PROFILE_DEFAULTS.get(detected_profile, ("sdkconfig.defaults",)))
    defaults_hashes: dict[str, str] = {}
    for name in default_names:
        cand = project_dir / name
        if cand.is_file():
            defaults_hashes[name] = sha256_canonical_text_file(cand)

    part_csv = project_dir / "partitions.csv"
    part_csv_sha = sha256_canonical_text_file(part_csv) if part_csv.is_file() else None
    sdkconfig_path = build_dir / "sdkconfig"
    sdkconfig_sha = sha256_canonical_text_file(sdkconfig_path) if sdkconfig_path.is_file() else None

    main_c = app_main_path if app_main_path is not None else (project_dir / "main" / "app_main.c")
    fw_version = detect_fw_version(main_c)
    flash_settings = parse_flash_settings(build_dir)
    vendor_status = detect_vendor_submodules_status(repo_root)

    provenance: dict[str, Any] = {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "artifact_kind": "esp32s3_unified",
        "built_at_utc": utc_now_iso(),
        "build_git_commit": git_revision(repo_root),
        "build_git_dirty": git_is_dirty(repo_root),
        "firmware_version": fw_version,
        "requested_profile": profile,
        "detected_profile": detected_profile,
        "target": flash_settings["target_chip"],
        "board_identity": flash_settings,
        "sdk": {
            "name": "esp-idf",
            "version": idf_version,
            "commit": idf_commit,
            "container_image": idf_image,
        },
        "inputs": {
            "sdkconfig_defaults": default_names,
            "sdkconfig_defaults_sha256": defaults_hashes,
            "sdkconfig_sha256": sdkconfig_sha,
            "partitions_csv": "firmware/esp32_firmware/unified/partitions.csv",
            "partitions_csv_sha256": part_csv_sha,
            "partitions_bin_sha256": artifacts["partitions.bin"]["sha256"],
            "config_fingerprint_sha256": compute_config_fingerprint(
                profile=detected_profile,
                defaults_hashes=defaults_hashes,
                partitions_csv_sha256=part_csv_sha,
                sdkconfig_sha256=sdkconfig_sha,
            ),
        },
        "artifacts": artifacts,
        "tx_flags": {
            "ble_rx": tx_flags["FG_ENABLE_BLE_RX"],
            "lab_tx": tx_flags["FG_LAB_TX_ENABLE"],
            "sdr_tx": tx_flags["FG_LAB_SDR_TX_ENABLE"],
            "auto_arm": tx_flags["FG_LAB_TX_AUTO_ARM"],
        },
        "vendor_submodules_uninitialized": vendor_status["all_uninitialized"],
    }

    target_out = out_path if out_path is not None else (build_dir / "build_provenance.json")
    target_out.parent.mkdir(parents=True, exist_ok=True)
    target_out.write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    return provenance


def write_fap_build_provenance(
    fap_path: Path,
    *,
    out_path: Path,
    fap_profile: str = "release",
    fap_version: str = "1.0",
    hw_target: str = PINNED_FLIPPER_HW_TARGET,
    sdk_version: str = PINNED_FLIPPER_SDK_VERSION,
    api_version: str = PINNED_FLIPPER_API_VERSION,
    ufbt_version: str = PINNED_UFBT_VERSION,
    sdk_url: str = PINNED_FLIPPER_SDK_URL,
    sdk_archive_sha256: str = PINNED_FLIPPER_SDK_SHA256,
    repo_root: Path = ROOT,
) -> dict[str, Any]:
    """Write build-time provenance metadata for a compiled Flipper Zero ``.fap``."""
    fap_path = fap_path.resolve()
    if not fap_path.is_file():
        raise FileNotFoundError(f"missing FAP artifact: {fap_path}")
    repo_root = repo_root.resolve()
    vendor_status = detect_vendor_submodules_status(repo_root)

    provenance: dict[str, Any] = {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "artifact_kind": "flipper_fap",
        "built_at_utc": utc_now_iso(),
        "build_git_commit": git_revision(repo_root),
        "build_git_dirty": git_is_dirty(repo_root),
        "fap_profile": fap_profile,
        "fap_version": fap_version,
        "sdk": {
            "name": "flipperzero-firmware-sdk",
            "hw_target": hw_target,
            "firmware_version": sdk_version,
            "api_version": api_version,
            "ufbt_version": ufbt_version,
            "sdk_url": sdk_url,
            "sdk_archive_sha256": sdk_archive_sha256,
        },
        "artifact": {
            "path": fap_path.name,
            "size": fap_path.stat().st_size,
            "sha256": sha256_file(fap_path),
        },
        "vendor_submodules_uninitialized": vendor_status["all_uninitialized"],
    }
    out_path = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    return provenance


def validate_build_provenance(
    build_dir: Path,
    *,
    detected_profile: str,
    files_meta: dict[str, dict[str, Any]],
    packaging_git_head: str,
    require_provenance: bool = False,
    allow_stale_commit: bool = False,
    partitions_csv_path: Path | None = None,
) -> dict[str, Any] | None:
    """Validate ``build_provenance.json`` against live build artifacts and packaging HEAD."""
    prov_path = build_dir / "build_provenance.json"
    if not prov_path.exists():
        if require_provenance:
            raise ValueError(
                f"missing required build-time provenance file: {prov_path} "
                "(build via tools/build_unified_s3.ps1 or --write-build-provenance)"
            )
        return None

    try:
        prov = json.loads(prov_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"corrupt build provenance {prov_path}: {exc}") from exc

    if prov.get("schema_version") != PROVENANCE_SCHEMA_VERSION or prov.get("artifact_kind") != "esp32s3_unified":
        raise ValueError(
            f"unexpected build provenance schema in {prov_path}: "
            f"schema={prov.get('schema_version')!r}, kind={prov.get('artifact_kind')!r}"
        )

    for key in ("requested_profile", "detected_profile"):
        rec_profile = prov.get(key)
        if rec_profile and rec_profile != detected_profile:
            raise ValueError(
                f"mixed-profile build detected in {build_dir}: provenance {key}='{rec_profile}' "
                f"disagrees with sdkconfig profile '{detected_profile}'"
            )

    recorded_artifacts = prov.get("artifacts") or {}
    for dst_name, live_info in files_meta.items():
        rec = recorded_artifacts.get(dst_name)
        if not isinstance(rec, dict) or rec.get("sha256") != live_info["sha256"]:
            raise ValueError(
                f"stale or modified build artifact '{dst_name}' in {build_dir}: "
                f"provenance sha256={rec.get('sha256') if isinstance(rec, dict) else None} "
                f"!= live sha256={live_info['sha256']}"
            )

    inputs = prov.get("inputs") or {}
    sdkconfig_path = build_dir / "sdkconfig"
    if inputs.get("sdkconfig_sha256") and sdkconfig_path.is_file():
        live_sdk_sha = sha256_canonical_text_file(sdkconfig_path)
        if live_sdk_sha != inputs["sdkconfig_sha256"]:
            raise ValueError(
                f"stale/mixed sdkconfig in {build_dir}: provenance sha256={inputs['sdkconfig_sha256']} "
                f"!= live sha256={live_sdk_sha}"
            )

    part_csv = partitions_csv_path if partitions_csv_path is not None else DEFAULT_PARTITIONS_CSV
    if not allow_stale_commit and inputs.get("partitions_csv_sha256") and part_csv.is_file():
        live_part_sha = sha256_canonical_text_file(part_csv)
        if live_part_sha != inputs["partitions_csv_sha256"]:
            raise ValueError(
                f"stale partition table in {build_dir}: built with partitions.csv sha256="
                f"{inputs['partitions_csv_sha256']} but current {part_csv} is {live_part_sha}"
            )

    build_commit = str(prov.get("build_git_commit") or "unrecorded")
    if (
        not allow_stale_commit
        and _is_valid_git_ref(build_commit)
        and _is_valid_git_ref(packaging_git_head)
        and build_commit != packaging_git_head
    ):
        raise ValueError(
            f"stale build provenance in {build_dir}: built at commit {build_commit} "
            f"but packaging HEAD is {packaging_git_head}"
        )

    return prov


def validate_fap_provenance(
    fap_path: Path,
    fap_provenance_path: Path,
    *,
    expected_commit: str | None = None,
    allow_stale_commit: bool = False,
) -> dict[str, Any]:
    """Validate a FAP build provenance JSON against the live ``.fap`` binary and commit."""
    try:
        prov = json.loads(fap_provenance_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"corrupt FAP provenance {fap_provenance_path}: {exc}") from exc

    if prov.get("schema_version") != PROVENANCE_SCHEMA_VERSION or prov.get("artifact_kind") != "flipper_fap":
        raise ValueError(f"unexpected FAP provenance schema in {fap_provenance_path}")

    live_sha = sha256_file(fap_path)
    rec_art = prov.get("artifact") or {}
    if rec_art.get("sha256") != live_sha:
        raise ValueError(
            f"stale or modified FAP binary {fap_path}: provenance sha256={rec_art.get('sha256')} "
            f"!= live sha256={live_sha}"
        )

    build_commit = str(prov.get("build_git_commit") or "unrecorded")
    if (
        not allow_stale_commit
        and expected_commit is not None
        and _is_valid_git_ref(expected_commit)
        and _is_valid_git_ref(build_commit)
        and build_commit != expected_commit
    ):
        raise ValueError(
            f"stale FAP provenance {fap_provenance_path}: FAP built at {build_commit} "
            f"but expected commit {expected_commit}"
        )
    return prov


def package_rc1_release(
    build_dir: Path,
    out_dir: Path,
    *,
    app_filename: str = "unified_r2.bin",
    fap_path: Path | None = None,
    fap_provenance_path: Path | None = None,
    app_main_path: Path | None = None,
    map_filename: str = "unified_r2.map",
    expected_profile: str | None = None,
    require_provenance: bool = False,
    allow_stale_commit: bool = False,
    partitions_csv_path: Path | None = None,
    power_policy_header: Path | None = None,
    repo_root: Path = ROOT,
    notices_path: Path | None = None,
    sbom_path: Path | None = None,
) -> dict[str, Any]:
    """Stage a single-profile RC1+ release bundle with ``manifest.json`` and ``SHA256SUMS.txt``."""
    build_dir = build_dir.resolve()
    out_dir = out_dir.resolve()
    repo_root = repo_root.resolve()

    tx_flags, profile = validate_sdkconfig_consistency(build_dir, expected_profile=expected_profile)
    app_src = find_app_bin(build_dir, app_filename)
    mapping: list[tuple[str, Path, str]] = [
        (off, build_dir / rel, dst_name) for off, rel, dst_name in BUNDLE_ARTIFACTS
    ]
    mapping.append(("0x10000", app_src, "Firmware.bin"))

    # Pre-hash and validate BEFORE writing output files so stale/mixed inputs fail cleanly.
    staged_sources: list[tuple[str, Path, str, str, int]] = []
    files_meta: dict[str, dict[str, Any]] = {}
    for off, src, dst_name in mapping:
        if not src.exists():
            raise FileNotFoundError(f"missing build artifact: {src}")
        digest = sha256_file(src)
        size = src.stat().st_size
        staged_sources.append((off, src, dst_name, digest, size))
        files_meta[dst_name] = {
            "offset": off,
            "size": size,
            "sha256": digest,
            "source": src.name,
        }

    packaging_git_head = git_revision(repo_root)
    packaging_git_dirty = git_is_dirty(repo_root)

    build_prov = validate_build_provenance(
        build_dir,
        detected_profile=profile,
        files_meta=files_meta,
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
    build_matches_head = (
        _is_valid_git_ref(build_git_commit)
        and _is_valid_git_ref(packaging_git_head)
        and build_git_commit == packaging_git_head
    )

    fap_prov: dict[str, Any] | None = None
    if fap_path is not None:
        fap_src = fap_path.resolve()
        if not fap_src.exists():
            raise FileNotFoundError(f"missing FAP artifact: {fap_src}")
        if fap_provenance_path is not None:
            expected_fap_commit = (
                build_git_commit if _is_valid_git_ref(build_git_commit) else packaging_git_head
            )
            fap_prov = validate_fap_provenance(
                fap_src,
                fap_provenance_path.resolve(),
                expected_commit=expected_fap_commit,
                allow_stale_commit=allow_stale_commit,
            )

    out_dir.mkdir(parents=True, exist_ok=True)
    checksum_lines: list[str] = []
    for _off, src, dst_name, digest, _size in staged_sources:
        shutil.copy2(src, out_dir / dst_name)
        checksum_lines.append(f"{digest}  {dst_name}")

    flipper_fap_meta: dict[str, Any] | None = None
    if fap_path is not None:
        fap_src = fap_path.resolve()
        fap_dst = out_dir / fap_src.name
        shutil.copy2(fap_src, fap_dst)
        fap_digest = sha256_file(fap_dst)
        flipper_fap_meta = {
            "path": fap_dst.name,
            "size": fap_dst.stat().st_size,
            "sha256": fap_digest,
        }
        if fap_prov is not None:
            flipper_fap_meta["fap_profile"] = fap_prov.get("fap_profile")
            flipper_fap_meta["fap_version"] = fap_prov.get("fap_version")
            flipper_fap_meta["sdk"] = fap_prov.get("sdk")
            flipper_fap_meta["build_git_commit"] = fap_prov.get("build_git_commit")
            flipper_fap_meta["built_at_utc"] = fap_prov.get("built_at_utc")
        checksum_lines.append(f"{fap_digest}  {fap_dst.name}")

    fw_version = (
        str(build_prov.get("firmware_version"))
        if build_prov is not None and build_prov.get("firmware_version")
        else detect_fw_version(app_main_path)
    )
    linker_margins = parse_linker_margins(build_dir / map_filename)
    flash_settings = (
        build_prov.get("board_identity")
        if build_prov is not None and isinstance(build_prov.get("board_identity"), dict)
        else parse_flash_settings(build_dir)
    )

    prov_inputs = (build_prov.get("inputs") or {}) if build_prov is not None else {}
    part_csv = partitions_csv_path if partitions_csv_path is not None else DEFAULT_PARTITIONS_CSV
    part_csv_sha = prov_inputs.get("partitions_csv_sha256") or (
        sha256_canonical_text_file(part_csv) if part_csv.is_file() else None
    )
    sdkconfig_path = build_dir / "sdkconfig"
    sdkconfig_sha = prov_inputs.get("sdkconfig_sha256") or (
        sha256_canonical_text_file(sdkconfig_path) if sdkconfig_path.is_file() else None
    )
    defaults_hashes = prov_inputs.get("sdkconfig_defaults_sha256") or {}
    config_fp = prov_inputs.get("config_fingerprint_sha256") or compute_config_fingerprint(
        profile=profile,
        defaults_hashes=defaults_hashes,
        partitions_csv_sha256=part_csv_sha,
        sdkconfig_sha256=sdkconfig_sha,
    )

    sdk_info = (
        build_prov.get("sdk")
        if build_prov is not None and isinstance(build_prov.get("sdk"), dict)
        else {
            "name": "esp-idf",
            "version": PINNED_ESP_IDF_VERSION,
            "commit": PINNED_ESP_IDF_COMMIT,
            "container_image": None,
        }
    )

    manifest: dict[str, Any] = {
        "schema_version": PROFILE_MANIFEST_SCHEMA_VERSION,
        "firmware_version": fw_version,
        "profile": profile,
        "git_head": packaging_git_head,
        "provenance": {
            "build_provenance_present": build_prov is not None,
            "build_git_commit": build_git_commit,
            "build_git_dirty": build_prov.get("build_git_dirty") if build_prov is not None else None,
            "built_at_utc": build_prov.get("built_at_utc") if build_prov is not None else None,
            "packaging_git_head": packaging_git_head,
            "packaging_git_dirty": packaging_git_dirty,
            "build_matches_packaging_head": build_matches_head,
        },
        "sdk": sdk_info,
        "board_config": {
            **flash_settings,
            "partitions_csv": "firmware/esp32_firmware/unified/partitions.csv",
            "partitions_csv_sha256": part_csv_sha,
            "partitions_bin_sha256": files_meta["partitions.bin"]["sha256"],
            "sdkconfig_defaults": prov_inputs.get(
                "sdkconfig_defaults", list(PROFILE_DEFAULTS.get(profile, ()))
            ),
            "sdkconfig_defaults_sha256": defaults_hashes,
            "sdkconfig_sha256": sdkconfig_sha,
            "config_fingerprint_sha256": config_fp,
        },
        "boot_policy": build_boot_policy(profile, tx_flags),
        "tx_flags": {
            "ble_rx": tx_flags["FG_ENABLE_BLE_RX"],
            "lab_tx": tx_flags["FG_LAB_TX_ENABLE"],
            "sdr_tx": tx_flags["FG_LAB_SDR_TX_ENABLE"],
            "auto_arm": tx_flags["FG_LAB_TX_AUTO_ARM"],
        },
        "supported_features": build_supported_features(profile, tx_flags),
        "power_policy": build_power_policy_metadata(profile, power_policy_header),
        "linker_margins": linker_margins,
        "files": files_meta,
        "flipper_fap": flipper_fap_meta,
        "notices_and_sbom": build_notices_and_sbom_metadata(
            repo_root=repo_root,
            notices_path=notices_path,
            sbom_path=sbom_path,
        ),
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "SHA256SUMS.txt").write_text(
        "\n".join(checksum_lines) + "\n", encoding="utf-8"
    )
    return manifest


def package_candidate_manifest(
    profile_manifest_paths: list[Path],
    out_dir: Path,
    *,
    fap_entries: list[tuple[Path, Path | None]] | None = None,
    allow_private_lab: bool = False,
    require_same_commit: bool = True,
    require_build_provenance: bool = False,
    repo_root: Path = ROOT,
    notices_path: Path | None = None,
    sbom_path: Path | None = None,
    power_policy_header: Path | None = None,
) -> dict[str, Any]:
    """Build one combined RC candidate manifest linking exact S3 profile(s) and FAP build(s)."""
    if not profile_manifest_paths:
        raise ValueError("at least one --profile-manifest is required")

    repo_root = repo_root.resolve()
    out_dir = out_dir.resolve()
    packaging_git_head = git_revision(repo_root)
    packaging_git_dirty = git_is_dirty(repo_root)

    loaded_profiles: dict[str, tuple[Path, dict[str, Any]]] = {}
    observed_commits: dict[str, str] = {}
    observed_fw_versions: set[str] = set()
    observed_part_bin_hashes: set[str] = set()
    observed_part_csv_hashes: set[str] = set()

    for mpath in profile_manifest_paths:
        mpath = mpath.resolve()
        if not mpath.is_file():
            raise FileNotFoundError(f"missing profile manifest: {mpath}")
        data = json.loads(mpath.read_text(encoding="utf-8"))
        profile = str(data.get("profile") or "")
        if not profile or profile in loaded_profiles:
            raise ValueError(f"duplicate or missing profile '{profile}' in {mpath}")
        if profile == "standalone_espsdr":
            raise ValueError("standalone_espsdr is prohibited in public RC candidate manifests")
        if profile == "private_lab" and not allow_private_lab:
            raise ValueError(
                "private_lab profile is prohibited in public RC candidate manifests "
                "(pass --allow-private-lab only for private bench manifests)"
            )

        prov = data.get("provenance") or {}
        b_commit = str(prov.get("build_git_commit") or "unrecorded")
        if require_build_provenance and (not prov.get("build_provenance_present") or not _is_valid_git_ref(b_commit)):
            raise ValueError(
                f"profile '{profile}' ({mpath}) lacks verified build-time provenance commit"
            )
        if _is_valid_git_ref(b_commit):
            observed_commits[f"s3:{profile}"] = b_commit

        fw_ver = str(data.get("firmware_version") or "")
        if fw_ver:
            observed_fw_versions.add(fw_ver)

        # Verify every staged binary next to manifest.json matches its recorded SHA-256.
        files_meta = data.get("files") or {}
        for fname in ("bootloader.bin", "partitions.bin", "Firmware.bin"):
            info = files_meta.get(fname)
            if not isinstance(info, dict):
                raise ValueError(f"profile '{profile}' manifest missing required file entry '{fname}'")
            fpath = mpath.parent / fname
            if not fpath.is_file():
                raise FileNotFoundError(f"missing staged artifact {fpath} referenced by {mpath}")
            live_sha = sha256_file(fpath)
            if live_sha != info.get("sha256"):
                raise ValueError(
                    f"stale or corrupted artifact {fpath}: manifest sha256={info.get('sha256')} "
                    f"!= live sha256={live_sha}"
                )

        observed_part_bin_hashes.add(str(files_meta["partitions.bin"]["sha256"]))
        bc = data.get("board_config") or {}
        if bc.get("partitions_csv_sha256"):
            observed_part_csv_hashes.add(str(bc["partitions_csv_sha256"]))

        loaded_profiles[profile] = (mpath, data)

    if len(observed_fw_versions) > 1:
        raise ValueError(f"mixed firmware versions across S3 profiles: {sorted(observed_fw_versions)}")
    if len(observed_part_bin_hashes) > 1:
        raise ValueError(
            f"partition-table.bin mismatch across S3 profiles: {sorted(observed_part_bin_hashes)}"
        )
    if len(observed_part_csv_hashes) > 1:
        raise ValueError(
            f"partitions.csv mismatch across S3 profiles: {sorted(observed_part_csv_hashes)}"
        )

    validated_faps: list[tuple[Path, dict[str, Any] | None]] = []
    for fap_path, fap_prov_path in (fap_entries or []):
        fap_path = fap_path.resolve()
        if not fap_path.is_file():
            raise FileNotFoundError(f"missing FAP artifact: {fap_path}")
        fap_prov: dict[str, Any] | None = None
        if fap_prov_path is not None:
            fap_prov = validate_fap_provenance(
                fap_path,
                fap_prov_path.resolve(),
                expected_commit=None,
                allow_stale_commit=True,
            )
            f_commit = str(fap_prov.get("build_git_commit") or "unrecorded")
            if _is_valid_git_ref(f_commit):
                observed_commits[f"fap:{fap_prov.get('fap_profile', fap_path.name)}"] = f_commit
        elif require_build_provenance:
            raise ValueError(f"missing required FAP provenance JSON for {fap_path}")
        validated_faps.append((fap_path, fap_prov))

    unique_commits = sorted(set(observed_commits.values()))
    if require_same_commit and len(unique_commits) > 1:
        raise ValueError(
            f"mixed source commits across candidate artifacts: {observed_commits}"
        )
    if require_same_commit and _is_valid_git_ref(packaging_git_head) and len(unique_commits) == 1:
        if unique_commits[0] != packaging_git_head:
            raise ValueError(
                f"stale candidate artifacts: built at commit {unique_commits[0]} "
                f"but packaging HEAD is {packaging_git_head}"
            )

    candidate_build_commit = unique_commits[0] if len(unique_commits) == 1 else "unrecorded"

    out_dir.mkdir(parents=True, exist_ok=True)
    checksum_lines: list[str] = []

    s3_profiles_out: dict[str, Any] = {}
    boot_policies_out: dict[str, Any] = {}
    supported_features_out: dict[str, Any] = {}
    esp_idf_sdk_info: dict[str, Any] | None = None
    shared_board_config: dict[str, Any] | None = None

    for profile in sorted(loaded_profiles):
        mpath, data = loaded_profiles[profile]
        prof_dst_dir = out_dir / "s3" / profile
        prof_dst_dir.mkdir(parents=True, exist_ok=True)
        staged_files: dict[str, Any] = {}
        for fname in ("bootloader.bin", "partitions.bin", "Firmware.bin"):
            src = mpath.parent / fname
            dst = prof_dst_dir / fname
            shutil.copy2(src, dst)
            rel_path = f"s3/{profile}/{fname}"
            digest = str(data["files"][fname]["sha256"])
            staged_files[fname] = {
                "path": rel_path,
                "offset": data["files"][fname]["offset"],
                "size": data["files"][fname]["size"],
                "sha256": digest,
            }
            checksum_lines.append(f"{digest}  {rel_path}")
        # Stage profile manifest copy for audit traceability.
        prof_manifest_dst = prof_dst_dir / "manifest.json"
        shutil.copy2(mpath, prof_manifest_dst)
        rel_mpath = f"s3/{profile}/manifest.json"
        checksum_lines.append(f"{sha256_file(prof_manifest_dst)}  {rel_mpath}")

        s3_profiles_out[profile] = {
            "manifest_path": rel_mpath,
            "firmware_version": data.get("firmware_version"),
            "provenance": data.get("provenance"),
            "board_config": data.get("board_config"),
            "boot_policy": data.get("boot_policy"),
            "tx_flags": data.get("tx_flags"),
            "power_policy": data.get("power_policy"),
            "linker_margins": data.get("linker_margins"),
            "files": staged_files,
        }
        boot_policies_out[profile] = data.get("boot_policy")
        supported_features_out[profile] = data.get("supported_features")
        if esp_idf_sdk_info is None and isinstance(data.get("sdk"), dict):
            esp_idf_sdk_info = data["sdk"]
        if shared_board_config is None and isinstance(data.get("board_config"), dict):
            shared_board_config = {
                "target_chip": data["board_config"].get("target_chip", "esp32s3"),
                "flash_mode": data["board_config"].get("flash_mode", "dio"),
                "flash_freq": data["board_config"].get("flash_freq", "80m"),
                "flash_size": data["board_config"].get("flash_size", "4MB"),
                "partitions_csv": data["board_config"].get("partitions_csv"),
                "partitions_csv_sha256": next(iter(observed_part_csv_hashes), None),
                "partitions_bin_sha256": next(iter(observed_part_bin_hashes), None),
            }

    fap_out_list: list[dict[str, Any]] = []
    fap_sdk_info: dict[str, Any] | None = None
    fap_dst_dir = out_dir / "fap"
    if validated_faps:
        fap_dst_dir.mkdir(parents=True, exist_ok=True)
    for fap_src, fap_prov in validated_faps:
        fap_profile = (
            str(fap_prov.get("fap_profile")) if fap_prov and fap_prov.get("fap_profile") else "default"
        )
        dst_name = (
            f"{fap_src.stem}_{fap_profile}{fap_src.suffix}"
            if len(validated_faps) > 1 and fap_profile not in fap_src.stem
            else fap_src.name
        )
        dst = fap_dst_dir / dst_name
        shutil.copy2(fap_src, dst)
        fap_digest = sha256_file(dst)
        rel_fap = f"fap/{dst_name}"
        checksum_lines.append(f"{fap_digest}  {rel_fap}")
        entry: dict[str, Any] = {
            "fap_profile": fap_profile,
            "path": rel_fap,
            "size": dst.stat().st_size,
            "sha256": fap_digest,
            "fap_version": fap_prov.get("fap_version") if fap_prov else "1.0",
            "build_git_commit": fap_prov.get("build_git_commit") if fap_prov else "unrecorded",
            "built_at_utc": fap_prov.get("built_at_utc") if fap_prov else None,
            "sdk": fap_prov.get("sdk") if fap_prov else None,
        }
        fap_out_list.append(entry)
        if fap_sdk_info is None and fap_prov and isinstance(fap_prov.get("sdk"), dict):
            fap_sdk_info = fap_prov["sdk"]

    primary_profile = (
        "public_unified" if "public_unified" in loaded_profiles else sorted(loaded_profiles)[0]
    )
    primary_power_policy = (
        loaded_profiles[primary_profile][1].get("power_policy")
        or build_power_policy_metadata(primary_profile, power_policy_header)
    )
    notices_meta = build_notices_and_sbom_metadata(
        repo_root=repo_root,
        notices_path=notices_path,
        sbom_path=sbom_path,
    )

    candidate: dict[str, Any] = {
        "schema_version": CANDIDATE_MANIFEST_SCHEMA_VERSION,
        "firmware_version": next(iter(observed_fw_versions), detect_fw_version()),
        "primary_profile": primary_profile,
        "generated_at_utc": utc_now_iso(),
        "git_head": packaging_git_head,
        "provenance": {
            "build_git_commit": candidate_build_commit,
            "packaging_git_head": packaging_git_head,
            "packaging_git_dirty": packaging_git_dirty,
            "build_matches_packaging_head": (
                _is_valid_git_ref(candidate_build_commit)
                and _is_valid_git_ref(packaging_git_head)
                and candidate_build_commit == packaging_git_head
            ),
            "all_artifacts_same_commit": len(unique_commits) <= 1,
            "artifact_commits": observed_commits,
            "vendor_submodules_uninitialized": detect_vendor_submodules_status(repo_root)[
                "all_uninitialized"
            ],
        },
        "toolchains": {
            "esp_idf": esp_idf_sdk_info
            or {
                "name": "esp-idf",
                "version": PINNED_ESP_IDF_VERSION,
                "commit": PINNED_ESP_IDF_COMMIT,
                "container_image": PINNED_ESP_IDF_IMAGE,
            },
            "flipper_ufbt": fap_sdk_info
            or {
                "name": "flipperzero-firmware-sdk",
                "hw_target": PINNED_FLIPPER_HW_TARGET,
                "firmware_version": PINNED_FLIPPER_SDK_VERSION,
                "api_version": PINNED_FLIPPER_API_VERSION,
                "ufbt_version": PINNED_UFBT_VERSION,
                "sdk_url": PINNED_FLIPPER_SDK_URL,
                "sdk_archive_sha256": PINNED_FLIPPER_SDK_SHA256,
            },
        },
        "board_and_partitions": shared_board_config,
        "boot_policies": boot_policies_out,
        "power_policy": primary_power_policy,
        "supported_features": supported_features_out,
        "s3_profiles": s3_profiles_out,
        "flipper_fap": fap_out_list,
        "notices_and_sbom": notices_meta,
        "checksums_file": "SHA256SUMS.txt",
    }

    (out_dir / "candidate_manifest.json").write_text(
        json.dumps(candidate, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "SHA256SUMS.txt").write_text(
        "\n".join(checksum_lines) + "\n", encoding="utf-8"
    )
    return candidate


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument(
        "--check-inputs",
        action="store_true",
        help="Validate required S3 build inputs (partitions.csv and sdkconfig.defaults.*) and exit",
    )
    mode.add_argument(
        "--write-build-provenance",
        action="store_true",
        help="Write build-time provenance JSON into --build-dir immediately after idf.py build",
    )
    mode.add_argument(
        "--write-fap-provenance",
        action="store_true",
        help="Write build-time provenance JSON for a compiled Flipper Zero .fap artifact",
    )
    mode.add_argument(
        "--combine-manifest",
        action="store_true",
        help="Combine staged S3 profile manifests and FAP artifact(s) into one candidate_manifest.json",
    )

    ap.add_argument("--build-dir", type=Path, help="ESP-IDF build directory")
    ap.add_argument("--out-dir", type=Path, help="Output release staging directory")
    ap.add_argument("--out-file", type=Path, help="Output JSON path for --write-build-provenance / --write-fap-provenance")
    ap.add_argument("--project-dir", type=Path, default=DEFAULT_UNIFIED_DIR, help="Unified S3 project directory")
    ap.add_argument("--repo-root", type=Path, default=ROOT, help="Git repository root")
    ap.add_argument("--profile", default=None, help="Target S3 profile (public_unified, rx_only, private_lab, all)")
    ap.add_argument("--expected-profile", default=None, help="Fail if detected profile disagrees")
    ap.add_argument("--defaults", default=None, help="Semicolon-separated sdkconfig defaults list")
    ap.add_argument("--require-tracked", action="store_true", help="Fail --check-inputs if required files are untracked in Git")
    ap.add_argument("--require-uninitialized-vendor", action="store_true", help="Fail --check-inputs if any vendor/ submodule is initialized")

    ap.add_argument("--app-filename", default="unified_r2.bin", help="App binary name inside build dir")
    ap.add_argument("--map-filename", default="unified_r2.map", help="Linker map filename inside build dir")
    ap.add_argument("--app-main", type=Path, default=None, help="Override path to app_main.c")
    ap.add_argument("--partitions-csv", type=Path, default=None, help="Override path to partitions.csv")
    ap.add_argument("--power-policy-header", type=Path, default=None, help="Override path to fg_tx_power.h")
    ap.add_argument("--notices", type=Path, default=None, help="Override path to THIRD_PARTY_NOTICES.md")
    ap.add_argument("--sbom", type=Path, default=None, help="Override path to docs/sbom_rc1.spdx.json")

    ap.add_argument("--require-build-provenance", action="store_true", help="Fail if build_provenance.json is missing")
    ap.add_argument("--allow-stale-commit", action="store_true", help="Allow build commit != packaging HEAD")
    ap.add_argument("--allow-private-lab", action="store_true", help="Allow private_lab inside --combine-manifest")

    ap.add_argument("--idf-version", default=PINNED_ESP_IDF_VERSION)
    ap.add_argument("--idf-commit", default=PINNED_ESP_IDF_COMMIT)
    ap.add_argument("--idf-image", default=None)

    ap.add_argument("--fap", type=Path, action="append", default=None, help="FAP artifact path (repeatable in --combine-manifest)")
    ap.add_argument("--fap-provenance", type=Path, action="append", default=None, help="FAP build provenance JSON (matches --fap order)")
    ap.add_argument("--fap-profile", default="release", help="FAP profile label for --write-fap-provenance")
    ap.add_argument("--fap-version", default="1.0", help="FAP version for --write-fap-provenance")
    ap.add_argument("--ufbt-version", default=PINNED_UFBT_VERSION)
    ap.add_argument("--sdk-version", default=PINNED_FLIPPER_SDK_VERSION)
    ap.add_argument("--api-version", default=PINNED_FLIPPER_API_VERSION)
    ap.add_argument("--hw-target", default=PINNED_FLIPPER_HW_TARGET)
    ap.add_argument("--sdk-url", default=PINNED_FLIPPER_SDK_URL)
    ap.add_argument("--sdk-sha256", default=PINNED_FLIPPER_SDK_SHA256)

    ap.add_argument(
        "--profile-manifest",
        type=Path,
        action="append",
        default=None,
        help="Staged S3 profile manifest.json (repeatable for --combine-manifest)",
    )
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.check_inputs:
        defaults_list = [x.strip() for x in args.defaults.split(";") if x.strip()] if args.defaults else None
        res = validate_unified_build_inputs(
            args.project_dir,
            profile=args.profile,
            defaults=defaults_list,
            require_tracked=args.require_tracked,
            require_uninitialized_vendor=args.require_uninitialized_vendor,
            repo_root=args.repo_root,
        )
        print(
            f"Pre-build inputs OK ({len(res['required_files'])} files, "
            f"partitions.csv={res['partitions_csv_sha256'][:12]}, "
            f"git_tracked_checked={res['git_tracked_checked']}, "
            f"vendor_all_uninitialized={res['vendor_submodules']['all_uninitialized']})"
        )
        return 0

    if args.write_build_provenance:
        if not args.build_dir or not args.profile:
            raise SystemExit("--write-build-provenance requires --build-dir and --profile")
        defaults_list = [x.strip() for x in args.defaults.split(";") if x.strip()] if args.defaults else None
        prov = write_build_provenance(
            build_dir=args.build_dir,
            profile=args.profile,
            defaults=defaults_list,
            project_dir=args.project_dir,
            app_filename=args.app_filename,
            app_main_path=args.app_main,
            repo_root=args.repo_root,
            idf_version=args.idf_version,
            idf_commit=args.idf_commit,
            idf_image=args.idf_image,
            out_path=args.out_file,
        )
        print(
            f"Wrote build provenance ({prov['detected_profile']} @ {prov['build_git_commit'][:12]}) -> "
            f"{args.out_file or (args.build_dir / 'build_provenance.json')}"
        )
        return 0

    if args.write_fap_provenance:
        if not args.fap or not args.out_file:
            raise SystemExit("--write-fap-provenance requires --fap and --out-file")
        prov = write_fap_build_provenance(
            fap_path=args.fap[0],
            out_path=args.out_file,
            fap_profile=args.fap_profile,
            fap_version=args.fap_version,
            hw_target=args.hw_target,
            sdk_version=args.sdk_version,
            api_version=args.api_version,
            ufbt_version=args.ufbt_version,
            sdk_url=args.sdk_url,
            sdk_archive_sha256=args.sdk_sha256,
            repo_root=args.repo_root,
        )
        print(
            f"Wrote FAP provenance ({prov['fap_profile']} api={prov['sdk']['api_version']} @ "
            f"{prov['build_git_commit'][:12]}) -> {args.out_file}"
        )
        return 0

    if args.combine_manifest:
        if not args.profile_manifest or not args.out_dir:
            raise SystemExit("--combine-manifest requires --profile-manifest and --out-dir")
        fap_list = args.fap or []
        fap_provs = args.fap_provenance or []
        if fap_provs and len(fap_provs) != len(fap_list):
            raise SystemExit("--fap-provenance count must match --fap count")
        fap_entries = [
            (fap_list[i], fap_provs[i] if i < len(fap_provs) else None)
            for i in range(len(fap_list))
        ]
        candidate = package_candidate_manifest(
            profile_manifest_paths=args.profile_manifest,
            out_dir=args.out_dir,
            fap_entries=fap_entries,
            allow_private_lab=args.allow_private_lab,
            require_same_commit=not args.allow_stale_commit,
            require_build_provenance=args.require_build_provenance,
            repo_root=args.repo_root,
            notices_path=args.notices,
            sbom_path=args.sbom,
            power_policy_header=args.power_policy_header,
        )
        print(
            f"Combined candidate manifest ({candidate['firmware_version']}, "
            f"profiles={sorted(candidate['s3_profiles'])}, "
            f"faps={len(candidate['flipper_fap'])}) -> {args.out_dir / 'candidate_manifest.json'}"
        )
        return 0

    if not args.build_dir or not args.out_dir:
        raise SystemExit("single-profile mode requires --build-dir and --out-dir")
    fap_one = args.fap[0] if args.fap else None
    fap_prov_one = args.fap_provenance[0] if args.fap_provenance else None
    manifest = package_rc1_release(
        build_dir=args.build_dir,
        out_dir=args.out_dir,
        app_filename=args.app_filename,
        fap_path=fap_one,
        fap_provenance_path=fap_prov_one,
        app_main_path=args.app_main,
        map_filename=args.map_filename,
        expected_profile=args.expected_profile,
        require_provenance=args.require_build_provenance,
        allow_stale_commit=args.allow_stale_commit,
        partitions_csv_path=args.partitions_csv,
        power_policy_header=args.power_policy_header,
        repo_root=args.repo_root,
        notices_path=args.notices,
        sbom_path=args.sbom,
    )
    print(
        f"Packaged {manifest['firmware_version']} ({manifest['profile']}) -> {args.out_dir}: "
        f"Firmware.bin={manifest['files']['Firmware.bin']['sha256']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
