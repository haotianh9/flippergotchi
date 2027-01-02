# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for Space Observatory P0 (SO-01 R01-R09, SO-02 BLE 1M GFSK,
SO-03 UTC clock verification) and Sprint 6 WP2 sampling phase efficiency."""

from __future__ import annotations

import cmath
import json
import math
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ANALYSIS = ROOT / "analysis"
TOOLS = ROOT / "tools"
for _p in (ANALYSIS, TOOLS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import receiver_diagnostics as rxdiag  # noqa: E402
import run_receiver_diagnostics as rxcli  # noqa: E402
import s3_iq_capture as s3cap  # noqa: E402

# RFC 7042 locally-administered synthetic advertiser address (never a real device MAC).
SYNTH_ADVA = bytes([0x01, 0x00, 0x00, 0x00, 0x00, 0x02])
SYNTH_ADV_DATA = bytes([0x02, 0x01, 0x06, 0x0B, 0x09]) + b"FG-SO02-RX"


class TestBle1mGfskCleanRoomCodec(unittest.TestCase):
    """SO-02 clean-room Bluetooth Core Spec BLE 1M GFSK unit & negative-control tests."""

    def test_whitening_channel37_spec_vector_and_crc24_integrity(self) -> None:
        # Bluetooth Core Spec Vol 6 Part C: first 8 whitening bits on Ch 37 = 0x8D LSB-first.
        zeros8 = [0] * 8
        w37 = rxdiag.ble_whiten_bits(zeros8, 37)
        self.assertEqual(rxdiag.ble_bits_lsb_to_bytes(w37), bytes([0x8D]))

        # Whitening is its own inverse across all advertising channels.
        sample_bits = [1, 0, 1, 1, 0, 0, 1, 0, 1, 1, 1, 0, 0, 1, 0, 1] * 4
        for ch in (37, 38, 39):
            self.assertEqual(
                rxdiag.ble_whiten_bits(rxdiag.ble_whiten_bits(sample_bits, ch), ch),
                sample_bits,
            )

        # CRC-24 detects any single-bit flip in PDU.
        pkt = rxdiag.build_ble_adv_air_bits(37, SYNTH_ADVA, SYNTH_ADV_DATA)
        pdu_bits = rxdiag.ble_bytes_to_bits_lsb(pkt["pdu_bytes"])
        crc_ok = rxdiag.ble_crc24_bits(pdu_bits)
        flipped = list(pdu_bits)
        flipped[17] ^= 1
        self.assertNotEqual(rxdiag.ble_crc24_bits(flipped), crc_ok)

        # AdvA hash is deterministic 12-hex redacted digest (never raw AdvA hex).
        h1 = rxdiag.redact_ble_adva(SYNTH_ADVA)
        self.assertEqual(len(h1), 12)
        self.assertEqual(h1, rxdiag.redact_ble_adva(SYNTH_ADVA))
        self.assertNotIn("010000000002", h1)

    def test_modulate_iq8_decode_across_ch37_38_39_and_wide_cfo(self) -> None:
        cases = [
            (37, 2402.0, -40_000.0),
            (37, 2404.0, +15_000.0),  # Off-center (-2 MHz) baseband shift check
            (38, 2426.0, 0.0),
            (39, 2480.0, +40_000.0),
        ]
        exp_hash = rxdiag.redact_ble_adva(SYNTH_ADVA)
        for idx, (ch, center_mhz, cfo_hz) in enumerate(cases):
            syn = rxdiag.synthesize_ble_adv_iq16msps(
                ch,
                SYNTH_ADVA,
                SYNTH_ADV_DATA,
                cfo_hz=cfo_hz,
                snr_db=18.0,
                gain=64.0,
                seed=100 + idx,
                center_freq_mhz=center_mhz,
                quantize_iq8=True,
            )
            dec = rxdiag.decode_ble_1m_iq(
                syn["iq8_wire_bytes"],
                center_mhz,
                sample_rate_hz=16_000_000.0,
                channels=(37, 38, 39),
            )
            self.assertEqual(dec["packets_decoded"], 1, f"failed on ch={ch} center={center_mhz} cfo={cfo_hz}")
            self.assertEqual(dec["spectral_orientation"], "normal")
            self.assertTrue(dec["iq_sign_ok"])
            pkt = dec["packets"][0]
            self.assertEqual(pkt["channel"], ch)
            self.assertTrue(pkt["crc24_ok"])
            self.assertEqual(pkt["crc24_hex"], syn["crc24_hex"])
            self.assertEqual(pkt["pdu_type"], 0)
            self.assertEqual(pkt["pdu_type_name"], "ADV_IND")
            self.assertEqual(pkt["payload_length"], 6 + len(SYNTH_ADV_DATA))
            self.assertEqual(pkt["adva_hash"], exp_hash)
            self.assertAlmostEqual(pkt["packet_duration_us"], syn["packet_duration_us"], places=1)
            self.assertLess(abs(pkt["cfo_hz"] - cfo_hz), 2_000.0)
            self.assertGreater(pkt["snr_db"], 5.0)

    def test_pure_python_and_numpy_ble_decoder_parity(self) -> None:
        syn = rxdiag.synthesize_ble_adv_iq16msps(
            38, SYNTH_ADVA, b"PARITY", cfo_hz=-22_000.0, snr_db=20.0, gain=64.0, seed=55, use_numpy=False
        )
        dec_py = rxdiag.decode_ble_1m_iq(syn["iq"], 2426.0, channels=(38,), use_numpy=False)
        self.assertEqual(dec_py["packets_decoded"], 1)
        self.assertTrue(dec_py["packets"][0]["crc24_ok"])
        if rxdiag.HAS_NUMPY:
            dec_np = rxdiag.decode_ble_1m_iq(syn["iq"], 2426.0, channels=(38,), use_numpy=True)
            self.assertEqual(dec_np["packets_decoded"], 1)
            self.assertEqual(dec_np["packets"][0]["crc24_hex"], dec_py["packets"][0]["crc24_hex"])
            self.assertLess(abs(dec_np["packets"][0]["cfo_hz"] - dec_py["packets"][0]["cfo_hz"]), 100.0)

    def test_awgn_negative_control_zero_false_crc24_and_iq_sign_inversion(self) -> None:
        # 1. 20 independent AWGN bursts must produce 0% false CRC-24 decodes.
        false_positives = 0
        for trial in range(20):
            rng = random.Random(9000 + trial)
            awgn = [complex(rng.gauss(0.0, 22.0), rng.gauss(0.0, 22.0)) for _ in range(4096)]
            dec = rxdiag.decode_ble_1m_iq(awgn, 2402.0, channels=(37,))
            false_positives += dec["packets_decoded"] + dec["inverted_packets_decoded"]
        self.assertEqual(false_positives, 0)

        # 2. Conjugated / inverted IQ sign (I, -Q not undone) must be flagged as inverted.
        syn_inv = rxdiag.synthesize_ble_adv_iq16msps(
            37, SYNTH_ADVA, SYNTH_ADV_DATA, cfo_hz=12_000.0, snr_db=20.0, gain=64.0, seed=77, invert_iq=True
        )
        dec_inv = rxdiag.decode_ble_1m_iq(syn_inv["iq"], 2402.0, channels=(37,))
        self.assertEqual(dec_inv["packets_decoded"], 0)
        self.assertEqual(dec_inv["inverted_packets_decoded"], 1)
        self.assertEqual(dec_inv["spectral_orientation"], "inverted")
        self.assertIs(dec_inv["iq_sign_ok"], False)
        self.assertTrue(dec_inv["inverted_packets"][0]["iq_sign_inverted"])

    def test_crosscheck_skips_cleanly_when_upstream_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_iq8 = Path(tmp) / "test.iq8"
            fake_iq8.write_bytes(b"\x00\x00" * 256)
            absent_dir = Path(tmp) / "definitely_missing_space_observatory"
            res = rxdiag.crosscheck_ble_with_space_observatory(
                fake_iq8, 2402.0, upstream_dir=absent_dir
            )
            self.assertEqual(res["status"], "skipped_upstream_absent")
            self.assertIsNone(res["returncode"])


class TestReceiverDiagnosticsR01ToR09AndWp2(unittest.TestCase):
    """SO-01 R01-R09 receiver diagnostics, WP2 sampling efficiency, and CLI tests."""

    def test_r02_detects_inverted_tone_sign_and_r05_separates_external_spur_image(self) -> None:
        # R02: +1 MHz tone vs inverted (-1 MHz) tone.
        raw_pos = s3cap.generate_synthetic_iq8(2048, rate_msps=16, tone_mhz=1.0, amplitude=64.0)
        iq_pos = s3cap.iq8_qneg_to_complex(raw_pos)
        r02_ok = rxdiag.run_r02_iq_sign_and_irr(iq_pos, 16e6, expected_tone_hz=1_000_000.0)
        self.assertEqual(r02_ok["status"], "PASS")
        self.assertTrue(r02_ok["metrics"]["iq_sign_ok"])
        self.assertGreater(r02_ok["metrics"]["measured_irr_db"], 30.0)

        iq_conj = [z.conjugate() for z in iq_pos]
        r02_bad = rxdiag.run_r02_iq_sign_and_irr(iq_conj, 16e6, expected_tone_hz=1_000_000.0)
        self.assertEqual(r02_bad["status"], "FAIL")
        self.assertFalse(r02_bad["metrics"]["iq_sign_ok"])
        self.assertLess(r02_bad["metrics"]["measured_irr_db"], -20.0)

        # R05: External RF carrier (-dLO), stationary internal spur (0), and mirror image (+dLO).
        n = 4096
        fs = 16_000_000.0
        rng = random.Random(303)
        def _build_capture(ext_hz: float, spur_hz: float, img_hz: float) -> list[complex]:
            return [
                40.0 * cmath.exp(2j * math.pi * ext_hz * k / fs)
                + 30.0 * cmath.exp(2j * math.pi * spur_hz * k / fs)
                + 25.0 * cmath.exp(2j * math.pi * img_hz * k / fs)
                + complex(rng.gauss(0.0, 1.5), rng.gauss(0.0, 1.5))
                for k in range(n)
            ]
        # LO1=2400 -> LO2=2402 (+2 MHz shift)
        c1 = _build_capture(+3_000_000.0, -5_000_000.0, +0_800_000.0)
        c2 = _build_capture(+1_000_000.0, -5_000_000.0, +2_800_000.0)
        r05 = rxdiag.run_r05_lo_shift_spur_separation(c1, 2400.0, c2, 2402.0, sample_rate_hz=fs)
        self.assertEqual(r05["status"], "PASS")
        self.assertEqual(r05["metrics"]["external_signal_count"], 1)
        self.assertEqual(r05["metrics"]["internal_spur_count"], 1)
        self.assertEqual(r05["metrics"]["image_artifact_count"], 1)

    def test_r06_frequency_offset_and_drift_decomposition(self) -> None:
        f0 = 2_402_000_000.0
        obs = []
        for k in range(15):
            t_s = float(k * 10.0)
            doppler = 2_500.0 * math.cos(0.04 * t_s)
            b_rx = -28_000.0 + 2.5 * t_s
            b_tx = 400.0
            obs.append({
                "t_s": t_s,
                "f0_hz": f0,
                "doppler_hz": doppler,
                "b_tx_hz": b_tx,
                "f_obs_hz": f0 + doppler + b_rx + b_tx,
            })
        r06 = rxdiag.run_r06_frequency_offset_drift_model(obs)
        self.assertEqual(r06["status"], "PASS")
        self.assertAlmostEqual(r06["metrics"]["b_rx_initial_hz"], -28_000.0, places=2)
        self.assertAlmostEqual(r06["metrics"]["b_rx_drift_hz_per_s"], 2.5, places=4)
        self.assertLess(r06["metrics"]["eta_rmse_hz"], 1e-3)
        self.assertTrue(r06["metrics"]["doppler_compensated"])
        self.assertTrue(r06["metrics"]["b_tx_separated"])

    def test_wp2_sampling_efficiency_separates_host_wait_and_ranks_decodes_per_s(self) -> None:
        wp2 = rxdiag.evaluate_wp2_sampling_efficiency(n_bursts=60, seed=2026)
        self.assertEqual(wp2["status"], "PASS")
        scheds = {r["schedule"]: r for r in wp2["details"]["schedules"]}
        self.assertEqual(set(scheds.keys()), {"fixed_91ms", "jittered_91ms", "fast_schedule"})

        fixed = scheds["fixed_91ms"]
        jitter = scheds["jittered_91ms"]
        fast = scheds["fast_schedule"]

        # Host wait must be explicitly separated from device capture & transfer time.
        self.assertEqual(fast["host_wait_time_s"], 0.0)
        self.assertGreater(fixed["host_wait_time_s"], fixed["device_capture_time_s"])
        self.assertGreater(jitter["host_wait_time_s"], fixed["host_wait_time_s"])
        for row in (fixed, jitter, fast):
            parts = row["device_capture_time_s"] + row["device_transfer_time_s"] + row["host_wait_time_s"]
            self.assertAlmostEqual(parts, row["total_wall_time_s"], places=2)

        # Jitter raises modulo phase uniformity vs fixed_91ms, while fast_schedule wins effective decodes/s.
        self.assertGreater(jitter["phase_uniformity_20ms"], fixed["phase_uniformity_20ms"])
        self.assertGreater(fast["effective_valid_decodes_per_s"], fixed["effective_valid_decodes_per_s"])
        self.assertGreater(fast["effective_valid_decodes_per_s"], jitter["effective_valid_decodes_per_s"])
        self.assertEqual(wp2["metrics"]["best_schedule_by_decodes_per_s"], "fast_schedule")

    def test_full_mock_suite_selftest_and_replay_cli_reports(self) -> None:
        # 1. --selftest returns 0 and checks all R01-R09 + WP2 + negative controls.
        with tempfile.TemporaryDirectory() as tmp:
            st_dir = Path(tmp) / "selftest_out"
            rc = rxcli.main(["--selftest", "--out-dir", str(st_dir)])
            self.assertEqual(rc, 0)
            json_path = st_dir / "receiver_diagnostics_report.json"
            md_path = st_dir / "receiver_diagnostics_report.md"
            self.assertTrue(json_path.is_file())
            self.assertTrue(md_path.is_file())
            rep = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(rep["overall_status"], "PASS")
            for tid in rxdiag.ALL_DIAGNOSTIC_IDS:
                self.assertEqual(rep["results"][tid]["status"], "PASS", f"{tid} did not PASS")
            self.assertTrue(rep["selftest_checks"]["ok"])
            md_text = md_path.read_text(encoding="utf-8")
            self.assertIn("Sprint 6 WP2 Sampling Phase Efficiency", md_text)
            self.assertIn("rx_desc_drops=0", md_text)

        # 2. Replay CLI consumes a real s3_iq_capture .json + .iq8 manifest with UTC clock model.
        with tempfile.TemporaryDirectory() as tmp:
            cap_prefix = Path(tmp) / "ble_replay"
            mock_ser = s3cap.MockS3IqSerial(
                tone_mhz=1.0, inter_burst_gap_us=10_000, rx_desc_drops=2, console="usb_jtag"
            )
            probes = [
                {"device_uptime_ms": 1000, "host_t0_utc_s": 1798700001.000, "host_t1_utc_s": 1798700001.002, "boot_id": "mock0001"},
                {"device_uptime_ms": 11000, "host_t0_utc_s": 1798700011.0002, "host_t1_utc_s": 1798700011.0022, "boot_id": "mock0001"},
            ]
            s3cap.run_capture_session(
                ser=mock_ser,
                freq_mhz=2402,
                samples=4096,
                bursts=3,
                transport="usb_jtag",
                out_prefix=cap_prefix,
                utc_clock_samples=probes,
            )
            rep_dir = Path(tmp) / "replay_out"
            rc_rep = rxcli.main([
                "--source", "replay",
                "--replay-path", str(cap_prefix.with_suffix(".json")),
                "--tests", "R01,R02,R03,R04,R07,R08,R09,WP2",
                "--out-dir", str(rep_dir),
            ])
            self.assertEqual(rc_rep, 0)
            rep_json = json.loads((rep_dir / "receiver_diagnostics_report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep_json["results"]["R01"]["status"], "PASS")
            self.assertEqual(rep_json["results"]["R07"]["status"], "PASS")
            self.assertEqual(rep_json["device_state"]["rx_desc_drops"], 2)

    def test_live_wp2_populates_valid_decode_and_isolates_per_session_schedules(self) -> None:
        """Regression test: source='live' WP2 evaluates each session independently with BLE valid_decode."""
        # Build synthetic capture dicts for 2402 (2/4 BLE ch37 hits), 2404 (1/4 off-center BLE ch37),
        # and 2426 (0/4 AWGN) separated by large 5 s inter-session wall gaps (no COM ports touched).
        ble_2402 = rxdiag.synthesize_ble_adv_iq16msps(
            37, SYNTH_ADVA, SYNTH_ADV_DATA, cfo_hz=5_000.0, snr_db=20.0, gain=64.0,
            center_freq_mhz=2402.0, total_samples=8192, seed=401,
        )["iq8_wire_bytes"]
        ble_2404 = rxdiag.synthesize_ble_adv_iq16msps(
            37, SYNTH_ADVA, SYNTH_ADV_DATA, cfo_hz=-8_000.0, snr_db=20.0, gain=64.0,
            center_freq_mhz=2404.0, total_samples=8192, seed=402,
        )["iq8_wire_bytes"]
        rng = random.Random(403)
        awgn_8k = s3cap.pack_iq8_qneg(
            [(int(round(rng.gauss(0.0, 14.0))), int(round(rng.gauss(0.0, 14.0)))) for _ in range(8192)]
        )

        def _make_session(freq_mhz: int, session_idx: int, payloads: list[bytes]) -> dict[str, object]:
            base_ts_us = 10_000_000 + session_idx * 5_000_000  # 5 s gap between sessions
            cap_us = 512
            gap_us = 20_000
            bursts = []
            offset = 0
            for i, p in enumerate(payloads):
                t_end = base_ts_us + i * (cap_us + gap_us) + cap_us
                bursts.append({
                    "seq": session_idx * 10 + i,
                    "ts_us": t_end,
                    "capture_us": cap_us,
                    "gap_us": 0 if i == 0 else gap_us,
                    "samples": 8192,
                    "bytes": len(p),
                    "byte_offset": offset,
                    "freq_mhz": freq_mhz,
                    "rate_msps": 16,
                    "gain_code": -1,
                    "pll_in_window": True,
                    "crc_ok": True,
                })
                offset += len(p)
            return {
                "freq_mhz": freq_mhz,
                "rate_msps": 16,
                "phase_mode": "fixed",
                "jitter_min_ms": 0.0,
                "jitter_max_ms": 0.0,
                "payload": b"".join(payloads),
                "bursts": bursts,
                "utc_clock_model": None,
                "final_device_state": {"rf_owner": "IDLE", "heap_int_min": 120_000, "rx_desc_drops": 0},
            }

        sessions_by_freq = {
            2402: _make_session(2402, 0, [ble_2402, awgn_8k, ble_2402, awgn_8k]),
            2404: _make_session(2404, 1, [awgn_8k, ble_2404, awgn_8k, awgn_8k]),
            2426: _make_session(2426, 2, [awgn_8k, awgn_8k, awgn_8k, awgn_8k]),
        }

        def _fake_run_capture_session(**kwargs: object) -> dict[str, object]:
            return sessions_by_freq[int(kwargs["freq_mhz"])]

        with (
            mock.patch.object(s3cap, "check_pyserial_available", return_value=(True, "mock")),
            mock.patch.object(s3cap, "run_capture_session", side_effect=_fake_run_capture_session),
        ):
            rep = rxdiag.run_receiver_diagnostics_suite(
                source="live", port="COM_MOCK", tests="WP2"
            )

        wp2 = rep["results"]["WP2"]
        self.assertEqual(wp2["status"], "PASS")
        scheds = {r["schedule"]: r for r in wp2["details"]["schedules"]}
        self.assertEqual(set(scheds.keys()), {"live_2402mhz", "live_2404mhz", "live_2426mhz"})
        self.assertEqual(scheds["live_2402mhz"]["valid_decodes"], 2)
        self.assertEqual(scheds["live_2404mhz"]["valid_decodes"], 1)
        self.assertEqual(scheds["live_2426mhz"]["valid_decodes"], 0)
        self.assertGreater(scheds["live_2402mhz"]["effective_valid_decodes_per_s"], 0.0)
        self.assertGreater(scheds["live_2404mhz"]["effective_valid_decodes_per_s"], 0.0)
        self.assertEqual(scheds["live_2426mhz"]["effective_valid_decodes_per_s"], 0.0)
        # Each session's wall time must stay ~0.062 s (NOT polluted by the 5 s inter-session gaps!).
        for row in scheds.values():
            self.assertLess(row["total_wall_time_s"], 0.1)
            self.assertGreater(row["total_wall_time_s"], 0.05)
        self.assertEqual(wp2["metrics"]["best_schedule_by_decodes_per_s"], "live_2402mhz")

    def test_live_r07_aggregates_multi_session_probes_with_min_span_guard(self) -> None:
        """Regression test: short <5 s live captures fall back cleanly to offset_only instead of noisy OLS slope."""
        rng = random.Random(505)
        awgn_8k = s3cap.pack_iq8_qneg(
            [(int(round(rng.gauss(0.0, 10.0))), int(round(rng.gauss(0.0, 10.0)))) for _ in range(8192)]
        )
        base_utc = 1_798_755_000.0

        def _make_short_cap(freq_mhz: int, idx: int) -> dict[str, object]:
            t0 = 100.0 + idx * 0.7  # total span across 3 sessions = 1.8 s < 5.0 s
            probes = [
                {
                    "source": "UINFO",
                    "device_time_s": t0,
                    "host_t0_utc_s": base_utc + t0 - 0.004,
                    "host_t1_utc_s": base_utc + t0 + 0.004,
                    "boot_id": "mock0002",
                },
                {
                    "source": "UINFO",
                    "device_time_s": t0 + 0.4,
                    "host_t0_utc_s": base_utc + t0 + 0.4 - 0.001,
                    "host_t1_utc_s": base_utc + t0 + 0.4 + 0.005,
                    "boot_id": "mock0002",
                },
            ]
            return {
                "freq_mhz": freq_mhz,
                "rate_msps": 16,
                "phase_mode": "fixed",
                "jitter_min_ms": 0.0,
                "jitter_max_ms": 0.0,
                "payload": awgn_8k,
                "bursts": [{
                    "seq": idx,
                    "ts_us": int((t0 + 0.1) * 1_000_000),
                    "capture_us": 512,
                    "gap_us": 0,
                    "samples": 8192,
                    "bytes": len(awgn_8k),
                    "byte_offset": 0,
                    "freq_mhz": freq_mhz,
                    "rate_msps": 16,
                    "gain_code": -1,
                    "pll_in_window": True,
                    "crc_ok": True,
                }],
                "utc_clock_model": {"probes": probes},
                "final_device_state": {"rf_owner": "IDLE", "heap_int_min": 120_000, "rx_desc_drops": 0},
            }

        caps = {2402: _make_short_cap(2402, 0), 2404: _make_short_cap(2404, 1), 2426: _make_short_cap(2426, 2)}
        with (
            mock.patch.object(s3cap, "check_pyserial_available", return_value=(True, "mock")),
            mock.patch.object(s3cap, "run_capture_session", side_effect=lambda **kw: caps[int(kw["freq_mhz"])]),
        ):
            rep = rxdiag.run_receiver_diagnostics_suite(source="live", port="COM_MOCK", tests="R07")

        r07 = rep["results"]["R07"]
        self.assertEqual(r07["status"], "PASS")
        self.assertEqual(r07["metrics"]["probe_count"], 6)
        self.assertEqual(r07["metrics"]["fit_mode"], "offset_only")
        self.assertEqual(r07["metrics"]["clock_drift_ppm"], 0.0)

    def test_d02_multi_source_ble_cfo_and_long_term_campaign_mock(self) -> None:
        pkts = [
            {"adva_hash": "aaa111222333", "t_s": 0.0, "channel_freq_mhz": 2402.0, "cfo_hz": -9600.0},
            {"adva_hash": "aaa111222333", "t_s": 100.0, "channel_freq_mhz": 2402.0, "cfo_hz": -9580.0},
            {"adva_hash": "aaa111222333", "t_s": 200.0, "channel_freq_mhz": 2402.0, "cfo_hz": -9560.0},
            {"adva_hash": "bbb111222333", "t_s": 50.0, "channel_freq_mhz": 2426.0, "cfo_hz": -10800.0},
            {"adva_hash": "ccc111222333", "t_s": 80.0, "channel_freq_mhz": 2480.0, "cfo_hz": -10000.0},
        ]
        model = rxdiag.estimate_multi_source_ble_cfo_model(pkts)
        self.assertEqual(model["emitter_count"], 3)
        self.assertEqual(model["repeated_emitter_count"], 1)
        self.assertAlmostEqual(model["emitters"][0]["drift_hz_s"], 0.2, places=3)
        self.assertIsNotNone(model["rx_xtal_offset_ppm_median"])
        self.assertEqual(len(model["rx_xtal_offset_ppm_ci95"]), 2)

        with tempfile.TemporaryDirectory(prefix="fg_d02_mock_") as tmp:
            out_d = Path(tmp) / "d02"
            rep = rxdiag.run_long_term_receiver_campaign(
                source="mock",
                out_dir=out_d,
                duration_s=43200.0,
                interval_s=60.0,
                max_cycles=2,
                ble_bursts_per_ch=2,
                sweep_bursts_per_band=2,
                samples=4096,
            )
            self.assertEqual(rep["cycles_completed"], 2)
            self.assertEqual(rep["requested_duration_s"], 43200.0)
            self.assertEqual(rep["usb_error_count"], 0)
            self.assertTrue((out_d / "long_term_rx_checkpoint.json").is_file())
            self.assertTrue((out_d / "long_term_rx_report.json").is_file())
            self.assertTrue((out_d / "long_term_rx_report.md").is_file())

            # Single-process lockfile prevents concurrent COM12 access in live mode.
            lock_p = out_d / ".com_owner.lock"
            lock_p.write_text('{"pid": 1}', encoding="utf-8")
            with self.assertRaises(RuntimeError):
                rxdiag.run_long_term_receiver_campaign(source="live", port="COM12", out_dir=out_d)
            lock_p.unlink()

    def test_d03_iq8_to_fsb1_and_cellular_crosscheck_skip_absent(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_d03_xc_") as tmp:
            rng = random.Random(42)
            iq_raw = s3cap.pack_iq8_qneg(
                [(int(round(rng.gauss(0.0, 8.0))), int(round(rng.gauss(0.0, 8.0)))) for _ in range(16380)]
            )
            iq_p = Path(tmp) / "cap.iq8"
            fsb_p = Path(tmp) / "cap.fsb1.bin"
            iq_p.write_bytes(iq_raw)
            conv = rxdiag.convert_iq8_to_fsb1(iq_p, fsb_p, center_freq_mhz=2140.0)
            self.assertEqual(conv["burst_count"], 1)
            self.assertTrue(fsb_p.is_file())
            self.assertTrue(fsb_p.read_bytes().startswith(b"F"))

            # Absent upstream skips cleanly without failing.
            sk = rxdiag.crosscheck_cellular_with_space_observatory(
                iq_p, 2140.0, upstream_dir=Path(tmp) / "nonexistent_upstream"
            )
            self.assertEqual(sk["status"], "skipped_upstream_absent")

    def test_robust_ble_theil_sen_outlier_resistance_and_d02_retry(self) -> None:
        # 1. Inject 2 sporadic +30 kHz demod outliers into an otherwise clean 20-packet drift track.
        pkts = []
        for k in range(20):
            t_s = float(k * 600)
            cfo = -30_000.0 - 0.02 * t_s
            if k in (4, 15):
                cfo += 32_000.0
            pkts.append({
                "adva_hash": "cleanoutlier1",
                "t_s": t_s,
                "channel_freq_mhz": 2402.0,
                "cfo_hz": cfo,
            })
        model = rxdiag.estimate_multi_source_ble_cfo_model(pkts)
        em = model["emitters"][0]
        self.assertGreater(em["residual_rmse_hz"], 4000.0)
        self.assertEqual(em["outlier_count"], 2)
        self.assertEqual(model["total_outlier_packets"], 2)
        self.assertAlmostEqual(em["robust_drift_hz_s"], -0.02, delta=0.05)
        self.assertLess(em["robust_residual_rmse_hz"], 50.0)
        self.assertLess(model["within_emitter_robust_residual_hz"], 50.0)

        # 2. Verify retry-after-recovery accounting in run_long_term_receiver_campaign.
        calls = {"n": 0}
        rec_calls = {"n": 0}

        def _flaky_cap(**kwargs: Any) -> dict[str, Any]:
            calls["n"] += 1
            if calls["n"] == 1:
                raise TimeoutError("simulated transient usb trunc")
            raw_b = s3cap.pack_iq8_qneg([(1, -1)] * 512)
            return {
                "freq_mhz": float(kwargs["freq_mhz"]),
                "rate_msps": 16,
                "payload": raw_b,
                "bursts": [{
                    "seq": 0, "byte_offset": 0, "bytes": len(raw_b), "samples": 512,
                    "rate_msps": 16, "freq_mhz": float(kwargs["freq_mhz"]),
                    "ts_us": 1000, "capture_us": 32, "gap_us": 0, "crc_ok": True,
                }],
                "utc_clock_model": {"probes": []},
                "final_device_state": {"rf_owner": "IDLE", "tx_armed": False, "heap_int_min": 120000, "rx_desc_drops": 0},
            }

        def _fake_recover(_port: str | None, transport: str = "usb_jtag") -> dict[str, Any]:
            rec_calls["n"] += 1
            return {"rf_owner": "IDLE", "tx_armed": False, "rf_uncertain": False, "idle_recovered": True, "transport": transport}

        with tempfile.TemporaryDirectory(prefix="fg_d02_retry_") as tmp:
            rep = rxdiag.run_long_term_receiver_campaign(
                source="mock",
                out_dir=Path(tmp) / "retry",
                max_cycles=1,
                ble_freqs_mhz=(),
                sweep_freqs_mhz=(2140,),
                sweep_bursts_per_band=1,
                samples=512,
                capture_fn=_flaky_cap,
                recover_fn=_fake_recover,
                max_retries_per_capture=1,
            )
            self.assertEqual(rep["usb_error_count"], 1)
            self.assertEqual(rep["usb_retries_attempted"], 1)
            self.assertEqual(rep["usb_retries_succeeded"], 1)
            self.assertEqual(rec_calls["n"], 1)
            self.assertTrue(rep["usb_errors"][0]["idle_recovered"])
            self.assertTrue(rep["usb_errors"][0]["recovered_via_retry"])
            self.assertEqual(rep["total_bursts"], 1)


if __name__ == "__main__":
    unittest.main()
