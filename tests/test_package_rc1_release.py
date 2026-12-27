"""Offline unit tests for tools/package_rc1_release.py."""

from __future__ import annotations

import hashlib
import json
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
) -> Path:
    bdir = root / name
    (bdir / "bootloader").mkdir(parents=True)
    (bdir / "partition_table").mkdir(parents=True)
    (bdir / "bootloader" / "bootloader.bin").write_bytes(b"boot-bin")
    (bdir / "partition_table" / "partition-table.bin").write_bytes(b"part-bin")
    (bdir / "unified_r2.bin").write_bytes(b"app-bin-rc1")
    (bdir / "sdkconfig").write_text("\n".join(sdkconfig_lines) + "\n", encoding="utf-8")
    if include_map:
        (bdir / "unified_r2.map").write_text(
            "                0x3fc9d752                        _data_end = ABSOLUTE (.)\n"
            "                0x3fca2520                        _bss_end = ABSOLUTE (.)\n"
            "                0x40387d00                        _iram_end = ABSOLUTE (.)\n",
            encoding="utf-8",
        )
    return bdir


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
            self.assertFalse(m["tx_flags"]["lab_tx"])
            self.assertFalse(m["linker_margins"]["map_present"])
            self.assertIsNone(m["flipper_fap"])
            self.assertEqual(len((out_dir / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()), 3)


if __name__ == "__main__":
    unittest.main()
