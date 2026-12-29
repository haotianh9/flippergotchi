#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Unit tests for Stage 3 host SDR signal analysis, Stage 4 FIR+CFO decoders, and B1-B4 runner."""

from __future__ import annotations

import cmath
import json
import math
import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _dir in (ROOT / "analysis", ROOT / "tools"):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))

import cell_nr_vectors as cell_nr  # noqa: E402
import esp_sdr_iq as iq  # noqa: E402
import espsdr_probe as probe  # noqa: E402
import lte_mib_vectors as lte_mib  # noqa: E402
import lte_pss_vectors as lte_pss  # noqa: E402
import nr_mib_vectors as nr_mib  # noqa: E402
import run_space_obs_benchmark as bench  # noqa: E402
import s3_iq_capture  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402


class TestStage3Primitives(unittest.TestCase):
    def test_iq8_pack_unpack_q_negation_and_cap16_parity(self) -> None:
        fs = sdr.DEFAULT_S3_RATE_HZ
        tone_hz = 1_000_000.0
        tone = [100.0 * cmath.exp(2j * math.pi * (tone_hz / fs) * k) for k in range(512)]
        wire = sdr.iq8_pack(tone, negate_q=True)
        self.assertEqual(len(wire), 1024)

        cap16_pairs = probe.decode_cap16(wire)
        unpacked = sdr.iq8_unpack(wire, negate_q=True)
        self.assertEqual(len(cap16_pairs), len(unpacked))
        for z, (iv, qv) in zip(unpacked, cap16_pairs):
            self.assertEqual(int(z.real), iv)
            self.assertEqual(int(z.imag), qv)

        psd_ok = sdr.compute_raw_fft_psd(unpacked, fs)
        self.assertAlmostEqual(psd_ok["peak_freq_hz"], tone_hz, delta=1.0)

        # Without Q-sign negation, spectrum mirrors to -1 MHz.
        unpacked_wrong = sdr.iq8_unpack(wire, negate_q=False)
        psd_wrong = sdr.compute_raw_fft_psd(unpacked_wrong, fs)
        self.assertAlmostEqual(psd_wrong["peak_freq_hz"], -tone_hz, delta=1.0)

        # Verify clamping bounds [-128, 127].
        clamped = sdr.iq8_unpack(sdr.iq8_pack([complex(500.0, -500.0)], negate_q=True), negate_q=True)
        self.assertEqual(clamped[0], complex(127.0, -127.0))

    def test_spectrum_raw_psd_parity_against_esp_sdr_iq(self) -> None:
        fs = sdr.DEFAULT_S3_RATE_HZ
        n = 1024
        tone = [90.0 * cmath.exp(2j * math.pi * (1_000_000.0 / fs) * k) for k in range(n)]
        wire = sdr.iq8_pack(tone, negate_q=True)
        pairs = probe.decode_cap16(wire)
        samples = [complex(float(i), float(q)) for i, q in pairs]

        mi = sum(i for i, _ in pairs) / n
        mq = sum(q for _, q in pairs) / n
        ref_spec = iq.fft_radix2([(i - mi) + 1j * (q - mq) for i, q in pairs])
        ref_db = [10.0 * math.log10(abs(x) ** 2 + 1e-9) for x in ref_spec]

        raw_std = sdr.compute_raw_fft_psd(samples, fs, use_numpy=False)
        rect_std = sdr.compute_spectrum(
            samples, fs, fft_size=n, overlap=0.0, window="rect", normalize="raw_fft_power", use_numpy=False
        )
        raw_db = [10.0 * math.log10(v + 1e-9) for v in raw_std["psd_linear_unshifted"]]
        rect_db = [10.0 * math.log10(v + 1e-9) for v in rect_std["psd_linear_unshifted"]]
        self.assertLess(max(abs(a - b) for a, b in zip(ref_db, raw_db)), 1e-10)
        self.assertLess(max(abs(a - b) for a, b in zip(ref_db, rect_db)), 1e-10)

        if sdr.HAS_NUMPY:
            raw_np = sdr.compute_raw_fft_psd(samples, fs, use_numpy=True)
            np_db = [10.0 * math.log10(v + 1e-9) for v in raw_np["psd_linear_unshifted"]]
            self.assertLess(max(abs(a - b) for a, b in zip(ref_db, np_db)), 1e-10)

    def test_windows_welch_spectrum_and_waterfall(self) -> None:
        for wname in ("hann", "hamming", "blackman", "rect"):
            w = sdr.make_window(64, wname)
            self.assertEqual(len(w), 64)
            self.assertAlmostEqual(w[1], w[63], places=9)

        fs = 16_000_000.0
        # Frequency-hopping capture: +2 MHz first half, -3 MHz second half.
        seg1 = [50.0 * cmath.exp(2j * math.pi * (2_000_000.0 / fs) * k) for k in range(512)]
        seg2 = [50.0 * cmath.exp(2j * math.pi * (-3_000_000.0 / fs) * k) for k in range(512)]
        wf = sdr.compute_waterfall(seg1 + seg2, fs, fft_size=256, hop_size=256)
        self.assertEqual(wf["frame_count"], 4)
        f0 = wf["freqs_hz"][max(range(256), key=lambda k: wf["power_db"][0][k])]
        f3 = wf["freqs_hz"][max(range(256), key=lambda k: wf["power_db"][3][k])]
        self.assertAlmostEqual(f0, 2_000_000.0, delta=65_000.0)
        self.assertAlmostEqual(f3, -3_000_000.0, delta=65_000.0)

        bwf = sdr.compute_burst_waterfall([seg1, seg2], fs, timestamps_s=[0.0, 0.5], fft_size=256)
        self.assertEqual(bwf["frame_count"], 2)
        self.assertEqual(bwf["times_s"], [0.0, 0.5])

    def test_panorama_stitching_and_gap_detection(self) -> None:
        fs = 16_000_000.0
        rng = random.Random(7)
        noise = lambda: [complex(rng.gauss(0, 1), rng.gauss(0, 1)) for _ in range(512)]
        # Tone at 2134 MHz (+2 MHz in 2132 MHz capture) and 2150 MHz (+2 MHz in 2148 MHz capture).
        c1 = [n + 30.0 * cmath.exp(2j * math.pi * (2e6 / fs) * k) for k, n in enumerate(noise())]
        c2 = noise()
        c3 = [n + 30.0 * cmath.exp(2j * math.pi * (2e6 / fs) * k) for k, n in enumerate(noise())]
        pano = sdr.stitch_panorama(
            [
                {"center_freq_hz": 2_132e6, "sample_rate_hz": fs, "samples": c1},
                {"center_freq_hz": 2_140e6, "sample_rate_hz": fs, "samples": c2},
                {"center_freq_hz": 2_148e6, "sample_rate_hz": fs, "samples": c3},
            ],
            usable_bw_fraction=0.75,
            fft_size=256,
        )
        self.assertEqual(pano["gaps_hz"], [])
        self.assertGreaterEqual(max(pano["coverage_counts"]), 2)
        # Verify stitched peaks near 2134 MHz and 2150 MHz.
        valid_pairs = [(f, p) for f, p in zip(pano["freqs_hz"], pano["psd_db"]) if p is not None]
        lo_peak = max((fp for fp in valid_pairs if fp[0] < 2_140e6), key=lambda fp: fp[1])[0]
        hi_peak = max((fp for fp in valid_pairs if fp[0] > 2_142e6), key=lambda fp: fp[1])[0]
        self.assertAlmostEqual(lo_peak, 2_134e6, delta=150_000.0)
        self.assertAlmostEqual(hi_peak, 2_150e6, delta=150_000.0)

        # Non-overlapping centers must report a coverage gap.
        gapped = sdr.stitch_panorama(
            [
                {"center_freq_hz": 2_120e6, "sample_rate_hz": fs, "samples": c2},
                {"center_freq_hz": 2_160e6, "sample_rate_hz": fs, "samples": c2},
            ],
            usable_bw_fraction=0.75,
            fft_size=256,
        )
        self.assertGreaterEqual(len(gapped["gaps_hz"]), 1)

    def test_iq_explorer_imbalance_and_phase_stats(self) -> None:
        fs = 1_920_000.0
        tone_hz = 120_000.0
        gain_ratio = 10.0 ** (1.5 / 20.0)  # +1.5 dB I over Q
        quad_err = math.radians(8.0)
        samples = []
        for k in range(2048):
            ang = 2.0 * math.pi * (tone_hz / fs) * k
            i_val = 2.5 + gain_ratio * 20.0 * math.cos(ang)
            q_val = -1.5 + 20.0 * math.sin(ang + quad_err)
            samples.append(complex(i_val, q_val))

        stats = sdr.analyze_iq_explorer(samples, fs, max_constellation_points=128)
        self.assertAlmostEqual(stats["dc_offset_mag"], math.hypot(2.5, -1.5), delta=0.15)
        self.assertAlmostEqual(stats["iq_gain_imbalance_db"], 1.5, delta=0.15)
        self.assertAlmostEqual(stats["iq_quadrature_error_deg"], 8.0, delta=0.6)
        self.assertLess(stats["image_rejection_est_db"], 30.0)
        self.assertEqual(len(stats["constellation_points"]), 128)
        self.assertAlmostEqual(stats["mean_inst_freq_hz"], tone_hz, delta=15_000.0)

    def test_signal_detection_ca_cfar(self) -> None:
        fs = 16_000_000.0
        rng = random.Random(19)
        n = 2048
        sig = [
            complex(rng.gauss(0, 1), rng.gauss(0, 1))
            + 20.0 * cmath.exp(2j * math.pi * (-2_500_000.0 / fs) * k)
            + 15.0 * cmath.exp(2j * math.pi * (3_000_000.0 / fs) * k)
            for k in range(n)
        ]
        sp = sdr.compute_spectrum(sig, fs, fft_size=512, window="hann")
        det = sdr.detect_signals_cfar(sp["freqs_hz"], sp["psd_linear"], num_averages=sp["segments"])
        freqs = [d["freq_hz"] for d in det["detections"]]
        self.assertTrue(any(abs(f - (-2_500_000.0)) < 80_000.0 for f in freqs))
        self.assertTrue(any(abs(f - 3_000_000.0) < 80_000.0 for f in freqs))

        # Flat spectrum produces zero detections.
        flat_det = sdr.detect_signals_cfar(sp["freqs_hz"], [1.0] * len(sp["freqs_hz"]))
        self.assertEqual(flat_det["detections"], [])

    def test_frequency_correction_tone_and_ofdm_cp(self) -> None:
        fs = 1_920_000.0
        true_cfo = 37_412.5
        sig = [10.0 * cmath.exp(2j * math.pi * (true_cfo / fs) * k) for k in range(1024)]
        est = sdr.estimate_cfo(sig, fs, mode="tone")
        self.assertAlmostEqual(est["total_cfo_hz"], true_cfo, delta=10.0)

        corr = sdr.apply_cfo_correction(sig, est["total_cfo_hz"], fs)
        est_after = sdr.estimate_cfo(corr, fs, mode="tone")
        self.assertLess(abs(est_after["total_cfo_hz"]), 10.0)

        # OFDM CP fractional CFO mode (+3,200 Hz on LTE PSS symbol).
        pss_sym = lte_pss.pss_time_symbol(1, fft_len=128, cp_len=9)
        buf = [0j] * 40 + pss_sym + [0j] * 40
        buf_cfo = sdr.apply_cfo_correction(buf, -3_200.0, fs)
        cp_est = sdr.estimate_cfo(buf_cfo, fs, mode="ofdm_cp", cp_fft_len=128, cp_len=9)
        self.assertAlmostEqual(cp_est["total_cfo_hz"], 3_200.0, delta=50.0)

    def test_noise_spur_clipping_analysis(self) -> None:
        fs = 16_000_000.0
        rng = random.Random(23)
        n = 1024
        sig = [
            complex(rng.gauss(0, 4.0) + 12.0, rng.gauss(0, 4.0) - 8.0)
            + 25.0 * cmath.exp(2j * math.pi * (-3_000_000.0 / fs) * k)
            + 20.0 * cmath.exp(2j * math.pi * (4_000_000.0 / fs) * k)
            for k in range(n)
        ]
        # Hard-clip 10% of samples to full scale (+/-127).
        for k in range(0, n, 10):
            sig[k] = complex(127.0, sig[k].imag)
        res = sdr.analyze_noise_spur_clipping(sig, fs, full_scale=127.0, fft_size=256)
        self.assertGreater(res["clipping_pct"], 9.5)
        self.assertLess(res["clipping_pct"], 11.5)
        self.assertGreater(res["dc_spur_prominence_db"], 10.0)
        self.assertGreaterEqual(res["spur_count"], 2)

    def test_capture_replay_iq8_roundtrip_and_crc_fail_closed(self) -> None:
        burst = sdr.synthesize_lte_burst_16msps(
            217, total_samples=4096, sss_offset_192=100, snr_db=15.0, cfo_hz=0.0,
            include_pbch=False, seed=31, quantize_iq8=True
        )
        with tempfile.TemporaryDirectory(prefix="fg_iq8_test_") as tmp:
            base = Path(tmp) / "cap_001"
            iq_path, meta_path = sdr.save_iq8_capture(
                base,
                burst["iq8_bytes"],
                {"freq_mhz": 2140, "rate_msps": 16, "gain_mode": "auto", "gain_code": 40},
            )
            self.assertTrue(iq_path.is_file())
            self.assertTrue(meta_path.is_file())

            loaded = sdr.load_iq8_capture(meta_path, verify_crc=True)
            self.assertTrue(loaded["crc32_ok"])
            self.assertEqual(len(loaded["samples"]), 4096)

            rep = sdr.replay_iq8_capture(iq_path, fft_size=256, run_lte=True, max_cfo_hz=5_000.0)
            self.assertTrue(rep["crc32_ok"])
            self.assertTrue(rep["lte"]["detected"])
            self.assertEqual(rep["lte"]["pci"], 217)

            # Corrupt 1 byte and verify fail-closed CRC32 rejection.
            raw = bytearray(iq_path.read_bytes())
            raw[10] ^= 0x55
            iq_path.write_bytes(bytes(raw))
            with self.assertRaises(ValueError):
                sdr.load_iq8_capture(meta_path, verify_crc=True)

    def test_s3_iq_capture_multiburst_sidecar_replays_with_verified_crc(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_s3_cap_replay_") as tmp:
            out_prefix = Path(tmp) / "multi_burst_cap"
            mock_ser = s3_iq_capture.MockS3IqSerial(tone_mhz=1.5, amplitude=64.0)
            res = s3_iq_capture.run_capture_session(
                ser=mock_ser,
                freq_mhz=2140,
                samples=1024,
                rate_msps=16,
                bursts=3,
                out_prefix=out_prefix,
            )
            iq_path = Path(res["written_files"]["iq8"])
            meta_path = Path(res["written_files"]["json"])
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertNotIn("crc32", meta)
            self.assertNotIn("samples", meta)
            self.assertEqual(meta["total_samples"], 3072)
            self.assertEqual(meta["overall_crc32"], res["overall_crc32"])

            # Replay via both .json sidecar and .iq8 path and verify CRC32, sample count, and tone sign.
            for target_path in (meta_path, iq_path):
                rep = sdr.replay_iq8_capture(target_path, fft_size=256)
                self.assertTrue(rep["crc32_ok"])
                self.assertEqual(rep["crc32"], res["overall_crc32"])
                self.assertEqual(rep["samples"], 3072)
                self.assertAlmostEqual(rep["sample_rate_hz"], 16_000_000.0, delta=1.0)
                self.assertAlmostEqual(rep["center_freq_hz"], 2_140_000_000.0, delta=1.0)
                self.assertAlmostEqual(
                    rep["spectrum_summary"]["peak_freq_hz"],
                    2_141_500_000.0,
                    delta=80_000.0,
                )

            # Corrupt 1 byte and verify overall_crc32 fallback fails closed.
            orig_bytes = iq_path.read_bytes()
            corrupted = bytearray(orig_bytes)
            corrupted[42] ^= 0xAA
            iq_path.write_bytes(bytes(corrupted))
            with self.assertRaisesRegex(ValueError, "CRC32 mismatch"):
                sdr.replay_iq8_capture(meta_path, fft_size=256)

            # Restore payload and verify total_samples fallback fails closed on count mismatch.
            iq_path.write_bytes(orig_bytes)
            meta["total_samples"] = 3071
            meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "sample count mismatch"):
                sdr.load_iq8_capture(meta_path, verify_crc=True)


