#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Generate the paired S2/S3 figure set and summary report from sanitized manifests.

Reproducible and dependency-free. Reads the committed paired S2/S3 rf-bench-v1
manifests in:
  - experiments/sdr_integration/rf_benchmark/s3_paired_e05_2026-12-25/ (E05/E07 CH 1/6/11)
  - experiments/sdr_integration/rf_benchmark/s3_paired_2026-12-25/ (E16, E17, CAP16 E11/E14)

Emits dependency-free SVG figures, comparison JSON sidecars, a per-condition
summary table, and a README index under
experiments/sdr_integration/reports/paired_s2_s3_2026-12-25/.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "analysis"))
import analyze_rf_benchmark as analyzer  # noqa: E402
import compare_rf_boards as comparator  # noqa: E402
import rf_benchmark_manifest as schema  # noqa: E402

PAIRED_E05_DIR = ROOT / "experiments/sdr_integration/rf_benchmark/s3_paired_e05_2026-12-25"
PAIRED_CAP16_DIR = ROOT / "experiments/sdr_integration/rf_benchmark/s3_paired_2026-12-25"
PAIRED_SWEEPS_DIR = ROOT / "experiments/sdr_integration/rf_benchmark/s3_paired_sdr_sweeps_2026-12-25"
PAIRED_E10_DIR = ROOT / "experiments/sdr_integration/rf_benchmark/s3_paired_e10_csi_2026-12-25"
OUT_DIR = ROOT / "experiments/sdr_integration/reports/paired_s2_s3_2026-12-25"

SOURCE_DIRS: dict[str, Path] = {
    "e05": PAIRED_E05_DIR,
    "cap16": PAIRED_CAP16_DIR,
    "sweeps": PAIRED_SWEEPS_DIR,
    "e10": PAIRED_E10_DIR,
}

