# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline tests for the import-safe ESP-SDR relative noise/SNR analysis."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import esp_sdr_noise as noise  # noqa: E402


def synthetic_capture(pass_code: int, stop_code: int, frames: int = 3) -> dict:
    n = 256
    passband, stopband = noise.band_bins(n, 80_000_000)
    bins = [0] * n
    for i in passband:
        bins[i] = pass_code
    for i in stopband:
        bins[i] = stop_code
    return {
        "start": {"fft_bins": n, "sample_rate_hz": 80_000_000},
        "frames": [{"gain_index": 40, "power_codes": list(bins)} for _ in range(frames)],
        "end": {"frames": frames, "drops": 0, "abandoned": 0},
    }


class EspSdrNoiseTest(unittest.TestCase):
    def test_band_bins_match_baseline_definitions(self) -> None:
        passband, stopband = noise.band_bins(256, 80_000_000)
        self.assertEqual(len(passband), 65)
        self.assertEqual(len(stopband), 98)
        self.assertIn(0, passband)
        self.assertIn(255, passband)
        self.assertIn(64, stopband)
        self.assertIn(192, stopband)

    def test_noise_snr_stats_exact_on_synthetic(self) -> None:
        stats = noise.noise_snr_stats(synthetic_capture(50, 10))
        self.assertEqual(stats["noise_floor_code"], 10.0)
        self.assertEqual(stats["noise_floor_mad"], 0.0)
        self.assertEqual(stats["noise_bin_std_code"], 0.0)
        self.assertEqual(stats["passband_mean_code"], 50.0)
        self.assertEqual(stats["snr_contrast_codes"], 40.0)
        self.assertEqual(stats["snr_ratio"], 5.0)
        self.assertEqual(stats["frames"], 3)
        self.assertEqual(stats["drops"], 0)
        self.assertEqual(stats["gain_index_median"], 40)

    def test_empty_capture_raises(self) -> None:
        with self.assertRaises(ValueError):
            noise.noise_snr_stats(
                {"start": {"fft_bins": 256, "sample_rate_hz": 80_000_000},
                 "frames": [], "end": {"frames": 0}}
            )


if __name__ == "__main__":
    unittest.main()
