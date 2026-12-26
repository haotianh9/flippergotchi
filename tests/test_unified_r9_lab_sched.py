"""Offline contract and safety tests for unified-r9-4 (low-RAM + cell/SSB TX + fgradio sched)."""

from __future__ import annotations

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
UNIFIED = ROOT / "firmware" / "esp32_firmware" / "unified"
SAFETY = UNIFIED / "components" / "safety"
SDR_RX = UNIFIED / "components" / "sdr_rx"
MUTABLE_STATIC_ARRAY_RE = re.compile(
    r"static\s+(?!const\b)(?:float|double|uint32_t|int32_t|uint16_t|int16_t|uint8_t|int8_t)\s+\w+\s*\["
)


class TestR9LabTxSafetyGate(unittest.TestCase):
    def test_safety_component_kconfig_and_fail_closed_gate(self) -> None:
        kcfg = (SAFETY / "Kconfig.projbuild").read_text(encoding="utf-8")
        h = (SAFETY / "include" / "fg_tx_gate.h").read_text(encoding="utf-8")
        c = (SAFETY / "fg_tx_gate.c").read_text(encoding="utf-8")

        self.assertIn("config FG_LAB_TX_ENABLE", kcfg)
        self.assertIn("config FG_LAB_SDR_TX_ENABLE", kcfg)
        self.assertIn("config FG_LAB_TX_AUTO_ARM", kcfg)
        self.assertIn("depends on FG_LAB_TX_ENABLE", kcfg)
        self.assertEqual(len(re.findall(r"^\s*default y\s*$", kcfg, re.MULTILINE)), 2)
        self.assertEqual(len(re.findall(r"^\s*default n\s*$", kcfg, re.MULTILINE)), 1)
        for sym in (
            "FG_TX_SCOPE_WIFI_SCAN",
            "FG_TX_SCOPE_WIFI_STA",
            "FG_TX_SCOPE_BLE_ADV",
            "FG_TX_SCOPE_SDR_TX",
            "FG_TX_SCOPE_ALL",
            "fg_tx_gate_arm",
            "fg_tx_gate_set_lab_auto",
            "fg_tx_gate_check",
            "fg_tx_gate_disarm",
            "fg_tx_gate_is_sdr_tx_enabled",
            "fg_tx_gate_is_auto_arm_enabled",
            "fg_tx_gate_save",
            "fg_tx_gate_restore",
            "fg_tx_gate_snapshot_t",
            "fg_tx_gate_selftest",
            "auto_arm_built",
            "auto_arm_active",
        ):
            self.assertIn(sym, h)
        self.assertIn(".armed = false", c)
        self.assertIn("FG_LAB_AUTO_ARM_BUILT", c)
        self.assertIn('strcmp(reason, "stop") == 0', c)
        self.assertIn('"lab_auto"', c)
        self.assertIn("FG_TX_ARM_MIN_MS", c)
        self.assertIn("FG_TX_ARM_MAX_MS", c)
        self.assertIn("expired", c)
        self.assertIn('"sdr_tx"', c)
        self.assertIn("sdr_scope_ok", c)

    def test_no_tx_cmake_field_and_lab_profiles(self) -> None:
        cmake = (UNIFIED / "no_tx.cmake").read_text(encoding="utf-8")
        top_cmake = (UNIFIED / "CMakeLists.txt").read_text(encoding="utf-8")
        self.assertIn("-DFG_LAB_TX=${_fg_lab_tx}", top_cmake)
        self.assertIn("-DFG_LAB_SDR_TX=${_fg_lab_sdr_tx}", top_cmake)
        for always in ("esp_sdr_dac_", "esp_sdr_tx_", "esp_wifi_80211_tx", "ble_gap_ext_adv_start", "ble_gap_connect"):
            self.assertIn(always, cmake)
        for mode in ("no_tx: PASS (", "no_tx: PASS [LAB]", "no_tx: PASS [LAB+SDR_TX]"):
            self.assertIn(mode, cmake)
        for sym in ("fg_tx_gate_arm", "fg_tx_gate_check", "sdr_tx_run", "force_tx_gain", "rom_pbus_xpd_tx_on"):
            self.assertIn(sym, cmake)

    def test_sdr_tx_cleanroom_bounds_and_radio_hal_owner(self) -> None:
        sdr_tx_h = (SDR_RX / "include" / "sdr_tx.h").read_text(encoding="utf-8")
        sdr_tx_c = (SDR_RX / "sdr_tx.c").read_text(encoding="utf-8")
        hal_h = (UNIFIED / "components" / "radio_hal" / "include" / "radio_hal.h").read_text(encoding="utf-8")
        hal_c = (UNIFIED / "components" / "radio_hal" / "radio_hal.c").read_text(encoding="utf-8")

        self.assertIn("LicenseRef-MITNC-1.0", sdr_tx_h)
        self.assertIn("LicenseRef-MITNC-1.0", sdr_tx_c)
        self.assertIsNone(MUTABLE_STATIC_ARRAY_RE.search(sdr_tx_c), "mutable static array in sdr_tx.c")
        for sym in (
            "SDR_TX_FREQ_MIN_MHZ   1842U",
            "SDR_TX_FREQ_MAX_MHZ   2700U",
            "SDR_TX_ISM_MIN_MHZ    2402U",
            "SDR_TX_ISM_MAX_MHZ    2480U",
            "SDR_TX_ISM_MAX_GAIN   6U",
            "SDR_TX_OOB_MAX_GAIN   3U",
            "SDR_TX_PEAK_AMPLITUDE 360",
            "SDR_TX_WF_CW",
            "SDR_TX_WF_TWOTONE",
            "SDR_TX_WF_BPSK",
            "SDR_TX_WF_LTE_PSS",
            "SDR_TX_WF_NR_PSS",
            "SDR_TX_WF_LTE_CELL",
            "SDR_TX_WF_NR_SSB",
            "SDR_TX_LTE_CELL_BB_LEN 274U",
            "SDR_TX_NR_SSB_BB_LEN   1096U",
            "SDR_TX_WF_COUNT        7",
        ):
            self.assertIn(sym, sdr_tx_h)
        self.assertIn("CONFIG_FG_LAB_SDR_TX_ENABLE", sdr_tx_c)
        self.assertIn("fg_tx_gate_check(FG_TX_SCOPE_SDR_TX)", sdr_tx_c)
        self.assertIn("fg_tx_gate_save(&snap)", sdr_tx_c)
        self.assertIn("fg_tx_gate_restore(&snap)", sdr_tx_c)
        self.assertIn("fg_nr_ssb_gen_frame(", sdr_tx_c)
        self.assertIn("RADIO_OWNER_SDR_TX", hal_h)
        self.assertIn('"SDR_TX"', hal_c)
        for bad in ("esp_sdr_dac_", "esp_sdr_tx_", "esp_wifi_80211_tx"):
            self.assertNotIn(bad, sdr_tx_c)

    def test_lab_sdkconfig_overlays_and_build_script(self) -> None:
        base = (UNIFIED / "sdkconfig.defaults").read_text(encoding="utf-8")
        ble = (UNIFIED / "sdkconfig.defaults.ble").read_text(encoding="utf-8")
        lab = (UNIFIED / "sdkconfig.defaults.lab").read_text(encoding="utf-8")
        ble_lab = (UNIFIED / "sdkconfig.defaults.ble.lab").read_text(encoding="utf-8")
        ps1 = (ROOT / "tools" / "build_unified_s3.ps1").read_text(encoding="utf-8")

        for cfg in (base, ble, lab, ble_lab):
            self.assertIn("CONFIG_FG_LAB_TX_ENABLE=y", cfg)
            self.assertIn("CONFIG_FG_LAB_SDR_TX_ENABLE=y", cfg)
        for line in (
            "CONFIG_ESP_WIFI_STATIC_RX_BUFFER_NUM=4",
            "CONFIG_ESP_WIFI_DYNAMIC_RX_BUFFER_NUM=6",
            "CONFIG_ESP_WIFI_DYNAMIC_TX_BUFFER_NUM=6",
            "CONFIG_ESP_WIFI_RX_MGMT_BUF_NUM_DEF=3",
        ):
            self.assertIn(line, base)
        for cfg in (ble, ble_lab):
            for line in (
                "CONFIG_BT_CTRL_BLE_SCAN_DUPL=n",
                "CONFIG_BT_CTRL_BLE_ADV_REPORT_FLOW_CTRL_NUM=20",
                "CONFIG_BT_CTRL_BLE_ADV_REPORT_DISCARD_THRSHOLD=5",
                "CONFIG_BT_NIMBLE_MSYS_1_BLOCK_COUNT=8",
                "CONFIG_BT_NIMBLE_MSYS_2_BLOCK_COUNT=4",
            ):
                self.assertIn(line, cfg)
        for cfg in (base, ble):
            self.assertNotIn("CONFIG_FG_LAB_TX_AUTO_ARM=y", cfg)
        for cfg in (lab, ble_lab):
            self.assertIn("CONFIG_FG_LAB_TX_AUTO_ARM=y", cfg)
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
        self.assertIn('strcmp(sub, "auto")', fc_c)
        self.assertIn("FGLAB ENABLED:%d ARMED:%d AUTO:%d SCOPE:%s", fc_c)
        self.assertIn("FGLAB AUTO SCOPE:all", fc_c)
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

        self.assertIn("fw=unified-r9-4", main_c)
        self.assertIn("waveforms=cw,twotone,bpsk,lte_pss,nr_pss,lte_cell,nr_ssb", main_c)
        self.assertIn("fc_sched_run_bridge", main_c)
        self.assertIn("sched_run_fn", fc_c)
        self.assertIn('strncmp(line, "fgradio sched", 13)', fc_c)
        self.assertIn("R9_SCHED POL:%s PROF:%s STEPS:", fc_c)
        self.assertIn("rx_only=%d lab_tx=%d", main_c)
        self.assertIn("sdr_tx=%d auto_tx=%d", main_c)
        self.assertIn("auto_arm=%d", main_c)
        self.assertIn("fg_tx_gate_set_lab_auto", main_c)
        self.assertIn("sdr_scope=%d", main_c)
        self.assertIn("FGSDR TX FREQ:", fc_c)
        self.assertIn("FGSDR TX ERR ", fc_c)
        for cmd in (
            '"UTX_STATUS"',
            '"UTX_ARM"',
            '"UTX_DISARM"',
            '"UTX_SELFTEST"',
            '"UWIFI_ACTIVE"',
            '"UWIFI_JOIN"',
            '"UBLE_ADV"',
            '"USDR_TX_CAPS"',
            '"USDR_TX_SELFTEST"',
            '"USDR_TX"',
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
