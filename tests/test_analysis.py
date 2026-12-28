#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Small dependency-free regression tests for the host-side analysis tools.

CI runs these with ``python -m unittest discover -s tests -p 'test_*.py'``.
They exercise the pure parts of belief replay and A/B aggregation using
synthetic data, so they pass on a fresh clone without hardware captures.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import analyze_ab_trials as ab  # noqa: E402
import calibrate_marginal_floor as cal  # noqa: E402
import replay_scheduler as rs  # noqa: E402
from reward_config import EXPLORATION_BONUS_X100  # noqa: E402


def load_tool(name: str):
    for folder in ("tools", "analysis"):
        path = ROOT / folder / f"{name}.py"
        if path.is_file():
            break
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BeliefReplayTest(unittest.TestCase):
    def test_replay_on_synthetic_windows(self) -> None:
        base = {
            "type": "window",
            "outer_mode": "Auto",
            "transport_kind": "passive",
            "strategy": "auto-policy",
            "dwell_s": 5,
            "aps_seen": 2,
            "new_in_window": 1,
            "new_in_session": 1,
            "beacons": 4,
            "probes": 0,
            "mgmt_frames": 4,
            "ctrl_frames": 0,
            "data_frames": 0,
            "eapol": 0,
            "fcs_fail_reported": 0,
            "unique_transmitter_count": 2,
            "unique_receiver_count": 0,
            "rssi_mean": -55,
        }
        rows = [
            dict(base, session_id="s1", tick=0, ch=6),
            dict(base, session_id="s1", tick=1, ch=11),
        ]
        report = rs.replay(rows, "new")

        self.assertEqual(report["windows"], 2)
        self.assertEqual(report["scheduler_driven_windows"], 2)
        self.assertEqual(report["comparable_decisions"], 1)
        self.assertIn(report["agreement_pct"], (0.0, 100.0))
        self.assertEqual(len(report["decisions"]), 1)
        self.assertIn("reason", report["decisions"][0])

    def test_walk_survey_windows_are_scheduler_driven(self) -> None:
        row = {
            "type": "window",
            "session_id": "passive_1",
            "tick": 0,
            "ch": 6,
            "dwell_s": 5,
            "strategy": "walk-survey-passive",
            "choice_reason": "score-coverage",
            "new_in_session": 1,
            "new_in_window": 1,
            "aps_seen": 1,
        }
        report = rs.replay([row, dict(row, tick=1, ch=11)], "new")
        self.assertEqual(report["scheduler_driven_windows"], 2)
        self.assertEqual(report["comparable_decisions"], 1)

    def test_replay_cli_writes_device_branch_usage_once(self) -> None:
        window = {
            "type": "window",
            "session_id": "s1",
            "tick": 0,
            "ch": 6,
            "dwell_s": 5,
            "strategy": "auto-policy",
            "choice_reason": "unvisited-observed",
            "new_in_session": 1,
            "new_in_window": 1,
            "aps_seen": 1,
        }
        with tempfile.TemporaryDirectory() as tmp:
            windows = Path(tmp) / "windows.jsonl"
            out = Path(tmp) / "replay.json"
            windows.write_text(json.dumps(window) + "\n", encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "analysis" / "replay_scheduler.py"),
                    str(windows),
                    "--json-out",
                    str(out),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(
                data["on_device_branch_usage"], {"unvisited-observed": 1}
            )
            self.assertIn("new", data)

    def test_replay_uses_shared_reward_config(self) -> None:
        self.assertEqual(rs.EXPLORATION_BONUS_X100, EXPLORATION_BONUS_X100)

    def test_belief_model_selftest(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "analysis" / "belief_model.py"), "--selftest"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("selftest OK", result.stdout)


class SecretScanTest(unittest.TestCase):
    def test_findings_never_echo_candidate_secret(self) -> None:
        scanner = load_tool("check_no_secrets")
        findings = scanner.scan_text(
            "notes.md", "wifi connect --ssid Demo -p SuperSecret123\n"
        )
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0], "notes.md:1: wifi-cli-passphrase")
        self.assertNotIn("SuperSecret123", findings[0])

    def test_placeholder_is_ignored(self) -> None:
        scanner = load_tool("check_no_secrets")
        self.assertEqual(
            scanner.scan_text("notes.md", 'wifi_password="<redacted>"\n'), []
        )


class EvidenceManifestTest(unittest.TestCase):
    def test_checksum_and_missing_artifacts(self) -> None:
        evidence = load_tool("verify_evidence_manifest")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.txt").write_text("hello\n", encoding="utf-8")
            manifest_path = root / "run_info.json"
            manifest = {
                "artifacts": {"a": "a.txt"},
                "checksums": {"a.txt": "0" * 64},
            }
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            ok, detail = evidence.verify(manifest_path)
            self.assertFalse(ok)
            self.assertIn("SHA-256 mismatch", detail)

            manifest = {"artifacts": {"a": "missing.txt"}, "checksums": {}}
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            ok, detail = evidence.verify(manifest_path)
            self.assertTrue(ok)
            self.assertIn("absent locally", detail)


class UartAuditTest(unittest.TestCase):
    def test_attributes_first_drop_to_preceding_action(self) -> None:
        audit_tool = load_tool("audit_uart_health")
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "ab_test_uart"
            modules = bundle / "devrun_01" / "modules"
            modules.mkdir(parents=True)
            rows = [
                {
                    "type": "action",
                    "phase": "cycle",
                    "tick": 100,
                    "action": "Packet Sniffer",
                    "policy_reason": "test",
                    "raw_frame_bytes": 0,
                    "raw_frame_truncated": False,
                },
                {
                    "type": "outcome",
                    "tick": 1000,
                    "cycle": 1,
                    "action": "Packet",
                    "execution": "error",
                    "observation": "failed",
                    "dwell_ms": 5000,
                    "events": 5,
                    "novelty": 0,
                    "health": {
                        "rx_bytes": 20000,
                        "uart_dropped": 100,
                        "rx_consumed": 19900,
                        "rx_callbacks": 80,
                        "rx_queue_peak": 512,
                        "rx_max_chunk": 256,
                        "parser_errors": 0,
                    },
                },
            ]
            (modules / "module.jsonl").write_text(
                "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
            )
            result = audit_tool.audit_trial(
                bundle,
                {"arm": "baseline", "action": "Bench", "run_dir": "devrun_01", "index": 1},
                60.0,
            )
            self.assertTrue(result["available"])
            self.assertEqual(result["first_drop"]["preceding_action"], "Packet Sniffer")
            self.assertEqual(result["first_drop"]["rx_bytes_per_s"], 4000.0)
            self.assertEqual(result["first_drop"]["uart_dropped_delta"], 100)
            self.assertEqual(result["first_drop"]["rx_consumed_delta"], 19900)
            self.assertEqual(result["first_drop"]["rx_callbacks_delta"], 80)
            self.assertEqual(result["first_drop"]["rx_queue_peak"], 512)
            self.assertTrue(all(result["available_diagnostics"].values()))