# Each entry: (svg_stem, json_name, source_key, experiment_id, metric, condition_fields, title, description)
COMPARISONS: list[tuple[str, str, str, str, str, list[str], str, str]] = [
    (
        "fig10_paired_e05_e07_rssi",
        "paired_e05_e07_compare.json",
        "e05",
        "E05",
        "rssi_median",
        ["channel", "distance_m", "antenna"],
        "Fig. 10 - Paired S2 vs S3 RSSI median across CH 1/6/11",
        "Concurrent passive `rf_benchmark` observation of the owned AP on CH 6 (5×30 s) "
        "and CH 1/11 (3×15 s). Paired RSSI medians agree within 0–3 dB; `distance_m=0.0` "
        "is a sentinel (distance not measured) and values are uncalibrated driver RSSI.",
    ),
    (
        "fig03_paired_e07_frames",
        "paired_e07_frames_compare.json",
        "e05",
        "E05",
        "frame_count",
        ["channel", "distance_m", "antenna"],
        "Fig. 3 - Paired S2 vs S3 received frame count across CH 1/6/11",
        "Total frames per observation window (CH 6: 30 s, CH 1/11: 15 s) from the same "
        "concurrent runs as Fig. 10. Frame counts track tightly across repeats (CH 6 "
        "S2/S3 ratio 0.755–0.968); direction of difference is channel-dependent.",
    ),
    (
        "fig06b_paired_e16_capture_us",
        "paired_e16_compare.json",
        "cap16",
        "E16",
        "capture_us",
        ["sample_rate_hz"],
        "Fig. 6b - Paired S2 vs S3 CAP16 capture duration (4096 samples)",
        "4096-sample CAP16 burst acquisition time at 16, 40 and 80 MS/s (all CRC32 OK). "
        "S3 runs at 1 Mbaud over CH343 UART0; overhead is ~6 µs on S3 vs ~13 µs on S2.",
    ),
    (
        "fig04c_paired_cap16_contrast",
        "paired_cap16_e11_compare.json",
        "cap16",
        "E11",
        "snr_contrast_db",
        ["center_mhz"],
        "Fig. 4c - Paired S2 vs S3 CAP16 IQ-burst spectral contrast",
        "Power-averaged 4096-point FFT contrast (passband |f|<=10 MHz minus stopband "
        "20–35 MHz, 3 bursts at 80 MS/s, manual gain 40). **Caveat:** S3 ring-capture "
        "`SPEC` is USB-only (`ERR transport` over CH343 UART), so S3 CAP16 contrast is "
        "**not** like-for-like with S2 `SPEC` spectra. Extended sweeps (Fig. 11–13) show "
        "S3 CAP16 reaches 28–34 dB(code) when a Wi-Fi burst coincides with the 51.2 µs window.",
    ),
    (
        "fig11_paired_e15_gain_contrast",
        "paired_e15_contrast_compare.json",
        "sweeps",
        "E15",
        "snr_contrast_db",
        ["gain_index"],
        "Fig. 11 - Paired S2 vs S3 CAP16 gain sweep (E15, 2437 MHz, 80 MS/s)",
        "Manual gain indices `0, 20, 40, 60, 82` (3 bursts × 4096 samples). Both boards "
        "reach ~34 dB(code) contrast (S2 at gain 40/82, S3 at gain 82); S2 clipped 9.93% "
        "during a strong packet at gain 60, lowering contrast to 18.5 dB(code). "
        "Gain index is a PHY table entry, not calibrated dB.",
    ),
    (
        "fig12_paired_e12_freq_contrast",
        "paired_e12_contrast_compare.json",
        "sweeps",
        "E12",
        "snr_contrast_db",
        ["center_mhz"],
        "Fig. 12 - Paired S2 vs S3 CAP16 frequency sweep (E12, 2400–2472 MHz)",
        "Nine centers from 2400 to 2472 MHz at manual gain 40, 80 MS/s (3 bursts × 4096 "
        "samples). Ambient traffic varies across 51.2 µs snapshots; both boards caught "
        "strong burst energy at 2447 MHz (S2 17.9, S3 18.6 dB(code)).",
    ),
    (
        "fig13_paired_e13_rate_capture_us",
        "paired_e13_capture_us_compare.json",
        "sweeps",
        "E13",
        "capture_us_median",
        ["sample_rate_hz"],
        "Fig. 13 - Paired S2 vs S3 CAP16 capture duration across sample rates (E13)",
        "Median 4096-sample capture time at 16, 40 and 80 MS/s (gain 40, 2437 MHz, "
        "0 CRC retries). S3 overhead stays 6–7 µs lower than S2 across all rates.",
    ),
    (
        "fig14_paired_e10_csi_frames",
        "paired_e10_csi_frames_compare.json",
        "e10",
        "E10",
        "csi_frames",
        ["channel", "distance_m", "antenna"],
        "Fig. 14 - Paired S2 vs S3 passive E10 CSI frame count (CH 1/6/11)",
        "Concurrent passive `rf_benchmark` (`CSI:1`, no TX/association) across CH 6 "
        "(5×30 s) and CH 1/11 (3×15 s). Median CSI frame counts track tightly "
        "(CH 6: 413 vs 426; CH 1: 44 vs 33; CH 11: 3 vs 3).",
    ),
    (
        "fig15_paired_e10_csi_amp",
        "paired_e10_csi_amp_compare.json",
        "e10",
        "E10",
        "csi_amp_mean",
        ["channel", "distance_m", "antenna"],
        "Fig. 15 - Paired S2 vs S3 passive E10 CSI mean subcarrier amplitude",
        "Per-run mean subcarrier amplitude (uncalibrated linear IQ magnitude, no raw "
        "CSI buffers stored). S3 reads ~1.3–1.4× higher than S2 consistently across "
        "CH 1/6/11; `distance_m=0.0` is a sentinel (distance not measured).",
    ),
]


def load_sources() -> dict[str, list[dict[str, Any]]]:
    return {key: schema.load_manifests(path) for key, path in SOURCE_DIRS.items()}


