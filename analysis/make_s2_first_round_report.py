#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Generate the first-round S2 figure set and Markdown report from sanitized manifests.

Reproducible and dependency-free. Reads the committed S2 rf-bench-v1 manifests
(E05 and E11-E19/E21), emits SVG figures plus JSON sidecars under
experiments/sdr_integration/reports/s2_first_round_2026-12-24/, and writes a
Markdown index describing each figure, its source runs and its caveats.

Only S2 data is included in this bundle; S3 solo and paired S2/S3 figures live in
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
import plot_rf_benchmark as plotter  # noqa: E402
import rf_benchmark_manifest as schema  # noqa: E402

BASELINE_DIR = ROOT / "experiments/sdr_integration/rf_benchmark/s2_baseline_2026-12-24"
E05_DIR = ROOT / "experiments/sdr_integration/rf_benchmark/s2_e05_2026-12-24"
E14_DIR = ROOT / "experiments/sdr_integration/rf_benchmark/s2_e14_2026-12-24"
OUT_DIR = ROOT / "experiments/sdr_integration/reports/s2_first_round_2026-12-24"

# (filename stem, experiment, metric, mode, x_field, yerr_field, title, y_label, description)
FIGURES: list[tuple[str, str, str, str, str, str | None, str, str, str]] = [
    (
        "fig02_e05_rssi_repeats", "E05", "rssi_median", "runs", "repeat", "rssi_mad",
        "Fig. 2 - S2 E05 common-source RSSI (5 repeats, CH 6, 30 s each)",
        "RSSI median (dBm)",
        "Owned AP on channel 6, board stationary on desk. Error bars are per-run "
        "rssi_mad. distance_m=0 is a sentinel (distance not measured); uncalibrated.",
    ),
    (
        "fig04a_e11_channel_contrast", "E11", "contrast_codes", "groups", "center_mhz", None,
        "Fig. 4a - S2 E11 known-channel spectral contrast (5 repeats/channel)",
        "Passband - stopband contrast (codes)",
        "Fixed manual gain 40, 80 MS/s, 256 bins. Whiskers are min/max of 5 blocks; "
        "bars are MAD. Relative uncalibrated codes, not sensitivity.",
    ),
    (
        "fig04b_e12_freq_sweep", "E12", "passband_mean_code", "groups", "center_mhz", None,
        "Fig. 4b - S2 E12 frequency sweep (passband mean code)",
        "Passband mean code",
        "One 2 s block per center frequency at fixed manual gain 40. Peaks at 2437 MHz "
        "(owned channel-6 AP). Single block per point; ambient APs not excluded.",
    ),
    (
        "fig05_e15_gain_passband", "E15", "passband_mean_code", "groups", "gain_index", None,
        "Fig. 5 - S2 E15 gain response (passband mean code)",
        "Passband mean code",
        "2437 MHz, 80 MS/s, 2 s, 256 bins. Gain index is a PHY table entry, not dB; "
        "zero saturated bins at all five settings for this ambient signal.",
    ),
    (
        "fig06_e18_coverage", "E18", "coverage_pct", "runs", "sample_rate_hz", None,
        "Fig. 6 - S2 E18 capture coverage vs sample rate",
        "Valid coverage (%)",
        "S2 captures burst snapshots with gaps; coverage is valid IQ pairs divided by "
        "elapsed time x sample rate. Well below 1% at both rates.",
    ),
    (
        "fig07a_e19_fft_rate", "E19", "frames_per_s", "runs", "sample_rate_hz", None,
        "Fig. 7a - S2 E19 FFT / spectrum update rate vs sample rate",
        "Spectrum frames/s",
        "256 bins, native USB CDC. Zero dropped or abandoned FFTs in both runs; "
        "this is native USB throughput, not the 115200-baud Flipper bridge.",
    ),
    (
        "fig07b_e13_coverage", "E13", "coverage_pct", "runs", "sample_rate_hz", None,
        "Fig. 7b - S2 E13 coverage vs sample rate (2437 MHz)",
        "Valid coverage (%)",
        "Same 256-sample FFT spans less time as the sample rate rises, so coverage "
        "falls with rate while frame rate stays roughly constant.",
    ),
    (
        "fig05b_e14_noise_floor", "E14", "noise_floor_code", "groups", "center_mhz", None,
        "Fig. 5b - S2 E14 relative noise floor vs tuned center",
        "Stopband noise floor (code)",
        "5 repeats x 2 s per center at fixed manual gain 40, 80 MS/s, 256 bins. "
        "Whiskers are min/max, bars are MAD. Quiet band edges (2400/2472 MHz) show "
        "a lower and tighter noise floor than the occupied channel-6 center (2437 MHz).",
    ),
    (
        "fig05c_e14_snr_contrast", "E14", "snr_contrast_codes", "groups", "center_mhz", None,
        "Fig. 5c - S2 E14 relative SNR contrast vs tuned center",
        "Passband - stopband contrast (code)",
        "Relative uncalibrated FFT-code contrast (passband mean - stopband mean), "
        "not dB SNR. Channel-6 center shows the strongest contrast over 5 repeats.",
    ),
]


