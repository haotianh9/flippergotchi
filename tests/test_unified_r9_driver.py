# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for tools/test_unified_r9.py (no serial hardware)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import test_unified_r9 as r9  # noqa: E402

SAMPLE_LINES = [
    "  < UINFO fw=unified-r9-0 target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 ble=1 boot_id=aabbccdd",
    "  < UTX_SELFTEST ok=1 boot_disarmed=1 bad_args=1 wrong_scope=1 expiry=1 manual_disarm=1 fault_disarm=1",
    "  < UTX_STATUS build_enabled=1 armed=0 scope=none scope_mask=0x00 remaining_ms=0 arm_count=0 disarm_count=0 deny_count=0 expiry_count=0 reason=boot",
    "  < FGSCAN ERR TX_DISARMED",
    "  < UWIFI_ACTIVE ok=0 lease_id=0 channel=0 ap_count=0 elapsed_us=12 guard_ok=1 step=tx_gate err=259",
    "  < UBLE_ADV ok=0 enabled=1 lease_id=0 ms=1000 elapsed_us=10 guard_ok=1 step=tx_gate err=259",
    "  < UTX_ARM ok=1 scope=ble_adv ms=10000 err=0",
    "  < UBLE_ADV ok=1 enabled=1 lease_id=1 ms=1000 elapsed_us=1012000 guard_ok=1 step=ok err=0",
    "  < UTX_DISARM ok=1",
    "  < UTX_STATUS build_enabled=1 armed=0 scope=none scope_mask=0x00 remaining_ms=0 arm_count=1 disarm_count=1 deny_count=2 expiry_count=0 reason=manual",
    "  < UTX_ARM ok=1 scope=wifi_scan ms=15000 err=0",
    "  < FGSCAN RESULT TYPE:ACTIVE SSID:SYNTH_TEST_AP BSSID:02:00:00:00:00:01 CH:6 RSSI:-50",
    "  < UWIFI_ACTIVE ok=1 lease_id=2 channel=0 ap_count=1 elapsed_us=1800000 guard_ok=1 step=ok err=0",
    "  < UTX_STATUS build_enabled=1 armed=0 scope=none scope_mask=0x00 remaining_ms=0 arm_count=2 disarm_count=2 deny_count=2 expiry_count=0 reason=stop",
    "  < USCHED_SELFTEST ok=1 parse=1 rr=1 edf=1 ucb=1 deadline=1",
    "  < USCHED ok=1 policy=rr profile=4service budget_ms=15000 elapsed_ms=15020 steps=12 dwell_ms=14100 overhead_ms=920 duty_pct_x10=938 ov_pct_x10=61 misses=0 utility_x100=12345 ramp_hits=0 svc_steps=3,3,3,3,0,0 heap_start=120000 heap_end=120000 heap_delta=0 guard_ok=1",
    "  < USCHED ok=1 policy=edf profile=4service budget_ms=15000 elapsed_ms=15010 steps=13 dwell_ms=14250 overhead_ms=760 duty_pct_x10=949 ov_pct_x10=50 misses=0 utility_x100=13100 ramp_hits=0 svc_steps=4,3,3,3,0,0 heap_start=120000 heap_end=120000 heap_delta=0 guard_ok=1",
]


