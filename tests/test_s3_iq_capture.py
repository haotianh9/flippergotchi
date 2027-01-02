# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline unit tests for tools/s3_iq_capture.py and S3 unified USTRESS/USDR_CAP/UBAUD contracts."""

from __future__ import annotations

import json
import math
import re
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
ANALYSIS = ROOT / "analysis"
for p in (TOOLS, ANALYSIS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import esp_sdr_iq  # noqa: E402
import espsdr_probe  # noqa: E402
import s3_iq_capture as cap  # noqa: E402
import verify_uart_stress as vstress  # noqa: E402


class TestS3IqCaptureParsersAndCodec(unittest.TestCase):
    def test_parse_valid_and_invalid_hdr_end_ubaud(self) -> None:
        hdr_line = (
            "USDR_CAP_HDR seq=7 ts_us=1234567 freq_mhz=2140 rate_msps=16 "
            "samples=16380 bytes=32760 gain_mode=auto gain_code=-1 "
            "iq_fmt=iq8_qneg clipped=3 pll_in_window=1 crc32=0a1b2c3d "
            "capture_us=1030 gap_us=4200"
        )
        hdr = cap.parse_usdr_cap_hdr(hdr_line)
        self.assertEqual(hdr["seq"], 7)
        self.assertEqual(hdr["ts_us"], 1234567)
        self.assertEqual(hdr["freq_mhz"], 2140)
        self.assertEqual(hdr["rate_msps"], 16)
        self.assertEqual(hdr["samples"], 16380)
        self.assertEqual(hdr["bytes"], 32760)
        self.assertEqual(hdr["gain_mode"], "auto")
        self.assertEqual(hdr["gain_code"], -1)
        self.assertEqual(hdr["iq_fmt"], "iq8_qneg")
        self.assertEqual(hdr["clipped"], 3)
        self.assertTrue(hdr["pll_in_window"])
        self.assertEqual(hdr["crc32"], "0a1b2c3d")
        self.assertEqual(hdr["capture_us"], 1030)
        self.assertEqual(hdr["gap_us"], 4200)

        # Reject missing fields, wrong iq_fmt, bad sample range, mismatched bytes, bad crc32
        with self.assertRaises(ValueError):
            cap.parse_usdr_cap_hdr("USDR_CAP_HDR seq=1 samples=256")
        with self.assertRaises(ValueError):
            cap.parse_usdr_cap_hdr(hdr_line.replace("iq_fmt=iq8_qneg", "iq_fmt=iq16"))
        with self.assertRaises(ValueError):
            cap.parse_usdr_cap_hdr(hdr_line.replace("samples=16380 bytes=32760", "samples=20000 bytes=40000"))
        with self.assertRaises(ValueError):
            cap.parse_usdr_cap_hdr(hdr_line.replace("bytes=32760", "bytes=100"))
        with self.assertRaises(ValueError):
            cap.parse_usdr_cap_hdr(hdr_line.replace("crc32=0a1b2c3d", "crc32=zzzzzzzz"))

        end = cap.parse_usdr_cap_end(
            "USDR_CAP_END ok=1 seq=7 samples=16380 bytes=32760 crc32=0a1b2c3d guard_ok=1 transport=uart0"
        )
        self.assertTrue(end["ok"])
        self.assertTrue(end["guard_ok"])
        self.assertEqual(end["transport"], "uart0")

        ub = cap.parse_ubaud_reply("UBAUD ok=1 baud=1000000 prev_baud=115200 revert_s=30")
        self.assertTrue(ub["ok"])
        self.assertEqual(ub["baud"], 1000000)
        self.assertEqual(ub["prev_baud"], 115200)
        self.assertEqual(ub["revert_s"], 30)

        # WP1 extended header metadata + abort/summary/ustatus/ustop parsers
        hdr_ext = cap.parse_usdr_cap_hdr(
            "USDR_CAP_HDR burst_idx=2 burst_total=100 seq=9 ts_us=2000000 freq_mhz=2140 "
            "rate_msps=16 samples=16380 bytes=32760 gain_mode=auto gain_code=-1 "
            "iq_fmt=iq8_qneg clipped=0 pll_in_window=1 crc32=deadbeef "
            "capture_us=1024 gap_us=15000 heap_int_min=124756"
        )
        self.assertEqual(hdr_ext["burst_idx"], 2)
        self.assertEqual(hdr_ext["burst_total"], 100)
        self.assertEqual(hdr_ext["heap_int_min"], 124756)

        ab = cap.parse_usdr_cap_abort(
            "USDR_CAP_ABORT burst_idx=3 burst_total=10 seq=12 bursts_completed=3 "
            "bytes_sent=512 bytes_expected=32760 reason=operator_stop err=0 "
            "rf_owner=IDLE rf_uncertain=0 heap_int_min=124000"
        )
        self.assertEqual(ab["burst_idx"], 3)
        self.assertEqual(ab["bytes_sent"], 512)
        self.assertEqual(ab["reason"], "operator_stop")
        self.assertEqual(ab["rf_owner"], "IDLE")
        self.assertFalse(ab["rf_uncertain"])

        sm = cap.parse_usdr_cap_summary(
            "USDR_CAP_SUMMARY ok=1 aborted=0 reason=ok bursts_completed=10 burst_total=10 "
            "total_samples=163800 total_bytes=327600 capture_us_sum=10240 gap_us_sum=90000 "
            "wall_us=100240 guard_ok=1 rf_owner=IDLE rf_uncertain=0 heap_int_min=124000"
        )
        self.assertTrue(sm["ok"])
        self.assertFalse(sm["aborted"])
        self.assertEqual(sm["rf_owner"], "IDLE")
        self.assertEqual(sm["heap_int_min"], 124000)

        dn = cap.parse_usdr_cap_summary(
            "USDR_CAP_DONE ok=0 aborted=1 reason=operator_stop bursts_completed=3 burst_total=10 "
            "total_samples=3072 total_bytes=6144 capture_us_sum=192 gap_us_sum=3000 "
            "wall_us=3192 guard_ok=1 rf_owner=IDLE rf_uncertain=0 heap_int_min=124000"
        )
        self.assertEqual(dn["kind"], "USDR_CAP_DONE")
        self.assertTrue(dn["aborted"])
        self.assertEqual(dn["rf_owner"], "IDLE")

        ust = cap.parse_ustatus_reply(
            "USTATUS owner=IDLE lease_id=4 total_leases=4 fault_count=0 cleanup_count=4 "
            "guard_ok=1 tx_armed=0 rf_uncertain=0 teardown_faults=0 uptime_ms=12345"
        )
        self.assertEqual(ust["rf_owner"], "IDLE")
        self.assertFalse(ust["rf_uncertain"])
        self.assertTrue(ust["guard_ok"])

        ustop = cap.parse_ustop_reply("USTOP ok=1 rf_owner=IDLE tx_armed=0 reason=stop")
        self.assertTrue(ustop["ok"])
        self.assertEqual(ustop["rf_owner"], "IDLE")

    def test_iq8_qneg_pack_unpack_sign_and_tone_parity(self) -> None:
        # Matches fg_dsp_pack_iq8 and espsdr_probe.decode_cap16 Q-negation convention.
        pairs = [(25, -10), (-50, 20), (127, -127), (-128, 127), (0, 0)]
        raw = cap.pack_iq8_qneg(pairs)
        self.assertEqual(struct.unpack(f"<{len(raw)}b", raw), (25, 10, -50, -20, 127, 127, -128, -127, 0, 0))
        self.assertEqual(cap.unpack_iq8_qneg(raw), pairs)
        self.assertEqual(espsdr_probe.decode_cap16(raw), pairs)

        # Edge byte: wire -Q = -128 unpacks cleanly to Q = +128 without overflow.
        edge = struct.pack("<bb", 12, -128)
        self.assertEqual(cap.unpack_iq8_qneg(edge), [(12, 128)])

        # Positive +1 MHz tone at 16 MS/s must peak at bin +16 (not -16) after unpacking.
        n = 256
        tone_raw = cap.generate_synthetic_iq8(n, rate_msps=16, tone_mhz=1.0, amplitude=80.0)
        z = cap.iq8_qneg_to_complex(tone_raw)
        spec = esp_sdr_iq.fft_radix2(z)
        mags = [abs(v) for v in spec]
        peak_bin = max(range(n), key=lambda k: mags[k])
        self.assertEqual(peak_bin, 16)
        self.assertGreater(mags[16], mags[n - 16] * 50.0)


class TestS3IqCaptureSessionAndBaudRevert(unittest.TestCase):
    def test_full_16380_capture_at_1mbaud_and_clean_revert_to_115200(self) -> None:
        mock_ser = cap.MockS3IqSerial(tone_mhz=1.0)
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "band1_test"
            res = cap.run_capture_session(
                ser=mock_ser,
                freq_mhz=2140,
                samples=16380,
                rate_msps=16,
                gain="auto",
                bursts=1,
                capture_baud=1000000,
                revert_s=45,
                out_prefix=prefix,
                write_npz=True,
            )
            self.assertEqual(res["total_samples"], 16380)
            self.assertEqual(res["total_bytes"], 32760)
            self.assertTrue(res["all_crc_ok"])
            self.assertTrue(res["all_guard_ok"])
            self.assertTrue(res["baud_reverted_to_115200"])

            # Verify exact baud transition sequence: 115200 -> 1000000 -> 115200
            self.assertEqual(mock_ser.baud_history, [115200, 1000000, 115200])
            self.assertEqual(mock_ser.baudrate, 115200)
            self.assertEqual(mock_ser.device_baud, 115200)
            self.assertIn("UBAUD 1000000 45", mock_ser.commands_received)
            self.assertIn("UBAUD 115200", mock_ser.commands_received)

            # Verify .iq8, .json, and .npz artifacts + offline replay
            iq8_path = prefix.with_suffix(".iq8")
            meta_path = prefix.with_suffix(".json")
            npz_path = prefix.with_suffix(".npz")
            self.assertTrue(iq8_path.is_file())
            self.assertTrue(meta_path.is_file())
            self.assertTrue(npz_path.is_file())
            self.assertEqual(iq8_path.stat().st_size, 32760)

            replay = cap.load_and_verify_iq8_capture(meta_path)
            self.assertEqual(replay["bursts_verified"], 1)
            self.assertEqual(replay["total_samples"], 16380)
            self.assertTrue(replay["all_crc_ok"])
            self.assertEqual(replay["overall_crc32"], res["overall_crc32"])

            # Verify .npz archive structure (and test numpy.load if numpy is installed)
            with zipfile.ZipFile(npz_path, "r") as zf:
                names = set(zf.namelist())
                self.assertTrue({"iq_raw.npy", "iq.npy", "freq_mhz.npy", "rate_msps.npy"}.issubset(names))
                self.assertTrue(zf.read("iq.npy").startswith(b"\x93NUMPY\x01\x00"))
            try:
                import numpy as np  # type: ignore[import-not-found]
            except ImportError:
                np = None
            if np is not None:
                with np.load(npz_path) as data:
                    self.assertEqual(data["iq_raw"].shape, (16380, 2))
                    self.assertEqual(data["iq_raw"].dtype, np.int8)
                    self.assertEqual(data["iq"].shape, (16380,))
                    self.assertEqual(data["iq"].dtype, np.complex64)
                    self.assertEqual(int(data["freq_mhz"][0]), 2140)
                    # Check Q-sign restoration: iq.imag == -iq_raw[:, 1]
                    self.assertTrue(np.allclose(data["iq"].real, data["iq_raw"][:, 0].astype(np.float32)))
                    self.assertTrue(np.allclose(data["iq"].imag, -data["iq_raw"][:, 1].astype(np.float32)))

            # Tampering with .iq8 must be caught by offline replay CRC32 check.
            corrupted = bytearray(iq8_path.read_bytes())
            corrupted[100] ^= 0x01
            iq8_path.write_bytes(bytes(corrupted))
            with self.assertRaises(cap.IqCaptureError):
                cap.load_and_verify_iq8_capture(meta_path)

    def test_multi_burst_capture_seq_offsets_and_gap_us(self) -> None:
        mock_ser = cap.MockS3IqSerial(inter_burst_gap_us=2500)
        res = cap.run_capture_session(
            ser=mock_ser,
            freq_mhz=2437,
            samples=1024,
            rate_msps=40,
            gain=40,
            bursts=3,
            capture_baud=115200,
        )
        self.assertEqual(res["bursts_captured"], 3)
        self.assertEqual(res["total_samples"], 3072)
        self.assertEqual(res["total_bytes"], 6144)
        self.assertEqual([b["seq"] for b in res["bursts"]], [0, 1, 2])
        self.assertEqual([b["byte_offset"] for b in res["bursts"]], [0, 2048, 4096])
        self.assertEqual(res["bursts"][0]["gap_us"], 0)
        self.assertEqual(res["bursts"][1]["gap_us"], 2500)
        self.assertEqual(res["bursts"][2]["gap_us"], 2500)
        self.assertEqual(res["bursts"][0]["gain_mode"], "manual")
        self.assertEqual(res["bursts"][0]["gain_code"], 40)

    def test_guaranteed_finally_revert_to_115200_on_all_errors(self) -> None:
        # 1. CRC corruption mid-capture
        ser_crc = cap.MockS3IqSerial(corrupt_crc=True)
        with self.assertRaises(cap.IqCaptureError):
            cap.run_capture_session(ser=ser_crc, freq_mhz=2140, samples=512, capture_baud=1000000)
        self.assertEqual(ser_crc.baudrate, 115200)
        self.assertEqual(ser_crc.device_baud, 115200)
        self.assertEqual(ser_crc.baud_history, [115200, 1000000, 115200])

        # 2. Truncated binary stream
        ser_trunc = cap.MockS3IqSerial(truncate_bytes=16)
        with self.assertRaises(TimeoutError):
            cap.run_capture_session(ser=ser_trunc, freq_mhz=2140, samples=512, capture_baud=1000000)
        self.assertEqual(ser_trunc.baudrate, 115200)
        self.assertEqual(ser_trunc.device_baud, 115200)

        # 3. Unexpected serial exception mid-capture
        ser_exc = cap.MockS3IqSerial(raise_mid_capture=True)
        with self.assertRaises(RuntimeError):
            cap.run_capture_session(ser=ser_exc, freq_mhz=2140, samples=512, capture_baud=1000000)
        self.assertEqual(ser_exc.baudrate, 115200)
        self.assertEqual(ser_exc.device_baud, 115200)

        # 4. Pre-payload S3 error (rf_uncertain)
        ser_unc = cap.MockS3IqSerial(fail_capture_step="rf_uncertain")
        with self.assertRaises(cap.IqCaptureError):
            cap.run_capture_session(ser=ser_unc, freq_mhz=2140, samples=512, capture_baud=1000000)
        self.assertEqual(ser_unc.baudrate, 115200)
        self.assertEqual(ser_unc.device_baud, 115200)

        # 5. Unavailable usb_jtag transport selector
        ser_tx = cap.MockS3IqSerial()
        with self.assertRaises(cap.IqCaptureError):
            cap.run_capture_session(ser=ser_tx, freq_mhz=2140, samples=512, capture_baud=1000000, tx="usb_jtag")
        self.assertEqual(ser_tx.baudrate, 115200)
        self.assertEqual(ser_tx.device_baud, 115200)

        # 6. Silent device during finally revert still restores host baudrate to 115200 cleanly
        ser_silent = cap.MockS3IqSerial(ignore_revert_reply=True)
        res = cap.run_capture_session(ser=ser_silent, freq_mhz=2140, samples=512, capture_baud=1000000)
        self.assertTrue(res["baud_reverted_to_115200"])
        self.assertEqual(ser_silent.baudrate, 115200)
        self.assertEqual(ser_silent.device_baud, 115200)

    def test_cli_dry_run_mock_and_replay(self) -> None:
        self.assertEqual(cap.main(["--dry-run", "--freq", "2140", "--samples", "16380", "--baud", "1000000"]), 0)
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "cli_cap"
            rc = cap.main(
                [
                    "--mock",
                    "--freq",
                    "2140",
                    "--samples",
                    "4096",
                    "--rate",
                    "16",
                    "--baud",
                    "1000000",
                    "--revert-s",
                    "20",
                    "--out-prefix",
                    str(prefix),
                    "--npz",
                ]
            )
            self.assertEqual(rc, 0)
            self.assertEqual(cap.main(["--replay", str(prefix.with_suffix(".json"))]), 0)

    def test_100_burst_mock_stress_zero_errors_exact_gap_and_eta_capture(self) -> None:
        gap_us = 2500
        samples = 512
        rate_msps = 16
        cap_us_each = samples // rate_msps  # 32 us
        mock_ser = cap.MockS3IqSerial(
            tone_mhz=1.5, inter_burst_gap_us=gap_us, heap_int_min=124756
        )
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "stress_100"
            res = cap.run_capture_session(
                ser=mock_ser,
                freq_mhz=2140,
                samples=samples,
                rate_msps=rate_msps,
                gain="auto",
                bursts=100,
                capture_baud=1000000,
                revert_s=45,
                out_prefix=prefix,
            )
            self.assertEqual(res["bursts_requested"], 100)
            self.assertEqual(res["bursts_captured"], 100)
            self.assertEqual(res["chunks_executed"], 1)
            self.assertEqual(res["total_samples"], 51200)
            self.assertEqual(res["total_bytes"], 102400)
            self.assertTrue(res["all_crc_ok"])
            self.assertTrue(res["all_guard_ok"])
            self.assertTrue(res["seq_contiguous"])
            self.assertEqual(res["seq_gaps"], [])
            self.assertEqual(res["failures"], [])
            self.assertFalse(res["aborted"])
            self.assertEqual(res["capture_mode"], "multi_burst_discontinuous")
            self.assertEqual(res["observation_mode"], "multi_burst_discontinuous")

            # Verify exact gap_us and eta_capture = (100 * 32) / (100 * 32 + 99 * 2500)
            expected_cap_total = 100 * cap_us_each
            expected_gap_total = 99 * gap_us
            expected_wall = expected_cap_total + expected_gap_total
            expected_eta = expected_cap_total / expected_wall
            self.assertEqual(res["bursts"][0]["gap_us"], 0)
            self.assertTrue(all(b["gap_us"] == gap_us for b in res["bursts"][1:]))
            self.assertEqual([b["seq"] for b in res["bursts"]], list(range(100)))
            self.assertEqual([b["burst_idx"] for b in res["bursts"]], list(range(100)))
            self.assertEqual(res["timing"]["capture_us_total"], expected_cap_total)
            self.assertEqual(res["timing"]["gap_us_total"], expected_gap_total)
            self.assertEqual(res["timing"]["total_wall_us"], expected_wall)
            self.assertAlmostEqual(res["eta_capture"], expected_eta, places=7)
            self.assertEqual(res["timing"]["gap_us_min"], float(gap_us))
            self.assertEqual(res["timing"]["gap_us_median"], float(gap_us))
            self.assertEqual(res["timing"]["gap_us_p95"], float(gap_us))
            self.assertEqual(res["timing"]["gap_us_max"], float(gap_us))

            # Verify device IDLE state, heap_int_min, and 115200 baud revert
            fds = res["final_device_state"]
            self.assertEqual(fds["rf_owner"], "IDLE")
            self.assertFalse(fds["rf_uncertain"])
            self.assertTrue(fds["ustatus_verified"])
            self.assertEqual(fds["heap_int_min"], 124756)
            self.assertEqual(fds["baud"], 115200)
            self.assertTrue(fds["baud_reverted_to_115200"])
            self.assertEqual(mock_ser.baud_history, [115200, 1000000, 115200])
            self.assertEqual(mock_ser.rf_owner, "IDLE")

            # Verify saved JSON manifest + offline replay check
            meta_path = prefix.with_suffix(".json")
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["capture_mode"], "multi_burst_discontinuous")
            self.assertEqual(meta["final_device_state"]["rf_owner"], "IDLE")
            self.assertEqual(meta["failures"], [])
            rep = cap.load_and_verify_iq8_capture(meta_path)
            self.assertEqual(rep["bursts_verified"], 100)
            self.assertTrue(rep["seq_contiguous"])
            self.assertAlmostEqual(rep["eta_capture"], expected_eta, places=7)

    def test_chunked_over_100_bursts_reconciles_inter_chunk_gaps(self) -> None:
        mock_ser = cap.MockS3IqSerial(inter_burst_gap_us=3000)
        res = cap.run_capture_session(
            ser=mock_ser,
            freq_mhz=2140,
            samples=256,
            rate_msps=16,
            bursts=125,
            chunk_bursts=50,
            capture_baud=1000000,
        )
        self.assertEqual(res["bursts_captured"], 125)
        self.assertEqual(res["chunks_executed"], 3)
        self.assertTrue(res["all_crc_ok"])
        self.assertTrue(res["seq_contiguous"])
        self.assertEqual(res["bursts"][0]["gap_us"], 0)
        # Inter-chunk boundary bursts (50, 100) recover exact 3000 us gap from monotonic ts_us.
        self.assertEqual(res["bursts"][50]["gap_us"], 3000)
        self.assertEqual(res["bursts"][100]["gap_us"], 3000)
        self.assertEqual(mock_ser.baudrate, 115200)
        self.assertEqual(mock_ser.rf_owner, "IDLE")

    def test_mid_burst_cancel_timeout_and_disconnect_recovery(self) -> None:
        # 1. Timeout / stalled burst: client sends STOP, releases rf_owner=IDLE, reverts UBAUD 115200.
        ser_stall = cap.MockS3IqSerial(stall_after_burst=2, inter_burst_gap_us=2000)
        with self.assertRaises(TimeoutError):
            cap.run_capture_session(
                ser=ser_stall, freq_mhz=2140, samples=512, bursts=5, capture_baud=1000000
            )
        self.assertIn("STOP", ser_stall.commands_received)
        self.assertIn("USTATUS", ser_stall.commands_received)
        self.assertIn("UBAUD 115200", ser_stall.commands_received)
        self.assertEqual(ser_stall.rf_owner, "IDLE")
        self.assertFalse(ser_stall.rf_uncertain)
        self.assertEqual(ser_stall.baudrate, 115200)
        self.assertEqual(ser_stall.device_baud, 115200)

        # 2. Stalled burst with best_effort=True preserves verified bursts, failures[], and IDLE state.
        ser_partial = cap.MockS3IqSerial(stall_after_burst=2, inter_burst_gap_us=2000)
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "partial_abort"
            res = cap.run_capture_session(
                ser=ser_partial,
                freq_mhz=2140,
                samples=512,
                bursts=5,
                capture_baud=1000000,
                out_prefix=prefix,
                best_effort=True,
            )
            self.assertEqual(res["bursts_captured"], 2)
            self.assertTrue(res["aborted"])
            self.assertGreaterEqual(len(res["failures"]), 1)
            self.assertEqual(res["final_device_state"]["rf_owner"], "IDLE")
            self.assertTrue(res["final_device_state"]["stop_sent"])
            self.assertTrue(res["final_device_state"]["ustatus_verified"])
            self.assertTrue(res["final_device_state"]["baud_reverted_to_115200"])
            self.assertEqual(ser_partial.baudrate, 115200)
            self.assertEqual(ser_partial.device_baud, 115200)
            saved = json.loads(prefix.with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual(len(saved["failures"]), len(res["failures"]))
            self.assertEqual(saved["final_device_state"]["rf_owner"], "IDLE")

        # 3. Mid-payload operator cancel (embedded USDR_CAP_ABORT after 256 bytes of burst 1).
        ser_mid = cap.MockS3IqSerial(abort_after_burst=1, abort_mid_payload_bytes=256)
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "mid_payload_abort"
            with self.assertRaises(cap.IqCaptureError) as ctx:
                cap.run_capture_session(
                    ser=ser_mid,
                    freq_mhz=2140,
                    samples=512,
                    bursts=4,
                    capture_baud=1000000,
                    out_prefix=prefix,
                    save_on_error=True,
                )
            self.assertGreaterEqual(len(ctx.exception.failures), 1)
            self.assertEqual(ctx.exception.failures[0]["error_type"], "device_abort_mid_payload")
            self.assertEqual(ctx.exception.final_device_state["rf_owner"], "IDLE")
            self.assertEqual(ser_mid.rf_owner, "IDLE")
            self.assertEqual(ser_mid.baudrate, 115200)
            self.assertEqual(ser_mid.device_baud, 115200)
            self.assertTrue(prefix.with_suffix(".json").is_file())
            saved_err = json.loads(prefix.with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual(saved_err["bursts_captured"], 1)
            self.assertGreaterEqual(len(saved_err["failures"]), 1)
            self.assertEqual(saved_err["final_device_state"]["rf_owner"], "IDLE")

        # 4. Host disconnect mid-batch restores host baudrate to 115200 without masking OSError.
        ser_disc = cap.MockS3IqSerial(disconnect_on_burst=2)
        with self.assertRaises(OSError):
            cap.run_capture_session(
                ser=ser_disc, freq_mhz=2140, samples=512, bursts=5, capture_baud=1000000
            )
        self.assertEqual(ser_disc.baudrate, 115200)

        # 5. Sequence gap detection triggers failure + STOP + USTATUS + 115200 revert.
        ser_seq = cap.MockS3IqSerial(inject_seq_gap_at_burst=2)
        with self.assertRaises(cap.IqCaptureError) as ctx_seq:
            cap.run_capture_session(
                ser=ser_seq, freq_mhz=2140, samples=512, bursts=4, capture_baud=1000000
            )
        self.assertEqual(ctx_seq.exception.failures[0]["error_type"], "seq_discontinuity")
        self.assertEqual(ser_seq.rf_owner, "IDLE")
        self.assertEqual(ser_seq.baudrate, 115200)
        self.assertEqual(ser_seq.device_baud, 115200)

        # 6. Legacy firmware compatibility (no USDR_CAP_SUMMARY emitted).
        ser_leg = cap.MockS3IqSerial(emit_summary=False)
        res_leg = cap.run_capture_session(ser=ser_leg, freq_mhz=2140, samples=512, bursts=2)
        self.assertEqual(res_leg["bursts_captured"], 2)
        self.assertTrue(res_leg["all_crc_ok"])
        self.assertEqual(res_leg["final_device_state"]["rf_owner"], "IDLE")

    def test_dynamic_timeout_scaling_100_bursts_115200_and_1mbaud(self) -> None:
        # 100 bursts x 16,380 samples = 3,276,000 B -> 32.76 s wire @ 1 Mbaud, 284.375 s @ 115200.
        t_1m = cap.estimate_capture_timeout_s(100, 16380, 1_000_000)
        t_115 = cap.estimate_capture_timeout_s(100, 16380, 115_200)
        t_1b_1m = cap.estimate_capture_timeout_s(1, 16380, 1_000_000)
        t_1b_115 = cap.estimate_capture_timeout_s(1, 16380, 115_200)

        exp_1m = max(30.0, 32.76 * 1.8 + 15.0 + 100 * 0.15)
        exp_115 = max(30.0, 284.375 * 1.8 + 15.0 + 100 * 0.15)
        self.assertAlmostEqual(t_1m, exp_1m, places=6)
        self.assertAlmostEqual(t_115, exp_115, places=6)
        self.assertGreater(t_1m, 32.8)
        self.assertGreater(t_115, 284.4)
        self.assertEqual(t_1b_1m, 30.0)
        self.assertEqual(t_1b_115, 30.0)

        # Dynamic default propagates through run_capture_session when deadline_s is omitted.
        ser_115 = cap.MockS3IqSerial()
        res_115 = cap.run_capture_session(
            ser=ser_115,
            freq_mhz=2140,
            samples=4096,
            bursts=100,
            capture_baud=115200,
        )
        exp_4k_115 = cap.estimate_capture_timeout_s(100, 4096, 115200)
        self.assertGreater(exp_4k_115, 100.0)
        self.assertAlmostEqual(res_115["deadline_s"], round(exp_4k_115, 3), places=3)

        # Explicit timeout override takes precedence over dynamic default.
        ser_ovr = cap.MockS3IqSerial()
        res_ovr = cap.run_capture_session(
            ser=ser_ovr,
            freq_mhz=2140,
            samples=512,
            bursts=10,
            capture_baud=1000000,
            deadline_s=120.0,
        )
        self.assertEqual(res_ovr["deadline_s"], 120.0)

        # CLI accepts --timeout alias and computes dynamic default when omitted.
        args_auto = cap.parse_args(["--dry-run", "--bursts", "100", "--samples", "16380", "--baud", "1000000"])
        self.assertIsNone(args_auto.deadline_s)
        args_ovr = cap.parse_args(
            ["--dry-run", "--bursts", "100", "--samples", "16380", "--baud", "1000000", "--timeout", "120"]
        )
        self.assertEqual(args_ovr.deadline_s, 120.0)
        self.assertEqual(
            cap.main(["--dry-run", "--bursts", "100", "--samples", "16380", "--baud", "115200"]),
            0,
        )


class TestS3FirmwareStaticContracts(unittest.TestCase):
    """Static source checks verifying zero-large-malloc, non-RF USTRESS, and UBAUD safety."""

    def test_ustress_format_matches_verify_uart_stress(self) -> None:
        # Simulate exact C formula from app_main.c run_uart_stress() and verify with analysis/verify_uart_stress.py
        rate = 5000
        plen = 1024
        dur_ms = 2000
        lines = [f"FGSTRESS_START,{rate},{plen},{dur_ms}"]
        for seq in range(1, 11):
            payload = "".join(chr(ord("a") + ((i + seq) % 26)) for i in range(plen))
            csum = sum(payload.encode("ascii")) % 65521
            lines.append(f"FGSTRESS,{seq},{plen},{csum},{payload}")
        lines.append("FGSTRESS_END,10,2000000")
        lines.append("USTRESS ok=1 rate=5000 len=1024 ms=2000 sent=10 elapsed_us=2000000 rf_owner=IDLE")

        parsed = vstress.parse_stress_lines(lines)
        self.assertEqual(parsed["frames_parsed"], 10)
        self.assertEqual(parsed["missing_frames"], 0)
        self.assertEqual(parsed["errors"], [])
        self.assertEqual(parsed["start"], {"offered_bytes_per_s": 5000, "payload_len": 1024, "duration_ms": 2000})
        self.assertEqual(parsed["end"], {"sent": 10, "elapsed_us": 2000000})

    def test_zero_large_malloc_in_usdr_cap_and_fgsdr_snapshot(self) -> None:
        app_c = (ROOT / "firmware" / "esp32_firmware" / "unified" / "main" / "app_main.c").read_text(encoding="utf-8")
        fc_c = (
            ROOT / "firmware" / "esp32_firmware" / "unified" / "components" / "flipper_compat" / "flipper_compat.c"
        ).read_text(encoding="utf-8")

        # Extract usdr_cap_burst_cb + cmd_usdr_cap slice and assert zero malloc/calloc
        m_cap = re.search(r"static void usdr_cap_burst_cb\(.*?static void cmd_usdr\(", app_c, re.S)
        self.assertIsNotNone(m_cap)
        cap_src = m_cap.group(0)
        self.assertNotIn("malloc(", cap_src)
        self.assertNotIn("calloc(", cap_src)
        self.assertIn("fg_dsp_pack_iq8_chunk(", cap_src)
        self.assertIn("fg_dsp_iq_stats(", cap_src)
        self.assertIn("USDR_CAP_HDR ", cap_src)
        self.assertIn("iq_fmt=iq8_qneg", cap_src)
        self.assertIn("USDR_CAP_END ", cap_src)
        self.assertIn("fg_wdt_feed()", cap_src)

        # Extract run_uart_stress + cmd_ustress and assert strictly non-RF & zero malloc
        m_st = re.search(r"static bool run_uart_stress\(.*?static bool fc_stress_run_bridge\(", app_c, re.S)
        self.assertIsNotNone(m_st)
        st_src = m_st.group(0)
        self.assertNotIn("malloc(", st_src)
        self.assertNotIn("calloc(", st_src)
        self.assertNotIn("radio_hal_acquire(", st_src)
        self.assertNotIn("sdr_rx_", st_src)
        self.assertNotIn("wifi_rx_", st_src)
        self.assertIn("FGSTRESS_START,", st_src)
        self.assertIn("FGSTRESS,", st_src)
        self.assertIn("FGSTRESS_END,", st_src)
        self.assertIn("fg_wdt_feed()", st_src)

        # Extract fc_snap_burst_cb + fc_handle_fgsdr_snapshot and assert zero malloc
        m_snap = re.search(r"static void fc_snap_burst_cb\(.*?/\* ---------- Passive Wi-Fi", fc_c, re.S)
        self.assertIsNotNone(m_snap)
        snap_src = m_snap.group(0)
        self.assertNotIn("malloc(", snap_src)
        self.assertNotIn("calloc(", snap_src)
        self.assertIn("fg_dsp_pack_iq8_chunk(", snap_src)
        self.assertIn("FGSDR SNAPSHOT SAMPLES:", snap_src)
        self.assertIn("fgstress", fc_c)

    def test_ubaud_defaults_revert_and_iq_transport_hook(self) -> None:
        app_c = (ROOT / "firmware" / "esp32_firmware" / "unified" / "main" / "app_main.c").read_text(encoding="utf-8")
        iq_h = (ROOT / "firmware" / "esp32_firmware" / "unified" / "main" / "iq_transport.h").read_text(encoding="utf-8")
        sdk_def = (ROOT / "firmware" / "esp32_firmware" / "unified" / "sdkconfig.defaults").read_text(encoding="utf-8")

        self.assertIn("#define CONSOLE_BAUD           115200U", app_c)
        self.assertIn("#define CONSOLE_BAUD_FAST      1000000U", app_c)
        self.assertIn("console_baud_check_revert()", app_c)
        self.assertIn("UBAUD_REVERT", app_c)
        self.assertIn("iq_tx_fn_t", iq_h)
        self.assertIn("IQ_TRANSPORT_UART0", iq_h)
        self.assertIn("IQ_TRANSPORT_USB_SERIAL_JTAG", iq_h)
        self.assertIn("CONFIG_ESP_CONSOLE_SECONDARY_NONE=y", sdk_def)

    def test_wp1_usdr_cap_lease_release_abort_and_100_burst_contracts(self) -> None:
        app_c = (ROOT / "firmware" / "esp32_firmware" / "unified" / "main" / "app_main.c").read_text(encoding="utf-8")
        iq_h = (ROOT / "firmware" / "esp32_firmware" / "unified" / "main" / "iq_transport.h").read_text(encoding="utf-8")
        iq_c = (ROOT / "firmware" / "esp32_firmware" / "unified" / "main" / "iq_transport.c").read_text(encoding="utf-8")

        # 1..100 bursts bounded, 256-sample (512 B) stack streaming, USTAT alias
        self.assertIn("#define USDR_CAP_CHUNK_SAMPLES 256U", app_c)
        self.assertIn("#define USDR_CAP_MAX_BURSTS    100U", app_c)
        self.assertIn('strcmp(line, "USTAT") == 0', app_c)

        # Extract usdr_cap_burst_cb + cmd_usdr_cap slice
        m_cap = re.search(r"static void usdr_cap_burst_cb\(.*?static void cmd_usdr\(", app_c, re.S)
        self.assertIsNotNone(m_cap)
        cap_src = m_cap.group(0)

        # Zero malloc/calloc and never marks rf_uncertain on operator cancel
        self.assertNotIn("malloc(", cap_src)
        self.assertNotIn("calloc(", cap_src)
        self.assertNotIn("fg_fault_mark_rf_uncertain(", cap_src)

        # Abort polling both inside burst streaming AND between bursts + clean lease release
        self.assertGreaterEqual(cap_src.count("uart_poll_stop("), 3)
        self.assertIn("iq_transport_write_abortable(", cap_src)
        self.assertIn("sdr_rx_session_close(", cap_src)
        self.assertIn("radio_hal_release(RADIO_OWNER_SDR_RX", cap_src)
        self.assertIn("fg_fault_set_idle();", cap_src)

        # Required per-burst metadata and summary/abort lines
        for field in (
            "burst_idx=",
            "burst_total=",
            "seq=",
            "ts_us=",
            "capture_us=",
            "gap_us=",
            "samples=",
            "bytes=",
            "crc32=",
            "pll_in_window=",
            "clipped=",
            "heap_int_min=",
        ):
            self.assertIn(field, cap_src)
        self.assertIn("USDR_CAP_ABORT ", cap_src)
        self.assertIn("USDR_CAP_DONE ok=0 aborted=1", cap_src)
        self.assertIn("USDR_CAP_SUMMARY ", cap_src)
        self.assertIn("rf_owner=%s", cap_src)

        # iq_transport abortable streaming & zero-write infinite-loop guard
        self.assertIn("iq_transport_write_abortable(", iq_h)
        self.assertIn("iq_transport_write_abortable(", iq_c)
        self.assertIn("if (written <= 0)", iq_c)
        self.assertIn("abort_cb(abort_ctx)", iq_c)

    def test_usb_jtag_dual_console_and_iq_transport_static_contracts(self) -> None:
        unified = ROOT / "firmware" / "esp32_firmware" / "unified"
        app_c = (unified / "main" / "app_main.c").read_text(encoding="utf-8")
        iq_h = (unified / "main" / "iq_transport.h").read_text(encoding="utf-8")
        iq_c = (unified / "main" / "iq_transport.c").read_text(encoding="utf-8")
        sdk_def = (unified / "sdkconfig.defaults").read_text(encoding="utf-8")
        kcfg = (unified / "main" / "Kconfig.projbuild").read_text(encoding="utf-8")
        cmake = (unified / "main" / "CMakeLists.txt").read_text(encoding="utf-8")

        # 1. UART0 stays primary & boot-clean; ESP_LOG secondary USB-JTAG console stays OFF.
        self.assertIn("CONFIG_ESP_CONSOLE_SECONDARY_NONE=y", sdk_def)
        self.assertNotIn("CONFIG_ESP_CONSOLE_SECONDARY_USB_SERIAL_JTAG=y", sdk_def)
        self.assertIn("CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE=y", sdk_def)
        self.assertIn("config FG_IQ_USB_SERIAL_JTAG_ENABLE", kcfg)
        self.assertIn("esp_driver_usb_serial_jtag", cmake)

        # 2. Compact static/ring buffers (512 RX / 2048 TX) and zero malloc in iq_transport.c.
        self.assertIn("#define USB_JTAG_RX_BUF_BYTES  512U", app_c)
        self.assertIn("#define USB_JTAG_TX_BUF_BYTES  2048U", app_c)
        self.assertIn("iq_transport_init_usb_jtag(", iq_h)
        self.assertIn("iq_transport_init_usb_jtag(", app_c)
        self.assertNotIn("malloc(", iq_c)
        self.assertNotIn("calloc(", iq_c)

        # 3. Dual console routing, independent buffers, and unplugged/disconnect safety.
        self.assertIn("static iq_transport_id_t g_active_console_id", app_c)
        self.assertIn("s_uart_poll", app_c)
        self.assertIn("s_usb_poll", app_c)
        self.assertIn("uart_line", app_c)
        self.assertIn("usb_line", app_c)
        self.assertIn("usb_serial_jtag_is_connected()", app_c)
        self.assertIn("usb_serial_jtag_read_bytes(&ch, 1, 0)", app_c)
        self.assertIn("note=usb_jtag_noop", app_c)
        self.assertIn("console=%s", app_c)
        self.assertIn("iq_transport_id_t transport = g_active_console_id;", app_c)

        # 4. iq_transport.c bounded slices (<=512 B), 80 ms slice polling up to 400 ms total,
        #    disconnect & abort checks on every slice, TWDT feed, and 80 ms-sliced flush.
        self.assertIn("#define USB_JTAG_WRITE_SLICE_BYTES      512U", iq_c)
        self.assertIn("#define USB_JTAG_WRITE_SLICE_TIMEOUT_MS 80U", iq_c)
        self.assertIn("#define USB_JTAG_WRITE_TIMEOUT_MS       400U", iq_c)
        self.assertIn("#define USB_JTAG_FLUSH_SLICE_MS         80U", iq_c)
        self.assertIn("#define USB_JTAG_FLUSH_MAX_MS           400U", iq_c)
        self.assertIn("usb_serial_jtag_is_connected()", iq_c)
        self.assertIn("usb_serial_jtag_is_driver_installed()", iq_c)
        self.assertIn("usb_serial_jtag_wait_tx_done(pdMS_TO_TICKS(slice_ms))", iq_c)
        self.assertIn("usb_jtag_iq_write_ex(data, len, abort_cb, abort_ctx, aborted_out)", iq_c)
        self.assertIn("if (!iq_transport_is_available(id))", iq_c)
        self.assertIn("fg_wdt_feed()", iq_c)

        # Verify bounded slice loop checks disconnect, abort_cb, and TWDT inside the retry loop.
        m_usj_wr = re.search(
            r"static esp_err_t usb_jtag_iq_write_ex\(.*?static esp_err_t usb_jtag_iq_write\(", iq_c, re.S
        )
        self.assertIsNotNone(m_usj_wr)
        usj_wr_src = m_usj_wr.group(0)
        self.assertIn("while (waited_ms < USB_JTAG_WRITE_TIMEOUT_MS)", usj_wr_src)
        self.assertIn("if (slice_ms > USB_JTAG_WRITE_SLICE_TIMEOUT_MS)", usj_wr_src)
        self.assertIn("fg_wdt_feed();", usj_wr_src)
        self.assertIn("if (!usb_serial_jtag_is_connected())", usj_wr_src)
        self.assertIn("if (abort_cb != NULL && abort_cb(abort_ctx))", usj_wr_src)
        self.assertIn("usb_serial_jtag_write_bytes(p, chunk, pdMS_TO_TICKS(slice_ms))", usj_wr_src)

    def test_csi_callbacks_iram_integer_only_and_atomic_teardown_contracts(self) -> None:
        unified = ROOT / "firmware" / "esp32_firmware" / "unified"
        app_c = (unified / "main" / "app_main.c").read_text(encoding="utf-8")
        wifi_c = (unified / "components" / "wifi_rx" / "wifi_rx.c").read_text(encoding="utf-8")
        fc_c = (unified / "components" / "flipper_compat" / "flipper_compat.c").read_text(encoding="utf-8")
        diag_h = (unified / "components" / "safety" / "include" / "fg_fault_diag.h").read_text(encoding="utf-8")
        diag_c = (unified / "components" / "safety" / "fg_fault_diag.c").read_text(encoding="utf-8")
        sdk_def = (unified / "sdkconfig.defaults").read_text(encoding="utf-8")

        # 1. INT_WDT stays strictly enabled (never disabled).
        self.assertIn("CONFIG_ESP_INT_WDT=y", sdk_def)
        self.assertIn("CONFIG_ESP_INT_WDT_TIMEOUT_MS=500", sdk_def)

        # 2. All CSI callbacks + helpers are IRAM_ATTR, integer-only, zero FPU/float/double/sqrt/lround/log/malloc.
        forbidden_cb_tokens = (
            "float",
            "double",
            "sqrtf",
            "sqrt(",
            "lround",
            "ESP_LOG",
            "malloc(",
            "calloc(",
            "portENTER_CRITICAL(",
        )

        m_ucsi = re.search(
            r"static uint32_t IRAM_ATTR ucsi_isqrt_u32\(.*?static esp_err_t run_ucsi_window\(", app_c, re.S
        )
        self.assertIsNotNone(m_ucsi, "ucsi_isqrt_u32 + IRAM_ATTR ucsi_diag_cb block not found")
        ucsi_cb_src = m_ucsi.group(0)
        self.assertIn("static void IRAM_ATTR ucsi_diag_cb(", ucsi_cb_src)
        self.assertIn("portENTER_CRITICAL_ISR(&s_ucsi_mux)", ucsi_cb_src)
        self.assertIn("portEXIT_CRITICAL_ISR(&s_ucsi_mux)", ucsi_cb_src)
        for bad in forbidden_cb_tokens:
            self.assertNotIn(bad, ucsi_cb_src, f"forbidden token {bad!r} inside ucsi_diag_cb")

        # Static CSI state (never stack-allocated ctx passed to wifi_rx_csi_start).
        self.assertIn("static portMUX_TYPE s_ucsi_mux = portMUX_INITIALIZER_UNLOCKED;", app_c)
        self.assertIn("static ucsi_diag_state_t s_ucsi_state;", app_c)
        self.assertIn("wifi_rx_csi_start((uint8_t)channel, ucsi_diag_cb, &s_ucsi_state, &csi_lease)", app_c)

        m_fc_csi = re.search(
            r"static uint32_t IRAM_ATTR fc_csi_isqrt_u32\(.*?static void fc_handle_csi_start\(", fc_c, re.S
        )
        self.assertIsNotNone(m_fc_csi, "fc_csi_isqrt_u32 + IRAM_ATTR fc_csi_pkt_cb block not found")
        fc_csi_src = m_fc_csi.group(0)
        self.assertIn("static void IRAM_ATTR fc_csi_pkt_cb(", fc_csi_src)
        self.assertIn("portENTER_CRITICAL_ISR(&s_csi.mux)", fc_csi_src)
        self.assertIn("portEXIT_CRITICAL_ISR(&s_csi.mux)", fc_csi_src)
        for bad in forbidden_cb_tokens:
            self.assertNotIn(bad, fc_csi_src, f"forbidden token {bad!r} inside fc_csi_pkt_cb")

        # 3. wifi_rx.c session_csi_cb uses ISR spinlock + inflight drain + clears esp_wifi_set_csi_rx_cb AFTER stop.
        m_sess_csi = re.search(
            r"static void IRAM_ATTR session_csi_cb\(.*?static bool wifi_rx_csi_disarm_and_drain\(", wifi_c, re.S
        )
        self.assertIsNotNone(m_sess_csi)
        sess_csi_src = m_sess_csi.group(0)
        self.assertIn("portENTER_CRITICAL_ISR(&s_csi_mux)", sess_csi_src)
        self.assertIn("s_csi_cb_armed", sess_csi_src)
        self.assertIn("s_csi_cb_inflight", sess_csi_src)
        for bad in forbidden_cb_tokens:
            self.assertNotIn(bad, sess_csi_src, f"forbidden token {bad!r} inside session_csi_cb")

        m_csi_stop = re.search(
            r"esp_err_t wifi_rx_csi_stop\(.*?static void IRAM_ATTR session_rx_cb\(", wifi_c, re.S
        )
        self.assertIsNotNone(m_csi_stop)
        csi_stop_src = m_csi_stop.group(0)
        self.assertIn("wifi_rx_csi_disarm_and_drain()", csi_stop_src)
        # Never unregister g_wdev_csi_rx before esp_wifi_stop() halts RX dispatch.
        self.assertNotIn("esp_wifi_set_csi_rx_cb(NULL, NULL)", csi_stop_src)

        m_sess_stop = re.search(
            r"static esp_err_t wifi_rx_session_stop_svc\([^;]*\{.*?esp_err_t wifi_rx_session_stop\(",
            wifi_c,
            re.S,
        )
        self.assertIsNotNone(m_sess_stop)
        sess_stop_src = m_sess_stop.group(0)
        idx_stop = sess_stop_src.find("esp_wifi_stop()")
        idx_clr = sess_stop_src.find("esp_wifi_set_csi_rx_cb(NULL, NULL)")
        idx_deinit = sess_stop_src.find("esp_wifi_deinit()")
        self.assertGreater(idx_stop, 0)
        self.assertGreater(idx_clr, idx_stop, "esp_wifi_set_csi_rx_cb(NULL, NULL) must run AFTER esp_wifi_stop()")
        self.assertGreater(idx_deinit, idx_clr, "esp_wifi_set_csi_rx_cb(NULL, NULL) must run BEFORE esp_wifi_deinit()")

        # 4. CSI sub-stage RTC diagnostics (0 B DRAM .bss) distinguish open/start/dwell/stop/close.
        for enum_name, str_name in (
            ("FG_STAGE_CSI_OPEN", '"csi_open"'),
            ("FG_STAGE_CSI_START", '"csi_start"'),
            ("FG_STAGE_CSI_DWELL", '"csi_dwell"'),
            ("FG_STAGE_CSI_STOP", '"csi_stop"'),
            ("FG_STAGE_CSI_CLOSE", '"csi_close"'),
        ):
            self.assertIn(enum_name, diag_h)
            self.assertIn(str_name, diag_c)


class TestS3NativeUsbJtagHostTooling(unittest.TestCase):
    """Unit tests for ESP32-S3 Native USB-Serial/JTAG (303A:1001) host support."""

    def test_open_s3_serial_sets_dtr_and_rts_false_before_open(self) -> None:
        events: list[tuple[str, Any]] = []

        class _FakeSerial:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                # Must never pass port into constructor (avoids implicit open with DTR=True/RTS=True).
                if args or kwargs:
                    raise AssertionError(f"Serial() must be created closed without args: {args} {kwargs}")
                self.is_open = False
                self._attrs: dict[str, Any] = {}
                events.append(("init", None))

            def __setattr__(self, name: str, value: Any) -> None:
                if name in ("port", "baudrate", "timeout", "rtscts", "dsrdtr", "dtr", "rts"):
                    events.append((f"set:{name}", value))
                super().__setattr__(name, value)

            def open(self) -> None:
                events.append(("open", getattr(self, "port", None)))
                self.is_open = True

            def set_buffer_size(self, rx_size: int = 4096, tx_size: int | None = None) -> None:
                events.append(("set_buffer_size", (rx_size, tx_size)))

            def close(self) -> None:
                self.is_open = False

        class _FakeSerialModule:
            Serial = _FakeSerial

        class _FakePortInfo:
            def __init__(self, device: str, vid: int, pid: int, hwid: str) -> None:
                self.device = device
                self.vid = vid
                self.pid = pid
                self.hwid = hwid

        class _FakeListPorts:
            @staticmethod
            def comports() -> list[_FakePortInfo]:
                return [
                    _FakePortInfo("COM9", 0x1A86, 0x55D3, "USB VID:PID=1A86:55D3"),
                    _FakePortInfo("COM12", 0x303A, 0x1001, "USB VID:PID=303A:1001 SER=AA:BB"),
                ]

        # 1. Verify open_s3_serial sets rtscts/dsrdtr/dtr/rts=False BEFORE open().
        ser = cap.open_s3_serial("COM12", 115200, timeout_s=0.5, serial_module=_FakeSerialModule)
        self.assertTrue(ser.is_open)
        open_idx = next(i for i, ev in enumerate(events) if ev[0] == "open")
        before_open = dict(ev for ev in events[:open_idx] if ev[0].startswith("set:"))
        self.assertEqual(before_open["set:port"], "COM12")
        self.assertEqual(before_open["set:baudrate"], 115200)
        self.assertIs(before_open["set:rtscts"], False)
        self.assertIs(before_open["set:dsrdtr"], False)
        self.assertIs(before_open["set:dtr"], False)
        self.assertIs(before_open["set:rts"], False)
        self.assertIn(("set_buffer_size", (524288, 8192)), events[open_idx + 1 :])

        # 2. Verify VID:PID 303A:1001 auto-detection via list_ports (COM12 -> usb_jtag, COM9 -> None).
        self.assertEqual(
            cap.detect_port_transport_vid_pid("COM12", list_ports_module=_FakeListPorts),
            cap.TRANSPORT_USB_JTAG,
        )
        self.assertEqual(
            cap.detect_port_transport_vid_pid("com12", list_ports_module=_FakeListPorts),
            cap.TRANSPORT_USB_JTAG,
        )
        self.assertIsNone(cap.detect_port_transport_vid_pid("COM9", list_ports_module=_FakeListPorts))

        # 3. S3IqCaptureClient with port=COM12 auto-detects usb_jtag and uses safe open.
        events.clear()
        client = cap.S3IqCaptureClient(
            port="COM12",
            capture_baud=1_000_000,
            transport="auto",
            serial_module=_FakeSerialModule,
            list_ports_module=_FakeListPorts,
        )
        try:
            self.assertEqual(client.resolved_transport, cap.TRANSPORT_USB_JTAG)
            self.assertEqual(client.detect_transport(), cap.TRANSPORT_USB_JTAG)
            # switch_to_capture_baud & revert_baud are complete no-ops on usb_jtag.
            self.assertIsNone(client.switch_to_capture_baud())
            self.assertFalse(client.switched_baud)
            self.assertTrue(client.revert_baud())
        finally:
            client.close()

    def test_usb_jtag_auto_detect_skips_ubaud_and_scales_timeout(self) -> None:
        # 1. Timeout scaling for usb_jtag vs UART0 1 Mbaud / 115200 baud.
        t_usb_1 = cap.estimate_capture_timeout_s(1, 16380, 115200, transport="usb_jtag")
        t_usb_100 = cap.estimate_capture_timeout_s(100, 16380, 115200, transport="usb_jtag")
        t_uart_1m = cap.estimate_capture_timeout_s(100, 16380, 1_000_000, transport="uart0")
        t_uart_115 = cap.estimate_capture_timeout_s(100, 16380, 115200, transport="uart0")
        self.assertEqual(t_usb_1, 30.0)
        exp_usb_100 = max(30.0, ((100 * 16380 * 2) / cap.USB_JTAG_ESTIMATED_BYTES_PER_S) * 1.8 + 15.0 + 100 * 0.10)
        self.assertAlmostEqual(t_usb_100, exp_usb_100, places=6)
        self.assertLess(t_usb_100, t_uart_1m)
        self.assertLess(t_uart_1m, t_uart_115)

        # 2. Auto-detect via UINFO (console=usb_jtag) skips UBAUD even when capture_baud=1000000.
        mock_usb = cap.MockS3IqSerial(console="usb_jtag", tone_mhz=1.5)
        res = cap.run_capture_session(
            ser=mock_usb,
            freq_mhz=2140,
            samples=4096,
            rate_msps=16,
            bursts=4,
            capture_baud=1_000_000,
            transport="auto",
        )
        self.assertEqual(res["transport"], "usb_jtag")
        self.assertEqual(res["bursts_captured"], 4)
        self.assertTrue(res["all_crc_ok"])
        self.assertEqual(res["bursts"][0]["transport"], "usb_jtag")
        self.assertEqual(res["final_device_state"]["transport"], "usb_jtag")
        self.assertEqual(res["final_device_state"]["rf_owner"], "IDLE")
        # UBAUD must NEVER be sent on usb_jtag, and host/device baud stays untouched at 115200!
        self.assertFalse(any(cmd.startswith("UBAUD") for cmd in mock_usb.commands_received))
        self.assertEqual(mock_usb.baud_history, [115200])
        self.assertEqual(mock_usb.device_baud, 115200)
        self.assertAlmostEqual(
            res["deadline_s"],
            round(cap.estimate_capture_timeout_s(4, 4096, 1_000_000, transport="usb_jtag"), 3),
            places=3,
        )

        # 3. Direct UBAUD call on usb_jtag reports cleanly without mutating UART0 baud state.
        mock_usb2 = cap.MockS3IqSerial(console="usb_jtag")
        mock_usb2.write(b"UBAUD 1000000 30\n")
        ub_line = mock_usb2.read(4096).decode("ascii").strip()
        parsed_ub = cap.parse_ubaud_reply(ub_line)
        self.assertTrue(parsed_ub["ok"])
        self.assertEqual(parsed_ub["baud"], 115200)
        self.assertEqual(parsed_ub["console"], "usb_jtag")
        self.assertEqual(parsed_ub["note"], "usb_jtag_noop")
        self.assertEqual(mock_usb2.device_baud, 115200)

        # 4. Device reply parser resolves console/transport/iq_tx priority cleanly.
        self.assertEqual(
            cap.transport_from_device_reply(
                cap.parse_uinfo_reply("UINFO fw=unified-rc1-2 baud=115200 iq_tx=usb_jtag console=usb_jtag usb_jtag=1")
            ),
            "usb_jtag",
        )
        self.assertEqual(
            cap.transport_from_device_reply(
                cap.parse_ustatus_reply("USTATUS owner=IDLE guard_ok=1 console=usb_jtag iq_tx=usb_jtag usb_jtag=1")
            ),
            "usb_jtag",
        )

        # 5. CLI --transport usb_jtag works in --dry-run and --mock modes.
        self.assertEqual(cap.main(["--dry-run", "--transport", "usb_jtag", "--bursts", "100"]), 0)
        self.assertEqual(
            cap.main(["--mock", "--transport", "usb_jtag", "--samples", "512", "--bursts", "2", "--baud", "1000000"]),
            0,
        )

    def test_fill_drains_in_waiting_and_defers_python_stats_until_post_chunk(self) -> None:
        """Regression test for live Native USB 360 KB/s Windows usbser.sys RX stability."""
        read_sizes: list[int] = []

        class _ChunkedLiveSerial:
            def __init__(self) -> None:
                self._buf = bytearray(b"USDR_CAP_END ok=1\n" + b"X" * 100)
                self.baudrate = 115200

            @property
            def in_waiting(self) -> int:
                return len(self._buf)

            def read(self, n: int = 1) -> bytes:
                read_sizes.append(n)
                out = bytes(self._buf[:n])
                del self._buf[:n]
                return out

            def write(self, data: bytes) -> int:
                return len(data)

            def flush(self) -> None:
                pass

            def close(self) -> None:
                pass

        fake_live = _ChunkedLiveSerial()
        client = cap.S3IqCaptureClient(ser=fake_live, transport="usb_jtag")
        self.assertEqual(client.timeout_s, 0.05)
        n_read = client._fill()
        self.assertEqual(n_read, 118)
        # Must read exact in_waiting (118) instead of blocking for 4096 B!
        self.assertEqual(read_sizes, [118])

        # Verify validate_iq8_burst(compute_stats=False) still validates CRC32 & footer,
        # and S3IqCaptureClient.capture() populates exact stats post-chunk.
        payload = cap.generate_synthetic_iq8(256)
        hdr = {
            "seq": 0, "ts_us": 1000, "freq_mhz": 2437, "rate_msps": 16,
            "samples": 256, "bytes": 512, "gain_mode": "auto", "gain_code": -1,
            "iq_fmt": "iq8_qneg", "clipped": 0, "pll_in_window": True,
            "crc32": cap.crc32_hex(payload), "capture_us": 16, "gap_us": 0,
        }
        rec_fast = cap.validate_iq8_burst(hdr, payload, compute_stats=False)
        self.assertIsNone(rec_fast["stats"])
        self.assertTrue(rec_fast["crc_ok"])

        mock_usb = cap.MockS3IqSerial(console="usb_jtag")
        res = cap.run_capture_session(
            ser=mock_usb, transport="usb_jtag", freq_mhz=2437, samples=256, bursts=3
        )
        self.assertEqual(res["bursts_captured"], 3)
        for b in res["bursts"]:
            self.assertIsInstance(b["stats"], dict)
            self.assertIn("power_mean", b["stats"])

    def test_phase_mode_fixed_vs_jitter_and_modulo_uniformity_diagnostics(self) -> None:
        """Sprint 4: verify fixed aliasing vs jittered modulo 5/10/20 ms phase uniformity."""
        # 1. Fixed cadence (~90 ms) aliases onto 1 single bin for 5/10/20 ms periods.
        ser_fixed = cap.MockS3IqSerial(console="usb_jtag", inter_burst_gap_us=90_000)
        res_fixed = cap.run_capture_session(
            ser=ser_fixed,
            transport="usb_jtag",
            freq_mhz=2140,
            samples=512,
            bursts=40,
            phase_mode="fixed",
            compute_stats=False,
        )
        self.assertEqual(res_fixed["bursts_captured"], 40)
        self.assertTrue(res_fixed["all_crc_ok"])
        self.assertTrue(res_fixed["seq_contiguous"])
        self.assertEqual(res_fixed["phase_mode"], "fixed")
        self.assertIsNone(res_fixed["bursts"][0]["stats"])

        pd_fixed = res_fixed["phase_diagnostics"]
        self.assertEqual(pd_fixed["gap_us_distribution"]["sample_count"], 39)
        self.assertEqual(pd_fixed["gap_us_distribution"]["std_us"], 0.0)
        self.assertEqual(pd_fixed["overall_aliasing_risk"], "high")
        for period_key in ("5000", "10000", "20000"):
            h = pd_fixed["gap_mod_us"][period_key]
            self.assertEqual(h["occupied_bins"], 1)
            self.assertAlmostEqual(h["bin_occupancy"], 0.1, places=4)
            self.assertAlmostEqual(h["uniformity_score"], 0.0, places=4)
            self.assertEqual(h["aliasing_risk"], "high")

        # 2. Seeded jitter [0, 20] ms spreads phase evenly across 5/10/20 ms modulo bins.
        ser_jit1 = cap.MockS3IqSerial(console="usb_jtag", inter_burst_gap_us=90_000)
        res_jit1 = cap.run_capture_session(
            ser=ser_jit1,
            transport="usb_jtag",
            freq_mhz=2140,
            samples=512,
            bursts=40,
            phase_mode="jitter",
            jitter_min_ms=0.0,
            jitter_max_ms=20.0,
            jitter_seed=2026,
            compute_stats=False,
        )
        self.assertEqual(res_jit1["bursts_captured"], 40)
        self.assertEqual(res_jit1["chunks_executed"], 40)
        self.assertTrue(res_jit1["all_crc_ok"])
        self.assertTrue(res_jit1["seq_contiguous"])
        self.assertEqual(res_jit1["phase_mode"], "jitter")
        self.assertTrue(any(b["applied_jitter_ms"] > 0.0 for b in res_jit1["bursts"][1:]))

        pd_jit = res_jit1["phase_diagnostics"]
        self.assertEqual(pd_jit["gap_us_distribution"]["sample_count"], 39)
        self.assertGreater(pd_jit["gap_us_distribution"]["std_us"], 3000.0)
        self.assertEqual(pd_jit["overall_aliasing_risk"], "low")
        for period_key in ("5000", "10000", "20000"):
            h = pd_jit["gap_mod_us"][period_key]
            self.assertGreaterEqual(h["occupied_bins"], 7)
            self.assertGreaterEqual(h["bin_occupancy"], 0.7)
            self.assertGreater(h["uniformity_score"], 0.85)
            self.assertEqual(h["aliasing_risk"], "low")

        # 3. Deterministic seed produces identical jittered gap_us sequence.
        ser_jit2 = cap.MockS3IqSerial(console="usb_jtag", inter_burst_gap_us=90_000)
        res_jit2 = cap.run_capture_session(
            ser=ser_jit2,
            transport="usb_jtag",
            freq_mhz=2140,
            samples=512,
            bursts=40,
            phase_mode="jitter",
            jitter_min_ms=0.0,
            jitter_max_ms=20.0,
            jitter_seed=2026,
            compute_stats=False,
        )
        self.assertEqual(
            [b["gap_us"] for b in res_jit1["bursts"]],
            [b["gap_us"] for b in res_jit2["bursts"]],
        )

        # 4. Timeout estimator scales up for jitter dwell and CLI accepts --phase-mode jitter.
        t_fixed = cap.estimate_capture_timeout_s(100, 16380, 115200, transport="usb_jtag", phase_mode="fixed")
        t_jit = cap.estimate_capture_timeout_s(
            100, 16380, 115200, transport="usb_jtag", phase_mode="jitter", jitter_max_ms=20.0
        )
        self.assertGreater(t_jit, t_fixed)
        self.assertEqual(
            cap.main(
                [
                    "--dry-run",
                    "--transport",
                    "usb_jtag",
                    "--bursts",
                    "20",
                    "--phase-mode",
                    "jitter",
                    "--jitter-min-ms",
                    "1.0",
                    "--jitter-max-ms",
                    "19.0",
                    "--jitter-seed",
                    "7",
                ]
            ),
            0,
        )
        self.assertEqual(
            cap.main(
                [
                    "--mock",
                    "--transport",
                    "usb_jtag",
                    "--samples",
                    "512",
                    "--bursts",
                    "5",
                    "--phase-mode",
                    "jitter",
                    "--jitter-min-ms",
                    "2.0",
                    "--jitter-max-ms",
                    "18.0",
                    "--jitter-seed",
                    "9",
                ]
            ),
            0,
        )


class TestSo03UtcClockMappingAndRxDescDrops(unittest.TestCase):
    """SO-03 device-to-UTC clock fit, per-burst UTC annotation, and Sprint 6 rx_desc_drops."""

    def test_fit_device_utc_clock_linear_drift_rtt_bounds_and_mixed_boot_guard(self) -> None:
        base_utc = 1_798_700_000.0
        true_drift_ppm = 25.0
        slope_true = 1.0 + true_drift_ppm * 1e-6
        probes = [
            {
                "source": "UINFO",
                "device_time_s": 10.0,
                "host_t0_utc_s": base_utc + slope_true * 10.0 - 0.001,
                "host_t1_utc_s": base_utc + slope_true * 10.0 + 0.001,
                "boot_id": "bootaaaa",
            },
            {
                "source": "USTATUS",
                "device_time_s": 60.0,
                "host_t0_utc_s": base_utc + slope_true * 60.0 - 0.002,
                "host_t1_utc_s": base_utc + slope_true * 60.0 + 0.002,
                "boot_id": "bootaaaa",
            },
            {
                "source": "UINFO",
                "device_time_s": 110.0,
                "host_t0_utc_s": base_utc + slope_true * 110.0 - 0.0015,
                "host_t1_utc_s": base_utc + slope_true * 110.0 + 0.0015,
                "boot_id": "bootaaaa",
            },
        ]
        model = cap.fit_device_utc_clock(probes)
        self.assertEqual(model["fit_mode"], "linear_ols")
        self.assertTrue(model["slope_estimated"])
        self.assertEqual(model["probe_count"], 3)
        self.assertAlmostEqual(model["clock_drift_ppm"], true_drift_ppm, places=2)
        self.assertAlmostEqual(model["median_rtt_half_width_s"], 0.0015, places=6)
        self.assertAlmostEqual(model["max_rtt_half_width_s"], 0.002, places=6)
        self.assertLess(model["residual_rmse_s"], 1e-6)
        self.assertAlmostEqual(model["sigma_t_s"], 0.0015, places=6)
        self.assertEqual(model["boot_id"], "bootaaaa")

        # Map an interpolated device timestamp and check exact UTC & tight uncertainty bound.
        mapped = cap.map_device_time_to_utc(45.0, model)
        expected_utc = base_utc + slope_true * 45.0
        self.assertAlmostEqual(mapped["utc_epoch_s"], expected_utc, places=5)
        self.assertTrue(mapped["utc_iso"].endswith("Z"))
        self.assertEqual(mapped["extrapolation_s"], 0.0)
        self.assertAlmostEqual(mapped["utc_uncertainty_s"], 0.002, places=5)

        # Single-probe fallback uses offset_only (slope=1.0).
        single = cap.fit_device_utc_clock([probes[0]])
        self.assertEqual(single["fit_mode"], "offset_only")
        self.assertFalse(single["slope_estimated"])
        self.assertEqual(single["slope_a"], 1.0)

        # Mixed boot_id across probes must fail closed by default.
        bad_probes = [dict(probes[0]), {**probes[1], "boot_id": "bootbbbb"}]
        with self.assertRaises(ValueError):
            cap.fit_device_utc_clock(bad_probes)

    def test_uinfo_rx_desc_drops_and_per_burst_utc_manifest_backwards_compat(self) -> None:
        # 1. Parse real firmware UINFO line format including rx_desc_drops & uptime_ms.
        uinfo_line = (
            "UINFO fw=unified-rc1-2 profile=public_unified target=esp32s3 idf=v6.1.1 "
            "baud=115200 iq_tx=usb_jtag console=usb_jtag usb_jtag=1 boot_id=8bbaccaf "
            "uptime_ms=3605791 stage=idle rf_uncertain=0 teardown_faults=0 rx_desc_drops=10"
        )
        parsed = cap.parse_uinfo_reply(uinfo_line)
        self.assertEqual(parsed["rx_desc_drops"], 10)
        self.assertEqual(parsed["uptime_ms"], 3605791)
        self.assertEqual(parsed["boot_id"], "8bbaccaf")
        self.assertEqual(parsed["teardown_faults"], 0)

        # 2. Capture session persists rx_desc_drops in final_device_state and per-burst UTC in manifest.
        mock_ser = cap.MockS3IqSerial(console="usb_jtag", inter_burst_gap_us=10_000, rx_desc_drops=7)
        probes = [
            {"device_uptime_ms": 1000, "host_t0_utc_s": 1798700001.000, "host_t1_utc_s": 1798700001.002, "boot_id": "mock0001"},
            {"device_uptime_ms": 11000, "host_t0_utc_s": 1798700011.0002, "host_t1_utc_s": 1798700011.0022, "boot_id": "mock0001"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "utc_cap"
            res = cap.run_capture_session(
                ser=mock_ser,
                freq_mhz=2402,
                samples=1024,
                bursts=3,
                transport="usb_jtag",
                out_prefix=prefix,
                utc_clock_samples=probes,
            )
            self.assertEqual(res["final_device_state"]["rx_desc_drops"], 7)
            self.assertIsNotNone(res["utc_clock_model"])
            self.assertAlmostEqual(res["utc_clock_model"]["clock_drift_ppm"], 20.0, places=2)
            for b in res["bursts"]:
                self.assertIn("burst_start_utc_iso", b)
                self.assertIn("burst_start_utc_epoch_s", b)
                self.assertIn("utc_uncertainty_s", b)
                self.assertLess(b["utc_uncertainty_s"], 0.005)

            # Verify JSON manifest & offline replay preserve UTC fields + rx_desc_drops.
            meta_path = prefix.with_suffix(".json")
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertIsNotNone(meta["utc_clock_model"])
            self.assertEqual(meta["final_device_state"]["rx_desc_drops"], 7)
            rep = cap.load_and_verify_iq8_capture(meta_path)
            self.assertIsNotNone(rep["utc_clock_model"])
            self.assertEqual(rep["final_device_state"]["rx_desc_drops"], 7)
            self.assertEqual(rep["bursts"][0]["burst_start_utc_iso"], res["bursts"][0]["burst_start_utc_iso"])

            # 3. Backwards compatibility when calibrate_utc_clock=False (no clock probes supplied).
            prefix_legacy = Path(tmp) / "legacy_cap"
            mock_legacy = cap.MockS3IqSerial(console="usb_jtag", rx_desc_drops=0)
            res_leg = cap.run_capture_session(
                ser=mock_legacy,
                freq_mhz=2402,
                samples=512,
                bursts=2,
                transport="usb_jtag",
                out_prefix=prefix_legacy,
                calibrate_utc_clock=False,
            )
            self.assertIsNone(res_leg["utc_clock_model"])
            self.assertNotIn("burst_start_utc_iso", res_leg["bursts"][0])
            self.assertEqual(res_leg["final_device_state"]["rx_desc_drops"], 0)
            rep_leg = cap.load_and_verify_iq8_capture(prefix_legacy.with_suffix(".json"))
            self.assertIsNone(rep_leg["utc_clock_model"])
            self.assertNotIn("burst_start_utc_iso", rep_leg["bursts"][0])

    def test_revert_baud_and_recover_idle_uart0_and_usb_jtag(self) -> None:
        mock_uart = cap.MockS3IqSerial(console="uart0")
        st_uart = cap.revert_baud_and_recover_idle(ser=mock_uart, transport="uart0")
        self.assertTrue(st_uart["idle_recovered"])
        self.assertEqual(st_uart["rf_owner"], "IDLE")
        self.assertFalse(st_uart["tx_armed"])
        self.assertTrue(st_uart["baud_reverted_to_115200"])

        mock_usb = cap.MockS3IqSerial(console="usb_jtag")
        st_usb = cap.revert_baud_and_recover_idle(ser=mock_usb, transport="usb_jtag")
        self.assertTrue(st_usb["idle_recovered"])
        self.assertEqual(st_usb["rf_owner"], "IDLE")
        self.assertFalse(st_usb["tx_armed"])
        self.assertEqual(st_usb["transport"], "usb_jtag")

    def test_fit_windowed_device_utc_clock_isolates_ntp_slew(self) -> None:
        # Simulate 60 min with -5 ppm XTAL drift and a +180 ms NTP slew in minutes 20..30.
        base_utc = 1_798_800_000.0
        true_slope = 1.0 - 5.0e-6
        probes = []
        for k in range(120):
            t_dev = float(k * 30)
            slew_s = 0.0
            if t_dev >= 1200.0:
                if t_dev <= 1800.0:
                    slew_s = 0.180 * ((t_dev - 1200.0) / 600.0)
                else:
                    slew_s = 0.180
            t_utc = base_utc + true_slope * t_dev + slew_s
            probes.append({
                "source": "UINFO",
                "device_time_s": t_dev,
                "host_t0_utc_s": t_utc - 0.001,
                "host_t1_utc_s": t_utc + 0.001,
                "boot_id": "slewboot",
            })
        model = cap.fit_windowed_device_utc_clock(probes, window_s=600.0, step_s=300.0)
        wf = model["windowed_fit"]
        self.assertTrue(wf["slew_detected"])
        self.assertGreater(wf["slew_window_count"], 0)
        self.assertGreater(model["residual_rmse_s"], 0.030)
        self.assertLess(wf["local_residual_rmse_median_s"], 0.003)
        self.assertAlmostEqual(wf["steady_drift_ppm_median"], -5.0, delta=1.5)
        self.assertGreater(wf["max_window_offset_shift_s"], 0.14)

        # Verify windowed local mapping tracks the post-slew UTC accurately (<3 ms error).
        m_post = cap.map_device_time_to_utc(2700.0, model)
        self.assertEqual(m_post["mapping_mode"], "windowed_local")
        expected_post = base_utc + true_slope * 2700.0 + 0.180
        self.assertLess(abs(m_post["utc_epoch_s"] - expected_post), 0.003)


if __name__ == "__main__":
    unittest.main()
