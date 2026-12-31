#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for WP2 Automated Radio Observatory pipeline and CLI."""

from __future__ import annotations

import cmath
import csv
import io
import json
import math
import os
import random
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "analysis", ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import auto_radio_observatory as cli  # noqa: E402
import cellular_decoder_stress as cds  # noqa: E402
import observatory_pipeline as obs  # noqa: E402
import s3_iq_capture as s3cap  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402


class _FullMockUnifiedSerial(s3cap.MockS3IqSerial):
    """In-memory unified S3 serial stub supporting UINFO/USTATUS/UMEM/UTX_STATUS/USTOP."""

    def __init__(
        self,
        *,
        rf_owner: str = "IDLE",
        armed: int = 0,
        heap_int_min: int = 124_756,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.rf_owner = rf_owner
        self.armed = armed
        self.heap_int_min = heap_int_min

    def _handle_command(self, line: str) -> None:
        parts = line.split()
        cmd = parts[0] if parts else ""
        if cmd == "UINFO":
            self.commands_received.append(line)
            if self._host_baud != self.device_baud:
                return
            self._emit_str(
                f"UINFO fw=unified-rc1-2 profile=public_unified target=esp32s3 idf=v6.1.1"
                f" rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0 sdr_max_samples=16380 rates=80,40,16"
                f" gain_max=82 baud={self.device_baud} iq_tx={self.console} console={self.console}"
                f" usb_jtag={1 if self.usb_jtag_available else 0} rf_uncertain=0 teardown_faults=0\n"
            )
            return
        if cmd == "USTATUS":
            self.commands_received.append(line)
            if self.console == s3cap.TRANSPORT_UART0 and self._host_baud != self.device_baud:
                return
            self._emit_str(
                f"USTATUS owner={self.rf_owner} lease_id=1 total_leases=2 sdr_leases=1"
                f" fault_count=0 guard_ok=1 tx_armed={self.armed} tx_scope=none"
                f" uart_overflows=0 rf_uncertain=0 teardown_faults=0 uptime_ms=10000"
                f" console={self.console} iq_tx={self.console}"
                f" usb_jtag={1 if self.usb_jtag_available else 0}\n"
            )
            return
        if cmd == "UMEM":
            self.commands_received.append(line)
            if self.console == s3cap.TRANSPORT_UART0 and self._host_baud != self.device_baud:
                return
            self._emit_str(
                f"UMEM heap_int_free=126768 heap_int_min={self.heap_int_min}"
                f" heap_int_largest=110592 heap_free=200000 heap_min=195000 stack_hwm=4152 guard_ok=1\n"
            )
            return
        if cmd == "UTX_STATUS":
            self.commands_received.append(line)
            if self.console == s3cap.TRANSPORT_UART0 and self._host_baud != self.device_baud:
                return
            self._emit_str(
                f"UTX_STATUS build_enabled=1 sdr_tx_enabled=0 gatt_enabled=1 armed={self.armed}"
                f" auto_arm=0 rf_owner={self.rf_owner} reason=boot rf_uncertain=0\n"
            )
            return
        if cmd == "USTOP":
            self.commands_received.append(line)
            self.rf_owner = "IDLE"
            self.armed = 0
            self._emit_str("USTOP ok=1 rf_owner=IDLE tx_armed=0 reason=stop\n")
            return
        super()._handle_command(line)


class TestCliAndBandPresets(unittest.TestCase):
    def test_band_presets_and_sweep_coverage(self) -> None:
        expected = {
            "eu_band1": (2110, 2170),
            "eu_band7": (2620, 2690),
            "ism_24": (2400, 2485),
        }
        for preset, (lo, hi) in expected.items():
            cfg = obs.ObservatoryConfig(source="mock", band=preset)
            plan = obs.validate_config(cfg)
            self.assertEqual(plan["band"], preset)
            self.assertEqual(plan["start_mhz"], lo)
            self.assertEqual(plan["stop_mhz"], hi)
            centers = plan["sweep_centers_mhz"]
            self.assertGreaterEqual(len(centers), 5)
            # First and last center's usable passband (+/-6 MHz at 16 MS/s, 0.75) cover band edges.
            self.assertLessEqual(centers[0] - 6, lo)
            self.assertGreaterEqual(centers[-1] + 6, hi)
            for a, b in zip(centers, centers[1:]):
                self.assertLessEqual(b - a, 12)

    def test_custom_sweep_and_cli_validation(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(
                [
                    "--source",
                    "mock",
                    "--start-mhz",
                    "2130",
                    "--stop-mhz",
                    "2150",
                    "--step-mhz",
                    "5",
                    "--bursts",
                    "2",
                    "--dry-run",
                    "--json",
                ]
            )
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["band_plan"]["band"], "custom")
        self.assertEqual(payload["band_plan"]["start_mhz"], 2130)
        self.assertEqual(payload["band_plan"]["stop_mhz"], 2150)

        # Invalid configurations return rc=2 cleanly without side effects.
        self.assertEqual(cli.main(["--source", "replay", "--dry-run"]), 2)
        self.assertEqual(cli.main(["--source", "live", "--band", "eu_band1", "--dry-run"]), 2)
        self.assertEqual(
            cli.main(
                [
                    "--source",
                    "live",
                    "--port",
                    "COM99",
                    "--transport",
                    "flipper-bridge",
                    "--baud",
                    "1000000",
                    "--dry-run",
                ]
            ),
            2,
        )
        self.assertEqual(
            cli.main(["--source", "mock", "--start-mhz", "1800", "--stop-mhz", "2150", "--dry-run"]),
            2,
        )

    def test_preset_cli_dry_run_for_all_three_bands(self) -> None:
        for preset in ("eu_band1", "eu_band7", "ism_24"):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["--source", "mock", "--band", preset, "--dry-run", "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["band_plan"]["band"], preset)
            self.assertGreaterEqual(len(data["band_plan"]["sweep_centers_mhz"]), 5)


class TestMockEndToEndObservatory(unittest.TestCase):
    def test_mock_eu_band1_end_to_end_discovery_spur_rejection_decode_and_reports(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_obs_b1_") as tmp:
            out_dir = Path(tmp) / "bundle_b1"
            cfg = obs.ObservatoryConfig(
                source="mock",
                band="eu_band1",
                sweep_samples=4096,
                capture_samples=16380,
                bursts_per_candidate=2,
                escalate_on="none",
                max_candidates=3,
                capture_baud=1000000,
                out_dir=out_dir,
                exact_out_dir=True,
                mock_seed=2026,
            )
            res = obs.run_observatory_pipeline(cfg)
            summary = res["summary"]

            # Step 1: Capability check passed and final state reverted to IDLE + 115200.
            self.assertTrue(summary["capability_check"]["passed"])
            self.assertEqual(summary["final_device_state"]["rf_owner"], "IDLE")
            self.assertEqual(summary["final_device_state"]["armed"], 0)
            self.assertEqual(summary["final_device_state"]["baud"], 115200)
            self.assertEqual(summary["final_device_state"]["baud_history"], [115200, 1000000, 115200])
            self.assertGreaterEqual(summary["final_device_state"]["heap_int_min"], obs.HEAP_INT_MIN_FLOOR_BYTES)

            # Step 2: Sweep covered full EU Band 1 with zero panorama gaps.
            self.assertEqual(summary["sweep"]["points_captured"], 7)
            self.assertEqual(summary["sweep"]["panorama"]["gaps_mhz"], [])

            # Step 3: Discovered LTE @ 2140 MHz & NR @ 2156 MHz while filtering 40 MHz spurs (2120, 2160 MHz).
            selected_freqs = {c["tune_freq_mhz"] for c in summary["candidate_selection"]["selected"]}
            self.assertIn(2140, selected_freqs)
            self.assertIn(2156, selected_freqs)
            self.assertNotIn(2120, selected_freqs)
            self.assertNotIn(2160, selected_freqs)

            spur_freqs = [sp["freq_mhz"] for sp in summary["candidate_selection"]["filtered_spurs"]]
            self.assertTrue(any(abs(f - 2120.0) <= 0.35 for f in spur_freqs), f"2120 MHz spur not logged: {spur_freqs}")
            self.assertTrue(any(abs(f - 2160.0) <= 0.35 for f in spur_freqs), f"2160 MHz spur not logged: {spur_freqs}")
            for sp in summary["candidate_selection"]["filtered_spurs"]:
                self.assertIn("internal_clock_harmonic", sp["rationale"])

            # Step 4 & 5: Per-burst LTE + NR PCI & MIB decode with CFO/ppm recovery despite DC offset.
            by_freq = {c["freq_mhz"]: c for c in summary["captures"]["candidates"]}
            lte_cand = by_freq[2140]
            self.assertEqual(lte_cand["bursts_captured"], 2)
            self.assertEqual(lte_cand["lte"]["pci_detected_count"], 2)
            self.assertEqual(lte_cand["lte"]["mib_decoded_count"], 2)
            self.assertEqual(lte_cand["lte"]["dominant_pci"], 149)
            self.assertEqual(lte_cand["lte"]["sfn_values"], [348, 349])
            self.assertAlmostEqual(lte_cand["lte"]["cfo_hz_mean"], 38_000.0, delta=600.0)
            self.assertAlmostEqual(lte_cand["lte"]["cfo_ppm_mean"], 38_000.0 / 2140.0, delta=0.4)
            self.assertGreater(lte_cand["mean_dc_offset_mag"], 20.0)

            nr_cand = by_freq[2156]
            self.assertEqual(nr_cand["bursts_captured"], 2)
            self.assertEqual(nr_cand["nr"]["pci_detected_count"], 2)
            self.assertEqual(nr_cand["nr"]["mib_decoded_count"], 2)
            self.assertEqual(nr_cand["nr"]["dominant_pci"], 507)
            self.assertEqual(nr_cand["nr"]["sfn_values"], [612, 613])
            self.assertAlmostEqual(nr_cand["nr"]["cfo_hz_mean"], -42_000.0, delta=600.0)
            self.assertAlmostEqual(nr_cand["nr"]["cfo_ppm_mean"], -42_000.0 / 2156.0, delta=0.4)

            # Duty cycle eta_capture > 0 and < 1 due to realistic inter-burst UART gap.
            self.assertGreater(summary["totals"]["eta_capture_overall"], 0.0)
            self.assertLess(summary["totals"]["eta_capture_overall"], 0.05)
            self.assertEqual(summary["totals"]["failures_count"], 0)

            # Step 6 & 7: Verify all persisted artifacts and CSV/Markdown contents.
            required_files = [
                "run_config.json",
                "device_state.json",
                "failures.json",
                "live_status.json",
                "observatory_summary.json",
                "observatory_report.md",
                "spectrum_sweep.csv",
                "waterfall_timeline.csv",
                "decode_summary.csv",
            ]
            for fname in required_files:
                self.assertTrue((out_dir / fname).is_file(), f"missing artifact {fname}")

            report_text = (out_dir / "observatory_report.md").read_text(encoding="utf-8")
            self.assertIn("Automated Radio Observatory Report", report_text)
            self.assertIn("Filtered Static DC / Clock Harmonic Spurs", report_text)
            self.assertIn("eta_{\\text{capture}}", report_text)
            self.assertIn("`rf_owner=IDLE`", report_text)

            with (out_dir / "decode_summary.csv").open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 4)
            with (out_dir / "waterfall_timeline.csv").open("r", encoding="utf-8", newline="") as fh:
                wf_rows = list(csv.DictReader(fh))
            self.assertEqual(len(wf_rows), 4)
            with (out_dir / "spectrum_sweep.csv").open("r", encoding="utf-8", newline="") as fh:
                sw_rows = list(csv.DictReader(fh))
            self.assertGreater(len(sw_rows), 500)

            # Verify every persisted capture .iq8/.json verifies cleanly offline.
            cap_jsons = sorted((out_dir / "captures").glob("*.json"))
            self.assertEqual(len(cap_jsons), 4)
            for jf in cap_jsons:
                iso = obs.load_iq8_bursts_isolated(jf)
                self.assertEqual(len(iso), 1)
                self.assertEqual(iso[0]["samples"], 16380)

    def test_mock_ism_24_selects_ism_carriers_filters_40mhz_spurs_and_honest_no_decode(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_obs_ism_") as tmp:
            out_dir = Path(tmp) / "bundle_ism"
            cfg = obs.ObservatoryConfig(
                source="mock",
                band="ism_24",
                sweep_samples=2048,
                capture_samples=4096,
                bursts_per_candidate=1,
                max_candidates=2,
                max_cfo_hz=15_000.0,
                out_dir=out_dir,
                exact_out_dir=True,
                mock_seed=2027,
            )
            res = obs.run_observatory_pipeline(cfg)
            summary = res["summary"]
            selected_freqs = {c["tune_freq_mhz"] for c in summary["candidate_selection"]["selected"]}
            self.assertIn(2412, selected_freqs)
            self.assertIn(2462, selected_freqs)
            self.assertNotIn(2440, selected_freqs)
            # Honest zero cellular decodes on non-cellular ISM bursts.
            self.assertEqual(summary["totals"]["lte_pci_detected"], 0)
            self.assertEqual(summary["totals"]["nr_pci_detected"], 0)
            self.assertEqual(summary["totals"]["no_decode_bursts"], summary["totals"]["bursts_captured"])

    def test_mock_eu_band7_discovery_spur_filter_and_lte_nr_mib_decode(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_obs_b7_") as tmp:
            out_dir = Path(tmp) / "bundle_b7"
            cfg = obs.ObservatoryConfig(
                source="mock",
                band="eu_band7",
                sweep_samples=2048,
                capture_samples=16380,
                bursts_per_candidate=1,
                escalate_on="none",
                max_candidates=2,
                out_dir=out_dir,
                exact_out_dir=True,
                mock_seed=2028,
            )
            res = obs.run_observatory_pipeline(cfg)
            summary = res["summary"]
            selected_freqs = {c["tune_freq_mhz"] for c in summary["candidate_selection"]["selected"]}
            self.assertIn(2650, selected_freqs)
            self.assertIn(2670, selected_freqs)
            self.assertNotIn(2640, selected_freqs)
            self.assertNotIn(2680, selected_freqs)

            spur_freqs = [sp["freq_mhz"] for sp in summary["candidate_selection"]["filtered_spurs"]]
            self.assertTrue(any(abs(f - 2640.0) <= 0.35 for f in spur_freqs))
            self.assertTrue(any(abs(f - 2680.0) <= 0.35 for f in spur_freqs))

            by_freq = {c["freq_mhz"]: c for c in summary["captures"]["candidates"]}
            self.assertEqual(by_freq[2650]["lte"]["dominant_pci"], 314)
            self.assertEqual(by_freq[2650]["lte"]["mib_decoded_count"], 1)
            self.assertEqual(by_freq[2650]["lte"]["sfn_values"], [712])
            self.assertEqual(by_freq[2670]["nr"]["dominant_pci"], 222)
            self.assertEqual(by_freq[2670]["nr"]["mib_decoded_count"], 1)
            self.assertEqual(by_freq[2670]["nr"]["sfn_values"], [400])

    def test_offline_mode_does_not_import_pyserial(self) -> None:
        code = (
            "import sys; sys.path.insert(0, 'analysis'); sys.path.insert(0, 'tools'); "
            "import auto_radio_observatory as cli; "
            "rc = cli.main(['--source', 'mock', '--band', 'eu_band1', '--dry-run']); "
            "assert rc == 0; "
            "assert 'serial' not in sys.modules, 'pyserial must stay lazy in offline mode'"
        )
        proc = subprocess.run(
            [sys.executable, "-B", "-c", code],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")


class TestReplayModeIsolationAndGaps(unittest.TestCase):
    def test_replay_multiburst_sidecar_enforces_per_burst_isolation_and_exact_gaps(self) -> None:
        # Build one fg-s3-iq8-v1 .iq8 + .json file packing 3 discontinuous bursts:
        #   Burst 0 (gap=0):    LTE PCI=149, SFN=348, CFO=+38 kHz
        #   Burst 1 (gap=2500): LTE PCI=217, SFN=400, CFO=-25 kHz
        #   Burst 2 (gap=4200): AWGN negative control (no decode)
        b0 = sdr.synthesize_lte_burst_16msps(149, total_samples=16380, snr_db=12.0, cfo_hz=38_000.0, sfn=348, seed=101)
        b1 = sdr.synthesize_lte_burst_16msps(217, total_samples=16380, snr_db=12.0, cfo_hz=-25_000.0, sfn=400, seed=102)
        b2 = sdr.synthesize_lte_burst_16msps(None, total_samples=16380, seed=103)

        chunks = [bytes(b0["iq8_bytes"]), bytes(b1["iq8_bytes"]), bytes(b2["iq8_bytes"])]
        gaps = [0, 2500, 4200]
        cap_us = 1024
        ts_vals = [1_001_024, 1_004_548, 1_009_772]
        burst_records = []
        offset = 0
        for idx, (chunk, gap_us, ts_us) in enumerate(zip(chunks, gaps, ts_vals)):
            crc = s3cap.crc32_hex(chunk)
            burst_records.append(
                {
                    "seq": 10 + idx,
                    "ts_us": ts_us,
                    "freq_mhz": 2140,
                    "rate_msps": 16,
                    "samples": 16380,
                    "bytes": len(chunk),
                    "byte_offset": offset,
                    "gain_mode": "auto",
                    "gain_code": -1,
                    "iq_fmt": "iq8_qneg",
                    "clipped": 0,
                    "pll_in_window": True,
                    "crc32": crc,
                    "crc_ok": True,
                    "capture_us": cap_us,
                    "gap_us": gap_us,
                    "guard_ok": True,
                    "transport": "uart0",
                }
            )
            offset += len(chunk)

        combined = b"".join(chunks)
        capture_dict = {
            "schema_version": s3cap.SCHEMA_VERSION,
            "captured_at_utc": "2026-12-29T00:00:00Z",
            "port": "replay_fixture",
            "init_baud": 115200,
            "capture_baud": 1000000,
            "iq_fmt": "iq8_qneg",
            "freq_mhz": 2140,
            "rate_msps": 16,
            "samples_per_burst": 16380,
            "bursts_requested": 3,
            "bursts_captured": 3,
            "total_samples": 16380 * 3,
            "total_bytes": len(combined),
            "overall_crc32": s3cap.crc32_hex(combined),
            "all_crc_ok": True,
            "all_guard_ok": True,
            "bursts": burst_records,
            "payload": combined,
        }

        with tempfile.TemporaryDirectory(prefix="fg_obs_rep_multi_") as tmp:
            in_prefix = Path(tmp) / "input_multi"
            written = s3cap.write_iq8_artifacts(capture_dict, in_prefix)

            # Defensive loader must produce 3 isolated bursts of 16,380 samples each (never 49,140).
            isolated = obs.load_iq8_bursts_isolated(written["json"])
            self.assertEqual(len(isolated), 3)
            self.assertEqual([len(x["complex_samples"]) for x in isolated], [16380, 16380, 16380])
            self.assertEqual([x["gap_us"] for x in isolated], [0, 2500, 4200])

            out_dir = Path(tmp) / "replay_out"
            cfg = obs.ObservatoryConfig(
                source="replay",
                replay_path=written["json"],
                out_dir=out_dir,
                exact_out_dir=True,
                max_cfo_hz=45_000.0,
                decode_nr=False,  # speed up test while exercising LTE per-burst isolation
            )
            res = obs.run_observatory_pipeline(cfg)
            summary = res["summary"]
            bursts = summary["captures"]["bursts"]
            self.assertEqual(len(bursts), 3)
            self.assertEqual([b["seq"] for b in bursts], [10, 11, 12])
            self.assertEqual([b["gap_us"] for b in bursts], [0, 2500, 4200])

            # Per-burst isolation verified: distinct PCIs & SFNs on bursts 0 and 1, honest no_decode on burst 2.
            self.assertEqual(bursts[0]["lte"]["pci"], 149)
            self.assertEqual(bursts[0]["lte"]["mib"]["sfn"], 348)
            self.assertEqual(bursts[1]["lte"]["pci"], 217)
            self.assertEqual(bursts[1]["lte"]["mib"]["sfn"], 400)
            self.assertFalse(bursts[2]["lte"]["detected"])
            self.assertEqual(bursts[2]["verdict"], "no_decode")

            # Exact gap & duty cycle reporting in waterfall_timeline.csv.
            with (out_dir / "waterfall_timeline.csv").open("r", encoding="utf-8", newline="") as fh:
                wf_rows = list(csv.DictReader(fh))
            self.assertEqual([int(r["gap_us"]) for r in wf_rows], [0, 2500, 4200])
            self.assertEqual([int(r["discontinuous_gap"]) for r in wf_rows], [0, 1, 1])
            self.assertAlmostEqual(float(wf_rows[0]["eta_capture"]), 1.0, places=5)
            self.assertAlmostEqual(float(wf_rows[1]["eta_capture"]), 1024.0 / (1024.0 + 2500.0), places=5)
            self.assertAlmostEqual(float(wf_rows[2]["eta_capture"]), 1024.0 / (1024.0 + 4200.0), places=5)

    def test_replay_single_burst_and_saved_bundle_and_corrupt_crc_resilience(self) -> None:
        nr_syn = sdr.synthesize_nr_burst_16msps(507, total_samples=16380, snr_db=12.0, cfo_hz=-40_000.0, sfn=612, seed=201)
        with tempfile.TemporaryDirectory(prefix="fg_obs_rep_single_") as tmp:
            tmp_path = Path(tmp)
            # 1. Single-burst fg-usdr-cap-v1 sidecar replay.
            _, meta_path = sdr.save_iq8_capture(
                tmp_path / "single_nr",
                nr_syn["iq8_bytes"],
                {
                    "freq_mhz": 2156,
                    "rate_msps": 16,
                    "seq": 5,
                    "ts_us": 5_001_024,
                    "capture_us": 1024,
                    "gap_us": 1500,
                    "pll_in_window": True,
                    "clipped": 0,
                },
            )
            out_single = tmp_path / "out_single"
            res = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="replay",
                    replay_path=meta_path,
                    out_dir=out_single,
                    exact_out_dir=True,
                    max_cfo_hz=45_000.0,
                    decode_lte=False,
                )
            )
            bursts = res["summary"]["captures"]["bursts"]
            self.assertEqual(len(bursts), 1)
            self.assertEqual(bursts[0]["gap_us"], 1500)
            self.assertEqual(bursts[0]["nr"]["pci"], 507)
            self.assertTrue(bursts[0]["nr"]["mib_decoded"])
            self.assertEqual(bursts[0]["nr"]["mib"]["sfn"], 612)

            # 2. Replay the saved observatory bundle directory directly via observatory_summary.json.
            out_rebundle = tmp_path / "out_rebundle"
            res2 = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="replay",
                    replay_path=out_single,
                    out_dir=out_rebundle,
                    exact_out_dir=True,
                    max_cfo_hz=45_000.0,
                    decode_lte=False,
                )
            )
            self.assertEqual(len(res2["summary"]["captures"]["bursts"]), 1)
            self.assertEqual(res2["summary"]["captures"]["bursts"][0]["nr"]["pci"], 507)

            # 3. Directory with one good capture and one CRC-corrupted capture fails closed on corrupt
            #    capture (recorded in failures.json) without crashing the pipeline.
            nr_low_cfo = sdr.synthesize_nr_burst_16msps(
                507, total_samples=16380, snr_db=12.0, cfo_hz=-5_000.0, sfn=612, seed=202
            )
            mixed_dir = tmp_path / "mixed_dir"
            mixed_dir.mkdir()
            sdr.save_iq8_capture(
                mixed_dir / "good_2156",
                nr_low_cfo["iq8_bytes"],
                {"freq_mhz": 2156, "rate_msps": 16, "seq": 1, "ts_us": 1000, "capture_us": 1024, "gap_us": 0},
            )
            bad_iq, _ = sdr.save_iq8_capture(
                mixed_dir / "corrupt_2140",
                nr_low_cfo["iq8_bytes"],
                {"freq_mhz": 2140, "rate_msps": 16, "seq": 2, "ts_us": 2000, "capture_us": 1024, "gap_us": 500},
            )
            raw_bad = bytearray(bad_iq.read_bytes())
            raw_bad[50] ^= 0xAA
            bad_iq.write_bytes(bytes(raw_bad))

            out_mixed = tmp_path / "out_mixed"
            res_mix = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="replay",
                    replay_path=mixed_dir,
                    out_dir=out_mixed,
                    exact_out_dir=True,
                    max_cfo_hz=10_000.0,
                    decode_lte=False,
                )
            )
            self.assertEqual(res_mix["summary"]["totals"]["failures_count"], 1)
            self.assertEqual(res_mix["summary"]["failures"][0]["kind"], "crc_mismatch")
            self.assertEqual(len(res_mix["summary"]["captures"]["bursts"]), 1)
            self.assertEqual(res_mix["summary"]["captures"]["bursts"][0]["nr"]["pci"], 507)


