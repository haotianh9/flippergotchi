# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for tools/run_r8_soak.py (no serial hardware)."""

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

import run_r8_soak as soak  # noqa: E402


def _passing_soak_lines() -> list[str]:
    return [
        "> UINFO",
        "  < UINFO fw=unified-r9-2 target=esp32s3 boot_id=deadbeef guard_ok=1",
        "  < UMEM iram_margin=99072 bss_margin=56032 heap_int_free=122704 heap_int_min=72000 guard_ok=1",
        "  < USTATUS owner=IDLE fault_count=0 guard_ok=1",
        "  < UTX_STATUS build_enabled=1 armed=0 scope=none reason=boot",
        # Cycle 1
        "  < USCHED ok=1 policy=edf profile=6service budget_ms=15000 elapsed_ms=15010 steps=45 dwell_ms=14000 overhead_ms=1010 misses=1 utility_x100=30000 ramp_hits=0 heap_delta=0 guard_ok=1",
        "  < USCHED ok=1 policy=ucb profile=4service budget_ms=15000 elapsed_ms=15005 steps=41 dwell_ms=14200 overhead_ms=805 misses=0 utility_x100=80000 ramp_hits=0 heap_delta=0 guard_ok=1",
        "  < UCYCLE3 ok=1 count=2 ble_enabled=1 wifi_ok=2 sdr_ok=2 ble_ok=2 csi_ok=2 ramp_hits=0 heap_int_delta=0 guard_ok=1",
        "  < UCSI ok=1 frames=12 len=256 amp_mean_x100=1024 amp_std_x100=650 ramp_detected=0 guard_ok=1",
        "  < UINFO fw=unified-r9-2 target=esp32s3 boot_id=deadbeef guard_ok=1",
        "  < UMEM iram_margin=99072 bss_margin=56032 heap_int_free=122640 heap_int_min=71500 guard_ok=1",
        "  < UTX_STATUS build_enabled=1 armed=0 scope=none reason=boot",
        # Cycle 2
        "  < USCHED ok=1 policy=edf profile=6service budget_ms=15000 elapsed_ms=15012 steps=44 dwell_ms=13980 overhead_ms=1032 misses=1 utility_x100=29500 ramp_hits=0 heap_delta=0 guard_ok=1",
        "  < USCHED ok=1 policy=ucb profile=4service budget_ms=15000 elapsed_ms=15008 steps=40 dwell_ms=14180 overhead_ms=828 misses=0 utility_x100=79000 ramp_hits=0 heap_delta=0 guard_ok=1",
        "  < UCYCLE3 ok=1 count=2 ble_enabled=1 wifi_ok=2 sdr_ok=2 ble_ok=2 csi_ok=2 ramp_hits=0 heap_int_delta=0 guard_ok=1",
        "  < UCSI ok=1 frames=11 len=256 amp_mean_x100=990 amp_std_x100=620 ramp_detected=0 guard_ok=1",
        "  < UINFO fw=unified-r9-2 target=esp32s3 boot_id=deadbeef guard_ok=1",
        "  < UMEM iram_margin=99072 bss_margin=56032 heap_int_free=122600 heap_int_min=71000 guard_ok=1",
        "  < UTX_STATUS build_enabled=1 armed=0 scope=none reason=boot",
    ]


