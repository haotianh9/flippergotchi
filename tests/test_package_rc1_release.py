# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for tools/package_rc1_release.py and RC2 build/CI invariants."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import package_rc1_release as pkg  # noqa: E402


def _make_build_dir(
    root: Path,
    name: str,
    sdkconfig_lines: list[str],
    *,
    include_map: bool = True,
    app_bytes: bytes = b"app-bin-rc1",
    part_bytes: bytes = b"part-bin",
) -> Path:
    bdir = root / name
    (bdir / "bootloader").mkdir(parents=True, exist_ok=True)
    (bdir / "partition_table").mkdir(parents=True, exist_ok=True)
    (bdir / "bootloader" / "bootloader.bin").write_bytes(b"boot-bin")
    (bdir / "partition_table" / "partition-table.bin").write_bytes(part_bytes)
    (bdir / "unified_r2.bin").write_bytes(app_bytes)
    (bdir / "sdkconfig").write_text("\n".join(sdkconfig_lines) + "\n", encoding="utf-8")
    if include_map:
        (bdir / "unified_r2.map").write_text(
            "                0x3fc9d752                        _data_end = ABSOLUTE (.)\n"
            "                0x3fca2520                        _bss_end = ABSOLUTE (.)\n"
            "                0x40387d00                        _iram_end = ABSOLUTE (.)\n",
            encoding="utf-8",
        )
    return bdir


def _make_minimal_project(root: Path) -> Path:
    proj = root / "unified"
    (proj / "main").mkdir(parents=True, exist_ok=True)
    (proj / "CMakeLists.txt").write_text("project(unified_r2)\n", encoding="utf-8")
    (proj / "no_tx.cmake").write_text("# guard\n", encoding="utf-8")
    (proj / "main" / "app_main.c").write_text('#define FW_VERSION "unified-rc1-0"\n', encoding="utf-8")
    (proj / "partitions.csv").write_text(
        "# 4 MB partition table\n"
        "nvs,      data, nvs,     0x9000,  0x6000,\n"
        "phy_init, data, phy,     0xf000,  0x1000,\n"
        "factory,  app,  factory, 0x10000, 0x3F0000,\n",
        encoding="utf-8",
    )
    (proj / "sdkconfig.defaults").write_text(
        'CONFIG_PARTITION_TABLE_CUSTOM=y\nCONFIG_PARTITION_TABLE_CUSTOM_FILENAME="partitions.csv"\n',
        encoding="utf-8",
    )
    (proj / "sdkconfig.defaults.public").write_text("CONFIG_FG_LAB_TX_ENABLE=y\n", encoding="utf-8")
    (proj / "sdkconfig.defaults.rx_only").write_text("CONFIG_FG_LAB_TX_ENABLE=n\n", encoding="utf-8")
    (proj / "sdkconfig.defaults.ble.lab").write_text(
        "CONFIG_FG_LAB_TX_ENABLE=y\nCONFIG_FG_LAB_SDR_TX_ENABLE=y\n", encoding="utf-8"
    )
    return proj


