#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for WP2 Automated Radio Observatory pipeline and CLI."""

from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "analysis", ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import auto_radio_observatory as cli  # noqa: E402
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
                f" gain_max=82 baud={self.device_baud} iq_tx=uart0 rf_uncertain=0 teardown_faults=0\n"
            )
            return
        if cmd == "USTATUS":
            self.commands_received.append(line)
            if self._host_baud != self.device_baud:
                return
            self._emit_str(
                f"USTATUS owner={self.rf_owner} lease_id=1 total_leases=2 sdr_leases=1"
                f" fault_count=0 guard_ok=1 tx_armed={self.armed} tx_scope=none"
                f" uart_overflows=0 rf_uncertain=0 teardown_faults=0 uptime_ms=10000\n"
            )
            return
        if cmd == "UMEM":
            self.commands_received.append(line)
            if self._host_baud != self.device_baud:
                return
            self._emit_str(
                f"UMEM heap_int_free=126768 heap_int_min={self.heap_int_min}"
                f" heap_int_largest=110592 heap_free=200000 heap_min=195000 stack_hwm=4152 guard_ok=1\n"
            )
            return
        if cmd == "UTX_STATUS":
            self.commands_received.append(line)
            if self._host_baud != self.device_baud:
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


if __name__ == "__main__":
    unittest.main()
