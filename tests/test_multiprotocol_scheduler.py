#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Unit tests for WP6 multi-protocol autonomous observation & offline replay scheduler."""

from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
sys.path.insert(0, str(ROOT / "tools"))

import multiprotocol_scheduler as mp  # noqa: E402
import run_multiprotocol_replay as replay_cli  # noqa: E402


class TestObsTaskAndResourceModel(unittest.TestCase):
    def test_all_five_modalities_valid_and_invalid_rejected(self) -> None:
        tasks = [
            mp.ObsTask("w1", "wifi", 2437.0, 20.0, 0.8, deadline_s=10.0),
            mp.ObsTask("b1", "ble", 2402.0, 2.0, 0.6, deadline_s=12.0),
            mp.ObsTask("s1", "sdr_iq", 2437.0, 16.0, 0.05, samples=16380, uart_baud=115200),
            mp.ObsTask("c1", "cellular", 2140.0, 10.0, 0.42, deadline_s=15.0),
            mp.ObsTask("g1", "subghz", 433.92, 1.74, 0.35, deadline_s=8.0),
        ]
        self.assertEqual([t.modality for t in tasks], list(mp.MODALITIES))
        self.assertEqual(tasks[-1].rf_chain, "flipper_cc1101")
        for t in tasks[:-1]:
            self.assertEqual(t.rf_chain, "esp32s3")

        with self.assertRaises(ValueError):
            mp.ObsTask("bad", "lora", 868.0, 0.125, 0.5)
        with self.assertRaises(ValueError):
            mp.ObsTask("bad_dur", "wifi", 2437.0, 20.0, 0.0)

    def test_sdr_iq_115200_vs_1mbaud_transfer_overhead_calibrated(self) -> None:
        model = mp.HardwareResourceModel()
        t_115k = mp.ObsTask("iq_slow", "sdr_iq", 2437.0, 16.0, 0.001, samples=16380, uart_baud=115200)
        t_1m = mp.ObsTask("iq_fast", "sdr_iq", 2437.0, 16.0, 0.001, samples=16380, uart_baud=1_000_000)
        c_slow = model.estimate_cost(t_115k)
        c_fast = model.estimate_cost(t_1m)
        # 16,380 IQ8 samples = 32,760 B + 140 B framing = 32,900 B.
        self.assertEqual(c_slow.bytes_out, 32900)
        self.assertEqual(c_fast.bytes_out, 32900)
        # Measured develop 8245f7f: ~3.04 s at 115200 vs ~0.36 s at 1 Mbaud.
        self.assertAlmostEqual(c_slow.t_restore_s, 3.052, delta=0.05)
        self.assertAlmostEqual(c_fast.t_restore_s, 0.358, delta=0.02)
        self.assertGreater(c_slow.total_time_s / c_fast.total_time_s, 7.0)

    def test_subghz_lower_energy_and_local_zero_uart_transfer(self) -> None:
        model = mp.HardwareResourceModel()
        sub = mp.ObsTask("sg", "subghz", 433.92, 1.74, 0.35)
        wifi = mp.ObsTask("wf", "wifi", 2437.0, 20.0, 0.35)
        c_sub = model.estimate_cost(sub)
        c_wifi = model.estimate_cost(wifi)
        self.assertLess(c_sub.energy_j, c_wifi.energy_j)
        self.assertLess(c_sub.overhead_time_s, 0.01)

    def test_non_rx_only_task_excluded_fail_closed(self) -> None:
        trace = mp.EnvironmentTrace("stationary", seed=7, duration_s=20.0)
        tx_task = mp.ObsTask("tx_lab", "wifi", 2437.0, 20.0, 0.5, rx_only=False)
        trace.tasks.append(tx_task)
        res = mp.run_policy_replay("UCB", trace)
        self.assertIn("tx_lab", res["rejected_non_rx_tasks"])
        self.assertTrue(all(rec["chosen"]["task_id"] != "tx_lab" for rec in res["ledger"]))


