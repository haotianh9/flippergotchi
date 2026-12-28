# SPDX-License-Identifier: LicenseRef-MITNC-1.0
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

    def test_optional_r8_extensions_pass_and_fail(self) -> None:
        r8_lines = [
            line.replace("ble=0", "ble=1") if line.startswith("UINFO ") else line
            for line in GOOD_TRANSCRIPT
        ] + [
            "ULTE_MIB_SELFTEST ok=1 mib0_ok=1 mib1_ok=1 mib2_ok=1 neg_pci_ok=1 neg_crc_ok=1 scratch_bytes=12288 elapsed_us=18000",
            "UBLE ok=1 lease_id=1 ms=2000 adv=126 unique_addr=27 guard_ok=1 err=0",
            "UCYCLE3 ok=1 count=5 wifi_ok=5 sdr_ok=5 ble_ok=5 csi_ok=5 ramp_hits=0 cd0c_last=0x00000007 heap_int_delta=0 guard_ok=1",
        ]
        ev = r7.evaluate_r7_session(r7.parse_transcript_lines(r8_lines))
        self.assertTrue(ev.passed, ev.failures)
        self.assertTrue(ev.checks["lte_mib_selftest_ok"])
        self.assertTrue(ev.checks["ucycle3_ok"])
        self.assertTrue(ev.checks["ble_ok"])
        self.assertEqual(ev.summary["lte_mib_selftest_count"], 1)
        self.assertEqual(ev.summary["ucycle3_count"], 1)
        self.assertEqual(ev.summary["uble_count"], 1)

        # Negative: ramp_hits inside UCYCLE3 must fail both ucycle3_ok and csi_no_ramp_bug.
        bad_c3 = [
            line.replace("ramp_hits=0", "ramp_hits=2") if line.startswith("UCYCLE3 ") else line
            for line in r8_lines
        ]
        ev_c3 = r7.evaluate_r7_session(r7.parse_transcript_lines(bad_c3))
        self.assertFalse(ev_c3.passed)
        self.assertFalse(ev_c3.checks["ucycle3_ok"])
        self.assertFalse(ev_c3.checks["csi_no_ramp_bug"])
        self.assertEqual(ev_c3.ramp_hits, 2)

        # Negative: failed ULTE_MIB_SELFTEST neg_crc_ok=0.
        bad_mib = [
            line.replace("neg_crc_ok=1", "neg_crc_ok=0") if line.startswith("ULTE_MIB_SELFTEST ") else line
            for line in r8_lines
        ]
        ev_mib = r7.evaluate_r7_session(r7.parse_transcript_lines(bad_mib))
        self.assertFalse(ev_mib.passed)
        self.assertFalse(ev_mib.checks["lte_mib_selftest_ok"])

        # Negative: failed UBLE when ble=1.
        bad_ble = [
            line.replace("ok=1 lease_id=1", "ok=0 lease_id=1") if line.startswith("UBLE ") else line
            for line in r8_lines
        ]
        ev_ble = r7.evaluate_r7_session(r7.parse_transcript_lines(bad_ble))
        self.assertFalse(ev_ble.passed)
        self.assertFalse(ev_ble.checks["ble_ok"])

    def test_optional_r8_2_nr_mib_and_ble_sum_pass_and_fail(self) -> None:
        r8_2_lines = [
            line.replace("ble=0", "ble=1") if line.startswith("UINFO ") else line
            for line in GOOD_TRANSCRIPT
        ] + [
            "UNR_MIB_SELFTEST ok=1 mib0_ok=1 mib1_ok=1 mib2_ok=1 neg_pci_ok=1 neg_crc_ok=1 scratch_bytes=32768 elapsed_us=25000",
            "BLE_SUM ADV:42 UNIQ:11 RSSI_MIN:-95 RSSI_MAX:-34 RSSI_MEAN:-71",
        ]
        ev = r7.evaluate_r7_session(r7.parse_transcript_lines(r8_2_lines))
        self.assertTrue(ev.passed, ev.failures)
        self.assertTrue(ev.checks["nr_mib_selftest_ok"])
        self.assertTrue(ev.checks["ble_sum_ok"])
        self.assertEqual(ev.summary["nr_mib_selftest_count"], 1)
        self.assertEqual(ev.summary["ble_sum_count"], 1)

        bad_nr_mib = [
            line.replace("neg_pci_ok=1", "neg_pci_ok=0") if line.startswith("UNR_MIB_SELFTEST ") else line
            for line in r8_2_lines
        ]
        ev_nr = r7.evaluate_r7_session(r7.parse_transcript_lines(bad_nr_mib))
        self.assertFalse(ev_nr.passed)
        self.assertFalse(ev_nr.checks["nr_mib_selftest_ok"])

        bad_ble_sum = [
            line.replace("RSSI_MIN:-95 RSSI_MAX:-34", "RSSI_MIN:-20 RSSI_MAX:-90")
            if line.startswith("BLE_SUM ")
            else line
            for line in r8_2_lines
        ]
        ev_bs = r7.evaluate_r7_session(r7.parse_transcript_lines(bad_ble_sum))
        self.assertFalse(ev_bs.passed)
        self.assertFalse(ev_bs.checks["ble_sum_ok"])

    def test_optional_r8_3_cell_sum_and_selftest_pass_and_fail(self) -> None:
        r8_3_lines = list(GOOD_TRANSCRIPT) + [
            "CELL_SUM RAT:LTE FREQ:2140 DET:0 PCI:0 SF:-1 PAPR_X10:169 CORR_X1000:150 BURSTS:12",
            "CELL_SUM RAT:NR FREQ:2140 DET:1 PCI:502 SF:-1 PAPR_X10:182 CORR_X1000:612 BURSTS:8",
            "CELL_SELFTEST LTE_PSS:1 LTE_CELL:1 LTE_MIB:1 NR_SYNC:1 NR_MIB:1 OK:1",
        ]
        ev = r7.evaluate_r7_session(r7.parse_transcript_lines(r8_3_lines))
        self.assertTrue(ev.passed, ev.failures)
        self.assertTrue(ev.checks["cell_sum_ok"])
        self.assertTrue(ev.checks["cell_selftest_ok"])
        self.assertEqual(ev.summary["cell_sum_count"], 2)
        self.assertEqual(ev.summary["cell_selftest_count"], 1)

        bad_cell_st = [
            line.replace("NR_MIB:1 OK:1", "NR_MIB:0 OK:0") if line.startswith("CELL_SELFTEST ") else line
            for line in r8_3_lines
        ]
        ev_st = r7.evaluate_r7_session(r7.parse_transcript_lines(bad_cell_st))
        self.assertFalse(ev_st.passed)
        self.assertFalse(ev_st.checks["cell_selftest_ok"])

        bad_cell_sum = [
            line.replace("RAT:LTE", "RAT:UMTS") if line.startswith("CELL_SUM RAT:LTE") else line
            for line in r8_3_lines
        ]
        ev_cs = r7.evaluate_r7_session(r7.parse_transcript_lines(bad_cell_sum))
        self.assertFalse(ev_cs.passed)
        self.assertFalse(ev_cs.checks["cell_sum_ok"])

    def test_require_cell_flag_enforces_fgcell_records(self) -> None:
        # Missing CELL_* fails when require_cell=True (and CLI --cell returns 1).
        ev_missing = r7.evaluate_r7_session(
            r7.parse_transcript_lines(GOOD_TRANSCRIPT), require_cell=True
        )
        self.assertFalse(ev_missing.passed)
        self.assertFalse(ev_missing.checks["cell_sum_ok"])
        self.assertFalse(ev_missing.checks["cell_selftest_ok"])

        full_cell = list(GOOD_TRANSCRIPT) + [
            "CELL_SELFTEST LTE_PSS:1 LTE_CELL:1 LTE_MIB:1 NR_SYNC:1 NR_MIB:1 OK:1",
            "CELL_SUM RAT:LTE FREQ:2140 DET:0 PCI:0 SF:-1 PAPR_X10:169 CORR_X1000:150 BURSTS:12",
            "CELL_SUM RAT:NR FREQ:2140 DET:0 PCI:0 SF:-1 PAPR_X10:172 CORR_X1000:180 BURSTS:8",
        ]
        ev_ok = r7.evaluate_r7_session(
            r7.parse_transcript_lines(full_cell), require_cell=True
        )
        self.assertTrue(ev_ok.passed, ev_ok.failures)
        self.assertTrue(ev_ok.checks["cell_sum_ok"])
        self.assertTrue(ev_ok.checks["cell_selftest_ok"])

        # Wrong burst count fails require_cell=True.
        bad_bursts = [
            line.replace("BURSTS:12", "BURSTS:4") if "RAT:LTE" in line else line
            for line in full_cell
        ]
        ev_bb = r7.evaluate_r7_session(
            r7.parse_transcript_lines(bad_bursts), require_cell=True
        )
        self.assertFalse(ev_bb.passed)
        self.assertFalse(ev_bb.checks["cell_sum_ok"])

        # CLI --cell pass and fail against transcript files.
        with tempfile.TemporaryDirectory() as tmp:
            ok_log = Path(tmp) / "cell_ok.log"
            ok_log.write_text("\n".join(full_cell) + "\n", encoding="utf-8")
            proc_ok = subprocess.run(
                [sys.executable, "-B", str(ROOT / "tools" / "test_unified_r7.py"),
                 "--log", str(ok_log), "--cell"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stderr)
            self.assertTrue(json.loads(proc_ok.stdout)["passed"])

            miss_log = Path(tmp) / "cell_miss.log"
            miss_log.write_text("\n".join(GOOD_TRANSCRIPT) + "\n", encoding="utf-8")
            proc_miss = subprocess.run(
                [sys.executable, "-B", str(ROOT / "tools" / "test_unified_r7.py"),
                 "--log", str(miss_log), "--cell"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc_miss.returncode, 1)
            self.assertFalse(json.loads(proc_miss.stdout)["passed"])

    def test_lab_tx_flag_accepts_lab_build_uinfo(self) -> None:
        lab_lines = [
            line.replace("rx_only=1", "rx_only=0 lab_tx=1") if line.startswith("UINFO ") else line
            for line in GOOD_TRANSCRIPT
        ]
        ev_strict = r7.evaluate_r7_session(r7.parse_transcript_lines(lab_lines))
        self.assertFalse(ev_strict.passed)
        self.assertFalse(ev_strict.checks["rx_only_reported"])

        ev_lab = r7.evaluate_r7_session(r7.parse_transcript_lines(lab_lines), allow_lab_tx=True)
        self.assertTrue(ev_lab.passed, ev_lab.failures)
        self.assertTrue(ev_lab.checks["rx_only_reported"])

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "lab.log"
            p.write_text("\n".join(lab_lines) + "\n", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-B", str(ROOT / "tools" / "test_unified_r7.py"),
                 "--log", str(p), "--lab-tx"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(json.loads(proc.stdout)["passed"])


if __name__ == "__main__":
    unittest.main()
