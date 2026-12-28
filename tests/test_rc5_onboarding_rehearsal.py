#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""RC5 / RC8 onboarding & recovery contract tests.

Verifies without hardware or private maintainer files that:
1. ``docs/quickstart.md`` flash offsets (0x0, 0x8000, 0x10000), flash mode/freq/size
   (dio, 80m, 4MB), target chip (esp32s3), and partition table entries match
   ``firmware/esp32_firmware/unified/partitions.csv``, ``sdkconfig.defaults``, and
   ``tools/package_rc1_release.py``.
2. ``docs/quickstart.md`` pre-flash manifest instructions match the exact schemas
   emitted by ``tools/package_rc1_release.py`` (``fg-rc-profile-manifest-v1`` and
   ``fg-rc-candidate-manifest-v1``) and ``.github/workflows/build.yml``.
3. ``docs/quickstart.md`` SHA-256 verification commands parse ``SHA256SUMS.txt``
   produced by ``package_rc1_release.py`` (and execute cleanly under Windows
   PowerShell / pwsh when available, failing closed on corruption).
4. Pinned Flipper target/SDK/API, runtime ``FW_VERSION`` / power defaults, Path C
   ``--dry-run``, screenshot assets, and the blank-board test status in
   ``docs/quickstart.md`` and the RC5 host rehearsal report remain consistent and
   free of private identifiers.

Stdlib-only ``unittest.TestCase``; runs under both ``unittest`` and ``pytest``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUICKSTART = ROOT / "docs" / "quickstart.md"
PARTITIONS_CSV = ROOT / "firmware" / "esp32_firmware" / "unified" / "partitions.csv"
SDKCONFIG_DEFAULTS = ROOT / "firmware" / "esp32_firmware" / "unified" / "sdkconfig.defaults"
APP_MAIN_C = ROOT / "firmware" / "esp32_firmware" / "unified" / "main" / "app_main.c"
TX_POWER_H = (
    ROOT / "firmware" / "esp32_firmware" / "unified" / "components" / "safety" / "include" / "fg_tx_power.h"
)
WORKFLOW_YML = ROOT / ".github" / "workflows" / "build.yml"
REHEARSAL_REPORT = ROOT / "experiments" / "sdr_integration" / "rc5_onboarding_rehearsal_2026-12-28.md"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parse_partitions_csv(path: Path) -> dict[str, dict[str, int | str]]:
    rows: dict[str, dict[str, int | str]] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cols = [c.strip() for c in line.split(",")]
        name, ptype, subtype, off_str, size_str = cols[:5]
        rows[name] = {
            "type": ptype,
            "subtype": subtype,
            "offset": int(off_str, 0),
            "size": int(size_str, 0),
        }
    return rows


def _make_fake_s3_build(
    base_dir: Path,
    profile: str,
    *,
    pkg,
) -> Path:
    build_dir = base_dir / f"build_{profile}"
    (build_dir / "bootloader").mkdir(parents=True, exist_ok=True)
    (build_dir / "partition_table").mkdir(parents=True, exist_ok=True)
    (build_dir / "bootloader" / "bootloader.bin").write_bytes(f"BOOT-{profile}".encode() * 64)
    (build_dir / "partition_table" / "partition-table.bin").write_bytes(b"PART" * 64)
    (build_dir / "unified_r2.bin").write_bytes(f"APP-{profile}".encode() * 128)
    (build_dir / "flash_args").write_text(
        "--flash-mode dio --flash-freq 80m --flash-size 4MB\n"
        "0x0 bootloader/bootloader.bin\n"
        "0x8000 partition_table/partition-table.bin\n"
        "0x10000 unified_r2.bin\n",
        encoding="utf-8",
    )
    if profile == "public_unified":
        sdk_lines = [
            'CONFIG_IDF_TARGET="esp32s3"',
            'CONFIG_ESPTOOLPY_FLASHMODE="dio"',
            'CONFIG_ESPTOOLPY_FLASHFREQ="80m"',
            'CONFIG_ESPTOOLPY_FLASHSIZE="4MB"',
            "CONFIG_FG_ENABLE_BLE_RX=y",
            "CONFIG_FG_LAB_TX_ENABLE=y",
            "# CONFIG_FG_LAB_SDR_TX_ENABLE is not set",
            "# CONFIG_FG_LAB_TX_AUTO_ARM is not set",
        ]
    elif profile == "rx_only":
        sdk_lines = [
            'CONFIG_IDF_TARGET="esp32s3"',
            'CONFIG_ESPTOOLPY_FLASHMODE="dio"',
            'CONFIG_ESPTOOLPY_FLASHFREQ="80m"',
            'CONFIG_ESPTOOLPY_FLASHSIZE="4MB"',
            "CONFIG_FG_ENABLE_BLE_RX=y",
            "# CONFIG_FG_LAB_TX_ENABLE is not set",
            "# CONFIG_FG_LAB_SDR_TX_ENABLE is not set",
            "# CONFIG_FG_LAB_TX_AUTO_ARM is not set",
        ]
    else:
        raise ValueError(profile)
    (build_dir / "sdkconfig").write_text("\n".join(sdk_lines) + "\n", encoding="utf-8")

    pkg.write_build_provenance(
        build_dir,
        profile=profile,
        defaults=list(pkg.PROFILE_DEFAULTS[profile]),
        repo_root=ROOT,
    )
    return build_dir