def main() -> int:
    manifests = (
        schema.load_manifests(BASELINE_DIR)
        + schema.load_manifests(E05_DIR)
        + schema.load_manifests(E14_DIR)
    )
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    for (
        stem, experiment_id, metric, mode, x_field, yerr_field, title, y_label, description
    ) in FIGURES:
        points, warnings = plotter.build_points(
            manifests, experiment_id, metric, mode, x_field, yerr_field
        )
        svg = plotter.render_svg(points, title, x_field, y_label, metric)
        (OUT_DIR / f"{stem}.svg").write_text(svg + "\n", encoding="utf-8")
        payload = {
            "schema": "rf-bench-figure-v1",
            "experiment_id": experiment_id,
            "metric": metric,
            "mode": mode,
            "x_field": x_field,
            "yerr_field": yerr_field,
            "title": title,
            "points": points,
            "warnings": warnings,
        }
        (OUT_DIR / f"{stem}.json").write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append(
            {
                "stem": stem,
                "experiment_id": experiment_id,
                "metric": metric,
                "title": title,
                "description": description,
                "points": points,
                "warnings": warnings,
            }
        )
        print(f"{stem}: {len(points)} points, {len(warnings)} warnings")

    lines = [
        "# First-round S2 figures (2026-12-24)",
        "",
        "Generated by `analysis/make_s2_first_round_report.py` from the sanitized "
        "`rf-bench-v1` manifests in `rf_benchmark/s2_baseline_2026-12-24/`, "
        "`rf_benchmark/s2_e05_2026-12-24/` and `rf_benchmark/s2_e14_2026-12-24/`.",
        "",
        "All values are **uncalibrated, descriptive only**. Every figure carries a JSON "
        "sidecar with the exact points, run IDs and warnings. No raw IQ, log or PCAP "
        "payload is committed. For S3 solo and paired S2/S3 comparisons, see "
        "[Paired S2/S3 figures (2026-12-25)](../paired_s2_s3_2026-12-25/README.md).",
        "",
    ]
    for entry in entries:
        lines += [
            f"## {entry['title']}",
            "",
            f"![{entry['title']}]({entry['stem']}.svg)",
            "",
            entry["description"],
            "",
            f"Source: experiment `{entry['experiment_id']}`, metric `{entry['metric']}`, "
            f"{len(entry['points'])} plotted points (data in `{entry['stem']}.json`).",
            "",
        ]
    lines += [
        "## Open items",
        "",
        "- S3 native USB Serial/JTAG ring-capture `SPEC` (USB-only) and continuous IQ streaming.",
        "- E06 reciprocal link, E08/E09 distance/antenna matrix, E10 CSI, E20–E22 Flipper transport, E25 calibrated RF.",
        "",
    ]
    (OUT_DIR / "README.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote report to {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
