# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for tools/test_unified_r2.py and unified R2 firmware guards."""

from __future__ import annotations

import importlib.util
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("unified_r2_driver", ROOT / "tools" / "test_unified_r2.py")
assert _SPEC is not None and _SPEC.loader is not None
r2 = importlib.util.module_from_spec(_SPEC)
sys.modules["unified_r2_driver"] = r2
_SPEC.loader.exec_module(r2)

_PKG_SPEC = importlib.util.spec_from_file_location(
    "pkg_unified_s3_bundle", ROOT / "tools" / "package_unified_s3_flash_bundle.py"
)
assert _PKG_SPEC is not None and _PKG_SPEC.loader is not None
pkg = importlib.util.module_from_spec(_PKG_SPEC)
sys.modules["pkg_unified_s3_bundle"] = pkg
_PKG_SPEC.loader.exec_module(pkg)


def _passing_records() -> list[tuple[str, dict]]:
    return [
        ("UINFO", {"fw": "unified-r2-1", "target": "esp32s3", "rx_only": 1, "boot_id": "deadbeef"}),
        (
            "UMEM",
            {
                "iram_margin": 110000,
                "data_margin": 90000,
                "bss_margin": 60000,
                "heap_int_free": 180000,
                "guard_ok": 1,
            },
        ),
        ("ULEASE_TEST", {"ok": 1, "sdr_blocked": 1, "wrong_rel_blocked": 1, "owner": "IDLE"}),
        (
            "UWIFI",
            {"ok": 1, "channel": 6, "frames": 42, "mgmt": 30, "guard_ok": 1},
        ),
        (
            "USDR",
            {
                "ok": 1,
                "freq": 2437,
                "samples": 4096,
                "crc32": "1234abcd",
                "i_var": 12.5,
                "q_var": 11.8,
                "sentinel_hits": 0,
                "guard_ok": 1,
            },
        ),
        ("UCYCLE", {"ok": 1, "order": "wifi_first", "guard_ok": 1}),
        ("UCYCLE", {"ok": 1, "order": "sdr_first", "guard_ok": 1}),
        ("UINFO", {"fw": "unified-r2-1", "target": "esp32s3", "rx_only": 1, "boot_id": "deadbeef"}),
        (
            "UMEM",
            {
                "iram_margin": 110000,
                "data_margin": 90000,
                "bss_margin": 60000,
                "heap_int_free": 179800,
                "guard_ok": 1,
            },
        ),
        ("USTATUS", {"owner": "IDLE", "guard_ok": 1}),
    ]