class TestRunR8Soak(unittest.TestCase):
    def test_parser_and_passing_multi_cycle_soak(self) -> None:
        lines = _passing_soak_lines()
        recs = soak.parse_soak_transcript(lines)
        self.assertGreater(len(recs), 10)
        summary = soak.evaluate_soak_transcript(lines, min_cycles=2)
        self.assertTrue(summary.passed, summary.failures)
        self.assertEqual(summary.metrics["boot_ids"], ["deadbeef"])
        self.assertEqual(summary.metrics["completed_cycles"], 2)
        self.assertEqual(summary.metrics["ramp_hits_total"], 0)
        self.assertEqual(summary.metrics["guard_failures"], 0)
        self.assertTrue(summary.metrics["tx_always_disarmed"])
        self.assertEqual(summary.metrics["heap_net_delta"], -40)

    def test_reboot_detection(self) -> None:
        lines = list(_passing_soak_lines())
        lines[-3] = "  < UINFO fw=unified-r9-2 target=esp32s3 boot_id=cafebabe guard_ok=1"
        summary = soak.evaluate_soak_transcript(lines, min_cycles=2)
        self.assertFalse(summary.passed)
        self.assertFalse(summary.checks["single_boot_id"])

    def test_ramp_hit_detection(self) -> None:
        lines = list(_passing_soak_lines())
        lines[8] = "  < UCSI ok=1 frames=12 len=256 amp_mean_x100=4527 amp_std_x100=2611 ramp_detected=0 guard_ok=1"
        summary = soak.evaluate_soak_transcript(lines, min_cycles=2)
        self.assertFalse(summary.passed)
        self.assertFalse(summary.checks["ramp_hits_zero"])
        self.assertFalse(summary.checks["ucsi_ok_all"])

    def test_heap_leak_detection(self) -> None:
        lines = list(_passing_soak_lines())
        lines[-2] = "  < UMEM iram_margin=99072 bss_margin=56032 heap_int_free=110000 heap_int_min=71000 guard_ok=1"
        summary = soak.evaluate_soak_transcript(lines, min_cycles=2)
        self.assertFalse(summary.passed)
        self.assertFalse(summary.checks["heap_net_delta_bounded"])

    def test_guard_failure_detection(self) -> None:
        lines = list(_passing_soak_lines())
        lines[7] = "  < UCYCLE3 ok=1 count=2 ble_enabled=1 wifi_ok=2 sdr_ok=2 ble_ok=2 csi_ok=2 ramp_hits=0 heap_int_delta=0 guard_ok=0"
        summary = soak.evaluate_soak_transcript(lines, min_cycles=2)
        self.assertFalse(summary.passed)
        self.assertFalse(summary.checks["guard_ok_all"])
        self.assertFalse(summary.checks["ucycle3_ok_all"])

    def test_tx_armed_failure_detection(self) -> None:
        lines = list(_passing_soak_lines())
        lines[-1] = "  < UTX_STATUS build_enabled=1 armed=1 scope=all reason=manual"
        summary = soak.evaluate_soak_transcript(lines, min_cycles=2)
        self.assertFalse(summary.passed)
        self.assertFalse(summary.checks["tx_always_disarmed"])

    def test_dry_run_and_offline_log_cli(self) -> None:
        rc = soak.main(["--dry-run", "--minutes", "10"])
        self.assertEqual(rc, 0)
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            log_path = td_path / "soak.log"
            out_dir = td_path / "out"
            log_path.write_text("\n".join(_passing_soak_lines()) + "\n", encoding="utf-8")
            rc2 = soak.main(["--log", str(log_path), "--out-dir", str(out_dir), "--min-cycles", "2"])
            self.assertEqual(rc2, 0)
            summary = json.loads((out_dir / "soak_summary.json").read_text(encoding="utf-8"))
            self.assertTrue(summary["passed"])

    def test_auto_arm_disarm_before_soak_flags(self) -> None:
        args_def = soak.parse_args([])
        self.assertTrue(args_def.disarm_before_soak)
        self.assertFalse(args_def.restore_auto)
        args_opt = soak.parse_args(["--no-disarm-before-soak", "--restore-auto"])
        self.assertFalse(args_opt.disarm_before_soak)
        self.assertTrue(args_opt.restore_auto)

    def test_boot_id_scientific_hex_kept_as_string(self) -> None:
        rec = soak.parse_soak_line("  < UINFO fw=unified-r9-4 boot_id=82e07587 guard_ok=1")
        self.assertIsNotNone(rec)
        assert rec is not None
        self.assertEqual(rec[1]["boot_id"], "82e07587")
        self.assertIsInstance(rec[1]["boot_id"], str)


if __name__ == "__main__":
    unittest.main()
