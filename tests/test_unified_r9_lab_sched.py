"""Offline contract and safety tests for unified-r9-0 (Lab TX gate + R9 scheduler)."""

from __future__ import annotations

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
UNIFIED = ROOT / "firmware" / "esp32_firmware" / "unified"
SAFETY = UNIFIED / "components" / "safety"


class TestR9LabTxSafetyGate(unittest.TestCase):
    def test_safety_component_kconfig_and_fail_closed_gate(self) -> None:
        kcfg = (SAFETY / "Kconfig.projbuild").read_text(encoding="utf-8")
        h = (SAFETY / "include" / "fg_tx_gate.h").read_text(encoding="utf-8")
        c = (SAFETY / "fg_tx_gate.c").read_text(encoding="utf-8")

        self.assertIn("config FG_LAB_TX_ENABLE", kcfg)
        self.assertIn("default n", kcfg)
        for sym in (
            "FG_TX_SCOPE_WIFI_SCAN",
            "FG_TX_SCOPE_WIFI_STA",
            "FG_TX_SCOPE_BLE_ADV",
            "FG_TX_SCOPE_ALL",
            "fg_tx_gate_arm",
            "fg_tx_gate_check",
            "fg_tx_gate_disarm",
            "fg_tx_gate_selftest",
        ):
            self.assertIn(sym, h)
        self.assertIn(".armed = false", c)
        self.assertIn("FG_TX_ARM_MIN_MS", c)
        self.assertIn("FG_TX_ARM_MAX_MS", c)
        self.assertIn("expired", c)

    def test_no_tx_cmake_field_and_lab_profiles(self) -> None:
        cmake = (UNIFIED / "no_tx.cmake").read_text(encoding="utf-8")
        top_cmake = (UNIFIED / "CMakeLists.txt").read_text(encoding="utf-8")
        self.assertIn("-DFG_LAB_TX=${_fg_lab_tx}", top_cmake)
        for always in ("esp_sdr_dac_", "esp_sdr_tx_", "force_tx_gain", "rom_pbus_xpd_tx_on", "esp_wifi_80211_tx"):
            self.assertIn(always, cmake)
        for sym in ("fg_tx_gate_arm", "fg_tx_gate_check", "esp_wifi_connect", "ble_gap_adv_start", "ble_gap_ext_adv_start", "ble_gap_connect"):
            self.assertIn(sym, cmake)

    def test_lab_sdkconfig_overlays_and_build_script(self) -> None:
        lab = (UNIFIED / "sdkconfig.defaults.lab").read_text(encoding="utf-8")
        ble_lab = (UNIFIED / "sdkconfig.defaults.ble.lab").read_text(encoding="utf-8")
        ps1 = (ROOT / "tools" / "build_unified_s3.ps1").read_text(encoding="utf-8")

        self.assertIn("CONFIG_FG_LAB_TX_ENABLE=y", lab)
        for line in (
            "CONFIG_BT_ENABLED=y",
            "CONFIG_BT_NIMBLE_ENABLED=y",
            "CONFIG_BT_NIMBLE_ROLE_OBSERVER=y",
            "CONFIG_BT_NIMBLE_ROLE_BROADCASTER=y",
            "CONFIG_BT_NIMBLE_ROLE_CENTRAL=n",
            "CONFIG_BT_NIMBLE_ROLE_PERIPHERAL=n",
            "CONFIG_BT_NIMBLE_SECURITY_ENABLE=n",
            "CONFIG_BT_NIMBLE_GATT_CLIENT=n",
            "CONFIG_BT_NIMBLE_GATT_SERVER=n",
            "CONFIG_FG_ENABLE_BLE_RX=y",
            "CONFIG_FG_LAB_TX_ENABLE=y",
        ):
            self.assertIn(line, ble_lab)
        self.assertIn("[switch]$Ble", ps1)
        self.assertIn("[switch]$LabTx", ps1)

    def test_wifi_and_ble_lab_tx_strictly_gated(self) -> None:
        wifi_c = (UNIFIED / "components" / "wifi_rx" / "wifi_rx.c").read_text(encoding="utf-8")
        ble_c = (UNIFIED / "components" / "ble_rx" / "ble_rx.c").read_text(encoding="utf-8")

        # Every connect / active-scan / beacon start lives after the CONFIG_FG_LAB_TX_ENABLE guard.
        wifi_rx_part, wifi_lab_part = wifi_c.split("#if defined(CONFIG_FG_LAB_TX_ENABLE)", 1)
        self.assertNotIn("esp_wifi_connect", wifi_rx_part)
        self.assertNotIn("WIFI_SCAN_TYPE_ACTIVE", wifi_rx_part)
        self.assertIn("fg_tx_gate_check(FG_TX_SCOPE_WIFI_SCAN)", wifi_lab_part)
        self.assertIn("fg_tx_gate_check(FG_TX_SCOPE_WIFI_STA)", wifi_lab_part)
        self.assertIn("memset(&wcfg, 0, sizeof(wcfg))", wifi_lab_part)

        ble_rx_part, ble_lab_part = ble_c.split("#if defined(CONFIG_FG_LAB_TX_ENABLE)", 1)
        self.assertNotIn("ble_gap_adv_start", ble_rx_part)
        self.assertIn("fg_tx_gate_check(FG_TX_SCOPE_BLE_ADV)", ble_lab_part)
        self.assertIn("BLE_GAP_CONN_MODE_NON", ble_lab_part)

    def test_cli_flipper_compat_and_r9_scheduler_wired(self) -> None:
        rk_h = (UNIFIED / "components" / "radio_kernel" / "include" / "radio_kernel.h").read_text(encoding="utf-8")
        rk_c = (UNIFIED / "components" / "radio_kernel" / "radio_kernel.c").read_text(encoding="utf-8")
        fc_c = (UNIFIED / "components" / "flipper_compat" / "flipper_compat.c").read_text(encoding="utf-8")
        main_c = (UNIFIED / "main" / "app_main.c").read_text(encoding="utf-8")

        for sym in ("RK_POLICY_RR", "RK_POLICY_EDF", "RK_POLICY_UCB", "rk_sched_selftest", "rk_sched_run"):
            self.assertIn(sym, rk_h)
            self.assertIn(sym, rk_c)
        self.assertIn("fg_tx_gate_disarm(\"stop\")", fc_c)
        self.assertIn("fglab", fc_c)
        self.assertIn('strcmp(sub, "status")', fc_c)
        self.assertIn("FGLAB ENABLED:%d ARMED:%d SCOPE:%s", fc_c)
        self.assertIn("last_end[1] = 3000;", rk_c)
        self.assertIn("cooldown = (age_ratio < 0.25f)", rk_c)
        self.assertIn("float eff = (step_wall_ms > 0)", rk_c)
        self.assertIn("ucb_cooldown", rk_c)
        self.assertIn("fgscan", fc_c)
        self.assertIn("FGSCAN ERR TX_DISARMED", fc_c)
        self.assertIn("FGSCAN ERR TX_DISABLED", fc_c)
        self.assertIn("FGSCAN RESULT TYPE:ACTIVE", fc_c)
        # Keep FGCAP backward-compatible.
        self.assertIn("FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE", fc_c)

        self.assertIn("fw=unified-r9-2", main_c)
        self.assertIn("rx_only=%d lab_tx=%d", main_c)
        for cmd in (
            '"UTX_STATUS"',
            '"UTX_ARM"',
            '"UTX_DISARM"',
            '"UTX_SELFTEST"',
            '"UWIFI_ACTIVE"',
            '"UWIFI_JOIN"',
            '"UBLE_ADV"',
            '"USCHED_SELFTEST"',
            '"USCHED"',
            '"ULTE_E2E_SELFTEST"',
            '"UNR_E2E_SELFTEST"',
            '"UCELL_SWEEP"',
        ):
            self.assertIn(cmd, main_c)
        self.assertIn("fg_lte_pbch_extract_ofdm", main_c)
        self.assertIn("fg_nr_pbch_extract_ofdm", main_c)
        self.assertIn("MIB:%d SFN:%u", fc_c)
        self.assertIn('strcmp(sub, "sweep")', fc_c)
        self.assertIn('strncmp(line, "join", 4)', fc_c)
        self.assertIn("WIFI_EVENT EVENT:CONNECT_FAIL DETAIL:TX_DISARMED", fc_c)
        self.assertIn("WIFI_EVENT EVENT:CONNECT_FAIL DETAIL:TX_DISABLED", fc_c)
        self.assertIn("WIFI_STATUS STATE:CONNECTED", fc_c)
        self.assertIn("RSSI_LINK RSSI:%d", fc_c)


if __name__ == "__main__":
    unittest.main()