class TestFailureResilienceAndLiveProtocol(unittest.TestCase):
    def test_injected_crc_and_timeout_failures_recorded_without_crashing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_obs_fail_") as tmp:
            out_dir = Path(tmp) / "bundle_fail"
            cfg = obs.ObservatoryConfig(
                source="mock",
                band="eu_band1",
                sweep_samples=2048,
                capture_samples=16380,
                bursts_per_candidate=2,
                escalate_on="none",
                max_candidates=2,
                capture_baud=1000000,
                out_dir=out_dir,
                exact_out_dir=True,
                mock_failure_rules=(
                    obs.MockFailureRule(stage="sweep", kind="timeout", attempt_index=1, message="injected sweep timeout"),
                    obs.MockFailureRule(stage="capture", kind="crc", attempt_index=2, message="injected capture CRC error"),
                    obs.MockFailureRule(stage="capture", kind="timeout", attempt_index=3, message="injected capture timeout"),
                ),
            )
            res = obs.run_observatory_pipeline(cfg)
            summary = res["summary"]

            # All 3 failures recorded, pipeline completed cleanly, remaining bursts decoded!
            self.assertEqual(summary["totals"]["failures_count"], 3)
            kinds = [f["kind"] for f in summary["failures"]]
            self.assertIn("timeout", kinds)
            self.assertIn("crc_mismatch", kinds)
            self.assertEqual(summary["sweep"]["points_captured"], 6)
            self.assertEqual(summary["totals"]["bursts_captured"], 2)  # 4 requested - 2 failed = 2 ok
            self.assertGreaterEqual(summary["totals"]["lte_mib_decoded"], 1)
            self.assertGreaterEqual(summary["totals"]["nr_mib_decoded"], 1)

            # Verify failures.json on disk and clean IDLE/115200 recovery after every failure.
            fail_doc = json.loads((out_dir / "failures.json").read_text(encoding="utf-8"))
            self.assertEqual(fail_doc["count"], 3)
            for item in fail_doc["failures"]:
                self.assertEqual(item["device_state_after_recovery"]["rf_owner"], "IDLE")
                self.assertEqual(item["device_state_after_recovery"]["armed"], 0)
                self.assertEqual(item["device_state_after_recovery"]["baud"], 115200)

            self.assertEqual(summary["final_device_state"]["rf_owner"], "IDLE")
            self.assertEqual(summary["final_device_state"]["armed"], 0)
            self.assertEqual(summary["final_device_state"]["baud"], 115200)

    def test_cli_failure_injection_smoke(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_obs_cli_fail_") as tmp:
            out_dir = Path(tmp) / "cli_fail"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(
                    [
                        "--source",
                        "mock",
                        "--band",
                        "eu_band1",
                        "--sweep-samples",
                        "2048",
                        "--capture-samples",
                        "4096",
                        "--bursts",
                        "2",
                        "--max-candidates",
                        "1",
                        "--no-lte",
                        "--no-nr",
                        "--mock-inject-crc-fail-burst",
                        "1",
                        "--out-dir",
                        str(out_dir),
                        "--exact-out-dir",
                        "--json",
                    ]
                )
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["totals"]["failures_count"], 1)
            self.assertEqual(data["failures"][0]["kind"], "crc_mismatch")
            self.assertEqual(data["totals"]["bursts_captured"], 1)
            self.assertEqual(data["final_device_state"]["rf_owner"], "IDLE")

    def test_live_backend_protocol_check_baud_revert_and_fail_closed_armed(self) -> None:
        # 1. Fail closed if device reports armed=1 before passive observatory run.
        armed_ser = _FullMockUnifiedSerial(armed=1)
        with tempfile.TemporaryDirectory(prefix="fg_obs_live_armed_") as tmp:
            cfg_armed = obs.ObservatoryConfig(
                source="live",
                port="MOCK_PORT",
                start_mhz=2140,
                stop_mhz=2140,
                step_mhz=8,
                sweep_samples=512,
                capture_samples=512,
                bursts_per_candidate=1,
                out_dir=Path(tmp) / "armed",
                exact_out_dir=True,
                decode_lte=False,
                decode_nr=False,
            )
            with self.assertRaisesRegex(obs.ObservatoryError, "armed=1"):
                obs.run_observatory_pipeline(cfg_armed, live_ser=armed_ser)
            self.assertEqual(armed_ser.baudrate, 115200)
            self.assertEqual(armed_ser.device_baud, 115200)

        # 2. Healthy live backend with 1 Mbaud capture reverts cleanly to 115200 and IDLE.
        ok_ser = _FullMockUnifiedSerial(tone_mhz=1.5, amplitude=70.0)
        with tempfile.TemporaryDirectory(prefix="fg_obs_live_ok_") as tmp:
            cfg_ok = obs.ObservatoryConfig(
                source="live",
                port="MOCK_PORT",
                start_mhz=2140,
                stop_mhz=2140,
                step_mhz=8,
                sweep_samples=512,
                capture_samples=512,
                bursts_per_candidate=2,
                capture_baud=1000000,
                out_dir=Path(tmp) / "ok",
                exact_out_dir=True,
                decode_lte=False,
                decode_nr=False,
            )
            res = obs.run_observatory_pipeline(cfg_ok, live_ser=ok_ser)
            self.assertTrue(res["summary"]["capability_check"]["passed"])
            self.assertEqual(ok_ser.baudrate, 115200)
            self.assertEqual(ok_ser.device_baud, 115200)
            self.assertEqual(res["summary"]["final_device_state"]["rf_owner"], "IDLE")
            self.assertEqual(res["summary"]["final_device_state"]["armed"], 0)
            self.assertIn("UBAUD 1000000 30", ok_ser.commands_received)
            self.assertIn("UBAUD 115200", ok_ser.commands_received)

    def test_keyboard_interrupt_teardown_restores_idle_and_115200(self) -> None:
        class _InterruptingMockBackend(obs.MockObservatoryBackend):
            def capture_single_burst(self, **kwargs):
                if kwargs.get("stage") == "capture":
                    self.baud = 1_000_000
                    self.baud_history.append(1_000_000)
                    self.rf_owner = "SDR_RX"
                    raise KeyboardInterrupt("simulated operator Ctrl-C")
                return super().capture_single_burst(**kwargs)

        orig_cls = obs.MockObservatoryBackend
        obs.MockObservatoryBackend = _InterruptingMockBackend  # type: ignore[misc]
        try:
            with tempfile.TemporaryDirectory(prefix="fg_obs_sigint_") as tmp:
                out_dir = Path(tmp) / "sigint_bundle"
                cfg = obs.ObservatoryConfig(
                    source="mock",
                    band="eu_band1",
                    sweep_samples=2048,
                    capture_samples=4096,
                    bursts_per_candidate=2,
                    capture_baud=1000000,
                    out_dir=out_dir,
                    exact_out_dir=True,
                    decode_lte=False,
                    decode_nr=False,
                )
                res = obs.run_observatory_pipeline(cfg)
                summary = res["summary"]
                self.assertTrue(summary["interrupted"])
                self.assertEqual(summary["final_device_state"]["rf_owner"], "IDLE")
                self.assertEqual(summary["final_device_state"]["armed"], 0)
                self.assertEqual(summary["final_device_state"]["baud"], 115200)
                self.assertTrue((out_dir / "failures.json").is_file())
                fail_doc = json.loads((out_dir / "failures.json").read_text(encoding="utf-8"))
                self.assertTrue(any(f["kind"] == "keyboard_interrupt" for f in fail_doc["failures"]))
        finally:
            obs.MockObservatoryBackend = orig_cls  # type: ignore[misc]