class UartDiagnosticsMatrixTest(unittest.TestCase):
    def _bundle(self, base: Path, name: str, *, action: str, wait: float, channel, health: dict):
        bundle = base / name
        modules = bundle / "flippergotchi" / "modules"
        modules.mkdir(parents=True)
        (bundle / "run_info.json").write_text(
            json.dumps({"action": action, "wait_seconds": wait, "channel": channel, "control_port": "COM5"}),
            encoding="utf-8",
        )
        row = {"type": "outcome", "health": health}
        (modules / "module_1.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
        return bundle

    def test_conservation_queue_cap_and_verdicts(self) -> None:
        tool = load_tool("audit_uart_diagnostics")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            low = {"rx_bytes": 1000, "rx_consumed": 1000, "uart_dropped": 0, "rx_callbacks": 20,
                   "rx_queue_peak": 100, "rx_max_chunk": 100, "parser_errors": 0}
            high = {"rx_bytes": 20000, "rx_consumed": 17500, "uart_dropped": 2450, "rx_callbacks": 90,
                    "rx_queue_peak": tool.RX_BUFFER_BYTES, "rx_max_chunk": 256, "parser_errors": 0}
            self._bundle(base, "devrun_2026-11-20_low", action="Beacon", wait=5, channel=None, health=low)
            self._bundle(base, "devrun_2026-11-20_high", action="Packet", wait=5, channel=1, health=high)
            rows = [tool.audit_bundle(b) for b in sorted(base.glob("devrun_*"))]
            high_row = next(r for r in rows if r["action"] == "Packet")
            low_row = next(r for r in rows if r["action"] == "Beacon")
            self.assertTrue(low_row["conservation_ok"] and low_row["health"]["uart_dropped"] == 0)
            self.assertTrue(high_row["conservation_ok"])  # 20000 - 17500 - 2450 = 50 residual
            self.assertTrue(high_row["queue_hit_cap"])
            verdict = tool.verdicts(rows, tool.summarise(rows))
            self.assertTrue(verdict["all_pass"])
            self.assertTrue(verdict["checks"]["high_load_queue_cap_reproduced"])

    def test_incomplete_capture_and_broken_conservation(self) -> None:
        tool = load_tool("audit_uart_diagnostics")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "devrun_2026-11-20_broken").mkdir()
            bad = {"rx_bytes": 10000, "rx_consumed": 100, "uart_dropped": 100, "rx_callbacks": 5,
                   "rx_queue_peak": 50, "rx_max_chunk": 50, "parser_errors": 0}
            self._bundle(base, "devrun_2026-11-20_bad", action="Packet", wait=5, channel=1, health=bad)
            rows = [tool.audit_bundle(b) for b in sorted(base.glob("devrun_*"))]
            broken = next(r for r in rows if r["status"] == "incomplete_capture")
            bad_row = next(r for r in rows if r.get("action") == "Packet")
            self.assertEqual(broken["status"], "incomplete_capture")
            self.assertFalse(bad_row["conservation_ok"])  # residual 9800 exceeds the 2048-byte queue
            verdict = tool.verdicts(rows, tool.summarise(rows))
            self.assertFalse(verdict["all_pass"])


