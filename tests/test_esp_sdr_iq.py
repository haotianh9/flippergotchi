# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline tests for the dependency-free ESP-SDR IQ-burst spectrum analysis."""
from __future__ import annotations

import cmath
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import esp_sdr_iq as iq  # noqa: E402


class EspSdrIqTest(unittest.TestCase):
    def test_band_bins_80msps(self) -> None:
        passband, stopband = iq.band_bins(4096, 80e6)
        self.assertIn(0, passband)
        self.assertIn(4095, passband)
        self.assertTrue(all(abs(i * 80e6 / 4096) <= 10e6 for i in passband[:100]))
        self.assertGreater(len(stopband), 0)
        self.assertLess(len(passband), 4096)

    def test_fft_matches_dft(self) -> None:
        n = 16
        samples = [complex((k * 7) % 11 - 5, (k * 3) % 13 - 6) for k in range(n)]
        got = iq.fft_radix2(samples)
        for k in range(n):
            ref = sum(samples[t] * cmath.exp(-2j * math.pi * k * t / n) for t in range(n))
            self.assertAlmostEqual(got[k].real, ref.real, places=9)
            self.assertAlmostEqual(got[k].imag, ref.imag, places=9)

    def test_rejects_bad_lengths(self) -> None:
        with self.assertRaises(ValueError):
            iq.fft_radix2([1 + 0j] * 12)
        with self.assertRaises(ValueError):
            iq.iq_burst_spectrum([], 80e6)
        with self.assertRaises(ValueError):
            iq.iq_burst_spectrum([[(1, 0)] * 64, [(1, 0)] * 32], 80e6)

    def test_broadband_passband_signal_raises_contrast(self) -> None:
        # Build a broadband passband signal (all passband bins at 80 MS/s, 1024
        # samples) via inverse FFT — like a real Wi-Fi channel filling the passband.
        n = 1024
        passband, _ = iq.band_bins(n, 80e6)
        spectrum = [0j] * n
        for k in passband:
            if k == 0:
                continue
            spectrum[k] = complex(math.sin(k), math.cos(k * 1.7)) * 1000.0
        conj = [z.conjugate() for z in spectrum]
        time_domain = [z.conjugate() / n for z in iq.fft_radix2(conj)]
        signal = [(int(round(z.real)), int(round(z.imag))) for z in time_domain]
        stats = iq.iq_burst_spectrum([signal], 80e6)
        self.assertGreater(stats["snr_contrast_db"], 20.0)
        self.assertEqual(stats["bursts"], 1)
        self.assertEqual(stats["fft_bins"], n)
        quiet = iq.iq_burst_spectrum([[(0, 0)] * n], 80e6)
        self.assertLess(abs(quiet["snr_contrast_db"]), 1.0)


if __name__ == "__main__":
    unittest.main()
