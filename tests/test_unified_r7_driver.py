"""Offline unit tests for tools/test_unified_r7.py (no serial hardware)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import test_unified_r7 as r7  # noqa: E402

GOOD_TRANSCRIPT = [
    "UINFO fw=unified-r7-1 idf=v6.1.1 rx_only=1 ble=0 boot_id=a1b2c3d4",
    "UMEM iram_margin=121600 data_margin=99814 bss_margin=80912 guard_ok=1 guard_b0=1 guard_b1=1 guard_b2=1 heap_int_free=147836",
    "ULTE_PSS_SELFTEST ok=1 nid0=1 nid1=1 nid2=1 neg_rejected=1 scratch_bytes=18436 elapsed_us=69125",
    "ULTE_CELL_SELFTEST ok=1 pci0=0 pci1=217 pci2=503 sf0=0 sf1=5 sf2=5 neg_rejected=1 scratch_bytes=20480 elapsed_us=85000",
    "UNR_SYNC_SELFTEST ok=1 pci0=0 pci1=502 pci2=1007 neg_rejected=1 scratch_bytes=32768 elapsed_us=92000",
    "ULTE_SCAN ok=1 freq=2140 detected=0",
    "UNR_SCAN ok=1 freq=2140 detected=0",
    "UTASK stats admitted=2 rejected=0 completed=2 failed=0 canceled=0 deadline_misses=0 restoration_failures=0",
    "UOBS obs_id=1 source_kind=lte_rx valid=0 crc32=1234abcd",
    "UCSI ok=1 frames=12 len=128 first_word_invalid=1 b0=1 b1=-2 b2=3 b3=4 b4=-1 b5=2 b6=0 b7=3 amp_mean_x100=1024 amp_std_x100=588 ramp_detected=0 distinct_means=9 guard_ok=1",
    "UCYCLE ok=1 count=5 wifi_first=1 heap_int_delta=0 guard_ok=1",
    "UINFO fw=unified-r7-1 idf=v6.1.1 rx_only=1 ble=0 boot_id=a1b2c3d4",
    "UMEM iram_margin=121600 data_margin=99814 bss_margin=80912 guard_ok=1 guard_b0=1 guard_b1=1 guard_b2=1 heap_int_free=147836",
]


class UnifiedR7DriverTest(unittest.TestCase):
    def test_passing_transcript(self) -> None:
        ev = r7.evaluate_r7_session(r7.parse_transcript_lines(GOOD_TRANSCRIPT))
        self.assertTrue(ev.passed, ev.failures)
        self.assertEqual(ev.ramp_hits, 0)
        self.assertEqual(ev.boot_ids, ["a1b2c3d4"])
        self.assertEqual(ev.failures, [])

    def test_detects_ramp_bug_in_ucsi_and_csi_sum(self) -> None:
        bad_ucsi = [
            line.replace("amp_mean_x100=1024 amp_std_x100=588 ramp_detected=0",
                         "amp_mean_x100=4527 amp_std_x100=2611 ramp_detected=1")
            for line in GOOD_TRANSCRIPT
        ]
        ev = r7.evaluate_r7_session(r7.parse_transcript_lines(bad_ucsi))
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["csi_no_ramp_bug"])
        self.assertEqual(ev.ramp_hits, 1)

        bad_csisum = list(GOOD_TRANSCRIPT) + [
            "CSI_SUM CH:6 RSSI:-46 MAC:00:00:00:00:00:00 LEN:128 AMP_MEAN_X100:4527 AMP_STD_X100:2611"
        ]
        ev2 = r7.evaluate_r7_session(r7.parse_transcript_lines(bad_csisum))
        self.assertFalse(ev2.passed)
        self.assertFalse(ev2.checks["csi_no_ramp_bug"])
        self.assertEqual(ev2.ramp_hits, 1)

    def test_detects_failed_selftest(self) -> None:
        bad = [
            line.replace("neg_rejected=1 scratch_bytes=32768", "neg_rejected=0 scratch_bytes=32768")
            for line in GOOD_TRANSCRIPT
        ]
        ev = r7.evaluate_r7_session(r7.parse_transcript_lines(bad))
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["nr_sync_selftest_ok"])

    def test_detects_unplanned_reboot(self) -> None:
        bad = list(GOOD_TRANSCRIPT)
        bad[-2] = "UINFO fw=unified-r7-1 idf=v6.1.1 rx_only=1 ble=0 boot_id=deadbeef"
        ev = r7.evaluate_r7_session(r7.parse_transcript_lines(bad))
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["no_unplanned_reboot"])
        self.assertEqual(ev.boot_ids, ["a1b2c3d4", "deadbeef"])

    def test_detects_heap_drift(self) -> None:
        bad = [line.replace("heap_int_delta=0", "heap_int_delta=-512") for line in GOOD_TRANSCRIPT]
        ev = r7.evaluate_r7_session(r7.parse_transcript_lines(bad))
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["cycles_ok"])

    def test_strips_uart_rx_prefix(self) -> None:
        prefixed = [f"  < {line}" for line in GOOD_TRANSCRIPT]
        ev = r7.evaluate_r7_session(r7.parse_transcript_lines(prefixed))
        self.assertTrue(ev.passed, ev.failures)
        self.assertEqual(ev.boot_ids, ["a1b2c3d4"])
        self.assertEqual(ev.ramp_hits, 0)

    def test_cli_log_mode_pass_and_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ok_log = Path(tmp) / "ok.log"
            ok_log.write_text("\n".join(GOOD_TRANSCRIPT) + "\n", encoding="utf-8")
            out_json = Path(tmp) / "out.json"
            proc = subprocess.run(
                [sys.executable, "-B", str(ROOT / "tools" / "test_unified_r7.py"),
                 "--log", str(ok_log), "--out", str(out_json)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertTrue(payload["passed"])

            fail_log = Path(tmp) / "fail.log"
            fail_log.write_text(
                "\n".join(GOOD_TRANSCRIPT).replace("amp_mean_x100=1024 amp_std_x100=588",
                                                   "amp_mean_x100=4527 amp_std_x100=2611") + "\n",
                encoding="utf-8",
            )
            proc2 = subprocess.run(
                [sys.executable, "-B", str(ROOT / "tools" / "test_unified_r7.py"),
                 "--log", str(fail_log)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc2.returncode, 1)
            self.assertFalse(json.loads(proc2.stdout)["passed"])


if __name__ == "__main__":
    unittest.main()
