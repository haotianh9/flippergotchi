#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Comprehensive unit and end-to-end tests for Space Observatory P1 (SO-05..SO-08).

Covers:
- SO-05: CelesTrak OMM JSON (>5-digit NORAD IDs) + classic 3-line TLE + local
  disk caching & privacy URL guard + SatNOGS DB JSON transmitter catalog join +
  S3 SDR / Flipper CC1101 hardware capability filtering & regional verification +
  Vallado et al. (AIAA 2006-6753) SGP4 verification test vectors.
- SO-06: Per-burst discontinuous IQ8 frequency extraction, multi-track
  association, pre-pass BackgroundSignalModel (stationary terrestrial & internal
  spurs), and Doppler-aligned weak-signal non-coherent integration (~sqrt(N)
  radiometer SNR gain).
- SO-07: Hardened sky_ephemeris.attribute_signal_to_pass (calibration model,
  reject_stale_tle=True default, single-epoch strictly candidate_only, exact
  D_s(t) profile) + constrained multi-model chi^2_s/BIC satellite attribution
  (exact bounded (b0, b1) WLS, simultaneous passes, terrestrial/drift/spur/stale
  rejection, bounded false-attribution prevention).
- SO-08: Automated satellite pass planner & observatory runner across S3 SDR
  (COM12) and Flipper CC1101 (COM5) in mock and replay modes with complete
  no-signal evidence and JSON + Markdown reports.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import math
import random
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for _sub in (ROOT / "analysis", ROOT / "tools"):
    if str(_sub) not in sys.path:
        sys.path.insert(0, str(_sub))

import auto_satellite_observatory as satobs  # noqa: E402
import satellite_catalog as satcat  # noqa: E402
import satellite_signal_tracking as sattrk  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402
import sky_ephemeris as sky  # noqa: E402


class TestSO05CatalogAndValladoSGP4(unittest.TestCase):
    """SO-05: OMM JSON, TLE, SatNOGS join, capability filtering, caching & Vallado SGP4."""

    def test_omm_json_gt5_digit_norad_and_alpha5_tle_roundtrip(self) -> None:
        # 1. Alpha-5 encode/decode round-trip for 5-digit and >5-digit NORAD IDs.
        for nid in (5, 25544, 99999, 100000, 270001, 339999):
            code = sky.encode_norad_alpha5(nid)
            self.assertEqual(len(code), 5)
            self.assertEqual(sky.decode_norad_alpha5(code), nid)

        # 2. OMM JSON with both 6-digit Alpha-5 (270001) and 7-digit (1000042) NORAD IDs.
        omm_payload = [
            {
                "OBJECT_NAME": "ALPHA5-SBAND",
                "OBJECT_ID": "2026-201A",
                "EPOCH": "2026-12-26T12:00:00.000000",
                "MEAN_MOTION": 15.1850,
                "ECCENTRICITY": 0.0008,
                "INCLINATION": 97.52,
                "RA_OF_ASC_NODE": 142.3,
                "ARG_OF_PERICENTER": 88.0,
                "MEAN_ANOMALY": 272.0,
                "CLASSIFICATION_TYPE": "U",
                "NORAD_CAT_ID": 270001,
                "REV_AT_EPOCH": 4200,
                "BSTAR": 0.00015,
                "MEAN_MOTION_DOT": 0.000012,
                "MEAN_MOTION_DDOT": 0.0,
            },
            {
                "OBJECT_NAME": "OMM-7DIGIT-LEO",
                "OBJECT_ID": "2026-999A",
                "EPOCH": "2026-12-26T12:00:00.500000",
                "MEAN_MOTION": 15.05,
                "ECCENTRICITY": 0.0012,
                "INCLINATION": 53.2,
                "RA_OF_ASC_NODE": 90.0,
                "ARG_OF_PERICENTER": 45.0,
                "MEAN_ANOMALY": 315.0,
                "CLASSIFICATION_TYPE": "U",
                "NORAD_CAT_ID": 1000042,
                "REV_AT_EPOCH": 150,
                "BSTAR": 0.0001,
                "MEAN_MOTION_DOT": 0.000005,
                "MEAN_MOTION_DDOT": 0.0,
            },
        ]
        elems = sky.parse_omm_json(json.dumps(omm_payload))
        self.assertEqual(len(elems), 2)
        self.assertEqual(elems[0].norad_id, 270001)
        self.assertEqual(elems[0].source_format, "omm_json")
        self.assertEqual(elems[1].norad_id, 1000042)
        self.assertEqual(elems[1].epoch_utc.microsecond, 500000)

        # Alpha-5 synthesized TLE lines for 270001 parse back cleanly with checksum check.
        reparsed = sky.parse_tle(elems[0].line1, elems[0].line2, name=elems[0].name, verify_checksum=True)
        self.assertEqual(reparsed.norad_id, 270001)

        # SGP4 propagates BOTH 6-digit and 7-digit OMM elements cleanly without collision.
        t_eval = elems[0].epoch_utc + dt.timedelta(minutes=45)
        r0, v0 = sky.propagate_sgp4_eci(elems[0], t_eval)
        r1, v1 = sky.propagate_sgp4_eci(elems[1], t_eval)
        self.assertGreater(math.sqrt(sum(c * c for c in r0)), sky.R_EARTH_EQ_KM + 300.0)
        self.assertGreater(math.sqrt(sum(c * c for c in r1)), sky.R_EARTH_EQ_KM + 300.0)
        self.assertNotEqual(r0, r1)

    def test_disk_cache_metadata_ttl_and_privacy_url_guard(self) -> None:
        # Privacy guard rejects observer coordinates or raw uploads in URLs.
        for bad_url in (
            "https://celestrak.org/NORAD/elements/gp.php?lat=43.2965&lon=5.3698",
            "https://db.satnogs.org/api/transmitters/?obs_lat=43.3",
            "http://celestrak.org/NORAD/elements/gp.php?GROUP=amateur&FORMAT=json",
            "https://user:pass@example.invalid/gp.php",
        ):
            with self.assertRaises(ValueError, msg=f"failed to reject unsafe URL {bad_url!r}"):
                satcat.validate_public_catalog_url(bad_url)

        self.assertEqual(
            satcat.validate_public_catalog_url(satcat.DEFAULT_CELESTRAK_OMM_URL),
            satcat.DEFAULT_CELESTRAK_OMM_URL,
        )

        # Disk cache lifecycle: mock live fetch -> hit cache without re-fetching -> expire -> fallback.
        with tempfile.TemporaryDirectory(prefix="fg_satcat_cache_") as tmp:
            t0 = dt.datetime(2026, 12, 26, 14, 0, 0, tzinfo=dt.timezone.utc)
            demo_json = json.dumps(satcat.get_offline_demo_omm_records(ref_utc=t0))
            fetch_calls = 0

            def _mock_fetch(url: str) -> str:
                nonlocal fetch_calls
                fetch_calls += 1
                return demo_json

            # First load fetches & populates cache with metadata.
            r1 = satcat.load_orbital_catalog(
                cache_dir=tmp,
                cache_ttl_s=3600,
                allow_network=True,
                ref_utc=t0,
                fetcher=_mock_fetch,
            )
            self.assertEqual(fetch_calls, 1)
            self.assertEqual(r1["metadata"]["source_kind"], "live_fetch")
            for key in ("source_url", "fetched_at_utc", "epoch_utc", "cache_ttl_s"):
                self.assertIn(key, r1["metadata"])
                self.assertIsNotNone(r1["metadata"][key])

            # Second load within TTL MUST reuse disk cache with 0 network calls.
            r2 = satcat.load_orbital_catalog(
                cache_dir=tmp,
                cache_ttl_s=3600,
                allow_network=True,
                ref_utc=t0 + dt.timedelta(minutes=30),
                fetcher=_mock_fetch,
            )
            self.assertEqual(fetch_calls, 1)
            self.assertTrue(r2["metadata"]["cache_hit"])
            self.assertEqual(r2["metadata"]["source_kind"], "disk_cache")

            # Classic 3-line TLE file loading.
            tle_cat = sky.get_builtin_catalog()[:2]
            tle_path = Path(tmp) / "sample.tle"
            tle_path.write_text(
                "\n".join(f"{s.name}\n{s.line1}\n{s.line2}" for s in tle_cat) + "\n",
                encoding="utf-8",
            )
            r_tle = satcat.load_orbital_catalog(tle_file=tle_path, ref_utc=t0)
            self.assertEqual(r_tle["metadata"]["source_format"], "tle")
            self.assertEqual(len(r_tle["elements"]), 2)

            # SatNOGS transmitter cache round-trip.
            tx_json = json.dumps(satcat.get_offline_demo_satnogs_records())
            tx_calls = 0

            def _mock_tx_fetch(url: str) -> str:
                nonlocal tx_calls
                tx_calls += 1
                return tx_json

            t_r1 = satcat.load_transmitter_catalog(
                cache_dir=tmp,
                cache_ttl_s=7200,
                allow_network=True,
                ref_utc=t0,
                fetcher=_mock_tx_fetch,
            )
            t_r2 = satcat.load_transmitter_catalog(
                cache_dir=tmp,
                cache_ttl_s=7200,
                allow_network=True,
                ref_utc=t0 + dt.timedelta(minutes=10),
                fetcher=_mock_tx_fetch,
            )
            self.assertEqual(tx_calls, 1)
            self.assertTrue(t_r2["metadata"]["cache_hit"])
            self.assertEqual(len(t_r1["transmitters"]), len(t_r2["transmitters"]))

    def test_satnogs_join_hardware_capability_filter_and_d2c_verification(self) -> None:
        orb = satcat.load_orbital_catalog(allow_network=False)
        txs = satcat.load_transmitter_catalog(allow_network=False)
        # Add an inactive transmitter and an out-of-band 433.92 MHz transmitter to verify filtering.
        extra_txs = list(txs["transmitters"]) + satcat.parse_satnogs_transmitters([
            {
                "uuid": "tx-inactive-27607",
                "norad_cat_id": 27607,
                "description": "Retired Beacon",
                "alive": False,
                "status": "inactive",
                "downlink_low": 436_500_000,
                "downlink_high": 436_500_000,
                "mode": "CW",
                "baud": None,
            },
            {
                "uuid": "tx-orphan-888888",
                "norad_cat_id": 888888,
                "description": "Orphan TX",
                "alive": True,
                "status": "active",
                "downlink_low": 2_250_000_000,
                "downlink_high": 2_250_000_000,
                "mode": "BPSK",
                "baud": 9600,
            },
        ])
        joined = satcat.join_orbital_and_transmitter_catalogs(orb["elements"], extra_txs)
        self.assertIn(888888, joined["unmatched_transmitter_norad_ids"])

        filt = satcat.filter_observable_targets(
            joined["targets"],
            require_alive=True,
            require_verified=False,
            observer_region="EU_Marseille",
        )
        # S3 SDR (1842-2700 MHz) & Flipper CC1101 (400-406 & 435-438 MHz) both populated.
        self.assertGreaterEqual(filt["by_receiver"].get("s3_sdr", 0), 2)
        self.assertGreaterEqual(filt["by_receiver"].get("flipper_cc1101", 0), 3)

        # Out-of-band VHF (NOAA-19 137.1 MHz, ISS 145.8 MHz) and inactive TX are filtered out.
        reasons_by_uuid = {
            f.get("transmitter_uuid"): f["reason"] for f in filt["filtered_out"]
        }
        self.assertEqual(reasons_by_uuid.get("demo-tx-noaa19-137100"), "out_of_hardware_band")
        self.assertEqual(reasons_by_uuid.get("demo-tx-iss-145800"), "out_of_hardware_band")
        self.assertEqual(reasons_by_uuid.get("tx-inactive-27607"), "transmitter_inactive")

        # US 1992.5 MHz D2C MUST NOT be assumed live in Marseille!
        d2c_entries = [item for item in filt["observable"] if item["norad_id"] == 99540]
        self.assertEqual(len(d2c_entries), 1)
        self.assertFalse(d2c_entries[0]["verification"]["verified_live_for_observer"])
        self.assertEqual(d2c_entries[0]["verification"]["verification_status"], "unverified_in_region")

        # With require_verified=True, unverified US 1992.5 MHz D2C is excluded.
        filt_strict = satcat.filter_observable_targets(
            joined["targets"],
            require_alive=True,
            require_verified=True,
            observer_region="EU_Marseille",
        )
        self.assertFalse(any(item["norad_id"] == 99540 for item in filt_strict["observable"]))

        # Even if a raw SatNOGS record omits verification_status on 1992.5 MHz, Marseille assessment stays unverified!
        raw_d2c = satcat.parse_satnogs_transmitter_record({
            "norad_cat_id": 99541,
            "description": "Unverified 1992.5 MHz D2C",
            "alive": True,
            "status": "active",
            "downlink_low": 1_992_500_000,
            "downlink_high": 1_992_500_000,
            "mode": "OFDM",
            "baud": None,
        })
        ver_marseille = satcat.assess_transmitter_verification(raw_d2c, observer_region="EU_Marseille")
        self.assertFalse(ver_marseille["verified_live_for_observer"])
        self.assertEqual(ver_marseille["verification_status"], "unverified_in_region")

    def test_vallado_aiaa_2006_6753_sgp4_verification(self) -> None:
        res = satcat.verify_vallado_sgp4_vectors()
        self.assertTrue(res["passed"], msg=json.dumps(res, indent=2))
        self.assertEqual(res["satellites_tested"], [5, 28057, 28872])
        self.assertGreaterEqual(res["vector_count"], 8)
        # Sub-millimeter position & sub-mm/s velocity agreement with Vallado tcppver.out (WGS-72).
        self.assertLess(res["overall"]["pos_rms_mm"], 0.1)
        self.assertLess(res["overall"]["pos_max_mm"], 0.1)
        self.assertLess(res["overall"]["vel_rms_mm_s"], 0.01)
        self.assertLess(res["overall"]["vel_max_mm_s"], 0.01)

        # Verify both isimp=False (00005, 28057) and isimp=True (28872) branches were validated.
        isimp_by_id = {s["norad_id"]: s["isimp"] for s in res["per_satellite"]}
        self.assertFalse(isimp_by_id[5])
        self.assertFalse(isimp_by_id[28057])
        self.assertTrue(isimp_by_id[28872])

        # Selftest passes cleanly.
        self.assertTrue(satcat.run_selftest()["passed"])


