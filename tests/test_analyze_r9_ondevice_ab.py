# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for analysis/analyze_r9_ondevice_ab.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import analyze_r9_ondevice_ab as ab  # noqa: E402

SAMPLE_LINES = [
    "UINFO fw=unified-r9-0 lab_tx=1 ble=1",
    "USCHED ok=1 policy=rr profile=4service budget_ms=15000 elapsed_ms=15100 steps=47 dwell_ms=14160 overhead_ms=940 duty_pct_x10=938 ov_pct_x10=62 misses=0 utility_x100=18000 ramp_hits=0 svc_steps=12,12,12,11,0,0 heap_start=122784 heap_end=122784 heap_delta=0 guard_ok=1",
    "  < USCHED ok=1 policy=rr profile=4service budget_ms=15000 elapsed_ms=15200 steps=48 dwell_ms=14280 overhead_ms=920 duty_pct_x10=939 ov_pct_x10=61 misses=0 utility_x100=18500 ramp_hits=0 svc_steps=12,12,12,12,0,0 heap_start=122784 heap_end=122784 heap_delta=0 guard_ok=1",
    "USCHED ok=1 policy=edf profile=4service budget_ms=15000 elapsed_ms=15050 steps=58 dwell_ms=14090 overhead_ms=960 duty_pct_x10=936 ov_pct_x10=64 misses=0 utility_x100=19000 ramp_hits=0 svc_steps=15,18,10,15,0,0 heap_start=122784 heap_end=122784 heap_delta=0 guard_ok=1",
    "USCHED ok=1 policy=ucb profile=6service budget_ms=15000 elapsed_ms=15020 steps=120 dwell_ms=14450 overhead_ms=570 duty_pct_x10=962 ov_pct_x10=38 misses=3 utility_x100=25000 ramp_hits=0 svc_steps=40,50,10,10,5,5 heap_start=122784 heap_end=122784 heap_delta=0 guard_ok=1",
]


class AnalyzeR9OnDeviceAbTest(unittest.TestCase):
    def test_parse_and_aggregate_separates_measured_vs_simulated(self) -> None:
        recs = ab.parse_usched_lines(SAMPLE_LINES)
        self.assertEqual(len(recs), 4)
        self.assertEqual(recs[0]["leases"], 47)
        self.assertEqual(recs[0]["svc_steps"], [12, 12, 12, 11, 0, 0])
        self.assertIs(recs[0]["simulated"], False)

        rep = ab.analyze_ab_records(recs, sim_seeds=2)
        self.assertEqual(rep["total_runs"], 4)
        self.assertTrue(rep["all_runs_ok"])
        self.assertEqual(rep["total_ramp_hits"], 0)
        self.assertFalse(rep["any_heap_drift"])

        rr = rep["profiles"]["4service"]["rr"]
        self.assertEqual(rr["measured_on_silicon"]["source"], "measured_on_silicon")
        self.assertIs(rr["measured_on_silicon"]["simulated"], False)
        self.assertEqual(rr["measured_on_silicon"]["runs"], 2)
        self.assertAlmostEqual(rr["measured_on_silicon"]["leases"]["mean"], 47.5, places=1)
        self.assertIs(rr["simulated_replay"]["simulated"], True)
        self.assertEqual(rr["simulated_replay"]["parameter_source"], "measured_s3_hardware")
        self.assertIsNotNone(rr["delta_dwell_pct"])
        self.assertIsNotNone(rr["delta_misses"])

        ucb6 = rep["profiles"]["6service"]["ucb"]
        self.assertIs(ucb6["simulated_replay"]["simulated"], True)
        self.assertEqual(ucb6["measured_on_silicon"]["misses"]["mean"], 3.0)

    def test_detects_ramp_hit_and_heap_drift(self) -> None:
        bad = [
            SAMPLE_LINES[1]
            .replace("ramp_hits=0", "ramp_hits=1")
            .replace("heap_delta=0", "heap_delta=-256")
        ]
        rep = ab.analyze_ab_records(ab.parse_usched_lines(bad), sim_seeds=1)
        self.assertEqual(rep["total_ramp_hits"], 1)
        self.assertTrue(rep["any_heap_drift"])

    def test_cli_selftest_markdown_and_json_out(self) -> None:
        script = ROOT / "analysis" / "analyze_r9_ondevice_ab.py"
        p_st = subprocess.run(
            [sys.executable, "-B", str(script), "--selftest"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(p_st.returncode, 0, p_st.stderr)
        self.assertIn("selftest OK", p_st.stdout)

        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "ab.log"
            out_json = Path(tmp) / "ab.json"
            log.write_text("\n".join(SAMPLE_LINES) + "\n", encoding="utf-8")
            p = subprocess.run(
                [sys.executable, "-B", str(script), "--log", str(log),
                 "--sim-seeds", "2", "--json-out", str(out_json), "--markdown"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("Meas. Dwell %", p.stdout)
            self.assertIn("Sim. Dwell %", p.stdout)
            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(data["total_runs"], 4)


if __name__ == "__main__":
    unittest.main()