class TestUnifiedR2Parser(unittest.TestCase):
    def test_parse_kv_line_types(self) -> None:
        parsed = r2.parse_kv_line(
            "USDR ok=1 freq=2437 crc32=0a1b2c3d power_mean=15.25 gain_mode=auto bss_end=0x3fc91000"
        )
        assert parsed is not None
        cmd, fields = parsed
        self.assertEqual(cmd, "USDR")
        self.assertEqual(fields["ok"], 1)
        self.assertEqual(fields["freq"], 2437)
        self.assertEqual(fields["crc32"], "0a1b2c3d")
        self.assertAlmostEqual(fields["power_mean"], 15.25)
        self.assertEqual(fields["gain_mode"], "auto")
        self.assertEqual(fields["bss_end"], "0x3fc91000")

    def test_parse_ignores_boot_noise(self) -> None:
        self.assertIsNone(r2.parse_kv_line("rst:0x1 (POWERON),boot:0x8"))
        self.assertIsNone(r2.parse_kv_line(""))

    def test_evaluate_passing_session(self) -> None:
        res = r2.evaluate_r2_session(_passing_records())
        self.assertTrue(res.passed, res.failures)
        self.assertEqual(res.boot_ids, ["deadbeef"])
        self.assertEqual(res.heap_int_delta, -200)

    def test_evaluate_detects_unplanned_reboot(self) -> None:
        recs = _passing_records()
        recs[7] = ("UINFO", {"fw": "unified-r2-1", "target": "esp32s3", "rx_only": 1, "boot_id": "cafebabe"})
        res = r2.evaluate_r2_session(recs)
        self.assertFalse(res.passed)
        self.assertFalse(res.checks["no_unplanned_reboot"])

    def test_evaluate_detects_guard_failure(self) -> None:
        recs = _passing_records()
        recs[3] = ("UWIFI", {"ok": 1, "channel": 6, "frames": 10, "guard_ok": 0})
        res = r2.evaluate_r2_session(recs)
        self.assertFalse(res.passed)
        self.assertFalse(res.checks["wifi_all_ok"])

    def test_evaluate_detects_sdr_sentinel_left(self) -> None:
        recs = _passing_records()
        recs[4] = (
            "USDR",
            {"ok": 1, "i_var": 5.0, "q_var": 5.0, "sentinel_hits": 2, "guard_ok": 1},
        )
        res = r2.evaluate_r2_session(recs)
        self.assertFalse(res.passed)
        self.assertFalse(res.checks["sdr_all_ok"])

    def test_evaluate_detects_negative_linker_margin(self) -> None:
        recs = _passing_records()
        recs[1] = (
            "UMEM",
            {"iram_margin": 100, "data_margin": 100, "bss_margin": -16, "heap_int_free": 1000, "guard_ok": 1},
        )
        res = r2.evaluate_r2_session(recs)
        self.assertFalse(res.passed)
        self.assertFalse(res.checks["mem_guard_ok"])

    def test_evaluate_detects_stuck_constant_iq(self) -> None:
        recs = _passing_records()
        recs[4] = (
            "USDR",
            {"ok": 1, "i_var": 0.0, "q_var": 0.0, "sentinel_hits": 0, "guard_ok": 1},
        )
        res = r2.evaluate_r2_session(recs)
        self.assertFalse(res.passed)
        self.assertFalse(res.checks["sdr_nonzero_variance"])


