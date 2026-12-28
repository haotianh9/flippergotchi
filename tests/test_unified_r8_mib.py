# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline contract, parity, and safety-guard tests for embedded LTE PBCH/MIB and BLE_SUM."""

from __future__ import annotations

import pathlib
import re
import unittest

from analysis import lte_mib_vectors

ROOT = pathlib.Path(__file__).resolve().parents[1]
UNIFIED = ROOT / "firmware" / "esp32_firmware" / "unified"
CELL_PSS = UNIFIED / "components" / "cell_pss"

FORBIDDEN_TX_SUBSTRINGS = (
    "esp_wifi_80211_tx",
    "esp_sdr_dac_",
    "esp_sdr_tx_",
)
SDR_TX_ONLY_SUBSTRINGS = (
    "force_tx_gain",
    "rom_pbus_xpd_tx_on",
)
STATIC_ARRAY_RE = re.compile(r"static\s+(?:float|double|uint32_t|int32_t|int16_t)\s+\w+\s*\[")


class TestR8LteMibContractAndParity(unittest.TestCase):
    def setUp(self) -> None:
        self.h = (CELL_PSS / "include" / "fg_lte_pss.h").read_text(encoding="utf-8")
        self.c = (CELL_PSS / "fg_lte_mib.c").read_text(encoding="utf-8")
        self.cmake = (CELL_PSS / "CMakeLists.txt").read_text(encoding="utf-8")

    def test_cmake_and_cleanroom_zero_static_arrays(self) -> None:
        self.assertIn('"fg_lte_mib.c"', self.cmake)
        self.assertIn("LicenseRef-MITNC-1.0", self.c)
        for name in ("fg_lte_pss.c", "fg_lte_sss.c", "fg_lte_mib.c"):
            txt = (CELL_PSS / name).read_text(encoding="utf-8")
            self.assertIsNone(STATIC_ARRAY_RE.search(txt), f"static array in {name}")
        for path in (UNIFIED / "components" / "nr_sync").glob("*.c"):
            self.assertIsNone(STATIC_ARRAY_RE.search(path.read_text(encoding="utf-8")))

    def test_constants_match_python_golden_vectors(self) -> None:
        # CRC-16 polynomial
        self.assertIn(f"0x{lte_mib_vectors.CRC16_POLY:X}U", self.c)
        # TX antenna port masks
        self.assertIn(f"0x{lte_mib_vectors.TX_PORT_MASKS[1]:04X}U", self.c)
        self.assertIn(f"0x{lte_mib_vectors.TX_PORT_MASKS[2]:04X}U", self.c)
        self.assertIn(f"0x{lte_mib_vectors.TX_PORT_MASKS[4]:04X}U", self.c)
        # TBCC octal generators
        for g in lte_mib_vectors.TBCC_GENS_OCT:
            self.assertIn(f"0{g:o}U", self.c)
        # Inter-column permutation (Table 5.1.4.2-1)
        expected_perm = ", ".join(f"{v}U" for v in lte_mib_vectors.INTER_COL_PERM[:8])
        self.assertIn(expected_perm, self.c)
        # Gold sequence N_C
        self.assertIn(f"{lte_mib_vectors.GOLD_NC}U", self.c)
        # All 6 downlink bandwidths (x10 MHz)
        self.assertIn("{14U, 30U, 50U, 100U, 150U, 200U}", self.c)
        # API declarations
        for sym in (
            "fg_lte_mib_scratch_bytes",
            "fg_lte_mib_pack",
            "fg_lte_mib_unpack",
            "fg_lte_pbch_encode",
            "fg_lte_pbch_decode",
            "fg_lte_mib_selftest",
        ):
            self.assertIn(sym, self.h)
            self.assertIn(sym, self.c)

    def test_python_reference_selftest_passes(self) -> None:
        report = lte_mib_vectors.run_selftest()
        self.assertTrue(report["passed"])


class TestR8BleSumAndSafetyGuards(unittest.TestCase):
    def test_ble_start_and_ulte_mib_selftest_wired(self) -> None:
        fc_c = (UNIFIED / "components" / "flipper_compat" / "flipper_compat.c").read_text(encoding="utf-8")
        main_c = (UNIFIED / "main" / "app_main.c").read_text(encoding="utf-8")

        self.assertIn('strncmp(line, "ble -start", 10)', fc_c)
        self.assertIn("BLE_SUM ADV:", fc_c)
        self.assertIn("FGRADIO ERR BLE_DISABLED", fc_c)
        # Existing FGCAP strings must remain untouched.
        self.assertIn("FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE", fc_c)
        self.assertIn("FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:0 LTE_RX:0 FLAGS:CSI,SDR", fc_c)

        self.assertIn('#define FW_VERSION "unified-rc1-2"', main_c)
        self.assertIn('"ULTE_MIB_SELFTEST"', main_c)
        for field in ("mib0_ok=", "mib1_ok=", "mib2_ok=", "neg_pci_ok=", "neg_crc_ok="):
            self.assertIn(field, main_c)

    def test_zero_forbidden_tx_substrings_anywhere_in_unified_c(self) -> None:
        for path in UNIFIED.rglob("*.c"):
            text = path.read_text(encoding="utf-8")
            for sym in FORBIDDEN_TX_SUBSTRINGS:
                self.assertNotIn(sym, text, f"forbidden TX substring {sym} in {path}")
            for sym in SDR_TX_ONLY_SUBSTRINGS:
                if sym in text:
                    self.assertEqual(path.name, "sdr_tx.c", f"{sym} only allowed in sdr_tx.c, found in {path}")
                    self.assertIn("CONFIG_FG_LAB_SDR_TX_ENABLE", text)
                    self.assertIn("fg_tx_gate_check(FG_TX_SCOPE_SDR_TX)", text)


if __name__ == "__main__":
    unittest.main()
