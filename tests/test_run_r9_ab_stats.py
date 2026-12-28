# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for tools/run_r9_ab_stats.py (no serial hardware)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import run_r9_ab_stats as ab  # noqa: E402


def _synthetic_ab_lines() -> list[str]:
    lines: list[str] = []
    for i in range(5):
        lines.append(
            f"  < USCHED ok=1 policy=rr profile=6service budget_ms=15000 elapsed_ms=15010 steps=42 dwell_ms=14000 overhead_ms=1010 duty_pct_x10={930 + i} ov_pct_x10={65 - i} misses={6 + (i % 2)} utility_x100={32000 + i * 200} ramp_hits=0 heap_delta=0 guard_ok=1"
        )
        lines.append(
            f"  < USCHED ok=1 policy=edf profile=6service budget_ms=15000 elapsed_ms=15005 steps=45 dwell_ms=14100 overhead_ms=905 duty_pct_x10={940 + i} ov_pct_x10={55 - i} misses=1 utility_x100={46000 + i * 250} ramp_hits=0 heap_delta=0 guard_ok=1"
        )
        lines.append(
            f"  < USCHED ok=1 policy=ucb profile=6service budget_ms=15000 elapsed_ms=15008 steps=44 dwell_ms=14300 overhead_ms=708 duty_pct_x10={952 + i} ov_pct_x10={45 - i} misses=2 utility_x100={75000 + i * 300} ramp_hits=0 heap_delta=0 guard_ok=1"
        )
    return lines


class TestRunR9AbStats(unittest.TestCase):
    def test_dry_run_cli(self) -> None:
        self.assertEqual(ab.main(["--dry-run", "--blocks", "5"]), 0)

    def test_parse_analyze_and_exact_perm(self) -> None:
        recs = ab.parse_usched_records(_synthetic_ab_lines(), profile_filter="6service")
        self.assertEqual(len(recs), 15)
        stats = ab.analyze_ab_records(recs, profile="6service")
        self.assertTrue(stats["all_ok"])
        self.assertEqual(stats["counts"], {"rr": 5, "edf": 5, "ucb": 5})
        # EDF cuts misses sharply vs RR across all 5 matched blocks -> exact p = 2/32 = 0.0625.
        edf_vs_rr_misses = stats["pairwise_exact_perm"]["edf_vs_rr"]["misses"]
        self.assertLess(edf_vs_rr_misses["mean_diff"], -4.0)
        self.assertAlmostEqual(edf_vs_rr_misses["p_exact"], 0.0625, places=4)
        md = ab.render_markdown(stats)
        self.assertIn("R9 Multi-Block A/B Statistics", md)

    def test_offline_log_cli_writes_json_and_md(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            log_path = td_path / "usched.log"
            out_dir = td_path / "stats"
            log_path.write_text("\n".join(_synthetic_ab_lines()) + "\n", encoding="utf-8")
            rc = ab.main(["--log", str(log_path), "--out-dir", str(out_dir)])
            self.assertEqual(rc, 0)
            data = json.loads((out_dir / "r9_ab_stats.json").read_text(encoding="utf-8"))
            self.assertEqual(data["total_runs"], 15)
            self.assertTrue((out_dir / "r9_ab_stats.md").exists())


if __name__ == "__main__":
    unittest.main()
