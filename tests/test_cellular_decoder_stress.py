#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Unit tests for cellular decoder stress hardening and benchmark runner."""

from __future__ import annotations

import cmath
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _dir in (ROOT / "analysis", ROOT / "tools"):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))

import cellular_decoder_stress as stress  # noqa: E402
import run_cellular_stress_suite as suite  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402


class TestClopperPearsonAndBlindMath(unittest.TestCase):
    def test_clopper_pearson_exact_values_and_threshold(self) -> None:
        # Exact threshold for p_upper,95 < 1.0% at k=0 is N >= 299.
        u298 = stress.clopper_pearson_upper(0, 298, alpha=0.05)
        u299 = stress.clopper_pearson_upper(0, 299, alpha=0.05)
        u300 = stress.clopper_pearson_upper(0, 300, alpha=0.05)
        u900 = stress.clopper_pearson_upper(0, 900, alpha=0.05)

        self.assertGreater(u298, 0.01)
        self.assertLess(u299, 0.01)
        self.assertAlmostEqual(u300, 1.0 - (0.05 ** (1.0 / 300.0)), places=12)
        self.assertAlmostEqual(100.0 * u300, 0.9936, places=4)
        self.assertLess(u300, 0.01)
        self.assertAlmostEqual(100.0 * u900, 0.3323, places=4)

        # Non-zero k=1 out of N=300 must satisfy exact binomial CDF == alpha.
        u300_k1 = stress.clopper_pearson_upper(1, 300, alpha=0.05)
        cdf_val = ((1.0 - u300_k1) ** 300) + 300.0 * u300_k1 * ((1.0 - u300_k1) ** 299)
        self.assertAlmostEqual(cdf_val, 0.05, places=9)
        self.assertGreater(u300_k1, 0.015)
        self.assertLess(u300_k1, 0.016)

        self.assertEqual(stress.clopper_pearson_upper(10, 10, alpha=0.05), 1.0)
        with self.assertRaises(ValueError):
            stress.clopper_pearson_upper(0, 0)
        with self.assertRaises(ValueError):
            stress.clopper_pearson_upper(-1, 10)
        with self.assertRaises(ValueError):
            stress.clopper_pearson_upper(11, 10)

    def test_random_phase_containment_math_and_multiburst_curve(self) -> None:
        geom = stress.analytical_blind_hit_probabilities()
        # LTE 16,380 samples = 1,965 @ 1.92 MS/s; SSS+PSS span = 265, margin = 10 -> (1965-265-20+1)/9600
        exp_lte_pci = (1965 - 265 - 20 + 1) / 9600.0
        exp_lte_mib = (1965 - 814 - 20 + 1) / 19200.0
        self.assertAlmostEqual(geom["lte_pci_p_geom"], exp_lte_pci, places=6)
        self.assertAlmostEqual(geom["lte_mib_p_geom"], exp_lte_mib, places=6)
        self.assertGreater(geom["lte_pci_p_geom"], geom["lte_mib_p_geom"])
        self.assertGreater(geom["nr_pci_p_geom_1ssb_20ms"], geom["nr_mib_p_geom_1ssb_20ms"])

        # Circular wraparound boundary check: span [100, 300) inside burst starting at 19100 of len 1965.
        self.assertTrue(stress._circular_span_contained(19100, 1965, 19200, 100, 300, margin=10))
        # Span starting at 100 with burst starting at 105 is truncated (not contained).
        self.assertFalse(stress._circular_span_contained(105, 1965, 19200, 100, 300, margin=0))
        # Margin violation rejects burst starting right at 95 when margin=10.
        self.assertFalse(stress._circular_span_contained(95, 1965, 19200, 100, 300, margin=10))

        # Analytical multi-burst curve 1 - (1 - p)^K increases monotonically with K.
        p = geom["lte_mib_p_geom"]
        probs = [stress.multiburst_detection_prob(p, k) for k in stress.MULTIBURST_K_GRID]
        self.assertEqual(probs, sorted(probs))
        self.assertAlmostEqual(probs[0], p, places=12)
        self.assertGreater(probs[-1], 0.94)  # K=50 bursts >= 94% LTE MIB hit probability

        # Resampled empirical curve tracks analytical plug-in on synthetic boolean hits.
        hits = [i < 20 for i in range(100)]  # exact p_hat = 0.20
        curve = stress.empirical_multiburst_curve(hits, k_values=(1, 5, 10), num_draws=1000, seed=7)
        self.assertAlmostEqual(curve[5]["analytical_from_empirical_p"], 1.0 - (0.8 ** 5), places=6)
        self.assertAlmostEqual(curve[5]["empirical_resampled"], 1.0 - (0.8 ** 5), delta=0.05)

    def test_full_lte_and_nr_frame_contained_vs_outside_slices(self) -> None:
        lte_fr = stress.build_full_lte_frame_16msps(
            150, dl_bw_mhz=10.0, sfn=531, num_tx_ports=2, fill_background=True, seed=101
        )
        self.assertEqual(lte_fr["frame_samples_16m"], 160_000)
        # Start near frame beginning so sf0 SSS+PSS+PBCH [695..1509] is fully inside [0..1965].
        s_in = stress.slice_random_phase_burst(
            lte_fr, rat="lte", start_sample_16m=1_500, snr_db=12.0, cfo_hz=32_000.0, seed=102
        )
        self.assertTrue(s_in["pci_contained"])
        self.assertTrue(s_in["mib_contained"])
        r_in = stress.detect_lte_stress_hardened(s_in["samples"], max_cfo_hz=60_000.0)
        self.assertTrue(r_in["detected"])
        self.assertEqual(r_in["pci"], 150)
        self.assertTrue(r_in["mib_decoded"])
        self.assertEqual(r_in["num_tx_ports"], 2)
        self.assertEqual(r_in["mib"]["sfn"], 531)

        # Slice mid-frame (subframe 2..3, background OFDM only) must NOT trigger false PCI.
        s_out = stress.slice_random_phase_burst(
            lte_fr, rat="lte", start_sample_16m=42_000, snr_db=12.0, cfo_hz=32_000.0, seed=103
        )
        self.assertFalse(s_out["pci_contained"])
        self.assertFalse(s_out["mib_contained"])
        r_out = stress.detect_lte_stress_hardened(s_out["samples"], max_cfo_hz=60_000.0)
        self.assertFalse(r_out["detected"])
        self.assertFalse(r_out["mib_decoded"])

        # 20 ms 5G NR SSB frame contained vs outside slice.
        nr_fr = stress.build_full_nr_frame_16msps(
            123, sfn=266, scs_common_khz=15, i_bar_ssb=0, fill_background=True, seed=104
        )
        self.assertEqual(nr_fr["frame_samples_16m"], 320_000)
        nr_in = stress.slice_random_phase_burst(
            nr_fr, rat="nr", start_sample_16m=800, snr_db=12.0, cfo_hz=25_000.0, seed=105
        )
        self.assertTrue(nr_in["pci_contained"])
        self.assertTrue(nr_in["mib_contained"])
        rn_in = stress.detect_nr_stress_hardened(nr_in["samples"], max_cfo_hz=60_000.0)
        self.assertTrue(rn_in["detected"])
        self.assertEqual(rn_in["pci"], 123)
        self.assertTrue(rn_in["mib_decoded"])
        self.assertEqual(rn_in["mib"]["sfn"], 266)

        nr_out = stress.slice_random_phase_burst(
            nr_fr, rat="nr", start_sample_16m=160_000, snr_db=12.0, cfo_hz=25_000.0, seed=106
        )
        self.assertFalse(nr_out["pci_contained"])
        rn_out = stress.detect_nr_stress_hardened(nr_out["samples"], max_cfo_hz=60_000.0)
        self.assertFalse(rn_out["detected"])
        self.assertFalse(rn_out["mib_decoded"])