class TestSprint3HardeningEscalationCfoAndMultiCycle(unittest.TestCase):
    def test_live_backend_dynamic_timeout_scaling_and_override(self) -> None:
        # Verify LiveObservatoryBackend passes dynamic timeout for 100 bursts @ 1 Mbaud and 115200 baud.
        for baud, transport, expected in (
            (1_000_000, "direct", s3cap.estimate_capture_timeout_s(100, 16380, 1_000_000)),
            (115_200, "direct", s3cap.estimate_capture_timeout_s(100, 16380, 115_200)),
            (115_200, "flipper-bridge", s3cap.estimate_capture_timeout_s(100, 16380, 115_200)),
        ):
            ser = _FullMockUnifiedSerial()
            cfg = obs.ObservatoryConfig(
                source="live",
                port="MOCK_PORT",
                transport=transport,
                capture_baud=baud,
                deadline_s=None,
            )
            backend = obs.LiveObservatoryBackend(cfg, ser=ser)
            seen_deadlines: list[float | None] = []

            def _fake_capture(**kwargs):
                seen_deadlines.append(kwargs.get("deadline_s"))
                return {"payload": b"", "bursts": []}

            backend.client.capture = _fake_capture  # type: ignore[method-assign]
            try:
                backend.capture_batch(
                    freq_mhz=2140,
                    samples=16380,
                    rate_msps=16,
                    gain="auto",
                    bursts=100,
                    stage="capture",
                )
            finally:
                backend.finalize()

            self.assertEqual(len(seen_deadlines), 1)
            self.assertAlmostEqual(float(seen_deadlines[0]), expected, places=6)
            self.assertAlmostEqual(float(backend.last_deadline_s), expected, places=6)
            self.assertEqual(ser.baudrate, 115200)

        # Explicit --timeout override passes through verbatim.
        ser_ovr = _FullMockUnifiedSerial()
        cfg_ovr = obs.ObservatoryConfig(
            source="live",
            port="MOCK_PORT",
            capture_baud=1_000_000,
            deadline_s=120.0,
        )
        backend_ovr = obs.LiveObservatoryBackend(cfg_ovr, ser=ser_ovr)
        seen_ovr: list[float | None] = []
        backend_ovr.client.capture = lambda **kw: (seen_ovr.append(kw.get("deadline_s")) or {"payload": b"", "bursts": []})  # type: ignore[method-assign]
        try:
            backend_ovr.capture_batch(
                freq_mhz=2140, samples=16380, rate_msps=16, gain="auto", bursts=100, stage="capture"
            )
        finally:
            backend_ovr.finalize()
        self.assertEqual(seen_ovr, [120.0])

        # CLI --dry-run --json reports dynamic timeout for 100 bursts and honors --timeout override.
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(
                ["--source", "live", "--port", "COM9", "--band", "eu_band1", "--bursts", "100", "--baud", "1000000", "--dry-run", "--json"]
            )
        self.assertEqual(rc, 0)
        dry = json.loads(buf.getvalue())
        self.assertAlmostEqual(dry["estimated_timeout_s"], round(s3cap.estimate_capture_timeout_s(100, 16380, 1_000_000), 3), places=3)

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = cli.main(
                ["--source", "live", "--port", "COM9", "--band", "eu_band1", "--bursts", "100", "--baud", "1000000", "--timeout", "120", "--dry-run", "--json"]
            )
        self.assertEqual(rc2, 0)
        self.assertEqual(json.loads(buf2.getvalue())["estimated_timeout_s"], 120.0)

    def test_wp3_hardened_decoder_2tx_sfbc_eva_dc_spur_end_to_end(self) -> None:
        # Synthesize 2 isolated bursts of 2-TX SFBC + EVA multipath + 42 LSB DC + +24 dB in-band spur.
        b0 = cds.synthesize_lte_multiport_burst_16msps(
            149,
            num_tx_ports=2,
            channel_profile="eva",
            snr_db=12.0,
            cfo_hz=35_000.0,
            dl_bw_mhz=10.0,
            sfn=348,
            dc_offset_lsb=complex(42.0, -28.0),
            spurs=((245_000.0, 24.0), (2_000_000.0, 22.0)),
            quantize_iq8=True,
            seed=311,
        )
        b1 = cds.synthesize_lte_multiport_burst_16msps(
            149,
            num_tx_ports=2,
            channel_profile="eva",
            snr_db=12.0,
            cfo_hz=35_020.0,
            dl_bw_mhz=10.0,
            sfn=352,
            dc_offset_lsb=complex(42.0, -28.0),
            spurs=((245_000.0, 24.0), (2_000_000.0, 22.0)),
            quantize_iq8=True,
            seed=311,
        )

        # Prove un-notched / legacy 1-TX decoder fails on this 2-TX SFBC + EVA + DC + spur burst.
        legacy_res = sdr.detect_lte_wide_cfo(
            b0["samples"], sample_rate_hz=16e6, max_cfo_hz=60_000.0, remove_dc=True, decode_mib=True
        )
        self.assertFalse(legacy_res["mib_decoded"])

        chunks = [bytes(b0["iq8_bytes"]), bytes(b1["iq8_bytes"])]
        combined = b"".join(chunks)
        burst_records = [
            {
                "seq": 0,
                "ts_us": 1_001_024,
                "freq_mhz": 2140,
                "rate_msps": 16,
                "samples": 16380,
                "bytes": len(chunks[0]),
                "byte_offset": 0,
                "gain_mode": "auto",
                "gain_code": -1,
                "iq_fmt": "iq8_qneg",
                "clipped": 0,
                "pll_in_window": True,
                "crc32": s3cap.crc32_hex(chunks[0]),
                "crc_ok": True,
                "capture_us": 1024,
                "gap_us": 0,
                "guard_ok": True,
                "transport": "uart0",
            },
            {
                "seq": 1,
                "ts_us": 1_016_048,
                "freq_mhz": 2140,
                "rate_msps": 16,
                "samples": 16380,
                "bytes": len(chunks[1]),
                "byte_offset": len(chunks[0]),
                "gain_mode": "auto",
                "gain_code": -1,
                "iq_fmt": "iq8_qneg",
                "clipped": 0,
                "pll_in_window": True,
                "crc32": s3cap.crc32_hex(chunks[1]),
                "crc_ok": True,
                "capture_us": 1024,
                "gap_us": 14000,
                "guard_ok": True,
                "transport": "uart0",
            },
        ]
        capture_dict = {
            "schema_version": s3cap.SCHEMA_VERSION,
            "captured_at_utc": "2026-12-29T00:00:00Z",
            "port": "replay_wp3_fixture",
            "init_baud": 115200,
            "capture_baud": 1000000,
            "iq_fmt": "iq8_qneg",
            "freq_mhz": 2140,
            "rate_msps": 16,
            "samples_per_burst": 16380,
            "bursts_requested": 2,
            "bursts_captured": 2,
            "total_samples": 16380 * 2,
            "total_bytes": len(combined),
            "overall_crc32": s3cap.crc32_hex(combined),
            "all_crc_ok": True,
            "all_guard_ok": True,
            "bursts": burst_records,
            "payload": combined,
        }

        with tempfile.TemporaryDirectory(prefix="fg_obs_wp3_2tx_") as tmp:
            in_prefix = Path(tmp) / "wp3_2tx_eva_spur"
            written = s3cap.write_iq8_artifacts(capture_dict, in_prefix)
            out_dir = Path(tmp) / "out_wp3"
            res = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="replay",
                    replay_path=written["json"],
                    out_dir=out_dir,
                    exact_out_dir=True,
                    max_cfo_hz=60_000.0,
                    decode_lte=True,
                    decode_nr=False,
                )
            )
            summary = res["summary"]
            bursts = summary["captures"]["bursts"]
            self.assertEqual(len(bursts), 2)
            for idx, exp_sfn in enumerate((348, 352)):
                b = bursts[idx]
                self.assertGreaterEqual(b["notches_applied"], 2)
                self.assertGreater(b["spur_suppression_db"], 25.0)
                self.assertTrue(b["lte"]["detected"])
                self.assertEqual(b["lte"]["pci"], 149)
                self.assertTrue(b["lte"]["mib_decoded"])
                self.assertEqual(b["lte"]["tx_ports"], 2)
                self.assertIn("2tx_sfbc", str(b["lte"]["pbch_equalizer"]))
                self.assertEqual(b["lte"]["mib"]["sfn"], exp_sfn)

            cand = summary["captures"]["candidates"][0]
            self.assertEqual(cand["tx_ports"], 2)
            self.assertGreaterEqual(cand["total_notches_applied"], 4)
            self.assertGreater(cand["max_spur_suppression_db"], 25.0)
            cons = cand["multiburst_consensus"]["lte"]
            self.assertTrue(cons["consensus_locked"])
            self.assertEqual(cons["consensus_pci"], 149)
            self.assertEqual(cons["pci_votes"], 2)
            self.assertTrue(cons["consensus_mib_valid"])
            self.assertEqual(cons["consensus_mib"]["num_tx_ports"], 2)
            self.assertEqual(cons["observed_sfns"], [348, 352])
            self.assertAlmostEqual(cons["apparent_cfo_hz"], 35_010.0, delta=600.0)

            # Verify decode_summary.csv and observatory_report.md persist WP3 fields.
            with (out_dir / "decode_summary.csv").open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["lte_tx_ports"], "2")
            self.assertGreaterEqual(int(rows[0]["notches_applied"]), 2)
            self.assertGreater(float(rows[0]["spur_suppression_db"]), 25.0)
            self.assertIn("2tx_sfbc", rows[0]["lte_pbch_equalizer"])

            report_md = (out_dir / "observatory_report.md").read_text(encoding="utf-8")
            self.assertIn("2-TX", report_md)
            self.assertIn("Multi-Burst Consensus", report_md)
            self.assertIn("apparent ppm", report_md)

    def test_default_bursts_10_and_adaptive_burst_escalation(self) -> None:
        # 1. Verify defaults raised from 3 -> 10 bursts and escalate-on=pss -> 50 bursts.
        default_cfg = obs.ObservatoryConfig()
        self.assertEqual(default_cfg.bursts_per_candidate, 10)
        self.assertEqual(default_cfg.escalate_bursts, 50)
        self.assertEqual(default_cfg.escalate_on, "pss")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["--source", "mock", "--band", "eu_band1", "--dry-run", "--json"])
        self.assertEqual(rc, 0)
        dry = json.loads(buf.getvalue())
        self.assertEqual(dry["bursts_per_candidate"], 10)
        self.assertEqual(dry["escalate_bursts"], 50)
        self.assertEqual(dry["escalate_on"], "pss")

        # 2. Adaptive escalation 10 -> 20 on PSS hit (single LTE candidate, fast).
        with tempfile.TemporaryDirectory(prefix="fg_obs_esc_pss_") as tmp:
            res = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="mock",
                    start_mhz=2138,
                    stop_mhz=2142,
                    step_mhz=4,
                    sweep_samples=2048,
                    capture_samples=16380,
                    bursts_per_candidate=10,
                    escalate_bursts=20,
                    escalate_on="pss",
                    max_candidates=1,
                    decode_lte=True,
                    decode_nr=False,
                    decode_mib=False,
                    max_cfo_hz=45_000.0,
                    out_dir=Path(tmp) / "esc_pss",
                    exact_out_dir=True,
                    mock_carriers=(
                        obs.MockCarrierSpec(
                            freq_mhz=2140.0, kind="lte", pci=149, sfn=348, cfo_hz=30_000.0, snr_db=12.0
                        ),
                    ),
                )
            )
            cand = res["summary"]["captures"]["candidates"][0]
            self.assertTrue(cand["escalation_triggered"])
            self.assertEqual(cand["initial_bursts_requested"], 10)
            self.assertEqual(cand["escalated_bursts_requested"], 10)
            self.assertEqual(cand["bursts_requested"], 20)
            self.assertEqual(cand["bursts_captured"], 20)
            self.assertIn("pss_detected", cand["escalation"]["reason"])
            self.assertEqual(res["summary"]["totals"]["candidates_escalated"], 1)
            self.assertTrue(cand["lte"]["consensus"]["consensus_locked"])
            self.assertEqual(cand["lte"]["consensus"]["consensus_pci"], 149)

        # 3. Adaptive escalation 10 -> 50 on SNR trigger (fast small samples).
        with tempfile.TemporaryDirectory(prefix="fg_obs_esc_50_") as tmp:
            res50 = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="mock",
                    start_mhz=2410,
                    stop_mhz=2414,
                    step_mhz=4,
                    sweep_samples=1024,
                    capture_samples=512,
                    bursts_per_candidate=10,
                    escalate_bursts=50,
                    escalate_on="snr",
                    escalate_snr_db=1.0,
                    max_candidates=1,
                    decode_lte=False,
                    decode_nr=False,
                    out_dir=Path(tmp) / "esc_50",
                    exact_out_dir=True,
                    mock_carriers=(
                        obs.MockCarrierSpec(freq_mhz=2412.0, kind="ofdm_ism", snr_db=14.0, bandwidth_mhz=4.0),
                    ),
                )
            )
            cand50 = res50["summary"]["captures"]["candidates"][0]
            self.assertTrue(cand50["escalation_triggered"])
            self.assertEqual(cand50["initial_bursts_requested"], 10)
            self.assertEqual(cand50["escalated_bursts_requested"], 40)
            self.assertEqual(cand50["bursts_requested"], 50)
            self.assertEqual(cand50["bursts_captured"], 50)

        # 4. Negative control: ISM burst with escalate_on="pss" must NOT escalate.
        with tempfile.TemporaryDirectory(prefix="fg_obs_no_esc_") as tmp:
            res_no = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="mock",
                    start_mhz=2410,
                    stop_mhz=2414,
                    step_mhz=4,
                    sweep_samples=1024,
                    capture_samples=4096,
                    bursts_per_candidate=3,
                    escalate_bursts=20,
                    escalate_on="pss",
                    max_candidates=1,
                    max_cfo_hz=15_000.0,
                    out_dir=Path(tmp) / "no_esc",
                    exact_out_dir=True,
                    mock_carriers=(
                        obs.MockCarrierSpec(freq_mhz=2412.0, kind="ofdm_ism", snr_db=14.0, bandwidth_mhz=4.0),
                    ),
                )
            )
            cand_no = res_no["summary"]["captures"]["candidates"][0]
            self.assertFalse(cand_no["escalation_triggered"])
            self.assertEqual(cand_no["initial_bursts_requested"], 3)
            self.assertEqual(cand_no["escalated_bursts_requested"], 0)
            self.assertEqual(cand_no["bursts_captured"], 3)

    def test_physical_cfo_decomposition_terrestrial_vs_leo_and_center_uncertainty(self) -> None:
        # 1. Static terrestrial with known center -> valid RX XTAL attribution.
        st = obs.decompose_physical_cfo(38_000.0, 2140.0, target_motion="static_terrestrial")
        self.assertAlmostEqual(st["apparent_cfo_hz"], 38_000.0, places=3)
        self.assertAlmostEqual(st["apparent_ppm"], 38_000.0 / 2140.0, places=5)
        self.assertEqual(st["doppler_hz"], 0.0)
        self.assertTrue(st["xtal_ppm_valid"])
        self.assertFalse(st["confounded"])
        self.assertEqual(st["attribution_status"], "valid_rx_xtal_estimate")
        self.assertAlmostEqual(st["xtal_ppm_estimate"], 38_000.0 / 2140.0, places=5)

        # 2. Moving / LEO target without known Doppler -> confounded (NOT pure RX XTAL error!).
        leo_uncomp = obs.decompose_physical_cfo(38_000.0, 2140.0, target_motion="moving_or_leo")
        self.assertAlmostEqual(leo_uncomp["apparent_ppm"], 38_000.0 / 2140.0, places=5)
        self.assertIsNone(leo_uncomp["doppler_hz"])
        self.assertIsNone(leo_uncomp["xtal_ppm_estimate"])
        self.assertFalse(leo_uncomp["xtal_ppm_valid"])
        self.assertTrue(leo_uncomp["confounded"])
        self.assertIn("uncompensated_doppler", leo_uncomp["confounding_factors"])
        self.assertEqual(leo_uncomp["attribution_status"], "confounded")

        # 3. Moving / LEO target with known Doppler & known carrier center offset -> cleanly decomposed.
        leo_comp = obs.decompose_physical_cfo(
            38_000.0,
            2140.0,
            target_motion="moving_or_leo",
            known_doppler_hz=-25_000.0,
            carrier_center_offset_hz=3_000.0,
        )
        self.assertEqual(leo_comp["residual_xtal_cfo_hz"], 60_000.0)
        self.assertAlmostEqual(leo_comp["xtal_ppm_estimate"], 60_000.0 / 2140.0, places=5)
        self.assertTrue(leo_comp["xtal_ppm_valid"])
        self.assertTrue(leo_comp["doppler_compensated"])

        # 4. Large nominal carrier center uncertainty confounds XTAL attribution even if static.
        unc = obs.decompose_physical_cfo(
            38_000.0,
            2140.0,
            target_motion="static_terrestrial",
            carrier_center_uncertainty_hz=50_000.0,
        )
        self.assertFalse(unc["xtal_ppm_valid"])
        self.assertTrue(unc["confounded"])
        self.assertIn("carrier_center_offset_uncertainty", unc["confounding_factors"])

        # 5. End-to-end observatory pipeline run with target_motion="moving_or_leo" flags confounded in JSON/CSV/MD.
        with tempfile.TemporaryDirectory(prefix="fg_obs_cfo_leo_") as tmp:
            out_dir = Path(tmp) / "cfo_leo"
            res = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="mock",
                    start_mhz=2138,
                    stop_mhz=2142,
                    step_mhz=4,
                    sweep_samples=2048,
                    capture_samples=16380,
                    bursts_per_candidate=2,
                    escalate_on="none",
                    max_candidates=1,
                    decode_lte=True,
                    decode_nr=False,
                    target_motion="moving_or_leo",
                    out_dir=out_dir,
                    exact_out_dir=True,
                    mock_carriers=(
                        obs.MockCarrierSpec(freq_mhz=2140.0, kind="lte", pci=149, sfn=348, cfo_hz=38_000.0),
                    ),
                )
            )
            cand = res["summary"]["captures"]["candidates"][0]
            cons = cand["lte"]["consensus"]
            self.assertAlmostEqual(cons["apparent_cfo_hz"], 38_000.0, delta=600.0)
            self.assertAlmostEqual(cons["apparent_ppm"], 38_000.0 / 2140.0, delta=0.4)
            self.assertFalse(cons["xtal_ppm_valid"])
            self.assertIsNone(cons["xtal_ppm"])
            self.assertEqual(cons["cfo_attribution"]["target_motion"], "moving_or_leo")
            self.assertEqual(cons["cfo_attribution"]["attribution_status"], "confounded")

            with (out_dir / "decode_summary.csv").open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(rows[0]["cfo_target_motion"], "moving_or_leo")
            self.assertEqual(rows[0]["cfo_attribution_status"], "confounded")
            self.assertEqual(rows[0]["lte_xtal_ppm_valid"], "0")

            report_md = (out_dir / "observatory_report.md").read_text(encoding="utf-8")
            self.assertIn("confounded", report_md)
            self.assertIn("moving_or_leo", report_md)

    def test_multicycle_atomic_live_status_checkpoints_and_continuous_sigint(self) -> None:
        # 1. Two-cycle observation verifies atomic live_status.json & observatory_summary.json checkpoints.
        with tempfile.TemporaryDirectory(prefix="fg_obs_cyc2_") as tmp:
            out_dir = Path(tmp) / "cyc2"
            seen_checkpoints: list[dict] = []

            def _on_ckpt(status_doc: dict) -> None:
                # Every checkpoint on disk must be complete, valid JSON with zero leftover temp files.
                disk_live = json.loads((out_dir / "live_status.json").read_text(encoding="utf-8"))
                self.assertEqual(disk_live["checkpoint_seq"], status_doc["checkpoint_seq"])
                if status_doc["phase"] in ("sweep_complete", "candidate_capture", "cycle_complete", "completed"):
                    disk_sum = json.loads((out_dir / "observatory_summary.json").read_text(encoding="utf-8"))
                    self.assertEqual(disk_sum["run_id"], disk_live["run_id"])
                leftover_tmps = list(out_dir.glob("*.tmp.*"))
                self.assertEqual(leftover_tmps, [])
                seen_checkpoints.append(disk_live)

            res = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="mock",
                    start_mhz=2138,
                    stop_mhz=2142,
                    step_mhz=4,
                    sweep_samples=1024,
                    capture_samples=512,
                    bursts_per_candidate=2,
                    escalate_on="none",
                    max_candidates=1,
                    decode_lte=False,
                    decode_nr=False,
                    cycles=2,
                    interval_s=0.01,
                    out_dir=out_dir,
                    exact_out_dir=True,
                ),
                checkpoint_callback=_on_ckpt,
            )
            summary = res["summary"]
            self.assertEqual(summary["cycles_target"], 2)
            self.assertEqual(summary["cycles_completed"], 2)
            self.assertEqual(len(summary["cycles"]), 2)
            self.assertEqual(summary["totals"]["bursts_captured"], 4)
            self.assertEqual([b["cycle_index"] for b in summary["captures"]["bursts"]], [1, 1, 2, 2])

            phases = [c["phase"] for c in seen_checkpoints]
            self.assertGreaterEqual(phases.count("sweep_complete"), 2)
            self.assertGreaterEqual(phases.count("candidate_capture"), 2)
            self.assertGreaterEqual(phases.count("cycle_complete"), 2)
            self.assertIn("interval_wait", phases)
            self.assertEqual(phases[-1], "completed")
            seqs = [c["checkpoint_seq"] for c in seen_checkpoints]
            self.assertEqual(seqs, sorted(seqs))
            self.assertEqual(len(set(seqs)), len(seqs))

            final_live = json.loads((out_dir / "live_status.json").read_text(encoding="utf-8"))
            self.assertEqual(final_live["status"], "completed")
            self.assertEqual(final_live["cycles_completed"], 2)
            self.assertEqual(final_live["device_state"]["rf_owner"], "IDLE")
            self.assertEqual(final_live["device_state"]["baud"], 115200)

        # 2. Continuous mode (--cycles 0) interrupted cleanly after cycle 1 with guaranteed IDLE/115200 teardown.
        with tempfile.TemporaryDirectory(prefix="fg_obs_cont_") as tmp:
            out_dir_cont = Path(tmp) / "cont"

            def _interrupt_after_cycle1(status_doc: dict) -> None:
                if status_doc["phase"] == "cycle_complete" and status_doc["cycles_completed"] >= 1:
                    raise KeyboardInterrupt("stop continuous observatory after cycle 1")

            res_cont = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="mock",
                    start_mhz=2138,
                    stop_mhz=2142,
                    step_mhz=4,
                    sweep_samples=1024,
                    capture_samples=512,
                    bursts_per_candidate=2,
                    escalate_on="none",
                    max_candidates=1,
                    capture_baud=1_000_000,
                    decode_lte=False,
                    decode_nr=False,
                    cycles=0,
                    interval_s=0.01,
                    out_dir=out_dir_cont,
                    exact_out_dir=True,
                ),
                checkpoint_callback=_interrupt_after_cycle1,
            )
            s_cont = res_cont["summary"]
            self.assertTrue(s_cont["interrupted"])
            self.assertEqual(s_cont["cycles_target"], 0)
            self.assertEqual(s_cont["cycles_completed"], 1)
            self.assertEqual(s_cont["totals"]["bursts_captured"], 2)
            self.assertEqual(s_cont["final_device_state"]["rf_owner"], "IDLE")
            self.assertEqual(s_cont["final_device_state"]["armed"], 0)
            self.assertEqual(s_cont["final_device_state"]["baud"], 115200)

            live_cont = json.loads((out_dir_cont / "live_status.json").read_text(encoding="utf-8"))
            self.assertEqual(live_cont["status"], "interrupted")
            self.assertTrue(live_cont["continuous"])
            self.assertTrue(live_cont["interrupted"])
            self.assertEqual(live_cont["cycles_completed"], 1)
            self.assertEqual(live_cont["device_state"]["rf_owner"], "IDLE")
            self.assertEqual(live_cont["device_state"]["baud"], 115200)
            self.assertTrue((out_dir_cont / "observatory_report.md").is_file())

    def test_live_backend_usb_jtag_passthrough_and_auto_detection(self) -> None:
        # Both explicit transport="usb_jtag" and transport="direct" (auto-detected via UINFO)
        # skip UBAUD, use usb_jtag timeout scaling, and return rf_owner=IDLE cleanly.
        for cfg_transport in ("usb_jtag", "direct"):
            usb_ser = _FullMockUnifiedSerial(console="usb_jtag", tone_mhz=1.5, amplitude=70.0)
            with tempfile.TemporaryDirectory(prefix=f"fg_obs_usbjtag_{cfg_transport}_") as tmp:
                cfg = obs.ObservatoryConfig(
                    source="live",
                    port="COM12",
                    transport=cfg_transport,
                    start_mhz=2140,
                    stop_mhz=2140,
                    step_mhz=8,
                    sweep_samples=512,
                    capture_samples=512,
                    bursts_per_candidate=2,
                    capture_baud=1_000_000,
                    out_dir=Path(tmp) / "out",
                    exact_out_dir=True,
                    decode_lte=False,
                    decode_nr=False,
                )
                res = obs.run_observatory_pipeline(cfg, live_ser=usb_ser)
                summary = res["summary"]
                self.assertTrue(summary["capability_check"]["passed"])
                self.assertEqual(summary["final_device_state"]["rf_owner"], "IDLE")
                self.assertEqual(summary["final_device_state"]["armed"], 0)
                self.assertEqual(summary["final_device_state"]["resolved_transport"], "usb_jtag")
                self.assertFalse(any(c.startswith("UBAUD") for c in usb_ser.commands_received))
                self.assertEqual(usb_ser.baud_history, [115200])
                self.assertEqual(usb_ser.device_baud, 115200)
                bursts = summary["captures"]["bursts"]
                self.assertGreaterEqual(len(bursts), 2)
                self.assertTrue(all(b.get("transport") == "usb_jtag" for b in bursts))

        # Verify dynamic timeout scaling on LiveObservatoryBackend with usb_jtag (100 bursts x 16,380 samples).
        usb_ser_t = _FullMockUnifiedSerial(console="usb_jtag")
        cfg_t = obs.ObservatoryConfig(
            source="live",
            port="COM12",
            transport="direct",
            capture_baud=1_000_000,
            deadline_s=None,
        )
        backend_t = obs.LiveObservatoryBackend(cfg_t, ser=usb_ser_t)
        seen_t: list[float | None] = []
        backend_t.client.capture = lambda **kw: (seen_t.append(kw.get("deadline_s")) or {"payload": b"", "bursts": []})  # type: ignore[method-assign]
        try:
            backend_t.capture_batch(
                freq_mhz=2140, samples=16380, rate_msps=16, gain="auto", bursts=100, stage="capture"
            )
        finally:
            backend_t.finalize()
        exp_usb_100 = s3cap.estimate_capture_timeout_s(100, 16380, 1_000_000, transport="usb_jtag")
        self.assertEqual(len(seen_t), 1)
        self.assertAlmostEqual(float(seen_t[0]), exp_usb_100, places=6)
        self.assertFalse(any(c.startswith("UBAUD") for c in usb_ser_t.commands_received))


