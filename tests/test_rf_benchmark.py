# SPDX-License-Identifier: LicenseRef-MITNC-1.0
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
import make_paired_s2_s3_report as paired_report  # noqa: E402
import make_s2_first_round_report as report  # noqa: E402
import plot_rf_benchmark as plotter  # noqa: E402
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


class FigureTest(unittest.TestCase):
    def test_runs_mode_with_yerr(self) -> None:
        manifests = [
            make_manifest("r1", "S2", -50.0, 1),
            make_manifest("r2", "S2", -46.0, 1),
        ]
        for i, m in enumerate(manifests, start=1):
            m["timestamps"]["repeat"] = i
            m["metrics"]["rssi_mad"] = 1.5
        points, warnings = plotter.build_points(
            manifests, "E05", "rssi_dbm", "runs", "repeat", "rssi_mad"
        )
        self.assertEqual(warnings, [])
        self.assertEqual([p["y"] for p in points], [-50.0, -46.0])
        self.assertEqual(points[0]["yerr"], 1.5)
        self.assertEqual(points[0]["low"], -51.5)
        self.assertEqual(points[0]["high"], -48.5)

    def test_groups_mode_aggregates_by_condition(self) -> None:
        manifests = [
            make_manifest("r1", "S2", -50.0, 1),
            make_manifest("r2", "S2", -46.0, 1),
            make_manifest("r3", "S2", -70.0, 2),
        ]
        points, warnings = plotter.build_points(
            manifests, "E05", "rssi_dbm", "groups", "distance_m"
        )
        self.assertEqual(warnings, [])
        self.assertEqual([p["x"] for p in points], [1, 2])
        self.assertEqual(points[0]["y"], -48.0)
        self.assertEqual(points[0]["mad"], 2.0)
        self.assertEqual(points[0]["count"], 2)
        self.assertEqual(points[0]["low"], -50.0)
        self.assertEqual(points[0]["high"], -46.0)

    def test_missing_experiment_and_fields_warn(self) -> None:
        points, warnings = plotter.build_points([], "E99", "rssi_dbm", "groups", "channel")
        self.assertEqual(points, [])
        self.assertTrue(any("no manifests" in w for w in warnings))
        manifest = make_manifest("r1", "S2", -50.0, 1)
        points, warnings = plotter.build_points(
            [manifest], "E05", "rssi_dbm", "runs", "repeat"
        )
        self.assertEqual(points, [])
        self.assertTrue(any("missing x field" in w for w in warnings))

    def test_cli_writes_svg_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = make_manifest("r1", "S2", -50.0, 1)
            (root / "r1.json").write_text(json.dumps(manifest), encoding="utf-8")
            plotter.main(
                [
                    str(root), "--experiment", "E05", "--metric", "rssi_dbm",
                    "--mode", "groups", "--x-field", "distance_m",
                    "--svg-out", str(root / "fig.svg"), "--json-out", str(root / "fig.json"),
                ]
            )
            self.assertIn("<svg", (root / "fig.svg").read_text(encoding="utf-8"))
            payload = json.loads((root / "fig.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["schema"], "rf-bench-figure-v1")
            self.assertEqual(len(payload["points"]), 1)
            empty = plotter.render_svg([], "empty", "x", "y", "metric")
            self.assertIn("No data", empty)

    def test_first_round_report_definitions_resolve_to_real_data(self) -> None:
        stems = [figure[0] for figure in report.FIGURES]
        self.assertEqual(len(stems), len(set(stems)))
        manifests = (
            schema.load_manifests(report.BASELINE_DIR)
            + schema.load_manifests(report.E05_DIR)
            + schema.load_manifests(report.E14_DIR)
        )
        for stem, experiment_id, metric, mode, x_field, yerr_field, _title, _y, _desc in report.FIGURES:
            points, warnings = plotter.build_points(
                manifests, experiment_id, metric, mode, x_field, yerr_field
            )
            self.assertEqual(warnings, [], f"{stem}: {warnings}")
            self.assertGreater(len(points), 0, f"{stem}: no points")

    def test_paired_report_definitions_resolve_to_real_data(self) -> None:
        sources = paired_report.load_sources()
        for (
            svg_stem,
            _json_name,
            source_key,
            experiment_id,
            metric,
            condition_fields,
            _title,
            _desc,
        ) in paired_report.COMPARISONS:
            filtered = [m for m in sources[source_key] if m["experiment_id"] == experiment_id]
            rows, unpaired = comparator.paired_rows(filtered, metric, condition_fields)
            self.assertGreater(len(rows), 0, f"{svg_stem}: no paired rows")
            self.assertEqual(unpaired, [], f"{svg_stem}: unexpected unpaired {unpaired}")

    def test_report_readmes_use_valid_image_markdown(self) -> None:
        for report_dir in (report.OUT_DIR, paired_report.OUT_DIR):
            readme = report_dir / "README.md"
            text = readme.read_text(encoding="utf-8")
            for line_no, line in enumerate(text.splitlines(), 1):
                self.assertFalse(
                    line.startswith("!") and not line.startswith("!["),
                    f"{readme}:{line_no}: malformed image syntax",
                )
            for svg in sorted(report_dir.glob("*.svg")):
                self.assertIn(
                    f"]({svg.name})",
                    text,
                    f"{readme}: missing embed for {svg.name}",
                )
                self.assertIn("![", text, f"{readme}: missing image embeds")


if __name__ == "__main__":
    unittest.main()
