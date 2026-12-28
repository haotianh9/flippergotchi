# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline tests for the sanitized SDR soak summary."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import flipper_sdr_uart_soak as soak  # noqa: E402


class SummarizeSoakTest(unittest.TestCase):
    def test_summarizes_pass_fail_frames_crc_and_errors(self) -> None:
        rows = [
            {
                "ok": True,
                "elapsed_s": 1.2,
                "spectrum_frames": 5,
                "snapshot": {"samples": 2048, "crc_ok": True, "capture_us": 139},
                "errors": [],
            },
            {
                "ok": False,
                "elapsed_s": 0.8,
                "spectrum_frames": 0,
                "snapshot": {"samples": 2048, "crc_ok": False, "capture_us": 140},
                "errors": ["TimeoutError: no reply"],
            },
        ]
        out = soak.summarize_soak(rows)
        self.assertEqual(out["cycles"], 2)
        self.assertEqual(out["passed"], 1)
        self.assertEqual(out["failed"], 1)
        self.assertEqual(out["spectrum_frames"], 5)
        self.assertEqual(out["snapshot_count"], 2)
        self.assertEqual(out["snapshot_crc_ok"], 1)
        self.assertEqual(out["error_count"], 1)
        self.assertEqual(out["errors"], ["TimeoutError: no reply"])
        self.assertEqual(out["elapsed_s_total"], 2.0)
        self.assertEqual(out["elapsed_s_mean"], 1.0)

    def test_empty_rows_are_safe(self) -> None:
        out = soak.summarize_soak([])
        self.assertEqual(out["cycles"], 0)
        self.assertEqual(out["elapsed_s_mean"], 0.0)
        self.assertEqual(out["errors"], [])


if __name__ == "__main__":
    unittest.main()