class TestThreeStateObservationAndObjective(unittest.TestCase):
    def test_three_state_invariants_invalid_never_counted_as_no_signal(self) -> None:
        belief = mp.TaskBelief(task_id="sdr_iq_2437", modality="sdr_iq")
        self.assertEqual(belief.last_state, mp.ObsState.UNSAMPLED)
        self.assertEqual(mp.obs_state_category(belief.last_state), "unsampled")

        cost = mp.ResourceCost(t_setup_s=0.004, t_obs_s=0.05, t_restore_s=0.36, bytes_out=32900, energy_j=0.18)

        # First observe a real signal -> posterior signal prob rises above 0.5.
        di_sig = belief.update(
            mp.ObsState.OBSERVED_SIGNAL,
            realized_discovery=0.9,
            cost=cost,
            end_s=0.414,
            novel_entities=3,
        )
        self.assertGreater(di_sig, 0.9)
        alpha_before = belief.alpha
        beta_before = belief.beta
        ewma_before = belief.ewma_discovery
        valid_time_before = belief.valid_obs_time_s
        pred_before = belief.predicted_delta_i(0.5, total_valid_visits=1, include_ucb=True)

        # Inject 3 consecutive INVALID_DATA events (CRC fail / clipping / UART drop).
        for k in range(3):
            di_inv = belief.update(
                mp.ObsState.INVALID_DATA,
                realized_discovery=0.0,
                cost=cost,
                end_s=1.0 + k,
            )
            self.assertEqual(di_inv, 0.0)

        # Critical 3-state invariants:
        self.assertEqual(belief.no_signal_visits, 0)
        self.assertEqual(belief.invalid_visits, 3)
        self.assertEqual(belief.fault_streak, 3)
        self.assertEqual(belief.alpha, alpha_before)
        self.assertEqual(belief.beta, beta_before)
        self.assertEqual(belief.ewma_discovery, ewma_before)
        self.assertEqual(belief.valid_obs_time_s, valid_time_before)
        self.assertGreater(belief.total_wall_time_s, valid_time_before)
        self.assertEqual(mp.obs_state_category(belief.last_state), "invalid_data")

        # Fault backoff lowers selection priority without corrupting signal belief.
        pred_after_faults = belief.predicted_delta_i(3.5, total_valid_visits=1, include_ucb=True)
        self.assertLess(pred_after_faults, pred_before)

        # Clean OBSERVED_NO_SIGNAL resets fault_streak, updates beta, and gives positive epistemic gain.
        di_quiet = belief.update(
            mp.ObsState.OBSERVED_NO_SIGNAL,
            realized_discovery=0.0,
            cost=cost,
            end_s=4.5,
        )
        self.assertEqual(belief.fault_streak, 0)
        self.assertEqual(belief.no_signal_visits, 1)
        self.assertGreater(belief.beta, beta_before)
        self.assertGreater(di_quiet, 0.0)
        self.assertEqual(mp.obs_state_category(belief.last_state), "observed")

    def test_exact_objective_formula_and_ledger_consistency(self) -> None:
        trace = mp.EnvironmentTrace("stationary", seed=42, duration_s=30.0)
        res = mp.run_policy_replay("UCB", trace)
        ledger = res["ledger"]
        self.assertGreater(len(ledger), 10)
        for rec in ledger:
            cost = rec["cost"]
            expected_total = cost["t_setup_s"] + cost["t_obs_s"] + cost["t_restore_s"]
            self.assertAlmostEqual(cost["total_time_s"], expected_total, places=5)
            expected_j = rec["predicted_delta_i"] / cost["total_time_s"]
            self.assertAlmostEqual(rec["predicted_j"], expected_j, places=4)
            self.assertIn(rec["chosen"]["task_id"], rec["candidate_scores"])
            self.assertIn(rec["obs_state"], ("signal", "no_signal", "invalid_data"))
            if rec["obs_state"] == "invalid_data":
                self.assertEqual(rec["realized_delta_i"], 0.0)
                self.assertIsNotNone(rec["fault_reason"])