class TestUnifiedR2StaticGuards(unittest.TestCase):
    def test_radio_guard_ld_has_all_assertions(self) -> None:
        ld = (
            ROOT / "firmware" / "esp32_firmware" / "unified" / "components" / "sdr_rx" / "radio_guard.ld"
        ).read_text(encoding="utf-8")
        self.assertIn("_iram_end <= 0x403a0000", ld)
        self.assertIn("_data_end <= 0x3fcb0000", ld)
        self.assertIn("_bss_end <= 0x3fcb0000", ld)

    def test_no_tx_symbols_in_unified_sources(self) -> None:
        unified = ROOT / "firmware" / "esp32_firmware" / "unified"
        # Raw 802.11 injection and upstream ungated esp_sdr_dac_*/esp_sdr_tx_* remain strictly forbidden.
        always_forbidden = (
            "esp_wifi_80211_tx",
            "esp_sdr_dac_",
            "esp_sdr_tx_",
        )
        # Standard public-IDF connect/adv APIs are allowed ONLY under CONFIG_FG_LAB_TX_ENABLE
        # and gated by fg_tx_gate_check().
        lab_only = ("esp_wifi_connect", "ble_gap_adv_start")
        # Low-level SDR DAC TX ROM helpers are allowed ONLY under CONFIG_FG_LAB_SDR_TX_ENABLE
        # and gated by fg_tx_gate_check(FG_TX_SCOPE_SDR_TX).
        sdr_tx_only = ("force_tx_gain", "rom_pbus_xpd_tx_on")
        for path in unified.rglob("*.c"):
            text = path.read_text(encoding="utf-8")
            for sym in always_forbidden:
                self.assertNotIn(sym, text, f"forbidden TX symbol {sym} found in {path}")
            for sym in lab_only:
                if sym in text:
                    self.assertIn(
                        "CONFIG_FG_LAB_TX_ENABLE",
                        text,
                        f"{sym} in {path} must be guarded by CONFIG_FG_LAB_TX_ENABLE",
                    )
                    self.assertIn(
                        "fg_tx_gate_check(",
                        text,
                        f"{sym} in {path} must be gated by fg_tx_gate_check()",
                    )
            for sym in sdr_tx_only:
                if sym in text:
                    self.assertEqual(path.name, "sdr_tx.c", f"{sym} only allowed in sdr_tx.c, found in {path}")
                    self.assertIn(
                        "CONFIG_FG_LAB_SDR_TX_ENABLE",
                        text,
                        f"{sym} in {path} must be guarded by CONFIG_FG_LAB_SDR_TX_ENABLE",
                    )
                    self.assertIn(
                        "fg_tx_gate_check(FG_TX_SCOPE_SDR_TX)",
                        text,
                        f"{sym} in {path} must be gated by fg_tx_gate_check(FG_TX_SCOPE_SDR_TX)",
                    )

    def test_flipper_compat_protocol_strings(self) -> None:
        fc = (
            ROOT
            / "firmware"
            / "esp32_firmware"
            / "unified"
            / "components"
            / "flipper_compat"
            / "flipper_compat.c"
        ).read_text(encoding="utf-8")
        for needle in (
            "FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:0 LTE_RX:0 FLAGS:CSI,SDR",
            "FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE",
            "FGRADIO MODE:%s STATE:READY",
            "FGRADIO ERR MODE_UNSUPPORTED",
            "FGRADIO DONE STATUS:OK",
            "FGSDR CONFIG FREQ:",
            "FGSDR SPECTRUM SEQ:",
            "FGSDR POWER MEAN:",
            "FGSDR SNAPSHOT SAMPLES:",
            "FGPKT_SUM CH:%u MGMT:",
            "UNIQUE_TX:",
            "UNIQUE_RX:",
            "RSSI_MIN:",
            "RSSI_MAX:",
            "RSSI_MEAN:",
            "ESSID: %s",
            "[CH:%u] %s %d",
            "sniffbeacon",
            "scanall",
            "sniffraw -serial",
            "channel -s ",
            "stopscan",
        ):
            self.assertIn(needle, fc, f"missing Flipper compat token: {needle}")

    def test_stage_s3_bundle_layout_and_checksums(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            bdir = root / "build"
            (bdir / "bootloader").mkdir(parents=True)
            (bdir / "partition_table").mkdir(parents=True)
            (bdir / "bootloader" / "bootloader.bin").write_bytes(b"BOOT")
            (bdir / "partition_table" / "partition-table.bin").write_bytes(b"PART")
            (bdir / "unified_r2.bin").write_bytes(b"APPIMAGE")
            (bdir / "flash_args").write_text(
                "--flash-mode dio --flash-freq 80m --flash-size 4MB\n"
                "0x0 bootloader/bootloader.bin\n"
                "0x8000 partition_table/partition-table.bin\n"
                "0x10000 unified_r2.bin\n",
                encoding="utf-8",
            )
            out = root / "out"
            meta = pkg.stage_s3_bundle(bdir, out, "Test Bundle", "unified_r2.bin")
            self.assertEqual((out / "bootloader.bin").read_bytes(), b"BOOT")
            self.assertEqual((out / "partitions.bin").read_bytes(), b"PART")
            self.assertEqual((out / "Firmware.bin").read_bytes(), b"APPIMAGE")
            readme = (out / "README.txt").read_text(encoding="utf-8")
            self.assertIn("0x0", readme)
            self.assertIn("0x8000", readme)
            self.assertIn("0x10000", readme)
            self.assertIn(str(meta["Firmware.bin"]["sha256"]), readme)

    def test_fault_diag_rtc_noinit_panic_and_rom_reset_contract(self) -> None:
        unified = ROOT / "firmware" / "esp32_firmware" / "unified"
        safety_cmake = (unified / "components" / "safety" / "CMakeLists.txt").read_text(encoding="utf-8")
        self.assertIn("-Wl,--wrap=esp_panic_handler", safety_cmake)

        diag_h = (unified / "components" / "safety" / "include" / "fg_fault_diag.h").read_text(encoding="utf-8")
        diag_c = (unified / "components" / "safety" / "fg_fault_diag.c").read_text(encoding="utf-8")
        app_c = (unified / "main" / "app_main.c").read_text(encoding="utf-8")

        for needle in ("rom_rst0", "rom_rst1", "prev_panic_seen", "prev_panic_pc", "prev_panic_exccause"):
            self.assertIn(needle, diag_h)
        for needle in (
            "RTC_NOINIT_ATTR",
            "esp_rom_get_reset_reason(0)",
            "esp_rom_get_reset_reason(1)",
            "__wrap_esp_panic_handler",
            "__real_esp_panic_handler",
        ):
            self.assertIn(needle, diag_c)
        for needle in (
            "rom_rst0=0x%02x rom_rst1=0x%02x",
            "prev_panic_pc=0x%08",
            "prev_panic_exccause=0x%02",
            "rx_desc_drops=",
            'strcmp(line, "UPANIC") == 0',
        ):
            self.assertIn(needle, app_c)

    def test_wifi_rx_dma_desc_underflow_guard_contract(self) -> None:
        unified = ROOT / "firmware" / "esp32_firmware" / "unified"
        wifi_cmake = (unified / "components" / "wifi_rx" / "CMakeLists.txt").read_text(encoding="utf-8")
        self.assertIn("-Wl,--wrap=wdev_funcs_init", wifi_cmake)

        wifi_c = (unified / "components" / "wifi_rx" / "wifi_rx.c").read_text(encoding="utf-8")
        for needle in (
            "__wrap_wdev_funcs_init",
            "__real_wdev_funcs_init",
            "fg_guarded_process_rx_suc_data",
            "wDev_ProcessRxSucData",
            "wDev_DiscardFrame",
            "FG_WDEV_PROCESS_RX_SUC_OFFSET",
            "wifi_rx_get_desc_guard_stats",
        ):
            self.assertIn(needle, wifi_c)

        # Verify parser accepts extended UINFO telemetry cleanly (normal and post-panic).
        uinfo_normal = (
            "UINFO fw=unified-rc1-2 profile=public_unified target=esp32s3 idf=v6.1.1 rx_only=0 "
            "lab_tx=1 sdr_tx=0 auto_tx=0 baud=115200 iq_tx=usb_jtag console=usb_jtag usb_jtag=1 "
            "boot_reason=USB rom_rst0=0x15 rom_rst1=0x15 boot_id=fb88ce64 uptime_ms=1260106 "
            "stage=idle rf_uncertain=0 teardown_faults=0 rx_desc_drops=1 "
            "prev_fault_svc=none prev_fault_stage=none prev_fault_uptime_ms=0 prev_fault_lease=0"
        )
        parsed = r2.parse_kv_line(uinfo_normal)
        assert parsed is not None
        cmd, fields = parsed
        self.assertEqual(cmd, "UINFO")
        self.assertEqual(fields["rom_rst0"], "0x15")
        self.assertEqual(fields["rom_rst1"], "0x15")
        self.assertEqual(fields["rx_desc_drops"], 1)

        uinfo_panic = (
            uinfo_normal
            + " prev_panic_seen=2 prev_panic_core=0 prev_panic_pseudo=0 "
            "prev_panic_exccause=0x1d prev_panic_pc=0x40383612 "
            "prev_panic_excvaddr=0xfffffec0 prev_panic_a0=0x40383506"
        )
        parsed_p = r2.parse_kv_line(uinfo_panic)
        assert parsed_p is not None
        _, pfields = parsed_p
        self.assertEqual(pfields["prev_panic_seen"], 2)
        self.assertEqual(pfields["prev_panic_exccause"], "0x1d")
        self.assertEqual(pfields["prev_panic_pc"], "0x40383612")
        self.assertEqual(pfields["prev_panic_excvaddr"], "0xfffffec0")


if __name__ == "__main__":
    unittest.main()
