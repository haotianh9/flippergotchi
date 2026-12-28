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


if __name__ == "__main__":
    unittest.main()