class TestSprint4DecoupledStoragePhaseAndExperiments(unittest.TestCase):
    """Sprint 4 P0/P1 tests: decoupling, backpressure, crash-safe segments, jitter, and A1-A5 suite."""

    def test_decoupled_async_process_and_async_thread_zero_rx_drops_under_cpu_burn(self) -> None:
        # Prove both async_process (separate OS PID) and async_thread complete with 0 RX drops
        # while the decode worker executes a real CPU burn on every segment.
        for mode in ("async_process", "async_thread"):
            usb_ser = _FullMockUnifiedSerial(console="usb_jtag", tone_mhz=1.5, amplitude=70.0)
            with tempfile.TemporaryDirectory(prefix=f"fg_obs_s4_{mode}_") as tmp:
                out_dir = Path(tmp) / f"run_{mode}"
                cfg = obs.ObservatoryConfig(
                    source="live",
                    port="COM12",
                    transport="usb_jtag",
                    start_mhz=2140,
                    stop_mhz=2140,
                    step_mhz=8,
                    sweep_samples=512,
                    capture_samples=512,
                    bursts_per_candidate=6,
                    segment_bursts=2,
                    max_candidates=1,
                    escalate_on="none",
                    decode_lte=False,
                    decode_nr=False,
                    decode_mode=mode,
                    decode_queue_max=8,
                    decode_burn_ms=120.0,
                    out_dir=out_dir,
                    exact_out_dir=True,
                )
                res = obs.run_observatory_pipeline(cfg, live_ser=usb_ser)
                summary = res["summary"]
                dp = summary["decode_pipeline"]

                self.assertEqual(summary["decode_mode"], mode)
                self.assertEqual(summary["totals"]["bursts_captured"], 6)
                self.assertEqual(summary["totals"]["failures_count"], 0)
                self.assertEqual(dp["decode_segments_queued"], 3)
                self.assertEqual(dp["decode_segments_completed"], 3)
                self.assertEqual(dp["decode_segments_failed"], 0)
                self.assertEqual(summary["final_device_state"]["rf_owner"], "IDLE")
                self.assertEqual(summary["final_device_state"]["armed"], 0)
                self.assertEqual(usb_ser.rf_owner, "IDLE")

                if mode == "async_process":
                    # True OS-process isolation: worker PID differs from acquisition producer PID.
                    worker_pids = dp["decode_worker_pids"]
                    self.assertTrue(worker_pids)
                    self.assertTrue(any(pid != os.getpid() for pid in worker_pids), f"expected child PID != {os.getpid()}, got {worker_pids}")

                # Verify crash-safe segment artifacts & independent CRC32 integrity.
                seg_idx = obs.load_segments_index(out_dir)
                self.assertEqual(seg_idx["segments_count"], 3)
                self.assertEqual(seg_idx["segments_decoded"], 3)
                self.assertEqual(seg_idx["total_bursts"], 6)
                for seg in seg_idx["segments"]:
                    self.assertEqual(seg["decode_status"], "completed")
                    self.assertTrue((out_dir / seg["iq_file"]).is_file())
                    self.assertTrue((out_dir / seg["iq_meta_file"]).is_file())
                    self.assertTrue((out_dir / seg["meta_file"]).is_file())
                    self.assertTrue((out_dir / seg["decode_file"]).is_file())
                    iso = obs.load_iq8_bursts_isolated(out_dir / seg["iq_meta_file"])
                    self.assertEqual(len(iso), 2)

        # Verify capture_only writes crash-safe segments with zero decode work and replays cleanly.
        with tempfile.TemporaryDirectory(prefix="fg_obs_s4_caponly_") as tmp:
            out_cap = Path(tmp) / "cap_only"
            res_cap = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="mock",
                    start_mhz=2138,
                    stop_mhz=2142,
                    step_mhz=4,
                    sweep_samples=1024,
                    capture_samples=512,
                    bursts_per_candidate=4,
                    segment_bursts=2,
                    escalate_on="none",
                    decode_mode="capture_only",
                    out_dir=out_cap,
                    exact_out_dir=True,
                )
            )
            s_cap = res_cap["summary"]
            self.assertEqual(s_cap["decode_mode"], "capture_only")
            self.assertEqual(s_cap["decode_segments_queued"], 0)
            self.assertEqual(s_cap["decode_segments_completed"], 0)
            self.assertEqual(s_cap["totals"]["bursts_captured"], 4)
            seg_idx_cap = obs.load_segments_index(out_cap)
            self.assertEqual(seg_idx_cap["segments_count"], 2)
            self.assertTrue(all(s["decode_status"] == "capture_only" for s in seg_idx_cap["segments"]))

            # Replay the capture_only bundle offline and decode every segment cleanly.
            out_rep = Path(tmp) / "cap_only_replayed"
            res_rep = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="replay",
                    replay_path=out_cap,
                    decode_mode="inline",
                    decode_lte=False,
                    decode_nr=False,
                    out_dir=out_rep,
                    exact_out_dir=True,
                )
            )
            self.assertEqual(res_rep["summary"]["totals"]["bursts_captured"], 4)
            self.assertEqual(res_rep["summary"]["totals"]["failures_count"], 0)

    def test_bounded_queue_backpressure_metrics_emitted_in_live_status_json(self) -> None:
        # Gate the first in-flight segment deterministically so producer fills bounded queue
        # (maxsize=2) and triggers backpressure waits + disk deferral with 0 IQ drops and
        # zero timing flakiness across fast/slow CI runners.
        with tempfile.TemporaryDirectory(prefix="fg_obs_s4_bp_") as tmp:
            out_dir = Path(tmp) / "bp_run"
            live_snapshots: list[dict] = []
            worker_started = threading.Event()
            release_worker = threading.Event()

            def _gated_worker(task: dict) -> dict:
                if task["segment_id"] == "seg_0001":
                    worker_started.set()
                    release_worker.wait(timeout=10.0)
                return obs._decode_segment_worker(task)

            def _capture_live(doc: dict) -> None:
                disk_doc = json.loads((out_dir / "live_status.json").read_text(encoding="utf-8"))
                self.assertEqual(disk_doc["checkpoint_seq"], doc["checkpoint_seq"])
                for key in (
                    "decode_mode",
                    "decode_queue_max",
                    "decode_queue_depth",
                    "decode_queue_high_water",
                    "decode_segments_queued",
                    "decode_segments_completed",
                    "decode_backpressure_waits",
                    "decode_backpressure_deferred",
                ):
                    self.assertIn(key, disk_doc)
                self.assertLessEqual(disk_doc["decode_queue_depth"], 2)
                live_snapshots.append(disk_doc)
                # Once seg_0001 is popped into worker, wait briefly so seg_0002..0006 deterministically
                # saturate queue_max=2 and trigger backpressure waits + deferrals.
                if doc.get("phase") == "segment_captured" and doc.get("segments_count") == 1:
                    worker_started.wait(timeout=5.0)
                if doc.get("phase") == "candidate_capture":
                    release_worker.set()

            res = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="mock",
                    start_mhz=2138,
                    stop_mhz=2142,
                    step_mhz=4,
                    sweep_samples=1024,
                    capture_samples=512,
                    bursts_per_candidate=12,
                    segment_bursts=2,
                    max_candidates=1,
                    escalate_on="none",
                    decode_lte=False,
                    decode_nr=False,
                    decode_mode="async_thread",
                    decode_queue_max=2,
                    decode_backpressure_wait_s=0.01,
                    out_dir=out_dir,
                    exact_out_dir=True,
                ),
                checkpoint_callback=_capture_live,
                decode_worker_fn=_gated_worker,
            )
            release_worker.set()
            summary = res["summary"]
            final_live = json.loads((out_dir / "live_status.json").read_text(encoding="utf-8"))

            self.assertEqual(final_live["decode_mode"], "async_thread")
            self.assertEqual(final_live["decode_queue_max"], 2)
            self.assertEqual(final_live["decode_queue_high_water"], 2)
            self.assertEqual(final_live["decode_backpressure_waits"], 3)
            self.assertEqual(final_live["decode_backpressure_deferred"], 3)
            self.assertEqual(final_live["decode_segments_queued"], 3)
            self.assertEqual(final_live["decode_segments_completed"], 3)
            self.assertEqual(summary["totals"]["bursts_captured"], 12)
            self.assertEqual(summary["totals"]["failures_count"], 0)
            self.assertTrue(any(snap["decode_queue_depth"] == 2 for snap in live_snapshots))
            self.assertTrue(any(snap["decode_backpressure_waits"] >= 1 for snap in live_snapshots))
            self.assertTrue(any(snap["decode_backpressure_deferred"] >= 1 for snap in live_snapshots))

            # Deferred segments remain intact on disk and cleanly replayable!
            seg_idx = obs.load_segments_index(out_dir)
            self.assertEqual(seg_idx["segments_count"], 6)
            self.assertEqual(seg_idx["segments_deferred"], 3)
            self.assertEqual(seg_idx["segments_decoded"], 3)
            self.assertEqual(seg_idx["total_bursts"], 12)

            rep_out = Path(tmp) / "bp_replayed"
            rep_res = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="replay",
                    replay_path=out_dir,
                    decode_mode="inline",
                    decode_lte=False,
                    decode_nr=False,
                    out_dir=rep_out,
                    exact_out_dir=True,
                )
            )
            self.assertEqual(rep_res["summary"]["totals"]["bursts_captured"], 12)
            self.assertEqual(rep_res["summary"]["totals"]["failures_count"], 0)

    def test_sigint_mid_run_preserves_completed_segments_in_segments_index_and_replays(self) -> None:
        # Interrupt mid-run on segment #4 (burst index 6) after segments 1..3 (6 bursts) completed.
        class _MidRunInterruptBackend(obs.MockObservatoryBackend):
            def capture_single_burst(self, **kwargs):
                if kwargs.get("stage") == "capture" and int(kwargs.get("burst_index", 0)) >= 6:
                    self.baud = 1_000_000
                    self.baud_history.append(1_000_000)
                    self.rf_owner = "SDR_RX"
                    raise KeyboardInterrupt("simulated SIGINT mid-segment 4")
                return super().capture_single_burst(**kwargs)

        orig_cls = obs.MockObservatoryBackend
        obs.MockObservatoryBackend = _MidRunInterruptBackend  # type: ignore[misc]
        try:
            with tempfile.TemporaryDirectory(prefix="fg_obs_s4_sigint_seg_") as tmp:
                out_dir = Path(tmp) / "sigint_segmented"
                res = obs.run_observatory_pipeline(
                    obs.ObservatoryConfig(
                        source="mock",
                        start_mhz=2138,
                        stop_mhz=2142,
                        step_mhz=4,
                        sweep_samples=1024,
                        capture_samples=512,
                        bursts_per_candidate=10,
                        segment_bursts=2,
                        escalate_on="none",
                        capture_baud=1_000_000,
                        decode_mode="async_thread",
                        decode_lte=False,
                        decode_nr=False,
                        out_dir=out_dir,
                        exact_out_dir=True,
                    )
                )
                summary = res["summary"]
                self.assertTrue(summary["interrupted"])
                self.assertEqual(summary["final_device_state"]["rf_owner"], "IDLE")
                self.assertEqual(summary["final_device_state"]["armed"], 0)
                self.assertEqual(summary["final_device_state"]["baud"], 115200)

                # All 3 completed segments (6 bursts) must be valid, indexed, and free of temp files.
                seg_idx = obs.load_segments_index(out_dir)
                self.assertEqual(seg_idx["segments_count"], 3)
                self.assertEqual(seg_idx["total_bursts"], 6)
                self.assertEqual([s["segment_id"] for s in seg_idx["segments"]], ["seg_0001", "seg_0002", "seg_0003"])
                for seg in seg_idx["segments"]:
                    ver = s3cap.load_and_verify_iq8_capture(out_dir / seg["iq_meta_file"])
                    self.assertTrue(ver["all_crc_ok"])
                    self.assertEqual(ver["bursts_verified"], 2)
                self.assertEqual(list(out_dir.rglob("*.tmp.*")), [])

                # Replaying the interrupted directory recovers all 6 bursts cleanly.
                rep_dir = Path(tmp) / "sigint_replayed"
                obs.MockObservatoryBackend = orig_cls  # type: ignore[misc]
                rep = obs.run_observatory_pipeline(
                    obs.ObservatoryConfig(
                        source="replay",
                        replay_path=out_dir,
                        decode_mode="inline",
                        decode_lte=False,
                        decode_nr=False,
                        out_dir=rep_dir,
                        exact_out_dir=True,
                    )
                )
                self.assertEqual(rep["summary"]["totals"]["bursts_captured"], 6)
                self.assertEqual(rep["summary"]["totals"]["failures_count"], 0)
        finally:
            obs.MockObservatoryBackend = orig_cls  # type: ignore[misc]

    def test_long_run_duration_and_disk_budgets_stop_cleanly(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_obs_s4_budget_") as tmp:
            # 1. Disk budget (--max-disk-mb) stops cleanly before exhausting burst count.
            disk_dir = Path(tmp) / "disk_budget"
            res_disk = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="mock",
                    start_mhz=2138,
                    stop_mhz=2142,
                    step_mhz=4,
                    sweep_samples=1024,
                    capture_samples=4096,
                    bursts_per_candidate=30,
                    segment_bursts=2,
                    escalate_on="none",
                    decode_lte=False,
                    decode_nr=False,
                    decode_mode="async_thread",
                    max_disk_mb=0.06,
                    out_dir=disk_dir,
                    exact_out_dir=True,
                )
            )
            s_disk = res_disk["summary"]
            self.assertEqual(s_disk["segmentation"]["budget_stop_reason"], "disk_budget_reached")
            self.assertGreaterEqual(s_disk["segmentation"]["segments_count"], 1)
            self.assertLess(s_disk["totals"]["bursts_captured"], 30)
            self.assertEqual(s_disk["final_device_state"]["rf_owner"], "IDLE")
            self.assertEqual(s_disk["final_device_state"]["baud"], 115200)

            # 2. Duration budget (--duration-s) stops continuous loop cleanly.
            dur_dir = Path(tmp) / "dur_budget"
            res_dur = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    source="mock",
                    start_mhz=2138,
                    stop_mhz=2142,
                    step_mhz=4,
                    sweep_samples=512,
                    capture_samples=512,
                    bursts_per_candidate=2,
                    segment_bursts=2,
                    escalate_on="none",
                    decode_lte=False,
                    decode_nr=False,
                    decode_mode="async_thread",
                    cycles=0,
                    interval_s=0.04,
                    duration_s=0.15,
                    out_dir=dur_dir,
                    exact_out_dir=True,
                )
            )
            s_dur = res_dur["summary"]
            self.assertEqual(s_dur["segmentation"]["budget_stop_reason"], "duration_budget_reached")
            self.assertGreaterEqual(s_dur["cycles_completed"], 1)
            self.assertEqual(s_dur["final_device_state"]["rf_owner"], "IDLE")
            live_dur = json.loads((dur_dir / "live_status.json").read_text(encoding="utf-8"))
            self.assertEqual(live_dur["budget_stop_reason"], "duration_budget_reached")
            self.assertGreater(live_dur["elapsed_s"], 0.0)

    def test_fixed_vs_jittered_phase_uniformity_in_observatory_summary_and_report(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_obs_s4_phase_") as tmp:
            fixed_dir = Path(tmp) / "fixed"
            jit_dir = Path(tmp) / "jitter"
            common = dict(
                source="mock",
                start_mhz=2138,
                stop_mhz=2142,
                step_mhz=4,
                sweep_samples=1024,
                capture_samples=512,
                bursts_per_candidate=28,
                segment_bursts=10,
                escalate_on="none",
                decode_lte=False,
                decode_nr=False,
                decode_mode="inline",
                mock_inter_burst_gap_us=90_000,
                exact_out_dir=True,
            )
            res_fix = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(phase_mode="fixed", out_dir=fixed_dir, **common)
            )
            res_jit = obs.run_observatory_pipeline(
                obs.ObservatoryConfig(
                    phase_mode="jitter",
                    jitter_min_ms=0.0,
                    jitter_max_ms=20.0,
                    jitter_seed=1234,
                    out_dir=jit_dir,
                    **common,
                )
            )

            pd_fix = res_fix["summary"]["phase_diagnostics"]
            pd_jit = res_jit["summary"]["phase_diagnostics"]
            self.assertEqual(pd_fix["overall_aliasing_risk"], "high")
            self.assertEqual(pd_jit["overall_aliasing_risk"], "low")
            for p_key in ("5000", "10000", "20000"):
                hf = pd_fix["gap_mod_us"][p_key]
                hj = pd_jit["gap_mod_us"][p_key]
                self.assertEqual(hf["occupied_bins"], 1)
                self.assertAlmostEqual(hf["uniformity_score"], 0.0, places=4)
                self.assertGreaterEqual(hj["bin_occupancy"], 0.7)
                self.assertGreater(hj["uniformity_score"], 0.85)

            rep_md = (jit_dir / "observatory_report.md").read_text(encoding="utf-8")
            self.assertIn("Sampling Phase-Coverage & Aliasing Diagnostics", rep_md)
            self.assertIn("20,000 us", rep_md)

    def test_a4_lo_shift_classifier_separates_external_tone_from_fixed_baseband_spur(self) -> None:
        fs_hz = 16_000_000.0
        n_samp = 8192
        rng_a = random.Random(501)
        rng_b = random.Random(502)

        def _synth(ext_bb_hz: float, spur_bb_hz: float, rng: random.Random, *, include_ext: bool = True, include_spur: bool = True) -> list[complex]:
            out: list[complex] = []
            for k in range(n_samp):
                z = complex(rng.gauss(0.0, 1.0), rng.gauss(0.0, 1.0)) + complex(25.0, -18.0)
                if include_ext:
                    z += 12.0 * cmath.exp(2j * math.pi * (ext_bb_hz / fs_hz) * k)
                if include_spur:
                    z += 10.0 * cmath.exp(2j * math.pi * (spur_bb_hz / fs_hz) * k)
                out.append(z)
            return out

        # Capture A (LO = 2140 MHz): external tone at +2.5 MHz BB (2142.5 MHz RF) + fixed spur at -3.0 MHz BB.
        # Capture B (LO = 2141 MHz, delta_f = +1.0 MHz): external moves to +1.5 MHz BB; fixed spur stays at -3.0 MHz BB.
        cap_a = {"complex_samples": _synth(2_500_000.0, -3_000_000.0, rng_a), "sample_rate_hz": fs_hz, "freq_mhz": 2140}
        cap_b = {"complex_samples": _synth(1_500_000.0, -3_000_000.0, rng_b), "sample_rate_hz": fs_hz, "freq_mhz": 2141}

        cls = obs.classify_external_vs_spur_by_lo_shift(cap_a, cap_b, delta_f_mhz=1.0)
        self.assertEqual(cls["dominant_classification"], "mixed_external_and_spur")
        self.assertEqual(cls["counts"]["external_rf"], 1)
        self.assertEqual(cls["counts"]["internal_baseband_spur"], 1)

        ext = cls["external_signals"][0]
        spur = cls["internal_spurs"][0]
        self.assertAlmostEqual(ext["peak_a_bb_mhz"], 2.5, delta=0.03)
        self.assertAlmostEqual(ext["observed_shift_hz"], -1_000_000.0, delta=25_000.0)
        self.assertAlmostEqual(spur["peak_a_bb_mhz"], -3.0, delta=0.03)
        self.assertAlmostEqual(spur["observed_shift_hz"], 0.0, delta=25_000.0)

        # Pure external-only vs pure internal-spur-only vs inverted-image sign check.
        cls_ext = obs.classify_external_vs_spur_by_lo_shift(
            _synth(2_000_000.0, 0.0, random.Random(601), include_spur=False),
            _synth(1_000_000.0, 0.0, random.Random(602), include_spur=False),
            delta_f_mhz=1.0,
        )
        self.assertEqual(cls_ext["dominant_classification"], "external_rf")

        cls_spur = obs.classify_external_vs_spur_by_lo_shift(
            _synth(0.0, -2_000_000.0, random.Random(603), include_ext=False),
            _synth(0.0, -2_000_000.0, random.Random(604), include_ext=False),
            delta_f_mhz=1.0,
        )
        self.assertEqual(cls_spur["dominant_classification"], "internal_baseband_spur")

        cls_img = obs.classify_external_vs_spur_by_lo_shift(
            _synth(2_000_000.0, 0.0, random.Random(605), include_spur=False),
            _synth(3_000_000.0, 0.0, random.Random(606), include_spur=False),
            delta_f_mhz=1.0,
        )
        self.assertEqual(cls_img["dominant_classification"], "image_or_inverted_lo_shift")

        with self.assertRaises(ValueError):
            obs.classify_external_vs_spur_by_lo_shift(cap_a, cap_b, delta_f_mhz=0.0)

    def test_controlled_rf_experiments_a1_to_a5_cli_and_compare_runs(self) -> None:
        # 1. Verify default decode_mode auto-resolves to async_process for live / multi-cycle / duration-s.
        for extra_args in (
            ["--source", "live", "--port", "COM12", "--band", "eu_band1"],
            ["--source", "mock", "--band", "eu_band1", "--cycles", "0"],
            ["--source", "mock", "--band", "eu_band1", "--duration-s", "60"],
        ):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main([*extra_args, "--dry-run", "--json"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf.getvalue())["decode_mode"], "async_process")

        # 2. Execute A1-A5 tagged runs via CLI and compare with --compare-dirs.
        with tempfile.TemporaryDirectory(prefix="fg_obs_s4_a1_a5_") as tmp:
            dir_a = Path(tmp) / "run_a_indoor_bare"
            dir_b = Path(tmp) / "run_b_outdoor_backpack"
            dir_c = Path(tmp) / "run_c_lo_shift"
            cmp_out = Path(tmp) / "compare_out"

            common_cli = [
                "--source", "mock",
                "--start-mhz", "2138",
                "--stop-mhz", "2142",
                "--step-mhz", "4",
                "--sweep-samples", "1024",
                "--capture-samples", "1024",
                "--bursts", "6",
                "--segment-bursts", "3",
                "--escalate-on", "none",
                "--no-lte",
                "--no-nr",
                "--decode-mode", "inline",
                "--exact-out-dir",
            ]

            for args in (
                [
                    *common_cli,
                    "--out-dir", str(dir_a),
                    "--experiment-id", "A1_A3_A5_indoor_bare",
                    "--env-label", "indoor",
                    "--antenna-orientation", "vertical",
                    "--gain-list", "auto,40",
                    "--enclosure-state", "bare",
                    "--phase-mode", "fixed",
                ],
                [
                    *common_cli,
                    "--out-dir", str(dir_b),
                    "--experiment-id", "A1_A2_A5_outdoor_bp",
                    "--env-label", "outdoor",
                    "--antenna-orientation", "horizontal",
                    "--enclosure-state", "backpack",
                    "--phase-mode", "jitter",
                    "--jitter-min-ms", "0",
                    "--jitter-max-ms", "20",
                    "--jitter-seed", "17",
                ],
                [
                    *common_cli,
                    "--out-dir", str(dir_c),
                    "--experiment-id", "A4_shift_plus1mhz",
                    "--env-label", "indoor",
                    "--antenna-orientation", "vertical",
                    "--center-shift-mhz", "1",
                    "--enclosure-state", "bare",
                    "--phase-mode", "fixed",
                ],
            ):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli.main([*args, "--json"])
                self.assertEqual(rc, 0)

            sum_a = json.loads((dir_a / "observatory_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(sum_a["experiment_metadata"]["experiment_id"], "A1_A3_A5_indoor_bare")
            self.assertEqual(sum_a["experiment_metadata"]["env_label"], "indoor")
            self.assertEqual(sum_a["experiment_metadata"]["enclosure_state"], "bare")
            self.assertEqual(sum_a["experiment_metadata"]["gain_list"], ["auto", 40])
            self.assertEqual(len(sum_a["experiment_metadata"]["gain_sweep"]), 2)
            # 6 bursts x 2 gains = 12 bursts total
            self.assertEqual(sum_a["totals"]["bursts_captured"], 12)

            sum_c = json.loads((dir_c / "observatory_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(sum_c["experiment_metadata"]["center_shift_mhz"], 1.0)
            self.assertEqual(sum_c["captures"]["candidates"][0]["freq_mhz"], 2141)
            self.assertEqual(sum_c["captures"]["candidates"][0]["nominal_freq_mhz"], 2140)

            # Compare all 3 runs via CLI --compare-dirs + --compare-out.
            buf_cmp = io.StringIO()
            with redirect_stdout(buf_cmp):
                rc_cmp = cli.main(
                    [
                        "--compare-dirs",
                        str(dir_a),
                        str(dir_b),
                        str(dir_c),
                        "--compare-out",
                        str(cmp_out),
                        "--json",
                    ]
                )
            self.assertEqual(rc_cmp, 0)
            cmp_json = json.loads(buf_cmp.getvalue())
            self.assertEqual(cmp_json["runs_count"], 3)
            for axis in (
                "A1_location_env_label",
                "A2_antenna_orientation",
                "A3_gain_sweep",
                "A4_center_shift_lo",
                "A5_enclosure_state",
                "phase_mode",
            ):
                self.assertIn(axis, cmp_json["varied_axes"])
            self.assertTrue((cmp_out / "comparison_summary.json").is_file())
            self.assertTrue((cmp_out / "comparison_report.md").is_file())
            cmp_md = (cmp_out / "comparison_report.md").read_text(encoding="utf-8")
            self.assertIn("Controlled RF Experiment Cross-Run Comparison", cmp_md)
            self.assertIn("A1_A3_A5_indoor_bare", cmp_md)
            self.assertIn("A4 LO-Shift", cmp_md)

    def test_atomic_write_retries_transient_windows_permission_errors(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fg_obs_win_retry_") as tmp:
            target = Path(tmp) / "observatory_summary.json"
            orig_replace = obs.os.replace
            orig_sleep = obs.time.sleep
            calls = {"n": 0}

            def _flaky_replace(src, dst):
                calls["n"] += 1
                if calls["n"] <= 8:
                    raise PermissionError(13, "Access is denied")
                return orig_replace(src, dst)

            obs.os.replace = _flaky_replace  # type: ignore[assignment]
            obs.time.sleep = lambda _s: None  # type: ignore[assignment]
            try:
                obs._atomic_write_json(target, {"ok": True, "retries": 8})
            finally:
                obs.os.replace = orig_replace  # type: ignore[assignment]
                obs.time.sleep = orig_sleep  # type: ignore[assignment]

            self.assertEqual(calls["n"], 9)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"ok": True, "retries": 8})


if __name__ == "__main__":
    unittest.main()
