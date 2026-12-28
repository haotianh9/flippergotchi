# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline tests for the Flipper SDR bridge response parsers (no hardware)."""
from __future__ import annotations

import sys
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import flipper_sdr_bridge as bridge  # noqa: E402


class ParseKvTest(unittest.TestCase):
    def test_parse_kv(self) -> None:
        kv = bridge.parse_kv("FGCAP CHIP:ESP32S2 SDR:1 LTE_RX:0")
        self.assertEqual(kv["CHIP"], "ESP32S2")
        self.assertEqual(kv["SDR"], "1")
        self.assertEqual(kv["LTE_RX"], "0")


class _FakeSerial:
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = list(chunks)
        self.written: list[bytes] = []

    def read(self, _size: int) -> bytes:
        return self.chunks.pop(0) if self.chunks else b""

    def write(self, data: bytes) -> int:
        self.written.append(data)
        return len(data)

    def close(self) -> None:
        pass


class NoisyReplyTest(unittest.TestCase):
    def test_strip_reply_noise_recovers_fgcap(self) -> None:
        noisy = "I (196) main_task: Calling aFGCAP CHIP:ESP32S2 SDR:1 LTE_RX:0"
        reply = bridge.strip_reply_noise(noisy)
        self.assertEqual(reply, "FGCAP CHIP:ESP32S2 SDR:1 LTE_RX:0")
        self.assertEqual(bridge.parse_fgcap(reply), {
            "chip": "ESP32S2", "sdr": True, "lte_rx": False,
        })

    def test_command_once_ignores_boot_logs(self) -> None:
        client = object.__new__(bridge.BridgeClient)
        client.ser = _FakeSerial([
            b"I (196) main_task: Started on CPU0\r",
            b"I (196) main_task: Calling aFGCAP CHIP:ESP32S2 SDR:1 LTE_RX:0\n",
        ])
        client.buf = b""
        out = client.command_once("fgcap")
        self.assertEqual(out, "FGCAP CHIP:ESP32S2 SDR:1 LTE_RX:0")
        self.assertEqual(client.ser.written, [b"fgcap\n"])

    def test_command_until_done_ignores_log_lines(self) -> None:
        client = object.__new__(bridge.BridgeClient)
        client.ser = _FakeSerial([
            b"I (220) sdr_task: warmup\r\n",
            b"FGSDR POWER MEAN:42 PEAK:97 UNIT:CODE\r\n",
            b"I (221) sdr_task: done\r\n",
            b"FGRADIO DONE STATUS:OK\n",
        ])
        client.buf = b""
        lines = client.command_until_done("fgsdr power 100")
        self.assertEqual(lines, [
            "FGSDR POWER MEAN:42 PEAK:97 UNIT:CODE",
            "FGRADIO DONE STATUS:OK",
        ])


class CapAndConfigTest(unittest.TestCase):
    def test_parse_fgcap(self) -> None:
        out = bridge.parse_fgcap("FGCAP CHIP:ESP32S2 SDR:1 LTE_RX:0")
        self.assertEqual(out, {"chip": "ESP32S2", "sdr": True, "lte_rx": False})

    def test_parse_config(self) -> None:
        out = bridge.parse_config("FGSDR CONFIG FREQ:2437 RATE:16 FFT:256 AVG:4")
        self.assertEqual(out, {"freq_mhz": 2437, "rate_msps": 16, "fft_bins": 256, "avg": 4})

    def test_rejects_wrong_prefix(self) -> None:
        with self.assertRaises(ValueError):
            bridge.parse_config("FGCAP CHIP:ESP32S2")


class SpectrumTest(unittest.TestCase):
    def test_parse_spectrum(self) -> None:
        # 4 bins: codes 0, 127, 128, 255
        hexdata = "007f80ff"
        out = bridge.parse_spectrum(
            f"FGSDR SPECTRUM SEQ:12 BINS:4 RATE:16 FREQ:2437 DATA:{hexdata}"
        )
        self.assertEqual(out["seq"], 12)
        self.assertEqual(out["bins"], 4)
        self.assertEqual(out["rate_msps"], 16)
        self.assertEqual(out["freq_mhz"], 2437)
        self.assertEqual(out["codes"], [0, 127, 128, 255])


class PowerTest(unittest.TestCase):
    def test_parse_power(self) -> None:
        out = bridge.parse_power("FGSDR POWER MEAN:42 PEAK:97 UNIT:CODE")
        self.assertEqual(out, {"mean": 42, "peak": 97, "unit": "CODE"})


class SnapshotTest(unittest.TestCase):
    def test_parse_snapshot_crc_ok(self) -> None:
        data = bytes([0x12, 0x34, 0xAB, 0xCD])
        crc = format(zlib.crc32(data) & 0xFFFFFFFF, "08x")
        out = bridge.parse_snapshot(
            f"FGSDR SNAPSHOT SAMPLES:2 RATE:16 FREQ:2437 CRC:{crc} DATA:{data.hex()}"
        )
        self.assertEqual(out["samples"], 2)
        self.assertEqual(out["data"], data)
        self.assertTrue(out["crc_ok"])

    def test_parse_snapshot_crc_mismatch(self) -> None:
        out = bridge.parse_snapshot(
            "FGSDR SNAPSHOT SAMPLES:2 RATE:16 FREQ:2437 CRC:00000000 DATA:1234abcd"
        )
        self.assertFalse(out["crc_ok"])


class SnapshotBinaryTest(unittest.TestCase):
    def test_parse_snapshot_binary(self) -> None:
        payload = bytes([0x12, 0x34, 0xAB, 0xCD])
        crc = format(zlib.crc32(payload) & 0xFFFFFFFF, "08x")
        out = bridge.parse_snapshot_binary(
            "FGSDR SNAPSHOT SAMPLES:2 RATE:16 FREQ:2437",
            f"DATA 2 {crc} 267",
            payload,
            "FGRADIO DONE STATUS:OK",
        )
        self.assertEqual(out["samples"], 2)
        self.assertEqual(out["rate_msps"], 16)
        self.assertEqual(out["freq_mhz"], 2437)
        self.assertEqual(out["data"], payload.hex())
        self.assertTrue(out["crc_ok"])
        self.assertEqual(out["capture_us"], 267)

    def test_command_snapshot_with_binary_payload(self) -> None:
        payload = bytes([0x12, 0x34, 0xAB, 0xCD])
        crc = format(zlib.crc32(payload) & 0xFFFFFFFF, "08x")
        client = object.__new__(bridge.BridgeClient)
        client.ser = _FakeSerial([
            b"FGSDR SNAPSHOT SAMPLES:2 RATE:16 FREQ:2437\n",
            f"DATA 2 {crc} 267\n".encode(),
            payload + b"FGRADIO DONE STATUS:OK\n",
        ])
        client.buf = b""
        out = client.command_snapshot(2)
        self.assertTrue(out["snapshot"]["crc_ok"])
        self.assertEqual(out["snapshot"]["data"], payload.hex())
        self.assertEqual(out["done"], "FGRADIO DONE STATUS:OK")
        self.assertEqual(client.ser.written, [b"fgsdr snapshot 2\n"])


if __name__ == "__main__":
    unittest.main()
