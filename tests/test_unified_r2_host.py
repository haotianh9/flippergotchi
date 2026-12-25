"""Offline unit tests for tools/test_unified_r2.py and unified R2 firmware guards."""

from __future__ import annotations

import importlib.util
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("unified_r2_driver", ROOT / "tools" / "test_unified_r2.py")
assert _SPEC is not None and _SPEC.loader is not None
r2 = importlib.util.module_from_spec(_SPEC)
sys.modules["unified_r2_driver"] = r2
_SPEC.loader.exec_module(r2)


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
        forbidden = ("force_tx_gain", "rom_pbus_xpd_tx_on", "esp_wifi_80211_tx", "esp_sdr_dac_", "esp_sdr_tx_")
        for path in unified.rglob("*.c"):
            text = path.read_text(encoding="utf-8")
            for sym in forbidden:
                self.assertNotIn(sym, text, f"forbidden TX symbol {sym} found in {path}")


if __name__ == "__main__":
    unittest.main()