class TestPoliciesBudgetsAndWalkAdapter(unittest.TestCase):
    def test_hard_time_energy_and_bytes_budgets_never_exceeded(self) -> None:
        trace = mp.EnvironmentTrace("bandwidth_constrained", seed=123, duration_s=120.0)
        tight_bytes = mp.ResourceBudget(
            max_time_s=120.0, max_energy_j=40.0, max_bytes_out=150_000, uart_baud_override=115200
        )
        for pol in mp.POLICIES:
            res = mp.run_policy_replay(pol, trace, budget_override=tight_bytes)
            self.assertLessEqual(res["elapsed_s"], tight_bytes.max_time_s + 1e-4)
            self.assertLessEqual(res["energy_used_j"], (tight_bytes.max_energy_j or 1e9) + 1e-4)
            self.assertLessEqual(res["bytes_out_total"], tight_bytes.max_bytes_out or 10**12)
            # If budget ran out before touching every task, unsampled count is explicit.
            st = res["observation_states"]
            self.assertEqual(
                st["signal"] + st["no_signal"] + st["invalid_data"],
                res["steps"],
            )

    def test_determinism_and_regime_behavior(self) -> None:
        b1 = mp.run_multiseed_benchmark(
            seeds=5,
            budget_s=90.0,
            regimes=("stationary", "nonstationary_bursty", "bandwidth_constrained", "uniform_control"),
            base_seed=2026,
            bootstrap_resamples=200,
        )
        b2 = mp.run_multiseed_benchmark(
            seeds=5,
            budget_s=90.0,
            regimes=("stationary", "nonstationary_bursty", "bandwidth_constrained", "uniform_control"),
            base_seed=2026,
            bootstrap_resamples=200,
        )
        self.assertEqual(b1, b2)

        # In heterogeneous & bandwidth-constrained regimes, UCB beats FixedScan on info/s.
        for reg in ("stationary", "nonstationary_bursty", "bandwidth_constrained"):
            diff = b1["regimes"][reg]["paired_comparisons"]["UCB_minus_FixedScan_info_per_s"]["mean"]
            self.assertGreater(diff, 0.0, f"expected UCB > FixedScan in {reg}, got {diff}")

        # EDF achieves <= FixedScan deadline miss rate in stationary & nonstationary regimes.
        for reg in ("stationary", "nonstationary_bursty"):
            edf_miss = b1["regimes"][reg]["policies"]["EDF"]["deadline_miss_rate_pct"]["mean"]
            fix_miss = b1["regimes"][reg]["policies"]["FixedScan"]["deadline_miss_rate_pct"]["mean"]
            self.assertLessEqual(edf_miss, fix_miss)

        # Non-stationary and bandwidth-constrained regimes exercise INVALID_DATA explicitly.
        for reg in ("nonstationary_bursty", "bandwidth_constrained"):
            inv_total = sum(
                b1["regimes"][reg]["policies"][p]["observation_states_totals"]["invalid_data"]
                for p in mp.POLICIES
            )
            self.assertGreater(inv_total, 0)

    def test_walk_survey_adapter_on_sample_session_and_faulty_jsonl(self) -> None:
        # 1. Sample session directory & expected_summary.json both load and replay cleanly.
        sample_dir = ROOT / "examples" / "rc1_sample_session"
        adapter_dir = mp.load_walk_survey_trace(sample_dir, budget_s=45.0)
        self.assertEqual([t.task_id for t in adapter_dir.tasks], ["wifi_ch1", "wifi_ch11", "wifi_ch6"])
        for pol in mp.POLICIES:
            r = mp.run_policy_replay(pol, adapter_dir)
            self.assertEqual(r["source_type"], "offline_walk_replay")
            self.assertTrue(r["counterfactual_caveat"])
            self.assertGreater(r["steps"], 0)

        adapter_json = mp.load_walk_survey_trace(sample_dir / "expected_summary.json", budget_s=45.0)
        self.assertEqual(len(adapter_json.tasks), 3)

        # 2. Synthetic Walk Survey JSONL with explicit failed/empty/valid windows preserves 3-state model.
        with tempfile.TemporaryDirectory() as tmp:
            wfile = Path(tmp) / "windows_test.jsonl"
            rows = [
                {"type": "window", "ch": 1, "dwell_s": 2.0, "beacons": 4, "new_in_session": 2, "aps_seen": 2},
                {"type": "window", "ch": 6, "dwell_s": 2.0, "beacons": 0, "aps_seen": 0, "observation": "empty"},
                {"type": "window", "ch": 11, "dwell_s": 2.0, "beacons": 0, "rx_dropped_delta": 512, "observation": "failed"},
            ]
            wfile.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            adapter = mp.load_walk_survey_trace(wfile, budget_s=15.0)
            rr = mp.run_policy_replay("RoundRobin", adapter)
            st = rr["observation_states"]
            self.assertGreater(st["signal"], 0)
            self.assertGreater(st["no_signal"], 0)
            self.assertGreater(st["invalid_data"], 0)
            self.assertIn("uart_drop", st["fault_reasons"])

    def test_cli_selftest_and_report_generation(self) -> None:
        self.assertEqual(replay_cli.main(["--selftest"]), 0)
        with tempfile.TemporaryDirectory() as tmp:
            jout = Path(tmp) / "summary.json"
            mout = Path(tmp) / "report.md"
            rc = replay_cli.main(
                [
                    "--seeds",
                    "3",
                    "--budget-s",
                    "45",
                    "--walk-input",
                    str(ROOT / "examples" / "rc1_sample_session"),
                    "--json-out",
                    str(jout),
                    "--md-out",
                    str(mout),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue(jout.is_file())
            self.assertTrue(mout.is_file())
            md_text = mout.read_text(encoding="utf-8")
            self.assertIn("NOT live RF field evidence", md_text)
            self.assertIn("FixedScan", md_text)
            self.assertIn("UCB", md_text)
            self.assertIn("invalid_data", md_text)


if __name__ == "__main__":
    unittest.main()