class TestMultiAntennaSfbcPbch(unittest.TestCase):
    def test_sfbc_alamouti_algebraic_roundtrip_flat_and_freq_selective(self) -> None:
        inv_s2 = 1.0 / math.sqrt(2.0)
        syms = [
            complex(inv_s2, inv_s2),
            complex(-inv_s2, inv_s2),
            complex(-inv_s2, -inv_s2),
            complex(inv_s2, -inv_s2),
        ]
        p0, p1 = stress.sfbc_alamouti_encode_2tx(syms)
        # Flat distinct complex channels H0, H1.
        h0 = [complex(0.8, -0.5)] * 4
        h1 = [complex(-0.4, 0.9)] * 4
        rx = [h0[i] * p0[i] + h1[i] * p1[i] for i in range(4)]
        rec, gain = stress.sfbc_alamouti_combine_mrc(rx, h0, h1, exact_2x2=False)
        self.assertGreater(gain, 1.5)
        for orig, est in zip(syms, rec):
            self.assertAlmostEqual(est.real, orig.real, places=10)
            self.assertAlmostEqual(est.imag, orig.imag, places=10)

        # Frequency-selective distinct channels across paired REs -> exact_2x2 cancels ICI completely.
        h0_sel = [complex(0.9, -0.2), complex(0.5, 0.6), complex(-0.7, 0.4), complex(-0.3, 0.8)]
        h1_sel = [complex(-0.3, 0.8), complex(0.6, 0.4), complex(0.5, -0.6), complex(0.8, 0.1)]
        rx_sel = [h0_sel[i] * p0[i] + h1_sel[i] * p1[i] for i in range(4)]
        rec_sel, _ = stress.sfbc_alamouti_combine_mrc(rx_sel, h0_sel, h1_sel, exact_2x2=True)
        for orig, est in zip(syms, rec_sel):
            # MRC-weighted: check exact QPSK quadrant/sign agreement.
            self.assertEqual(est.real > 0, orig.real > 0)
            self.assertEqual(est.imag > 0, orig.imag > 0)

    def test_1tx_2tx_sfbc_and_4tx_fstd_blind_crc_mask_decoding(self) -> None:
        for ports, pci, sfn, bw, seed in (
            (1, 51, 102, 5.0, 201),
            (2, 217, 419, 10.0, 202),
            (4, 444, 887, 20.0, 203),
        ):
            b = stress.synthesize_lte_multiport_burst_16msps(
                pci,
                num_tx_ports=ports,
                channel_profile="epa",
                snr_db=12.0,
                cfo_hz=-34_000.0,
                dl_bw_mhz=bw,
                sfn=sfn,
                quantize_iq8=True,
                seed=seed,
            )
            res = stress.detect_lte_stress_hardened(b["samples"], max_cfo_hz=60_000.0)
            self.assertTrue(res["detected"])
            self.assertEqual(res["pci"], pci)
            self.assertTrue(res["mib_decoded"])
            self.assertEqual(res["num_tx_ports"], ports)
            self.assertEqual(res["mib"]["sfn"], sfn)
            self.assertEqual(res["mib"]["dl_bw_mhz"], bw)

            # Confirm legacy 1-TX decoder fails on 4-TX SFBC-FSTD (Port 0 silent on half of REs).
            if ports == 4:
                leg = sdr.detect_lte_wide_cfo(b["samples"], max_cfo_hz=60_000.0)
                self.assertFalse(leg["mib_decoded"])

        # Deterministic 2-TX SFBC Alamouti test where Port 1 is ~13.5 dB stronger than Port 0:
        # legacy 1-TX equalizer sees ~-13.5 dB PBCH SINR (below rate-1/12 TBCC threshold for
        # both NumPy and stdlib CFO grids) and fails, whereas 2-TX SFBC MRC decodes cleanly.
        base = stress.synthesize_lte_multiport_ofdm_192(
            217, num_tx_ports=2, subframe=0, dl_bw_mhz=10.0, sfn=419,
            total_len=stress.LTE_BURST_SAMPLES_192 + 8, sss_offset=300, seed=210,
        )
        p0_16 = sdr.fir_resample_rational(base["port_samples_192"][0], 25, 3)[: stress.BURST_SAMPLES_16M]
        p1_16 = sdr.fir_resample_rational(base["port_samples_192"][1], 25, 3)[: stress.BURST_SAMPLES_16M]
        h0, h1 = complex(0.25, -0.10), complex(-0.95, 0.85)  # |H1| > 4.7 * |H0| (~13.5 dB)
        rx_2tx = [h0 * a + h1 * b for a, b in zip(p0_16, p1_16)]
        imp_2tx = stress.inject_rf_impairments_iq8(
            rx_2tx, sig_power_ref=base["sig_power"], snr_db=12.0, cfo_hz=28_000.0, seed=211
        )
        leg_2tx = sdr.detect_lte_wide_cfo(imp_2tx["samples"], max_cfo_hz=60_000.0)
        hard_2tx = stress.detect_lte_stress_hardened(imp_2tx["samples"], max_cfo_hz=60_000.0)
        self.assertTrue(leg_2tx["detected"])
        self.assertFalse(leg_2tx["mib_decoded"])
        self.assertTrue(hard_2tx["detected"])
        self.assertEqual(hard_2tx["pci"], 217)
        self.assertTrue(hard_2tx["mib_decoded"])
        self.assertEqual(hard_2tx["num_tx_ports"], 2)
        self.assertEqual(hard_2tx["mib"]["sfn"], 419)
        self.assertIn("2tx_sfbc", str(hard_2tx["pbch_equalizer"]))