class TestSO06TrackingBackgroundAndWeakSignalIntegration(unittest.TestCase):
    """SO-06: Per-burst extraction, track association, BackgroundSignalModel & Doppler integration."""

    @classmethod
    def setUpClass(cls) -> None:
        orb = satcat.get_offline_demo_orbital_catalog()
        cls.sband_sat = [s for s in orb if s.norad_id == 270001][0]
        t0 = cls.sband_sat.epoch_utc + dt.timedelta(hours=4.0)
        pred = sky.predict_passes(
            [cls.sband_sat],
            start_utc=t0,
            hours=24.0,
            min_elevation_deg=20.0,
            freq_mhz_override=2265.0,
            propagator="sgp4",
        )
        cls.sample_pass = [p for p in pred["passes"] if p["duration_s"] > 300.0][0]
        cls.aos = sky._parse_utc_timestamp(cls.sample_pass["aos_utc"])
        cls.los = sky._parse_utc_timestamp(cls.sample_pass["los_utc"])
        cls.dur = (cls.los - cls.aos).total_seconds()

    def _dop(self, t: dt.datetime) -> float:
        it = sky._interpolate_pass_at_time(self.sample_pass, t)
        assert it is not None
        return float(it["doppler_hz"])

    def test_burst_extraction_track_association_and_background_model(self) -> None:
        fc = 2_265_000_000.0
        fs = 256_000.0
        spur_f = fc + 52_000.0
        terr_f = fc - 44_000.0

        # Pre-pass baseline bursts: stationary terrestrial carrier + internal receiver spur.
        pre_times = [self.aos - dt.timedelta(seconds=110 - 15 * i) for i in range(6)]
        pre_bursts = sattrk.synthesize_doppler_burst_sequence(
            burst_times_utc=pre_times,
            sample_rate_hz=fs,
            center_freq_hz=fc,
            samples_per_burst=1024,
            noise_sigma=8.0,
            stationary_tones=((spur_f, 12.0), (terr_f, 10.0)),
            quantize_iq8=True,
            seed=101,
        )
        bg = sattrk.BackgroundSignalModel.fit_from_bursts(
            pre_bursts,
            sample_rate_hz=fs,
            center_freq_hz=fc,
            burst_times_utc=pre_times,
            fft_size=1024,
            known_spur_freqs_hz=(spur_f,),
        )
        self.assertGreaterEqual(len(bg.carriers), 2)
        m_spur = bg.match_frequency(spur_f, slope_hz_s=0.0)
        m_terr = bg.match_frequency(terr_f, slope_hz_s=0.0)
        self.assertTrue(m_spur["matched"])
        self.assertEqual(m_spur["kind"], "internal_spur")
        self.assertTrue(m_terr["matched"])
        self.assertEqual(m_terr["kind"], "stationary_terrestrial")

        # JSON serialization round-trip of BackgroundSignalModel.
        bg_rt = sattrk.BackgroundSignalModel.from_dict(bg.to_dict())
        self.assertEqual(len(bg_rt.carriers), len(bg.carriers))

        # In-pass bursts: satellite Doppler track + background spur & terrestrial carrier.
        in_times = [self.aos + dt.timedelta(seconds=self.dur * (0.20 + 0.60 * k / 9.0)) for k in range(10)]
        in_bursts = sattrk.synthesize_doppler_burst_sequence(
            burst_times_utc=in_times,
            sample_rate_hz=fs,
            center_freq_hz=fc,
            samples_per_burst=1024,
            signal_rest_freq_hz=fc,
            doppler_fn=self._dop,
            signal_amplitude=11.0,
            rx_offset_b0_hz=350.0,
            noise_sigma=8.0,
            stationary_tones=((spur_f, 12.0), (terr_f, 10.0)),
            quantize_iq8=True,
            seed=102,
        )
        meas = sattrk.extract_burst_frequency_measurements(
            in_bursts,
            sample_rate_hz=fs,
            center_freq_hz=fc,
            burst_times_utc=in_times,
            fft_size=1024,
            min_snr_db=6.0,
        )
        self.assertGreaterEqual(len(meas), 24)
        tracks = sattrk.associate_frequency_tracks(meas, min_points=5)
        self.assertGreaterEqual(len(tracks), 3)

        # Exactly one track has strong negative Doppler sweep (the satellite) and is NOT background.
        moving_tracks = [t for t in tracks if t.freq_span_hz > 5_000.0]
        self.assertEqual(len(moving_tracks), 1)
        self.assertFalse(bg.classify_track(moving_tracks[0])["matched"])

    def test_doppler_aligned_weak_signal_integration_sqrt_n_gain(self) -> None:
        fc = 2_265_000_000.0
        fs = 256_000.0
        rest_f = fc + 28_000.0

        # Weak signal undetectable in individual bursts (amp=0.72, noise_sigma=14.0 -> single-burst z ~ 1.3).
        times_64 = [self.aos + dt.timedelta(seconds=self.dur * (0.12 + 0.76 * k / 63.0)) for k in range(64)]
        bursts_64 = sattrk.synthesize_doppler_burst_sequence(
            burst_times_utc=times_64,
            sample_rate_hz=fs,
            center_freq_hz=fc,
            samples_per_burst=1024,
            signal_rest_freq_hz=rest_f,
            doppler_fn=self._dop,
            signal_amplitude=0.72,
            noise_sigma=14.0,
            quantize_iq8=True,
            seed=707,
        )

        # Compare N=16 vs N=64 to verify ~sqrt(N) radiometer scaling (sqrt(64)/sqrt(16) = 2.0).
        res_16 = sattrk.integrate_along_doppler_curve(
            bursts_64[:16],
            sample_rate_hz=fs,
            center_freq_hz=fc,
            doppler_curve=self.sample_pass,
            burst_times_utc=times_64[:16],
            fft_size=1024,
            shift_mode="iq_mix",
            z_threshold=6.0,
        )
        res_64 = sattrk.integrate_along_doppler_curve(
            bursts_64,
            sample_rate_hz=fs,
            center_freq_hz=fc,
            doppler_curve=self.sample_pass,
            burst_times_utc=times_64,
            fft_size=1024,
            shift_mode="iq_mix",
            z_threshold=6.0,
        )

        # Undetectable in single bursts, decisively detected after N=64 Doppler alignment!
        self.assertLessEqual(res_64["single_burst_detected_count"], 3)
        self.assertLess(res_64["single_burst_target_z_median"], 3.0)
        self.assertTrue(res_64["detected"], msg=json.dumps({k: v for k, v in res_64.items() if not isinstance(v, list)}, indent=2))
        self.assertGreater(res_64["aligned_z_score"], 9.0)
        self.assertAlmostEqual(res_64["aligned_peak_rest_freq_hz"], rest_f, delta=500.0)
        # Beats unaligned non-coherent average decisively (unaligned smears signal across Doppler span!).
        self.assertGreater(res_64["aligned_z_score"], res_64["unaligned_z_score"] * 2.5)
        # Radiometer noise std drops by ~sqrt(N): sqrt(64) = 8.0.
        self.assertGreater(res_64["noise_std_reduction_ratio"], 5.5)
        self.assertLess(res_64["noise_std_reduction_ratio"], 11.0)
        # SNR gain scales ~sqrt(N) from N=16 to N=64.
        self.assertGreater(res_64["aligned_z_score"], res_16["aligned_z_score"] * 1.45)

        # Also verify psd_interp shift mode recovers the weak signal cleanly.
        res_psd = sattrk.integrate_along_doppler_curve(
            bursts_64,
            sample_rate_hz=fs,
            center_freq_hz=fc,
            doppler_curve=self.sample_pass,
            burst_times_utc=times_64,
            fft_size=1024,
            shift_mode="psd_interp",
            z_threshold=6.0,
        )
        self.assertTrue(res_psd["detected"])
        self.assertAlmostEqual(res_psd["aligned_peak_rest_freq_hz"], rest_f, delta=600.0)

        # Negative control: pure AWGN (zero signal) must NOT trigger detection.
        awgn_64 = sattrk.synthesize_doppler_burst_sequence(
            burst_times_utc=times_64,
            sample_rate_hz=fs,
            center_freq_hz=fc,
            samples_per_burst=1024,
            signal_amplitude=0.0,
            noise_sigma=14.0,
            quantize_iq8=True,
            seed=708,
        )
        res_noise = sattrk.integrate_along_doppler_curve(
            awgn_64,
            sample_rate_hz=fs,
            center_freq_hz=fc,
            doppler_curve=self.sample_pass,
            burst_times_utc=times_64,
            fft_size=1024,
            z_threshold=6.0,
        )
        self.assertFalse(res_noise["detected"])


