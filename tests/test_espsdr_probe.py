# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline tests for the ESP-SDR probe client parsing helpers (no hardware)."""
from __future__ import annotations

import sys
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import espsdr_probe as probe  # noqa: E402


class DataLineTest(unittest.TestCase):
    def test_parse_data_line(self) -> None:
        samples, crc, us = probe.parse_data_line("DATA 4096 deadbeef 12345")
        self.assertEqual((samples, crc, us), (4096, "deadbeef", 12345))

    def test_rejects_non_data(self) -> None:
        with self.assertRaises(ValueError):
            probe.parse_data_line("ERR busy")

    def test_payload_sizes(self) -> None:
        self.assertEqual(probe.payload_bytes(4096, "cap16"), 8192)
        self.assertEqual(probe.payload_bytes(3, "cap20"), 8)  # ceil(3*20/8)
        self.assertEqual(probe.payload_bytes(2, "cap20"), 5)


class CaptureDecodeTest(unittest.TestCase):
    def test_cap16_negates_q(self) -> None:
        # wire (I=10, -Q=-7) -> standard (10, 7); signed extremes
        payload = bytes([10, 256 - 7, 128, 127])
        self.assertEqual(probe.decode_cap16(payload), [(10, 7), (-128, -127)])

    def test_cap20_packed_roundtrip(self) -> None:
        # pack two samples: I=300, -Q=-100 -> Q=100 ; I=-512, -Q=511 -> Q=-511
        words = [(300 & 0x3FF) | ((-100 & 0x3FF) << 10),
                 ((-512 & 0x3FF)) | ((511 & 0x3FF) << 10)]
        bits = "".join(format(w, "020b")[::-1] for w in words)  # LSB first
        payload = bytes(int(bits[k:k + 8][::-1], 2) for k in range(0, 40, 8))
        self.assertEqual(probe.decode_cap20(payload), [(300, 100), (-512, -511)])


class SpecFrameTest(unittest.TestCase):
    def test_build_and_parse_roundtrip(self) -> None:
        bins = list(range(256))
        frame = probe.build_spec_frame(
            seq=12, bins=bins, first_sample=4096, span=8192, ffts=4,
            flags=0b1001, gain=7, drops=2,
        )
        self.assertEqual(len(frame), 28 + 256 + 4)
        parsed = probe.parse_spec_frame(frame)
        self.assertEqual(parsed["seq"], 12)
        self.assertEqual(parsed["first_sample"], 4096)
        self.assertEqual(parsed["span_samples"], 8192)
        self.assertEqual(parsed["ffts"], 4)
        self.assertTrue(parsed["max_detector"])
        self.assertTrue(parsed["snapshot_gaps"])
        self.assertEqual(parsed["gain_index"], 7)
        self.assertEqual(parsed["frame_drops"], 2)
        self.assertEqual(parsed["fft_bins"], 256)
        self.assertEqual(parsed["db_multiplier"], 2)
        self.assertEqual(parsed["power_codes"], bins)

    def test_crc_corruption_rejected(self) -> None:
        frame = bytearray(probe.build_spec_frame(seq=1, bins=[0] * 128))
        frame[30] ^= 0xFF
        with self.assertRaises(ValueError):
            probe.parse_spec_frame(bytes(frame))

    def test_start_and_end_lines(self) -> None:
        start = probe.parse_spec_start("SPEC 256 16000000 1 2437")
        self.assertEqual(start["fft_bins"], 256)
        self.assertEqual(start["sample_rate_hz"], 16000000)
        end = probe.parse_specend(
            "SPECEND 0 0 10 10 2000000 0 1234 10 0 0 40 1"
        )
        self.assertEqual(end["status"], 0)
        self.assertEqual(end["frames"], 10)
        self.assertEqual(end["stopped_by_host"], 1)


class RateCodeTest(unittest.TestCase):
    def test_s2_rates_present(self) -> None:
        for code in (0, 1, 6):  # 80 / 40 / 16 MS/s on S2
            self.assertIn(code, probe.RATE_CODES_MS)
        self.assertEqual(probe.RATE_CODES_MS[6], 16.0)

    def test_crc32_hex_matches_zlib(self) -> None:
        data = b"FGSTRESS-like payload"
        self.assertEqual(
            probe.crc32_hex(data), format(zlib.crc32(data) & 0xFFFFFFFF, "08x")
        )


class _FakeS2Serial:
    """Simulates the S2 USB-console small-payload buffering quirk."""

    def __init__(self) -> None:
        self.out = b""
        self.pending = b""

    def write(self, data: bytes) -> int:
        line = data.decode().strip()
        if line.startswith("CAP16 "):
            _, n, _rate = line.split()
            n = int(n)
            payload = bytes((i * 7) & 0xFF for i in range(n * 2))
            crc = format(zlib.crc32(payload) & 0xFFFFFFFF, "08x")
            self.out += f"DATA {n} {crc} 100\n".encode()
            if len(payload) >= probe.SMALL_CAPTURE_FLUSH_THRESHOLD:
                self.out += payload
            else:
                self.pending = payload  # held until the next device write
        elif line == "INFO":
            if self.pending:
                self.out += self.pending
                self.pending = b""
            self.out += b"S2SDR 6 burst 12284\n"
        return len(data)

    def read(self, n: int) -> bytes:
        chunk, self.out = self.out[:n], self.out[n:]
        return chunk


class CaptureFlushTest(unittest.TestCase):
    def test_small_capture_flushes_on_nudge(self) -> None:
        client = probe.EspSdrClient("mock", ser=_FakeS2Serial(), sync=False)
        result = client.capture(1024, 6, "cap16")
        self.assertEqual(result["samples"], 1024)
        self.assertEqual(len(result["payload"]), 2048)

    def test_large_capture_needs_no_nudge(self) -> None:
        client = probe.EspSdrClient("mock", ser=_FakeS2Serial(), sync=False)
        result = client.capture(2048, 6, "cap16")
        self.assertEqual(len(result["payload"]), 4096)


if __name__ == "__main__":
    unittest.main()