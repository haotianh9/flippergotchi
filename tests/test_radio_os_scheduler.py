# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for the R9 passive sensing scheduler simulator."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import radio_os_scheduler as sched  # noqa: E402


class RadioOsSchedulerSimTest(unittest.TestCase):
    def test_switch_overheads_match_measured_s3_constants(self) -> None:
        self.assertEqual(sched.SWITCH_OVERHEAD_MS["wifi_rx"], (8.0, 3.0))
        self.assertEqual(sched.SWITCH_OVERHEAD_MS["sdr_rx"], (4.0, 0.2))
        self.assertEqual(sched.SWITCH_OVERHEAD_MS["lte_pss"], (5.0, 0.5))

    def test_deterministic_and_exclusive_non_overlap(self) -> None:
        slots = sched.build_environment("mixed_dynamic", seed=3)
        for policy in ("adaptive", "round_robin", "wifi_only"):
            a = sched.simulate_policy(policy, slots, budget_ms=20_000.0, seed=3)
            b = sched.simulate_policy(policy, slots, budget_ms=20_000.0, seed=3)
            self.assertEqual(a, b)
            self.assertTrue(a["simulated"])
            self.assertTrue(a["exclusive_non_overlap_ok"])
            self.assertLessEqual(a["elapsed_ms"], 20_000.0 + 1e-6)
            self.assertAlmostEqual(a["overhead_ms"] + a["dwell_ms"], a["elapsed_ms"], places=2)

    def test_wifi_only_never_schedules_sdr_or_lte(self) -> None:
        slots = sched.build_environment("mixed_dynamic", seed=1)
        res = sched.simulate_policy("wifi_only", slots, budget_ms=15_000.0, seed=1)
        self.assertEqual(res["modality_leases"]["sdr_rx"], 0)
        self.assertEqual(res["modality_leases"]["lte_pss"], 0)
        self.assertGreater(res["modality_leases"]["wifi_rx"], 0)

    def test_adaptive_beats_baselines_in_heterogeneous_worlds(self) -> None:
        report = sched.run_benchmark(budget_s=60.0, seeds=5)
        self.assertTrue(report["simulated"])
        for env in ("mixed_dynamic", "lte_sparse"):
            ev = report["environments"][env]
            self.assertGreater(
                ev["adaptive"]["mean_utility_per_sec"],
                ev["round_robin"]["mean_utility_per_sec"],
                f"expected adaptive > round_robin in {env}",
            )
            self.assertGreater(
                ev["adaptive"]["mean_utility_per_sec"],
                ev["wifi_only"]["mean_utility_per_sec"],
                f"expected adaptive > wifi_only in {env}",
            )

    def test_uniform_negative_control_is_bounded(self) -> None:
        report = sched.run_benchmark(budget_s=60.0, seeds=5, environments=("uniform_control",))
        ev = report["environments"]["uniform_control"]
        # With identical slot rates/dwells, adaptive should stay within a tight band
        # of round_robin (no fabricated massive win; small edge comes only from lower switch cost).
        self.assertLess(abs(ev["adaptive_vs_round_robin_pct"]), 15.0)

    def test_cli_json_out_labels_simulated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "r9_sim.json"
            proc = subprocess.run(
                [
                    sys.executable, "-B",
                    str(ROOT / "analysis" / "radio_os_scheduler.py"),
                    "--budget-s", "20",
                    "--seeds", "2",
                    "--json-out", str(out),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema"], "fg-r9-scheduler-sim-v1")
            self.assertTrue(payload["simulated"])
            self.assertIn("mixed_dynamic", payload["environments"])


if __name__ == "__main__":
    unittest.main()