class WalkSurveyAnalysisTest(unittest.TestCase):
    def _telemetry(self, tick_bssids, reference=False):
        return [
            {
                "type": "event",
                "tick": tick,
                "bssid": bssid,
                "walk_reference": "true" if reference else "false",
            }
            for tick, bssid in tick_bssids
        ]

    def test_discovery_curve_dedupes_bssids(self) -> None:
        tool = load_tool("analyze_walk_survey")
        telemetry = self._telemetry([
            (100, "aa"), (200, "bb"), (300, "aa"), (400, "cc"),
        ])
        curve = tool.discovery_curve(telemetry)
        self.assertEqual(curve["unique_bssids_total"], 3)
        self.assertEqual([p["unique_bssids"] for p in curve["points"]], [1, 2, 3])
        self.assertEqual(curve["points"][0]["elapsed_ms"], 0)

    def test_rf_segmentation_splits_on_fingerprint_change(self) -> None:
        tool = load_tool("analyze_walk_survey")
        walk = [
            {"walk_event": "reference", "tick": 100, "walk_segment": 0},
            {"walk_event": "reference", "tick": 200, "walk_segment": 1},
            {"walk_event": "reference", "tick": 300, "walk_segment": 2},
        ]
        # First window: aa,bb. Second: aa,bb,cc (overlap 2/3). Third: all new (overlap 0).
        telemetry = self._telemetry([
            (100, "aa"), (100, "bb"),
            (200, "aa"), (200, "bb"), (200, "cc"),
            (300, "xx"), (300, "yy"),
        ], reference=True)
        result = tool.segment_rf_context(walk, telemetry, 0.5)
        self.assertEqual(result["segment_count"], 2)
        self.assertEqual(result["segments"][0]["rf_context_segment"], 0)
        self.assertEqual(result["segments"][2]["rf_context_segment"], 1)
        self.assertEqual(result["fingerprint_source"], "reference-scan telemetry only")
        self.assertIn("not proof", result["note"])

    def test_rf_segmentation_ignores_non_reference_action_telemetry(self) -> None:
        tool = load_tool("analyze_walk_survey")
        walk = [
            {"walk_event": "reference", "tick": 100, "walk_segment": 0},
            {"walk_event": "reference", "tick": 200, "walk_segment": 0},
        ]
        # Only reference rows define fingerprints. The dense action telemetry
        # between them shares no BSSIDs with either reference, so counting it
        # would create a false environment switch.
        telemetry = self._telemetry([
            (100, "aa"), (100, "bb"),
            (150, "qq"), (160, "rr"), (170, "ss"),
            (200, "aa"), (200, "bb"),
        ])
        telemetry[-2]["walk_reference"] = "true"
        telemetry[-1]["walk_reference"] = "true"
        telemetry[0]["walk_reference"] = "true"
        telemetry[1]["walk_reference"] = "true"
        result = tool.segment_rf_context(walk, telemetry, 0.5)
        self.assertEqual(result["segment_count"], 1)
        self.assertEqual(result["segments"][1]["overlap_with_previous"], 1.0)

    def test_reliability_and_marks(self) -> None:
        tool = load_tool("analyze_walk_survey")
        walk = [
            {"walk_event": "start", "uart_dropped": 0, "rx_queue_peak": 100,
             "battery_pct": 90, "sd_free_bytes": 1000, "parser_errors": 0},
            {"walk_event": "health", "uart_dropped": 500, "rx_queue_peak": 2048,
             "battery_pct": 70, "sd_free_bytes": 800, "parser_errors": 2,
             "heap_free_bytes": 19000, "heap_max_block_bytes": 17000},
            {"walk_event": "mark", "tick": 50, "elapsed_ms": 50, "walk_segment": 1,
             "detail": "mark #1"},
        ]
        rel = tool.reliability(walk, [])
        self.assertTrue(rel["queue_cap_hit"])
        self.assertEqual(rel["uart_dropped_max_cumulative"], 500)
        self.assertEqual(rel["battery_pct_min"], 70)
        self.assertEqual(rel["parser_errors_max"], 2)
        self.assertEqual(rel["heap_free_bytes_min"], 19000)
        self.assertEqual(rel["heap_max_block_bytes_min"], 17000)
        self.assertEqual(len(tool.marks(walk)), 1)

    def test_session_header_prefers_footer_completion_reason(self) -> None:
        tool = load_tool("analyze_walk_survey")
        walk = [
            {"walk_event": "header", "schema_version": 2,
             "completion_reason": "running", "build_id": "test-build"},
            {"walk_event": "footer", "completion_reason": "operator-stop"},
        ]
        header = tool.session_header(walk, {})
        self.assertEqual(header["completion_reason"], "operator-stop")
        self.assertEqual(header["schema_version"], 2)
        self.assertEqual(header["build_id"], "test-build")

    def test_export_selection_keeps_windows_across_index_spaces(self) -> None:
        exporter = load_tool("export_walk_survey")
        listing = {
            "logs": ["session_183.log", "session_184.log"],
            "telemetry": ["session_183.jsonl", "session_184.jsonl"],
            "modules": ["module_183.jsonl", "module_184.jsonl"],
            "windows": ["windows_132.jsonl"],
            "raw_frames": ["session_54.pcap"],
        }
        selected = exporter.select_export_files(listing, 183)
        self.assertEqual(selected["modules"], ["module_184.jsonl"])
        # Privacy default: raw UART logs and PCAP are opt-in only.
        self.assertNotIn("logs", selected)
        self.assertNotIn("raw_frames", selected)
        self.assertEqual(selected["windows"], ["windows_132.jsonl"])

        with_raw = exporter.select_export_files(listing, 183, include_raw=True)
        self.assertEqual(with_raw["logs"], ["session_184.log"])
        # Independent counters: windows_132 and raw frame must still be pulled.
        self.assertEqual(with_raw["windows"], ["windows_132.jsonl"])
        self.assertEqual(with_raw["raw_frames"], ["session_54.pcap"])


