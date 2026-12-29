#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Unit tests for WP5 Flipper Sub-GHz (CC1101) passive observation & C audit."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import subghz_passive_obs as subghz  # noqa: E402

SUBGHZ_H = ROOT / "firmware" / "flipper_app" / "services" / "subghz_obs.h"
SUBGHZ_C = ROOT / "firmware" / "flipper_app" / "services" / "subghz_obs.c"


def _locate_ufbt_arm_gcc_and_sdk() -> tuple[Path, Path] | None:
    """Locate local uFBT arm-none-eabi-gcc and Flipper SDK 1.4.3 headers if present."""
    ufbt_root = Path(os.environ.get("UFBT_HOME", Path.home() / ".ufbt"))
    sdk_opts = ufbt_root / "current" / "sdk_headers" / "sdk.opts"
    if not sdk_opts.is_file():
        return None
    candidates = [
        ufbt_root / "toolchain" / "x86_64-windows" / "bin" / "arm-none-eabi-gcc.exe",
        ufbt_root / "toolchain" / "current" / "bin" / "arm-none-eabi-gcc.exe",
        ufbt_root / "toolchain" / "x86_64-linux" / "bin" / "arm-none-eabi-gcc",
        ufbt_root / "toolchain" / "current" / "bin" / "arm-none-eabi-gcc",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand, sdk_opts
    found = shutil.which("arm-none-eabi-gcc")
    if found:
        return Path(found), sdk_opts
    return None


class TestSubGhzCRxOnlySafetyAudit(unittest.TestCase):
    def test_static_rx_only_audit_passes(self) -> None:
        res = subghz.audit_c_rx_only(SUBGHZ_H, SUBGHZ_C)
        self.assertTrue(res["rx_only_audit_pass"], f"violations: {res['violations']}")
        self.assertTrue(res["has_idle_restore"])
        self.assertTrue(res["has_sleep_restore"])
        self.assertTrue(res["has_freq_validation"])
        self.assertTrue(res["has_rssi_sampling"])
        self.assertTrue(res["has_compile_guard"])
        self.assertFalse(res["has_spdx_header"], "FAP C/H stays without SPDX under Gate G1/G4")
        self.assertFalse(res["has_float_printf"])
        self.assertFalse(res["has_heap_alloc"])

    def test_c_band_table_matches_python_bands(self) -> None:
        c_text = SUBGHZ_C.read_text(encoding="utf-8")
        for band_name, spec in subghz.SUBGHZ_BANDS.items():
            self.assertIn(f'"{band_name}"', c_text)
            self.assertIn(f".start_hz = {spec.start_hz}U", c_text)
            self.assertIn(f".stop_hz = {spec.stop_hz}U", c_text)
            self.assertIn(f".default_step_hz = {spec.default_step_hz}U", c_text)

    def test_static_audit_catches_injected_tx_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            h = Path(tmp) / "subghz_obs.h"
            c = Path(tmp) / "subghz_obs.c"
            h.write_text(SUBGHZ_H.read_text(encoding="utf-8"), encoding="utf-8")
            bad = SUBGHZ_C.read_text(encoding="utf-8") + "\nvoid bad(void){ furi_hal_subghz_tx(); }\n"
            c.write_text(bad, encoding="utf-8")
            res = subghz.audit_c_rx_only(h, c)
            self.assertFalse(res["rx_only_audit_pass"])
            self.assertTrue(any("furi_hal_subghz_tx" in v for v in res["violations"]))

    def test_arm_none_eabi_gcc_syntax_and_object_compile_when_present(self) -> None:
        found = _locate_ufbt_arm_gcc_and_sdk()
        if found is None:
            self.skipTest("local uFBT arm-none-eabi-gcc / SDK 1.4.3 headers not present")
        gcc, sdk_opts_path = found
        opts = json.loads(sdk_opts_path.read_text(encoding="utf-8"))
        sdk_root = sdk_opts_path.parent.as_posix()
        cc_args_raw = opts["cc_args"].replace("SDK_ROOT_DIR", sdk_root)
        cc_flags = shlex.split(cc_args_raw)

        # Ensure Windows/Linux GCC helper binaries & DLLs resolve cleanly.
        env = os.environ.copy()
        env["PATH"] = str(gcc.parent) + os.pathsep + env.get("PATH", "")

        # 1. Explicit -fsyntax-only check + full object compile with FLIPPERGOTCHI_ENABLE_SUBGHZ_OBS=1.
        with tempfile.TemporaryDirectory() as tmp:
            cmd_syntax = [
                str(gcc),
                *cc_flags,
                "-DFLIPPERGOTCHI_ENABLE_SUBGHZ_OBS=1",
                f"-I{SUBGHZ_C.parent.as_posix()}",
                "-fsyntax-only",
                str(SUBGHZ_C),
            ]
            proc_syn = subprocess.run(cmd_syntax, capture_output=True, text=True, check=False, env=env)
            self.assertEqual(
                proc_syn.returncode,
                0,
                f"arm-none-eabi-gcc -fsyntax-only failed:\nSTDOUT:\n{proc_syn.stdout}\nSTDERR:\n{proc_syn.stderr}",
            )

            obj_enabled = Path(tmp) / "subghz_obs_enabled.o"
            cmd_enabled = [
                str(gcc),
                *cc_flags,
                "-DFLIPPERGOTCHI_ENABLE_SUBGHZ_OBS=1",
                f"-I{SUBGHZ_C.parent.as_posix()}",
                "-c",
                str(SUBGHZ_C),
                "-o",
                str(obj_enabled),
            ]
            proc = subprocess.run(cmd_enabled, capture_output=True, text=True, check=False, env=env)
            self.assertEqual(
                proc.returncode,
                0,
                f"arm-none-eabi-gcc failed (enabled):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertTrue(obj_enabled.is_file())

            # Inspect object symbols with arm-none-eabi-nm if available: zero TX refs!
            nm = gcc.with_name(gcc.name.replace("gcc", "nm"))
            if nm.is_file():
                nm_proc = subprocess.run(
                    [str(nm), "-u", str(obj_enabled)],
                    capture_output=True,
                    text=True,
                    check=True,
                    env=env,
                )
                undef_syms = nm_proc.stdout
                for forbidden in subghz.FORBIDDEN_TX_IDENTIFIERS:
                    self.assertNotIn(forbidden, undef_syms)
                self.assertIn("furi_hal_subghz_idle", undef_syms)
                self.assertIn("furi_hal_subghz_sleep", undef_syms)
                self.assertIn("furi_hal_subghz_get_rssi", undef_syms)
                self.assertIn("furi_hal_subghz_is_frequency_valid", undef_syms)

            # 2. Default public_release compile: zero Sub-GHz symbols & zero text/data growth.
            obj_disabled = Path(tmp) / "subghz_obs_public_release.o"
            cmd_disabled = [
                str(gcc),
                *cc_flags,
                "-DFLIPPERGOTCHI_PUBLIC_RELEASE=1",
                f"-I{SUBGHZ_C.parent.as_posix()}",
                "-c",
                str(SUBGHZ_C),
                "-o",
                str(obj_disabled),
            ]
            proc_dis = subprocess.run(cmd_disabled, capture_output=True, text=True, check=False, env=env)
            self.assertEqual(
                proc_dis.returncode,
                0,
                f"arm-none-eabi-gcc failed (public_release):\nSTDERR:\n{proc_dis.stderr}",
            )
            if nm.is_file():
                nm_dis = subprocess.run(
                    [str(nm), str(obj_disabled)],
                    capture_output=True,
                    text=True,
                    check=True,
                    env=env,
                )
                self.assertNotIn("furi_hal_subghz", nm_dis.stdout)
                self.assertNotIn("subghz_obs_", nm_dis.stdout)


class TestSubGhzBandsAndValidation(unittest.TestCase):
    def test_four_required_bands_and_exact_bounds(self) -> None:
        self.assertEqual(
            set(subghz.SUBGHZ_BANDS.keys()),
            {"radiosonde_400", "ism_433", "amateur_sat_435", "ism_868_eu"},
        )
        expected = {
            "radiosonde_400": (400_000_000, 406_000_000),
            "ism_433": (433_050_000, 434_790_000),
            "amateur_sat_435": (435_000_000, 438_000_000),
            "ism_868_eu": (868_000_000, 868_600_000),
        }
        for name, (lo, hi) in expected.items():
            band = subghz.get_band(name)
            self.assertEqual((band.start_hz, band.stop_hz), (lo, hi))
            self.assertTrue(subghz.validate_frequency_hz(lo, name))
            self.assertTrue(subghz.validate_frequency_hz(hi, name))
            self.assertFalse(subghz.validate_frequency_hz(lo - 1, name))
            self.assertFalse(subghz.validate_frequency_hz(hi + 1, name))

    def test_cross_band_and_step_bounds_rejected(self) -> None:
        self.assertFalse(subghz.validate_frequency_hz(433_920_000, "ism_868_eu"))
        self.assertFalse(subghz.validate_frequency_hz(315_000_000))
        with self.assertRaises(ValueError):
            subghz.compute_sweep_frequencies("ism_433", start_hz=432_000_000)
        with self.assertRaises(ValueError):
            subghz.compute_sweep_frequencies("ism_433", step_hz=1_000)  # < 5 kHz min
        with self.assertRaises(ValueError):
            subghz.compute_sweep_frequencies("radiosonde_400", step_hz=10_000)  # 601 > 256 cap
        freqs = subghz.compute_sweep_frequencies("radiosonde_400", step_hz=25_000)
        self.assertEqual(len(freqs), 241)
        self.assertEqual(freqs[0], 400_000_000)
        self.assertEqual(freqs[-1], 406_000_000)


class TestSubGhzParserAndSyntheticSweeps(unittest.TestCase):
    def test_text_and_jsonl_parser_roundtrip(self) -> None:
        sample = subghz.SubGhzSampleRecord(
            seq=7,
            band="ism_433",
            freq_hz=433_920_000,
            actual_hz=433_919_982,
            rssi_dbm=-64.25,
            rssi_min_dbm=-65.5,
            rssi_max_dbm=-63.0,
            lqi=28,
            dwell_ms=10,
            samples=4,
            valid=True,
            tick_ms=12345,
        )
        summary = subghz.SubGhzSweepSummaryRecord(
            seq=8,
            band="ism_433",
            start_hz=433_050_000,
            stop_hz=434_790_000,
            step_hz=25_000,
            bins=70,
            valid_bins=69,
            invalid_bins=1,
            peak_freq_hz=433_919_982,
            peak_rssi_dbm=-51.5,
            noise_floor_dbm=-103.5,
            elapsed_ms=780,
            canceled=False,
        )
        # Include leading UART prompt prefix and negative sub-1 dBm value edge case.
        neg_small = subghz.SubGhzSampleRecord(
            seq=9,
            band="ism_868_eu",
            freq_hz=868_300_000,
            actual_hz=868_300_000,
            rssi_dbm=-0.5,
            rssi_min_dbm=-0.75,
            rssi_max_dbm=-0.25,
            lqi=10,
            dwell_ms=10,
            samples=4,
            valid=True,
            tick_ms=12500,
        )
        parsed = subghz.parse_fgsubghz_stream(
            [
                "I (42) app: boot ready",
                "> " + sample.to_text(),
                sample.to_jsonl(),
                neg_small.to_text(),
                summary.to_text(),
                summary.to_jsonl(),
                "FOO_FGSUBGHZ SAMPLE SEQ:1",  # must be ignored (uppercase prefix)
            ]
        )
        self.assertEqual(parsed["errors"], [])
        self.assertEqual(len(parsed["samples"]), 3)
        self.assertEqual(len(parsed["sweeps"]), 2)
        self.assertEqual(parsed["samples"][0], sample)
        self.assertEqual(parsed["samples"][1], sample)
        self.assertEqual(parsed["samples"][2], neg_small)
        self.assertEqual(parsed["sweeps"][0], summary)
        self.assertEqual(parsed["sweeps"][1], summary)

    def test_parser_rejects_non_rx_only_records(self) -> None:
        bad_text = (
            "FGSUBGHZ SAMPLE SEQ:1 BAND:ism_433 FREQ:433920000 ACTUAL:433920000 "
            "RSSI_CDBM:-6000 MIN_CDBM:-6100 MAX_CDBM:-5900 LQI:20 DWELL_MS:10 "
            "N:4 VALID:1 TICK:100 RX_ONLY:0"
        )
        with self.assertRaises(ValueError):
            subghz.parse_fgsubghz_line(bad_text)
        bad_json = json.dumps({"type": "fgsubghz_sample", "rx_only": False, "seq": 1})
        with self.assertRaises(ValueError):
            subghz.parse_fgsubghz_line(bad_json)

    def test_reference_sweep_accuracy_resolution_and_repeatability(self) -> None:
        tones = [
            subghz.ReferenceTone(freq_hz=433_400_000, power_dbm=-68.0, label="weak_ref"),
            subghz.ReferenceTone(freq_hz=434_150_000, power_dbm=-53.0, label="strong_ref"),
        ]
        # Inject a constant -4.2 dB uncalibrated offset: relative delta must stay accurate!
        sweeps = [
            subghz.generate_synthetic_sweep(
                "ism_433",
                tones,
                step_hz=25_000,
                uncalibrated_offset_db=-4.2,
                seed=500 + k,
                seq_start=1 + k * 100,
            )
            for k in range(10)
        ]
        # Deterministic reproducibility check.
        dup = subghz.generate_synthetic_sweep(
            "ism_433", tones, step_hz=25_000, uncalibrated_offset_db=-4.2, seed=500, seq_start=1
        )
        self.assertEqual(sweeps[0]["text_lines"], dup["text_lines"])

        rep = subghz.evaluate_repeatability(sweeps, tones)
        self.assertTrue(rep["simulated"])
        self.assertFalse(rep["calibrated"])
        self.assertEqual(rep["sweeps"], 10)
        self.assertEqual(rep["tone_detection_rate"], 1.0)
        self.assertLessEqual(rep["worst_freq_error_hz"], 25_000)
        self.assertLessEqual(rep["worst_relative_power_error_db"], 2.0)
        self.assertLessEqual(rep["pooled_bin_rssi_std_db"], 1.2)
        self.assertEqual(rep["peak_freq_jitter_hz"], 0)

    def test_noise_only_negative_control_and_invalid_bins(self) -> None:
        sw = subghz.generate_synthetic_sweep(
            "ism_868_eu",
            tones=[],
            invalid_bin_indices=frozenset({2, 5}),
            seed=99,
        )
        self.assertEqual(sw["summary"].invalid_bins, 2)
        self.assertEqual(sw["summary"].valid_bins, sw["summary"].bins - 2)
        ev = subghz.evaluate_reference_sweep(sw["samples"], expected_tones=[])
        self.assertEqual(ev["invalid_bins"], 2)
        self.assertEqual(ev["detected_peaks"], [])
        self.assertTrue(ev["all_tones_detected"])

    def test_cli_selftest_and_audit(self) -> None:
        self.assertEqual(subghz.main(["--audit-c"]), 0)
        res = subghz.run_selftest()
        self.assertTrue(res["selftest_ok"])


if __name__ == "__main__":
    unittest.main()