class TestUnifiedR9Driver(unittest.TestCase):
    def test_full_sample_passes_and_redacts_ssid_bssid(self) -> None:
        records = r9.parse_r9_transcript(SAMPLE_LINES)
        ev = r9.evaluate_r9_session(records)
        self.assertTrue(ev.passed, ev.failures)
        self.assertEqual(ev.summary["fgscan_active_result_count"], 1)
        self.assertEqual(ev.summary["ramp_hits_total"], 0)
        blob = json.dumps({"records": records, "summary": ev.summary})
        self.assertNotIn("SYNTH_TEST_AP", blob)
        self.assertNotIn("02:00:00:00:00:01", blob)

    def test_missing_disarmed_reject_fails(self) -> None:
        filtered = [l for l in SAMPLE_LINES if "TX_DISARMED" not in l]
        ev = r9.evaluate_r9_session(r9.parse_r9_transcript(filtered))
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["fail_closed_disarmed_reject"])

    def test_nonzero_heap_delta_or_ramp_hit_fails(self) -> None:
        bad = [
            l.replace("heap_delta=0", "heap_delta=-128")
            if "policy=edf" in l
            else l
            for l in SAMPLE_LINES
        ]
        ev = r9.evaluate_r9_session(r9.parse_r9_transcript(bad))
        self.assertFalse(ev.passed)
        self.assertFalse(ev.checks["usched_runs_clean"])

        bad_ramp = [
            l.replace("ramp_hits=0", "ramp_hits=1")
            if "policy=rr" in l
            else l
            for l in SAMPLE_LINES
        ]
        ev2 = r9.evaluate_r9_session(r9.parse_r9_transcript(bad_ramp))
        self.assertFalse(ev2.passed)
        self.assertEqual(ev2.summary["ramp_hits_total"], 1)

    def test_field_mode_skips_lab_tx_checks(self) -> None:
        field_lines = [
            "UINFO fw=unified-r9-0 target=esp32s3 rx_only=1 lab_tx=0 ble=1",
            "USCHED_SELFTEST ok=1 parse=1 rr=1 edf=1 ucb=1 deadline=1",
            "USCHED ok=1 policy=ucb profile=6service budget_ms=15000 elapsed_ms=15005 steps=10 dwell_ms=14000 overhead_ms=1005 duty_pct_x10=933 ov_pct_x10=66 misses=1 utility_x100=9999 ramp_hits=0 heap_delta=0 guard_ok=1",
        ]
        ev = r9.evaluate_r9_session(
            r9.parse_r9_transcript(field_lines),
            require_lab_tx=False,
            require_sched=True,
        )
        self.assertTrue(ev.passed, ev.failures)

    def test_accepts_both_r9_0_and_r9_1_banners(self) -> None:
        for fw in ("unified-r9-1", "unified-r9-4", "unified-rc1-0"):
            lines = [l.replace("fw=unified-r9-0", f"fw={fw}") for l in SAMPLE_LINES]
            ev = r9.evaluate_r9_session(r9.parse_r9_transcript(lines))
            self.assertTrue(ev.passed, f"{fw}: {ev.failures}")
            self.assertTrue(ev.checks["uinfo_fw_r9"])

    def test_r9_2_cell_e2e_sweep_and_join_records(self) -> None:
        r9_2_lines = [
            l.replace("fw=unified-r9-0", "fw=unified-r9-2") for l in SAMPLE_LINES
        ] + [
            "  < ULTE_E2E_SELFTEST ok=1 pss_ok=1 sss_ok=1 mib_ok=1 pci=149 sfn=348 bw_x10=100 neg_ok=1 elapsed_us=120000",
            "  < UNR_E2E_SELFTEST ok=1 sync_ok=1 mib_ok=1 pci=507 sfn=612 scs=15 neg_ok=1 elapsed_us=135000",
            "  < CELL_SWEEP_CH rat=lte freq=1845 det=0 pci=0 mib_ok=0 sfn=0 papr_db=9.12 corr=0.120 bursts=2",
            "  < UCELL_SWEEP ok=1 rat=lte channels=10 detected=0 best_freq=1845 best_papr_db=9.12 elapsed_us=500000 guard_ok=1",
            "  < WIFI_EVENT EVENT:CONNECT_FAIL DETAIL:TX_DISARMED",
            "  < WIFI_STATUS STATE:CONNECTED CH:6 RSSI:-52",
            "  < RSSI_LINK RSSI:-52",
        ]
        ev = r9.evaluate_r9_session(r9.parse_r9_transcript(r9_2_lines), require_cell_e2e=True)
        self.assertTrue(ev.passed, ev.failures)
        self.assertTrue(ev.checks["lte_e2e_selftest_ok"])
        self.assertTrue(ev.checks["nr_e2e_selftest_ok"])
        self.assertTrue(ev.checks["cell_sweep_ok"])
        self.assertEqual(ev.summary["cell_sweep_ch_count"], 1)
        self.assertEqual(ev.summary["join_tx_disarmed_count"], 1)

        # Missing cell E2E fails when require_cell_e2e=True, passes when False (backward compat).
        ev_missing = r9.evaluate_r9_session(r9.parse_r9_transcript(SAMPLE_LINES), require_cell_e2e=True)
        self.assertFalse(ev_missing.passed)
        self.assertFalse(ev_missing.checks["lte_e2e_selftest_ok"])

        # mib_ok=0 triggers failure automatically even without --require-cell-e2e.
        bad_e2e = [
            l.replace("mib_ok=1", "mib_ok=0") if l.startswith("  < ULTE_E2E_SELFTEST") else l
            for l in r9_2_lines
        ]
        ev_bad = r9.evaluate_r9_session(r9.parse_r9_transcript(bad_e2e))
        self.assertFalse(ev_bad.passed)
        self.assertFalse(ev_bad.checks["lte_e2e_selftest_ok"])

    def test_r9_3_sdr_tx_records_and_compat(self) -> None:
        r9_3_lines = [
            l.replace("fw=unified-r9-0", "fw=unified-r9-3") for l in SAMPLE_LINES
        ] + [
            "  < USDR_TX_CAPS enabled=1 freq_min=1842 freq_max=2700 bands_4ghz_5ghz_hw_supported=0",
            "  < USDR_TX_SELFTEST ok=1",
            "  < USDR_TX ok=1 freq=2437 wf=cw gain=0 bursts=20 bursts_done=20 pll_ok=1 guard_ok=1",
            "  < FGSDR TX ERR TX_DISARMED",
            "  < FGSDR TX FREQ:2437 WF:cw GAIN:0 BURSTS:20 PLL:1 TX_US:1024",
        ]
        recs = r9.parse_r9_transcript(r9_3_lines)
        cmds = [c for c, _ in recs]
        for expected in ("USDR_TX_CAPS", "USDR_TX_SELFTEST", "USDR_TX", "FGSDR_TX"):
            self.assertIn(expected, cmds)
        ev = r9.evaluate_r9_session(recs)
        self.assertTrue(ev.passed, ev.failures)

    def test_lab_auto_arm_boot_and_disarm_flow(self) -> None:
        auto_lines = [
            "  < UINFO fw=unified-r9-3 target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 sdr_tx=1 auto_tx=1 ble=1 boot_id=aabbccdd",
            "  < UTX_SELFTEST ok=1 boot_disarmed=1 bad_args=1 wrong_scope=1 expiry=1 manual_disarm=1 fault_disarm=1",
            "  < UTX_STATUS build_enabled=1 armed=1 auto_arm=1 scope=all scope_mask=0x0f remaining_ms=0 arm_count=0 disarm_count=0 deny_count=0 expiry_count=0 reason=lab_auto",
            "  < UBLE_ADV ok=1 enabled=1 lease_id=1 ms=1000 elapsed_us=1012000 guard_ok=1 step=ok err=0",
            "  < UTX_DISARM ok=1",
            "  < UTX_STATUS build_enabled=1 armed=0 auto_arm=0 scope=none scope_mask=0x00 remaining_ms=0 arm_count=0 disarm_count=1 deny_count=0 expiry_count=0 reason=manual",
            "  < FGSCAN ERR TX_DISARMED",
            "  < UWIFI_ACTIVE ok=0 lease_id=0 channel=0 ap_count=0 elapsed_us=12 guard_ok=1 step=tx_gate err=259",
            "  < UTX_ARM ok=1 scope=wifi_scan ms=15000 err=0",
            "  < FGSCAN RESULT TYPE:ACTIVE SSID:SYNTH_TEST_AP BSSID:02:00:00:00:00:01 CH:6 RSSI:-50",
            "  < UWIFI_ACTIVE ok=1 lease_id=2 channel=0 ap_count=1 elapsed_us=1800000 guard_ok=1 step=ok err=0",
            "  < UTX_STATUS build_enabled=1 armed=0 auto_arm=0 scope=none scope_mask=0x00 remaining_ms=0 arm_count=1 disarm_count=2 deny_count=2 expiry_count=0 reason=stop",
            "  < USCHED_SELFTEST ok=1 parse=1 rr=1 edf=1 ucb=1 deadline=1",
            "  < USCHED ok=1 policy=edf profile=4service budget_ms=15000 elapsed_ms=15010 steps=13 dwell_ms=14250 overhead_ms=760 duty_pct_x10=949 ov_pct_x10=50 misses=0 utility_x100=13100 ramp_hits=0 heap_delta=0 guard_ok=1",
        ]
        ev = r9.evaluate_r9_session(r9.parse_r9_transcript(auto_lines))
        self.assertTrue(ev.passed, ev.failures)
        self.assertTrue(ev.summary["boot_auto_arm"])
        self.assertTrue(ev.checks["utx_boot_disarmed"])

        # Auto-arm build that wrongly boots armed=0 fails the check.
        bad_auto = [
            l.replace("armed=1 auto_arm=1", "armed=0 auto_arm=1") for l in auto_lines
        ]
        ev_bad = r9.evaluate_r9_session(r9.parse_r9_transcript(bad_auto))
        self.assertFalse(ev_bad.passed)
        self.assertFalse(ev_bad.checks["utx_boot_disarmed"])


if __name__ == "__main__":
    unittest.main()
