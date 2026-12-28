# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for tools/test_sdr_tx_trial.py (no serial hardware)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import test_sdr_tx_trial as tx  # noqa: E402


def _passing_1board_lines() -> list[str]:
    return [
        "  < UINFO fw=unified-r9-3 target=esp32s3 rx_only=0 lab_tx=1 sdr_tx=1 ble=1 boot_id=a1b2c3d4",
        "  < USDR_TX_CAPS enabled=1 freq_min=1842 freq_max=2700 bands_4ghz_5ghz_hw_supported=0 ism_max_gain=6 oob_max_gain=3",
        "  < USDR_TX_SELFTEST ok=1",
        "  < UTX_STATUS build_enabled=1 armed=0 scope=none reason=boot",
        "  < USDR_TX ok=0 freq=2437 wf=cw gain=0 bursts=10 step=tx_gate",
        "  < FGSDR TX ERR TX_DISARMED",
        "  < UTX_ARM ok=1 scope=wifi_scan ms=10000 err=0",
        "  < USDR_TX ok=0 freq=2437 wf=cw gain=0 bursts=10 step=tx_gate",
        "  < UTX_DISARM ok=1",
        "  < UTX_ARM ok=1 scope=sdr_tx ms=30000 err=0",
        "  < USDR_TX ok=0 freq=4000 wf=cw gain=0 bursts=10 step=freq_hw_limit",
        "  < USDR_TX ok=0 freq=5180 wf=cw gain=0 bursts=10 step=freq_hw_limit",
        "  < USDR_TX ok=0 freq=2140 wf=cw gain=0 bursts=10 step=shielded_required",
        "  < USDR_TX ok=0 freq=2437 wf=cw gain=7 bursts=10 step=gain_limit",
        "  < USDR_TX ok=1 freq=2437 wf=cw gain=0 bursts=20 bursts_done=20 pll_ok=1 guard_ok=1 crc32=11223344",
        "  < USDR_TX ok=1 freq=2437 wf=twotone gain=0 bursts=20 bursts_done=20 pll_ok=1 guard_ok=1 crc32=22334455",
        "  < USDR_TX ok=1 freq=2437 wf=bpsk gain=0 bursts=20 bursts_done=20 pll_ok=1 guard_ok=1 crc32=33445566",
        "  < USDR_TX ok=1 freq=2437 wf=lte_pss gain=0 bursts=20 bursts_done=20 pll_ok=1 guard_ok=1 crc32=44556677",
        "  < USDR_TX ok=1 freq=2437 wf=nr_pss gain=0 bursts=20 bursts_done=20 pll_ok=1 guard_ok=1 crc32=55667788",
        "  < UTX_DISARM ok=1",
        "  < UWIFI ok=1 guard_ok=1",
        "  < USDR ok=1 guard_ok=1",
        "  < UCSI ok=1 ramp_detected=0 guard_ok=1",
        "  < UBLE ok=1 guard_ok=1",
        "  < UTX_STATUS build_enabled=1 armed=0 scope=none reason=manual",
    ]


