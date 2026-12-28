# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline tests for the clean-room 3GPP TS 36.211 LTE PSS vector suite."""

from __future__ import annotations

import json
import math
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import lte_pss_vectors as pss  # noqa: E402


class LtePssVectorsTest(unittest.TestCase):
    def test_freq_sequence_unit_modulus_and_length(self) -> None:
        for nid2 in (0, 1, 2):
            seq = pss.pss_freq_sequence(nid2)
            self.assertEqual(len(seq), 62)
            for val in seq:
                self.assertAlmostEqual(abs(val), 1.0, places=12)

    def test_clean_detection_all_roots_and_offset(self) -> None:
        offset = 240
        for nid2 in (0, 1, 2):
            cap = pss.synthesize_capture(nid2, total_len=1024, offset=offset, snr_db=None, seed=nid2)
            res = pss.correlate_pss(cap)
            self.assertTrue(res["detected"])
            self.assertEqual(res["nid2"], nid2)
            self.assertEqual(res["peak_index"], offset + pss.NORMAL_CP_LEN)
            self.assertGreater(res["corr_mag"], 0.999)

    def test_root_orthogonality_cross_correlation_low(self) -> None:
        for nid2 in (0, 1, 2):
            ref = pss.pss_time_symbol(nid2, fft_len=pss.FFT_LEN, cp_len=0, unit_energy=True)
            for other in (0, 1, 2):
                other_ref = pss.pss_time_symbol(other, fft_len=pss.FFT_LEN, cp_len=0, unit_energy=True)
                zero_lag = abs(sum(a * b.conjugate() for a, b in zip(ref, other_ref)))
                if other == nid2:
                    self.assertAlmostEqual(zero_lag, 1.0, places=12)
                elif {nid2, other} == {0, 2}:
                    # gcd(34 - 25, 63) = 9 -> ZC-63 cross-corr is 1/sqrt(7) ~= 0.378
                    # (0.3844 once DC is punctured to 62 subcarriers).
                    self.assertAlmostEqual(zero_lag, 0.384399, places=4)
                else:
                    # gcd(|u1 - u2|, 63) = 1 -> ZC-63 cross-corr is 1/sqrt(63) ~= 0.126
                    # (0.1290 once DC is punctured).
                    self.assertLess(zero_lag, 0.15)
            cap = pss.synthesize_capture(nid2, total_len=512, offset=120, snr_db=None, seed=nid2)
            res = pss.correlate_pss(cap)
            for entry in res["per_root"]:
                if entry["nid2"] == nid2:
                    self.assertGreater(entry["corr_mag"], 0.999)
                else:
                    self.assertLess(entry["corr_mag"], 0.45)

    def test_awgn_0db_and_5db_snr_detection(self) -> None:
        offset = 180
        for snr_db in (0.0, 5.0):
            for nid2 in (0, 1, 2):
                cap = pss.synthesize_capture(
                    nid2, total_len=1024, offset=offset, snr_db=snr_db, seed=100 + nid2 + int(snr_db)
                )
                res = pss.correlate_pss(cap)
                self.assertTrue(res["detected"], f"missed nid2={nid2} at {snr_db} dB")
                self.assertEqual(res["nid2"], nid2)
                self.assertEqual(res["peak_index"], offset + pss.NORMAL_CP_LEN)

    def test_small_cfo_tolerance(self) -> None:
        offset = 200
        # +/- 2 kHz is well within the ~15 kHz subcarrier spacing (~13%).
        for cfo_hz in (-2000.0, 2000.0):
            cap = pss.synthesize_capture(
                2, total_len=1024, offset=offset, snr_db=5.0, cfo_hz=cfo_hz, seed=55
            )
            res = pss.correlate_pss(cap)
            self.assertTrue(res["detected"])
            self.assertEqual(res["nid2"], 2)
            self.assertEqual(res["peak_index"], offset + pss.NORMAL_CP_LEN)

    def test_pure_noise_negative_control(self) -> None:
        for seed in (1, 7, 42, 99, 1234):
            noise = pss.synthesize_capture(None, total_len=1024, seed=seed)
            res = pss.correlate_pss(noise)
            self.assertFalse(res["detected"], f"false positive on noise seed={seed}: {res}")

    def test_ifft_roundtrip_matches_freq_bins(self) -> None:
        bins = [0j] * pss.FFT_LEN
        seq = pss.pss_freq_sequence(0)
        for n in range(31):
            bins[pss.FFT_LEN - 31 + n] = seq[n]
        for n in range(31, 62):
            bins[n - 30] = seq[n]
        td = pss.ifft_radix2(bins)
        recovered = pss.iq.fft_radix2(td)
        max_err = max(abs(a - b) for a, b in zip(bins, recovered))
        self.assertTrue(math.isfinite(max_err))
        self.assertLess(max_err, 1e-11)

    def test_cli_selftest_json(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-B", str(ROOT / "analysis" / "lte_pss_vectors.py"), "--selftest"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["schema"], "fg-lte-pss-selftest-v1")
        self.assertTrue(payload["passed"])
        self.assertEqual(len(payload["cases"]), 6)


if __name__ == "__main__":
    unittest.main()
