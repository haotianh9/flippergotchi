# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline tests for clean-room TS 36.211 LTE SSS & TS 38.211 5G NR PSS/SSS."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import cell_nr_vectors as cn  # noqa: E402


class LteSssAndNrSyncVectorsTest(unittest.TestCase):
    def test_lte_m0_m1_bounds_and_uniqueness(self) -> None:
        pairs = set()
        for nid1 in range(168):
            m0, m1 = cn.lte_sss_m0_m1(nid1)
            self.assertTrue(0 <= m0 < 31 and 0 <= m1 < 31)
            self.assertNotEqual(m0, m1)
            pairs.add((m0, m1))
        self.assertEqual(len(pairs), 168)

    def test_lte_sss_full_504_pci_and_subframes(self) -> None:
        for nid1, nid2, sf in ((0, 0, 0), (0, 0, 5), (83, 1, 0), (167, 2, 5)):
            cap = cn.synthesize_lte_cell_capture(nid1, nid2, sf, snr_db=None, phase_rad=0.8, seed=nid1)
            res = cn.detect_lte_cell(cap)
            self.assertTrue(res["detected"])
            self.assertEqual(res["pci"], 3 * nid1 + nid2)
            self.assertEqual(res["subframe"], sf)
            self.assertGreater(res["sss_score"], 0.99)

    def test_lte_sss_awgn_and_noise_negative_control(self) -> None:
        cap = cn.synthesize_lte_cell_capture(117, 2, 5, snr_db=3.0, phase_rad=-0.5, seed=7)
        res = cn.detect_lte_cell(cap)
        self.assertTrue(res["detected"])
        self.assertEqual(res["pci"], 3 * 117 + 2)
        self.assertEqual(res["subframe"], 5)

        for seed in (1, 19, 99):
            neg = cn.detect_lte_cell(cn.synthesize_lte_cell_capture(None, seed=seed))
            self.assertFalse(neg["detected"])

    def test_nr_pss_sss_lengths_and_unit_bpsk(self) -> None:
        for nid2 in (0, 1, 2):
            p = cn.nr_pss_freq_sequence(nid2)
            self.assertEqual(len(p), 127)
            self.assertTrue(set(p).issubset({-1, 1}))
        for nid1, nid2 in ((0, 0), (112, 1), (335, 2)):
            s = cn.nr_sss_freq_sequence(nid1, nid2)
            self.assertEqual(len(s), 127)
            self.assertTrue(set(s).issubset({-1, 1}))

    def test_nr_ssb_full_1008_pci_clean_and_awgn(self) -> None:
        for nid1, nid2 in ((0, 0), (167, 1), (335, 2)):
            cap = cn.synthesize_nr_ssb_capture(nid1, nid2, snr_db=None, phase_rad=1.1, seed=nid1)
            res = cn.detect_nr_ssb(cap)
            self.assertTrue(res["detected"])
            self.assertEqual(res["pci"], 3 * nid1 + nid2)
            self.assertGreater(res["sss_score"], 0.99)

        noisy = cn.synthesize_nr_ssb_capture(247, 1, snr_db=3.0, phase_rad=-0.7, seed=42)
        res_noisy = cn.detect_nr_ssb(noisy)
        self.assertTrue(res_noisy["detected"])
        self.assertEqual(res_noisy["pci"], 3 * 247 + 1)

    def test_nr_noise_negative_control(self) -> None:
        for seed in (3, 77, 199):
            neg = cn.detect_nr_ssb(cn.synthesize_nr_ssb_capture(None, seed=seed))
            self.assertFalse(neg["detected"])

    def test_cli_selftest_json(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-B", str(ROOT / "analysis" / "cell_nr_vectors.py"), "--selftest"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["schema"], "fg-cell-nr-vectors-selftest-v1")
        self.assertTrue(payload["passed"])
        self.assertEqual(len(payload["cases"]), 10)


if __name__ == "__main__":
    unittest.main()
