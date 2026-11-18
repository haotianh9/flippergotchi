#!/usr/bin/env python3
"""Small dependency-free regression tests for the host-side analysis tools.

CI runs these with ``python -m unittest discover -s tests -p 'test_*.py'``.
They exercise the pure parts of belief replay and A/B aggregation using
synthetic data, so they pass on a fresh clone without hardware captures.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import analyze_ab_trials as ab  # noqa: E402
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
                    "health": {"rx_bytes": 20000, "uart_dropped": 100, "parser_errors": 0},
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


if __name__ == "__main__":
    unittest.main()