def main() -> int:
    sources = load_sources()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []

    for (
        svg_stem,
        json_name,
        source_key,
        experiment_id,
        metric,
        condition_fields,
        title,
        description,
    ) in COMPARISONS:
        filtered = [m for m in sources[source_key] if m["experiment_id"] == experiment_id]
        rows, unpaired = comparator.paired_rows(filtered, metric, condition_fields)
        payload = {
            "schema": "rf-bench-compare-v1",
            "experiment_id": experiment_id,
            "metric": metric,
            "condition_fields": condition_fields,
            "paired_conditions": rows,
            "unpaired_conditions": unpaired,
        }
        (OUT_DIR / json_name).write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        svg = comparator.render_svg(rows, metric)
        (OUT_DIR / f"{svg_stem}.svg").write_text(svg + "\n", encoding="utf-8")
        entries.append(
            {
                "svg_stem": svg_stem,
                "json_name": json_name,
                "source_dir": SOURCE_DIRS[source_key].name,
                "experiment_id": experiment_id,
                "metric": metric,
                "paired_count": len(rows),
                "unpaired_count": len(unpaired),
                "title": title,
                "description": description,
            }
        )
        print(f"{svg_stem}: {len(rows)} paired, {len(unpaired)} unpaired")

    # Full 22-manifest per-condition RSSI summary covering CH 1, CH 6 and CH 11
    summary_fields = ["channel", "distance_m", "antenna"]
    e05_manifests = sources["e05"]
    summary_rows = analyzer.group_stats(e05_manifests, "rssi_median", summary_fields)
    summary_payload = {
        "schema": "rf-bench-summary-v1",
        "manifest_count": len(e05_manifests),
        "metric": "rssi_median",
        "condition_fields": summary_fields,
        "rows": summary_rows,
    }
    (OUT_DIR / "paired_e05_e07_summary.json").write_text(
        json.dumps(summary_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (OUT_DIR / "paired_e05_e07_summary.md").write_text(
        analyzer.render_markdown(summary_rows, e05_manifests), encoding="utf-8"
    )
    print(f"paired_e05_e07_summary: {len(e05_manifests)} manifests, {len(summary_rows)} groups")

    # Full 22-manifest per-condition E10 CSI amplitude summary
    e10_manifests = sources["e10"]
    e10_rows = analyzer.group_stats(e10_manifests, "csi_amp_mean", summary_fields)
    e10_payload = {
        "schema": "rf-bench-summary-v1",
        "manifest_count": len(e10_manifests),
        "metric": "csi_amp_mean",
        "condition_fields": summary_fields,
        "rows": e10_rows,
    }
    (OUT_DIR / "paired_e10_csi_summary.json").write_text(
        json.dumps(e10_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (OUT_DIR / "paired_e10_csi_summary.md").write_text(
        analyzer.render_markdown(e10_rows, e10_manifests), encoding="utf-8"
    )
    print(f"paired_e10_csi_summary: {len(e10_manifests)} manifests, {len(e10_rows)} groups")

    lines = [
        "# Paired S2/S3 figures (2026-12-25)",
        "",
        "Generated by `analysis/make_paired_s2_s3_report.py` from the sanitized `rf-bench-v1` "
        "manifests in:",
        "",
        "- [`rf_benchmark/s3_paired_e05_2026-12-25/`](../../rf_benchmark/s3_paired_e05_2026-12-25/) (22 manifests, E05/E07)",
        "- [`rf_benchmark/s3_paired_2026-12-25/`](../../rf_benchmark/s3_paired_2026-12-25/) (20 manifests, E16/E17/E11/E14)",
        "- [`rf_benchmark/s3_paired_sdr_sweeps_2026-12-25/`](../../rf_benchmark/s3_paired_sdr_sweeps_2026-12-25/) (37 manifests, E15/E12/E13/E21)",
        "- [`rf_benchmark/s3_paired_e10_csi_2026-12-25/`](../../rf_benchmark/s3_paired_e10_csi_2026-12-25/) (22 manifests, E10 passive CSI)",
        "",
        "All values are **uncalibrated, descriptive only**. No raw IQ, CSI, log or PCAP payload is "
        "committed. See [`s3_solo_paired_2026-12-25.md`](../../s3_solo_paired_2026-12-25.md) and "
        "[`s2_s3_extended_2026-12-25.md`](../../s2_s3_extended_2026-12-25.md) for hardware identity, "
        "flash/restore receipts and interpretation, and "
        "[First-round S2 figures (2026-12-24)](../s2_first_round_2026-12-24/README.md) for the "
        "standalone S2 baseline.",
        "",
        "## Per-condition summaries",
        "",
        "- E05/E07 RSSI (22 manifests, CH 1/6/11): [`paired_e05_e07_summary.md`](paired_e05_e07_summary.md) / [`paired_e05_e07_summary.json`](paired_e05_e07_summary.json).",
        "- E10 passive CSI amplitude (22 manifests, CH 1/6/11): [`paired_e10_csi_summary.md`](paired_e10_csi_summary.md) / [`paired_e10_csi_summary.json`](paired_e10_csi_summary.json).",
        "",
    ]
    for entry in entries:
        lines += [
            f"## {entry['title']}",
            "",
            f"![{entry['title']}]({entry['svg_stem']}.svg)",
            "",
            entry["description"],
            "",
            f"Source: `rf_benchmark/{entry['source_dir']}/`, experiment `{entry['experiment_id']}`, "
            f"metric `{entry['metric']}`, {entry['paired_count']} paired condition(s), "
            f"{entry['unpaired_count']} unpaired (data in `{entry['json_name']}`).",
            "",
        ]
    lines += [
        "## Open items",
        "",
        "- S3 native USB Serial/JTAG attachment to unlock ring-capture `SPEC` (like-for-like E11–E15/E18/E19/E14) and continuous IQ streaming.",
        "- Flipper Zero path tests (E03, E20, E22), E06 reciprocal link, E08/E09 distance/antenna matrix, and E25 calibrated RF reference.",
        "",
    ]
    (OUT_DIR / "README.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote report to {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
