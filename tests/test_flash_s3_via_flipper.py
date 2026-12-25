"""Offline unit tests for tools/flash_s3_via_flipper.py and push_unified_s3_to_flipper.py."""

from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import flash_s3_via_flipper as fs3  # noqa: E402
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
        self.assertEqual(app_cmd[-2:], ["0x10000", str(b / "Firmware.bin")])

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

    def test_mocked_bridge_flow_and_power_cycle(self) -> None:
        st = _FakeStorage()
        seen_cmds: list[list[str]] = []

        def fake_runner(cmd: list[str], check: bool = False) -> types.SimpleNamespace:
            seen_cmds.append(cmd)
            return types.SimpleNamespace(returncode=0)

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
                baud=115200,
                mode="app-only",
                bundle_dir=bdir,
                verify=True,
                runner=fake_runner,
                cdc1_wait_fn=lambda: "COM6",
                bootloader_fn=lambda p, baud=115200: "UBOOTLOADER ok=1\nwaiting for download",
                verify_fn=lambda p, baud=115200: {"uinfo_ok": True, "fgcap_ok": True},
                sleep_fn=lambda s: None,
                reopen_storage_fn=fake_reopen,
            )

        self.assertTrue(res["bootloader_seen"])
        self.assertEqual(res["esptool_rc"], 0)
        self.assertTrue(res["verify"]["uinfo_ok"])
        self.assertEqual(len(seen_cmds), 1)
        # Reopened after each single <-> dual CDC transition (open, close, verify-open, verify-close).
        self.assertEqual(len(reopened), 4)
        all_cmds = st.commands + [c for s in reopened for c in s.commands]
        self.assertIn("power 5v 0", all_cmds)
        self.assertIn("power 5v 1", all_cmds)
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


if __name__ == "__main__":
    unittest.main()
