"""Offline contract, clean-room, and parity tests for R6 LTE SSS + R7 5G NR sync."""

from __future__ import annotations

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
UNIFIED = ROOT / "firmware" / "esp32_firmware" / "unified"
CELL_PSS = UNIFIED / "components" / "cell_pss"
NR_SYNC = UNIFIED / "components" / "nr_sync"

FORBIDDEN_TX_SUBSTRINGS = (
    "force_tx_gain",
    "rom_pbus_xpd_tx_on",
    "esp_wifi_80211_tx",
    "esp_sdr_dac_",
    "esp_sdr_tx_",
    "esp_wifi_connect",
)
STATIC_ARRAY_RE = re.compile(r"static\s+(?:float|double|uint32_t|int32_t|int16_t)\s+\w+\s*\[")


class TestR6LteSssContract(unittest.TestCase):
    def setUp(self) -> None:
        self.h = (CELL_PSS / "include" / "fg_lte_pss.h").read_text(encoding="utf-8")
        self.c = (CELL_PSS / "fg_lte_sss.c").read_text(encoding="utf-8")
        self.pss_c = (CELL_PSS / "fg_lte_pss.c").read_text(encoding="utf-8")

    def test_cleanroom_mitnc_and_zero_static_arrays(self) -> None:
        self.assertIn("LicenseRef-MITNC-1.0", self.c)
        self.assertIsNone(STATIC_ARRAY_RE.search(self.c))
        self.assertIsNone(STATIC_ARRAY_RE.search(self.pss_c))

    def test_ts36211_sss_constants_and_functions(self) -> None:
        self.assertIn("FG_LTE_SSS_NID1_MAX        168U", self.h)
        self.assertIn("FG_LTE_SSS_SYM_STRIDE", self.h)
        for sym in (
            "lte_sss_build_mseq",
            "lte_sss_m0_m1",
            "lte_sss_freq_seq",
            "fg_lte_sss_gen_symbol",
            "fg_lte_sss_detect",
            "fg_lte_cell_selftest",
        ):
            self.assertIn(sym, self.c, f"missing LTE SSS symbol {sym}")
        self.assertIn("fg_lte_sss_detect", self.pss_c)


class TestR7NrSyncContract(unittest.TestCase):
    def setUp(self) -> None:
        self.h = (NR_SYNC / "include" / "fg_nr_sync.h").read_text(encoding="utf-8")
        self.c = (NR_SYNC / "fg_nr_sync.c").read_text(encoding="utf-8")

    def test_cleanroom_mitnc_and_zero_static_arrays(self) -> None:
        self.assertIn("LicenseRef-MITNC-1.0", self.h)
        self.assertIn("LicenseRef-MITNC-1.0", self.c)
        self.assertIsNone(STATIC_ARRAY_RE.search(self.c))

    def test_ts38211_nr_constants_and_abi_impl(self) -> None:
        self.assertIn("FG_NR_FFT_LEN         256U", self.h)
        self.assertIn("FG_NR_CP_LEN          18U", self.h)
        self.assertIn("FG_NR_SAMPLE_RATE_HZ  3840000U", self.h)
        self.assertIn("FG_NR_SEQ_LEN         127U", self.h)
        self.assertIn("FG_NR_NID1_MAX        336U", self.h)
        self.assertIn("FG_NR_SSS_SYM_STRIDE  (2U * (FG_NR_FFT_LEN + FG_NR_CP_LEN))", self.h)
        for sym in (
            "fg_nr_rx_scratch_bytes",
            "fg_nr_sync_detect",
            "fg_nr_rx_scan",
            "fg_nr_sync_selftest",
            "fg_dsp_radix2_fft",
            "fg_dsp_unpack_i",
            "fg_dsp_unpack_q",
        ):
            self.assertIn(sym, self.c, f"missing NR symbol {sym}")
        # TS 38.211 §7.4.2.2 cyclic shifts {0, 43, 86} via 43 * nid2.
        self.assertIn("43U * (uint32_t)nid2", self.c)
        # TS 38.211 §7.4.2.3 m0 = 15*floor(nid1/112) + 5*nid2, m1 = nid1 mod 112.
        self.assertIn("15U * ((uint32_t)nid1 / 112U) + 5U * (uint32_t)nid2", self.c)
        self.assertIn("(uint32_t)nid1 % 112U", self.c)


class TestR7IntegrationAndSafetyGuards(unittest.TestCase):
    def test_kernel_obs_and_main_wired(self) -> None:
        rk_h = (UNIFIED / "components" / "radio_kernel" / "include" / "radio_kernel.h").read_text(encoding="utf-8")
        rk_c = (UNIFIED / "components" / "radio_kernel" / "radio_kernel.c").read_text(encoding="utf-8")
        obs_h = (UNIFIED / "components" / "observation" / "include" / "obs.h").read_text(encoding="utf-8")
        obs_c = (UNIFIED / "components" / "observation" / "obs.c").read_text(encoding="utf-8")
        main_c = (UNIFIED / "main" / "app_main.c").read_text(encoding="utf-8")

        self.assertIn("RK_TASK_LTE_RX", rk_h)
        self.assertIn("RK_TASK_NR_RX", rk_h)
        self.assertIn('"lte_rx"', rk_c)
        self.assertIn('"nr_rx"', rk_c)
        self.assertIn("OBS_SRC_LTE_RX", obs_h)
        self.assertIn("OBS_SRC_NR_RX", obs_h)
        self.assertIn('"lte_rx"', obs_c)
        self.assertIn('"nr_rx"', obs_c)

        self.assertIn("fw=unified-r7-0", main_c)
        self.assertIn("sdr_rx_capture_cb", main_c)
        self.assertIn("8542U", main_c)
        self.assertIn("4271U", main_c)
        for cmd in (
            '"ULTE_PSS_SELFTEST"',
            '"ULTE_CELL_SELFTEST"',
            '"ULTE_SCAN"',
            '"UNR_SYNC_SELFTEST"',
            '"UNR_SCAN"',
        ):
            self.assertIn(cmd, main_c, f"missing CLI command {cmd}")

    def test_zero_forbidden_tx_substrings_anywhere_in_unified_c(self) -> None:
        for path in UNIFIED.rglob("*.c"):
            text = path.read_text(encoding="utf-8")
            for sym in FORBIDDEN_TX_SUBSTRINGS:
                self.assertNotIn(sym, text, f"forbidden TX substring {sym} in {path}")


if __name__ == "__main__":
    unittest.main()