class TestPackageRc1Release(unittest.TestCase):
    def test_detect_fw_version_macro_and_uinfo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p_macro = Path(tmp) / "app1.c"
            p_macro.write_text('#define FW_VERSION "unified-rc1-0"\n', encoding="utf-8")
            self.assertEqual(pkg.detect_fw_version(p_macro), "unified-rc1-0")

            p_uinfo = Path(tmp) / "app2.c"
            p_uinfo.write_text('replyf("UINFO fw=unified-r9-4 target=esp32s3");\n', encoding="utf-8")
            self.assertEqual(pkg.detect_fw_version(p_uinfo), "unified-r9-4")

            p_fmt = Path(tmp) / "app3.c"
            p_fmt.write_text(
                '#define FW_VERSION "unified-rc1-1"\nreplyf("UINFO fw=%s", FW_VERSION);\n',
                encoding="utf-8",
            )
            self.assertEqual(pkg.detect_fw_version(p_fmt), "unified-rc1-1")

    def test_classify_all_three_profiles(self) -> None:
        self.assertEqual(
            pkg.classify_profile(
                {"FG_ENABLE_BLE_RX": True, "FG_LAB_TX_ENABLE": True, "FG_LAB_SDR_TX_ENABLE": False, "FG_LAB_TX_AUTO_ARM": False}
            ),
            "public_unified",
        )
        self.assertEqual(
            pkg.classify_profile(
                {"FG_ENABLE_BLE_RX": True, "FG_LAB_TX_ENABLE": False, "FG_LAB_SDR_TX_ENABLE": False, "FG_LAB_TX_AUTO_ARM": False}
            ),
            "rx_only",
        )
        self.assertEqual(
            pkg.classify_profile(
                {"FG_ENABLE_BLE_RX": True, "FG_LAB_TX_ENABLE": True, "FG_LAB_SDR_TX_ENABLE": True, "FG_LAB_TX_AUTO_ARM": True}
            ),
            "private_lab",
        )

    def test_package_emits_manifest_sha256sums_and_margins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_main = root / "app_main.c"
            app_main.write_text('#define FW_VERSION "unified-rc1-0"\n', encoding="utf-8")
            bdir = _make_build_dir(
                root,
                "build_public",
                [
                    "CONFIG_FG_ENABLE_BLE_RX=y",
                    "CONFIG_FG_LAB_TX_ENABLE=y",
                    "# CONFIG_FG_LAB_SDR_TX_ENABLE is not set",
                    "# CONFIG_FG_LAB_TX_AUTO_ARM is not set",
                ],
            )
            fap = root / "flippergotchi.fap"
            fap.write_bytes(b"fap-rc1")
            out_dir = root / "stage"

            manifest = pkg.package_rc1_release(
                build_dir=bdir,
                out_dir=out_dir,
                fap_path=fap,
                app_main_path=app_main,
            )

            self.assertEqual(manifest["firmware_version"], "unified-rc1-0")
            self.assertEqual(manifest["profile"], "public_unified")
            self.assertTrue(manifest["tx_flags"]["ble_rx"])
            self.assertTrue(manifest["tx_flags"]["lab_tx"])
            self.assertFalse(manifest["tx_flags"]["sdr_tx"])
            self.assertFalse(manifest["tx_flags"]["auto_arm"])
            self.assertEqual(manifest["linker_margins"]["bss_end_margin_bytes"], 0x3FCB0000 - 0x3FCA2520)
            self.assertEqual(manifest["linker_margins"]["iram_end_margin_bytes"], 0x403A0000 - 0x40387D00)
            self.assertEqual(manifest["linker_margins"]["data_end_margin_bytes"], 0x3FCB0000 - 0x3FC9D752)
            self.assertIn("git_head", manifest)
            self.assertEqual(manifest["boot_policy"]["boot_state"], "disarmed")
            self.assertFalse(manifest["provenance"]["build_provenance_present"])
            self.assertEqual(manifest["provenance"]["build_git_commit"], "unrecorded")
            self.assertEqual(manifest["supported_features"]["fgcap_lte_rx_flag"], 0)
            self.assertEqual(manifest["power_policy"]["policy_id"], "fg-s3-low-power-std-lab-v1")
            self.assertFalse(manifest["notices_and_sbom"]["standalone_espsdr_bundled"])

            expected_app_sha = hashlib.sha256(b"app-bin-rc1").hexdigest()
            self.assertEqual(manifest["files"]["Firmware.bin"]["sha256"], expected_app_sha)
            self.assertEqual(manifest["flipper_fap"]["size"], len(b"fap-rc1"))

            sums = (out_dir / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(sums), 4)
            self.assertTrue(any(f"{expected_app_sha}  Firmware.bin" == line for line in sums))
            self.assertFalse((out_dir / "esp_sdr.bin").exists())
            disk_manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(disk_manifest["profile"], "public_unified")

    def test_package_rx_only_without_fap_or_map(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_main = root / "app_main.c"
            app_main.write_text('#define FW_VERSION "unified-rc1-0"\n', encoding="utf-8")
            bdir = _make_build_dir(
                root,
                "build_rx",
                [
                    "CONFIG_FG_ENABLE_BLE_RX=y",
                    "# CONFIG_FG_LAB_TX_ENABLE is not set",
                ],
                include_map=False,
            )
            out_dir = root / "stage_rx"
            rc = pkg.main(
                [
                    "--build-dir", str(bdir),
                    "--out-dir", str(out_dir),
                    "--app-main", str(app_main),
                ]
            )
            self.assertEqual(rc, 0)
            m = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m["profile"], "rx_only")
            self.assertEqual(m["boot_policy"]["boot_state"], "compile_time_rx_only")
            self.assertFalse(m["tx_flags"]["lab_tx"])
            self.assertFalse(m["linker_margins"]["map_present"])
            self.assertIsNone(m["flipper_fap"])
            self.assertEqual(len((out_dir / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()), 3)

    def test_partitions_csv_recovered_and_gitignore_narrow(self) -> None:
        part_csv = ROOT / "firmware" / "esp32_firmware" / "unified" / "partitions.csv"
        self.assertTrue(part_csv.is_file(), "partitions.csv must exist in unified project")
        canonical = part_csv.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        self.assertEqual(len(canonical), 235)
        self.assertEqual(
            pkg.sha256_canonical_text_file(part_csv),
            "d79b8f59eb2c06a7b1e1898d969b788769acbcf6123a002553897a6d7754869d",
        )
        gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("!firmware/esp32_firmware/unified/partitions.csv", gitignore)
        self.assertIn("*.csv", gitignore)

        # Confirm narrow negation only unignores partitions.csv, NOT raw experiment CSVs.
        if pkg.is_git_worktree(ROOT):
            p_part = subprocess.run(
                ["git", "-C", str(ROOT), "check-ignore", "-q", "firmware/esp32_firmware/unified/partitions.csv"],
                check=False,
            )
            self.assertNotEqual(p_part.returncode, 0, "partitions.csv must not be ignored")
            p_exp = subprocess.run(
                ["git", "-C", str(ROOT), "check-ignore", "-q", "experiments/raw_capture.csv"],
                check=False,
            )
            self.assertEqual(p_exp.returncode, 0, "raw experiment CSVs must remain ignored")

    def test_prebuild_input_check_passes_and_rejects_missing_or_untracked(self) -> None:
        in_ci = os.environ.get("GITHUB_ACTIONS", "").lower() == "true"
        res = pkg.validate_unified_build_inputs(
            ROOT / "firmware" / "esp32_firmware" / "unified",
            profile="all",
            require_tracked=False,
            require_uninitialized_vendor=in_ci,
            repo_root=ROOT,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["vendor_submodules"]["expected_count"], 9)
        if in_ci or res["vendor_submodules"]["all_uninitialized"]:
            self.assertTrue(res["vendor_submodules"]["all_uninitialized"])
            res_strict = pkg.validate_unified_build_inputs(
                ROOT / "firmware" / "esp32_firmware" / "unified",
                profile="all",
                require_tracked=False,
                require_uninitialized_vendor=True,
                repo_root=ROOT,
            )
            self.assertTrue(res_strict["ok"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = _make_minimal_project(root)
            (proj / "partitions.csv").unlink()
            with self.assertRaises(FileNotFoundError):
                pkg.validate_unified_build_inputs(proj, profile="public_unified", require_tracked=False, repo_root=root)

        # Untracked partitions.csv inside a git repo must fail fast when require_tracked=True.
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            proj = _make_minimal_project(repo)
            subprocess.run(["git", "-C", str(repo), "add", "unified/CMakeLists.txt", "unified/no_tx.cmake",
                            "unified/sdkconfig.defaults", "unified/sdkconfig.defaults.public"], check=True)
            with self.assertRaises(ValueError) as ctx:
                pkg.validate_unified_build_inputs(proj, profile="public_unified", require_tracked=True, repo_root=repo)
            self.assertIn("partitions.csv", str(ctx.exception))

            subprocess.run(["git", "-C", str(repo), "add", "unified/partitions.csv"], check=True)
            ok = pkg.validate_unified_build_inputs(proj, profile="public_unified", require_tracked=True, repo_root=repo)
            self.assertTrue(ok["git_tracked_checked"])

        # Uninitialized vendor submodule passes, initialized vendor submodule fails when require_uninitialized_vendor=True.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = _make_minimal_project(root)
            (root / ".gitmodules").write_text('[submodule "vendor/esp-sdr"]\n\tpath = vendor/esp-sdr\n', encoding="utf-8")
            (root / "vendor" / "esp-sdr").mkdir(parents=True)
            res_uninit = pkg.validate_unified_build_inputs(
                proj, profile="public_unified", require_tracked=False,
                require_uninitialized_vendor=True, repo_root=root,
            )
            self.assertTrue(res_uninit["ok"])
            self.assertTrue(res_uninit["vendor_submodules"]["all_uninitialized"])
            (root / "vendor" / "esp-sdr" / ".git").mkdir(parents=True)
            with self.assertRaises(ValueError) as ctx:
                pkg.validate_unified_build_inputs(
                    proj, profile="public_unified", require_tracked=False,
                    require_uninitialized_vendor=True, repo_root=root,
                )
            self.assertIn("vendor/esp-sdr", str(ctx.exception))

    def test_build_provenance_separation_and_stale_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = _make_minimal_project(root)
            bdir = _make_build_dir(
                root,
                "build_public_unified",
                [
                    "CONFIG_FG_ENABLE_BLE_RX=y",
                    "CONFIG_FG_LAB_TX_ENABLE=y",
                    "# CONFIG_FG_LAB_SDR_TX_ENABLE is not set",
                    "# CONFIG_FG_LAB_TX_AUTO_ARM is not set",
                ],
            )
            # Missing provenance must fail when require_provenance=True.
            with self.assertRaises(ValueError):
                pkg.package_rc1_release(
                    bdir, root / "out_fail", require_provenance=True,
                    partitions_csv_path=proj / "partitions.csv",
                )

            prov = pkg.write_build_provenance(
                bdir,
                profile="public_unified",
                defaults=["sdkconfig.defaults", "sdkconfig.defaults.public"],
                project_dir=proj,
                repo_root=ROOT,
                idf_image=pkg.PINNED_ESP_IDF_IMAGE,
            )
            self.assertEqual(prov["detected_profile"], "public_unified")
            self.assertEqual(prov["build_git_commit"], pkg.git_revision(ROOT))

            out_ok = root / "out_ok"
            m = pkg.package_rc1_release(
                bdir,
                out_ok,
                expected_profile="public_unified",
                require_provenance=True,
                partitions_csv_path=proj / "partitions.csv",
                repo_root=ROOT,
            )
            self.assertTrue(m["provenance"]["build_provenance_present"])
            self.assertTrue(m["provenance"]["build_matches_packaging_head"])
            self.assertEqual(m["provenance"]["build_git_commit"], m["provenance"]["packaging_git_head"])
            self.assertTrue(m["board_config"]["config_fingerprint_sha256"])

            # Simulate stale build commit (different from packaging HEAD).
            prov_path = bdir / "build_provenance.json"
            stale = json.loads(prov_path.read_text(encoding="utf-8"))
            stale["build_git_commit"] = "0" * 40
            prov_path.write_text(json.dumps(stale), encoding="utf-8")

            with self.assertRaises(ValueError) as ctx:
                pkg.package_rc1_release(
                    bdir, root / "out_stale", require_provenance=True,
                    partitions_csv_path=proj / "partitions.csv", repo_root=ROOT,
                )
            self.assertIn("stale build provenance", str(ctx.exception))

            # Explicit override allows packaging while honestly marking commit divergence.
            m_override = pkg.package_rc1_release(
                bdir, root / "out_override", require_provenance=True,
                allow_stale_commit=True, partitions_csv_path=proj / "partitions.csv", repo_root=ROOT,
            )
            self.assertEqual(m_override["provenance"]["build_git_commit"], "0" * 40)
            self.assertFalse(m_override["provenance"]["build_matches_packaging_head"])

            # Mutating binary after build provenance was recorded must ALWAYS fail.
            (bdir / "unified_r2.bin").write_bytes(b"tampered-app-bin")
            with self.assertRaises(ValueError) as ctx2:
                pkg.package_rc1_release(
                    bdir, root / "out_tampered", require_provenance=True,
                    allow_stale_commit=True, partitions_csv_path=proj / "partitions.csv", repo_root=ROOT,
                )
            self.assertIn("stale or modified build artifact", str(ctx2.exception))

    def test_reject_mixed_profile_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Directory name implies rx_only, sdkconfig is public_unified.
            b_wrong_name = _make_build_dir(
                root,
                "build_rx_only",
                ["CONFIG_FG_ENABLE_BLE_RX=y", "CONFIG_FG_LAB_TX_ENABLE=y"],
            )
            with self.assertRaises(ValueError) as ctx1:
                pkg.package_rc1_release(b_wrong_name, root / "out1")
            self.assertIn("mixed-profile", str(ctx1.exception))

            # 2. sdkconfig disagrees with config/sdkconfig.json.
            b_disagree = _make_build_dir(
                root,
                "build_generic",
                ["CONFIG_FG_ENABLE_BLE_RX=y", "CONFIG_FG_LAB_TX_ENABLE=y"],
            )
            (b_disagree / "config").mkdir()
            (b_disagree / "config" / "sdkconfig.json").write_text(
                json.dumps({"FG_ENABLE_BLE_RX": True, "FG_LAB_TX_ENABLE": False}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError) as ctx2:
                pkg.package_rc1_release(b_disagree, root / "out2")
            self.assertIn("disagree", str(ctx2.exception))

            # 3. Impossible mixed flags (SDR_TX=y while LAB_TX=n).
            b_invalid = _make_build_dir(
                root,
                "build_invalid",
                ["CONFIG_FG_LAB_TX_ENABLE=n", "CONFIG_FG_LAB_SDR_TX_ENABLE=y"],
            )
            with self.assertRaises(ValueError) as ctx3:
                pkg.package_rc1_release(b_invalid, root / "out3")
            self.assertIn("mixed/invalid TX config", str(ctx3.exception))

            # 4. Expected profile mismatch.
            b_pub = _make_build_dir(
                root,
                "build_public_unified",
                ["CONFIG_FG_ENABLE_BLE_RX=y", "CONFIG_FG_LAB_TX_ENABLE=y"],
            )
            with self.assertRaises(ValueError) as ctx4:
                pkg.package_rc1_release(b_pub, root / "out4", expected_profile="rx_only")
            self.assertIn("profile mismatch", str(ctx4.exception))

    def test_combine_single_candidate_manifest_and_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = _make_minimal_project(root)
            b_pub = _make_build_dir(
                root,
                "build_public_unified",
                ["CONFIG_FG_ENABLE_BLE_RX=y", "CONFIG_FG_LAB_TX_ENABLE=y"],
                app_bytes=b"app-public-unified",
                part_bytes=b"shared-part-table",
            )
            b_rx = _make_build_dir(
                root,
                "build_rx_only",
                ["CONFIG_FG_ENABLE_BLE_RX=y", "# CONFIG_FG_LAB_TX_ENABLE is not set"],
                app_bytes=b"app-rx-only",
                part_bytes=b"shared-part-table",
            )
            pkg.write_build_provenance(b_pub, profile="public_unified", project_dir=proj, repo_root=ROOT)
            pkg.write_build_provenance(b_rx, profile="rx_only", project_dir=proj, repo_root=ROOT)

            stage_pub = root / "stage_pub"
            stage_rx = root / "stage_rx"
            pkg.package_rc1_release(
                b_pub, stage_pub, expected_profile="public_unified",
                require_provenance=True, partitions_csv_path=proj / "partitions.csv", repo_root=ROOT,
            )
            pkg.package_rc1_release(
                b_rx, stage_rx, expected_profile="rx_only",
                require_provenance=True, partitions_csv_path=proj / "partitions.csv", repo_root=ROOT,
            )

            fap = root / "flippergotchi.fap"
            fap.write_bytes(b"public-release-fap-bytes")
            fap_prov = root / "fap_build_provenance.json"
            pkg.write_fap_build_provenance(
                fap, out_path=fap_prov, fap_profile="public_release", repo_root=ROOT,
            )

            cand_dir = root / "candidate"
            rc = pkg.main(
                [
                    "--combine-manifest",
                    "--profile-manifest", str(stage_pub / "manifest.json"),
                    "--profile-manifest", str(stage_rx / "manifest.json"),
                    "--fap", str(fap),
                    "--fap-provenance", str(fap_prov),
                    "--out-dir", str(cand_dir),
                    "--require-build-provenance",
                ]
            )
            self.assertEqual(rc, 0)
            cand = json.loads((cand_dir / "candidate_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(cand["schema_version"], pkg.CANDIDATE_MANIFEST_SCHEMA_VERSION)
            self.assertEqual(cand["primary_profile"], "public_unified")
            self.assertEqual(sorted(cand["s3_profiles"].keys()), ["public_unified", "rx_only"])
            self.assertTrue(cand["provenance"]["all_artifacts_same_commit"])
            self.assertTrue(cand["provenance"]["build_matches_packaging_head"])
            self.assertEqual(len(cand["flipper_fap"]), 1)
            self.assertEqual(cand["flipper_fap"][0]["fap_profile"], "public_release")
            self.assertEqual(cand["flipper_fap"][0]["sdk"]["api_version"], pkg.PINNED_FLIPPER_API_VERSION)
            self.assertEqual(cand["boot_policies"]["public_unified"]["boot_state"], "disarmed")
            self.assertEqual(cand["boot_policies"]["rx_only"]["boot_state"], "compile_time_rx_only")
            self.assertEqual(cand["power_policy"]["policy_id"], "fg-s3-low-power-std-lab-v1")
            self.assertEqual(cand["notices_and_sbom"]["sbom_path"], "docs/sbom_rc1.spdx.json")

            # Verify every SHA256SUMS.txt entry matches staged files in candidate dir.
            sums = (cand_dir / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
            self.assertGreaterEqual(len(sums), 9)
            for line in sums:
                digest, rel = line.split("  ", 1)
                self.assertEqual(pkg.sha256_file(cand_dir / rel), digest)

            # Guard 1: Reject private_lab in public candidate manifest.
            b_lab = _make_build_dir(
                root,
                "build_private_lab",
                [
                    "CONFIG_FG_ENABLE_BLE_RX=y",
                    "CONFIG_FG_LAB_TX_ENABLE=y",
                    "CONFIG_FG_LAB_SDR_TX_ENABLE=y",
                    "CONFIG_FG_LAB_TX_AUTO_ARM=y",
                ],
                part_bytes=b"shared-part-table",
            )
            pkg.write_build_provenance(b_lab, profile="private_lab", project_dir=proj, repo_root=ROOT)
            stage_lab = root / "stage_lab"
            pkg.package_rc1_release(
                b_lab, stage_lab, expected_profile="private_lab",
                require_provenance=True, partitions_csv_path=proj / "partitions.csv", repo_root=ROOT,
            )
            with self.assertRaises(ValueError) as ctx_lab:
                pkg.package_candidate_manifest(
                    [stage_pub / "manifest.json", stage_lab / "manifest.json"],
                    root / "cand_lab_fail",
                    fap_entries=[(fap, fap_prov)],
                    require_build_provenance=True,
                )
            self.assertIn("private_lab", str(ctx_lab.exception))

            # Guard 2: Reject mixed source commit between S3 and FAP.
            bad_fap_prov = root / "fap_bad_commit.json"
            bad_fap_data = json.loads(fap_prov.read_text(encoding="utf-8"))
            bad_fap_data["build_git_commit"] = "a" * 40
            bad_fap_prov.write_text(json.dumps(bad_fap_data), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx_mix:
                pkg.package_candidate_manifest(
                    [stage_pub / "manifest.json"],
                    root / "cand_mix_fail",
                    fap_entries=[(fap, bad_fap_prov)],
                    require_build_provenance=True,
                )
            self.assertIn("mixed source commits", str(ctx_mix.exception))

            # Guard 3: Reject mismatched partition-table.bin across profiles.
            b_rx_diff_pt = _make_build_dir(
                root,
                "build_rx_only_diff",
                ["CONFIG_FG_ENABLE_BLE_RX=y", "# CONFIG_FG_LAB_TX_ENABLE is not set"],
                part_bytes=b"different-part-table",
            )
            pkg.write_build_provenance(b_rx_diff_pt, profile="rx_only", project_dir=proj, repo_root=ROOT)
            stage_rx_diff = root / "stage_rx_diff"
            pkg.package_rc1_release(
                b_rx_diff_pt, stage_rx_diff, expected_profile="rx_only",
                require_provenance=True, partitions_csv_path=proj / "partitions.csv", repo_root=ROOT,
            )
            with self.assertRaises(ValueError) as ctx_pt:
                pkg.package_candidate_manifest(
                    [stage_pub / "manifest.json", stage_rx_diff / "manifest.json"],
                    root / "cand_pt_fail",
                    require_build_provenance=True,
                )
            self.assertIn("partition-table.bin mismatch", str(ctx_pt.exception))

    def test_ci_workflow_pins_sdk_versions_and_prebuild_checks(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
        # Exact toolchain pins matching package_rc1_release.py constants.
        self.assertIn(pkg.PINNED_ESP_IDF_COMMIT, wf)
        self.assertIn("v6.1.1@sha256:2b4f966c37eaedc19542b0637a5f850b2eff9478d8e858192aa0073d92c2dc91", wf)
        self.assertIn(f'PINNED_UFBT_VERSION: "{pkg.PINNED_UFBT_VERSION}"', wf)
        self.assertIn(f'PINNED_FLIPPER_SDK_VERSION: "{pkg.PINNED_FLIPPER_SDK_VERSION}"', wf)
        self.assertIn(f'PINNED_FLIPPER_API_VERSION: "{pkg.PINNED_FLIPPER_API_VERSION}"', wf)
        self.assertIn(pkg.PINNED_FLIPPER_SDK_SHA256, wf)
        # No floating Flipper channels.
        self.assertNotIn("sdk-channel: dev", wf)
        self.assertNotIn("sdk-channel: release", wf)
        # Pre-build checks, provenance recording, and single combined candidate manifest wired.
        self.assertIn("--check-inputs", wf)
        self.assertIn("--require-uninitialized-vendor", wf)
        self.assertIn("--write-build-provenance", wf)
        self.assertIn("--write-fap-provenance", wf)
        self.assertIn("--combine-manifest", wf)
        self.assertIn("submodules: false", wf)
        # GitHub Actions disallows the env context inside job-level name fields.
        for line in wf.splitlines():
            if line.startswith("    name:"):
                self.assertNotIn("${{ env.", line, f"invalid env context in job name: {line}")

    def test_build_unified_s3_ps1_has_prebuild_and_provenance_guards(self) -> None:
        ps1 = (ROOT / "tools" / "build_unified_s3.ps1").read_text(encoding="utf-8")
        self.assertIn("partitions.csv", ps1)
        self.assertIn("ls-files --error-unmatch", ps1)
        self.assertIn("--write-build-provenance", ps1)
        self.assertIn("Mixed-profile build dir", ps1)
        self.assertIn(pkg.PINNED_ESP_IDF_COMMIT, ps1)
        self.assertIn("CheckInputsOnly", ps1)


if __name__ == "__main__":
    unittest.main()