class TestRfImpairmentsAndSpurNotching(unittest.TestCase):
    def test_epa_eva_delay_spread_and_convolution_parity(self) -> None:
        # 3GPP TS 36.101 Annex B.2.1 theoretical RMS delay spreads (~43-45 ns EPA, ~357 ns EVA).
        tau_epa = stress.multipath_rms_delay_spread_ns("epa")
        tau_eva = stress.multipath_rms_delay_spread_ns("eva")
        self.assertGreater(tau_epa, 40.0)
        self.assertLess(tau_epa, 50.0)
        self.assertGreater(tau_eva, 340.0)
        self.assertLess(tau_eva, 375.0)

        ir = stress.generate_multipath_ir("eva", stress.S3_RATE_HZ, seed=301)
        sig = [cmath.exp(2j * math.pi * (0.07 * k)) for k in range(512)]
        out_std = stress.apply_multipath_channel(sig, ir, group_delay_comp=4, use_numpy=False)
        if stress.HAS_NUMPY:
            out_np = stress.apply_multipath_channel(sig, ir, group_delay_comp=4, use_numpy=True)
            self.assertEqual(len(out_std), len(out_np))
            self.assertLess(max(abs(a - b) for a, b in zip(out_std, out_np)), 1e-11)

    def test_spur_notcher_clean_safety_and_inband_spur_recovery(self) -> None:
        # 1. Clean LTE burst without spurs must trigger ZERO notches.
        clean_b = stress.synthesize_lte_multiport_burst_16msps(
            149, num_tx_ports=1, channel_profile="awgn", snr_db=10.0, cfo_hz=20_000.0, seed=310
        )
        notch_clean = stress.detect_and_notch_spurs(clean_b["samples"])
        self.assertEqual(notch_clean["notches_applied"], 0)

        # 2. Heavy 45 LSB DC + +24 dB in-band spur + EVA multipath: notching suppresses spur >25 dB and restores MIB.
        impaired = stress.synthesize_lte_multiport_burst_16msps(
            149,
            num_tx_ports=2,
            channel_profile="eva",
            snr_db=12.0,
            cfo_hz=35_000.0,
            sfn=348,
            dc_offset_lsb=complex(42.0, -28.0),
            spurs=((245_000.0, 24.0), (2_000_000.0, 22.0)),
            seed=311,
        )
        res_no_mit = stress.detect_lte_stress_hardened(
            impaired["samples"], remove_dc=False, notch_spurs=False, max_cfo_hz=60_000.0
        )
        self.assertFalse(res_no_mit["mib_decoded"])

        res_hard = stress.detect_lte_stress_hardened(
            impaired["samples"], remove_dc=True, notch_spurs=True, max_cfo_hz=60_000.0
        )
        self.assertGreaterEqual(res_hard["notches_applied"], 2)
        self.assertGreater(res_hard["max_spur_suppression_db"], 25.0)
        self.assertTrue(res_hard["detected"])
        self.assertEqual(res_hard["pci"], 149)
        self.assertTrue(res_hard["mib_decoded"])
        self.assertEqual(res_hard["num_tx_ports"], 2)
        self.assertEqual(res_hard["mib"]["sfn"], 348)

        # 3. Verify stdlib-only notcher also suppresses a strong tone by >25 dB.
        tone_sig = stress.inject_rf_impairments_iq8(
            [0j] * 2048,
            snr_db=0.0,
            dc_offset_lsb=complex(-35.0, 30.0),
            spurs=((310_000.0, 22.0),),
            seed=312,
            use_numpy=False,
        )["samples"]
        n_std = stress.detect_and_notch_spurs(tone_sig, welch_fft_size=256, use_numpy=False)
        self.assertGreaterEqual(n_std["notches_applied"], 1)
        self.assertGreater(n_std["max_spur_suppression_db"], 20.0)


