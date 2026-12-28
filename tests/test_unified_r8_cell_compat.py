# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline contract and safety-guard tests for fgcell / CELL_SUM / CELL_SELFTEST (r8-3)."""

from __future__ import annotations

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
UNIFIED = ROOT / "firmware" / "esp32_firmware" / "unified"

FORBIDDEN_TX_SUBSTRINGS = (
    "esp_wifi_80211_tx",
    "esp_sdr_dac_",
    "esp_sdr_tx_",
)
SDR_TX_ONLY_SUBSTRINGS = (
    "force_tx_gain",
    "rom_pbus_xpd_tx_on",
)
MUTABLE_STATIC_ARRAY_RE = re.compile(
    r"static\s+(?!const\b)(?:float|double|uint32_t|int32_t|uint16_t|int16_t|uint8_t|int8_t)\s+\w+\s*\["
)


class TestR8CellCompatContract(unittest.TestCase):
    def test_flipper_compat_callbacks_and_wire_format(self) -> None:
        fc_h = (UNIFIED / "components" / "flipper_compat" / "include" / "flipper_compat.h").read_text(encoding="utf-8")
        fc_c = (UNIFIED / "components" / "flipper_compat" / "flipper_compat.c").read_text(encoding="utf-8")
        main_c = (UNIFIED / "main" / "app_main.c").read_text(encoding="utf-8")

        self.assertIn("cell_scan_fn", fc_h)
        self.assertIn("cell_selftest_fn", fc_h)
        self.assertIn('strncmp(line, "fgcell", 6)', fc_c)
        self.assertIn("CELL_SUM RAT:%s FREQ:%", fc_c)
        self.assertIn("DET:%d PCI:%", fc_c)
        self.assertIn("SF:%", fc_c)
        self.assertIn("PAPR_X10:%", fc_c)
        self.assertIn("CORR_X1000:%", fc_c)
        self.assertIn("BURSTS:%", fc_c)
        self.assertIn("CELL_SELFTEST LTE_PSS:%d LTE_CELL:%d LTE_MIB:%d", fc_c)
        self.assertIn("NR_SYNC:%d NR_MIB:%d OK:%d", fc_c)
        # Preserve existing capability and legacy mode rejection strings.
        self.assertIn("FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE", fc_c)
        self.assertIn("FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:0 LTE_RX:0 FLAGS:CSI,SDR", fc_c)
        self.assertIn("FGRADIO ERR MODE_UNSUPPORTED", fc_c)

        self.assertIn('#define FW_VERSION "unified-rc1-2"', main_c)
        self.assertIn("fc_cell_scan_bridge", main_c)
        self.assertIn("fc_cell_selftest_bridge", main_c)

    def test_safety_guards_intact(self) -> None:
        for path in UNIFIED.rglob("*.c"):
            txt = path.read_text(encoding="utf-8")
            for sym in FORBIDDEN_TX_SUBSTRINGS:
                self.assertNotIn(sym, txt, f"forbidden TX substring {sym} in {path}")
            for sym in SDR_TX_ONLY_SUBSTRINGS:
                if sym in txt:
                    self.assertEqual(path.name, "sdr_tx.c", f"{sym} only allowed in sdr_tx.c, found in {path}")
                    self.assertIn("CONFIG_FG_LAB_SDR_TX_ENABLE", txt)
                    self.assertIn("fg_tx_gate_check(FG_TX_SCOPE_SDR_TX)", txt)
        for comp in ("cell_pss", "nr_sync"):
            for path in (UNIFIED / "components" / comp).glob("*.c"):
                self.assertIsNone(
                    MUTABLE_STATIC_ARRAY_RE.search(path.read_text(encoding="utf-8")),
                    f"mutable static array in {path.name}",
                )


if __name__ == "__main__":
    unittest.main()