class IssueOneGatesTest(unittest.TestCase):
    """Checks for the remaining Issue #1 code-side gates."""

    def test_crossover_pairs_and_reliability_gate(self) -> None:
        tool = load_tool("analyze_walk_survey")
        windows = []
        telemetry = []
        for i in range(1, 6):
            for arm, value in (("baseline", 1), ("adaptive", 3)):
                tick = i * 100 + (-10 if arm == "baseline" else 10)
                windows.append(
                    {
                        "tick": tick,
                        "arm": arm,
                        "pair_id": f"p{i:02d}",
                        "warmup": False,
                        "reference": False,
                        "observation": "valid",
                        "new_in_session": value,
                        "actual_dwell_ms": 10000,
                        "rx_dropped_delta": 0,
                    }
                )
                telemetry.extend(
                    {"tick": tick, "bssid": f"{arm}_{i:02d}_{n}"} for n in range(value)
                )
        result = tool.crossover_analysis(windows, telemetry)
        self.assertEqual(result["paired_differences"], 5)
        self.assertGreater(result["adaptive_minus_baseline_mean"], 0)
        self.assertEqual(result["per_arm"]["adaptive"]["arm_new_total"], 15)
        self.assertEqual(result["per_arm"]["baseline"]["arm_new_total"], 5)
        self.assertTrue(result["reliability_gate_passed"])

        windows[0]["rx_dropped_delta"] = 99
        dirty = tool.crossover_analysis(windows, telemetry)
        self.assertFalse(dirty["reliability_gate_passed"])

    def test_crossover_time_normalizes_unequal_dwell(self) -> None:
        tool = load_tool("analyze_walk_survey")
        windows = []
        telemetry = []
        for i in range(1, 6):
            for arm, dwell, value in (("baseline", 40000, 20), ("adaptive", 20000, 20)):
                tick = i * 1000 + (0 if arm == "baseline" else 500)
                windows.append(
                    {
                        "tick": tick,
                        "arm": arm,
                        "pair_id": f"p{i:02d}",
                        "warmup": False,
                        "reference": False,
                        "observation": "valid",
                        "new_in_session": value,
                        "actual_dwell_ms": dwell,
                        "rx_dropped_delta": 0,
                    }
                )
                telemetry.extend(
                    {"tick": tick, "bssid": f"{arm}_{i:02d}_{n}"} for n in range(value)
                )
        result = tool.crossover_analysis(windows, telemetry)
        # Raw discoveries are equal, but adaptive used half the observation time.
        self.assertAlmostEqual(result["adaptive_minus_baseline_mean"], 0.5, places=3)
        self.assertFalse(result["reliability_gate_passed"])  # time ratio 2.0 > 1.5

    def test_crossover_reports_insufficient_data_explicitly(self) -> None:
        tool = load_tool("analyze_walk_survey")
        windows = [
            {
                "tick": 100,
                "arm": "baseline",
                "pair_id": "p01",
                "warmup": False,
                "reference": False,
                "observation": "valid",
                "new_in_session": 1,
                "actual_dwell_ms": 1000,
                "rx_dropped_delta": 0,
            }
        ]
        result = tool.crossover_analysis(windows, [{"tick": 100, "bssid": "aa"}])
        self.assertEqual(result["decision"], "insufficient-data")
        self.assertIn("cannot judge", result["classification"])
        self.assertFalse(result["reliability_gate_passed"])

    def test_walk_pair_budget_supports_confirmatory_floor(self) -> None:
        header = (ROOT / "firmware/flipper_app/services/walk_session.h").read_text(
            encoding="utf-8"
        )
        match = re.search(r"WALK_PAIR_LIMIT\s*\((\d+)\)", header)
        self.assertIsNotNone(match)
        self.assertGreaterEqual(int(match.group(1)), 15)

    def test_stable_site_requires_ground_truth(self) -> None:
        tool = load_tool("analyze_walk_survey")
        cross = {"reliability_gate_passed": True, "pairs": []}
        none = tool.site_ground_truth([], [], cross)
        self.assertFalse(none["confirmatory_gate_passed"])
        anns = [
            {"site_id": s, "stable": True, "pair_ids": [f"p{i:02d}" for i in range(5)]}
            for s in ("a", "b", "c")
        ]
        pairs = [
            {"pair_id": f"p{i:02d}"}
            for i in range(5)
        ]
        cross_with_pairs = {"reliability_gate_passed": True, "pairs": pairs}
        good = tool.site_ground_truth([], anns, cross_with_pairs)
        self.assertTrue(good["confirmatory_gate_passed"])
        self.assertEqual(good["distinct_stable_sites"], 3)

    def test_manifest_verifier_rejects_raw_in_default_export(self) -> None:
        verifier = load_tool("verify_walk_manifest")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "flippergotchi" / "modules"
            data.mkdir(parents=True)
            artifact = data / "module_1.jsonl"
            artifact.write_text('{"type":"walk_window"}\n', encoding="utf-8")
            rel = "flippergotchi/modules/module_1.jsonl"
            digest = verifier.sha256_file(artifact)
            manifest = {
                "include_raw": False,
                "artifact_sha256": {rel: digest},
            }
            (root / "run_info.json").write_text(json.dumps(manifest), encoding="utf-8")
            ok, errors = verifier.verify(root)
            self.assertTrue(ok, errors)
            manifest["artifact_sha256"]["flippergotchi/logs/session_1.log"] = digest
            (root / "run_info.json").write_text(json.dumps(manifest), encoding="utf-8")
            ok, errors = verifier.verify(root)
            self.assertFalse(ok)
            self.assertTrue(any("raw artifact" in e for e in errors))

    def test_uart_stress_parser_detects_gap_and_checksum(self) -> None:
        verifier = load_tool("verify_uart_stress")
        payload1 = "ab" * 16
        payload3 = "cd" * 16
        lines = [
            "FGSTRESS_START,5000,32,10000",
            f"FGSTRESS,1,32,{sum(payload1.encode()) % 65521},{payload1}",
            f"FGSTRESS,3,32,{sum(payload3.encode()) % 65521 + 1},{payload3}",
            "FGSTRESS_END,3,10000000",
        ]
        result = verifier.parse_stress_lines(lines)
        self.assertEqual(result["frames_parsed"], 2)
        self.assertEqual(result["missing_frames"], 1)
        self.assertEqual(len(result["errors"]), 1)

    def test_shadow_stop_keeps_conservative_default(self) -> None:
        tool = load_tool("shadow_stop_eval")
        windows = [
            {
                "tick": i,
                "new_in_session": 10 if i in (0, 1, 2, 8) else 0,
                "decision_value_x100": 70 if i < 3 else 10,
                "actual_dwell_ms": 1000,
            }
            for i in range(10)
        ]
        out = tool.evaluate_session(windows, 60, 2)
        self.assertTrue(out["stopped"])
        self.assertLess(out["retention"], 0.9)
        self.assertFalse(out["gate_passed"])

        # The old zero-counter bug made retention 1.0 automatically. Such a
        # session must not pass the gate or be used to enable the stop rule.
        zero = [
            {
                "tick": i,
                "new_in_session": 0,
                "decision_value_x100": 10,
                "actual_dwell_ms": 1000,
            }
            for i in range(10)
        ]
        uninformative = tool.evaluate_session(zero, 60, 2)
        self.assertTrue(uninformative["stopped"])
        self.assertFalse(uninformative["informative"])
        self.assertFalse(uninformative["gate_passed"])
        self.assertFalse(
            any(r["gate_passed"] for r in tool.sweep([zero]))
        )


