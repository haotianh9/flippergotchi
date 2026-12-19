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


if __name__ == "__main__":
    unittest.main()