class TestSO07ConstrainedMultiModelAttribution(unittest.TestCase):
    """SO-07: Hardened sky_ephemeris attribution + exact bounded chi^2_s multi-model attribution."""

    @classmethod
    def setUpClass(cls) -> None:
        # Build two distinct LEO satellites with simultaneous visible passes over Marseille at 2265 MHz.
        t_ep = dt.datetime(2026, 12, 26, 12, 0, 0, tzinfo=dt.timezone.utc)
        sat_a = sky.parse_omm_record(
            {
                "OBJECT_NAME": "SAT-ALPHA-2265",
                "OBJECT_ID": "2026-301A",
                "EPOCH": t_ep.strftime("%Y-%m-%dT%H:%M:%S.000000"),
                "MEAN_MOTION": 15.185,
                "ECCENTRICITY": 0.0008,
                "INCLINATION": 97.52,
                "RA_OF_ASC_NODE": 142.3,
                "ARG_OF_PERICENTER": 88.0,
                "MEAN_ANOMALY": 272.0,
                "NORAD_CAT_ID": 270001,
                "BSTAR": 0.00015,
            },
            nominal_freq_mhz=2265.0,
        )
        pred_a = sky.predict_passes(
            [sat_a],
            start_utc=t_ep + dt.timedelta(hours=4.0),
            hours=24.0,
            min_elevation_deg=25.0,
            propagator="sgp4",
        )
        cls.pass_a = [p for p in pred_a["passes"] if p["duration_s"] > 350.0][0]
        cls.tca_a = sky._parse_utc_timestamp(cls.pass_a["tca_utc"])
        cls.aos_a = sky._parse_utc_timestamp(cls.pass_a["aos_utc"])
        cls.los_a = sky._parse_utc_timestamp(cls.pass_a["los_utc"])
        cls.sat_a = sat_a

        # Create a second simultaneous competing pass (SAT-BETA) overlapping pass_a with
        # a distinct Doppler trajectory (shifted TCA by +90 s & scaled Doppler amplitude).
        tr_b: list[dict[str, Any]] = []
        for pt in cls.pass_a["track"]:
            t_off = float(pt["t_offset_s"])
            # Distinct Doppler curve (different orbital inclination / slant geometry).
            d_b = float(pt["doppler_hz"]) * 0.65 - 12_000.0
            tr_b.append({
                **pt,
                "doppler_hz": round(d_b, 3),
                "el_deg": max(5.0, float(pt["el_deg"]) * 0.8),
            })
        cls.pass_b = {
            **cls.pass_a,
            "pass_id": "270002-simul",
            "satellite": "SAT-BETA-2265",
            "norad_id": 270002,
            "track": tr_b,
        }

    def _track_from_pass(
        self,
        pass_obj: dict[str, Any],
        *,
        n_pts: int = 16,
        b0_hz: float = 0.0,
        b1_hz_s: float = 0.0,
        sigma_f_hz: float = 120.0,
        noise_seed: int = 42,
    ) -> sattrk.FrequencyTrack:
        import random
        rng = random.Random(noise_seed)
        aos = sky._parse_utc_timestamp(pass_obj["aos_utc"])
        los = sky._parse_utc_timestamp(pass_obj["los_utc"])
        dur = (los - aos).total_seconds()
        f0 = float(pass_obj["freq_mhz"]) * 1_000_000.0
        meas: list[sattrk.BurstFrequencyMeasurement] = []
        t0 = aos + dt.timedelta(seconds=0.12 * dur)
        for i in range(n_pts):
            t_i = aos + dt.timedelta(seconds=dur * (0.12 + 0.76 * i / max(1, n_pts - 1)))
            it = sky._interpolate_pass_at_time(pass_obj, t_i)
            assert it is not None
            tau = (t_i - t0).total_seconds()
            f_obs = f0 + float(it["doppler_hz"]) + b0_hz + b1_hz_s * tau + rng.gauss(0.0, sigma_f_hz * 0.5)
            meas.append(
                sattrk.BurstFrequencyMeasurement(
                    burst_idx=i,
                    t_utc=t_i,
                    t_epoch_s=t_i.timestamp(),
                    f_obs_hz=f_obs,
                    sigma_f_hz=sigma_f_hz,
                    snr_db=14.0,
                    bw_hz=500.0,
                    center_freq_hz=f0,
                )
            )
        return sattrk.FrequencyTrack("syn-track", tuple(meas))

    def test_exact_bounded_wls_matches_dense_grid_search(self) -> None:
        taus = [0.0, 20.0, 40.0, 60.0, 80.0, 100.0]
        # True offset b0=4500 Hz, drift b1=8 Hz/s -> exceeds bounds B0=2000, B1=2!
        res = [4500.0 + 8.0 * t + (50.0 if i % 2 == 0 else -50.0) for i, t in enumerate(taus)]
        sigs = [100.0] * len(taus)
        fit = sattrk.solve_bounded_linear_wls(taus, res, sigs, b0_bound=2000.0, b1_bound=2.0)
        self.assertTrue(fit["hit_b0_bound"])
        self.assertTrue(fit["hit_b1_bound"])
        self.assertAlmostEqual(fit["b0_hz"], 2000.0, places=6)
        self.assertAlmostEqual(fit["b1_hz_s"], 2.0, places=6)

        # Verify against dense brute-force 2D grid over [-2000, 2000] x [-2, 2].
        best_grid = float("inf")
        for ib0 in range(-20, 21):
            b0 = ib0 * 100.0
            for ib1 in range(-20, 21):
                b1 = ib1 * 0.1
                chi2 = sum(((r - b0 - b1 * t) / s) ** 2 for t, r, s in zip(taus, res, sigs))
                if chi2 < best_grid:
                    best_grid = chi2
        self.assertLessEqual(fit["chi2"], best_grid + 1e-9)

    def test_hardened_sky_ephemeris_attribute_signal_to_pass(self) -> None:
        tr = self.pass_a["track"]
        pt = tr[len(tr) // 4]

        # 1. Default rx_xtal_uncertainty_hz=None uses carrier-dependent calibration model (NOT 2500 Hz!).
        cal_default = sky.attribute_signal_to_pass(
            self.pass_a["freq_mhz"],
            pt["doppler_hz"],
            pt["t_utc"],
            [self.pass_a],
        )
        expected_b0 = sky.DEFAULT_RX_CALIBRATION_MODEL.offset_bound_hz(self.pass_a["freq_mhz"])
        self.assertAlmostEqual(cal_default["input"]["rx_xtal_uncertainty_hz"], expected_b0, places=1)
        self.assertNotAlmostEqual(cal_default["input"]["rx_xtal_uncertainty_hz"], 2500.0, places=0)

        # 2. Single-epoch CFO with tight uncertainty MUST be strictly candidate_only (NEVER confirmed!).
        single = sky.attribute_signal_to_pass(
            self.pass_a["freq_mhz"],
            pt["doppler_hz"],
            pt["t_utc"],
            [self.pass_a],
            rx_xtal_uncertainty_hz=500.0,
        )
        self.assertFalse(single["attributed"])
        self.assertFalse(single["confirmed"])
        self.assertEqual(single["attribution_status"], "candidate_only")
        self.assertEqual(single["verdict"], "candidate_only")
        self.assertEqual(single["confidence"], "candidate_only")
        self.assertIsNone(single["matched_pass"])
        self.assertIsNotNone(single["candidate_pass"])

        # 3. Default reject_stale_tle=True rejects stale TLEs (> 72 h) automatically!
        stale_pred = sky.predict_passes(
            [self.sat_a],
            start_utc=self.sat_a.epoch_utc + dt.timedelta(hours=96.0),
            hours=24.0,
            min_elevation_deg=15.0,
            propagator="sgp4",
        )
        sp0 = stale_pred["passes"][0]
        strk = sp0["track"]
        i_mid = max(2, len(strk) // 4)
        dt_s = max(1.0, float(strk[i_mid + 1]["t_offset_s"]) - float(strk[i_mid - 1]["t_offset_s"]))
        r_stale = (float(strk[i_mid + 1]["doppler_hz"]) - float(strk[i_mid - 1]["doppler_hz"])) / dt_s
        stale_res = sky.attribute_signal_to_pass(
            sp0["freq_mhz"],
            strk[i_mid]["doppler_hz"],
            strk[i_mid]["t_utc"],
            [sp0],
            rx_xtal_uncertainty_hz=1500.0,
            observed_doppler_rate_hz_s=r_stale,
        )
        self.assertFalse(stale_res["attributed"])
        self.assertIn("stale_tle_rejected", stale_res["rejection_reasons"])

        # 4. Exact D_s(t) profile works even on a synthetic pass segment with POSITIVE dD_s/dt
        #    (proving we do NOT hardcode an assumption that Doppler rate is always negative!).
        t_pos0 = dt.datetime(2026, 12, 26, 16, 0, 0, tzinfo=dt.timezone.utc)
        pos_rate_pass = {
            "pass_id": "ecc-pos-rate-test",
            "satellite": "ELLIPTICAL-POS-RATE-DEMO",
            "norad_id": 99901,
            "freq_mhz": 2265.0,
            "aos_utc": t_pos0.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "los_utc": (t_pos0 + dt.timedelta(seconds=300)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "doppler_span_hz": 6000.0,
            "tle_staleness_status": "fresh",
            "track": [
                {
                    "t_utc": (t_pos0 + dt.timedelta(seconds=30 * k)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "t_offset_s": float(30 * k),
                    "el_deg": 25.0 + 2.0 * k,
                    "az_deg": 120.0 + k,
                    "range_km": 1200.0 - 10.0 * k,
                    "range_rate_m_s": -2000.0 - 100.0 * k,
                    "doppler_hz": 10000.0 + 600.0 * k,  # +20 Hz/s positive slope!
                }
                for k in range(11)
            ],
        }
        pos_rate_res = sky.attribute_signal_to_pass(
            2265.0,
            13000.0,
            (t_pos0 + dt.timedelta(seconds=150)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            [pos_rate_pass],
            rx_xtal_uncertainty_hz=1500.0,
            observed_doppler_rate_hz_s=+20.0,
        )
        self.assertTrue(pos_rate_res["attributed"], msg=json.dumps(pos_rate_res, indent=2))
        self.assertTrue(pos_rate_res["confirmed"])

    def test_multi_model_chi2_correct_selection_null_rejection_and_bounded_guard(self) -> None:
        cal = sky.ReceiverCalibrationModel(
            name="calibrated_test",
            ppm_uncertainty=2.0,
            fixed_offset_uncertainty_hz=500.0,
            drift_bound_hz_s=1.5,
            calibrated=True,
        )
        f0 = 2_265_000_000.0
        spur_hz = f0 + 40_000.0
        bg = sattrk.BackgroundSignalModel(
            carriers=(),
            known_spur_freqs_hz=(spur_hz,),
            center_freq_hz=f0,
        )

        # 1. Correct satellite selection among simultaneous passes (SAT-ALPHA vs SAT-BETA).
        trk_alpha = self._track_from_pass(self.pass_a, n_pts=16, b0_hz=900.0, b1_hz_s=0.25, sigma_f_hz=120.0)
        res_ok = sattrk.evaluate_satellite_attribution_models(
            trk_alpha,
            [self.pass_a, self.pass_b],
            rx_cal_bounds=cal,
            background_model=bg,
        )
        self.assertTrue(res_ok["confirmed"], msg=json.dumps(res_ok, indent=2))
        self.assertEqual(res_ok["verdict"], "confirmed_satellite_attribution")
        self.assertEqual(res_ok["matched_pass"]["norad_id"], 270001)
        self.assertGreater(res_ok["delta_bic_vs_null"], 10.0)
        self.assertGreater(res_ok["delta_bic_vs_runner_up"], 10.0)

        # 2. Stationary terrestrial carrier rejected!
        dur = (self.los_a - self.aos_a).total_seconds()
        terr_pts = [
            sattrk.BurstFrequencyMeasurement(
                burst_idx=i,
                t_utc=self.aos_a + dt.timedelta(seconds=dur * (0.15 + 0.70 * i / 11.0)),
                t_epoch_s=(self.aos_a + dt.timedelta(seconds=dur * (0.15 + 0.70 * i / 11.0))).timestamp(),
                f_obs_hz=f0 + 3_500.0,
                sigma_f_hz=120.0,
                snr_db=15.0,
                bw_hz=500.0,
                center_freq_hz=f0,
            )
            for i in range(12)
        ]
        res_terr = sattrk.evaluate_satellite_attribution_models(
            sattrk.FrequencyTrack("terr", tuple(terr_pts)),
            [self.pass_a, self.pass_b],
            rx_cal_bounds=cal,
            background_model=bg,
        )
        self.assertFalse(res_terr["confirmed"])
        self.assertEqual(res_terr["verdict"], "rejected_stationary_terrestrial")

        # 3. Linear drifting oscillator rejected (no S-curve Doppler inflection)!
        t_start = terr_pts[0].t_epoch_s
        drift_pts = [
            sattrk.BurstFrequencyMeasurement(
                burst_idx=i,
                t_utc=p.t_utc,
                t_epoch_s=p.t_epoch_s,
                f_obs_hz=f0 + 18_000.0 - 95.0 * (p.t_epoch_s - t_start),
                sigma_f_hz=120.0,
                snr_db=15.0,
                bw_hz=500.0,
                center_freq_hz=f0,
            )
            for i, p in enumerate(terr_pts)
        ]
        res_drift = sattrk.evaluate_satellite_attribution_models(
            sattrk.FrequencyTrack("drift", tuple(drift_pts)),
            [self.pass_a, self.pass_b],
            rx_cal_bounds=cal,
            background_model=bg,
        )
        self.assertFalse(res_drift["confirmed"])
        self.assertEqual(res_drift["verdict"], "rejected_linear_drift")

        # 4. Known internal receiver spur rejected cleanly as internal_spur!
        spur_pts = [
            sattrk.BurstFrequencyMeasurement(
                burst_idx=i,
                t_utc=p.t_utc,
                t_epoch_s=p.t_epoch_s,
                f_obs_hz=spur_hz + (15.0 if i % 2 == 0 else -15.0),
                sigma_f_hz=120.0,
                snr_db=20.0,
                bw_hz=250.0,
                center_freq_hz=f0,
            )
            for i, p in enumerate(terr_pts)
        ]
        res_spur = sattrk.evaluate_satellite_attribution_models(
            sattrk.FrequencyTrack("spur", tuple(spur_pts)),
            [self.pass_a, self.pass_b],
            rx_cal_bounds=cal,
            background_model=bg,
        )
        self.assertFalse(res_spur["confirmed"])
        self.assertEqual(res_spur["verdict"], "rejected_internal_spur")

        # 5. Stale TLE rejected by default!
        stale_pass = {**self.pass_a, "tle_staleness_status": "stale", "tle_age_hours": 120.0}
        res_stale = sattrk.evaluate_satellite_attribution_models(
            trk_alpha,
            [stale_pass],
            rx_cal_bounds=cal,
            background_model=bg,
        )
        self.assertFalse(res_stale["confirmed"])
        self.assertEqual(res_stale["verdict"], "rejected_stale_tle")

        # 6. Bounded (b0, b1) false-attribution test: unphysical +45 kHz offset CANNOT force a false match!
        trk_unphysical = self._track_from_pass(self.pass_a, n_pts=16, b0_hz=45_000.0, b1_hz_s=0.0, sigma_f_hz=120.0)
        res_bound = sattrk.evaluate_satellite_attribution_models(
            trk_unphysical,
            [self.pass_a],
            rx_cal_bounds=(2_000.0, 1.0),
            background_model=bg,
        )
        self.assertFalse(res_bound["confirmed"])
        self.assertFalse(res_bound["attributed"])
        self.assertIn("hit_b0_calibration_bound", res_bound["rejection_reasons"])

        # 7. Ambiguous degenerate simultaneous passes fail closed!
        dup_pass = {**self.pass_a, "pass_id": "270099-dup", "norad_id": 270099, "satellite": "SAT-TWIN"}
        res_ambig = sattrk.evaluate_satellite_attribution_models(
            trk_alpha,
            [self.pass_a, dup_pass],
            rx_cal_bounds=cal,
            background_model=bg,
        )
        self.assertFalse(res_ambig["confirmed"])
        self.assertEqual(res_ambig["verdict"], "rejected_ambiguous_multiple_candidates")

        # 8. Single-epoch track downgraded to candidate_only!
        res_1pt = sattrk.evaluate_satellite_attribution_models(
            sattrk.FrequencyTrack("single", (trk_alpha.measurements[0],)),
            [self.pass_a],
            rx_cal_bounds=cal,
            background_model=bg,
        )
        self.assertFalse(res_1pt["confirmed"])
        self.assertEqual(res_1pt["attribution_status"], "candidate_only")


class TestSO08AutomatedSatelliteObservatory(unittest.TestCase):
    """SO-08: Automated pass planner & observatory runner (mock + replay + reports)."""

    def test_auto_satellite_observatory_mock_end_to_end_and_no_signal_evidence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_satobs_mock_") as tmp:
            # 1. Mixed scenario CLI invocation across S3 SDR (COM12) and Flipper CC1101 (COM5).
            out_mixed = Path(tmp) / "mixed_run"
            stdout_buf = io.StringIO()
            with contextlib.redirect_stdout(stdout_buf):
                rc = satobs.main([
                    "--source", "mock",
                    "--max-passes", "4",
                    "--mock-scenario", "mixed",
                    "--out-dir", str(out_mixed),
                    "--json",
                ])
            self.assertEqual(rc, 0)
            cli_doc = json.loads(stdout_buf.getvalue())
            rep = cli_doc["report"]
            self.assertEqual(rep["schema"], "fg-sat-observatory-report-v1")
            self.assertEqual(rep["source"], "mock")
            self.assertEqual(rep["receivers"]["s3_port"], "COM12")
            self.assertEqual(rep["receivers"]["flipper_port"], "COM5")
            self.assertTrue(rep["receivers"]["rx_only"])

            # Both S3 SDR and Flipper CC1101 represented with pre/in/post windows.
            planned = rep["plan"]["selected_passes"]
            self.assertGreaterEqual(len(planned), 2)
            rxs_planned = {p["receiver_id"] for p in planned}
            self.assertIn("s3_sdr", rxs_planned)
            self.assertIn("flipper_cc1101", rxs_planned)
            for p in planned:
                for w_key in ("pre_pass", "in_pass", "post_pass"):
                    self.assertIn(w_key, p["windows"])

            # Complete no-signal evidence fields present on EVERY pass execution.
            execs = rep["pass_executions"]
            self.assertEqual(len(execs), len(planned))
            self.assertTrue(rep["summary"]["all_no_signal_evidence_complete"])
            self.assertGreaterEqual(rep["summary"]["confirmed_attributions"], 1)
            for ex in execs:
                self.assertIn("receiver_state", ex)
                self.assertIn("frequency_coverage", ex)
                self.assertIn("utc_burst_span", ex)
                self.assertIn("transmitter_verification", ex)
                self.assertTrue(ex["receiver_state"]["rx_only"])
                self.assertTrue(ex["no_signal_evidence_complete"])

            # Artifacts written cleanly (JSON + Markdown + pass_plan).
            for name in ("pass_plan.json", "satellite_observatory_report.json", "satellite_observatory_report.md"):
                p_art = out_mixed / name
                self.assertTrue(p_art.is_file(), msg=f"missing artifact {name}")
                self.assertGreater(p_art.stat().st_size, 100)
            md_text = (out_mixed / "satellite_observatory_report.md").read_text(encoding="utf-8")
            self.assertIn("No-Signal Evidence Ledger", md_text)

            # 2. Pure no_signal scenario: 0 confirmed attributions, 100% complete no-signal evidence!
            out_nosig = Path(tmp) / "nosig_run"
            res_nosig = satobs.run_satellite_observatory(
                satobs.SatelliteObservatoryConfig(
                    source="mock",
                    max_passes=3,
                    mock_scenario="no_signal",
                    out_dir=str(out_nosig),
                )
            )
            self.assertEqual(res_nosig["report"]["summary"]["confirmed_attributions"], 0)
            self.assertEqual(
                res_nosig["report"]["summary"]["no_signal_passes"],
                res_nosig["report"]["summary"]["passes_executed"],
            )
            self.assertTrue(res_nosig["report"]["summary"]["all_no_signal_evidence_complete"])

            # 3. Replay mode end-to-end on a saved discontinuous .iq8 + .json capture.
            plan_only = satobs.build_satellite_observation_plan(
                satobs.SatelliteObservatoryConfig(source="mock", max_passes=4)
            )
            s3_p = [p for p in plan_only["selected_passes"] if p["receiver_id"] == "s3_sdr"][0]
            in_w = s3_p["windows"]["in_pass"]
            in_times = satobs._evenly_spaced_times(
                sky._parse_utc_timestamp(in_w["start_utc"]),
                sky._parse_utc_timestamp(in_w["end_utc"]),
                10,
            )
            fc = float(s3_p["target_downlink_mhz"]) * 1_000_000.0
            fs = 256_000.0
            p_eph = s3_p["pass_ephemeris"]
            rep_bursts = sattrk.synthesize_doppler_burst_sequence(
                burst_times_utc=in_times,
                sample_rate_hz=fs,
                center_freq_hz=fc,
                samples_per_burst=1024,
                signal_rest_freq_hz=fc,
                doppler_fn=lambda t: float(sky._interpolate_pass_at_time(p_eph, t)["doppler_hz"]),
                signal_amplitude=11.0,
                rx_offset_b0_hz=300.0,
                noise_sigma=10.0,
                quantize_iq8=True,
                seed=909,
            )
            # Pack multi-burst IQ8 + JSON sidecar with per-burst UTC timestamps.
            payload_parts = [sdr.iq8_pack(b.iq, negate_q=True) for b in rep_bursts]
            all_bytes = b"".join(payload_parts)
            burst_meta: list[dict[str, Any]] = []
            offset = 0
            for b, t_u, raw_b in zip(rep_bursts, in_times, payload_parts):
                burst_meta.append({
                    "burst_idx": b.burst_idx,
                    "seq": b.seq,
                    "ts_us": b.ts_us,
                    "capture_us": b.capture_us,
                    "gap_us": b.gap_us,
                    "samples": b.samples,
                    "bytes": len(raw_b),
                    "byte_offset": offset,
                    "crc32": sdr.iq8_crc32_hex(raw_b),
                    "burst_start_utc_iso": t_u.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                    "utc_uncertainty_s": 0.02,
                })
                offset += len(raw_b)
            cap_base = Path(tmp) / "replay_pass_cap"
            _, meta_p = sdr.save_iq8_capture(
                cap_base,
                all_bytes,
                metadata={
                    "sample_rate_hz": fs,
                    "center_freq_hz": fc,
                    "freq_mhz": s3_p["target_downlink_mhz"],
                    "rate_msps": fs / 1e6,
                },
                bursts=burst_meta,
            )
            out_rep = Path(tmp) / "replay_run"
            res_rep = satobs.run_satellite_observatory(
                satobs.SatelliteObservatoryConfig(
                    source="replay",
                    replay_path=str(meta_p),
                    max_passes=4,
                    out_dir=str(out_rep),
                )
            )
            self.assertEqual(res_rep["report"]["source"], "replay")
            self.assertEqual(res_rep["report"]["summary"]["passes_executed"], 1)
            self.assertEqual(res_rep["report"]["summary"]["confirmed_attributions"], 1)

    def test_live_pass_executors_and_norad_filter_offline_mocked(self) -> None:
        """Exercise _execute_live_s3_pass, _execute_live_cc1101_pass, and --norad without COM ports."""
        plan_full = satobs.build_satellite_observation_plan(
            satobs.SatelliteObservatoryConfig(source="mock", max_passes=6)
        )
        s3_p = next(p for p in plan_full["selected_passes"] if p["receiver_id"] == "s3_sdr")
        cc_p = next(p for p in plan_full["selected_passes"] if p["receiver_id"] == "flipper_cc1101")
        # Regression check: SGP4 Doppler must use the SatNOGS downlink frequency (not default 137.1 MHz).
        self.assertAlmostEqual(
            float(s3_p["pass_ephemeris"]["freq_mhz"]),
            float(s3_p["target_downlink_mhz"]),
            places=3,
        )
        self.assertGreater(float(s3_p["doppler_span_hz"]), 20_000.0)

        # Verify NORAD filter isolates the requested satellite cleanly.
        plan_norad = satobs.build_satellite_observation_plan(
            satobs.SatelliteObservatoryConfig(source="mock", max_passes=4, norad_ids=(int(cc_p["norad_id"]),))
        )
        self.assertGreaterEqual(len(plan_norad["selected_passes"]), 1)
        self.assertTrue(all(p["norad_id"] == cc_p["norad_id"] for p in plan_norad["selected_passes"]))

        # Fake injected S3 capture callable (strictly offline, zero serial I/O).
        rng = random.Random(777)
        raw_1k = sdr.iq8_pack([complex(rng.gauss(0.0, 6.0), rng.gauss(0.0, 6.0)) for _ in range(1024)], negate_q=True)
        in_start = sky._parse_utc_timestamp(s3_p["windows"]["in_pass"]["start_utc"])

        def _fake_s3_cap(**kwargs: Any) -> dict[str, Any]:
            t_iso = in_start.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            return {
                "freq_mhz": int(kwargs["freq_mhz"]),
                "rate_msps": int(kwargs["rate_msps"]),
                "payload": raw_1k,
                "bursts": [{
                    "seq": 0,
                    "ts_us": 1_000_064,
                    "capture_us": 64,
                    "gap_us": 0,
                    "samples": 1024,
                    "bytes": len(raw_1k),
                    "byte_offset": 0,
                    "freq_mhz": int(kwargs["freq_mhz"]),
                    "rate_msps": int(kwargs["rate_msps"]),
                    "gain_code": -1,
                    "pll_in_window": True,
                    "crc32": sdr.iq8_crc32_hex(raw_1k),
                    "crc_ok": True,
                    "burst_start_utc_iso": t_iso,
                }],
                "utc_clock_model": {"probes": []},
                "final_device_state": {"rf_owner": "IDLE", "tx_armed": False, "rf_uncertain": False, "heap_int_min": 118_000, "rx_desc_drops": 0, "boot_id": "mocklive"},
            }

        with tempfile.TemporaryDirectory(prefix="fg_satobs_live_mock_") as tmp:
            cfg_live = satobs.SatelliteObservatoryConfig(
                source="live",
                live_immediate=True,
                live_s3_samples=1024,
                live_s3_bursts_per_step=1,
                out_dir=tmp,
            )
            res_s3 = satobs._execute_live_s3_pass(
                s3_p,
                plan_full["all_candidate_passes"],
                cfg_live,
                out_dir=Path(tmp),
                s3_capture_fn=_fake_s3_cap,
                now_fn=lambda: in_start,
                sleep_fn=lambda _s: None,
            )
            self.assertEqual(res_s3["receiver_id"], "s3_sdr")
            self.assertEqual(res_s3["signal_verdict"], "no_satellite_signal_detected")
            self.assertTrue(res_s3["no_signal_evidence_complete"])
            self.assertTrue(res_s3["observation_status"]["observation_valid"])
            self.assertEqual(res_s3["observation_status"]["observation_tier"], "valid_iq8_in_pass")
            self.assertTrue(res_s3["receiver_state"]["teardown_state"]["idle_restored"])
            # D01: All 3 bursts had timestamp == in_start, so all 3 MUST be classified as in_pass.
            self.assertEqual(res_s3["utc_burst_span"]["pre_pass"]["burst_count"], 0)
            self.assertEqual(res_s3["utc_burst_span"]["in_pass"]["burst_count"], 3)
            self.assertEqual(res_s3["utc_burst_span"]["post_pass"]["burst_count"], 0)

            cc_in_start = sky._parse_utc_timestamp(cc_p["windows"]["in_pass"]["start_utc"]) + dt.timedelta(seconds=10)
            res_cc = satobs._execute_live_cc1101_pass(
                cc_p,
                cfg_live,
                cc1101_rx_fn=lambda f_hz, dw_s: {
                    "freq_hz": f_hz, "rssi_count": 5, "rssi_median_dbm": -97.5, "rssi_max_dbm": -96.0, "rssi_min_dbm": -99.0, "idle_recovered": True, "elapsed_s": dw_s
                },
                now_fn=lambda: cc_in_start,
                sleep_fn=lambda _s: None,
            )
            self.assertEqual(res_cc["receiver_id"], "flipper_cc1101")
            self.assertFalse(res_cc["cc1101_sweeps"]["simulated"])
            self.assertEqual(res_cc["cc1101_sweeps"]["in_pass_floor_dbm"], -97.5)
            self.assertTrue(res_cc["observation_status"]["observation_valid"])
            self.assertEqual(res_cc["observation_status"]["observation_tier"], "valid_rssi_telemetry")
            self.assertTrue(res_cc["receiver_state"]["teardown_state"]["idle_restored"])

    def test_d01_off_window_cc1101_validity_recovery_and_scheduler(self) -> None:
        """Regression tests for ISS off-window, TEVEL2-7/8 CC1101 telemetry, S3 recovery, and scheduling."""
        plan_full = satobs.build_satellite_observation_plan(
            satobs.SatelliteObservatoryConfig(source="mock", max_passes=6)
        )
        s3_p = next(p for p in plan_full["selected_passes"] if p["receiver_id"] == "s3_sdr")
        cc_p = next(p for p in plan_full["selected_passes"] if p["receiver_id"] == "flipper_cc1101")
        pre_s = sky._parse_utc_timestamp(s3_p["windows"]["pre_pass"]["start_utc"])
        aos_s = sky._parse_utc_timestamp(s3_p["windows"]["in_pass"]["start_utc"])
        los_s = sky._parse_utc_timestamp(s3_p["windows"]["in_pass"]["end_utc"])
        post_s = sky._parse_utc_timestamp(s3_p["windows"]["post_pass"]["end_utc"])

        self.assertEqual(satobs.classify_timestamp_phase(pre_s - dt.timedelta(seconds=60), pre_s, aos_s, los_s, post_s), "out_of_window_before")
        self.assertEqual(satobs.classify_timestamp_phase(pre_s + dt.timedelta(seconds=10), pre_s, aos_s, los_s, post_s), "pre_pass")
        self.assertEqual(satobs.classify_timestamp_phase(aos_s + dt.timedelta(seconds=10), pre_s, aos_s, los_s, post_s), "in_pass")
        self.assertEqual(satobs.classify_timestamp_phase(los_s + dt.timedelta(seconds=10), pre_s, aos_s, los_s, post_s), "post_pass")
        self.assertEqual(satobs.classify_timestamp_phase(post_s + dt.timedelta(seconds=60), pre_s, aos_s, los_s, post_s), "out_of_window_after")

        # ISS regression: immediate capture BEFORE pre_pass MUST be invalid_observation_off_window!
        rng = random.Random(101)
        raw_1k = sdr.iq8_pack([complex(rng.gauss(0.0, 5.0), rng.gauss(0.0, 5.0)) for _ in range(1024)], negate_q=True)
        early_t = pre_s - dt.timedelta(seconds=600)
        call_n = {"n": 0}

        def _cap_with_transient(**kwargs: Any) -> dict[str, Any]:
            call_n["n"] += 1
            if call_n["n"] == 2:
                raise RuntimeError("transient usb stall")
            return {
                "freq_mhz": int(kwargs["freq_mhz"]),
                "rate_msps": int(kwargs["rate_msps"]),
                "payload": raw_1k,
                "bursts": [{
                    "seq": 0, "ts_us": 1_000, "capture_us": 64, "gap_us": 0, "samples": 1024,
                    "bytes": len(raw_1k), "byte_offset": 0, "freq_mhz": int(kwargs["freq_mhz"]),
                    "rate_msps": 16, "gain_code": -1, "pll_in_window": True,
                    "crc32": sdr.iq8_crc32_hex(raw_1k), "crc_ok": True,
                    "burst_start_utc_iso": early_t.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                }],
                "utc_clock_model": {"probes": []},
                "final_device_state": {"rf_owner": "IDLE", "tx_armed": False, "heap_int_min": 119_000, "rx_desc_drops": 0},
            }

        with tempfile.TemporaryDirectory(prefix="fg_d01_reg_") as tmp:
            cfg = satobs.SatelliteObservatoryConfig(source="live", live_immediate=True, live_s3_samples=1024, live_s3_bursts_per_step=1, out_dir=tmp)
            rec_calls = {"n": 0}

            def _fake_s3_recover(_port: str, transport: str = "usb_jtag") -> dict[str, Any]:
                rec_calls["n"] += 1
                return {"rf_owner": "IDLE", "tx_armed": False, "rf_uncertain": False, "idle_recovered": True, "transport": transport}

            res_early = satobs._execute_live_s3_pass(
                s3_p, plan_full["all_candidate_passes"], cfg, out_dir=Path(tmp),
                s3_capture_fn=_cap_with_transient, s3_recover_fn=_fake_s3_recover,
                now_fn=lambda: early_t, sleep_fn=lambda _s: None,
            )
            self.assertEqual(res_early["signal_verdict"], "invalid_observation_off_window")
            self.assertFalse(res_early["observation_status"]["observation_valid"])
            self.assertFalse(res_early["no_signal_evidence_complete"])
            self.assertEqual(res_early["utc_burst_span"]["in_pass"]["burst_count"], 0)
            self.assertEqual(res_early["utc_burst_span"]["out_of_window_before"]["burst_count"], 3)
            self.assertEqual(len(res_early["capture_errors"]), 1)
            self.assertEqual(rec_calls["n"], 1)
            self.assertTrue(res_early["capture_errors"][0]["idle_recovered"])
            self.assertTrue(res_early["capture_errors"][0]["recovered_via_retry"])

            in_cc_t = sky._parse_utc_timestamp(cc_p["windows"]["in_pass"]["start_utc"]) + dt.timedelta(seconds=10)
            # TEVEL2-7 regression: zero RSSI and zero listening => invalid_observation_no_telemetry.
            res_t7 = satobs._execute_live_cc1101_pass(
                cc_p, cfg,
                cc1101_rx_fn=lambda f_hz, dw_s: {"freq_hz": f_hz, "listening_detected": False, "packets_received": 0, "rssi_count": 0, "rssi_median_dbm": None, "rssi_max_dbm": None, "idle_recovered": True, "elapsed_s": dw_s},
                now_fn=lambda: in_cc_t, sleep_fn=lambda _s: None,
            )
            self.assertEqual(res_t7["signal_verdict"], "invalid_observation_no_telemetry")
            self.assertFalse(res_t7["observation_status"]["observation_valid"])
            self.assertFalse(res_t7["no_signal_evidence_complete"])

            # TEVEL2-8 regression: listening=True, rssi_count=0, packets=0 => packet_rx_only_no_packets_rssi_unavailable.
            res_t8 = satobs._execute_live_cc1101_pass(
                cc_p, cfg,
                cc1101_rx_fn=lambda f_hz, dw_s: {"freq_hz": f_hz, "listening_detected": True, "packets_received": 0, "rssi_count": 0, "rssi_median_dbm": None, "rssi_max_dbm": None, "idle_recovered": True, "elapsed_s": dw_s},
                now_fn=lambda: in_cc_t, sleep_fn=lambda _s: None,
            )
            self.assertEqual(res_t8["signal_verdict"], "packet_rx_only_no_packets_rssi_unavailable")
            self.assertTrue(res_t8["observation_status"]["receiver_operational"])
            self.assertFalse(res_t8["observation_status"]["observation_valid"])
            self.assertFalse(res_t8["no_signal_evidence_complete"])

            # Non-overlapping scheduler picks at most one overlapping pass per receiver.
            p_dup = {**s3_p, "plan_id": "dup-low-el", "max_elevation_deg": 12.0}
            sched = satobs.schedule_non_overlapping_passes([s3_p, p_dup, cc_p], min_guard_s=15.0)
            s3_sched = [x for x in sched if x["receiver_id"] == "s3_sdr"]
            self.assertEqual(len(s3_sched), 1)
            self.assertEqual(s3_sched[0]["plan_id"], s3_p["plan_id"])

    def test_d04_target_screening_and_d05_real_bg_injection(self) -> None:
        orb = satcat.load_orbital_catalog(allow_network=False)
        txs = satcat.load_transmitter_catalog(allow_network=False)
        joined = satcat.join_orbital_and_transmitter_catalogs(orb["elements"], txs["transmitters"])
        scr = satcat.score_and_filter_satellite_targets(joined["targets"], observer_region="EU_Marseille")
        self.assertEqual(scr["schema"], "fg-sat-target-screening-v1")
        self.assertGreaterEqual(scr["counts"]["tier1_verified_or_cited_recent"], 1)
        # US 1992.5 MHz D2C must land in excluded_inactive_or_unverified_region!
        excl_ids = {r["norad_id"] for r in scr["tiers"]["excluded_inactive_or_unverified_region"]}
        self.assertIn(99540, excl_ids)

        lora_tx = satcat.TransmitterRecord(
            uuid="t-lora", norad_cat_id=1, description="LoRa", downlink_low=436e6, downlink_high=436.125e6,
            mode="LoRa", baud=None, alive=True, status="active", verification_status="catalog_active_unverified",
        )
        compat = satcat.classify_receiver_modulation_compatibility(lora_tx, "flipper_cc1101_435_438")
        self.assertFalse(compat["compatible"])

        # D05 weak-signal injection benchmark on synthetic background (fast CI dimensions).
        t0 = dt.datetime(2027, 1, 1, 10, 0, 0, tzinfo=dt.timezone.utc)
        bg = sattrk.synthesize_doppler_burst_sequence(
            burst_times_utc=[t0 + dt.timedelta(seconds=i) for i in range(25)],
            sample_rate_hz=256_000.0,
            center_freq_hz=2_278_000_000.0,
            samples_per_burst=1024,
            noise_sigma=12.0,
            quantize_iq8=True,
            seed=303,
        )
        bench = sattrk.run_real_background_injection_benchmark(
            bg, 256_000.0, 2_278_000_000.0,
            snr_db_grid=(-9.0, 0.0), burst_counts=(5, 20), trials_per_cell=2, fft_size=1024,
        )
        self.assertEqual(bench["schema"], "fg-d05-real-bg-injection-v1")
        self.assertEqual(bench["negative_controls"]["false_attribution_count"], 0)
        self.assertTrue(bench["multi_satellite_discrimination"]["confirmed"])

    def test_concurrent_dual_receiver_execution_and_iso_start_utc(self) -> None:
        """Verify string start_utc normalization and simultaneous dual-receiver live scheduling."""
        import threading
        from unittest import mock

        plan_cfg = satobs.SatelliteObservatoryConfig(
            source="mock",
            start_utc="2026-12-26T16:00:00Z",  # type: ignore[arg-type]
            max_passes=6,
        )
        plan = satobs.build_satellite_observation_plan(plan_cfg)
        self.assertGreaterEqual(len(plan["selected_passes"]), 2)

        barrier = threading.Barrier(2, timeout=2.0)
        first_seen = {"s3_sdr": False, "flipper_cc1101": False}

        def _fake_s3(entry: dict[str, Any], *_a: Any, **_kw: Any) -> dict[str, Any]:
            if not first_seen["s3_sdr"]:
                first_seen["s3_sdr"] = True
                barrier.wait()
            return {
                "satellite": entry["satellite"],
                "norad_id": entry["norad_id"],
                "receiver_id": "s3_sdr",
                "signal_verdict": "no_satellite_signal_detected",
                "confirmed_attribution": False,
                "transmitter_verification": entry["transmitter_verification"],
                "frequency_coverage": {"passband_min_mhz": 2260.0, "passband_max_mhz": 2272.0},
                "utc_burst_span": {"in_pass": {"burst_count": 3, "span_s": 5.0}},
                "observation_status": {"observation_valid": True, "observation_tier": "valid_iq8_in_pass", "in_pass_coverage_fraction": 0.5},
                "no_signal_evidence_complete": True,
            }

        def _fake_cc(entry: dict[str, Any], *_a: Any, **_kw: Any) -> dict[str, Any]:
            if not first_seen["flipper_cc1101"]:
                first_seen["flipper_cc1101"] = True
                barrier.wait()
            return {
                "satellite": entry["satellite"],
                "norad_id": entry["norad_id"],
                "receiver_id": "flipper_cc1101",
                "signal_verdict": "no_satellite_signal_detected",
                "confirmed_attribution": False,
                "transmitter_verification": entry["transmitter_verification"],
                "frequency_coverage": {"passband_min_mhz": 435.0, "passband_max_mhz": 438.0},
                "utc_burst_span": {"in_pass": {"burst_count": 3, "span_s": 5.0}},
                "observation_status": {"observation_valid": True, "observation_tier": "valid_rssi_telemetry", "in_pass_coverage_fraction": 0.5},
                "no_signal_evidence_complete": True,
            }

        with tempfile.TemporaryDirectory(prefix="fg_dual_rx_") as tmp:
            cfg_live = satobs.SatelliteObservatoryConfig(
                source="live",
                start_utc=dt.datetime(2026, 12, 26, 16, 0, 0, tzinfo=dt.timezone.utc),
                max_passes=6,
                concurrent_receivers=True,
                out_dir=tmp,
            )
            with (
                mock.patch.object(satobs, "_execute_live_s3_pass", side_effect=_fake_s3),
                mock.patch.object(satobs, "_execute_live_cc1101_pass", side_effect=_fake_cc),
                mock.patch.object(satobs, "_verify_live_prerequisites", return_value={"pyserial_available": True}),
            ):
                res = satobs.run_satellite_observatory(cfg_live)
            rep = res["report"]
            self.assertTrue(rep["receivers"]["concurrent_receivers"])
            rxs = {e["receiver_id"] for e in rep["pass_executions"]}
            self.assertEqual(rxs, {"s3_sdr", "flipper_cc1101"})
            self.assertEqual(
                [e["receiver_id"] for e in rep["pass_executions"]],
                [p["receiver_id"] for p in rep["plan"]["selected_passes"]],
            )


if __name__ == "__main__":
    unittest.main()
