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
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for _dir in (ROOT / "analysis", ROOT / "tools"):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))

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

        # Verify all 6 required tabs and visualization elements exist.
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
            with urllib.request.urlopen(req, timeout=25.0) as resp:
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

        st_s, sess_doc = self._get_json("/api/sessions")
        self.assertEqual(st_s, 200)
        ids = {s["id"] for s in sess_doc["sessions"]}
        self.assertIn("demo-lte-band1-multiburst", ids)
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

        # Invalid lat returns 400.
        st_bad, _ = self._get_json("/api/sky/passes?lat=120.0")
        self.assertEqual(st_bad, 400)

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