class ABAnalyzerTest(unittest.TestCase):
    def _write_bundle(
        self,
        root: Path,
        location: str,
        rates: list[tuple[str, int]],
        baseline_drops: int,
    ) -> Path:
        bundle = root / f"ab_test_{location}"
        bundle.mkdir(parents=True)
        manifest = {
            "schema_version": 1,
            "run_dir_style": "bundle-relative",
            "location": location,
            "budget_seconds": 60.0,
            "trials": [],
        }
        for index, (arm, new_bssids) in enumerate(rates, start=1):
            run_dir = bundle / f"devrun_{index:02d}_{arm}"
            modules = run_dir / "modules"
            modules.mkdir(parents=True)
            outcome = {
                "type": "outcome",
                "cycle": 1,
                "events": 10,
                "novelty": new_bssids,
                "execution": "completed",
                "observation": "valid",
                "health": {
                    "rx_bytes": 1000,
                    "uart_dropped": baseline_drops if arm == "baseline" else 0,
                    "parser_errors": 0,
                },
            }
            (modules / "outcome.jsonl").write_text(
                json.dumps(outcome) + "\n", encoding="utf-8"
            )
            manifest["trials"].append(
                {
                    "index": index,
                    "arm": arm,
                    "action": "Auto" if arm == "adaptive" else "Bench",
                    "run_dir": run_dir.name,
                    "returncode": 0,
                    "error": None,
                }
            )
        (bundle / "manifest.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )
        return bundle

    def test_single_location_reports_confound(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rates = [("adaptive", 62), ("baseline", 53)] * 3
            bundle = self._write_bundle(Path(tmp), "pilot", rates, baseline_drops=100)
            result = ab.analyze_bundle(bundle, seed=0)

            self.assertTrue(result["reliability"]["confounded"])
            self.assertIn("pilot signal only", result["verdict"])
            self.assertIn("UART reliability confounded", result["verdict"])
            self.assertEqual(result["by_arm"]["adaptive"]["rate_per_min"]["mean"], 62.0)
            self.assertEqual(result["by_arm"]["baseline"]["uart_dropped_total"], 300)
            drop_free = result["reliability_strata"]["drop_free"]
            self.assertEqual(drop_free["adaptive"]["trials"], 3)
            self.assertEqual(drop_free["baseline"]["trials"], 0)
            self.assertIsNone(drop_free["comparison"]["mean_diff"])

    def test_three_clean_locations_can_be_a_win(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            results = []
            for location in ("a", "b", "c"):
                rates = [("adaptive", 62), ("baseline", 53)] * 3
                bundle = self._write_bundle(Path(tmp), location, rates, baseline_drops=0)
                results.append(ab.analyze_bundle(bundle, seed=0))

            trials = [t for result in results for t in result["trials"]]
            ci = ab.bootstrap_diff(
                [float(t["rate_per_min"]) for t in trials if t["arm"] == "adaptive"],
                [float(t["rate_per_min"]) for t in trials if t["arm"] == "baseline"],
                seed=0,
            )
            reliability = ab.reliability_summary(trials)
            self.assertFalse(reliability["confounded"])
            self.assertEqual(ab.verdict(ci, 3, reliability), "adaptive wins (CI > 0)")
            self.assertEqual(
                ab.reliability_strata(trials)["drop_free"]["comparison"]["mean_diff"],
                9.0,
            )
            paired_by_location = {
                r["location"]: [p["diff"] for p in r["paired"]["pairs"]]
                for r in results
            }
            paired = ab.paired_bootstrap(paired_by_location, seed=0)
            self.assertEqual(paired["n_locations"], 3)
            self.assertEqual(paired["n_pairs"], 9)
            self.assertEqual(paired["mean_diff"], 9.0)


class MarginalFloorCalibrationTest(unittest.TestCase):
    def test_discovery_curve_uses_reported_novelty_count(self) -> None:
        outcomes = [
            {"tick": 1000, "cycle": 1, "novelty": 4, "belief": {"novelty_count": 4, "best_score_x100": 50}},
            {"tick": 11000, "cycle": 2, "novelty": 9, "belief": {"novelty_count": 13, "best_score_x100": 40}},
        ]
        curve = cal.discovery_curve(outcomes)
        self.assertEqual(curve["budget_s"], 10.0)
        self.assertEqual(curve["total_novelty"], 13)
        self.assertEqual([p["novelty_cumulative"] for p in curve["points"]], [4, 13])

    def test_stop_rule_is_disabled_at_floor_zero(self) -> None:
        curve = {
            "points": [
                {"cycle": 1, "elapsed_s": 0.0, "novelty_cumulative": 20, "best_score_x100": 10},
                {"cycle": 2, "elapsed_s": 10.0, "novelty_cumulative": 30, "best_score_x100": 10},
            ],
            "budget_s": 10.0,
            "total_novelty": 30,
        }
        result = cal.simulate_stop_rule(curve, 0, 2)
        self.assertFalse(result["stopped"])
        self.assertEqual(result["retained_coverage"], 1.0)
        self.assertEqual(result["time_saved_s"], 0.0)

    def test_stop_rule_streak_and_coverage(self) -> None:
        curve = {
            "points": [
                {"cycle": 1, "elapsed_s": 0.0, "novelty_cumulative": 10, "best_score_x100": 55},
                {"cycle": 2, "elapsed_s": 10.0, "novelty_cumulative": 20, "best_score_x100": 45},
                {"cycle": 3, "elapsed_s": 20.0, "novelty_cumulative": 25, "best_score_x100": 45},
            ],
            "budget_s": 20.0,
            "total_novelty": 25,
        }
        result = cal.simulate_stop_rule(curve, 50, 2)
        self.assertTrue(result["stopped"])
        self.assertEqual(result["stop_cycle"], 3)
        self.assertAlmostEqual(result["retained_coverage"], 1.0)
        self.assertEqual(result["time_saved_s"], 0.0)

    def test_conservative_gate_needs_coverage_and_savings(self) -> None:
        curve = {
            "points": [
                {"cycle": 1, "elapsed_s": 0.0, "novelty_cumulative": 95, "best_score_x100": 55},
                {"cycle": 2, "elapsed_s": 10.0, "novelty_cumulative": 98, "best_score_x100": 45},
                {"cycle": 3, "elapsed_s": 20.0, "novelty_cumulative": 99, "best_score_x100": 45},
                {"cycle": 4, "elapsed_s": 40.0, "novelty_cumulative": 100, "best_score_x100": 45},
            ],
            "budget_s": 40.0,
            "total_novelty": 100,
        }
        rows = {r["floor_x100"]: r for r in cal.evaluate_rules([curve], (0, 50), (2,))}
        self.assertFalse(rows[0]["passes_conservative_gate"])
        self.assertTrue(rows[50]["passes_conservative_gate"])


class ArchiveSafetyTest(unittest.TestCase):
    def test_verify_local_copy_detects_size_and_checksum_mismatch(self) -> None:
        tool = load_tool("archive_safety")
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.jsonl"
            good.write_text('{"ok":true}\n', encoding="utf-8")
            ok, reason = tool.verify_local_copy(good, good.stat().st_size, tool.md5_file(good))
            self.assertTrue(ok, reason)

            bad = tool.verify_local_copy(good, good.stat().st_size + 1, tool.md5_file(good))
            self.assertFalse(bad[0])
            self.assertIn("size", bad[1])

            bad_md5 = tool.verify_local_copy(good, good.stat().st_size, "0" * 32)
            self.assertFalse(bad_md5[0])
            self.assertIn("md5", bad_md5[1])

            missing = tool.verify_local_copy(Path(tmp) / "missing", 1, "0" * 32)
            self.assertFalse(missing[0])

    def test_deletion_blocked_by_any_verification_failure(self) -> None:
        tool = load_tool("archive_safety")
        verified = ["/ext/apps_data/flippergotchi/logs/session_1.log"]
        self.assertEqual(tool.deletion_candidates(verified, [], True), verified)
        self.assertEqual(tool.deletion_candidates(verified, [], False), [])
        self.assertEqual(
            tool.deletion_candidates(verified, ["checksum mismatch"], True), []
        )


class FileStreamProtocolTest(unittest.TestCase):
    def test_framed_records_parse(self) -> None:
        tool = load_tool("fgc_protocol")
        begin = tool.BEGIN_RE.match(
            "@FGC:FILE BEGIN path=/ext/apps_data/flippergotchi/logs/session_1.log "
            "bytes=3 crc32=ieee"
        )
        self.assertIsNotNone(begin)
        self.assertEqual(begin.group(2), "3")

        data = tool.DATA_RE.match("@FGC:FILE DATA 0 YWJj")
        self.assertIsNotNone(data)
        self.assertEqual(data.group(2), "YWJj")

        end = tool.END_RE.match(
            "@FGC:FILE END path=/ext/apps_data/flippergotchi/logs/session_1.log "
            "bytes=3 crc32=352441c2 status=ok"
        )
        self.assertIsNotNone(end)
        self.assertEqual(end.group(4), "ok")

        error = tool.ERROR_RE.match("@FGC:FILE ERROR path=/ext/x code=READ_FAILED")
        self.assertIsNotNone(error)
        self.assertEqual(error.group(2), "READ_FAILED")

    def test_crc_matches_firmware_definition(self) -> None:
        tool = load_tool("fgc_protocol")
        self.assertEqual(tool.crc32(b"abc"), 0x352441C2)
        self.assertEqual(tool.crc32(b"c", tool.crc32(b"ab")), 0x352441C2)


class CaptureClassifierTest(unittest.TestCase):
    def test_airgorah_message_classification_and_pmkid_guard(self) -> None:
        tool = load_tool("capture_classifier")
        self.assertEqual(tool.classify_message(0x008A), 1)
        self.assertEqual(tool.classify_message(0x010A), 2)
        self.assertEqual(tool.classify_message(0x13CA), 3)
        self.assertEqual(tool.classify_message(0x030A), 4)
        self.assertIsNone(tool.classify_message(0x0382))  # group rekey
        pmkid_data = tool.PMKID_OUI + b"\x11" * 16
        self.assertTrue(tool.has_crackable_pmkid(0x0001, pmkid_data))
        self.assertFalse(tool.has_crackable_pmkid(0x0000, pmkid_data))  # WPA3-SAE
        self.assertFalse(tool.has_crackable_pmkid(0x0001, tool.PMKID_OUI + b"\x00" * 16))

    def test_bitmask_timeline_marks_first_crackable_material(self) -> None:
        tool = load_tool("capture_classifier")
        bssid = bytes.fromhex("001122334455")
        sta = bytes.fromhex("66778899aabb")
        pmkid_bssid = bytes.fromhex("aabbccddeeff")
        keys = [
            {"bssid": bssid, "sta": sta, "key_info": 0x008A, "key_data": b""},
            {"bssid": bssid, "sta": sta, "key_info": 0x010A, "key_data": b""},
            {
                "bssid": pmkid_bssid,
                "sta": sta,
                "key_info": 0x0001,
                "key_data": tool.PMKID_OUI + b"\x11" * 16,
            },
        ]
        records = [(1000, b"m1"), (2000, b"m2"), (3000, b"pmkid")]
        with mock.patch.object(tool.extract_handshake, "parse_eapol", side_effect=keys):
            result = tool.classify_records(
                tool.LINKTYPE_IEEE802_11, records, "test.pcap"
            )
        rows = {row["bssid"]: row for row in result["bssids"]}
        self.assertTrue(rows[bssid.hex()]["handshake"])
        self.assertEqual(rows[bssid.hex()]["first_handshake_ms"], 2000)
        self.assertTrue(rows[pmkid_bssid.hex()]["pmkid"])
        self.assertEqual(rows[pmkid_bssid.hex()]["first_pmkid_ms"], 3000)
        self.assertTrue(result["offline_only"])
        self.assertTrue(result["no_password_recovery"])

    def test_capture_material_is_a_coprimary_ab_metric(self) -> None:
        tool = load_tool("analyze_walk_survey")
        windows = []
        telemetry = []
        capture_events = []
        for i in range(1, 6):
            for arm, value in (("baseline", 1), ("adaptive", 3)):
                tick = i * 100 + (-10 if arm == "baseline" else 10)
                windows.append(
                    {
                        "tick": tick,
                        "arm": arm,
                        "pair_id": f"p{i:02d}",
                        "warmup": False,
                        "reference": False,
                        "observation": "valid",
                        "new_in_session": value,
                        "actual_dwell_ms": 10000,
                        "rx_dropped_delta": 0,
                    }
                )
                telemetry.extend(
                    {"tick": tick, "bssid": f"{arm}_{i:02d}_{n}"} for n in range(value)
                )
                capture_events.extend(
                    {"tick": tick, "bssid": f"cap_{arm}_{i:02d}_{n}", "kind": "handshake"}
                    for n in range(value)
                )
        capture = {
            "available": True,
            "aligned_to_walk_ticks": True,
            "material_timeline": capture_events,
        }
        result = tool.crossover_analysis(windows, telemetry, capture)
        self.assertTrue(result["capture_material_available"])
        self.assertTrue(result["capture_material_sufficient"])
        self.assertGreater(result["adaptive_minus_baseline_capture_mean"], 0)
        self.assertTrue(result["co_primary_gate_passed"])
        self.assertEqual(
            [m["name"] for m in result["primary_metrics"]],
            ["bssid_discovery_rate_per_s", "crackable_material_rate_per_s"],
        )

        missing = tool.crossover_analysis(
            windows, telemetry, {"available": False, "aligned_to_walk_ticks": False}
        )
        self.assertFalse(missing["capture_material_available"])
        self.assertIsNone(missing["co_primary_gate_passed"])

        site = tool.site_ground_truth(
            [],
            [],
            {"reliability_gate_passed": True, "pairs": [], "co_primary_gate_passed": False},
        )
        self.assertFalse(site["confirmatory_gate_passed"])
        self.assertTrue(any("co-primary" in reason for reason in site["reasons"]))


class ProtocolV2Test(unittest.TestCase):
    def test_hello_and_offset_begin_records_parse(self) -> None:
        tool = load_tool("fgc_protocol")
        self.assertEqual(tool.PROTOCOL_VERSION, "fgc-file-v2")
        hello = tool.HELLO_RE.match("@FGC:FILE HELLO version=fgc-file-v2")
        self.assertIsNotNone(hello)
        begin = tool.BEGIN_RE.match(
            "@FGC:FILE BEGIN path=/ext/apps_data/flippergotchi/logs/session_1.log "
            "bytes=10 crc32=ieee version=fgc-file-v2 offset=4 prefix_crc32=9be7e8de"
        )
        self.assertIsNotNone(begin)
        self.assertEqual(begin.group(3), "ieee")
        self.assertEqual(begin.group(5), "4")
        data = tool.DATA_RE.match("@FGC:FILE DATA 4 YWJjZA==")
        self.assertEqual(int(data.group(1)), 4)

    def test_firmware_emits_v2_contract(self) -> None:
        source = (ROOT / "firmware/flipper_app/services/file_stream.c").read_text(
            encoding="utf-8"
        )
        self.assertIn("@FGC:FILE HELLO version=%s", source)
        self.assertIn("prefix_crc32=%08lx", source)
        self.assertIn("@FGC:FILE DATA %lu %s", source)
        launcher = (ROOT / "firmware/flipper_app/flippergotchi.c").read_text(
            encoding="utf-8"
        )
        self.assertIn("stream_offset", launcher)


class RadioCleanupTest(unittest.TestCase):
    def test_walk_report_counts_radio_cleanup_events(self) -> None:
        tool = load_tool("analyze_walk_survey")
        radio = [
            {
                "event": "stop-command",
                "stop_command_sent": True,
                "disconnect_command": "stopscan",
            },
            {
                "event": "worker-idle",
                "stop_command_sent": True,
                "disconnect_command": "stopscan",
            },
            {
                "event": "stop-command",
                "router_teardown_by_worker": True,
                "disconnect_command": "wifi -disconnect",
            },
            {
                "event": "startup-recovery",
                "disconnect_command": "stopscan",
            },
        ]
        report = tool.reliability([], [], radio)
        self.assertTrue(report["radio_cleanup_logged"])
        self.assertEqual(report["radio_stop_command_events"], 2)
        self.assertEqual(report["radio_worker_idle_events"], 1)
        self.assertEqual(report["radio_router_teardown_events"], 1)
        self.assertEqual(report["radio_startup_recovery_events"], 1)
        self.assertEqual(
            report["radio_disconnect_commands"],
            ["stopscan", "wifi -disconnect"],
        )
        self.assertFalse(tool.reliability([], [], [])["radio_cleanup_logged"])

    def test_cleanup_contract_exists_in_firmware_and_docs(self) -> None:
        source = (ROOT / "firmware/flipper_app/flippergotchi.c").read_text(
            encoding="utf-8"
        )
        self.assertIn('"stop-command"', source)
        self.assertIn('"worker-idle"', source)
        self.assertIn("disconnect_command", source)
        self.assertIn("flippergotchi_write_radio_state_locked", source)
        doc = ROOT / "docs/radio_state_restore_acceptance.md"
        self.assertTrue(doc.is_file())
        text = doc.read_text(encoding="utf-8")
        self.assertIn("router-transport", text)
        self.assertIn("Crash / power-cycle recovery", text)


class DependencyPolicyTest(unittest.TestCase):
    def test_optional_tools_are_not_required_at_startup(self) -> None:
        tool = load_tool("dependency_policy")
        result = tool.analysis_dependencies(raw_pcap_available=True)
        self.assertFalse(result["fail_closed"])
        self.assertTrue(all(item["status"] == "not-required" for item in result["tools"]))
        self.assertEqual(result["degradation"], [])

    def test_missing_recovery_tools_degrade_explicitly(self) -> None:
        tool = load_tool("dependency_policy")
        result = tool.analysis_dependencies(
            offline_recovery_requested=True,
            explicit={
                "hashcat": "/definitely/missing/hashcat",
                "aircrack-ng": "/definitely/missing/aircrack-ng",
                "hcxpcapngtool": "/definitely/missing/hcxpcapngtool",
            },
        )
        self.assertTrue(all(not item["available"] for item in result["tools"][:3]))
        self.assertEqual(len(result["degradation"]), 3)
        self.assertIn("material classification retained", result["degradation"][0])
        audit = (ROOT / "analysis/audit_handshake.py").read_text(encoding="utf-8")
        self.assertIn("dependency_fallbacks", audit)
        self.assertNotIn(
            "die(\"--use-hashcat requested but hashcat was not found", audit
        )


class UartStressVerifierTest(unittest.TestCase):
    def test_missing_source_is_not_reported_as_loss(self) -> None:
        tool = load_tool("verify_uart_stress")
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "session.log"
            log.write_text("BOOT_PROBE: begin\nTX stopscan\n", encoding="utf-8")
            report = tool.analyse(log)
            self.assertEqual(report["verdict"], "no_source_frames")
            self.assertEqual(report["frames_received"], 0)


class WalkBundleReportTest(unittest.TestCase):
    def _write_jsonl(self, path: Path, rows: list[dict], malformed: bool = False) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "\n".join(json.dumps(row) for row in rows) + "\n"
        if malformed:
            text += "{not json}\n"
        path.write_text(text, encoding="utf-8")

    def _make_bundle(self, bundle: Path, with_windows: bool = True) -> Path:
        bundle = Path(bundle)
        module_rel = Path("flippergotchi/modules/module_1.jsonl")
        module_rows = [
            {
                "type": "module",
                "phase": "walk",
                "walk_event": "start",
                "tick": 1000,
                "schema_version": "2.1",
                "walk_start_tick": 1000,
                "uart_dropped": 0,
                "rx_queue_peak": 0,
                "parser_errors": 0,
            },
            {
                "type": "walk_window",
                "tick": 2000,
                "ch": 6,
                "arm": "baseline",
                "pair_id": "p01",
                "observation": "valid",
                "execution": "completed",
                "actual_dwell_ms": 5000,
                "requested_dwell_ms": 5000,
                "new_in_session": 1,
                "rx_dropped_delta": 0,
            },
            {
                "type": "outcome",
                "tick": 4500,
                "action": "Beacon",
                "observation": "valid",
                "execution": "completed",
            },
            {
                "type": "radio_state",
                "tick": 5000,
                "phase": "stop",
                "event": "stop-command",
                "stop_command_sent": True,
                "router_teardown_by_worker": False,
                "disconnect_command": "stopscan",
            },
            {
                "type": "radio_state",
                "tick": 5100,
                "phase": "stop",
                "event": "worker-idle",
                "stop_command_sent": True,
                "router_teardown_by_worker": False,
                "disconnect_command": "stopscan",
            },
        ]
        self._write_jsonl(bundle / module_rel, module_rows, malformed=True)
        self._write_jsonl(
            bundle / "flippergotchi/telemetry/session_1.jsonl",
            [
                {"tick": 1500, "bssid": "aa:bb:cc:dd:ee:01", "channel": 6},
                {"tick": 2500, "bssid": "aa:bb:cc:dd:ee:02", "channel": 11},
            ],
        )
        if with_windows:
            self._write_jsonl(
                bundle / "flippergotchi/windows/windows_1.jsonl",
                [
                    {
                        "type": "window",
                        "tick": 3000,
                        "ch": 6,
                        "dwell_s": 5,
                        "strategy": "auto-policy",
                        "choice_reason": "score-coverage",
                        "session_id": 1,
                        "new_in_session": 1,
                        "new_in_window": 1,
                        "aps_seen": 1,
                    },
                    {
                        "type": "window",
                        "tick": 4000,
                        "ch": 11,
                        "dwell_s": 5,
                        "strategy": "auto-policy",
                        "choice_reason": "score-coverage",
                        "session_id": 1,
                        "new_in_session": 1,
                        "new_in_window": 1,
                        "aps_seen": 1,
                    },
                ],
            )
        digest = hashlib.sha256((bundle / module_rel).read_bytes()).hexdigest()
        (bundle / "run_info.json").write_text(
            json.dumps(
                {
                    "manifest_version": 2,
                    "control_port": "COM5",
                    "include_raw": False,
                    "artifact_sha256": {module_rel.as_posix(): digest},
                }
            ),
            encoding="utf-8",
        )
        return bundle

    def test_report_reuses_verifier_analyzer_and_replay(self) -> None:
        tool = load_tool("report_walk_bundle")
        with tempfile.TemporaryDirectory() as tmp:
            bundle = self._make_bundle(Path(tmp) / "walk_1")
            report = tool.build_bundle_report(bundle)
            self.assertEqual(report["manifest"]["status"], "verified")
            self.assertEqual(report["review"]["unique_bssids"], 2)
            self.assertGreater(report["review"]["discoveries_per_minute"], 0)
            self.assertIn(6, report["review"]["channel_coverage"]["union"])
            self.assertEqual(
                report["review"]["incomplete_records"]["json_parse_errors"], 1
            )
            self.assertTrue(report["review"]["cleanup_observed"])

            scheduler = report["scheduler"]
            self.assertEqual(scheduler["status"], "available")
            self.assertEqual(scheduler["on_device_score_branch_windows"], 2)
            self.assertGreaterEqual(scheduler["replay_score_branch_windows"], 1)
            markdown = tool.render_markdown(
                {
                    "report_version": tool.REPORT_VERSION,
                    "bundles": [report],
                }
            )
            self.assertIn("Scheduler decisions", markdown)
            self.assertIn("per minute", markdown)

    def test_empty_scheduler_windows_are_explicitly_unavailable(self) -> None:
        tool = load_tool("report_walk_bundle")
        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = self._make_bundle(Path(tmp) / "walk_1", with_windows=False)
            report = tool.build_bundle_report(bundle_path)
            scheduler = report["scheduler"]
            self.assertEqual(scheduler["status"], "unavailable")
            self.assertIsNone(scheduler["on_device_score_branch_windows"])
            self.assertIn("no scheduler-window records", scheduler["reason"])
            self.assertEqual(report["review"]["incomplete_records_total"], 1)

    def test_parent_directory_discovers_nested_bundles(self) -> None:
        tool = load_tool("report_walk_bundle")
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp) / "validation"
            first = self._make_bundle(parent / "devrun_1")
            second = self._make_bundle(parent / "devrun_2", with_windows=False)
            found = tool.discover_bundles([str(parent)])
            self.assertEqual(found, [first, second])


if __name__ == "__main__":
    unittest.main()
