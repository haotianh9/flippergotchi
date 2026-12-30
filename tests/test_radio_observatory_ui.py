#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Unit and live-HTTP tests for FlipperGotchi Local Radio Observatory UI & Sky Ephemeris."""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import io
import json
import math
import re
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for _dir in (ROOT / "analysis", ROOT / "tools"):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))

import cellular_decoder_stress as cell_stress  # noqa: E402
import radio_observatory_ui as ui  # noqa: E402
import s3_iq_capture  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402
import sky_ephemeris as sky  # noqa: E402


class TestSkyEphemeris(unittest.TestCase):
    """Pure-Python orbital mechanics, TLE parsing, look angles, Doppler, and pass tests."""

    def test_builtin_catalog_checksums_and_validation(self) -> None:
        catalog = sky.get_builtin_catalog()
        self.assertGreaterEqual(len(catalog), 6)
        for sat in catalog:
            self.assertEqual(len(sat.line1), 69)
            self.assertEqual(len(sat.line2), 69)
            self.assertEqual(int(sat.line1[68]), sky.tle_checksum(sat.line1))
            self.assertEqual(int(sat.line2[68]), sky.tle_checksum(sat.line2))
            self.assertGreater(sat.perigee_alt_km, 250.0)
            self.assertLess(sat.apogee_alt_km, 1500.0)
            self.assertGreater(sat.orbital_period_s, 5000.0)
            self.assertLess(sat.orbital_period_s, 7200.0)

        # Corrupt a single checksum digit and confirm fail-closed rejection.
        bad_l1 = catalog[0].line1[:-1] + str((int(catalog[0].line1[-1]) + 1) % 10)
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            sky.parse_tle(bad_l1, catalog[0].line2, verify_checksum=True)

        # Mismatched catalog numbers between lines 1 and 2 must fail.
        with self.assertRaisesRegex(ValueError, "catalog number mismatch"):
            sky.parse_tle(catalog[0].line1, catalog[1].line2, verify_checksum=True)

    def test_parse_tle_text_2line_and_3line(self) -> None:
        cat = sky.get_builtin_catalog()
        text_3 = f"{cat[0].name}\n{cat[0].line1}\n{cat[0].line2}\n"
        parsed_3 = sky.parse_tle_text(text_3)
        self.assertEqual(len(parsed_3), 1)
        self.assertEqual(parsed_3[0].name, cat[0].name)
        self.assertEqual(parsed_3[0].norad_id, cat[0].norad_id)

        text_2 = f"{cat[1].line1}\n{cat[1].line2}\n"
        parsed_2 = sky.parse_tle_text(text_2)
        self.assertEqual(len(parsed_2), 1)
        self.assertEqual(parsed_2[0].norad_id, cat[1].norad_id)

        with self.assertRaises(ValueError):
            sky.parse_tle_text("NOT A VALID TLE LINE")

    def test_kepler_solver_and_vis_viva_conservation(self) -> None:
        for ecc in (0.0, 0.001, 0.025, 0.35, 0.8):
            for m_deg in (0.0, 37.5, 145.0, 270.0, 359.2):
                m_rad = math.radians(m_deg)
                e_anom = sky.solve_kepler(m_rad, ecc)
                residual = abs((e_anom - ecc * math.sin(e_anom) - m_rad) % (2.0 * math.pi))
                residual = min(residual, 2.0 * math.pi - residual)
                self.assertLess(residual, 1e-11)

        # Verify vis-viva energy relation v^2 = mu * (2/r - 1/a) on elliptical AO-91 demo.
        elliptical = [s for s in sky.get_builtin_catalog() if s.eccentricity > 0.01][0]
        t_eval = elliptical.epoch_utc + dt.timedelta(minutes=23)
        r_eci, v_eci = sky.propagate_eci(elliptical, t_eval, include_j2=False)
        r_mag = math.sqrt(sum(c * c for c in r_eci))
        v2 = sum(c * c for c in v_eci)
        expected_v2 = sky.MU_EARTH_KM3_S2 * (2.0 / r_mag - 1.0 / elliptical.semi_major_axis_km)
        self.assertAlmostEqual(v2, expected_v2, delta=1e-6)

    def test_topocentric_zenith_and_geostationary_zero_doppler(self) -> None:
        # Observer on equator at 0 deg lon at J2000-aligned epoch.
        t_ref = dt.datetime(2026, 12, 29, 12, 0, 0, tzinfo=dt.timezone.utc)
        gmst_deg = math.degrees(sky.gmst_rad(t_ref))

        # Construct a circular equatorial geostationary orbit (n = 1.0027379 rev/day)
        # positioned directly over the observer meridian (lon=0, lat=0).
        l1, l2 = sky.build_tle_lines(
            norad_id=99001,
            intl_designator="26001A",
            epoch_year=2026,
            epoch_day=363.5,  # Dec 29 12:00:00 UTC (2026 is non-leap: Dec 29 is day 363)
            inclination_deg=0.0001,
            raan_deg=0.0,
            eccentricity=0.0,
            arg_perigee_deg=0.0,
            mean_anomaly_deg=gmst_deg % 360.0,
            mean_motion_rev_day=1.00273791,
            ndot_over_2=0.0,
            rev_number=1,
        )
        geo = sky.parse_tle(l1, l2, name="GEO-ZENITH-TEST", nominal_freq_mhz=1000.0)
        ang = sky.look_angles(geo, t_ref, obs_lat=0.0, obs_lon=0.0, alt_m=0.0)
        self.assertGreater(ang["el_deg"], 89.5)
        self.assertAlmostEqual(ang["range_km"], geo.semi_major_axis_km - sky.R_EARTH_EQ_KM, delta=5.0)
        # Co-rotating GEO satellite has near-zero line-of-sight range-rate and Doppler.
        self.assertLess(abs(ang["range_rate_m_s"]), 5.0)
        self.assertLess(abs(ang["doppler_hz"]), 20.0)

    def test_doppler_sign_convention_and_pass_detection(self) -> None:
        # Explicit Doppler formula check: delta_f = -(v_los / c) * f0.
        df_approach = sky.doppler_shift_hz(-5000.0, 145.8)
        df_recede = sky.doppler_shift_hz(5000.0, 145.8)
        self.assertGreater(df_approach, 0.0)
        self.assertLess(df_recede, 0.0)
        self.assertAlmostEqual(df_approach, -df_recede, places=9)
        self.assertAlmostEqual(df_approach, (5000.0 / sky.SPEED_OF_LIGHT_M_S) * 145.8e6, places=6)
        self.assertEqual(sky.doppler_shift_hz(0.0, 145.8), 0.0)

        # Full 24h pass prediction over Marseille default observer.
        t0 = dt.datetime(2026, 12, 29, 0, 0, 0, tzinfo=dt.timezone.utc)
        pred = sky.predict_passes(
            obs_lat=sky.DEFAULT_OBSERVER_LAT,
            obs_lon=sky.DEFAULT_OBSERVER_LON,
            alt_m=sky.DEFAULT_OBSERVER_ALT_M,
            start_utc=t0,
            hours=24.0,
            min_elevation_deg=10.0,
        )
        self.assertEqual(pred["observer"]["name"], "Marseille")
        self.assertGreaterEqual(pred["pass_count"], 10)

        complete_passes = [
            p for p in pred["passes"]
            if p["aos_offset_s"] > 1.0 and p["los_offset_s"] < 24.0 * 3600.0 - 1.0
        ]
        self.assertGreaterEqual(len(complete_passes), 8)
        for p in complete_passes:
            self.assertLess(p["aos_offset_s"], p["tca_offset_s"])
            self.assertLess(p["tca_offset_s"], p["los_offset_s"])
            self.assertGreaterEqual(p["max_elevation_deg"], 10.0)
            # Approaching -> negative range-rate & positive Doppler; receding -> positive range-rate & negative Doppler.
            self.assertLess(p["track"][0]["range_rate_m_s"], 0.0)
            self.assertGreater(p["track"][0]["doppler_hz"], 0.0)
            self.assertGreater(p["track"][-1]["range_rate_m_s"], 0.0)
            self.assertLess(p["track"][-1]["doppler_hz"], 0.0)
            self.assertLess(abs(p["tca_doppler_hz"]), abs(p["max_doppler_hz"]) * 0.25)

        # Frequency override scales Doppler shift proportionally.
        pred_100 = sky.predict_passes(
            [sky.get_builtin_catalog()[0]], start_utc=t0, hours=12.0, freq_mhz_override=100.0
        )
        pred_400 = sky.predict_passes(
            [sky.get_builtin_catalog()[0]], start_utc=t0, hours=12.0, freq_mhz_override=400.0
        )
        self.assertEqual(pred_100["pass_count"], pred_400["pass_count"])
        self.assertGreaterEqual(pred_100["pass_count"], 1)
        self.assertAlmostEqual(
            pred_400["passes"][0]["doppler_span_hz"],
            4.0 * pred_100["passes"][0]["doppler_span_hz"],
            delta=0.05,
        )

    def test_cleanroom_sgp4_physics_and_error_comparison(self) -> None:
        # 1. Verify B* TLE exponential formatting round-trip and clean-room SGP4 physics.
        phys = sky.verify_sgp4_physics()
        self.assertTrue(phys["passed"], msg=json.dumps(phys, indent=2))
        self.assertLess(phys["checks"]["twobody_reduction"]["max_pos_diff_km"], 1e-8)
        self.assertLess(phys["checks"]["kinematic_drdt_consistency"]["max_vel_mismatch_m_s"], 1.0)
        self.assertLess(phys["checks"]["j2_energy_and_hz_conservation"]["energy_rel_spread_24h"], 5e-5)
        self.assertGreater(phys["checks"]["bstar_drag_along_track_72h"]["along_track_advance_km"], 1.0)

        # 2. Verify validation catalog includes realistic non-zero B* drag values.
        val_cat = sky.get_sgp4_validation_catalog()
        self.assertEqual(len(val_cat), 4)
        self.assertTrue(all(sat.bstar > 0.0 for sat in val_cat))

        # 3. Quantify Kepler+J2 vs SGP4 error growth from 0h -> 24h -> 72h on NOAA-19 (137 MHz)
        #    and verify Kozai-double-counting ablation drops 72h error dramatically.
        noaa = val_cat[0]
        c0 = sky.compare_propagators_for_satellite(
            noaa, test_propagator="kepler_j2", ref_propagator="sgp4", tle_age_hours=0.0, window_hours=12.0
        )
        c24 = sky.compare_propagators_for_satellite(
            noaa, test_propagator="kepler_j2", ref_propagator="sgp4", tle_age_hours=24.0, window_hours=12.0
        )
        c72 = sky.compare_propagators_for_satellite(
            noaa, test_propagator="kepler_j2", ref_propagator="sgp4", tle_age_hours=72.0, window_hours=12.0
        )
        c72_nomdot = sky.compare_propagators_for_satellite(
            noaa, test_propagator="kepler_j2_no_mdot", ref_propagator="sgp4", tle_age_hours=72.0, window_hours=12.0
        )
        self.assertGreaterEqual(c0["matched_pass_count"], 1)
        self.assertGreaterEqual(c24["matched_pass_count"], 1)
        self.assertGreaterEqual(c72["matched_pass_count"], 1)
        self.assertLess(c0["tca_err_s"]["rms"], c24["tca_err_s"]["rms"])
        self.assertLess(c24["tca_err_s"]["rms"], c72["tca_err_s"]["rms"])
        self.assertGreater(c72["tca_err_s"]["rms"], 100.0)
        # Removing Kozai n0 / m_dot_j2 double-counting cuts 72h TCA error by >20x.
        self.assertLess(c72_nomdot["tca_err_s"]["rms"], 5.0)
        for band_key in ("137mhz", "437mhz", "1997mhz"):
            self.assertIn(band_key, c72["doppler_err_by_band_hz"])
            self.assertGreater(c72["doppler_err_by_band_hz"][band_key]["rms"], 0.0)

        # 4. Module selftest passes including SGP4 checks.
        st = sky.run_selftest()
        self.assertTrue(st["passed"], msg=json.dumps(st, indent=2))
        self.assertTrue(st["sgp4_physics_passed"])
        self.assertTrue(st["tle_staleness_guard_ok"])
        self.assertTrue(st["signal_attribution_guard_ok"])

    def test_tle_staleness_classification_and_drift_guidance(self) -> None:
        sat = sky.get_sgp4_validation_catalog()[0]  # NOAA-19, epoch 2026-12-26T12:00:00Z
        d2c = sky.get_sgp4_validation_catalog()[3]  # LEO-D2C 540 km high-drag

        # < 24 h -> fresh (including symmetric backward offset)
        for delta_h in (0.0, 12.0, -12.0, 23.9):
            res = sky.compute_tle_staleness(sat, sat.epoch_utc + dt.timedelta(hours=delta_h), propagator="sgp4")
            self.assertEqual(res["status"], "fresh")
            self.assertEqual(res["severity"], "ok")
            self.assertFalse(res["is_stale"])

        # 24-72 h inclusive -> aging
        for delta_h in (24.0, 48.0, 72.0):
            res = sky.compute_tle_staleness(sat, sat.epoch_utc + dt.timedelta(hours=delta_h), propagator="sgp4")
            self.assertEqual(res["status"], "aging")
            self.assertEqual(res["severity"], "warn")
            self.assertFalse(res["is_stale"])
            self.assertTrue(res["recommended_refresh"])

        # > 72 h -> stale
        st_stale = sky.compute_tle_staleness(sat, sat.epoch_utc + dt.timedelta(hours=72.1), propagator="sgp4")
        st_old = sky.compute_tle_staleness(d2c, d2c.epoch_utc + dt.timedelta(hours=120.0), propagator="sgp4")
        self.assertEqual(st_stale["status"], "stale")
        self.assertEqual(st_stale["severity"], "err")
        self.assertTrue(st_stale["is_stale"])
        self.assertEqual(st_old["status"], "stale")
        self.assertIn("STALE", st_old["guidance"])

        # Monotonic drift growth & kepler_j2 > sgp4 drift at 72 h
        st_fresh = sky.compute_tle_staleness(sat, sat.epoch_utc + dt.timedelta(hours=6.0), propagator="sgp4")
        st_aging = sky.compute_tle_staleness(sat, sat.epoch_utc + dt.timedelta(hours=48.0), propagator="sgp4")
        st_kep72 = sky.compute_tle_staleness(sat, sat.epoch_utc + dt.timedelta(hours=72.0), propagator="kepler_j2")
        st_sgp72 = sky.compute_tle_staleness(sat, sat.epoch_utc + dt.timedelta(hours=72.0), propagator="sgp4")
        self.assertLess(st_fresh["expected_tca_drift_s"]["rms"], st_aging["expected_tca_drift_s"]["rms"])
        self.assertLess(st_aging["expected_tca_drift_s"]["rms"], st_stale["expected_tca_drift_s"]["rms"])
        self.assertGreater(st_kep72["expected_tca_drift_s"]["rms"], st_sgp72["expected_tca_drift_s"]["rms"] * 10.0)
        self.assertGreater(
            st_old["expected_doppler_drift_hz"]["d2c_1997mhz"]["rms_hz"],
            st_old["expected_doppler_drift_hz"]["vhf_137mhz"]["rms_hz"],
        )

    def test_attribute_signal_to_pass_fail_closed(self) -> None:
        sat = sky.get_sgp4_validation_catalog()[0]  # NOAA-19 @ 137.100 MHz
        # Fresh prediction window (epoch + 6 h)
        t0 = sat.epoch_utc + dt.timedelta(hours=6.0)
        pred = sky.predict_passes([sat], start_utc=t0, hours=24.0, min_elevation_deg=15.0, propagator="sgp4")
        self.assertEqual(pred["tle_staleness"]["status"], "fresh")
        complete = [p for p in pred["passes"] if p["aos_offset_s"] > 5.0 and p["los_offset_s"] < 24.0 * 3600.0 - 5.0]
        self.assertGreaterEqual(len(complete), 1)
        p0 = complete[0]
        tr = p0["track"]
        idx = max(2, len(tr) // 4)
        pt = tr[idx]
        dt_s = max(1.0, float(tr[idx + 1]["t_offset_s"]) - float(tr[idx - 1]["t_offset_s"]))
        true_rate = (float(tr[idx + 1]["doppler_hz"]) - float(tr[idx - 1]["doppler_hz"])) / dt_s
        self.assertLess(true_rate, -1.0)

        # 1. Positive pass match with matching freq, Doppler offset, and negative LEO Doppler rate.
        pos = sky.attribute_signal_to_pass(
            p0["freq_mhz"],
            pt["doppler_hz"] + 120.0,
            pt["t_utc"],
            pred["passes"],
            rx_xtal_uncertainty_hz=1500.0,
            observed_doppler_rate_hz_s=true_rate * 0.95,
        )
        self.assertTrue(pos["attributed"], msg=json.dumps(pos, indent=2))
        self.assertEqual(pos["verdict"], "attributed_to_pass")
        self.assertEqual(pos["confidence"], "high_rate_verified")
        self.assertTrue(pos["doppler_rate_verified"])
        self.assertEqual(pos["matched_pass"]["pass_id"], p0["pass_id"])

        # 2. Positive pass match via multi-epoch observations (derives LEO Doppler slope automatically).
        obs_series = [
            {"obs_time_utc": tr[idx - 1]["t_utc"], "observed_cfo_hz": tr[idx - 1]["doppler_hz"] + 80.0},
            {"obs_time_utc": tr[idx]["t_utc"], "observed_cfo_hz": tr[idx]["doppler_hz"] + 80.0},
            {"obs_time_utc": tr[idx + 1]["t_utc"], "observed_cfo_hz": tr[idx + 1]["doppler_hz"] + 80.0},
        ]
        pos_multi = sky.attribute_signal_to_pass(
            p0["freq_mhz"],
            None,
            None,
            pred["passes"],
            rx_xtal_uncertainty_hz=1500.0,
            observations=obs_series,
        )
        self.assertTrue(pos_multi["attributed"], msg=json.dumps(pos_multi, indent=2))
        self.assertTrue(pos_multi["doppler_rate_verified"])

        # 3. Terrestrial zero-Doppler-rate signal MUST be rejected even with exact pass freq/time/CFO!
        terr_zero_rate = sky.attribute_signal_to_pass(
            p0["freq_mhz"],
            pt["doppler_hz"],
            pt["t_utc"],
            pred["passes"],
            rx_xtal_uncertainty_hz=1500.0,
            observed_doppler_rate_hz_s=0.0,
        )
        self.assertFalse(terr_zero_rate["attributed"])
        self.assertEqual(terr_zero_rate["verdict"], "rejected_terrestrial_zero_doppler_rate")
        self.assertIsNone(terr_zero_rate["matched_pass"])

        # 4. Multi-epoch stationary terrestrial signal (constant CFO -> 0 Hz/s slope) MUST be rejected!
        terr_multi = sky.attribute_signal_to_pass(
            p0["freq_mhz"],
            pt["doppler_hz"],
            pt["t_utc"],
            pred["passes"],
            rx_xtal_uncertainty_hz=1500.0,
            observations=[
                {"obs_time_utc": tr[idx - 1]["t_utc"], "observed_cfo_hz": pt["doppler_hz"]},
                {"obs_time_utc": tr[idx]["t_utc"], "observed_cfo_hz": pt["doppler_hz"]},
                {"obs_time_utc": tr[idx + 1]["t_utc"], "observed_cfo_hz": pt["doppler_hz"]},
            ],
        )
        self.assertFalse(terr_multi["attributed"])
        self.assertEqual(terr_multi["verdict"], "rejected_terrestrial_zero_doppler_rate")

        # 5. Uncalibrated large RX XTAL uncertainty without Doppler rate -> fail-closed terrestrial ambiguous!
        ambig = sky.attribute_signal_to_pass(
            p0["freq_mhz"],
            pt["doppler_hz"],
            pt["t_utc"],
            pred["passes"],
            rx_xtal_uncertainty_hz=40_000.0,
        )
        self.assertFalse(ambig["attributed"])
        self.assertEqual(ambig["verdict"], "rejected_terrestrial_ambiguous")

        # 6. Carrier band mismatch (terrestrial LTE 2140 MHz during 137.1 MHz pass) -> rejected!
        wrong_band = sky.attribute_signal_to_pass(
            2140.0,
            pt["doppler_hz"],
            pt["t_utc"],
            pred["passes"],
            rx_xtal_uncertainty_hz=1500.0,
            observed_doppler_rate_hz_s=true_rate,
        )
        self.assertFalse(wrong_band["attributed"])
        self.assertIn("carrier_band_mismatch", wrong_band["rejection_reasons"])

        # 7. Outside pass window / below horizon (elevation <= 0) -> rejected!
        below_horizon_t = sky._parse_utc_timestamp(p0["los_utc"]) + dt.timedelta(minutes=20)
        below = sky.attribute_signal_to_pass(
            p0["freq_mhz"],
            pt["doppler_hz"],
            below_horizon_t,
            [p0],
            rx_xtal_uncertainty_hz=1500.0,
            observed_doppler_rate_hz_s=true_rate,
        )
        self.assertFalse(below["attributed"])
        self.assertIn("outside_pass_window_or_below_horizon", below["rejection_reasons"])

        # 8. Strict stale-TLE rejection when reject_stale_tle=True.
        stale_pred = sky.predict_passes(
            [sat],
            start_utc=sat.epoch_utc + dt.timedelta(hours=96.0),
            hours=24.0,
            min_elevation_deg=15.0,
            propagator="sgp4",
        )
        self.assertEqual(stale_pred["tle_staleness"]["status"], "stale")
        sp0 = stale_pred["passes"][0]
        spt = sp0["track"][max(2, len(sp0["track"]) // 4)]
        stale_rej = sky.attribute_signal_to_pass(
            sp0["freq_mhz"],
            spt["doppler_hz"],
            spt["t_utc"],
            [sp0],
            rx_xtal_uncertainty_hz=1500.0,
            observed_doppler_rate_hz_s=-12.0,
            reject_stale_tle=True,
        )
        self.assertFalse(stale_rej["attributed"])
        self.assertIn("stale_tle_rejected", stale_rej["rejection_reasons"])


class TestSecurityAndOfflineAssets(unittest.TestCase):
    """Localhost-only enforcement, path traversal rejection, and offline HTML checks."""

    def test_localhost_only_default_enforcement(self) -> None:
        self.assertEqual(ui.DEFAULT_HOST, "127.0.0.1")
        for host in ("127.0.0.1", "localhost", "::1"):
            self.assertEqual(ui.validate_bind_host(host), host)
        for bad_host in ("0.0.0.0", "192.168.1.10", "::"):
            with self.assertRaises(ValueError):
                ui.validate_bind_host(bad_host)
            self.assertEqual(ui.validate_bind_host(bad_host, allow_remote=True), bad_host)

        # CLI must refuse non-loopback bind without --allow-remote.
        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            rc = ui.main(["--host", "0.0.0.0", "--port", "0"])
        self.assertEqual(rc, 2)
        self.assertIn("Refusing non-local bind host", err_buf.getvalue())

    def test_path_traversal_helpers_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_ui_sec_") as tmp:
            root = Path(tmp).resolve()
            (root / "safe.txt").write_text("ok", encoding="utf-8")
            self.assertEqual(ui.resolve_confined_path(root, "safe.txt"), root / "safe.txt")

            bad_paths = (
                "../outside.txt",
                "..\\outside.txt",
                "..%2f..%2fetc%2fpasswd",
                "%252e%252e/secret",
                "sub/../../outside.txt",
                "/etc/passwd",
                "C:\\Windows\\win.ini",
                "safe\x00.txt",
            )
            for bad in bad_paths:
                with self.assertRaises(ui.PathTraversalError, msg=f"failed to reject {bad!r}"):
                    ui.resolve_confined_path(root, bad)

            for bad_id in ("../secret", "..%2Fsecret", "a/b", "a\\b", "bad id", ""):
                with self.assertRaises(ui.PathTraversalError, msg=f"failed to reject id {bad_id!r}"):
                    ui.validate_session_id(bad_id)

    def test_offline_static_assets_have_zero_external_cdns(self) -> None:
        static_dir = ui.STATIC_DIR
        self.assertTrue((static_dir / "index.html").is_file())
        self.assertTrue((static_dir / "style.css").is_file())
        self.assertTrue((static_dir / "app.js").is_file())

        html = (static_dir / "index.html").read_text(encoding="utf-8")
        css = (static_dir / "style.css").read_text(encoding="utf-8")
        js = (static_dir / "app.js").read_text(encoding="utf-8")

        # Zero external http:// or https:// CDN tags or imports.
        self.assertIsNone(
            re.search(r"""<(?:script|link|img|iframe)\b[^>]*\b(?:src|href)\s*=\s*["']https?://""", html, re.I)
        )
        self.assertIsNone(re.search(r"https?://", html, re.I))
        self.assertIsNone(re.search(r"https?://", css, re.I))
        self.assertIsNone(re.search(r"https?://", js, re.I))

        # Verify all 6 required tabs, visualizations, and Sprint 3 controls exist.
        for elem_id in (
            "tab-spectrum",
            "tab-waterfall",
            "tab-iq",
            "tab-cellular",
            "tab-sky",
            "tab-sessions",
            "canvas-spectrum",
            "canvas-waterfall",
            "canvas-iq-time",
            "canvas-iq-const",
            "canvas-iq-amp",
            "canvas-iq-phase",
            "svg-skyplot",
            "canvas-doppler",
            "btn-cell-decode",
            "auto-refresh-select",
            "live-acquisition-banner",
            "cell-notch-spurs",
            "cell-target-motion",
            "cell-cfo-attribution-note",
            "session-search-input",
            "session-band-filter",
            "session-decoded-only",
            "sky-propagator",
            "badge-decode-queue",
            "live-banner-metrics",
            "cell-job-status",
            "sky-staleness-banner",
            "sky-attribute-panel",
            "btn-sky-attribute",
            "sky-attribute-result",
            "insp-segments-section",
        ):
            self.assertIn(f'id="{elem_id}"', html)


class TestLiveHttpServerAllSixTabs(unittest.TestCase):
    """End-to-end ephemeral-port HTTP server tests covering all 6 tabs and security."""

    _tmp_dir: tempfile.TemporaryDirectory[str]
    _server: ui.RadioObservatoryServer
    _thread: threading.Thread
    _base_url: str
    _sessions_dir: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp_dir = tempfile.TemporaryDirectory(prefix="fg_obs_ui_test_")
        cls._sessions_dir = Path(cls._tmp_dir.name)

        # 1. Single-burst .iq8 + .json capture (synthetic 5G NR SSB PCI 507 @ 2655 MHz).
        nr_syn = sdr.synthesize_nr_burst_16msps(
            507,
            total_samples=sdr.DEFAULT_S3_BURST_SAMPLES,
            snr_db=12.0,
            cfo_hz=-35_000.0,
            sfn=612,
            seed=701,
            quantize_iq8=True,
        )
        assert nr_syn["iq8_bytes"] is not None
        sdr.save_iq8_capture(
            cls._sessions_dir / "single_nr_cap",
            nr_syn["iq8_bytes"],
            {"freq_mhz": 2655, "rate_msps": 16, "gain_mode": "auto", "gain_code": 40, "ts_us": 500_000, "gap_us": 0},
        )

        # 2. Multi-burst discontinuous .iq8 + .json capture via s3_iq_capture.MockS3IqSerial.
        mock_ser = s3_iq_capture.MockS3IqSerial(tone_mhz=1.5, amplitude=64.0, inter_burst_gap_us=12_500)
        s3_iq_capture.run_capture_session(
            ser=mock_ser,
            freq_mhz=2140,
            samples=1024,
            rate_msps=16,
            bursts=3,
            out_prefix=cls._sessions_dir / "multi_tone_cap",
        )

        # 3. Synthetic Walk Survey export bundle with walk_manifest.json + summary.json + MARKs + rx_queue_peak.
        walk_dir = cls._sessions_dir / "walk_test_bundle"
        walk_dir.mkdir(parents=True, exist_ok=True)
        summary_payload = {
            "type": "walk_survey_analysis",
            "unique_bssids": 42,
            "reliability": {
                "rx_queue_peak_max": 138,
                "queue_cap_bytes": 4096,
                "uart_dropped_max_cumulative": 0,
                "parser_errors_max": 0,
                "radio_cleanup_logged": True,
            },
            "marks": [
                {"tick": 20000, "elapsed_ms": 20000, "segment": 0, "source": "button", "detail": "lobby"},
                {"tick": 80000, "elapsed_ms": 80000, "segment": 1, "source": "scripted", "detail": "courtyard"},
            ],
            "discovery": {
                "unique_bssids_total": 42,
                "points": [
                    {"tick": 5000, "elapsed_ms": 5000, "unique_bssids": 12},
                    {"tick": 40000, "elapsed_ms": 40000, "unique_bssids": 29},
                    {"tick": 85000, "elapsed_ms": 85000, "unique_bssids": 42},
                ],
            },
        }
        summary_path = walk_dir / "summary.json"
        summary_bytes = (json.dumps(summary_payload, indent=2) + "\n").encode("utf-8")
        summary_path.write_bytes(summary_bytes)
        manifest_payload = {
            "schema_version": "walk-manifest-v1",
            "mode": "walk_survey",
            "description": "Synthetic Walk Survey test bundle with verified manifest and MARK timeline.",
            "artifact_sha256": {
                "summary.json": hashlib.sha256(summary_bytes).hexdigest(),
            },
        }
        (walk_dir / "walk_manifest.json").write_text(json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8")

        cls._server = ui.create_server(
            host="127.0.0.1",
            port=0,
            sessions_dirs=[cls._sessions_dir],
            include_example_session=True,
            include_demos=True,
            quiet=True,
        )
        host, port = cls._server.server_address[:2]
        cls._base_url = f"http://{host}:{port}"
        cls._thread = threading.Thread(target=cls._server.serve_forever, daemon=True)
        cls._thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._server.shutdown()
        cls._server.server_close()
        cls._thread.join(timeout=3.0)
        cls._tmp_dir.cleanup()

    def _request(
        self,
        path: str,
        *,
        method: str = "GET",
        body: dict[str, Any] | None = None,
    ) -> tuple[int, bytes, dict[str, str]]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(self._base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=120.0) as resp:
                return resp.status, resp.read(), dict(resp.headers.items())
        except urllib.error.HTTPError as err:
            return err.code, err.read(), dict(err.headers.items())

    def _get_json(self, path: str) -> tuple[int, dict[str, Any]]:
        st, raw, _ = self._request(path)
        return st, json.loads(raw.decode("utf-8"))

    def test_health_static_and_sessions_catalog(self) -> None:
        st_idx, html_raw, hdrs = self._request("/")
        self.assertEqual(st_idx, 200)
        self.assertIn("FlipperGotchi", html_raw.decode("utf-8"))
        self.assertIn("Content-Security-Policy", hdrs)

        st_css, _, _ = self._request("/static/style.css")
        st_js, _, _ = self._request("/static/app.js")
        self.assertEqual(st_css, 200)
        self.assertEqual(st_js, 200)

        st_h, health = self._get_json("/api/health")
        self.assertEqual(st_h, 200)
        self.assertEqual(health["status"], "ok")
        self.assertTrue(health["localhost_only"])
        self.assertTrue(health["offline_only"])
        self.assertEqual(health["dsp_backend"], "analysis/sdr_signal_analysis.py")
        self.assertEqual(health["cellular_decoder_backend"], "analysis/cellular_decoder_stress.py")

        st_s, sess_doc = self._get_json("/api/sessions")
        self.assertEqual(st_s, 200)
        ids = {s["id"] for s in sess_doc["sessions"]}
        self.assertIn("demo-lte-band1-multiburst", ids)
        self.assertIn("demo-lte-2tx-sfbc-spur", ids)
        self.assertIn("demo-nr-band7-single", ids)
        self.assertIn("demo-spur-indoor-nodecode", ids)
        self.assertIn("example-rc1-sample-session", ids)
        self.assertIn("iq-single_nr_cap", ids)
        self.assertIn("iq-multi_tone_cap", ids)
        self.assertIn("walk-walk_test_bundle", ids)

    def test_spectrum_waterfall_iq_on_continuous_and_discontinuous_captures(self) -> None:
        # Continuous single-burst capture: zero gaps, duty cycle = 1.0.
        st_wf1, wf1 = self._get_json("/api/session/iq-single_nr_cap/waterfall?fft_size=256")
        self.assertEqual(st_wf1, 200)
        self.assertTrue(wf1["iq_available"])
        self.assertFalse(wf1["has_discontinuities"])
        self.assertEqual(wf1["gap_count"], 0)
        self.assertAlmostEqual(wf1["capture_duty_cycle"], 1.0, places=5)

        # Discontinuous 3-burst capture: 2 explicit 12,500 us gaps rendered as gap rows.
        st_sp, sp = self._get_json("/api/session/iq-multi_tone_cap/spectrum?fft_size=256")
        self.assertEqual(st_sp, 200)
        self.assertTrue(sp["iq_available"])
        self.assertTrue(sp["gap_aware_averaging"])
        self.assertAlmostEqual(sp["peak_freq_hz"], 2_141_500_000.0, delta=80_000.0)
        self.assertGreaterEqual(len(sp["cfar_detections"]), 1)

        st_wf3, wf3 = self._get_json("/api/session/iq-multi_tone_cap/waterfall?fft_size=128")
        self.assertEqual(st_wf3, 200)
        self.assertTrue(wf3["has_discontinuities"])
        self.assertEqual(wf3["gap_count"], 2)
        self.assertEqual(wf3["total_gap_us"], 25_000)
        self.assertLess(wf3["capture_duty_cycle"], 0.05)
        gap_rows = [r for r in wf3["rows"] if r["type"] == "gap"]
        self.assertEqual(len(gap_rows), 2)
        self.assertTrue(all(r["duration_us"] == 12_500 for r in gap_rows))

        # IQ Explorer on burst 0 and burst 3 of multi-burst LTE demo (burst 3 has mild clipping + DC offset).
        st_iq0, iq0 = self._get_json("/api/session/demo-lte-band1-multiburst/iq?burst=0")
        self.assertEqual(st_iq0, 200)
        self.assertTrue(iq0["iq_available"])
        self.assertGreater(iq0["metrics"]["dc_offset_mag"], 10.0)
        self.assertGreater(len(iq0["constellation_points"]), 32)
        self.assertEqual(len(iq0["amplitude_histogram"]["counts"]), 24)
        self.assertEqual(len(iq0["phase_histogram"]["counts"]), 24)

        st_iq3, iq3 = self._get_json("/api/session/demo-lte-band1-multiburst/iq?burst=3")
        self.assertEqual(st_iq3, 200)
        self.assertGreater(iq3["metrics"]["clipping_pct"], 0.0)

    def test_cellular_decode_and_on_demand_trigger_with_honest_no_indoor_decode(self) -> None:
        # 1. Demo multi-burst LTE: 3 decoded PCI 149 bursts + 1 honest no_indoor_decode burst.
        st_ce, ce = self._get_json("/api/session/demo-lte-band1-multiburst/cellular?standard=lte&max_cfo_hz=60000")
        self.assertEqual(st_ce, 200)
        self.assertEqual(ce["verdict"], "decoded")
        self.assertEqual(ce["summary"]["decoded_bursts"], 3)
        self.assertEqual(ce["summary"]["no_decode_bursts"], 1)
        self.assertEqual(ce["bursts"][0]["pci"], 149)
        self.assertEqual(ce["bursts"][0]["sfn"], 348)
        self.assertEqual(ce["bursts"][0]["bw_mhz"], 10.0)
        self.assertAlmostEqual(ce["bursts"][0]["xtal_ppm"], 42_000.0 / 2140.0, delta=0.5)
        self.assertEqual(ce["bursts"][2]["verdict"], "no_indoor_decode")
        self.assertIsNone(ce["bursts"][2]["pci"])

        # 2. On-demand POST decode trigger on disk single-burst 5G NR capture.
        st_nr, nr_raw, _ = self._request(
            "/api/session/iq-single_nr_cap/cellular",
            method="POST",
            body={"standard": "nr", "max_cfo_hz": 60000, "decimator": "fir", "remove_dc": True},
        )
        self.assertEqual(st_nr, 200)
        nr = json.loads(nr_raw.decode("utf-8"))
        self.assertTrue(nr["rerun_triggered"])
        self.assertEqual(nr["verdict"], "decoded")
        self.assertEqual(nr["bursts"][0]["standard"], "NR")
        self.assertEqual(nr["bursts"][0]["pci"], 507)
        self.assertEqual(nr["bursts"][0]["sfn"], 612)
        self.assertAlmostEqual(nr["bursts"][0]["xtal_ppm"], -35_000.0 / 2655.0, delta=0.5)

        # 3. Indoor spur-only negative control must honestly report no_indoor_decode.
        st_neg, neg = self._get_json("/api/session/demo-spur-indoor-nodecode/cellular?standard=lte&max_cfo_hz=60000")
        self.assertEqual(st_neg, 200)
        self.assertEqual(neg["verdict"], "no_indoor_decode")
        self.assertEqual(neg["summary"]["decoded_bursts"], 0)
        self.assertTrue(all(b["verdict"] == "no_indoor_decode" for b in neg["bursts"]))

        # 4. WP3 hardened 2-TX SFBC Alamouti + EVA + DC + narrowband spur decoded via UI API.
        st_2tx, raw_2tx, _ = self._request(
            "/api/session/demo-lte-2tx-sfbc-spur/cellular",
            method="POST",
            body={
                "standard": "lte",
                "max_cfo_hz": 60000,
                "decimator": "fir",
                "remove_dc": True,
                "notch_spurs": True,
                "target_motion": "static_terrestrial",
            },
        )
        self.assertEqual(st_2tx, 200)
        doc_2tx = json.loads(raw_2tx.decode("utf-8"))
        self.assertEqual(doc_2tx["decoder_backend"], "analysis/cellular_decoder_stress.py")
        self.assertEqual(doc_2tx["verdict"], "decoded")
        self.assertEqual(doc_2tx["summary"]["decoded_bursts"], 3)
        self.assertTrue(doc_2tx["summary"]["consensus_locked"])
        self.assertEqual(doc_2tx["summary"]["consensus_pci"], 217)
        self.assertTrue(doc_2tx["summary"]["consensus_mib_valid"])
        self.assertIn(2, doc_2tx["summary"]["tx_ports_detected"])
        self.assertGreaterEqual(doc_2tx["summary"]["total_notches_applied"], 3)
        self.assertGreater(doc_2tx["summary"]["max_spur_suppression_db"], 15.0)
        self.assertIn("RX_XTAL", doc_2tx["rx_xtal_vs_center_vs_doppler"])
        self.assertTrue(doc_2tx["cfo_decomposition"]["xtal_attribution_valid"])
        self.assertAlmostEqual(doc_2tx["summary"]["median_apparent_ppm"], 36_000.0 / 2140.0, delta=0.5)
        for b in doc_2tx["bursts"]:
            self.assertEqual(b["pci"], 217)
            self.assertEqual(b["tx_ports"], 2)
            self.assertGreaterEqual(b["notches_applied"], 1)
            self.assertGreater(b["spur_suppression_db"], 10.0)
            self.assertIsNotNone(b["apparent_cfo_hz"])
            self.assertIsNotNone(b["apparent_ppm"])
            self.assertIn("RX_XTAL", b["rx_xtal_vs_center_vs_doppler"])

        # 5. Moving / LEO Doppler target_motion must flag CFO attribution as CONFOUNDED.
        st_leo, raw_leo, _ = self._request(
            "/api/session/demo-lte-2tx-sfbc-spur/cellular",
            method="POST",
            body={
                "standard": "lte",
                "max_cfo_hz": 60000,
                "target_motion": "moving_or_leo",
                "doppler_hz": 12000.0,
            },
        )
        self.assertEqual(st_leo, 200)
        doc_leo = json.loads(raw_leo.decode("utf-8"))
        self.assertFalse(doc_leo["cfo_decomposition"]["xtal_attribution_valid"])
        self.assertIn("CONFOUNDED", doc_leo["rx_xtal_vs_center_vs_doppler"])
        self.assertIn("doppler_shift", doc_leo["cfo_decomposition"]["confounders"])
        self.assertAlmostEqual(
            doc_leo["cfo_decomposition"]["estimated_rx_xtal_hz"],
            doc_leo["cfo_decomposition"]["apparent_cfo_hz"] - 12000.0,
            delta=0.5,
        )

    def test_live_dynamic_rescan_status_and_session_search_filters(self) -> None:
        # 1. Verify initial /api/live/status returns idle when no live_status.json exists yet.
        st_l0, l0 = self._get_json("/api/live/status")
        self.assertEqual(st_l0, 200)
        self.assertFalse(l0["active"])
        self.assertEqual(l0["run_count"], 0)

        # 2. Dynamically create a new disk 2-TX SFBC + spur capture AND an observatory bundle
        #    with live_status.json AFTER server start (no server restart!).
        syn_2tx = cell_stress.synthesize_lte_multiport_burst_16msps(
            389,
            num_tx_ports=2,
            channel_profile="eva",
            snr_db=12.0,
            cfo_hz=-29_000.0,
            dl_bw_mhz=10.0,
            sfn=772,
            dc_offset_lsb=complex(32.0, -18.0),
            spurs=((250_000.0, 20.0),),
            quantize_iq8=True,
            seed=931,
        )
        assert syn_2tx["iq8_bytes"] is not None
        dyn_prefix = self._sessions_dir / "dynamic_2tx_sfbc_cap"
        sdr.save_iq8_capture(
            dyn_prefix,
            syn_2tx["iq8_bytes"],
            {"freq_mhz": 2140, "rate_msps": 16, "gain_mode": "auto", "gain_code": 41, "ts_us": 900_000, "gap_us": 0},
        )

        obs_dir = self._sessions_dir / "obs_20261229_150000Z_mock_eu_band1"
        (obs_dir / "captures").mkdir(parents=True, exist_ok=True)
        sdr.save_iq8_capture(
            obs_dir / "captures" / "cand_01_2140mhz_b00_seq0001",
            syn_2tx["iq8_bytes"],
            {"freq_mhz": 2140, "rate_msps": 16, "gain_mode": "auto", "gain_code": 41, "ts_us": 1_000_000, "gap_us": 0},
        )
        (obs_dir / "live_status.json").write_text(
            json.dumps({
                "run_id": obs_dir.name,
                "state": "capturing",
                "phase": "capture",
                "source": "mock",
                "band": "EU LTE Band 1 / NR n1 DL",
                "cycle": 2,
                "cycles_total": 5,
                "current_freq_mhz": 2140.0,
                "bursts_captured": 1,
                "lte_pci_detected": 1,
                "lte_mib_decoded": 1,
                "nr_pci_detected": 0,
                "nr_mib_decoded": 0,
                "failures_count": 0,
                "updated_at_utc": "2026-12-29T15:00:10Z",
            }, indent=2) + "\n",
            encoding="utf-8",
        )
        (obs_dir / "observatory_summary.json").write_text(
            json.dumps({
                "schema_version": "fg-observatory-v1",
                "run_id": obs_dir.name,
                "source": "mock",
                "band_plan": {"band": "eu_band1", "label": "EU LTE Band 1 / NR n1 DL"},
                "totals": {
                    "bursts_captured": 1,
                    "lte_pci_detected": 1,
                    "lte_mib_decoded": 1,
                    "nr_pci_detected": 0,
                    "nr_mib_decoded": 0,
                    "failures_count": 0,
                },
            }, indent=2) + "\n",
            encoding="utf-8",
        )

        try:
            # Server detects new files immediately via GET /api/sessions & /api/live/status!
            st_live, live_doc = self._get_json("/api/live/status")
            self.assertEqual(st_live, 200)
            self.assertTrue(live_doc["active"])
            self.assertEqual(live_doc["state"], "capturing")
            self.assertEqual(live_doc["latest"]["run_id"], obs_dir.name)
            self.assertEqual(live_doc["latest"]["cycle"], 2)
            self.assertEqual(live_doc["latest"]["matched_session_id"], f"obs-{obs_dir.name}")

            # Dynamic capture is immediately decodable via WP3 cellular API (2-TX SFBC + spur)!
            st_dyn_c, dyn_c = self._get_json("/api/session/iq-dynamic_2tx_sfbc_cap/cellular?standard=lte")
            self.assertEqual(st_dyn_c, 200)
            self.assertEqual(dyn_c["verdict"], "decoded")
            self.assertEqual(dyn_c["bursts"][0]["pci"], 389)
            self.assertEqual(dyn_c["bursts"][0]["tx_ports"], 2)
            self.assertGreaterEqual(dyn_c["bursts"][0]["notches_applied"], 1)

            # Query filtering: q=, kind=, band=, decoded_only=
            st_q1, q1 = self._get_json("/api/sessions?q=dynamic_2tx")
            self.assertEqual(st_q1, 200)
            self.assertEqual([s["id"] for s in q1["sessions"]], ["iq-dynamic_2tx_sfbc_cap"])

            st_k1, k1 = self._get_json("/api/sessions?kind=observatory_run")
            self.assertEqual(st_k1, 200)
            self.assertEqual([s["id"] for s in k1["sessions"]], [f"obs-{obs_dir.name}"])

            st_b7, b7 = self._get_json("/api/sessions?band=eu_band7")
            self.assertEqual(st_b7, 200)
            b7_ids = {s["id"] for s in b7["sessions"]}
            self.assertIn("demo-nr-band7-single", b7_ids)
            self.assertIn("iq-single_nr_cap", b7_ids)
            self.assertNotIn("demo-lte-band1-multiburst", b7_ids)

            st_dec, dec_doc = self._get_json("/api/sessions?decoded_only=1&band=eu_band1")
            self.assertEqual(st_dec, 200)
            dec_ids = {s["id"] for s in dec_doc["sessions"]}
            self.assertIn("demo-lte-band1-multiburst", dec_ids)
            self.assertIn("demo-lte-2tx-sfbc-spur", dec_ids)
            self.assertIn(f"obs-{obs_dir.name}", dec_ids)
            self.assertNotIn("demo-spur-indoor-nodecode", dec_ids)

            # Update live_status.json to completed and append a 2nd burst -> cache auto-invalidates!
            sdr.save_iq8_capture(
                obs_dir / "captures" / "cand_01_2140mhz_b01_seq0002",
                syn_2tx["iq8_bytes"],
                {"freq_mhz": 2140, "rate_msps": 16, "gain_mode": "auto", "gain_code": 41, "ts_us": 1_050_000, "gap_us": 48_976},
            )
            (obs_dir / "live_status.json").write_text(
                json.dumps({
                    "run_id": obs_dir.name,
                    "state": "completed",
                    "source": "mock",
                    "band": "EU LTE Band 1 / NR n1 DL",
                    "cycle": 5,
                    "cycles_total": 5,
                    "bursts_captured": 2,
                    "lte_pci_detected": 2,
                    "lte_mib_decoded": 2,
                    "updated_at_utc": "2026-12-29T15:01:00Z",
                }, indent=2) + "\n",
                encoding="utf-8",
            )
            st_live2, live2 = self._get_json("/api/live/status")
            self.assertEqual(st_live2, 200)
            self.assertFalse(live2["active"])
            self.assertEqual(live2["state"], "completed")

            st_ov2, ov2 = self._get_json(f"/api/session/obs-{obs_dir.name}/overview")
            self.assertEqual(st_ov2, 200)
            self.assertEqual(ov2["burst_count"], 2)

            # Regression test for exact fg-observatory-live-v1 schema emitted by observatory_pipeline.py:
            # cycle_current, cycles_target (including 0 = continuous), current_candidate_freq_mhz,
            # last_event, and nested device_state.{rf_owner, baud}.
            (obs_dir / "live_status.json").write_text(
                json.dumps({
                    "schema_version": "fg-observatory-live-v1",
                    "run_id": obs_dir.name,
                    "source": "mock",
                    "band": "eu_band1",
                    "state": "capturing",
                    "phase": "candidate_capture",
                    "cycle_current": 2,
                    "cycles_target": 0,
                    "cycles_completed": 1,
                    "current_candidate_freq_mhz": 2140.0,
                    "last_event": "candidate_batch_checkpoint",
                    "totals": {
                        "bursts_captured": 10,
                        "lte_pci_detected": 4,
                        "lte_mib_decoded": 2,
                        "nr_pci_detected": 0,
                        "nr_mib_decoded": 0,
                        "failures_count": 0,
                    },
                    "device_state": {
                        "rf_owner": "SDR_RX",
                        "baud": 1000000,
                    },
                    "updated_at_utc": "2026-12-29T15:02:00Z",
                }, indent=2) + "\n",
                encoding="utf-8",
            )
            st_v1, live_v1 = self._get_json("/api/live/status")
            self.assertEqual(st_v1, 200)
            self.assertTrue(live_v1["active"])
            latest_v1 = live_v1["latest"]
            self.assertEqual(latest_v1["cycle"], 2)
            self.assertEqual(latest_v1["cycles_total"], 0)
            self.assertEqual(latest_v1["cycles_completed"], 1)
            self.assertEqual(latest_v1["current_freq_mhz"], 2140.0)
            self.assertEqual(latest_v1["rf_owner"], "SDR_RX")
            self.assertEqual(latest_v1["baud"], 1000000)
            self.assertEqual(latest_v1["message"], "candidate_batch_checkpoint")
            self.assertEqual(latest_v1["last_event"], "candidate_batch_checkpoint")
            self.assertEqual(latest_v1["bursts_captured"], 10)
            self.assertEqual(latest_v1["lte_mib_decoded"], 2)

            # Completed finite multi-cycle fg-observatory-live-v1 checkpoint:
            (obs_dir / "live_status.json").write_text(
                json.dumps({
                    "schema_version": "fg-observatory-live-v1",
                    "run_id": obs_dir.name,
                    "source": "mock",
                    "band": "eu_band1",
                    "state": "completed",
                    "cycle_current": 2,
                    "cycles_target": 2,
                    "cycles_completed": 2,
                    "current_candidate_freq_mhz": None,
                    "last_event": "run_completed",
                    "device_state": {
                        "rf_owner": "IDLE",
                        "baud": 115200,
                    },
                    "updated_at_utc": "2026-12-29T15:03:00Z",
                }, indent=2) + "\n",
                encoding="utf-8",
            )
            st_v1_done, live_v1_done = self._get_json("/api/live/status")
            self.assertEqual(st_v1_done, 200)
            self.assertFalse(live_v1_done["active"])
            latest_done = live_v1_done["latest"]
            self.assertEqual(latest_done["cycle"], 2)
            self.assertEqual(latest_done["cycles_total"], 2)
            self.assertEqual(latest_done["rf_owner"], "IDLE")
            self.assertEqual(latest_done["baud"], 115200)
            self.assertEqual(latest_done["message"], "run_completed")
        finally:
            # Clean up dynamic test artifacts so test order independence holds.
            for p in (dyn_prefix.with_suffix(".iq8"), dyn_prefix.with_suffix(".json")):
                if p.exists():
                    p.unlink()
            if obs_dir.exists():
                import shutil
                shutil.rmtree(obs_dir)

    def test_sky_passes_endpoint_and_custom_tle_post(self) -> None:
        st, doc = self._get_json(
            "/api/sky/passes?lat=43.2965&lon=5.3698&hours=12&freq_mhz=145.8&start_utc=2026-12-29T00:00:00Z"
        )
        self.assertEqual(st, 200)
        self.assertEqual(doc["observer"]["name"], "Marseille")
        self.assertGreaterEqual(doc["pass_count"], 5)
        first = doc["passes"][0]
        self.assertEqual(first["freq_mhz"], 145.8)
        self.assertGreater(len(first["track"]), 10)

        # POST custom TLE.
        sat = sky.get_builtin_catalog()[0]
        st_p, raw_p, _ = self._request(
            "/api/sky/passes",
            method="POST",
            body={
                "lat": 48.8566,
                "lon": 2.3522,
                "hours": 12,
                "freq_mhz": 137.1,
                "start_utc": "2026-12-29T00:00:00Z",
                "tle_text": f"CUSTOM-SAT\n{sat.line1}\n{sat.line2}",
            },
        )
        self.assertEqual(st_p, 200)
        pdoc = json.loads(raw_p.decode("utf-8"))
        self.assertEqual(pdoc["catalog"][0]["name"], "CUSTOM-SAT")
        self.assertGreaterEqual(pdoc["pass_count"], 1)

        # Verify SGP4 clean-room propagator selectable over HTTP API + TLE staleness surfacing.
        st_sgp, sgp_doc = self._get_json(
            "/api/sky/passes?lat=43.2965&lon=5.3698&hours=12&freq_mhz=137.1&start_utc=2026-12-29T00:00:00Z&propagator=sgp4"
        )
        self.assertEqual(st_sgp, 200)
        self.assertEqual(sgp_doc["propagator"], "sgp4_wgs72_cleanroom")
        self.assertGreaterEqual(sgp_doc["pass_count"], 5)
        self.assertEqual(sgp_doc["tle_staleness"]["status"], "aging")  # 60 h after 2026-12-26T12:00Z
        self.assertIn("tle_staleness_status", sgp_doc["passes"][0])

        st_fresh, fresh_doc = self._get_json(
            "/api/sky/passes?lat=43.2965&lon=5.3698&hours=12&freq_mhz=137.1&start_utc=2026-12-27T00:00:00Z&propagator=sgp4"
        )
        self.assertEqual(st_fresh, 200)
        self.assertEqual(fresh_doc["tle_staleness"]["status"], "fresh")

        st_stale, stale_doc = self._get_json(
            "/api/sky/passes?lat=43.2965&lon=5.3698&hours=12&freq_mhz=137.1&start_utc=2026-12-31T00:00:00Z&propagator=sgp4"
        )
        self.assertEqual(st_stale, 200)
        self.assertEqual(stale_doc["tle_staleness"]["status"], "stale")

        # POST & GET /api/sky/attribute: positive pass match vs terrestrial zero-Doppler-rate rejection.
        p0 = fresh_doc["passes"][0]
        tr = p0["track"]
        mid_i = max(1, len(tr) // 4)
        pt = tr[mid_i]
        dt_s = max(1.0, float(tr[mid_i + 1]["t_offset_s"]) - float(tr[mid_i - 1]["t_offset_s"]))
        true_rate = (float(tr[mid_i + 1]["doppler_hz"]) - float(tr[mid_i - 1]["doppler_hz"])) / dt_s

        st_ap, raw_ap, _ = self._request(
            "/api/sky/attribute",
            method="POST",
            body={
                "observed_freq_mhz": p0["freq_mhz"],
                "observed_cfo_hz": pt["doppler_hz"],
                "obs_time_utc": pt["t_utc"],
                "observed_doppler_rate_hz_s": true_rate,
                "rx_xtal_uncertainty_hz": 1500.0,
                "passes": [p0],
            },
        )
        self.assertEqual(st_ap, 200)
        ap_doc = json.loads(raw_ap.decode("utf-8"))
        self.assertTrue(ap_doc["attributed"])
        self.assertEqual(ap_doc["matched_pass"]["pass_id"], p0["pass_id"])

        st_at, raw_at, _ = self._request(
            "/api/sky/attribute",
            method="POST",
            body={
                "observed_freq_mhz": p0["freq_mhz"],
                "observed_cfo_hz": pt["doppler_hz"],
                "obs_time_utc": pt["t_utc"],
                "observed_doppler_rate_hz_s": 0.0,
                "rx_xtal_uncertainty_hz": 1500.0,
                "passes": [p0],
            },
        )
        self.assertEqual(st_at, 200)
        at_doc = json.loads(raw_at.decode("utf-8"))
        self.assertFalse(at_doc["attributed"])
        self.assertEqual(at_doc["verdict"], "rejected_terrestrial_zero_doppler_rate")

        # GET /api/sky/attribute server-computed passes check (terrestrial zero rate rejected).
        st_get_attr, get_attr_doc = self._get_json(
            f"/api/sky/attribute?observed_freq_mhz={p0['freq_mhz']}&observed_cfo_hz={pt['doppler_hz']}"
            f"&obs_time_utc={pt['t_utc']}&observed_doppler_rate_hz_s=0&rx_xtal_uncertainty_hz=1500"
        )
        self.assertEqual(st_get_attr, 200)
        self.assertFalse(get_attr_doc["attributed"])

        # Invalid lat returns 400.
        st_bad, _ = self._get_json("/api/sky/passes?lat=120.0")
        self.assertEqual(st_bad, 400)

    def test_async_cellular_job_queue_serialization_and_429_backpressure(self) -> None:
        # 1. End-to-end async POST (202) -> poll GET /api/jobs/<id> -> completed on main server.
        st_sub, raw_sub, _ = self._request(
            "/api/session/demo-nr-band7-single/cellular?async=1",
            method="POST",
            body={"standard": "nr", "max_cfo_hz": 60000, "decimator": "fir", "remove_dc": True},
        )
        self.assertEqual(st_sub, 202)
        sub_doc = json.loads(raw_sub.decode("utf-8"))
        job_id = sub_doc["job_id"]
        self.assertTrue(sub_doc["accepted"])
        self.assertEqual(sub_doc["job_url"], f"/api/jobs/{job_id}")
        self.assertEqual(sub_doc["queue"]["max_workers"], 1)
        self.assertEqual(sub_doc["queue"]["max_pending"], 8)

        final_doc: dict[str, Any] = {}
        deadline = time.monotonic() + 90.0
        while time.monotonic() < deadline:
            st_j, final_doc = self._get_json(f"/api/jobs/{job_id}")
            self.assertEqual(st_j, 200)
            if final_doc["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        self.assertEqual(final_doc.get("status"), "completed")
        self.assertEqual(final_doc["job"]["result"]["verdict"], "decoded")
        self.assertEqual(final_doc["job"]["result"]["bursts"][0]["pci"], 507)

        st_jl, jl_doc = self._get_json("/api/jobs")
        self.assertEqual(st_jl, 200)
        self.assertTrue(any(j["job_id"] == job_id for j in jl_doc["jobs"]))
        self.assertEqual(jl_doc["queue"]["max_workers"], 1)
        self.assertLessEqual(jl_doc["queue"]["max_concurrent_observed"], 1)

        # Missing job -> 404, traversal job id -> 403.
        st_j404, _ = self._get_json("/api/jobs/decode-99999")
        self.assertEqual(st_j404, 404)
        st_j403, _, _ = self._request("/api/jobs/..%2Fsecret")
        self.assertEqual(st_j403, 403)

        # 2. Dedicated ephemeral server testing strict serialization (max_workers=1) and HTTP 429 bound (max_pending=8).
        bp_srv = ui.create_server(
            host="127.0.0.1",
            port=0,
            sessions_dirs=[],
            include_example_session=False,
            include_demos=True,
            decode_max_pending=8,
            quiet=True,
        )
        bp_host, bp_port = bp_srv.server_address[:2]
        bp_base = f"http://{bp_host}:{bp_port}"
        bp_thread = threading.Thread(target=bp_srv.serve_forever, daemon=True)
        bp_thread.start()

        def _bp_req(path: str, method: str = "GET", body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any], dict[str, str]]:
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"} if data is not None else {}
            req = urllib.request.Request(bp_base + path, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=30.0) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8")), dict(resp.headers.items())
            except urllib.error.HTTPError as err:
                return err.code, json.loads(err.read().decode("utf-8")), dict(err.headers.items())

        gate = threading.Event()
        first_started = threading.Event()
        active_lock = threading.Lock()
        active_now = 0
        peak_active = 0

        def _gated_decode(*args: Any, **kwargs: Any) -> dict[str, Any]:
            nonlocal active_now, peak_active
            with active_lock:
                active_now += 1
                if active_now > peak_active:
                    peak_active = active_now
            first_started.set()
            gate.wait(timeout=10.0)
            with active_lock:
                active_now -= 1
            return {
                "schema": "fg-observatory-cellular-v2",
                "verdict": "decoded",
                "summary": {"burst_count": 1, "decoded_bursts": 1, "unique_pcis": ["NR PCI 507"]},
                "bursts": [],
            }

        try:
            with mock.patch.object(bp_srv.store, "_compute_cellular_uncached", side_effect=_gated_decode):
                # Job #1 starts running immediately and blocks on `gate`.
                st1, d1, _ = _bp_req("/api/session/demo-nr-band7-single/cellular?async=1", method="POST", body={"standard": "nr"})
                self.assertEqual(st1, 202)
                self.assertTrue(first_started.wait(timeout=5.0))

                # Fill all 8 pending slots -> all 8 return 202 Accepted.
                queued_ids = [d1["job_id"]]
                for _ in range(8):
                    st_q, d_q, _ = _bp_req("/api/session/demo-nr-band7-single/cellular?async=1", method="POST", body={"standard": "nr"})
                    self.assertEqual(st_q, 202)
                    queued_ids.append(d_q["job_id"])

                # 10th async request exceeds max_pending=8 -> rejected with 429 Too Many Requests!
                st_429, d_429, hdrs_429 = _bp_req(
                    "/api/session/demo-nr-band7-single/cellular?async=1", method="POST", body={"standard": "nr"}
                )
                self.assertEqual(st_429, 429)
                self.assertEqual(d_429["code"], "decode_queue_full")
                self.assertEqual(d_429["queue"]["pending_count"], 8)
                self.assertEqual(d_429["queue"]["max_pending"], 8)
                self.assertEqual(d_429["queue"]["jobs_rejected_429"], 1)
                self.assertIn("Retry-After", hdrs_429)

                # Synchronous POST while queue is full ALSO rejects cleanly with 429 (no bypass/CPU storm!).
                st_sync_429, d_sync_429, _ = _bp_req(
                    "/api/session/demo-nr-band7-single/cellular", method="POST", body={"standard": "nr"}
                )
                self.assertEqual(st_sync_429, 429)
                self.assertEqual(d_sync_429["queue"]["jobs_rejected_429"], 2)

                # Release worker barrier and verify all 9 accepted jobs complete serially (peak_active == 1).
                gate.set()
                for jid in queued_ids:
                    dl = time.monotonic() + 10.0
                    st_fin = ""
                    while time.monotonic() < dl:
                        st_g, d_g, _ = _bp_req(f"/api/jobs/{jid}")
                        self.assertEqual(st_g, 200)
                        st_fin = d_g["status"]
                        if st_fin == "completed":
                            break
                        time.sleep(0.02)
                    self.assertEqual(st_fin, "completed")

                self.assertEqual(peak_active, 1)
                _, jobs_fin, _ = _bp_req("/api/jobs")
                self.assertEqual(jobs_fin["queue"]["max_concurrent_observed"], 1)
                self.assertEqual(jobs_fin["queue"]["high_water_pending"], 8)
                self.assertEqual(jobs_fin["queue"]["jobs_completed"], 9)
                self.assertEqual(jobs_fin["queue"]["jobs_rejected_429"], 2)
        finally:
            gate.set()
            bp_srv.shutdown()
            bp_srv.server_close()
            bp_thread.join(timeout=3.0)

    def test_segmented_long_run_bundle_live_metrics_and_predecoded_disk_reuse(self) -> None:
        # Build a realistic Sprint 4 segmented long-run bundle matching segments_index.json + segments/seg_NNNN/ contract.
        seg_bundle = self._sessions_dir / "obs_20261230_140000Z_mock_segmented_b1"
        seg1_dir = seg_bundle / "segments" / "seg_0001"
        seg2_dir = seg_bundle / "segments" / "seg_0002"
        seg1_dir.mkdir(parents=True, exist_ok=True)
        seg2_dir.mkdir(parents=True, exist_ok=True)

        syn_lte = sdr.synthesize_lte_burst_16msps(
            149,
            total_samples=sdr.DEFAULT_S3_BURST_SAMPLES,
            snr_db=12.0,
            cfo_hz=36_000.0,
            subframe=0,
            include_pbch=True,
            dl_bw_mhz=10.0,
            sfn=348,
            seed=991,
            quantize_iq8=True,
        )
        assert syn_lte["iq8_bytes"] is not None
        raw_b = bytes(syn_lte["iq8_bytes"])
        crc_b = sdr.iq8_crc32_hex(raw_b)

        def _write_seg_iq(sdir: Path, seq_base: int, ts_base: int) -> None:
            iq_bytes = raw_b + raw_b
            (sdir / "segment_iq.iq8").write_bytes(iq_bytes)
            sidecar = {
                "schema_version": "fg-s3-iq8-v1",
                "iq_file": "segment_iq.iq8",
                "freq_mhz": 2140,
                "rate_msps": 16,
                "samples_per_burst": sdr.DEFAULT_S3_BURST_SAMPLES,
                "overall_crc32": sdr.iq8_crc32_hex(iq_bytes),
                "bursts": [
                    {
                        "seq": seq_base,
                        "ts_us": ts_base,
                        "freq_mhz": 2140,
                        "rate_msps": 16,
                        "samples": sdr.DEFAULT_S3_BURST_SAMPLES,
                        "bytes": len(raw_b),
                        "byte_offset": 0,
                        "capture_us": 1024,
                        "gap_us": 0 if seq_base == 0 else 91_000,
                        "crc32": crc_b,
                        "pll_in_window": True,
                        "gain_mode": "auto",
                        "gain_code": 42,
                        "clipped": 0,
                        "iq_fmt": "iq8_qneg",
                    },
                    {
                        "seq": seq_base + 1,
                        "ts_us": ts_base + 92_024,
                        "freq_mhz": 2140,
                        "rate_msps": 16,
                        "samples": sdr.DEFAULT_S3_BURST_SAMPLES,
                        "bytes": len(raw_b),
                        "byte_offset": len(raw_b),
                        "capture_us": 1024,
                        "gap_us": 91_000,
                        "crc32": crc_b,
                        "pll_in_window": True,
                        "gain_mode": "auto",
                        "gain_code": 42,
                        "clipped": 0,
                        "iq_fmt": "iq8_qneg",
                    },
                ],
            }
            (sdir / "segment_iq.json").write_text(json.dumps(sidecar, indent=2) + "\n", encoding="utf-8")

        def _predecoded_burst_entry(seq: int, ts_us: int, sfn: int) -> dict[str, Any]:
            return {
                "seq": seq,
                "ts_us": ts_us,
                "capture_us": 1024,
                "gap_us": 0 if seq == 0 else 91_000,
                "samples": sdr.DEFAULT_S3_BURST_SAMPLES,
                "freq_mhz": 2140,
                "notches_applied": 1,
                "spur_suppression_db": 18.5,
                "tx_ports": 1,
                "spectrum": {"snr_db": 14.2},
                "iq_explorer": {"dc_offset_mag": 12.1},
                "noise_spur_clipping": {"clipping_pct": 0.0},
                "lte": {
                    "detected": True,
                    "pss_detected": True,
                    "sss_detected": True,
                    "mib_decoded": True,
                    "pci": 149,
                    "nid1": 49,
                    "nid2": 2,
                    "subframe": 0,
                    "tx_ports": 1,
                    "num_tx_ports": 1,
                    "pbch_equalizer": "crs_1tx_mmse",
                    "cfo_hz": 36_000.0,
                    "pss_papr_db": 11.4,
                    "pss_corr_mag": 0.88,
                    "sss_score": 0.79,
                    "mib": {"sfn": sfn, "dl_bw_mhz": 10.0, "num_tx_ports": 1},
                },
                "nr": {
                    "detected": False,
                    "pss_detected": False,
                    "sss_detected": False,
                    "mib_decoded": False,
                    "pci": None,
                    "cfo_hz": 0.0,
                    "pss_papr_db": 2.1,
                    "sss_score": 0.05,
                    "mib": None,
                },
                "verdict": "lte_mib_pci149",
            }

        _write_seg_iq(seg1_dir, 0, 1_000_000)
        _write_seg_iq(seg2_dir, 2, 1_200_000)

        (seg1_dir / "decode_result.json").write_text(
            json.dumps({
                "segment_id": "seg_0001",
                "decode_mode": "async_process",
                "decoded_at_utc": "2026-12-30T14:01:30Z",
                "decode_elapsed_s": 0.42,
                "bursts_decoded": 2,
                "lte_pci_detected": 2,
                "lte_mib_decoded": 2,
                "nr_pci_detected": 0,
                "nr_mib_decoded": 0,
                "bursts": [
                    _predecoded_burst_entry(0, 1_000_000, 348),
                    _predecoded_burst_entry(1, 1_092_024, 352),
                ],
            }, indent=2) + "\n",
            encoding="utf-8",
        )
        (seg2_dir / "decode_result.json").write_text(
            json.dumps({
                "segment_id": "seg_0002",
                "decode_mode": "async_process",
                "decoded_at_utc": "2026-12-30T14:03:05Z",
                "decode_elapsed_s": 0.39,
                "bursts_decoded": 2,
                "lte_pci_detected": 2,
                "lte_mib_decoded": 2,
                "nr_pci_detected": 0,
                "nr_mib_decoded": 0,
                "bursts": [
                    _predecoded_burst_entry(2, 1_200_000, 356),
                    _predecoded_burst_entry(3, 1_292_024, 360),
                ],
            }, indent=2) + "\n",
            encoding="utf-8",
        )

        (seg_bundle / "segments_index.json").write_text(
            json.dumps({
                "schema_version": "fg-observatory-segments-index-v1",
                "run_id": seg_bundle.name,
                "source": "mock",
                "band": "eu_band1",
                "band_label": "EU LTE Band 1 / NR n1 DL",
                "decode_mode": "async_process",
                "phase_mode": "jitter",
                "segment_bursts": 2,
                "elapsed_s": 185.5,
                "duration_s": 1800.0,
                "disk_used_bytes": 4_456_448,
                "disk_used_mb": 4.25,
                "max_disk_mb": 512.0,
                "budget_stop_reason": None,
                "segments_count": 2,
                "segments_decoded": 2,
                "segments_pending": 0,
                "segments_deferred": 0,
                "total_bursts": 4,
                "segments": [
                    {
                        "segment_id": "seg_0001",
                        "segment_index": 1,
                        "segment_dir": "segments/seg_0001",
                        "cycle_index": 1,
                        "freq_mhz": 2140.0,
                        "rate_msps": 16,
                        "bursts_count": 2,
                        "iq_meta_file": "segments/seg_0001/segment_iq.json",
                        "decode_file": "segments/seg_0001/decode_result.json",
                        "decode_status": "completed",
                        "bytes_on_disk": 66_000,
                        "lte_pci_detected": 2,
                        "lte_mib_decoded": 2,
                        "nr_pci_detected": 0,
                        "nr_mib_decoded": 0,
                    },
                    {
                        "segment_id": "seg_0002",
                        "segment_index": 2,
                        "segment_dir": "segments/seg_0002",
                        "cycle_index": 1,
                        "freq_mhz": 2140.0,
                        "rate_msps": 16,
                        "bursts_count": 2,
                        "iq_meta_file": "segments/seg_0002/segment_iq.json",
                        "decode_file": "segments/seg_0002/decode_result.json",
                        "decode_status": "completed",
                        "bytes_on_disk": 66_000,
                        "lte_pci_detected": 2,
                        "lte_mib_decoded": 2,
                        "nr_pci_detected": 0,
                        "nr_mib_decoded": 0,
                    },
                ],
            }, indent=2) + "\n",
            encoding="utf-8",
        )
        (seg_bundle / "live_status.json").write_text(
            json.dumps({
                "schema_version": "fg-observatory-live-v1",
                "run_id": seg_bundle.name,
                "source": "mock",
                "band": "eu_band1",
                "band_label": "EU LTE Band 1 / NR n1 DL",
                "state": "capturing",
                "phase": "candidate_capture",
                "cycle_current": 3,
                "cycles_target": 0,
                "current_candidate_freq_mhz": 2140.0,
                "decode_mode": "async_process",
                "decode_queue_max": 16,
                "decode_queue_depth": 2,
                "decode_queue_high_water": 5,
                "decode_segments_queued": 4,
                "decode_segments_completed": 2,
                "decode_backpressure_waits": 1,
                "decode_backpressure_deferred": 0,
                "phase_mode": "jitter",
                "jitter_min_ms": 5.0,
                "jitter_max_ms": 25.0,
                "segments_count": 2,
                "segments_decoded": 2,
                "segments_pending": 0,
                "segments_deferred": 0,
                "segments_index_file": "segments_index.json",
                "elapsed_s": 185.5,
                "duration_s": 1800.0,
                "disk_used_bytes": 4_456_448,
                "disk_used_mb": 4.25,
                "max_disk_mb": 512.0,
                "totals": {
                    "bursts_captured": 4,
                    "lte_pci_detected": 4,
                    "lte_mib_decoded": 4,
                    "nr_pci_detected": 0,
                    "nr_mib_decoded": 0,
                    "failures_count": 0,
                },
                "updated_at_utc": "2026-12-30T14:03:06Z",
            }, indent=2) + "\n",
            encoding="utf-8",
        )

        sid = f"obs-{seg_bundle.name}"
        try:
            # 1. /api/live/status exposes all segmented long-run, disk budget, queue, and phase metrics.
            st_live, live_doc = self._get_json("/api/live/status")
            self.assertEqual(st_live, 200)
            self.assertTrue(live_doc["active"])
            self.assertIn("ui_decode_queue", live_doc)
            lat = live_doc["latest"]
            self.assertEqual(lat["run_id"], seg_bundle.name)
            self.assertEqual(lat["matched_session_id"], sid)
            self.assertTrue(lat["is_segmented"])
            self.assertEqual(lat["segment_count"], 2)
            self.assertEqual(lat["segments_count"], 2)
            self.assertAlmostEqual(lat["elapsed_s"], 185.5, places=1)
            self.assertAlmostEqual(lat["duration_budget_s"], 1800.0, places=1)
            self.assertAlmostEqual(lat["disk_used_mb"], 4.25, places=2)
            self.assertAlmostEqual(lat["disk_budget_mb"], 512.0, places=1)
            self.assertAlmostEqual(lat["disk_usage_pct"], (4.25 / 512.0) * 100.0, places=1)
            self.assertEqual(lat["decode_mode"], "async_process")
            self.assertEqual(lat["decode_queue_max"], 16)
            self.assertEqual(lat["decode_queue_depth"], 2)
            self.assertEqual(lat["decode_queue_high_water"], 5)
            self.assertEqual(lat["decode_segments_completed"], 2)
            self.assertEqual(lat["decode_backpressure_waits"], 1)
            self.assertEqual(lat["phase_mode"], "jitter")

            # 2. /api/sessions surfaces segmented fields & tag without decoding IQ8s.
            st_sess, sess_doc = self._get_json(f"/api/sessions?q={seg_bundle.name}")
            self.assertEqual(st_sess, 200)
            self.assertEqual(len(sess_doc["sessions"]), 1)
            s_entry = sess_doc["sessions"][0]
            self.assertEqual(s_entry["id"], sid)
            self.assertTrue(s_entry["is_segmented"])
            self.assertEqual(s_entry["segment_count"], 2)
            self.assertEqual(s_entry["burst_count"], 4)
            self.assertEqual(s_entry["decode_mode"], "async_process")
            self.assertEqual(s_entry["decode_queue_depth"], 2)
            self.assertEqual(s_entry["decode_queue_high_water"], 5)
            self.assertEqual(s_entry["decode_segments_completed"], 2)
            self.assertEqual(s_entry["phase_mode"], "jitter")
            self.assertIn("segmented", s_entry["tags"])

            # 3. /api/session/<id>/overview & /waterfall load all 4 segmented bursts cleanly.
            st_ov, ov_doc = self._get_json(f"/api/session/{sid}/overview")
            self.assertEqual(st_ov, 200)
            self.assertEqual(ov_doc["burst_count"], 4)
            self.assertIsNotNone(ov_doc["segmented_run"])
            self.assertEqual(ov_doc["segmented_run"]["segment_count"], 2)
            self.assertEqual(len(ov_doc["segmented_run"]["segments"]), 2)

            st_wf, wf_doc = self._get_json(f"/api/session/{sid}/waterfall?fft_size=128")
            self.assertEqual(st_wf, 200)
            self.assertTrue(wf_doc["iq_available"])
            self.assertEqual(wf_doc["burst_count"], 4)
            self.assertTrue(wf_doc["has_discontinuities"])

            # 4. GET /api/session/<id>/cellular reuses pre-decoded disk decode_result.json with ZERO DSP CPU calls!
            with mock.patch.object(
                ui.cell_stress, "detect_lte_stress_hardened", side_effect=AssertionError("DSP must not run on disk reuse!")
            ) as mock_lte, mock.patch.object(
                ui.cell_stress, "detect_nr_stress_hardened", side_effect=AssertionError("DSP must not run on disk reuse!")
            ) as mock_nr:
                st_ce, ce_doc = self._get_json(f"/api/session/{sid}/cellular?standard=both&max_cfo_hz=60000")
                self.assertEqual(st_ce, 200)
                self.assertTrue(ce_doc["reused_from_disk"])
                self.assertEqual(ce_doc["verdict"], "decoded")
                self.assertEqual(ce_doc["summary"]["decoded_bursts"], 4)
                self.assertEqual(ce_doc["summary"]["consensus_pci"], 149)
                self.assertTrue(ce_doc["summary"]["consensus_locked"])
                self.assertEqual(ce_doc["bursts"][0]["segment_id"], "seg_0001")
                self.assertEqual(ce_doc["bursts"][2]["segment_id"], "seg_0002")
                self.assertEqual(mock_lte.call_count, 0)
                self.assertEqual(mock_nr.call_count, 0)

            # 5. Explicit POST /api/session/<id>/cellular forces live WP3 DSP decode (reused_from_disk=False).
            st_re, raw_re, _ = self._request(
                f"/api/session/{sid}/cellular",
                method="POST",
                body={"standard": "lte", "max_cfo_hz": 60000, "decimator": "fir", "remove_dc": True},
            )
            self.assertEqual(st_re, 200)
            re_doc = json.loads(raw_re.decode("utf-8"))
            self.assertFalse(re_doc["reused_from_disk"])
            self.assertTrue(re_doc["rerun_triggered"])
            self.assertEqual(re_doc["verdict"], "decoded")
            self.assertEqual(re_doc["summary"]["consensus_pci"], 149)
        finally:
            if seg_bundle.exists():
                import shutil
                shutil.rmtree(seg_bundle)

    def test_walk_survey_and_rc1_example_session_replay(self) -> None:
        # Walk Survey bundle.
        st_w, w_ov = self._get_json("/api/session/walk-walk_test_bundle/overview")
        self.assertEqual(st_w, 200)
        self.assertFalse(w_ov["has_iq"])
        self.assertTrue(w_ov["has_walk_telemetry"])
        wt = w_ov["walk_telemetry"]
        self.assertEqual(wt["manifest_status"], "verified")
        self.assertEqual(wt["unique_bssids"], 42)
        self.assertEqual(wt["mark_count"], 2)
        self.assertEqual(wt["reliability"]["rx_queue_peak_max"], 138)

        # Telemetry-only sessions must not fabricate IQ data.
        for ep in ("spectrum", "waterfall", "iq", "cellular"):
            st_e, body_e = self._get_json(f"/api/session/walk-walk_test_bundle/{ep}")
            self.assertEqual(st_e, 200)
            self.assertFalse(body_e["iq_available"])

        # Sanitized examples/rc1_sample_session/.
        st_ex, ex_ov = self._get_json("/api/session/example-rc1-sample-session/overview")
        self.assertEqual(st_ex, 200)
        ex_wt = ex_ov["walk_telemetry"]
        self.assertEqual(ex_wt["manifest_status"], "verified")
        self.assertEqual(ex_wt["unique_bssids"], 3)
        self.assertGreaterEqual(len(ex_wt["channels"]), 3)
        self.assertGreaterEqual(len(ex_wt["csi_channels"]), 1)

    def test_http_path_traversal_and_not_found_rejection(self) -> None:
        traversal_paths = (
            "/api/session/..%2F..%2FLICENSE/overview",
            "/api/session/../../etc/passwd/overview",
            "/api/session/%252e%252e/overview",
            "/static/..%2F..%2FLICENSE",
            "/api/sessions?path=../../LICENSE",
        )
        for path in traversal_paths:
            st, _, _ = self._request(path)
            self.assertIn(st, (400, 403, 404), msg=f"traversal path {path!r} returned {st}")
            self.assertNotEqual(st, 200)

        st_nf, _ = self._get_json("/api/session/unknown-session-id/overview")
        self.assertEqual(st_nf, 404)

    def test_cli_self_check_passes(self) -> None:
        res = ui.run_self_check(sessions_dirs=[self._sessions_dir])
        self.assertTrue(res["passed"], msg=json.dumps(res, indent=2))


if __name__ == "__main__":
    unittest.main()