class TestWP1GapAwareMultiBurstModel(unittest.TestCase):
    def test_discontinuous_opposite_phase_non_stitching_guard(self) -> None:
        """Two bursts with opposite phase (0 vs pi) and large gap MUST NOT be stitched."""
        fs = 16_000_000.0
        tone_hz = 1_500_000.0
        fc_hz = 2_140_000_000.0
        n_per_burst = 512

        with tempfile.TemporaryDirectory(prefix="fg_wp1_nonstitch_") as tmp:
            out_prefix = Path(tmp) / "opp_phase"
            mock_ser = s3_iq_capture.MockS3IqSerial(
                tone_mhz=1.5,
                amplitude=80.0,
                inter_burst_gap_us=250_000,
                phase_rad_list=[0.0, math.pi],
            )
            res = s3_iq_capture.run_capture_session(
                ser=mock_ser,
                freq_mhz=2140,
                samples=n_per_burst,
                rate_msps=16,
                bursts=2,
                out_prefix=out_prefix,
            )
            meta_path = Path(res["written_files"]["json"])
            loaded = sdr.load_iq8_capture(meta_path, verify_crc=True)
            self.assertEqual(loaded["burst_count"], 2)
            self.assertTrue(loaded["is_discontinuous"])
            self.assertEqual(loaded["observation_mode"], sdr.OBS_MODE_MULTI_BURST_DISCONTINUOUS)

            # Demonstrate why naive stitching fails: 1024-pt FFT across opposite-phase bursts
            # cancels the +1.5 MHz tone completely!
            b0, b1 = loaded["bursts"][0].iq, loaded["bursts"][1].iq
            stitched = sdr.compute_spectrum(
                b0 + b1, fs, fft_size=1024, overlap=0.0, window="rect", center_freq_hz=fc_hz
            )
            tone_bin = min(
                range(len(stitched["freqs_hz"])),
                key=lambda k: abs(stitched["freqs_hz"][k] - (fc_hz + tone_hz)),
            )
            self.assertNotEqual(stitched["peak_bin"], tone_bin)

            # replay_iq8_capture MUST analyze each burst independently and preserve the true peak!
            rep = sdr.replay_iq8_capture(meta_path, fft_size=1024)
            self.assertTrue(rep["is_discontinuous"])
            self.assertFalse(rep["contiguous_analysis_allowed"])
            self.assertEqual(rep["observation_mode"], sdr.OBS_MODE_MULTI_BURST_DISCONTINUOUS)
            self.assertEqual(rep["spectrum_summary"]["method"], "noncoherent_cross_burst_average")
            self.assertAlmostEqual(rep["spectrum_summary"]["peak_freq_hz"], fc_hz + tone_hz, delta=20_000.0)
            self.assertGreater(rep["spectrum_summary"]["snr_db"], 30.0)
            self.assertEqual(len(rep["per_burst"]), 2)
            for pb in rep["per_burst"]:
                self.assertAlmostEqual(pb["spectrum_summary"]["peak_freq_hz"], fc_hz + tone_hz, delta=20_000.0)

            # Requesting contiguous analysis on discontinuous bursts MUST raise DiscontinuousBurstError.
            with self.assertRaises(sdr.DiscontinuousBurstError):
                sdr.replay_iq8_capture(meta_path, require_contiguous=True)
            with self.assertRaises(sdr.DiscontinuousBurstError):
                sdr.replay_iq8_capture(meta_path, observation_mode=sdr.OBS_MODE_SINGLE_CONTIGUOUS)
            with self.assertRaises(sdr.DiscontinuousBurstError):
                sdr.require_contiguous_samples(loaded)

            # Single burst with non-zero gap_us also triggers the discontinuity guard.
            single_gapped = Path(tmp) / "single_gapped"
            sdr.save_iq8_capture(
                single_gapped,
                b0,
                {"freq_mhz": 2140, "rate_msps": 16, "gap_us": 12_500},
            )
            with self.assertRaises(sdr.DiscontinuousBurstError):
                sdr.replay_iq8_capture(single_gapped.with_suffix(".json"), require_contiguous=True)

            # Single contiguous burst (len=1, gap_us=0) allows require_contiguous=True.
            single_ok = Path(tmp) / "single_ok"
            sdr.save_iq8_capture(single_ok, b0, {"freq_mhz": 2140, "rate_msps": 16, "gap_us": 0})
            rep_s = sdr.replay_iq8_capture(single_ok.with_suffix(".json"), require_contiguous=True)
            self.assertFalse(rep_s["is_discontinuous"])
            self.assertTrue(rep_s["contiguous_analysis_allowed"])
            self.assertEqual(rep_s["observation_mode"], sdr.OBS_MODE_SINGLE_CONTIGUOUS)
            self.assertAlmostEqual(rep_s["timed_observation"]["eta_capture"], 1.0, places=6)

    def test_four_observation_modes_cross_burst_lte_aggregation_and_timed_audit(self) -> None:
        """Verify BurstRecord slicing, gap-aware waterfall, cross-burst LTE PCI/MIB/CFO, and duty cycle."""
        fs = 16_000_000.0
        b_lte1 = sdr.synthesize_lte_burst_16msps(
            149, snr_db=12.0, cfo_hz=45_000.0, sfn=348, dl_bw_mhz=10.0, seed=101, quantize_iq8=True
        )
        b_noise = sdr.synthesize_lte_burst_16msps(
            None, total_samples=16380, seed=102, quantize_iq8=True
        )
        b_lte2 = sdr.synthesize_lte_burst_16msps(
            149, snr_db=12.0, cfo_hz=45_200.0, sfn=352, dl_bw_mhz=10.0, seed=103, quantize_iq8=True
        )
        raw_list = [b_lte1["iq8_bytes"], b_noise["iq8_bytes"], b_lte2["iq8_bytes"]]
        gaps = [0, 50_000, 150_000]
        cap_us = 1024
        t_cur = 1_000_000
        burst_meta = []
        off = 0
        for idx, (raw_b, g_us) in enumerate(zip(raw_list, gaps)):
            t_cur += g_us + cap_us
            burst_meta.append({
                "burst_idx": idx,
                "seq": 10 + idx,
                "ts_us": t_cur,
                "capture_us": cap_us,
                "gap_us": g_us,
                "samples": len(raw_b) // 2,
                "bytes": len(raw_b),
                "byte_offset": off,
                "crc32": sdr.iq8_crc32_hex(raw_b),
                "pll_in_window": True,
                "clipped": 0,
            })
            off += len(raw_b)

        with tempfile.TemporaryDirectory(prefix="fg_wp1_modes_") as tmp:
            base = Path(tmp) / "lte_3burst"
            _, meta_path = sdr.save_iq8_capture(
                base,
                b"".join(raw_list),
                {"freq_mhz": 2140, "rate_msps": 16, "iq_fmt": "iq8_qneg"},
                bursts=burst_meta,
            )

            rep = sdr.replay_iq8_capture(
                meta_path,
                fft_size=256,
                run_lte=True,
                max_cfo_hz=60_000.0,
                observation_mode=sdr.OBS_MODE_CROSS_BURST_ACCUMULATION,
            )
            self.assertEqual(rep["observation_mode"], sdr.OBS_MODE_CROSS_BURST_ACCUMULATION)
            self.assertEqual(rep["burst_count"], 3)

            # Mode 4 timed observation: exact eta_capture & gap stats
            timed = rep["timed_observation"]
            self.assertEqual(timed["observation_mode"], sdr.OBS_MODE_SYNCHRONIZED_TIMED)
            exp_cap = 3 * cap_us
            exp_gap = 50_000 + 150_000
            exp_wall = exp_cap + exp_gap
            self.assertEqual(timed["capture_us_total"], exp_cap)
            self.assertEqual(timed["gap_us_total"], exp_gap)
            self.assertEqual(timed["total_wall_us"], exp_wall)
            self.assertAlmostEqual(timed["eta_capture"], exp_cap / exp_wall, places=7)
            self.assertEqual(timed["gap_stats_us"]["min_us"], 50_000.0)
            self.assertEqual(timed["gap_stats_us"]["median_us"], 100_000.0)
            self.assertEqual(timed["gap_stats_us"]["max_us"], 150_000.0)
            self.assertTrue(timed["continuity_audit"]["seq_monotonic"])
            self.assertTrue(timed["continuity_audit"]["ts_monotonic"])
            self.assertTrue(timed["continuity_audit"]["timeline_valid"])

            # Mode 3 gap-aware waterfall preserves exact t_start_s, duration_s, gap_us per row
            wf = rep["cross_burst_accumulation"]["gap_aware_waterfall"]
            self.assertEqual(wf["frame_count"], 3)
            self.assertEqual(wf["gap_us"], [0, 50_000, 150_000])
            self.assertAlmostEqual(wf["t_start_s"][0], 0.0, places=6)
            self.assertAlmostEqual(wf["t_start_s"][1], (cap_us + 50_000) / 1e6, places=6)
            self.assertAlmostEqual(wf["t_start_s"][2], (2 * cap_us + 200_000) / 1e6, places=6)
            self.assertAlmostEqual(wf["duration_s"][0], cap_us / 1e6, places=6)

            # Cross-burst LTE PCI/MIB/CFO aggregation (2/3 bursts detected PCI 149; burst 1 noise)
            lte_agg = rep["cross_burst_accumulation"]["lte_aggregation"]
            self.assertEqual(lte_agg["bursts_analyzed"], 3)
            self.assertEqual(lte_agg["bursts_detected"], 2)
            self.assertEqual(lte_agg["bursts_mib_decoded"], 2)
            self.assertEqual(lte_agg["dominant_pci"], 149)
            top = lte_agg["table"][0]
            self.assertEqual(top["pci"], 149)
            self.assertEqual(top["burst_indices"], [0, 2])
            self.assertEqual(sorted(top["sfn_values"]), [348, 352])
            self.assertAlmostEqual(top["cfo_hz_median"], 45_100.0, delta=600.0)
            self.assertAlmostEqual(top["cfo_ppm_median"], 45_100.0 / 2140.0, delta=0.4)
            self.assertTrue(rep["lte"]["detected"])
            self.assertEqual(rep["lte"]["pci"], 149)
            self.assertFalse(rep["per_burst"][1]["lte"]["detected"])

            # Timeline audit catches sequence gaps and timestamp overlaps cleanly.
            bad_bursts = [
                sdr.BurstRecord(0, 1, 1_001_024, 1024, 0, 16, "00000000", [1j] * 16),
                sdr.BurstRecord(1, 5, 1_001_500, 1024, 500, 16, "00000000", [1j] * 16),
            ]
            bad_timed = sdr.analyze_timed_observation(bad_bursts, fs)
            self.assertFalse(bad_timed["continuity_audit"]["seq_monotonic"])
            self.assertFalse(bad_timed["continuity_audit"]["ts_monotonic"])
            self.assertEqual(bad_timed["continuity_audit"]["overlap_count"], 1)
            self.assertFalse(bad_timed["continuity_audit"]["timeline_valid"])

            # Per-burst CRC tampering fails closed in load_iq8_capture.
            meta_obj = json.loads(meta_path.read_text(encoding="utf-8"))
            meta_obj["bursts"][1]["crc32"] = "00000000"
            meta_path.write_text(json.dumps(meta_obj, indent=2) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "CRC32 mismatch"):
                sdr.load_iq8_capture(meta_path, verify_crc=True)


