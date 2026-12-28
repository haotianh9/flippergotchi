# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline contract and safety-guard tests for Milestone 10 (R5b BLE + R8 multi-service)."""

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
STATIC_ARRAY_RE = re.compile(r"static\s+(?:float|double|uint32_t|int32_t|int16_t)\s+\w+\s*\[")


class TestR8BleObserverOverlay(unittest.TestCase):
    def test_sdkconfig_defaults_ble_strictly_observer_only(self) -> None:
        cfg = (UNIFIED / "sdkconfig.defaults.ble").read_text(encoding="utf-8")
        for line in (
            "CONFIG_BT_ENABLED=y",
            "CONFIG_BT_NIMBLE_ENABLED=y",
            "CONFIG_BT_NIMBLE_ROLE_OBSERVER=y",
            "CONFIG_BT_NIMBLE_ROLE_CENTRAL=n",
            "CONFIG_BT_NIMBLE_ROLE_PERIPHERAL=n",
            "CONFIG_BT_NIMBLE_ROLE_BROADCASTER=n",
            "CONFIG_BT_NIMBLE_SECURITY_ENABLE=n",
            "CONFIG_BT_NIMBLE_GATT_CLIENT=n",
            "CONFIG_BT_NIMBLE_GATT_SERVER=n",
            "CONFIG_BT_CTRL_BLE_MAX_ACT=1",
            "CONFIG_FG_ENABLE_BLE_RX=y",
        ):
            self.assertIn(line, cfg, f"missing BLE overlay setting: {line}")

    def test_kconfig_default_stays_disabled(self) -> None:
        kcfg = (UNIFIED / "components" / "ble_rx" / "Kconfig.projbuild").read_text(encoding="utf-8")
        self.assertIn("default n", kcfg)

    def test_ble_rx_c_reusable_and_passive_only(self) -> None:
        ble_c = (UNIFIED / "components" / "ble_rx" / "ble_rx.c").read_text(encoding="utf-8")
        obs_section = ble_c.split("#if defined(CONFIG_FG_LAB_TX_ENABLE)", 1)[0]
        self.assertIn("params.passive = 1", obs_section)
        self.assertNotIn("esp_bt_controller_mem_release", ble_c)
        self.assertNotIn("ble_gap_adv_start", obs_section)
        self.assertNotIn("ble_gap_ext_adv_start", ble_c)
        self.assertNotIn("ble_gap_connect", ble_c)
        self.assertIn("nimble_port_stop()", ble_c)
        self.assertIn("nimble_port_deinit()", ble_c)
        self.assertIn("radio_hal_check_guard(true)", ble_c)

    def test_no_tx_cmake_rejects_ble_tx_and_connect(self) -> None:
        cmake = (UNIFIED / "no_tx.cmake").read_text(encoding="utf-8")
        for sym in ("ble_gap_adv_start", "ble_gap_ext_adv_start", "ble_gap_connect"):
            self.assertIn(sym, cmake, f"no_tx.cmake missing BLE guard: {sym}")


class TestR8MultiBurstScanAndUcycle3(unittest.TestCase):
    def test_app_main_multiburst_and_ucycle3(self) -> None:
        main_c = (UNIFIED / "main" / "app_main.c").read_text(encoding="utf-8")
        self.assertIn('#define FW_VERSION "unified-rc1-2"', main_c)
        self.assertIn("run_cell_scan_multi", main_c)
        self.assertIn("sdr_rx_session_open", main_c)
        self.assertIn("sdr_rx_session_close", main_c)
        for tok in (
            "bursts_tried=",
            "best_papr_db=",
            "best_corr=",
            "best_nid2=",
            "sf=%u",
            '"UCYCLE3"',
            "ble_enabled=",
            "ramp_hits=",
            "cd0c_last=",
            "run_ucsi_window",
        ):
            self.assertIn(tok, main_c, f"missing R8 token in app_main.c: {tok}")

    def test_safety_guards_intact(self) -> None:
        for path in UNIFIED.rglob("*.c"):
            text = path.read_text(encoding="utf-8")
            for sym in FORBIDDEN_TX_SUBSTRINGS:
                self.assertNotIn(sym, text, f"forbidden TX substring {sym} in {path}")
            for sym in SDR_TX_ONLY_SUBSTRINGS:
                if sym in text:
                    self.assertEqual(path.name, "sdr_tx.c", f"{sym} only allowed in sdr_tx.c, found in {path}")
                    self.assertIn("CONFIG_FG_LAB_SDR_TX_ENABLE", text)
                    self.assertIn("fg_tx_gate_check(FG_TX_SCOPE_SDR_TX)", text)
        for comp in ("cell_pss", "nr_sync"):
            for path in (UNIFIED / "components" / comp).glob("*.c"):
                text = path.read_text(encoding="utf-8")
                self.assertIsNone(STATIC_ARRAY_RE.search(text), f"static array in {path}")


if __name__ == "__main__":
    unittest.main()
