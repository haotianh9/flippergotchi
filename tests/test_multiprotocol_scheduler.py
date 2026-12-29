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
            self.assertIn("ucb_fair", md_text)
            self.assertIn("uniform_matched_overhead", md_text)
            self.assertIn("Root-Cause Audit", md_text)
            self.assertIn("invalid_data", md_text)

    def test_fairness_metrics_overhead_breakdown_and_ucb_fair_tradeoff(self) -> None:
        # Exact Jain fairness index math.
        self.assertAlmostEqual(mp.jain_fairness_index([1.0, 1.0, 1.0, 1.0, 1.0]), 1.0, places=9)
        self.assertAlmostEqual(mp.jain_fairness_index([1.0, 0.0, 0.0, 0.0, 0.0]), 0.2, places=9)
        self.assertEqual(mp.jain_fairness_index([]), 0.0)

        # Alias UCB-Constrained resolves identically to ucb_fair.
        tr_stat = mp.EnvironmentTrace("stationary", seed=77, duration_s=90.0)
        r_alias = mp.run_policy_replay("UCB-Constrained", tr_stat)
        r_fair = mp.run_policy_replay("ucb_fair", tr_stat)
        self.assertEqual(r_alias["policy"], "ucb_fair")
        self.assertEqual(r_alias, r_fair)

        # Overhead fractions sum to 1.0 and per-modality coverage ratios sum to valid coverage.
        for pol in mp.POLICIES:
            r = mp.run_policy_replay(pol, tr_stat)
            self.assertAlmostEqual(r["setup_frac"] + r["obs_frac"] + r["restore_frac"], 1.0, places=4)
            cov_sum = sum(r["per_modality_coverage_ratio"].values())
            self.assertAlmostEqual(cov_sum * 100.0, r["valid_capture_coverage_pct"], delta=0.05)
            self.assertGreater(r["jain_fairness_index"], 0.0)
            self.assertLessEqual(r["jain_fairness_index"], 1.0)
            self.assertEqual(r["resource_model_provenance"]["subghz"], "modeled")
            self.assertEqual(r["resource_model_provenance"]["sdr_iq"], "measured")

        # Paired stationary comparison: ucb_fair beats FixedScan on info/s while slashing UCB misses and lifting Jain.
        b_stat = mp.run_multiseed_benchmark(
            seeds=6, budget_s=120.0, regimes=("stationary",), base_seed=3001, bootstrap_resamples=200
        )["regimes"]["stationary"]
        self.assertGreater(b_stat["paired_comparisons"]["ucb_fair_minus_FixedScan_info_per_s"]["mean"], 0.05)
        self.assertLess(b_stat["paired_comparisons"]["ucb_fair_minus_UCB_miss_rate_pct"]["mean"], -2.0)
        self.assertGreater(b_stat["paired_comparisons"]["ucb_fair_minus_UCB_jain_fairness"]["mean"], 0.05)

    def test_uniform_control_vs_uniform_matched_overhead_negative_control(self) -> None:
        bench = mp.run_multiseed_benchmark(
            seeds=20,
            budget_s=120.0,
            regimes=("uniform_control", "uniform_matched_overhead"),
            base_seed=20261229 + 3000,
            bootstrap_resamples=400,
        )
        uc = bench["regimes"]["uniform_control"]
        umo = bench["regimes"]["uniform_matched_overhead"]

        # In heterogeneous uniform_control, UCB batches dwells -> much lower setup_frac than FixedScan,
        # while ucb_fair eliminates UCB's ~5.5% deadline misses and raises Jain fairness.
        self.assertLess(uc["policies"]["UCB"]["setup_frac"]["mean"], uc["policies"]["FixedScan"]["setup_frac"]["mean"] * 0.5)
        self.assertGreater(uc["policies"]["UCB"]["deadline_miss_rate_pct"]["mean"], 2.0)
        self.assertLess(uc["policies"]["ucb_fair"]["deadline_miss_rate_pct"]["mean"], 1.0)
        self.assertGreater(uc["policies"]["ucb_fair"]["jain_fairness_index"]["mean"], uc["policies"]["UCB"]["jain_fairness_index"]["mean"])

        # In uniform_matched_overhead, setup/obs/restore fractions match identically across all policies,
        # info/s 95% CIs vs FixedScan cross 0.0, and ucb_fair achieves 0.0% deadline misses.
        ref_su = umo["policies"]["FixedScan"]["setup_frac"]["mean"]
        ref_ob = umo["policies"]["FixedScan"]["obs_frac"]["mean"]
        ref_re = umo["policies"]["FixedScan"]["restore_frac"]["mean"]
        for pol in mp.POLICIES:
            self.assertAlmostEqual(umo["policies"][pol]["setup_frac"]["mean"], ref_su, places=4)
            self.assertAlmostEqual(umo["policies"][pol]["obs_frac"]["mean"], ref_ob, places=4)
            self.assertAlmostEqual(umo["policies"][pol]["restore_frac"]["mean"], ref_re, places=4)

        diff_ucb = umo["paired_comparisons"]["UCB_minus_FixedScan_info_per_s"]
        diff_fair = umo["paired_comparisons"]["ucb_fair_minus_FixedScan_info_per_s"]
        self.assertLessEqual(diff_ucb["ci95"][0], 0.0)
        self.assertGreaterEqual(diff_ucb["ci95"][1], 0.0)
        self.assertLess(abs(diff_ucb["mean"]), 0.02)
        self.assertLessEqual(diff_fair["ci95"][0], 0.0)
        self.assertGreaterEqual(diff_fair["ci95"][1], 0.0)
        self.assertLess(abs(diff_fair["mean"]), 0.02)
        self.assertEqual(umo["policies"]["ucb_fair"]["deadline_miss_rate_pct"]["mean"], 0.0)

    def test_calibration_json_loader_provenance_and_cli_integration(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_wp6_cal_") as tmp:
            cal_path = Path(tmp) / "measured_cal.json"
            cal_payload = {
                "schema": "fg-hw-calibration-v1",
                "source": "Synthetic test calibration fixture",
                "uart_effective_Bps": {"115200": 10500.0, "1000000": 85000.0},
                "modalities": {
                    "wifi": {
                        "provenance": "measured",
                        "setup_ms": 12.0,
                        "channel_settle_ms": 250.0,
                        "restore_ms": 4.0,
                        "source": "Measured test fixture Wi-Fi",
                    },
                    "sdr_iq": {
                        "provenance": "measured",
                        "setup_ms": 5.0,
                        "restore_ms": 0.5,
                        "source": "Measured test fixture S3 IQ",
                    },
                    "subghz": {
                        "provenance": "measured",
                        "setup_ms": 3.2,
                        "restore_ms": 1.4,
                        "power_active_w": 0.11,
                        "source": "Measured test fixture CC1101",
                    },
                },
            }
            cal_path.write_text(json.dumps(cal_payload, indent=2), encoding="utf-8")

            model = mp.HardwareResourceModel.from_calibration_json(cal_path)
            self.assertEqual(model.modality_provenance("wifi"), "measured")
            self.assertEqual(model.modality_provenance("sdr_iq"), "measured")
            self.assertEqual(model.modality_provenance("subghz"), "measured")
            self.assertAlmostEqual(model.effective_uart_bytes_per_s(1_000_000), 85_000.0, places=3)
            self.assertAlmostEqual(model.effective_uart_bytes_per_s(115200), 10_500.0, places=3)

            c_iq = model.estimate_cost(mp.ObsTask("iq1", "sdr_iq", 2140.0, 16.0, 0.001, samples=16380, uart_baud=1_000_000))
            self.assertAlmostEqual(c_iq.t_setup_s, 0.005, places=6)
            self.assertAlmostEqual(c_iq.t_restore_s, 0.0005 + 32900.0 / 85000.0, places=5)

            c_sub = model.estimate_cost(mp.ObsTask("sg1", "subghz", 433.92, 0.25, 0.35))
            self.assertAlmostEqual(c_sub.t_setup_s, 0.0032, places=6)
            self.assertAlmostEqual(c_sub.t_restore_s, 0.0014, places=6)

            # Verify --calibration-json works end-to-end in CLI and updates report provenance.
            jout = Path(tmp) / "cal_bench.json"
            mout = Path(tmp) / "cal_report.md"
            rc = replay_cli.main([
                "--seeds", "2",
                "--budget-s", "45",
                "--regimes", "stationary,uniform_matched_overhead",
                "--calibration-json", str(cal_path),
                "--json-out", str(jout),
                "--md-out", str(mout),
            ])
            self.assertEqual(rc, 0)
            loaded = json.loads(jout.read_text(encoding="utf-8"))
            self.assertEqual(loaded["benchmark"]["resource_model_provenance"]["subghz"]["provenance"], "measured")
            self.assertIn("Measured test fixture CC1101", mout.read_text(encoding="utf-8"))

            # Validation rejects invalid provenance, unknown modality, negative timing, missing file.
            bad_prov = Path(tmp) / "bad_prov.json"
            bad_prov.write_text(json.dumps({"modalities": {"wifi": {"provenance": "guessed"}}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                mp.HardwareResourceModel.from_calibration_json(bad_prov)
            with self.assertRaises(ValueError):
                mp.HardwareResourceModel.from_calibration_dict({"modalities": {"lora": {"provenance": "modeled"}}})
            with self.assertRaises(ValueError):
                mp.HardwareResourceModel.from_calibration_dict({"modalities": {"wifi": {"provenance": "measured", "setup_ms": -1.0}}})
            with self.assertRaises(FileNotFoundError):
                mp.HardwareResourceModel.from_calibration_json(Path(tmp) / "does_not_exist.json")


if __name__ == "__main__":
    unittest.main()
