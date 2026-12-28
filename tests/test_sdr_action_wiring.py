# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Static regression checks for Phase 2 SDR action/menu wiring.

The Flipper firmware is C and is built separately with ufbt. These checks keep
the registration, capability gate, and menu-mode wiring from silently drifting
when the action registry or app shell is edited.
"""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "firmware" / "flipper_app"


def _read(relative: str) -> str:
    return (APP / relative).read_text(encoding="utf-8")


class SdrActionWiringTest(unittest.TestCase):
    def test_action_kinds_and_capability_flag_exist(self) -> None:
        header = _read("services/action_registry.h")
        for kind in (
            "FlipperGotchiActionKindSdrSpectrum",
            "FlipperGotchiActionKindSdrPower",
            "FlipperGotchiActionKindSdrSnapshot",
        ):
            self.assertIn(kind, header)
        self.assertIn("FlipperGotchiActionCapSdr = 1U << 4", header)
        self.assertLess(
            header.index("FlipperGotchiActionKindSdrSpectrum"),
            header.index("FlipperGotchiActionKindCount"),
        )

    def test_descriptors_are_manual_passive_and_sdr_gated(self) -> None:
        registry = _read("services/action_registry.c")
        for kind in (
            "FlipperGotchiActionKindSdrSpectrum",
            "FlipperGotchiActionKindSdrPower",
            "FlipperGotchiActionKindSdrSnapshot",
        ):
            start = registry.index(f".kind = {kind},")
            block = registry[start : start + 900]
            self.assertIn(".transport_kind = FlipperGotchiActionTransportPassive", block)
            self.assertIn(".capability_flags = FlipperGotchiActionCapSdr", block)
            self.assertIn(".manual_allowed = true", block)
            self.assertIn(".auto_eligible = false", block)

    def test_capability_gate_checks_sdr(self) -> None:
        state = _read("services/capability_state.c")
        self.assertIn("FlipperGotchiActionCapSdr", state)
        self.assertIn("state->sdr", state)

    def test_app_shell_wires_sdr_mode_and_worker(self) -> None:
        app = _read("flippergotchi.c")
        self.assertIn('#include "services/sdr_session.h"', app)
        self.assertIn("FlipperGotchiOuterModeSdr", app)
        self.assertIn("flippergotchi_outer_mode_sdr_actions", app)
        self.assertIn("static int32_t flippergotchi_sdr_worker", app)
        self.assertIn("sdr_session_cmd_config", app)
        self.assertIn("sdr_session_cmd_spectrum", app)
        self.assertIn("sdr_session_cmd_power", app)
        self.assertIn("sdr_session_cmd_snapshot", app)
        self.assertIn("fgradio stop", app)
        self.assertIn("return flippergotchi_sdr_worker(context);", app)

    def test_sdr_waits_for_capability_instead_of_fixed_short_delay(self) -> None:
        app = _read("flippergotchi.c")
        self.assertIn("static bool flippergotchi_wait_for_sdr_capability", app)
        self.assertIn("flippergotchi_wait_for_sdr_capability(app, 3000)", app)
        self.assertNotIn("if(flippergotchi_wait_or_stop(app, 400)) return 0;", app)

    def test_sdr_lines_are_parsed_before_telemetry_early_return(self) -> None:
        app = _read("flippergotchi.c")
        sdr_parse = app.index("sdr_session_parse_fgcap(line, &sdr_cap)")
        telemetry_parse = app.index("flippergotchi_telemetry_parse_line(line, &telemetry)")
        self.assertLess(sdr_parse, telemetry_parse)

    def test_sdr_commands_are_trimmed_before_tx_and_status(self) -> None:
        app = _read("flippergotchi.c")
        self.assertIn("static void flippergotchi_trim_line_ending(char* line)", app)
        self.assertEqual(app.count("flippergotchi_trim_line_ending(command);"), 2)

    def test_launch_channel_override_applies_to_sdr_actions(self) -> None:
        app = _read("flippergotchi.c")
        self.assertIn(
            "app->channel_override_by_action[launch_config.action] = launch_config.channel;",
            app,
        )

    def test_host_shell_help_documents_sdr_mode(self) -> None:
        app = _read("flippergotchi.c")
        self.assertIn("SDR (receive-only)", app)
        self.assertIn("IQ Snapshot: 2048 samples, CRC-checked", app)

    def test_unified_fgcap_parses_both_sdr_and_telemetry_without_clobber(self) -> None:
        app = _read("flippergotchi.c")
        cap = _read("services/capability_state.c")
        parser = _read("services/telemetry_parser.c")
        sdr = _read("services/sdr_session.c")

        # 1. process_line_locked updates SDR capability and falls straight through
        #    to telemetry parsing with no early return in the FGCAP branch.
        branch_start = app.index("if(sdr_session_parse_fgcap(line, &sdr_cap))")
        telemetry_call = app.index("flippergotchi_telemetry_parse_line(line, &telemetry)", branch_start)
        branch = app[branch_start:telemetry_call]
        self.assertIn("flippergotchi_capability_state_update_sdr(&app->capabilities, sdr_cap.sdr);", branch)
        self.assertNotIn("return;", branch)

        # 2. telemetry capability update must not clobber state->sdr.
        fn_start = cap.index("void flippergotchi_capability_state_update_from_telemetry")
        fn_end = cap.index("bool flippergotchi_capability_state_supports", fn_start)
        self.assertNotIn("state->sdr", cap[fn_start:fn_end])

        # 3. Both parsers accept a prefixed unified line:
        #    "FGCAP API:2 CHIP:ESP32S3 SDR:1 LTE_RX:0 FLAGS:CSI,SDR"
        self.assertIn('flippergotchi_find_record_start(line, "FGCAP API:")', parser)
        self.assertIn('sscanf(line, "FGCAP API:%d", &api_version)', parser)
        self.assertIn('strstr(line, "CSI")', parser)
        self.assertIn("find_record(", sdr)
        self.assertIn('find_record(line, "FGCAP")', sdr)
        self.assertIn('find_record(line, "FGSDR CONFIG")', sdr)
        self.assertIn('read_u32(rec, "SDR:", &sdr)', sdr)

    def test_launch_dwell_override_wires_into_sdr_duration_and_runner(self) -> None:
        app = _read("flippergotchi.c")
        runner = (ROOT / "tools" / "run_flippergotchi_action.py").read_text(encoding="utf-8")

        self.assertIn("bool has_dwell;", app)
        self.assertIn('flippergotchi_equals_case_insensitive(key, "dwell_ms")', app)
        self.assertIn("app->dwell_override_ms[launch_config.action] = launch_config.dwell_ms;", app)
        self.assertIn("sdr_session_cmd_spectrum(command, sizeof(command), dwell_ms)", app)
        self.assertIn("sdr_session_cmd_power(command, sizeof(command), dwell_ms)", app)
        self.assertIn("flippergotchi_wait_or_stop(app, dwell_ms)", app)
        self.assertIn('parser.add_argument(\n        "--dwell-ms",', runner)
        self.assertIn('launch_args += f",dwell={dwell_ms}"', runner)

    def test_fgcap_parses_optional_ble_and_find_record_boundaries(self) -> None:
        hdr = _read("services/sdr_session.h")
        sdr = _read("services/sdr_session.c")
        self.assertIn("bool ble;", hdr)
        self.assertIn('read_u32(rec, "BLE:", &ble)', sdr)
        self.assertIn("out->ble = ble != 0;", sdr)
        # Verify leading/trailing boundary check while keeping aFGCAP quirk.
        self.assertIn("search[-1] != '_'", sdr)
        self.assertIn("search[n] == ' ' || search[n] == '\\0'", sdr)
        self.assertIn("while((search = strstr(search, marker)) != NULL)", sdr)

    def test_ble_observer_action_and_ble_sum_telemetry_wiring(self) -> None:
        hdr = _read("services/action_registry.h")
        reg = _read("services/action_registry.c")
        cap_h = _read("services/capability_state.h")
        cap_c = _read("services/capability_state.c")
        tp_h = _read("services/telemetry_parser.h")
        tp_c = _read("services/telemetry_parser.c")
        app = _read("flippergotchi.c")
        fc = (ROOT / "firmware" / "esp32_firmware" / "unified" / "components" / "flipper_compat" / "flipper_compat.c").read_text(encoding="utf-8")

        self.assertIn("FlipperGotchiActionCapBle = 1U << 5", hdr)
        self.assertIn("FlipperGotchiActionKindBleObserver", hdr)
        self.assertLess(
            hdr.index("FlipperGotchiActionKindBleObserver"),
            hdr.index("FlipperGotchiActionKindCount"),
        )

        start = reg.index(".kind = FlipperGotchiActionKindBleObserver,")
        block = reg[start : start + 700]
        self.assertIn('.name = "BLE Observer"', block)
        self.assertIn('.short_name = "BLEObs"', block)
        self.assertIn('.strategy = "ble-passive-observer"', block)
        self.assertIn("FlipperGotchiActionTransportPassive", block)
        self.assertIn("FlipperGotchiActionOutputTelemetry", block)
        self.assertIn("FlipperGotchiActionRiskLow", block)
        self.assertIn("FlipperGotchiActionCapBle", block)
        self.assertIn(".manual_allowed = true", block)
        self.assertIn(".auto_eligible = false", block)

        self.assertIn("bool ble;", cap_h)
        self.assertIn("flippergotchi_capability_state_update_ble", cap_h)
        self.assertIn("FlipperGotchiActionCapBle", cap_c)
        self.assertIn("state->ble", cap_c)

        # Verify BLE_SUM format parity with flipper_compat.c.
        self.assertIn("FlipperGotchiTelemetryKindBleSummary", tp_h)
        self.assertIn("bool capability_ble;", tp_h)
        for field in (
            "ble_adv_count",
            "ble_unique_count",
            "ble_rssi_min",
            "ble_rssi_max",
            "ble_rssi_mean",
        ):
            self.assertIn(field, tp_h)
        fmt = "BLE_SUM ADV:%lu UNIQ:%lu RSSI_MIN:%d RSSI_MAX:%d RSSI_MEAN:%d"
        self.assertIn(fmt, tp_c)
        self.assertIn("BLE_SUM ADV:", fc)
        self.assertIn("UNIQ:", fc)
        self.assertIn("RSSI_MIN:", fc)
        self.assertIn("RSSI_MAX:", fc)
        self.assertIn("RSSI_MEAN:", fc)
        self.assertIn('"BLE_SUM"', tp_c)
        self.assertIn('strstr(line, "BLE:1")', tp_c)
        self.assertIn('strstr(line, "BLE:0")', tp_c)

        self.assertIn(
            "flippergotchi_capability_state_update_ble(&app->capabilities, sdr_cap.ble);",
            app,
        )
        self.assertIn("flippergotchi_ble_observer_worker", app)
        self.assertIn('ble -start %lu', app)
        self.assertIn("case FlipperGotchiTelemetryKindBleSummary:", app)

    def test_cell_scan_actions_and_cell_sum_telemetry_wiring(self) -> None:
        hdr = _read("services/action_registry.h")
        reg = _read("services/action_registry.c")
        tp_h = _read("services/telemetry_parser.h")
        tp_c = _read("services/telemetry_parser.c")
        app = _read("flippergotchi.c")
        fc = (ROOT / "firmware" / "esp32_firmware" / "unified" / "components" / "flipper_compat" / "flipper_compat.c").read_text(encoding="utf-8")

        for kind, name, short, strat, cmd in (
            ("FlipperGotchiActionKindLteScan", "LTE Cell Scan", "LTEScan", "lte-passive-scan", "FLIPPERGOTCHI_LTE_SCAN_COMMAND"),
            ("FlipperGotchiActionKindNrScan", "5G NR Scan", "NRScan", "nr-passive-scan", "FLIPPERGOTCHI_NR_SCAN_COMMAND"),
        ):
            self.assertIn(kind, hdr)
            self.assertLess(hdr.index(kind), hdr.index("FlipperGotchiActionKindCount"))
            start = reg.index(f".kind = {kind},")
            block = reg[start : start + 700]
            self.assertIn(f'.name = "{name}"', block)
            self.assertIn(f'.short_name = "{short}"', block)
            self.assertIn(f'.strategy = "{strat}"', block)
            self.assertIn(cmd, block)
            self.assertIn("FlipperGotchiActionTransportPassive", block)
            self.assertIn("FlipperGotchiActionOutputTelemetry", block)
            self.assertIn("FlipperGotchiActionRiskLow", block)
            self.assertIn("FlipperGotchiActionCapSdr", block)
            self.assertIn(".manual_allowed = true", block)
            self.assertIn(".auto_eligible = false", block)

        self.assertIn("FlipperGotchiTelemetryKindCellSummary", tp_h)
        for field in (
            "cell_rat",
            "cell_freq_mhz",
            "cell_detected",
            "cell_pci",
            "cell_subframe",
            "cell_papr_x10",
            "cell_corr_x1000",
            "cell_bursts",
        ):
            self.assertIn(field, tp_h)
        fmt = "CELL_SUM RAT:%7s FREQ:%lu DET:%d PCI:%d SF:%d PAPR_X10:%d CORR_X1000:%d BURSTS:%lu"
        self.assertIn(fmt, tp_c)
        self.assertIn('"CELL_SUM"', tp_c)

        # Verify parity against flipper_compat.c (checked when fgcell is present).
        if "CELL_SUM RAT:" in fc:
            for tok in ("CELL_SUM RAT:", "FREQ:", "DET:", "PCI:", "SF:", "PAPR_X10:", "CORR_X1000:", "BURSTS:"):
                self.assertIn(tok, fc)

        self.assertIn("flippergotchi_cell_scan_worker", app)
        self.assertIn('fgcell %s %lu %lu', app)
        self.assertIn("case FlipperGotchiTelemetryKindCellSummary:", app)

    def test_esp_boot_pwr_and_uart_bridge_wiring(self) -> None:
        hdr = _read("services/action_registry.h")
        reg = _read("services/action_registry.c")
        app = _read("flippergotchi.c")
        ub_h = _read("services/uart_bridge.h")
        ub_c = _read("services/uart_bridge.c")

        for kind, short in (
            ("FlipperGotchiActionKindEspBootloader", "ESPBoot"),
            ("FlipperGotchiActionKindEspPowerCycle", "ESPPwr"),
        ):
            self.assertIn(kind, hdr)
            self.assertLess(hdr.index(kind), hdr.index("FlipperGotchiActionKindCount"))
            start = reg.index(f".kind = {kind},")
            block = reg[start : start + 700]
            self.assertIn(f'.short_name = "{short}"', block)
            self.assertIn("FlipperGotchiActionTransportUtility", block)
            self.assertIn(".runnable = true", block)
            self.assertIn(".manual_allowed = true", block)
            self.assertIn(".auto_eligible = false", block)

        self.assertIn("FlipperGotchiActionKindEspBootloader", app)
        self.assertIn("FlipperGotchiActionKindEspPowerCycle", app)
        self.assertIn("bool keep_otg_on_exit;", app)
        self.assertIn("launch_config.has_bridge", app)
        self.assertIn("flippergotchi_run_uart_bridge", app)
        self.assertIn("bridge", app)
        # Critical UAF ordering: keep_otg MUST be read BEFORE flippergotchi_app_free(app).
        cap_idx = app.index("keep_otg = app->keep_otg_on_exit || launch_config.keep_otg_on_exit;")
        free_idx = app.index("flippergotchi_app_free(app);", cap_idx)
        self.assertLess(cap_idx, free_idx)
        self.assertIn("&& !keep_otg", app)

        # Dual-CDC bridge contract checks.
        self.assertIn("flippergotchi_uart_bridge_alloc", ub_h)
        self.assertIn("flippergotchi_uart_bridge_free", ub_h)
        self.assertIn("flippergotchi_uart_bridge_get_stats", ub_h)
        self.assertIn("usb_cdc_dual", ub_c)
        self.assertIn("CDC_DATA_SZ - 1U", ub_c)
        self.assertIn("FgBridgeCdcRx", ub_c)
        self.assertIn("FgBridgeUartRx", ub_c)
        self.assertIn("furi_semaphore_alloc(1, 1)", ub_c)

    def test_lab_arm_disarm_actions_and_skip_stopscan_wiring(self) -> None:
        hdr = _read("services/action_registry.h")
        reg = _read("services/action_registry.c")
        cfg = _read("services/app_config.h")
        app = _read("flippergotchi.c")

        self.assertIn('FLIPPERGOTCHI_LAB_TX_ARM_COMMAND "fglab arm 30000 all"', cfg)
        self.assertIn('FLIPPERGOTCHI_LAB_TX_DISARM_COMMAND "fglab disarm"', cfg)
        self.assertIn("FLIPPERGOTCHI_LAB_TX_GATE_DWELL_MS (1500)", cfg)

        for kind, name, short, cmd in (
            ("FlipperGotchiActionKindLabTxArm", "Lab TX Arm (30s)", "LabArm", "FLIPPERGOTCHI_LAB_TX_ARM_COMMAND"),
            ("FlipperGotchiActionKindLabTxDisarm", "Lab TX Disarm", "LabDisarm", "FLIPPERGOTCHI_LAB_TX_DISARM_COMMAND"),
        ):
            self.assertIn(kind, hdr)
            self.assertLess(hdr.index(kind), hdr.index("FlipperGotchiActionKindCount"))
            start = reg.index(f".kind = {kind},")
            block = reg[start : start + 700]
            self.assertIn(f'.name = "{name}"', block)
            self.assertIn(f'.short_name = "{short}"', block)
            self.assertIn(cmd, block)
            self.assertIn("FlipperGotchiActionTransportUtility", block)
            self.assertIn(".runnable = true", block)
            self.assertIn(".manual_allowed = true", block)
            self.assertIn(".auto_eligible = false", block)
            self.assertIn(".requires_allowlist = false", block)

        self.assertIn("bool skip_stopscan_on_exit;", app)
        self.assertIn("flippergotchi_lab_tx_gate_worker", app)
        self.assertIn("app->skip_stopscan_on_exit = true;", app)
        self.assertIn("app->keep_otg_on_exit || app->skip_stopscan_on_exit", app)
        self.assertIn("preserve_lab_tx_gate", app)
        self.assertIn("!preserve_lab_tx_gate", app)
        for kind in (
            "FlipperGotchiActionKindActiveScan",
            "FlipperGotchiActionKindDirectedActiveScan",
            "FlipperGotchiActionKindLabTxArm",
            "FlipperGotchiActionKindLabTxDisarm",
        ):
            self.assertIn(f"launch_config.action == {kind}", app)


if __name__ == "__main__":
    unittest.main()
