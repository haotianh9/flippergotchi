# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit & contract tests for R5a CSI, R5b BLE observer guard, and R6/R7 cell_abi."""

from __future__ import annotations

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
UNIFIED = ROOT / "firmware" / "esp32_firmware" / "unified"
TELEM_C = ROOT / "firmware" / "flipper_app" / "services" / "telemetry_parser.c"


class TestR5CsiParity(unittest.TestCase):
    def test_csi_sum_format_matches_telemetry_parser(self) -> None:
        fc_c = (UNIFIED / "components" / "flipper_compat" / "flipper_compat.c").read_text(encoding="utf-8")
        telem_c = TELEM_C.read_text(encoding="utf-8")

        # Verify exact sscanf field order expected by Flipper's telemetry_parser.c.
        self.assertIn(
            'CSI_SUM CH:%d RSSI:%d MAC:%17s LEN:%d AMP_MEAN_X100:%d AMP_STD_X100:%d',
            telem_c,
        )
        # Verify flipper_compat emits matching tokens in exact order.
        for token in (
            "CSI_SUM CH:",
            "RSSI:",
            "MAC:",
            "LEN:",
            "AMP_MEAN_X100:",
            "AMP_STD_X100:",
            "csi -start",
            "csi -stop",
            "wifi_rx_csi_start",
            "wifi_rx_csi_stop",
        ):
            self.assertIn(token, fc_c, f"missing CSI token {token}")

    def test_csi_sample_line_parses_cleanly_with_parser_regex(self) -> None:
        sample = "CSI_SUM CH:6 RSSI:-58 MAC:aa:bb:cc:dd:ee:ff LEN:128 AMP_MEAN_X100:1042 AMP_STD_X100:215"
        m = re.fullmatch(
            r"CSI_SUM CH:(-?\d+) RSSI:(-?\d+) MAC:([0-9a-fA-F:]{17}) "
            r"LEN:(\d+) AMP_MEAN_X100:(\d+) AMP_STD_X100:(\d+)",
            sample,
        )
        self.assertIsNotNone(m)
        assert m is not None
        self.assertEqual(int(m.group(1)), 6)
        self.assertEqual(int(m.group(5)), 1042)

    def test_sdr_rx_unused_wrappers_removed(self) -> None:
        sdr_c = (UNIFIED / "components" / "sdr_rx" / "sdr_rx.c").read_text(encoding="utf-8")
        self.assertNotIn("static int16_t unpack_rx_i", sdr_c)
        self.assertNotIn("static int16_t unpack_rx_q", sdr_c)


class TestR5BleObserverGuard(unittest.TestCase):
    def test_ble_rx_kconfig_default_and_observer_only(self) -> None:
        kcfg = (UNIFIED / "components" / "ble_rx" / "Kconfig.projbuild").read_text(encoding="utf-8")
        ble_c = (UNIFIED / "components" / "ble_rx" / "ble_rx.c").read_text(encoding="utf-8")
        self.assertIn("config FG_ENABLE_BLE_RX", kcfg)
        self.assertIn("default n", kcfg)
        self.assertIn("params.passive = 1;", ble_c)
        self.assertIn("ble_disabled_mem_guard", ble_c)
        for tx_api in ("ble_gap_connect", "ble_gap_ext_adv_start", "ble_gattc_", "ble_gatts_"):
            self.assertNotIn(tx_api, ble_c, f"BLE TX/connect API {tx_api} found in ble_rx.c")
        # Non-connectable test beacon allowed ONLY inside CONFIG_FG_LAB_TX_ENABLE + fg_tx_gate_check.
        obs_section = ble_c.split("#if defined(CONFIG_FG_LAB_TX_ENABLE)", 1)[0]
        self.assertNotIn("ble_gap_adv_start", obs_section)
        self.assertIn("fg_tx_gate_check(FG_TX_SCOPE_BLE_ADV)", ble_c)

    def test_ble_wired_into_hal_kernel_obs_and_main(self) -> None:
        hal_h = (UNIFIED / "components" / "radio_hal" / "include" / "radio_hal.h").read_text(encoding="utf-8")
        rk_h = (UNIFIED / "components" / "radio_kernel" / "include" / "radio_kernel.h").read_text(encoding="utf-8")
        obs_h = (UNIFIED / "components" / "observation" / "include" / "obs.h").read_text(encoding="utf-8")
        main_c = (UNIFIED / "main" / "app_main.c").read_text(encoding="utf-8")
        self.assertIn("RADIO_OWNER_BLE_RX", hal_h)
        self.assertIn("RK_TASK_BLE_RX", rk_h)
        self.assertIn("OBS_SRC_BLE_RX", obs_h)
        self.assertIn('"UBLE"', main_c)
        self.assertIn("ble_disabled_mem_guard", main_c)


class TestR6R7CellAbi(unittest.TestCase):
    def test_fg_phy_abi_header_contract_and_rx_only(self) -> None:
        abi = (UNIFIED / "components" / "cell_abi" / "include" / "fg_phy_abi.h").read_text(encoding="utf-8")
        self.assertIn("LicenseRef-MITNC-1.0", abi)
        for sym in (
            "fg_phy_status_t",
            "fg_cell_scan_cfg_t",
            "fg_cell_obs_t",
            "fg_phy_host_ops_t",
            "fg_phy_scratch_t",
            "fg_lte_rx_scan",
            "fg_nr_rx_scan",
        ):
            self.assertIn(sym, abi, f"missing ABI symbol {sym}")
        for forbidden in ("tx_scan", "tx_send", "dac_begin", "force_tx_gain", "agpl", "gpl-3"):
            self.assertNotIn(forbidden, abi.lower().replace("no gpl/agpl", ""))


if __name__ == "__main__":
    unittest.main()