class TestMultiburstConsensusAndControls(unittest.TestCase):
    def test_multiburst_consensus_ppm_and_outlier_rejection(self) -> None:
        fc_mhz = 2140.0
        true_ppm = 18.5
        true_cfo = true_ppm * fc_mhz  # 39,590.0 Hz
        obs = [
            {"detected": True, "pci": 217, "cfo_hz": true_cfo - 15.0, "mib_decoded": True, "num_tx_ports": 2,
             "mib": {"dl_bw_mhz": 10.0, "phich_duration": 0, "phich_resource": 1, "sfn": 100}},
            {"detected": True, "pci": 217, "cfo_hz": true_cfo + 10.0, "mib_decoded": True, "num_tx_ports": 2,
             "mib": {"dl_bw_mhz": 10.0, "phich_duration": 0, "phich_resource": 1, "sfn": 102}},
            {"detected": True, "pci": 217, "cfo_hz": true_cfo + 5.0, "mib_decoded": True, "num_tx_ports": 2,
             "mib": {"dl_bw_mhz": 10.0, "phich_duration": 0, "phich_resource": 1, "sfn": 104}},
            {"detected": True, "pci": 217, "cfo_hz": true_cfo + 15_000.0, "mib_decoded": False, "num_tx_ports": None, "mib": None},
            {"detected": True, "pci": 217, "cfo_hz": true_cfo - 15_000.0, "mib_decoded": False, "num_tx_ports": None, "mib": None},
            {"detected": True, "pci": 217, "cfo_hz": true_cfo + 2.0, "mib_decoded": True, "num_tx_ports": 2,
             "mib": {"dl_bw_mhz": 10.0, "phich_duration": 0, "phich_resource": 1, "sfn": 106}},
            {"detected": True, "pci": 99, "cfo_hz": -12_000.0, "mib_decoded": False, "num_tx_ports": None, "mib": None},
            {"detected": False, "pci": None, "cfo_hz": 0.0, "mib_decoded": False, "mib": None},
        ]
        comb = stress.combine_multiburst_observations(obs, carrier_freq_mhz=fc_mhz, rat="lte")
        self.assertTrue(comb["consensus_locked"])
        self.assertEqual(comb["consensus_pci"], 217)
        self.assertEqual(comb["pci_votes"], 6)
        self.assertAlmostEqual(comb["cfo_trimmed_median_hz"], true_cfo, delta=15.0)
        self.assertAlmostEqual(comb["xtal_ppm"], true_ppm, delta=0.01)
        self.assertTrue(comb["consensus_mib_valid"])
        self.assertEqual(comb["consensus_mib"]["dl_bw_mhz"], 10.0)
        self.assertEqual(comb["consensus_mib"]["num_tx_ports"], 2)
        self.assertEqual(comb["observed_sfns"], [100, 102, 104, 106])

        # Fail-closed when zero bursts detect.
        empty_comb = stress.combine_multiburst_observations(
            [{"detected": False, "pci": None}], carrier_freq_mhz=fc_mhz
        )
        self.assertFalse(empty_comb["consensus_locked"])
        self.assertIsNone(empty_comb["consensus_pci"])
        self.assertIsNone(empty_comb["xtal_ppm"])
        self.assertIsNone(empty_comb["apparent_cfo_hz"])
        self.assertIsNone(empty_comb["apparent_ppm"])
        self.assertIsNone(empty_comb["residual_xtal_cfo_hz"])
        self.assertIsNone(empty_comb["xtal_ppm_estimate"])
        self.assertFalse(empty_comb["xtal_ppm_estimate_valid"])
        self.assertIn("XTAL", empty_comb["cfo_attribution_note"])

    def test_physical_cfo_decomposition_terrestrial_vs_leo_and_carrier_uncertainty(self) -> None:
        fc_mhz = 2140.0
        true_xtal_ppm = 18.5
        xtal_cfo_hz = true_xtal_ppm * fc_mhz  # 39,590.0 Hz
        leo_doppler_hz = 32_000.0
        apparent_leo_hz = xtal_cfo_hz + leo_doppler_hz  # 71,590.0 Hz

        terr_obs = [
            {"detected": True, "pci": 150, "cfo_hz": xtal_cfo_hz + delta, "mib_decoded": False, "mib": None}
            for delta in (-12.0, -4.0, 0.0, 5.0, 10.0)
        ]
        leo_obs = [
            {"detected": True, "pci": 150, "cfo_hz": apparent_leo_hz + delta, "mib_decoded": False, "mib": None}
            for delta in (-12.0, -4.0, 0.0, 5.0, 10.0)
        ]

        # 1. Static terrestrial target with exact EARFCN center (3GPP BS ±0.05 ppm = 107 Hz): valid XTAL attribution.
        terr = stress.combine_multiburst_observations(
            terr_obs,
            carrier_freq_mhz=fc_mhz,
            carrier_center_uncertainty_hz=107.0,
            target_motion="static_terrestrial",
        )
        self.assertTrue(terr["consensus_locked"])
        self.assertEqual(terr["target_motion"], "static_terrestrial")
        self.assertAlmostEqual(terr["apparent_cfo_hz"], xtal_cfo_hz, delta=5.0)
        self.assertAlmostEqual(terr["apparent_ppm"], true_xtal_ppm, delta=0.01)
        self.assertAlmostEqual(terr["residual_xtal_cfo_hz"], xtal_cfo_hz, delta=5.0)
        self.assertAlmostEqual(terr["xtal_ppm_estimate"], true_xtal_ppm, delta=0.01)
        self.assertAlmostEqual(terr["xtal_ppm"], terr["xtal_ppm_estimate"], places=5)
        self.assertGreater(terr["xtal_ppm_uncertainty"], 0.049)
        self.assertLess(terr["xtal_ppm_uncertainty"], 0.06)
        self.assertTrue(terr["xtal_ppm_estimate_valid"])
        self.assertIn("receiver XTAL", terr["cfo_attribution_note"])
        self.assertIn("Doppler", terr["cfo_attribution_note"])

        # 2. Moving / LEO target with uncompensated Doppler (default known_doppler_hz=0.0): MUST be invalid.
        leo_uncomp = stress.combine_multiburst_observations(
            leo_obs,
            carrier_freq_mhz=fc_mhz,
            target_motion="moving_or_leo",
        )
        self.assertTrue(leo_uncomp["consensus_locked"])
        self.assertEqual(leo_uncomp["target_motion"], "moving_or_leo")
        self.assertAlmostEqual(leo_uncomp["apparent_cfo_hz"], apparent_leo_hz, delta=5.0)
        self.assertAlmostEqual(leo_uncomp["apparent_ppm"], apparent_leo_hz / fc_mhz, delta=0.01)
        self.assertAlmostEqual(leo_uncomp["residual_xtal_cfo_hz"], apparent_leo_hz, delta=5.0)
        self.assertFalse(leo_uncomp["xtal_ppm_estimate_valid"])
        self.assertIn("uncompensated Doppler", leo_uncomp["cfo_attribution_note"])

        # 3. Moving / LEO target WITH known ephemeris Doppler subtraction: recovers exact 18.5 ppm XTAL!
        leo_comp = stress.combine_multiburst_observations(
            leo_obs,
            carrier_freq_mhz=fc_mhz,
            known_doppler_hz=leo_doppler_hz,
            target_motion="moving_or_leo",
        )
        self.assertAlmostEqual(leo_comp["apparent_cfo_hz"], apparent_leo_hz, delta=5.0)
        self.assertAlmostEqual(leo_comp["apparent_ppm"], apparent_leo_hz / fc_mhz, delta=0.01)
        self.assertEqual(leo_comp["known_doppler_hz"], leo_doppler_hz)
        self.assertAlmostEqual(leo_comp["residual_xtal_cfo_hz"], xtal_cfo_hz, delta=5.0)
        self.assertAlmostEqual(leo_comp["xtal_ppm_estimate"], true_xtal_ppm, delta=0.01)
        self.assertTrue(leo_comp["xtal_ppm_estimate_valid"])
        self.assertIn("Subtracting known_doppler_hz", leo_comp["cfo_attribution_note"])

        # 4. Dominating carrier center uncertainty (e.g. ±50 kHz unverified channel center): MUST be invalid.
        terr_unc = stress.combine_multiburst_observations(
            terr_obs,
            carrier_freq_mhz=fc_mhz,
            carrier_center_uncertainty_hz=50_000.0,
            target_motion="static_terrestrial",
        )
        self.assertFalse(terr_unc["xtal_ppm_estimate_valid"])
        self.assertGreater(terr_unc["xtal_ppm_uncertainty"], 23.0)
        self.assertIn("carrier_center_uncertainty_hz", terr_unc["cfo_attribution_note"])

        # 5. Invalid target_motion or negative uncertainty raises ValueError.
        with self.assertRaises(ValueError):
            stress.combine_multiburst_observations(terr_obs, carrier_freq_mhz=fc_mhz, target_motion="hypersonic")
        with self.assertRaises(ValueError):
            stress.combine_multiburst_observations(
                terr_obs, carrier_freq_mhz=fc_mhz, carrier_center_uncertainty_hz=-1.0
            )

    def test_negative_control_classes_and_selftest(self) -> None:
        for cls_name, seed in (("awgn", 401), ("cw_harmonic_spur", 402), ("dc_plus_spur", 403)):
            b = stress.synthesize_negative_control_burst(cls_name, seed=seed)
            rl = stress.detect_lte_stress_hardened(b["samples"])
            rn = stress.detect_nr_stress_hardened(b["samples"])
            self.assertFalse(rl["pss_detected"], msg=f"LTE PSS FA on {cls_name}")
            self.assertFalse(rl["mib_decoded"], msg=f"LTE MIB FP on {cls_name}")
            self.assertFalse(rn["pss_detected"], msg=f"NR PSS FA on {cls_name}")
            self.assertFalse(rn["mib_decoded"], msg=f"NR MIB FP on {cls_name}")

        rep = stress.run_selftest()
        self.assertTrue(rep["passed"])

    def test_cli_smoke_execution_writes_json_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_stress_cli_") as tmp:
            json_path = Path(tmp) / "stress_smoke.json"
            md_path = Path(tmp) / "stress_smoke.md"
            rc = suite.main([
                "--quick",
                "--seed",
                "1234",
                "--json-out",
                str(json_path),
                "--md-out",
                str(md_path),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(json_path.is_file())
            self.assertTrue(md_path.is_file())

            data = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(data["schema"], "fg-cellular-stress-suite-v1")
            self.assertIn("blind_phase", data)
            self.assertIn("multiport_pbch", data)
            self.assertIn("rf_impairments", data)
            self.assertIn("multiburst_combining", data)
            self.assertIn("negative_controls", data)

            md_text = md_path.read_text(encoding="utf-8")
            self.assertIn("Offline synthetic benchmark", md_text)
            self.assertIn("Clopper-Pearson", md_text)
            self.assertIn("SFBC Alamouti", md_text)
            self.assertIn("Random Sampling Phase", md_text)


if __name__ == "__main__":
    unittest.main()