class TestStage4FirAndWideCfo(unittest.TestCase):
    def test_fir_anti_aliasing_beats_boxcar_and_stdlib_matches_numpy(self) -> None:
        fs = 16_000_000.0
        n = 4096
        # In-band signal at +300 kHz + strong out-of-band alias interferer at +2.22 MHz
        # (folds right onto +300 kHz at 1.92 MS/s!).
        inband = [cmath.exp(2j * math.pi * (300_000.0 / fs) * k) for k in range(n)]
        alias = [10.0 * cmath.exp(2j * math.pi * (2_220_000.0 / fs) * k) for k in range(n)]

        fir_in_std = sdr.fir_decimate_16_to_192(inband, use_numpy=False)
        fir_al_std = sdr.fir_decimate_16_to_192(alias, use_numpy=False)
        box_al = sdr.boxcar_decimate(alias, 25, 3)

        # Exclude edge transient samples.
        p_in = sum(abs(v) ** 2 for v in fir_in_std[30:-30]) / max(1, len(fir_in_std) - 60)
        p_fir_al = sum(abs(v) ** 2 for v in fir_al_std[30:-30]) / max(1, len(fir_al_std) - 60)
        p_box_al = sum(abs(v) ** 2 for v in box_al[30:-30]) / max(1, len(box_al) - 60)

        # Passband gain close to 0 dB; FIR rejects alias > 50 dB better than input and > 30 dB better than boxcar.
        self.assertAlmostEqual(10.0 * math.log10(p_in), 0.0, delta=0.25)
        self.assertGreater(10.0 * math.log10(100.0 / max(p_fir_al, 1e-18)), 50.0)
        self.assertGreater(10.0 * math.log10(p_box_al / max(p_fir_al, 1e-18)), 30.0)

        # Stdlib vs NumPy numerical parity check.
        if sdr.HAS_NUMPY:
            fir_in_np = sdr.fir_decimate_16_to_192(inband, use_numpy=True)
            self.assertEqual(len(fir_in_std), len(fir_in_np))
            max_err = max(abs(a - b) for a, b in zip(fir_in_std, fir_in_np))
            self.assertLess(max_err, 1e-11)

            nr_std = sdr.fir_decimate_16_to_384(inband[:2048], use_numpy=False)
            nr_np = sdr.fir_decimate_16_to_384(inband[:2048], use_numpy=True)
            self.assertLess(max(abs(a - b) for a, b in zip(nr_std, nr_np)), 1e-11)

    def test_lte_wide_cfo_recovers_plus60khz_and_minus55khz_where_legacy_fails(self) -> None:
        for pci, sfn, cfo_hz, seed in ((149, 348, 60_000.0, 41), (314, 711, -55_000.0, 42)):
            burst = sdr.synthesize_lte_burst_16msps(
                pci, snr_db=10.0, cfo_hz=cfo_hz, sfn=sfn, dl_bw_mhz=10.0, seed=seed
            )
            leg = sdr.detect_lte_wide_cfo(burst["samples"], decimator="boxcar", max_cfo_hz=0.0)
            upg = sdr.detect_lte_wide_cfo(burst["samples"], decimator="fir", max_cfo_hz=60_000.0)

            self.assertNotEqual(leg["pci"], pci)
            self.assertFalse(leg["mib_decoded"])

            self.assertTrue(upg["detected"])
            self.assertEqual(upg["pci"], pci)
            self.assertTrue(upg["mib_decoded"])
            self.assertEqual(upg["mib"]["sfn"], sfn)
            self.assertEqual(upg["mib"]["dl_bw_mhz"], 10.0)
            self.assertLess(abs(upg["cfo_hz"] - cfo_hz), 500.0)

    def test_nr_wide_cfo_fg_and_3gpp_ssb_mib_recovery(self) -> None:
        # 1. FlipperGotchi fg_nr_sync layout at -45 kHz CFO.
        burst_fg = sdr.synthesize_nr_burst_16msps(
            507, snr_db=10.0, cfo_hz=-45_000.0, sfn=612, seed=51
        )
        res_fg = sdr.detect_nr_wide_cfo(burst_fg["samples"], decimator="fir", max_cfo_hz=60_000.0)
        self.assertTrue(res_fg["detected"])
        self.assertEqual(res_fg["pci"], 507)
        self.assertTrue(res_fg["mib_decoded"])
        self.assertEqual(res_fg["mib"]["sfn"], 612)
        self.assertLess(abs(res_fg["cfo_hz"] - (-45_000.0)), 500.0)

        # 2. Strict 3GPP TS 38.211 Table 7.4.3.1-1 + DMRS + I_IL=1 SSB at +30 kHz CFO (direct 3.84 MS/s).
        ssb_3gpp = sdr.synthesize_nr_ssb_3gpp_384(
            123, sfn=266, scs_common_khz=15, k_ssb=0, dmrs_type_a_pos=3, pdcch_cfg_sib1=100,
            i_bar_ssb=0, total_len=2048, pss_offset=250
        )
        shifted = sdr.apply_cfo_correction(ssb_3gpp["samples"], -30_000.0, sdr.NR_RATE_HZ)
        res_3gpp = sdr.detect_nr_wide_cfo(
            shifted, sample_rate_hz=sdr.NR_RATE_HZ, decimator="none", max_cfo_hz=60_000.0
        )
        self.assertTrue(res_3gpp["detected"])
        self.assertEqual(res_3gpp["pci"], 123)
        self.assertTrue(res_3gpp["mib_decoded"])
        self.assertEqual(res_3gpp["mib"]["sfn"], 266)
        self.assertEqual(res_3gpp["mib"]["dmrs_type_a_pos"], 3)
        self.assertEqual(res_3gpp["mib"]["mib_hex"], "200b24")
        self.assertFalse(res_3gpp["mib"]["cell_barred"])

    def test_negative_controls_awgn_and_cw_spur(self) -> None:
        for seed in (901, 902, 903):
            awgn = sdr.synthesize_lte_burst_16msps(None, total_samples=8192, seed=seed)
            rl = sdr.detect_lte_wide_cfo(awgn["samples"], decimator="fir", max_cfo_hz=60_000.0)
            self.assertFalse(rl["pss_detected"])
            self.assertFalse(rl["mib_decoded"])

        spur = sdr.synthesize_lte_burst_16msps(
            None, total_samples=8192, spur_hz=250_000.0, spur_snr_db=20.0, seed=910
        )
        rs = sdr.detect_lte_wide_cfo(spur["samples"], decimator="fir", max_cfo_hz=60_000.0)
        self.assertFalse(rs["pss_detected"])
        self.assertFalse(rs["mib_decoded"])

    def test_large_dc_offset_removed_in_lte_and_nr_wide_cfo(self) -> None:
        # ESP32-S3 direct-conversion out-of-band captures exhibit 20..55 LSB static DC offset;
        # default remove_dc=True must preserve full PCI + MIB recovery.
        burst_lte = sdr.synthesize_lte_burst_16msps(
            149, snr_db=10.0, cfo_hz=45_000.0, sfn=348, dl_bw_mhz=10.0, seed=71
        )
        dc_lte = [z + complex(50.0, -35.0) for z in burst_lte["samples"]]
        res_lte = sdr.detect_lte_wide_cfo(dc_lte, decimator="fir", max_cfo_hz=60_000.0)
        self.assertTrue(res_lte["detected"])
        self.assertEqual(res_lte["pci"], 149)
        self.assertTrue(res_lte["mib_decoded"])
        self.assertEqual(res_lte["mib"]["sfn"], 348)

        burst_nr = sdr.synthesize_nr_burst_16msps(
            507, snr_db=10.0, cfo_hz=-45_000.0, sfn=612, seed=73
        )
        dc_nr = [z + complex(-45.0, 40.0) for z in burst_nr["samples"]]
        res_nr = sdr.detect_nr_wide_cfo(dc_nr, decimator="fir", max_cfo_hz=60_000.0)
        self.assertTrue(res_nr["detected"])
        self.assertEqual(res_nr["pci"], 507)
        self.assertTrue(res_nr["mib_decoded"])
        self.assertEqual(res_nr["mib"]["sfn"], 612)

    def test_existing_vector_selftests_unbroken(self) -> None:
        self.assertTrue(lte_pss.run_selftest()["passed"])
        self.assertTrue(cell_nr.run_selftest()["passed"])
        self.assertTrue(lte_mib.run_selftest()["passed"])
        self.assertTrue(nr_mib.run_selftest()["passed"])
        self.assertTrue(sdr.run_selftest()["passed"])


class TestBenchmarkHarness(unittest.TestCase):
    def test_benchmark_graceful_skip_without_upstream_and_b2_parity(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_bench_missing_") as tmp:
            missing = Path(tmp) / "no_such_space_obs"
            rep = bench.run_benchmark(
                space_obs_dir=missing,
                stages=("B1", "B2", "B4"),
                quick=True,
            )
            self.assertTrue(rep["B1"]["own_all_passed"])
            self.assertEqual(rep["B1"]["upstream"]["status"], "skipped_upstream_absent")
            self.assertTrue(rep["B2"]["passed"])
            self.assertLess(rep["B2"]["psd_parity_max_diff_db_stdlib"], 1e-10)
            self.assertEqual(rep["B4"]["status"], "skipped_upstream_absent")

            # Verify JSON serialization cleanly round-trips.
            text = json.dumps(rep)
            self.assertIn("skipped_upstream_absent", text)


if __name__ == "__main__":
    unittest.main()
