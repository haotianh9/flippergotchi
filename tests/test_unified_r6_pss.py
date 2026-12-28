# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline parity & contract tests for R6 clean-room LTE PSS component (cell_pss)."""

from __future__ import annotations

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
UNIFIED = ROOT / "firmware" / "esp32_firmware" / "unified"
CELL_PSS = UNIFIED / "components" / "cell_pss"
sys.path.insert(0, str(ROOT / "analysis"))

import lte_pss_vectors as pss_ref  # noqa: E402


class TestR6CleanRoomPssContract(unittest.TestCase):
    def setUp(self) -> None:
        self.h = (CELL_PSS / "include" / "fg_lte_pss.h").read_text(encoding="utf-8")
        self.c = (CELL_PSS / "fg_lte_pss.c").read_text(encoding="utf-8")
        self.main = (UNIFIED / "main" / "app_main.c").read_text(encoding="utf-8")

    def test_mitnc_cleanroom_and_no_tx_symbols(self) -> None:
        self.assertIn("LicenseRef-MITNC-1.0", self.h)
        self.assertIn("LicenseRef-MITNC-1.0", self.c)
        for bad in ("esp_sdr_tx_", "esp_sdr_dac_", "force_tx_gain", "rom_pbus_xpd_tx_on", "agpl", "gpl-3"):
            self.assertNotIn(bad, self.c.lower().replace("zero gpl/agpl", ""))

    def test_implements_fg_phy_abi_and_reuses_fg_dsp(self) -> None:
        for sym in (
            "fg_lte_rx_scratch_bytes",
            "fg_lte_rx_scan",
            "fg_lte_pss_detect",
            "fg_lte_pss_gen_symbol",
            "fg_lte_pss_selftest",
            "fg_dsp_radix2_fft",
            "fg_dsp_unpack_i",
            "fg_dsp_unpack_q",
        ):
            self.assertIn(sym, self.c, f"missing symbol {sym}")

    def test_zero_static_working_arrays(self) -> None:
        # Only tiny 3-byte const roots array may be static; working buffers live in caller scratch.
        self.assertIn("k_pss_roots[3] = {25U, 29U, 34U}", self.c)
        self.assertNotRegex(self.c, r"static\s+(?:float|double|uint32_t|int32_t|int16_t)\s+\w+\s*\[")

    def test_constants_match_python_golden_vectors(self) -> None:
        self.assertIn(f"FG_LTE_PSS_FFT_LEN         {pss_ref.FFT_LEN}U", self.h)
        self.assertIn(f"FG_LTE_PSS_CP_LEN          {pss_ref.NORMAL_CP_LEN}U", self.h)
        self.assertIn(f"FG_LTE_PSS_SAMPLE_RATE_HZ  {int(pss_ref.SAMPLE_RATE_HZ)}U", self.h)
        self.assertIn(f"FG_LTE_PSS_PAPR_THRESH_DB  {pss_ref.DEFAULT_PAPR_THRESHOLD_DB}f", self.h)
        self.assertIn(f"FG_LTE_PSS_MIN_CORR        {pss_ref.DEFAULT_MIN_CORR}f", self.h)

    def test_cli_selftest_wired_with_required_fields(self) -> None:
        self.assertIn('"ULTE_PSS_SELFTEST"', self.main)
        for field in ("ok=%d", "nid0=%d", "nid1=%d", "nid2=%d", "neg_rejected=%d", "scratch_bytes=%u", "elapsed_us="):
            self.assertIn(field, self.main)

    def test_reference_golden_vector_selftest_passes(self) -> None:
        rep = pss_ref.run_selftest()
        self.assertTrue(rep["passed"], rep)
        self.assertTrue(all(c["ok"] for c in rep["cases"]))


if __name__ == "__main__":
    unittest.main()
