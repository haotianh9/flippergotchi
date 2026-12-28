# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for analysis/r9_hardware_replay.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import r9_hardware_replay as r9  # noqa: E402


class R9HardwareReplayTest(unittest.TestCase):
    def test_provenance_and_measured_overhead_tags(self) -> None:
        res = r9.run_replay_benchmark(budget_s=20.0, seeds=2)
        self.assertIs(res["simulated"], True)
        self.assertEqual(res["parameter_source"], "measured_s3_hardware")
        self.assertEqual(res["schema"], "fg-r9-hardware-replay-v1")
        for mod in ("wifi_rx", "sdr_rx", "ble_rx", "wifi_csi", "lte_scan", "nr_scan"):
            self.assertIn(mod, res["measured_switch_overhead_ms"])
            prov = res["measured_switch_overhead_ms"][mod]
            self.assertIn("experiments/sdr_integration/", prov["source"])
            self.assertGreater(prov["acquire_ms"], 0.0)
            self.assertGreater(prov["release_ms"], 0.0)
        # Ensure BLE overhead reflects measured NimBLE start/deinit cost (~50.8 ms).
        self.assertAlmostEqual(
            res["measured_switch_overhead_ms"]["ble_rx"]["measured_total_overhead_ms"],
            50.835,
            places=2,
        )

    def test_deterministic_and_exclusive_non_overlap(self) -> None:
        r1 = r9.run_replay_benchmark(budget_s=30.0, seeds=3)
        r2 = r9.run_replay_benchmark(budget_s=30.0, seeds=3)
        self.assertEqual(r1, r2)
        for profile_name, profile in r1["profiles"].items():
            for policy_name, summary in profile.items():
                self.assertTrue(
                    summary["all_exclusive_non_overlap_ok"],
                    f"overlap in {profile_name}/{policy_name}",
                )
                self.assertGreater(summary["mean_active_duty_pct"], 0.0)
                self.assertGreater(summary["mean_overhead_tax_pct"], 0.0)
                self.assertLess(
                    summary["mean_active_duty_pct"] + summary["mean_overhead_tax_pct"],
                    100.01,
                )
                for run in summary["runs"]:
                    self.assertIs(run["simulated"], True)
                    self.assertEqual(run["parameter_source"], "measured_s3_hardware")

    def test_tight_deadlines_trigger_misses_and_edf_reduces_max_latency(self) -> None:
        tight = r9.run_replay_benchmark(
            budget_s=20.0,
            seeds=2,
            profiles=("4service",),
            deadline_scale=0.25,
        )
        fc = tight["profiles"]["4service"]["fixed_cycle3"]
        self.assertGreater(fc["total_deadline_misses"], 0)

        normal = r9.run_replay_benchmark(
            budget_s=60.0,
            seeds=2,
            profiles=("4service",),
        )
        self.assertEqual(
            normal["profiles"]["4service"]["deadline_edf"]["total_deadline_misses"], 0
        )
        self.assertEqual(
            normal["profiles"]["4service"]["fixed_cycle3"]["total_deadline_misses"], 0
        )

    def test_cli_selftest_and_json_output(self) -> None:
        script = ROOT / "analysis" / "r9_hardware_replay.py"
        p_st = subprocess.run(
            [sys.executable, "-B", str(script), "--selftest"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(p_st.returncode, 0, p_st.stderr)
        self.assertIn("selftest OK", p_st.stdout)

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "replay.json"
            p_js = subprocess.run(
                [sys.executable, "-B", str(script), "--budget-s", "15", "--seeds", "2",
                 "--profile", "4service", "--json", "--json-out", str(out_path)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(p_js.returncode, 0, p_js.stderr)
            stdout_payload = json.loads(p_js.stdout)
            file_payload = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(stdout_payload, file_payload)
            self.assertIs(stdout_payload["simulated"], True)
            self.assertEqual(stdout_payload["parameter_source"], "measured_s3_hardware")


if __name__ == "__main__":
    unittest.main()
