# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for tools/test_ota_cell_loopback.py (no serial hardware)."""

from __future__ import annotations

import cmath
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
ANALYSIS = ROOT / "analysis"
for _p in (str(TOOLS), str(ANALYSIS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import cell_nr_vectors as cnv  # noqa: E402
import test_ota_cell_loopback as ota  # noqa: E402


def _upsample_to_16m(samples: list[complex], src_hz: float, cfo_hz: float) -> list[complex]:
    up = ota.resample_linear(samples, src_hz, ota.S2_RATE_HZ)
    w = 2.0 * math.pi * cfo_hz / ota.S2_RATE_HZ
    return [s * cmath.exp(1j * (w * i)) for i, s in enumerate(up)]


class TestOtaCellLoopback(unittest.TestCase):
    def test_dry_run_cli(self) -> None:
        self.assertEqual(ota.main(["--dry-run"]), 0)

    def test_lte_16m_cfo_and_noise_recovery(self) -> None:
        # PCI=149 => nid1=49, nid2=2, subframe=0
        sig_1p92m = cnv.synthesize_lte_cell_capture(
            49, 2, subframe=0, total_len=700, sss_offset=120, snr_db=20.0, seed=7
        )
        iq_16m = _upsample_to_16m(sig_1p92m, ota.LTE_TARGET_HZ, cfo_hz=12_500.0)
        res = ota.decode_lte_with_cfo_sweep(
            iq_16m,
            expect_pci=149,
            cfo_min_hz=-20_000.0,
            cfo_max_hz=20_000.0,
            cfo_step_hz=2_500.0,
            papr_threshold_db=10.0,
            min_corr=0.25,
        )
        self.assertTrue(res["detected"], res)
        self.assertEqual(res["pci"], 149)
        self.assertEqual(res["subframe"], 0)

    def test_nr_16m_cfo_and_noise_recovery(self) -> None:
        # PCI=507 => nid1=169, nid2=0
        sig_3p84m = cnv.synthesize_nr_ssb_capture(
            169, 0, total_len=1100, pss_offset=120, snr_db=20.0, seed=11
        )
        iq_16m = _upsample_to_16m(sig_3p84m, ota.NR_TARGET_HZ, cfo_hz=-7_500.0)
        res = ota.decode_nr_with_cfo_sweep(
            iq_16m,
            expect_pci=507,
            cfo_min_hz=-20_000.0,
            cfo_max_hz=20_000.0,
            cfo_step_hz=2_500.0,
            papr_threshold_db=10.0,
            min_corr=0.25,
        )
        self.assertTrue(res["detected"], res)
        self.assertEqual(res["pci"], 507)


if __name__ == "__main__":
    unittest.main()