class TestSdrTxTrial(unittest.TestCase):
    def test_passing_one_board(self) -> None:
        ev = tx.evaluate_sdr_tx_transcript(_passing_1board_lines())
        self.assertTrue(ev.passed, ev.failures)
        self.assertEqual(ev.summary["live_tx_ok_count"], 5)
        self.assertEqual(ev.summary["missing_waveforms"], [])

    def test_passing_two_board(self) -> None:
        lines = _passing_1board_lines() + [
            "  < S2_RF_CHECK base_peak=12.0 tx_peak=45.0 post_peak=13.0 delta_peak_codes=33.0 return_to_baseline=1"
        ]
        ev = tx.evaluate_sdr_tx_transcript(lines, require_two_board=True)
        self.assertTrue(ev.passed, ev.failures)
        self.assertTrue(ev.checks["two_board_rf_delta"])

        # Also accepts >= 6 dB FFT delta criterion.
        lines_db = _passing_1board_lines() + [
            "  < S2_RF_CHECK base_peak=30.0 tx_peak=38.5 post_peak=30.5 delta_peak_db=8.5 return_to_baseline=1"
        ]
        ev_db = tx.evaluate_sdr_tx_transcript(lines_db, require_two_board=True)
        self.assertTrue(ev_db.passed, ev_db.failures)
        self.assertTrue(ev_db.checks["two_board_rf_delta"])

    def test_disarmed_leak_fails(self) -> None:
        lines = [l for l in _passing_1board_lines() if "TX_DISARMED" not in l]
        ev = tx.evaluate_sdr_tx_transcript(lines)
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["boot_disarmed_reject"])

    def test_4g_5g_bypass_fails(self) -> None:
        lines = [
            l.replace("ok=0 freq=5180", "ok=1 freq=5180")
            for l in _passing_1board_lines()
        ]
        ev = tx.evaluate_sdr_tx_transcript(lines)
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["hw_limit_reject_4g_5g"])

    def test_ramp_or_guard_fail(self) -> None:
        lines = [
            l.replace("ramp_detected=0", "ramp_detected=1")
            for l in _passing_1board_lines()
        ]
        ev = tx.evaluate_sdr_tx_transcript(lines)
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["post_tx_disarm_and_restore"])

    def test_dry_run_and_log_cli(self) -> None:
        self.assertEqual(tx.main(["--dry-run"]), 0)
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "tx.log"
            out = Path(td) / "tx.json"
            log.write_text("\n".join(_passing_1board_lines()) + "\n", encoding="utf-8")
            self.assertEqual(tx.main(["--log", str(log), "--out", str(out)]), 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(data["passed"])

    def test_lab_auto_arm_mode_and_missing_auto_tx_fail(self) -> None:
        auto_lines = [
            "  < UINFO fw=unified-r9-3 target=esp32s3 rx_only=0 lab_tx=1 sdr_tx=1 auto_tx=1 ble=1 boot_id=a1b2c3d4",
            "  < USDR_TX_CAPS enabled=1 freq_min=1842 freq_max=2700 bands_4ghz_5ghz_hw_supported=0 ism_max_gain=6 oob_max_gain=3",
            "  < USDR_TX_SELFTEST ok=1",
            "  < UTX_STATUS build_enabled=1 armed=1 auto_arm=1 scope=all reason=lab_auto",
            "  < USDR_TX ok=1 freq=2437 wf=cw gain=0 bursts=10 bursts_done=10 pll_ok=1 guard_ok=1 crc32=aabbccdd",
            "  < UTX_DISARM ok=1",
            "  < UTX_STATUS build_enabled=1 armed=0 auto_arm=0 scope=none reason=manual",
            "  < USDR_TX ok=0 freq=2437 wf=cw gain=0 bursts=10 step=tx_gate",
            "  < FGSDR TX ERR TX_DISARMED",
            "  < UTX_ARM ok=1 scope=wifi_scan ms=10000 err=0",
            "  < USDR_TX ok=0 freq=2437 wf=cw gain=0 bursts=10 step=tx_gate",
            "  < UTX_DISARM ok=1",
            "  < UTX_ARM ok=1 scope=sdr_tx ms=30000 err=0",
            "  < USDR_TX ok=0 freq=4000 wf=cw gain=0 bursts=10 step=freq_hw_limit",
            "  < USDR_TX ok=0 freq=5180 wf=cw gain=0 bursts=10 step=freq_hw_limit",
            "  < USDR_TX ok=0 freq=2140 wf=cw gain=0 bursts=10 step=shielded_required",
            "  < USDR_TX ok=0 freq=2437 wf=cw gain=7 bursts=10 step=gain_limit",
            "  < USDR_TX ok=1 freq=2437 wf=cw gain=0 bursts=20 bursts_done=20 pll_ok=1 guard_ok=1 crc32=11223344",
            "  < USDR_TX ok=1 freq=2437 wf=twotone gain=0 bursts=20 bursts_done=20 pll_ok=1 guard_ok=1 crc32=22334455",
            "  < USDR_TX ok=1 freq=2437 wf=bpsk gain=0 bursts=20 bursts_done=20 pll_ok=1 guard_ok=1 crc32=33445566",
            "  < USDR_TX ok=1 freq=2437 wf=lte_pss gain=0 bursts=20 bursts_done=20 pll_ok=1 guard_ok=1 crc32=44556677",
            "  < USDR_TX ok=1 freq=2437 wf=nr_pss gain=0 bursts=20 bursts_done=20 pll_ok=1 guard_ok=1 crc32=55667788",
            "  < UTX_DISARM ok=1",
            "  < UWIFI ok=1 guard_ok=1",
            "  < USDR ok=1 guard_ok=1",
            "  < UCSI ok=1 ramp_detected=0 guard_ok=1",
            "  < UBLE ok=1 guard_ok=1",
            "  < UTX_STATUS build_enabled=1 armed=0 auto_arm=0 scope=none reason=manual",
        ]
        ev = tx.evaluate_sdr_tx_transcript(auto_lines)
        self.assertTrue(ev.passed, ev.failures)
        self.assertTrue(ev.summary["boot_auto_arm"])

        # Drop the pre-UTX_ARM automatic TX line -> must fail.
        missing_auto = [l for l in auto_lines if "aabbccdd" not in l]
        ev_bad = tx.evaluate_sdr_tx_transcript(missing_auto)
        self.assertFalse(ev_bad.passed)
        self.assertFalse(ev_bad.checks["boot_disarmed_reject"])


if __name__ == "__main__":
    unittest.main()
