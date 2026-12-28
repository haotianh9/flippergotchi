# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline tests for the RF benchmark runner and protocol parsers (no hardware)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import rf_benchmark_manifest as schema  # noqa: E402
import rf_benchmark_runner as runner  # noqa: E402


class ParserTest(unittest.TestCase):
    def test_strip_reply_noise(self) -> None:
        self.assertEqual(
            runner.strip_reply_noise("I (123) boot RBSTAT STATE:DONE"),
            "RBSTAT STATE:DONE",
        )
        self.assertIsNone(runner.strip_reply_noise("plain log line"))

    def test_parse_stat(self) -> None:
        stat = runner.parse_stat(
            "RBSTAT STATE:DONE CHANNEL:6 ELAPSED_MS:30000 DURATION_MS:30000 "
            "FRAMES:120 MGMT:100 RSSI_MIN:-80 RSSI_MAX:-40 RSSI_SUM:-7200 CSI_FRAMES:0"
        )
        self.assertEqual(stat["state"], "DONE")
        self.assertEqual(stat["frames"], 120)
        self.assertEqual(stat["rssi_sum"], -7200)

    def test_parse_hist_and_stats(self) -> None:
        bins = [0] * 101
        bins[50] = 3   # -50 dBm
        bins[60] = 1   # -40 dBm
        hist = runner.parse_hist("RBHIST N:101 BINS:" + ",".join(str(v) for v in bins))
        stats = runner.stats_from_hist(hist)
        self.assertEqual(stats["count"], 4)
        self.assertEqual(stats["min"], -50)
        self.assertEqual(stats["max"], -40)
        self.assertEqual(stats["median"], -50.0)

    def test_empty_hist(self) -> None:
        stats = runner.stats_from_hist([0] * 101)
        self.assertEqual(stats["count"], 0)

    def test_parse_csi(self) -> None:
        csi = runner.parse_csi(
            "RBCSI STATE:DONE CHANNEL:6 CSI_OK:1 CSI_ERR:0 CSI_FRAMES:42 "
            "CSI_LEN_LAST:128 SUBC_SUM:2688 AMP_MEAN:14.25 AMP_MIN:8.50 "
            "AMP_MAX:25.75 AMP_SUM:598.50 RSSI_MIN:-72 RSSI_MAX:-48 RSSI_SUM:-2520"
        )
        self.assertEqual(csi["state"], "DONE")
        self.assertEqual(csi["csi_ok"], 1)
        self.assertEqual(csi["csi_frames"], 42)
        self.assertEqual(csi["csi_len_last"], 128)
        self.assertEqual(csi["subc_sum"], 2688)
        self.assertAlmostEqual(csi["amp_mean"], 14.25)
        self.assertAlmostEqual(csi["amp_max"], 25.75)
        self.assertEqual(csi["rssi_sum"], -2520)

    def test_build_metrics_with_and_without_csi(self) -> None:
        stat = runner.parse_stat(
            "RBSTAT STATE:DONE CHANNEL:6 ELAPSED_MS:1000 DURATION_MS:1000 "
            "FRAMES:10 MGMT:8 RSSI_MIN:-60 RSSI_MAX:-50 RSSI_SUM:-550 CSI_FRAMES:4"
        )
        bins = [0] * 101
        bins[45] = 10
        base = runner.build_metrics(stat, bins)
        self.assertEqual(base["csi_frames"], 4)
        self.assertNotIn("csi_amp_mean", base)
        csi = runner.parse_csi(
            "RBCSI STATE:DONE CHANNEL:6 CSI_OK:1 CSI_ERR:0 CSI_FRAMES:4 "
            "CSI_LEN_LAST:128 SUBC_SUM:256 AMP_MEAN:12.50 AMP_MIN:10.00 "
            "AMP_MAX:15.00 AMP_SUM:50.00 RSSI_MIN:-58 RSSI_MAX:-52 RSSI_SUM:-220"
        )
        ext = runner.build_metrics(stat, bins, csi=csi)
        self.assertEqual(ext["csi_ok"], 1)
        self.assertAlmostEqual(ext["csi_amp_mean"], 12.5)
        self.assertAlmostEqual(ext["csi_rssi_mean"], -55.0)


class ClientTest(unittest.TestCase):
    def test_command_round_trip(self) -> None:
        port = runner.FakeRfBenchmarkSerial("S3")
        client = runner.RfBenchmarkClient(port, timeout=1.0)
        self.assertEqual(client.info()["CHIP"], "ESP32S3")
        self.assertEqual(client.caps()["PROMISC"], "1")
        self.assertEqual(client.caps()["CSI"], "1")
        self.assertEqual(client.reset(), "RBRESET OK")
        self.assertTrue(client.start(6, 1000).startswith("RBSTARTED"))
        first = client.stat()
        second = client.stat()
        self.assertEqual(first["state"], "RUNNING")
        self.assertEqual(second["state"], "DONE")
        self.assertEqual(len(client.hist()), 101)
        csi = client.csi()
        self.assertEqual(csi["csi_ok"], 1)
        self.assertGreater(csi["csi_frames"], 0)
        self.assertGreater(csi["amp_mean"], 0.0)
        self.assertEqual(client.stop()["state"], "DONE")


class RunnerTest(unittest.TestCase):
    def test_simulate_cli_writes_valid_manifests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = runner.main(
                [
                    "--simulate", "--board", "S2", "--experiment", "E05",
                    "--channel", "6", "--duration-s", "1", "--distance-m", "1",
                    "--repeats", "2", "--output-dir", tmp,
                    "--run-id-prefix", "simtest",
                ]
            )
            self.assertEqual(code, 0)
            manifests = schema.load_manifests(tmp)
            self.assertEqual(len(manifests), 2)
            for manifest in manifests:
                self.assertIn("SIMULATED", manifest["notes"])
                self.assertEqual(manifest["conditions"]["channel"], 6)
                self.assertGreater(manifest["metrics"]["frame_count"], 0)
                self.assertIn("rssi_median", manifest["metrics"])
                self.assertEqual(manifest["metrics"]["csi_ok"], 1)
                self.assertIn("csi_amp_mean", manifest["metrics"])
            # Output is re-loadable JSON with the expected schema.
            raw = json.loads((Path(tmp) / "simtest_r1.json").read_text(encoding="utf-8"))
            self.assertEqual(raw["schema"], schema.SCHEMA_VERSION)


if __name__ == "__main__":
    unittest.main()
