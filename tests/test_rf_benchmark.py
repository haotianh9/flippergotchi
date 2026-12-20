"""Offline tests for the RF benchmark manifest, aggregation and comparison tools."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "analysis"))

import analyze_rf_benchmark as analyzer  # noqa: E402
import compare_rf_boards as comparator  # noqa: E402
import rf_benchmark_manifest as schema  # noqa: E402


def make_manifest(run_id: str, board: str, rssi: float, distance: int, channel: int = 6):
    return schema.new_manifest(
        run_id=run_id,
        experiment_id="E05",
        board=board,
        chip="ESP32-S2" if board == "S2" else "ESP32-S3",
        firmware={"name": "esp-sdr", "sha256": "0" * 64, "sdk": "6.2.0"},
        transport="usb",
        source={"type": "router", "calibration_status": "uncalibrated"},
        conditions={"channel": channel, "distance_m": distance, "antenna": "board"},
        timestamps={"start": "2026-12-20T18:00:00Z", "end": "2026-12-20T18:00:30Z"},
        metrics={"rssi_dbm": rssi, "rx_count": 100},
        raw_evidence={"available": False, "location": None},
    )


class ManifestTest(unittest.TestCase):
    def test_valid_manifest(self) -> None:
        manifest = make_manifest("run-1", "S2", -50.0, 1)
        self.assertEqual(manifest["schema"], schema.SCHEMA_VERSION)
        self.assertEqual(schema.validate_manifest(manifest), [])

    def test_rejects_bad_board_and_metric(self) -> None:
        manifest = make_manifest("run-1", "S2", -50.0, 1)
        manifest["board"] = "S4"
        manifest["metrics"]["rssi_dbm"] = "strong"
        errors = schema.validate_manifest(manifest)
        self.assertTrue(any("board" in error for error in errors))
        self.assertTrue(any("numeric" in error for error in errors))

    def test_summarize_is_robust(self) -> None:
        stats = schema.summarize([-60.0, -50.0, -55.0])
        self.assertEqual(stats["count"], 3)
        self.assertEqual(stats["median"], -55.0)
        self.assertEqual(stats["min"], -60.0)
        self.assertEqual(stats["max"], -50.0)
        self.assertEqual(schema.summarize([])["count"], 0)


class AnalysisTest(unittest.TestCase):
    def test_group_and_pair(self) -> None:
        manifests = [
            make_manifest("s2-1", "S2", -60.0, 1),
            make_manifest("s2-2", "S2", -58.0, 1),
            make_manifest("s3-1", "S3", -55.0, 1),
            make_manifest("s2-2m", "S2", -70.0, 2),
        ]
        rows = analyzer.group_stats(manifests, "rssi_dbm", ["channel", "distance_m"])
        self.assertEqual(len(rows), 3)  # S2@1m, S3@1m, S2@2m
        paired, unpaired = comparator.paired_rows(
            manifests, "rssi_dbm", ["channel", "distance_m"]
        )
        self.assertEqual(len(paired), 1)
        self.assertEqual(unpaired, ["E05|channel=6|distance_m=2"])
        self.assertEqual(paired[0]["delta_s3_minus_s2"]["median"], 4.0)

    def test_cli_writes_json_md_and_svg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifests = [make_manifest("s2-1", "S2", -60.0, 1), make_manifest("s3-1", "S3", -55.0, 1)]
            for manifest in manifests:
                (root / f"{manifest['run_id']}.json").write_text(
                    json.dumps(manifest), encoding="utf-8"
                )
            analyzer.main(
                [str(root), "--json-out", str(root / "summary.json"), "--md-out", str(root / "summary.md")]
            )
            comparator.main(
                [str(root), "--json-out", str(root / "compare.json"), "--svg-out", str(root / "compare.svg")]
            )
            summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
            compare = json.loads((root / "compare.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["manifest_count"], 2)
            self.assertEqual(len(compare["paired_conditions"]), 1)
            self.assertIn("<svg", (root / "compare.svg").read_text(encoding="utf-8"))

    def test_empty_svg_is_valid(self) -> None:
        svg = comparator.render_svg([], "rssi_dbm")
        self.assertIn("<svg", svg)
        self.assertIn("No paired", svg)


if __name__ == "__main__":
    unittest.main()
