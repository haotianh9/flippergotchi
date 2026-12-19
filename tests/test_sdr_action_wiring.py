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

    def test_host_shell_help_documents_sdr_mode(self) -> None:
        app = _read("flippergotchi.c")
        self.assertIn("SDR (receive-only)", app)
        self.assertIn("IQ Snapshot: 2048 samples, CRC-checked", app)


if __name__ == "__main__":
    unittest.main()
