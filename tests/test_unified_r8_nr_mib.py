# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline contract, parity, and safety-guard tests for embedded 5G NR Polar PBCH/MIB."""

from __future__ import annotations

import pathlib
import re
import unittest

from analysis import nr_mib_vectors

ROOT = pathlib.Path(__file__).resolve().parents[1]
UNIFIED = ROOT / "firmware" / "esp32_firmware" / "unified"
NR_SYNC = UNIFIED / "components" / "nr_sync"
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
# Matches any mutable static array (rejects non-const static arrays of any numeric type).
MUTABLE_STATIC_ARRAY_RE = re.compile(
    r"static\s+(?!const\b)(?:float|double|uint32_t|int32_t|uint16_t|int16_t|uint8_t|int8_t)\s+\w+\s*\["
)


class TestR8NrMibContractAndParity(unittest.TestCase):
    def setUp(self) -> None:
        self.h = (NR_SYNC / "include" / "fg_nr_sync.h").read_text(encoding="utf-8")
        self.c = (NR_SYNC / "fg_nr_mib.c").read_text(encoding="utf-8")
        self.cmake = (NR_SYNC / "CMakeLists.txt").read_text(encoding="utf-8")

    def test_cmake_cleanroom_and_zero_mutable_static_arrays(self) -> None:
        self.assertIn('"fg_nr_mib.c"', self.cmake)
        self.assertIn("LicenseRef-MITNC-1.0", self.c)
        for comp in (CELL_PSS, NR_SYNC):
            for path in comp.glob("*.c"):
                txt = path.read_text(encoding="utf-8")
                self.assertIsNone(
                    MUTABLE_STATIC_ARRAY_RE.search(txt),
                    f"mutable static array in {path.name}",
                )

    def test_constants_and_tables_match_python_golden_vectors(self) -> None:
        self.assertIn(f"0x{nr_mib_vectors.CRC24C_POLY:X}U", self.c)
        self.assertIn(f"{nr_mib_vectors.GOLD_NC}U", self.c)
        self.assertIn("FG_NR_POLAR_N           512U", self.h)
        self.assertIn("FG_NR_POLAR_K           56U", self.h)
        self.assertIn("FG_NR_PBCH_RM_BITS      864U", self.h)
        # First 8 entries of G_BAR, SUBBLOCK_PERM_32, and Q_512 (plus tail of Q_512).
        g_head = ", ".join(f"{v}U" for v in nr_mib_vectors.G_BAR[:4])
        self.assertIn(g_head, self.c)
        j_head = ", ".join(f"{v:2d}U" for v in nr_mib_vectors.SUBBLOCK_PERM_32[:4])
        self.assertIn(j_head, self.c)
        q_head = ", ".join(f"{v:3d}" for v in nr_mib_vectors.Q_512[:8])
        self.assertIn(q_head, self.c)
        q_tail = ", ".join(f"{v:3d}" for v in nr_mib_vectors.Q_512[-8:])
        self.assertIn(q_tail, self.c)
        # API declarations
        for sym in (
            "fg_nr_mib_scratch_bytes",
            "fg_nr_mib_pack",
            "fg_nr_mib_unpack",
            "fg_nr_pbch_encode",
            "fg_nr_pbch_decode",
            "fg_nr_mib_selftest",
        ):
            self.assertIn(sym, self.h)
            self.assertIn(sym, self.c)

    def test_cli_wired_and_zero_forbidden_tx(self) -> None:
        main_c = (UNIFIED / "main" / "app_main.c").read_text(encoding="utf-8")
        self.assertIn('#define FW_VERSION "unified-rc1-2"', main_c)
        self.assertIn('"UNR_MIB_SELFTEST"', main_c)
        for field in ("mib0_ok=", "mib1_ok=", "mib2_ok=", "neg_pci_ok=", "neg_crc_ok="):
            self.assertIn(field, main_c)
        for path in UNIFIED.rglob("*.c"):
            txt = path.read_text(encoding="utf-8")
            for sym in FORBIDDEN_TX_SUBSTRINGS:
                self.assertNotIn(sym, txt, f"forbidden TX substring {sym} in {path}")
            for sym in SDR_TX_ONLY_SUBSTRINGS:
                if sym in txt:
                    self.assertEqual(path.name, "sdr_tx.c", f"{sym} only allowed in sdr_tx.c, found in {path}")
                    self.assertIn("CONFIG_FG_LAB_SDR_TX_ENABLE", txt)
                    self.assertIn("fg_tx_gate_check(FG_TX_SCOPE_SDR_TX)", txt)

    def test_python_reference_selftest_passes(self) -> None:
        report = nr_mib_vectors.run_selftest()
        self.assertTrue(report["passed"])


if __name__ == "__main__":
    unittest.main()