class TestRc5OnboardingRehearsal(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.pkg = _load_module("package_rc1_release", ROOT / "tools" / "package_rc1_release.py")
        cls.qs_text = QUICKSTART.read_text(encoding="utf-8")
        cls.workflow_text = WORKFLOW_YML.read_text(encoding="utf-8")

    def test_quickstart_offsets_and_flash_params_match_partitions_csv_and_packager(self) -> None:
        parts = _parse_partitions_csv(PARTITIONS_CSV)
        self.assertEqual(set(parts.keys()), {"nvs", "phy_init", "factory"})
        self.assertEqual(parts["nvs"]["offset"], 0x9000)
        self.assertEqual(parts["nvs"]["size"], 24 * 1024)
        self.assertEqual(parts["phy_init"]["offset"], 0xF000)
        self.assertEqual(parts["phy_init"]["size"], 4 * 1024)
        self.assertEqual(parts["factory"]["offset"], 0x10000)
        self.assertEqual(parts["factory"]["size"], 4032 * 1024)

        # Packager artifact offsets must match 0x0 / 0x8000 / 0x10000.
        bundle_offsets = {dst: off for off, _src, dst in self.pkg.BUNDLE_ARTIFACTS}
        self.assertEqual(bundle_offsets["bootloader.bin"], "0x0")
        self.assertEqual(bundle_offsets["partitions.bin"], "0x8000")

        # sdkconfig.defaults must agree on esp32s3 / DIO / 80M / 4MB / partitions.csv.
        sdk_text = SDKCONFIG_DEFAULTS.read_text(encoding="utf-8")
        self.assertIn('CONFIG_IDF_TARGET="esp32s3"', sdk_text)
        self.assertIn('CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="partitions.csv"', sdk_text)
        self.assertIn("CONFIG_ESPTOOLPY_FLASHMODE_DIO=y", sdk_text)
        self.assertIn("CONFIG_ESPTOOLPY_FLASHFREQ_80M=y", sdk_text)
        self.assertIn("CONFIG_ESPTOOLPY_FLASHSIZE_4MB=y", sdk_text)

        # Quickstart partition summary must match partitions.csv numbers.
        self.assertIn(
            "`nvs` `0x9000` 24 KiB, `phy_init` `0xf000` 4 KiB, `factory` `0x10000` 4,032 KiB",
            self.qs_text,
        )

        # Path A and Path B esptool commands must carry exact chip/mode/freq/size/offsets.
        write_flash_blocks = re.findall(
            r"python -m esptool --chip esp32s3.*?0x10000 [^\n]+/Firmware\.bin",
            self.qs_text,
            flags=re.DOTALL,
        )
        self.assertEqual(len(write_flash_blocks), 2, "expected Path A and Path B write-flash commands")
        for block in write_flash_blocks:
            self.assertIn("--before default-reset --after hard-reset", block)
            self.assertIn("write-flash --flash-mode dio --flash-freq 80m --flash-size 4MB", block)
            self.assertRegex(block, r"\b0x0\s+\S+/bootloader\.bin\b")
            self.assertRegex(block, r"\b0x8000\s+\S+/partitions\.bin\b")
            self.assertRegex(block, r"\b0x10000\s+\S+/Firmware\.bin\b")
            self.assertNotIn("0x1000 ", block)

        # Path B must include direct USB erase-flash command.
        self.assertIn(
            "python -m esptool --chip esp32s3 -p <S3_USB_PORT> -b 115200 erase-flash",
            self.qs_text,
        )

    def test_quickstart_manifest_instructions_match_packager_and_ci_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            uni_build = _make_fake_s3_build(tmp_path, "public_unified", pkg=self.pkg)
            rx_build = _make_fake_s3_build(tmp_path, "rx_only", pkg=self.pkg)

            uni_stage = tmp_path / "stage_public_unified"
            rx_stage = tmp_path / "stage_rx_only"
            uni_manifest = self.pkg.package_rc1_release(
                uni_build,
                uni_stage,
                expected_profile="public_unified",
                require_provenance=True,
                repo_root=ROOT,
            )
            rx_manifest = self.pkg.package_rc1_release(
                rx_build,
                rx_stage,
                expected_profile="rx_only",
                require_provenance=True,
                repo_root=ROOT,
            )

            fap_file = tmp_path / "flippergotchi.fap"
            fap_file.write_bytes(b"\x7fELF" + b"\x00" * 128)
            fap_prov_path = tmp_path / "fap_build_provenance.json"
            self.pkg.write_fap_build_provenance(
                fap_file,
                out_path=fap_prov_path,
                fap_profile="public_release",
                repo_root=ROOT,
            )

            cand_dir = tmp_path / "rc_candidate"
            cand = self.pkg.package_candidate_manifest(
                [uni_stage / "manifest.json", rx_stage / "manifest.json"],
                cand_dir,
                fap_entries=[(fap_file, fap_prov_path)],
                require_same_commit=True,
                require_build_provenance=True,
                repo_root=ROOT,
            )

            # Verify every manifest field documented in docs/quickstart.md §3.0.
            for prof, m in (("public_unified", uni_manifest), ("rx_only", rx_manifest)):
                self.assertEqual(m["schema_version"], self.pkg.PROFILE_MANIFEST_SCHEMA_VERSION)
                self.assertEqual(m["profile"], prof)
                self.assertFalse(m["tx_flags"]["sdr_tx"])
                self.assertFalse(m["tx_flags"]["auto_arm"])
                self.assertTrue(m["provenance"]["build_matches_packaging_head"])
                self.assertEqual(m["board_config"]["target_chip"], "esp32s3")
                self.assertEqual(m["board_config"]["flash_mode"], "dio")
                self.assertEqual(m["board_config"]["flash_freq"], "80m")
                self.assertEqual(m["board_config"]["flash_size"], "4MB")
                self.assertTrue(m["board_config"]["partitions_csv_sha256"])
                self.assertTrue(m["board_config"]["partitions_bin_sha256"])
                self.assertEqual(m["files"]["bootloader.bin"]["offset"], "0x0")
                self.assertEqual(m["files"]["partitions.bin"]["offset"], "0x8000")
                self.assertEqual(m["files"]["Firmware.bin"]["offset"], "0x10000")
                # Standalone CI S3 profile bundles have flipper_fap=None; FAP hash is in candidate_manifest.json.
                self.assertIsNone(m["flipper_fap"])

            self.assertEqual(cand["schema_version"], self.pkg.CANDIDATE_MANIFEST_SCHEMA_VERSION)
            self.assertTrue(cand["provenance"]["all_artifacts_same_commit"])
            self.assertTrue(cand["provenance"]["build_matches_packaging_head"])
            self.assertEqual(len(cand["flipper_fap"]), 1)
            self.assertEqual(
                cand["flipper_fap"][0]["sha256"],
                self.pkg.sha256_file(fap_file),
            )
            self.assertEqual(cand["flipper_fap"][0]["fap_profile"], "public_release")

            # Confirm Quickstart reflects the exact schema (candidate_manifest.json flipper_fap[0].sha256).
            self.assertIn("candidate_manifest.json", self.qs_text)
            self.assertIn("provenance.all_artifacts_same_commit", self.qs_text)
            self.assertIn("flipper_fap[0].sha256", self.qs_text)
            self.assertIn("provenance.build_matches_packaging_head", self.qs_text)
            self.assertIn("board_config.partitions_csv_sha256", self.qs_text)
            self.assertIn("board_config.partitions_bin_sha256", self.qs_text)

            # Verify Path C dry-run from docs/quickstart.md works against the staged bundle.
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(ROOT / "tools" / "flash_s3_via_flipper.py"),
                    "--dry-run",
                    "--method",
                    "bridge",
                    "--mode",
                    "full",
                    "--baud",
                    "230400",
                    "--bundle-dir",
                    str(uni_stage),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("write-flash --flash-mode dio --flash-freq 80m --flash-size 4MB", proc.stdout)
            self.assertIn("0x0 ", proc.stdout)
            self.assertIn("0x8000 ", proc.stdout)
            self.assertIn("0x10000 ", proc.stdout)
            self.assertIn("0x6000812C", proc.stdout)
            self.assertIn("watchdog-reset", proc.stdout)

    def test_quickstart_sha256_powershell_command_verifies_and_detects_tampering(self) -> None:
        self.assertIn("sha256sum -c SHA256SUMS.txt", self.qs_text)
        m = re.search(
            r"```powershell\r?\n(.*?Get-FileHash -Algorithm SHA256.*?)\r?\n[ \t]*```",
            self.qs_text,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(m, "Quickstart missing PowerShell SHA256SUMS verification block")
        ps_block = textwrap.dedent(m.group(1))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            uni_build = _make_fake_s3_build(tmp_path, "public_unified", pkg=self.pkg)
            stage_dir = tmp_path / "stage_uni"
            self.pkg.package_rc1_release(
                uni_build,
                stage_dir,
                expected_profile="public_unified",
                require_provenance=True,
                repo_root=ROOT,
            )
            sums_lines = (stage_dir / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(sums_lines), 3)
            for line in sums_lines:
                parts = re.split(r"\s+", line, maxsplit=1)
                self.assertEqual(len(parts), 2)
                expected_hex, fname = parts[0].strip(), parts[1].strip()
                self.assertRegex(expected_hex, r"^[0-9a-f]{64}$")
                self.assertEqual(self.pkg.sha256_file(stage_dir / fname), expected_hex)

            # Execute verbatim Quickstart PowerShell snippet on Windows/pwsh hosts.
            shell = shutil.which("powershell.exe") or shutil.which("pwsh")
            if shell is not None:
                # Clear inherited pwsh PSModulePath so Windows PowerShell 5.1 loads its own Utility module.
                ps_env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
                script = ps_block.replace("<release-dir>", f"'{stage_dir}'")
                ok_proc = subprocess.run(
                    [shell, "-NoProfile", "-Command", script],
                    capture_output=True,
                    text=True,
                    env=ps_env,
                )
                self.assertEqual(ok_proc.returncode, 0, ok_proc.stdout + ok_proc.stderr)
                self.assertIn("OK  bootloader.bin", ok_proc.stdout)
                self.assertIn("OK  partitions.bin", ok_proc.stdout)
                self.assertIn("OK  Firmware.bin", ok_proc.stdout)

                # Tamper with Firmware.bin and confirm fail-closed throw.
                fw_path = stage_dir / "Firmware.bin"
                fw_path.write_bytes(fw_path.read_bytes() + b"\x00")
                bad_proc = subprocess.run(
                    [shell, "-NoProfile", "-Command", script],
                    capture_output=True,
                    text=True,
                    env=ps_env,
                )
                self.assertNotEqual(bad_proc.returncode, 0, "tampered Firmware.bin must fail SHA-256 check")
                self.assertIn("SHA-256 MISMATCH", bad_proc.stdout + bad_proc.stderr)

    def test_quickstart_pinned_sdk_and_runtime_identity_match_ci_and_source(self) -> None:
        # Pinned Flipper SDK / API in CI workflow and packager must match Quickstart.
        self.assertIn(f'PINNED_FLIPPER_HW_TARGET: "{self.pkg.PINNED_FLIPPER_HW_TARGET}"', self.workflow_text)
        self.assertIn(
            f'PINNED_FLIPPER_SDK_VERSION: "{self.pkg.PINNED_FLIPPER_SDK_VERSION}"',
            self.workflow_text,
        )
        self.assertIn(
            f'PINNED_FLIPPER_API_VERSION: "{self.pkg.PINNED_FLIPPER_API_VERSION}"',
            self.workflow_text,
        )
        self.assertIn(
            f"`{self.pkg.PINNED_FLIPPER_HW_TARGET}` SDK `{self.pkg.PINNED_FLIPPER_SDK_VERSION}` "
            f"(FAP API `{self.pkg.PINNED_FLIPPER_API_VERSION}`)",
            self.qs_text,
        )

        # Runtime FW_VERSION and nominal power defaults must match C source headers.
        fw_ver = self.pkg.detect_fw_version(APP_MAIN_C)
        self.assertIn(f"fw={fw_ver}", self.qs_text)
        pwr = self.pkg.parse_power_policy_header(TX_POWER_H)["values"]
        self.assertIn(f"wifi_req_qdbm={pwr['FG_TX_PWR_WIFI_DEFAULT_QDBM']}", self.qs_text)
        self.assertIn(
            f"{pwr['FG_TX_PWR_WIFI_MIN_QDBM']}..{pwr['FG_TX_PWR_WIFI_CAP_QDBM']}",
            self.qs_text,
        )
        self.assertIn(f"ble_req_dbm={pwr['FG_TX_PWR_BLE_DEFAULT_DBM']}", self.qs_text)
        self.assertIn(
            f"{pwr['FG_TX_PWR_BLE_MIN_DBM']}..{pwr['FG_TX_PWR_BLE_CAP_DBM']}",
            self.qs_text,
        )
        self.assertIn("sdr_calibrated=0", self.qs_text)

    def test_quickstart_screenshots_and_blank_board_status(self) -> None:
        imgs = re.findall(r"!\[[^\]]*\]\((assets/screenshots/[^)]+\.png)\)", self.qs_text)
        self.assertEqual(len(imgs), 7)
        for rel in imgs:
            img_path = ROOT / "docs" / rel
            self.assertTrue(img_path.is_file(), f"missing screenshot {rel}")
            self.assertTrue(img_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

        # The user guide must report the outstanding physical installation test accurately.
        self.assertIn("Independent blank-board installation is unverified.", self.qs_text)
        self.assertIn("rc5_onboarding_rehearsal_2026-12-28.md", self.qs_text)

    def test_rehearsal_report_completeness_and_zero_privacy_leaks(self) -> None:
        self.assertTrue(REHEARSAL_REPORT.is_file(), f"missing {REHEARSAL_REPORT}")
        report_text = REHEARSAL_REPORT.read_text(encoding="utf-8")

        for expected in (
            "52186559618",
            "78dced9",
            "52178448469",
            "283c3b9",
            "157,856",
            "87.1",
            "image-info",
            "gen_esp32part.py",
            "unified-rc1-1",
            "PENDING live",
        ):
            self.assertIn(expected, report_text)

        # Ensure neither docs/quickstart.md nor the rehearsal report introduces sensitive leaks.
        sec_mod = _load_module("check_no_secrets", ROOT / "tools" / "check_no_secrets.py")
        priv_mod = _load_module("audit_release_privacy", ROOT / "tools" / "audit_release_privacy.py")
        for path in (QUICKSTART, REHEARSAL_REPORT):
            rel = path.relative_to(ROOT).as_posix()
            text = path.read_text(encoding="utf-8")
            self.assertEqual(sec_mod.scan_text(rel, text), [], f"secret scan hit in {rel}")
            findings = priv_mod.scan_text_content(rel, text)
            true_hits = [f for f in findings if f["classification"] == "true_sensitive"]
            self.assertEqual(true_hits, [], f"privacy true_sensitive hit in {rel}: {true_hits}")


if __name__ == "__main__":
    unittest.main()
