#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for tools/space_observatory_cli.py, D05 CLI, and run_desktop_campaign.ps1."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _sub in (ROOT / "analysis", ROOT / "tools"):
    if str(_sub) not in sys.path:
        sys.path.insert(0, str(_sub))

import run_weak_signal_injection_bench as d05_cli  # noqa: E402
import space_observatory_cli as socli  # noqa: E402


class TestSpaceObservatoryUnifiedCLI(unittest.TestCase):
    def test_all_five_subcommands_end_to_end_mock(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_so_cli_") as tmp:
            camp_dir = Path(tmp) / "campaign"

            # 1. desk --source mock
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = socli.main([
                    "desk", "--source", "mock",
                    "--d02-duration-s", "120",
                    "--d02-max-cycles", "2",
                    "--out-dir", str(camp_dir / "desk"),
                    "--json",
                ])
            self.assertEqual(rc, 0)
            desk_doc = json.loads(buf.getvalue())
            self.assertEqual(desk_doc["subcommand"], "desk")
            self.assertIn("D02", desk_doc["steps"])
            self.assertIn("D04", desk_doc["steps"])
            self.assertIn("D05", desk_doc["steps"])
            self.assertIn("D06", desk_doc["steps"])

            # 2. field --source mock (indoor & outdoor)
            for env_name in ("indoor", "outdoor"):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = socli.main([
                        "field", "--source", "mock",
                        "--env", env_name,
                        "--antenna-orient", "vertical",
                        "--bursts-per-freq", "2",
                        "--out-dir", str(camp_dir / f"field_{env_name}"),
                        "--json",
                    ])
                self.assertEqual(rc, 0)
                f_doc = json.loads(buf.getvalue())
                self.assertEqual(f_doc["segments"], 1)

            # 3. satellite --source mock --plan-only
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = socli.main([
                    "satellite", "--source", "mock",
                    "--plan-only", "--hours", "12", "--max-passes", "4",
                    "--out-dir", str(camp_dir / "sat_plan"),
                    "--json",
                ])
            self.assertEqual(rc, 0)
            sat_doc = json.loads(buf.getvalue())
            self.assertTrue(sat_doc["plan_only"])
            self.assertGreaterEqual(sat_doc["summary"]["passes_planned"], 1)

            # 4. portable on synthetic Walk Survey fixture
            walk1 = camp_dir / "walk1"
            walk1.mkdir(parents=True)
            (walk1 / "events.jsonl").write_text(
                "\n".join([
                    json.dumps({"walk_event": "MARK", "elapsed_s": 120.0, "health": {"uart_rx_drops": 0}}),
                    json.dumps({"walk_event": "health", "elapsed_s": 1850.0, "health": {"uart_rx_drops": 0}}),
                ]) + "\n",
                encoding="utf-8",
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = socli.main([
                    "portable", "--walk-dirs", str(walk1),
                    "--out-dir", str(camp_dir / "portable"),
                    "--json",
                ])
            self.assertEqual(rc, 0)
            p_doc = json.loads(buf.getvalue())
            self.assertEqual(p_doc["walks_passed_30min"], 1)
            self.assertFalse(p_doc["f2_gate_pass"])  # needs 3 passing walks

            # 5. report aggregation
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = socli.main([
                    "report", "--campaign-dir", str(camp_dir),
                    "--out-dir", str(camp_dir / "summary"),
                    "--json",
                ])
            self.assertEqual(rc, 0)
            r_doc = json.loads(buf.getvalue())
            self.assertEqual(r_doc["desk_count"], 1)
            self.assertEqual(len(r_doc["field_segments"]), 2)
            self.assertGreaterEqual(len(r_doc["satellite_reports"]), 1)
            self.assertEqual(len(r_doc["portable_f2_reports"]), 1)
            self.assertTrue((camp_dir / "summary" / "campaign_comparison_report.md").is_file())

    def test_d05_cli_mock(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_d05_cli_") as tmp:
            out_d = Path(tmp) / "d05"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = d05_cli.main([
                    "--source", "mock",
                    "--trials", "1",
                    "--out-dir", str(out_d),
                    "--json",
                ])
            self.assertEqual(rc, 0)
            doc = json.loads(buf.getvalue())
            self.assertEqual(doc["negative_controls"]["false_attribution_count"], 0)
            self.assertTrue((out_d / "d05_injection_report.md").is_file())

    def test_desktop_campaign_ps1_exists_and_has_spdx(self) -> None:
        ps1 = ROOT / "tools" / "run_desktop_campaign.ps1"
        self.assertTrue(ps1.is_file())
        txt = ps1.read_text(encoding="utf-8")
        self.assertIn("SPDX-License-Identifier: LicenseRef-MITNC-1.0", txt)
        self.assertIn("-Full12h", txt)
        self.assertIn("-SkipLive", txt)


if __name__ == "__main__":
    unittest.main()
