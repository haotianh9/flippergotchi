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


class TestTotalVsSplitProvenance(unittest.TestCase):
    def test_builtin_provenance_separates_total_and_split_tags(self) -> None:
        model = mp.HardwareResourceModel()
        table = model.provenance_table()
        self.assertEqual(model.modality_total_provenance("wifi"), "measured")
        self.assertEqual(model.modality_split_provenance("wifi"), "measured")
        self.assertEqual(model.modality_total_provenance("ble"), "measured")
        self.assertEqual(model.modality_split_provenance("ble"), "estimated_from_total")
        self.assertEqual(model.modality_total_provenance("sdr_iq"), "measured")
        self.assertEqual(model.modality_split_provenance("sdr_iq"), "measured")
        self.assertEqual(model.modality_total_provenance("cellular"), "measured")
        self.assertEqual(model.modality_split_provenance("cellular"), "estimated_from_total")
        self.assertEqual(model.modality_total_provenance("subghz"), "modeled")
        self.assertEqual(model.modality_split_provenance("subghz"), "modeled")
        for mod in mp.MODALITIES:
            row = table[mod]
            for req in (
                "total_overhead_provenance",
                "total_provenance",
                "split_provenance",
                "measured_total_s",
                "setup_s",
                "obs_s",
                "restore_s",
                "split_note",
            ):
                self.assertIn(req, row, f"{mod} missing {req}")
            self.assertEqual(row["total_overhead_provenance"], row["total_provenance"])
            self.assertEqual(row["total_overhead_provenance"], row["provenance"])

    def test_measured_total_uses_exact_total_and_marks_estimated_from_total_split(self) -> None:
        cal_payload = {
            "schema": "fg-hw-calibration-v2",
            "source": "Live S3 COM12 round-trip latency test (53.76 ms Wi-Fi, 62.05 ms BLE)",
            "modalities": {
                "wifi": {
                    "total_overhead_provenance": "measured",
                    "measured_total_s": 0.55376,
                    "obs_s": 0.500,
                    "split_note": "UWIFI channel=6 ms=500 wall 553.76 ms (53.76 ms overhead); no sub-ms split probes.",
                },
                "ble": {
                    "total_overhead_provenance": "measured",
                    "split_provenance": "estimated_from_total",
                    "measured_total_ms": 562.05,
                    "obs_ms": 500.0,
                    "setup_fraction": 0.6,
                },
                "subghz": {
                    "total_overhead_provenance": "measured",
                    "split_provenance": "measured",
                    "measured_total_s": 0.134,
                    "obs_s": 0.120,
                    "setup_s": 0.008,
                    "restore_s": 0.006,
                },
            },
        }
        model = mp.HardwareResourceModel.from_calibration_dict(cal_payload)
        table = model.provenance_table()

        # Wi-Fi: exact 53.76 ms total overhead, auto-marked estimated_from_total!
        self.assertEqual(model.modality_total_provenance("wifi"), "measured")
        self.assertEqual(model.modality_split_provenance("wifi"), "estimated_from_total")
        self.assertAlmostEqual(table["wifi"]["measured_total_s"], 0.55376, places=6)
        self.assertAlmostEqual(table["wifi"]["measured_overhead_s"], 0.05376, places=6)
        self.assertAlmostEqual(table["wifi"]["setup_s"], 0.02688, places=6)
        self.assertAlmostEqual(table["wifi"]["restore_s"], 0.02688, places=6)
        c_wifi = model.estimate_cost(mp.ObsTask("w_rt", "wifi", 2437.0, 20.0, 0.500))
        self.assertAlmostEqual(c_wifi.overhead_time_s, 0.05376, places=6)
        self.assertAlmostEqual(c_wifi.total_time_s, 0.55376, places=6)

        # BLE: exact 62.05 ms overhead split 60/40, marked estimated_from_total!
        self.assertEqual(model.modality_total_provenance("ble"), "measured")
        self.assertEqual(model.modality_split_provenance("ble"), "estimated_from_total")
        c_ble = model.estimate_cost(mp.ObsTask("b_rt", "ble", 2402.0, 2.0, 0.500))
        self.assertAlmostEqual(c_ble.overhead_time_s, 0.06205, places=6)
        self.assertAlmostEqual(c_ble.total_time_s, 0.56205, places=6)

        # Sub-GHz: directly measured split preserved!
        self.assertEqual(model.modality_total_provenance("subghz"), "measured")
        self.assertEqual(model.modality_split_provenance("subghz"), "measured")
        c_sg = model.estimate_cost(mp.ObsTask("sg_rt", "subghz", 433.92, 0.25, 0.120))
        self.assertAlmostEqual(c_sg.t_setup_s, 0.008, places=6)
        self.assertAlmostEqual(c_sg.t_restore_s, 0.006, places=6)
        self.assertAlmostEqual(c_sg.total_time_s, 0.134, places=6)

        # Contradictory provenance or inconsistent totals fail closed.
        with self.assertRaises(ValueError):
            mp.HardwareResourceModel.from_calibration_dict({
                "modalities": {
                    "wifi": {
                        "total_overhead_provenance": "modeled",
                        "split_provenance": "measured",
                        "setup_s": 0.01,
                        "restore_s": 0.01,
                    }
                }
            })
        with self.assertRaises(ValueError):
            mp.HardwareResourceModel.from_calibration_dict({
                "modalities": {
                    "wifi": {
                        "total_overhead_provenance": "measured",
                        "measured_total_s": 0.400,
                        "obs_s": 0.500,
                    }
                }
            })
        with self.assertRaises(ValueError):
            mp.HardwareResourceModel.from_calibration_dict({
                "modalities": {
                    "wifi": {
                        "total_overhead_provenance": "measured",
                        "measured_total_s": 0.55376,
                        "obs_s": 0.500,
                        "setup_s": 0.010,
                        "restore_s": 0.010,
                    }
                }
            })

    def test_replay_report_renders_both_total_and_split_provenance(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_wp6_split_rep_") as tmp:
            cal_path = Path(tmp) / "split_cal.json"
            cal_path.write_text(
                json.dumps({
                    "source": "Round-trip split provenance test",
                    "modalities": {
                        "wifi": {
                            "total_overhead_provenance": "measured",
                            "measured_total_s": 0.55376,
                            "obs_s": 0.500,
                        }
                    },
                }),
                encoding="utf-8",
            )
            mout = Path(tmp) / "replay.md"
            rc = replay_cli.main([
                "--seeds", "2",
                "--budget-s", "45",
                "--regimes", "stationary",
                "--calibration-json", str(cal_path),
                "--md-out", str(mout),
            ])
            self.assertEqual(rc, 0)
            md = mout.read_text(encoding="utf-8")
            self.assertIn("`total_provenance`", md)
            self.assertIn("`split_provenance`", md)
            self.assertIn("`estimated_from_total`", md)
            self.assertIn("53.76", md)


class _FakeS3PassiveSerial:
    """In-memory ESP32-S3 unified serial double for offline LiveHardwareExecutor tests."""

    def __init__(self, clock_advance_fn, *, tx_armed: int = 0) -> None:
        self._advance = clock_advance_fn
        self.tx_armed = tx_armed
        self._rx = bytearray()
        self._tx = bytearray()
        self.commands: list[str] = []
        self.closed = False

    @property
    def in_waiting(self) -> int:
        return len(self._rx)

    def reset_input_buffer(self) -> None:
        self._rx.clear()

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True

    def read(self, size: int = 4096) -> bytes:
        if not self._rx:
            return b""
        n = min(size, len(self._rx))
        out = bytes(self._rx[:n])
        del self._rx[:n]
        return out

    def write(self, data: bytes) -> int:
        self._tx.extend(data)
        while b"\n" in self._tx:
            idx = self._tx.index(b"\n")
            line = bytes(self._tx[:idx]).decode("ascii", errors="replace").strip()
            del self._tx[: idx + 1]
            if line:
                self._handle(line)
        return len(data)

    def _emit(self, line: str) -> None:
        self._rx.extend((line + "\n").encode("ascii"))

    def _handle(self, cmd: str) -> None:
        self.commands.append(cmd)
        head = cmd.split()[0].upper()
        if head == "UINFO":
            self._emit("UINFO fw=unified-rc1-2 profile=public_unified target=esp32s3 console=usb_jtag boot_id=deadbeef")
        elif head == "USTATUS":
            self._emit(f"USTATUS owner=IDLE total_leases=10 cleanup_count=10 fault_count=0 guard_ok=1 tx_armed={self.tx_armed} rf_uncertain=0")
        elif head == "UMEM":
            self._emit("UMEM heap_int_free=120000 heap_int_min=95000 guard_ok=1")
        elif head == "STOP":
            self._emit("USTOP ok=1 rf_owner=IDLE tx_armed=0 reason=stop")
        elif head == "UWIFI":
            # Simulate 500 ms capture + 53.76 ms total host+fw round-trip (fw timers only 11.5 ms -> estimated_from_total!).
            self._advance(0.55376)
            self._emit("UWIFI ok=1 lease_id=1 channel=6 ms=500 frames=24 mgmt=20 data=4 ctrl=0 rx_err=0 rssi_min=-80 rssi_max=-40 rssi_sum=-1400 rssi_count=24 acquire_us=8432 capture_us=500000 release_us=3096 guard_ok=1 step=done err=0")
        elif head == "UBLE":
            self._advance(0.56205)
            self._emit("UBLE ok=1 lease_id=2 ms=500 adv=18 unique_addr=7 rssi_min=-88 rssi_max=-42 rssi_sum=-1100 rssi_count=18 capture_us=500000 guard_ok=1 step=done err=0")
        elif head == "USDR":
            # Simulate firmware timers matching wall overhead closely (direct split measured).
            self._advance(0.004416)
            self._emit("USDR ok=1 lease_id=3 freq=2437 samples=4096 rate=16 gain_mode=auto gain_code=-1 pll_in_window=1 crc32=12345678 power_mean=820.5 i_mean=0.1 q_mean=-0.2 i_var=410.0 q_var=410.0 i_min=-40 i_max=40 q_min=-40 q_max=40 clipped=0 sentinel_hits=0 acquire_us=3850 capture_us=256 release_us=310 guard_ok=1 step=done err=0")
        elif head == "ULTE_SCAN":
            self._advance(0.42400)
            self._emit("ULTE_SCAN ok=1 detected=0 freq=2140 pci=0 sf=0 bursts_tried=12 best_papr_db=9.40 best_corr=0.120 best_nid2=0 snr_db=9.4 status=-2 crc32=aabbccdd capture_us=6438 elapsed_us=423988 mib_ok=0 sfn=0")
        else:
            self._emit(f"UERR code=EUNKNOWN msg={head}")


class TestLiveMultiprotocolRunnerAndExperimentCli(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import check_source_provenance as prov_chk
        import run_live_scheduler_experiment as live_cli
        import run_subghz_passive_test as sgtest

        cls.live_cli = live_cli
        cls.sgtest = sgtest
        cls.prov_chk = prov_chk

    def test_policy_aliases_and_s3_rx_only_guard(self) -> None:
        self.assertEqual(mp.normalize_policy_name("fixed_scan"), "FixedScan")
        self.assertEqual(mp.normalize_policy_name("round_robin"), "RoundRobin")
        self.assertEqual(mp.normalize_policy_name("edf"), "EDF")
        self.assertEqual(mp.normalize_policy_name("ucb"), "UCB")
        self.assertEqual(mp.normalize_policy_name("ucb_fair"), "ucb_fair")
        self.assertEqual(mp.normalize_policy_name("UCB-Fair"), "ucb_fair")
        self.assertEqual(mp.normalize_policy_name("UCB-Constrained"), "ucb_fair")
        with self.assertRaises(ValueError):
            mp.normalize_policy_name("not_a_policy")

        for good in (
            "UINFO",
            "USTATUS",
            "UWIFI channel=6 ms=500",
            "UBLE ms=500",
            "USDR freq=2437 samples=4096 rate=16 gain=auto",
            "ULTE_SCAN freq=2140 bursts=12",
            "STOP",
        ):
            self.assertTrue(mp.is_allowed_s3_passive_command(good), good)

        for bad in (
            "UTX_ARM scope=wifi",
            "fglab arm",
            "USDR_TX freq=2437",
            "UWIFI_TX channel=6",
            "UBLE_ADV start",
            "UBOOTLOADER confirm=1",
            "UWIFI channel=6 ms=500; UTX_ARM",
            "",
        ):
            self.assertFalse(mp.is_allowed_s3_passive_command(bad), bad)
            with self.assertRaises(mp.S3RxOnlyViolationError):
                mp.validate_s3_passive_command(bad)

    def test_run_live_scheduler_experiment_mock_paired_and_calibration_export(self) -> None:
        self.assertEqual(self.live_cli.main(["--selftest"]), 0)
        with tempfile.TemporaryDirectory(prefix="fg_live_sched_mock_") as tmp:
            jout = Path(tmp) / "paired.json"
            mout = Path(tmp) / "paired.md"
            cout = Path(tmp) / "exported_cal.json"
            rc = self.live_cli.main([
                "--source", "mock",
                "--policies", "fixed_scan,edf,ucb_fair",
                "--duration-s", "25",
                "--trials", "2",
                "--seed", "42",
                "--calibration-out", str(cout),
                "--json-out", str(jout),
                "--md-out", str(mout),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(jout.is_file())
            self.assertTrue(mout.is_file())
            self.assertTrue(cout.is_file())

            res = json.loads(jout.read_text(encoding="utf-8"))
            self.assertTrue(res["simulated"])
            self.assertTrue(res["rx_only_verified"])
            self.assertEqual(res["policies"], ["FixedScan", "EDF", "ucb_fair"])
            self.assertEqual(len(res["trial_blocks"]), 2)
            self.assertEqual(len(res["runs_with_ledgers"]), 6)

            for run in res["runs_with_ledgers"]:
                self.assertGreater(run["steps"], 5)
                self.assertTrue(run["rx_only_verified"])
                self.assertGreater(run["jain_fairness_index"], 0.0)
                self.assertIn("actual_t_total_s_by_modality", run)
                for rec in run["ledger"]:
                    self.assertGreater(rec["actual_timing"]["t_total_s"], 0.0)
                    self.assertIn(rec["obs_state"], ("signal", "no_signal", "invalid_data"))

            # Exported calibration JSON loads cleanly via HardwareResourceModel.from_calibration_json().
            cal_model = mp.HardwareResourceModel.from_calibration_json(cout)
            for mod in res["exported_calibration"]["modalities"]:
                self.assertEqual(cal_model.modality_total_provenance(mod), "modeled")

            md = mout.read_text(encoding="utf-8")
            self.assertIn("OFFLINE MOCK SIMULATION", md)
            self.assertIn("`FixedScan`", md)
            self.assertIn("`EDF`", md)
            self.assertIn("`ucb_fair`", md)
            self.assertIn("`total_provenance`", md)
            self.assertIn("`split_provenance`", md)

    def test_live_hardware_executor_with_injected_s3_and_flipper_doubles(self) -> None:
        clock = self.sgtest._SimulatedClock()
        fake_s3 = _FakeS3PassiveSerial(clock.advance, tx_armed=0)
        fake_flipper = self.sgtest.MockFlipperSubGhzSerial(
            seed=7,
            simulated_tune_s=0.008,
            simulated_teardown_s=0.006,
            clock_advance_fn=clock.advance,
        )
        executor = mp.LiveHardwareExecutor(
            s3_port="COM12",
            flipper_port="COM5",
            s3_ser=fake_s3,
            flipper_serial_factory=lambda *_a, **_kw: fake_flipper,
            clock_fn=clock.now,
            sleep_fn=clock.advance,
        )
        tasks = [
            mp.ObsTask("wifi_ch6", "wifi", 2437.0, 20.0, 0.50, deadline_s=6.0),
            mp.ObsTask("ble_adv", "ble", 2402.0, 2.0, 0.50, deadline_s=6.0),
            mp.ObsTask("sdr_iq_2437", "sdr_iq", 2437.0, 16.0, 0.01, samples=4096, deadline_s=6.0),
            mp.ObsTask("cell_lte_b1", "cellular", 2140.0, 10.0, 0.42, deadline_s=8.0),
            mp.ObsTask("subghz_433", "subghz", 433.92, 1.74, 0.20, deadline_s=6.0),
        ]
        res = mp.run_paired_live_experiment(
            executor,
            policies=("fixed_scan", "EDF", "UCB-Fair"),
            tasks=tasks,
            duration_s=5.0,
            trials=1,
            seed=123,
        )
        self.assertFalse(res["simulated"])
        self.assertTrue(res["rx_only_verified"])
        self.assertEqual(res["policies"], ["FixedScan", "EDF", "ucb_fair"])
        self.assertIn("STOP", fake_s3.commands)
        self.assertTrue(res["device_health"]["flipper_idle_ok"])
        self.assertFalse(fake_flipper.tx_violation_seen)

        # Verify exported live calibration separates exact measured total vs estimated_from_total split!
        cal = res["exported_calibration"]
        self.assertFalse(cal["simulated"])
        loaded = mp.HardwareResourceModel.from_calibration_dict(cal)
        self.assertEqual(loaded.modality_total_provenance("wifi"), "measured")
        self.assertEqual(loaded.modality_split_provenance("wifi"), "estimated_from_total")
        self.assertAlmostEqual(cal["modalities"]["wifi"]["measured_overhead_s"], 0.05376, delta=0.001)
        self.assertEqual(loaded.modality_total_provenance("ble"), "measured")
        self.assertEqual(loaded.modality_split_provenance("ble"), "estimated_from_total")
        self.assertEqual(loaded.modality_total_provenance("sdr_iq"), "measured")
        self.assertEqual(loaded.modality_split_provenance("sdr_iq"), "measured")
        self.assertEqual(loaded.modality_total_provenance("subghz"), "measured")
        self.assertEqual(loaded.modality_split_provenance("subghz"), "measured")

        # Fail-closed guard: LiveHardwareExecutor refuses to open if S3 reports tx_armed=1.
        armed_s3 = _FakeS3PassiveSerial(clock.advance, tx_armed=1)
        bad_exec = mp.LiveHardwareExecutor(
            s3_port="COM12",
            s3_ser=armed_s3,
            clock_fn=clock.now,
            sleep_fn=clock.advance,
        )
        with self.assertRaises(mp.S3RxOnlyViolationError):
            bad_exec.open()

    def test_zero_inprocess_gpl_flipper_imports_in_live_scheduler_tool(self) -> None:
        for rel in ("analysis/multiprotocol_scheduler.py", "tools/run_live_scheduler_experiment.py"):
            hits = self.prov_chk.scan_file_inprocess_flipper_imports(ROOT / rel)
            self.assertEqual(hits, [], f"unexpected in-process flipper imports in {rel}: {hits}")

    def test_deterministic_live_ledger_replay_parity_all_policies(self) -> None:
        ex = mp.MockObservationExecutor(regime="stationary", seed=99, duration_s=20.0)
        res = mp.run_paired_live_experiment(
            ex,
            policies=("FixedScan", "RoundRobin", "EDF", "UCB", "ucb_fair"),
            duration_s=20.0,
            trials=1,
            seed=99,
        )
        for run in res["runs_with_ledgers"]:
            parity = mp.verify_live_ledger_replay_parity(run)
            self.assertTrue(parity["parity_ok"], msg=f"{run['policy']} parity failed: {parity}")
            self.assertEqual(parity["action_agreement_rate"], 1.0)
            self.assertLessEqual(parity["max_predicted_j_abs_err"], 1e-4)

        # Perturb one recorded task_id and verify parity detector catches divergence.
        bad_run = json.loads(json.dumps(res["runs_with_ledgers"][0]))
        bad_run["ledger"][0]["chosen"]["task_id"] = "perturbed_task_id"
        bad_parity = mp.verify_live_ledger_replay_parity(bad_run)
        self.assertFalse(bad_parity["parity_ok"])
        self.assertGreater(len(bad_parity["divergences"]), 0)


if __name__ == "__main__":
    unittest.main()
