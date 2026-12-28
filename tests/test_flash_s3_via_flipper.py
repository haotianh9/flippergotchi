# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for tools/flash_s3_via_flipper.py and push_unified_s3_to_flipper.py."""

from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import flash_s3_via_flipper as fs3  # noqa: E402
import package_unified_s3_flash_bundle as pkg_s3  # noqa: E402
import push_unified_s3_to_flipper as push_s3  # noqa: E402


class _FakeStorage:
    def __init__(self, listing: str = "") -> None:
        self.commands: list[str] = []
        self.sent: list[tuple[str, str]] = []
        self.removed: list[str] = []
        self.listing = listing

    def send_and_wait_prompt(self, cmd: str) -> str:
        text = cmd.strip()
        self.commands.append(text)
        if text.startswith("storage list"):
            return self.listing
        return "OK"

    def mkdir(self, path: str) -> None:
        pass

    def remove(self, path: str) -> None:
        self.removed.append(path)

    def send_file(self, local_path: str, remote_path: str) -> None:
        self.sent.append((local_path, remote_path))

    def hash_local(self, local_path: str) -> str:
        return f"md5_{Path(local_path).name}"

    def hash_flipper(self, remote_path: str) -> str:
        return f"md5_{Path(remote_path).name}"


class FlashS3ViaFlipperTest(unittest.TestCase):
    def test_build_esptool_cmd_app_only_and_full(self) -> None:
        b = Path("/bundle")
        app_cmd = fs3.build_esptool_cmd("COM6", 115200, "app-only", b, python_exe="py")
        self.assertEqual(app_cmd[:6], ["py", "-m", "esptool", "--chip", "esp32s3", "-p"])
        self.assertIn("--before", app_cmd)
        self.assertIn("no-reset", app_cmd)
        self.assertIn("--after", app_cmd)
        self.assertIn("watchdog-reset", app_cmd)
        self.assertEqual(app_cmd[-2:], ["0x10000", str(b / "Firmware.bin")])

        clear_cmd = fs3.build_clear_force_dl_cmd("COM6", after="watchdog-reset", no_stub=False, python_exe="py")
        self.assertEqual(
            clear_cmd,
            [
                "py", "-m", "esptool", "--chip", "esp32s3", "-p", "COM6", "-b", "115200",
                "--before", "no-reset", "--after", "watchdog-reset",
                "write-mem", "0x6000812C", "0x0", "0x1",
            ],
        )

        full_cmd = fs3.build_esptool_cmd("COM6", 115200, "full", b, python_exe="py")
        self.assertEqual(
            full_cmd[-6:],
            [
                "0x0",
                str(b / "bootloader.bin"),
                "0x8000",
                str(b / "partitions.bin"),
                "0x10000",
                str(b / "Firmware.bin"),
            ],
        )

    def test_ch343_guardrail_refuses_without_override(self) -> None:
        fake_port = types.SimpleNamespace(device="COM9", vid=0x1A86, pid=0x55D3, hwid="USB VID:PID=1A86:55D3")
        with mock.patch.object(fs3, "detect_ch343_ports", return_value=["COM9"]):
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "Firmware.bin").write_bytes(b"x")
                with self.assertRaises(SystemExit) as ctx:
                    fs3.main(["--bundle-dir", tmp])
                self.assertIn("CH343", str(ctx.exception))
                self.assertIn("Unplug", str(ctx.exception))
        self.assertEqual(fs3.detect_ch343_ports([fake_port]), ["COM9"])

    def test_dry_run_skips_serial_ports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Firmware.bin").write_bytes(b"x")
            rc = fs3.main(["--dry-run", "--bundle-dir", tmp])
            self.assertEqual(rc, 0)
            rc2 = fs3.main(["--dry-run", "--method", "esp-flasher", "--flash-wait", "210"])
            self.assertEqual(rc2, 0)
        self.assertEqual(fs3.parse_args(["--method", "esp-flasher"]).flash_wait, 180.0)
        self.assertEqual(fs3.parse_args(["--method", "esp-flasher", "--flash-wait", "210"]).flash_wait, 210.0)

    def test_mocked_bridge_flow_and_power_cycle(self) -> None:
        st = _FakeStorage()
        seen_cmds: list[list[str]] = []
        seen_bauds: dict[str, int] = {}

        def fake_runner(
            cmd: list[str],
            check: bool = False,
            capture_output: bool = False,
            text: bool = False,
        ) -> types.SimpleNamespace:
            seen_cmds.append(cmd)
            if "write-mem" in cmd:
                # Simulate real S3 disconnect noise: rc=2 with 'E' (0x45) after watchdog reset!
                return types.SimpleNamespace(
                    returncode=2,
                    stdout="Wrote 0x00000000 with mask 0x00000001 to 0x6000812c.\nHard resetting with a watchdog...\n",
                    stderr="Invalid head of packet (0x45)\n",
                )
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        def fake_bootloader(port: str, baud: int = 115200) -> str:
            seen_bauds["bootloader"] = baud
            return "UBOOTLOADER ok=1\nwaiting for download"

        def fake_verify(port: str, baud: int = 115200) -> dict[str, bool]:
            seen_bauds["verify"] = baud
            return {"uinfo_ok": True, "fgcap_ok": True}

        reopened: list[_FakeStorage] = []

        def fake_reopen() -> _FakeStorage:
            nxt = _FakeStorage()
            reopened.append(nxt)
            return nxt

        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(tmp)
            (bdir / "Firmware.bin").write_bytes(b"fw")
            res = fs3.run_bridge_flash(
                st,
                baud=230400,
                mode="app-only",
                bundle_dir=bdir,
                verify=True,
                runner=fake_runner,
                cdc1_wait_fn=lambda: "COM6",
                bootloader_fn=fake_bootloader,
                verify_fn=fake_verify,
                sleep_fn=lambda s: None,
                reopen_storage_fn=fake_reopen,
            )

        self.assertTrue(res["bootloader_seen"])
        self.assertEqual(res["clear_dl_rc"], 2)  # tolerated because Wrote 0x00000000 / Hard resetting seen
        self.assertEqual(res["esptool_rc"], 0)
        self.assertEqual(res["reset_path"], "watchdog-reset")
        self.assertTrue(res["verify"]["uinfo_ok"])
        # Order: (1) write-flash --after no-reset FIRST, (2) write-mem 0x6000812C --after watchdog-reset (no --no-stub).
        self.assertEqual(len(seen_cmds), 2)
        self.assertIn("write-flash", seen_cmds[0])
        self.assertIn("no-reset", seen_cmds[0])
        self.assertIn("230400", seen_cmds[0])
        self.assertIn("write-mem", seen_cmds[1])
        self.assertIn("0x6000812C", seen_cmds[1])
        self.assertIn("watchdog-reset", seen_cmds[1])
        self.assertNotIn("--no-stub", seen_cmds[1])
        # Console, bootloader trigger, and post-flash verify stay at 115200; esptool gets 230400.
        self.assertEqual(seen_bauds["bootloader"], 115200)
        self.assertEqual(seen_bauds["verify"], 115200)
        # Only 2 reopens needed now (bridge open + final loader close) because verify stays on CDC1!
        self.assertEqual(len(reopened), 2)
        all_cmds = st.commands + [c for s in reopened for c in s.commands]
        self.assertIn(f'loader open "{fs3.FAP_PATH}" bridge=1,baud=115200', all_cmds)
        self.assertNotIn(f'loader open "{fs3.FAP_PATH}" bridge=1,baud=230400', all_cmds)
        self.assertNotIn("power 5v 0", all_cmds)
        self.assertIs(res["final_storage"], reopened[-1])

    def test_esp_flasher_flow_two_level_picker_and_reopen(self) -> None:
        parent_list = (
            "[D] flippergotchi_s3_espsdr\n"
            "[D] flippergotchi_s3_unified\n"
            "[F] notes.txt 120b\n"
        )
        bundle_list = (
            "[F] README.txt 1288b\n"
            "[F] bootloader.bin 18832b\n"
            "[F] partitions.bin 3072b\n"
            "[F] Firmware.bin 822016b\n"
        )

        class _TwoDirStorage(_FakeStorage):
            def send_and_wait_prompt(self, cmd: str) -> str:
                text = cmd.strip()
                self.commands.append(text)
                if text == f'storage list "{fs3.REMOTE_FLASHER_ROOT}"':
                    return parent_list
                if text == f'storage list "{fs3.REMOTE_BUNDLE_DIR}"':
                    return bundle_list
                return "OK"

        st = _TwoDirStorage()
        reopened: list[_TwoDirStorage] = []

        def fake_reopen() -> _TwoDirStorage:
            nxt = _TwoDirStorage()
            reopened.append(nxt)
            return nxt

        seen_wdt: list[list[str]] = []

        def fake_wdt_runner(
            cmd: list[str],
            check: bool = False,
            capture_output: bool = False,
            text: bool = False,
        ) -> types.SimpleNamespace:
            seen_wdt.append(cmd)
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        with mock.patch.object(fs3.time, "sleep", lambda s: None):
            res = fs3.run_esp_flasher_flow(
                st,
                mode="full",
                flash_wait_s=0.0,
                verify=True,
                runner=fake_wdt_runner,
                sleep_fn=lambda s: None,
                reopen_storage_fn=fake_reopen,
                cdc1_wait_fn=lambda: "COM6",
                verify_fn=lambda p, baud=115200: {"uinfo_ok": True, "fgcap_ok": True},
            )

        # 2 reopens around ESPBoot + 2 reopens around WDT clear & verify bridge.
        self.assertEqual(len(reopened), 4)
        self.assertEqual(len(seen_wdt), 1)
        self.assertIn("write-mem", seen_wdt[0])
        self.assertIn("watchdog-reset", seen_wdt[0])
        self.assertEqual(res["clear_dl_rc"], 0)
        # Dir index 1 (flippergotchi_s3_unified after espsdr); README.txt filtered out of .bin list!
        self.assertEqual(res["selected_indices"]["bootloader.bin"], (1, 0))
        self.assertEqual(res["selected_indices"]["partitions.bin"], (1, 1))
        self.assertEqual(res["selected_indices"]["Firmware.bin"], (1, 2))
        self.assertTrue(res["verify"]["uinfo_ok"])
        self.assertIs(res["final_storage"], reopened[-1])

    def test_esp_flasher_cursor_and_storage_list(self) -> None:
        listing = "[D] sub\n[F] Firmware.bin 822016b\n[F] README.txt 1288b\n[F] bootloader.bin 18832b\n[F] partitions.bin 3072b\n"
        entries = fs3.parse_storage_list(listing)
        self.assertEqual(entries, ["sub", "Firmware.bin", "README.txt", "bootloader.bin", "partitions.bin"])

        cur = fs3.CursorTracker(0)
        self.assertEqual(cur.move_to(0), [])
        self.assertEqual(cur.move_to(2), ["down", "down"])
        self.assertEqual(cur.move_to(3), ["down"])
        self.assertEqual(cur.move_to(6), ["down", "down", "down"])
        self.assertEqual(cur.move_to(9), ["down", "down", "down"])
        self.assertEqual(cur.move_to(0), ["up"] * 9)

        # Verify Browse map matches disassembly-verified 0xchocolate indices.
        self.assertEqual(
            (
                fs3.ESP_FLASHER_BROWSE["select_s3"],
                fs3.ESP_FLASHER_BROWSE["bootloader"],
                fs3.ESP_FLASHER_BROWSE["partitions"],
                fs3.ESP_FLASHER_BROWSE["firmware_a"],
                fs3.ESP_FLASHER_BROWSE["flash_fast"],
                fs3.ESP_FLASHER_BROWSE["flash_slow"],
            ),
            (0, 2, 3, 6, 8, 9),
        )

    def test_push_unified_s3_staging_and_legacy_cleanup(self) -> None:
        st = _FakeStorage()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fap = root / "flippergotchi.fap"
            fap.write_bytes(b"fap")
            bdir = root / "bundle"
            bdir.mkdir()
            for name in push_s3.EXPECTED_BUNDLE_FILES:
                (bdir / name).write_bytes(b"data")

            summary = push_s3.stage_to_storage(st, fap, bdir, clean_legacy_s2_root=True)
            self.assertEqual(len(summary["pushed_md5"]), 5)
            self.assertEqual(summary["removed_legacy_s2_root"], list(push_s3.LEGACY_S2_ROOT_FILES))
            self.assertEqual(len(st.sent), 5)

    def test_package_unified_s3_emits_manifest_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bdir = root / "b_unified_s3_r9_lab"
            (bdir / "bootloader").mkdir(parents=True)
            (bdir / "partition_table").mkdir(parents=True)
            (bdir / "config").mkdir(parents=True)
            (bdir / "bootloader" / "bootloader.bin").write_bytes(b"boot")
            (bdir / "partition_table" / "partition-table.bin").write_bytes(b"part")
            (bdir / "unified_r2.bin").write_bytes(b"app")
            (bdir / "config" / "sdkconfig.json").write_text(
                json.dumps(
                    {
                        "FG_ENABLE_BLE_RX": True,
                        "FG_LAB_TX_ENABLE": True,
                        "FG_LAB_SDR_TX_ENABLE": True,
                        "FG_LAB_TX_AUTO_ARM": True,
                    }
                ),
                encoding="utf-8",
            )
            app_main = root / "app_main.c"
            app_main.write_text('#define FW_VERSION "unified-rc1-0"\n', encoding="utf-8")
            fap = root / "flippergotchi.fap"
            fap.write_bytes(b"fap-bytes")
            out_dir = root / "bundle"

            pkg_s3.stage_s3_bundle(
                build_dir=bdir,
                out_dir=out_dir,
                title="Test Bundle",
                app_filename="unified_r2.bin",
                fap_path=fap,
                app_main_path=app_main,
            )
            manifest_path = out_dir / "manifest.json"
            self.assertTrue(manifest_path.exists())
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertIn("unified-rc1-0", data["firmware_version"])
            self.assertEqual(data["profile"], "private_lab")
            self.assertIn("git_head", data)
            self.assertIn("esp_sdr_pin", data)
            for fname, offset in (
                ("bootloader.bin", "0x0"),
                ("partitions.bin", "0x8000"),
                ("Firmware.bin", "0x10000"),
            ):
                self.assertEqual(data["files"][fname]["offset"], offset)
                self.assertIn("size", data["files"][fname])
                self.assertIn("sha256", data["files"][fname])
            self.assertEqual(data["flipper_fap"]["size"], len(b"fap-bytes"))
            self.assertIn("sha256", data["flipper_fap"])
            self.assertIn("provenance", data)
            self.assertEqual(data["provenance"]["build_git_commit"], "unrecorded")
            self.assertEqual(data["boot_policy"]["boot_state"], "auto_armed_bench_only")

    def test_package_unified_s3_dynamic_title_uninitialized_espsdr_and_mixed_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bdir = root / "build_public_unified"
            (bdir / "bootloader").mkdir(parents=True)
            (bdir / "partition_table").mkdir(parents=True)
            (bdir / "bootloader" / "bootloader.bin").write_bytes(b"boot")
            (bdir / "partition_table" / "partition-table.bin").write_bytes(b"part")
            (bdir / "unified_r2.bin").write_bytes(b"app")
            (bdir / "sdkconfig").write_text(
                "CONFIG_FG_ENABLE_BLE_RX=y\nCONFIG_FG_LAB_TX_ENABLE=y\n",
                encoding="utf-8",
            )
            app_main = root / "app_main.c"
            app_main.write_text('#define FW_VERSION "unified-rc1-0"\n', encoding="utf-8")
            out_dir = root / "bundle_pub"

            pkg_s3.stage_s3_bundle(
                build_dir=bdir,
                out_dir=out_dir,
                title=None,
                app_filename="unified_r2.bin",
                app_main_path=app_main,
                repo_root=root,
            )
            readme = (out_dir / "README.txt").read_text(encoding="utf-8")
            self.assertIn("PUBLIC UNIFIED — BOOTS DISARMED", readme)
            self.assertNotIn("Strictly receive-only", readme)
            manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["profile"], "public_unified")
            self.assertEqual(manifest["esp_sdr_pin"], "uninitialized")
            self.assertEqual(manifest["boot_policy"]["boot_state"], "disarmed")

            # Reject mismatched expected profile.
            with self.assertRaises(ValueError):
                pkg_s3.stage_s3_bundle(
                    build_dir=bdir,
                    out_dir=root / "bundle_mismatch",
                    profile="rx_only",
                    app_main_path=app_main,
                    repo_root=root,
                )

            # Reject missing provenance when strictly required.
            with self.assertRaises(ValueError):
                pkg_s3.stage_s3_bundle(
                    build_dir=bdir,
                    out_dir=root / "bundle_noprov",
                    require_provenance=True,
                    app_main_path=app_main,
                    repo_root=root,
                )


if __name__ == "__main__":
    unittest.main()
