#!/usr/bin/env python3
"""Write data-driven LaTeX fragments for the FlipperGotchi report."""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
CANONICAL_REPORT_DIR = REPO_ROOT / "docs"
CANONICAL_REPORT_TEX = CANONICAL_REPORT_DIR / "flippergotchi_report.tex"
GENERATED_REPORT_DIR = CANONICAL_REPORT_DIR / "generated"
LEGACY_REPORT_STEMS = (
    "flippergotchi_long_run_report",
    "flippergotchi_architecture_telemetry_report",
)

SELECTED_DATASET_FRAGMENT = "flippergotchi_report_selected_dataset.tex"
ANALYSIS_FRAGMENT = "flippergotchi_report_analysis.tex"


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows

    with path.open("r", encoding="utf-8", errors="replace") as file:
        for line in file:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def load_device_windows(app_dir: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted((app_dir / "windows").glob("*.jsonl")):
        for row in load_jsonl(path):
            row.setdefault("source", str(path))
            rows.append(row)
    return rows


def cleanup_legacy_reports(output_path: Path) -> None:
    for stem in LEGACY_REPORT_STEMS:
        for suffix in (".tex", ".pdf", ".aux", ".log", ".out"):
            candidate = output_path.parent / f"{stem}{suffix}"
            if candidate.exists() and candidate != output_path:
                candidate.unlink()


def tex_escape(value: Any) -> str:
    text = str(value)
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return "".join(replacements.get(char, char) for char in text)


def tex_path(value: Any) -> str:
    return r"\path{" + str(value).replace("\\", "/") + "}"


def fmt(value: Any, digits: int = 2) -> str:
    if value is None:
        return "--"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def repo_relative_tex_path(path: Path) -> str:
    resolved = path.resolve()
    try:
        return tex_path(resolved.relative_to(REPO_ROOT))
    except ValueError:
        return tex_path(resolved)


def duration_minutes(summary: dict[str, Any]) -> float:
    totals = summary.get("totals", {})
    start = totals.get("tick_start")
    end = totals.get("tick_end")
    if start is None or end is None:
        return 0.0
    return max(0.0, (end - start) / 60000.0)


def summarize_device_windows(windows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in windows:
        channel = int(row.get("ch") or row.get("channel") or 0)
        if channel:
            grouped[channel].append(row)

    out: list[dict[str, Any]] = []
    for channel, rows in grouped.items():
        scores = [float(row.get("score") or 0.0) for row in rows]
        rssi = [
            float(row.get("rssi_mean") or 0.0)
            for row in rows
            if row.get("rssi_mean") is not None
        ]
        out.append(
            {
                "channel": channel,
                "windows": len(rows),
                "dwell_s": sum(float(row.get("dwell_s") or 0.0) for row in rows),
                "aps_seen": sum(int(row.get("aps_seen") or 0) for row in rows),
                "new_aps": sum(int(row.get("new_aps") or 0) for row in rows),
                "beacons": sum(int(row.get("beacons") or 0) for row in rows),
                "score_mean": statistics.mean(scores) if scores else 0.0,
                "score_max": max(scores) if scores else 0.0,
                "rssi_mean": statistics.mean(rssi) if rssi else 0.0,
            }
        )

    out.sort(key=lambda item: (-item["score_mean"], item["channel"]))
    return out


def selected_channel_string(summary: dict[str, Any]) -> str:
    selected = summary.get("totals", {}).get("selected_channels", {})
    parts = []
    for key, value in sorted(selected.items(), key=lambda item: int(item[0])):
        parts.append(f"ch {key}: {value}")
    return ", ".join(parts) if parts else "--"


def format_counts_map(counts: dict[str, Any]) -> str:
    if not counts:
        return "legacy=0"
    items = []
    for key in sorted(counts):
        items.append(f"{key}={counts[key]}")
    return ", ".join(items)


def write_channel_table(lines: list[str], channels: list[dict[str, Any]], limit: int = 12) -> None:
    lines.extend(
        [
            r"\begin{table}[htbp]",
            r"\centering",
            r"\small",
            r"\begin{tabular}{rrrrrrrrr}",
            r"\toprule",
            r"Ch & Score & Events & APs & New & Beacons & Dwell s & Beacon/s & RSSI \\",
            r"\midrule",
        ]
    )
    for row in channels[:limit]:
        lines.append(
            "{} & {} & {} & {} & {} & {} & {} & {} & {} \\\\".format(
                row.get("channel"),
                fmt(row.get("score")),
                row.get("telemetry_events"),
                row.get("unique_aps"),
                row.get("new_aps"),
                row.get("beacons"),
                fmt(row.get("dwell_s")),
                fmt(row.get("beacons_per_s"), 3),
                fmt(row.get("rssi_mean")),
            )
        )
    lines.extend(
        [
            r"\bottomrule",
            r"\end{tabular}",
            r"\caption{Long-run channel summary sorted by the offline information score.}",
            r"\label{tab:channels}",
            r"\end{table}",
            "",
        ]
    )


def write_device_window_table(lines: list[str], windows: list[dict[str, Any]], limit: int = 12) -> None:
    lines.extend(
        [
            r"\begin{table}[htbp]",
            r"\centering",
            r"\small",
            r"\begin{tabular}{rrrrrrrr}",
            r"\toprule",
            r"Ch & Windows & Dwell s & AP hits & New hits & Beacons & Mean score & Max score \\",
            r"\midrule",
        ]
    )
    for row in windows[:limit]:
        lines.append(
            "{} & {} & {} & {} & {} & {} & {} & {} \\\\".format(
                row["channel"],
                row["windows"],
                fmt(row["dwell_s"]),
                row["aps_seen"],
                row["new_aps"],
                row["beacons"],
                fmt(row["score_mean"]),
                fmt(row["score_max"]),
            )
        )
    lines.extend(
        [
            r"\bottomrule",
            r"\end{tabular}",
            r"\caption{On-device dwell-window records grouped by channel.}",
            r"\label{tab:device-windows}",
            r"\end{table}",
            "",
        ]
    )


def write_csi_table(lines: list[str], channels: list[dict[str, Any]], limit: int = 12) -> None:
    lines.extend(
        [
            r"\begin{table}[htbp]",
            r"\centering",
            r"\small",
            r"\begin{tabular}{rrrrrrrr}",
            r"\toprule",
            r"Ch & Events & MACs & RSSI & Amp mean & Amp std & Len & Invalid \\",
            r"\midrule",
        ]
    )
    for row in channels[:limit]:
        lines.append(
            "{} & {} & {} & {} & {} & {} & {} & {} \\\\".format(
                row.get("channel"),
                row.get("events"),
                row.get("unique_macs"),
                fmt(row.get("rssi_mean")),
                fmt(row.get("amp_mean")),
                fmt(row.get("amp_std_mean")),
                fmt(row.get("csi_len_mean")),
                row.get("first_word_invalid_events"),
            )
        )
    lines.extend(
        [
            r"\bottomrule",
            r"\end{tabular}",
            r"\caption{Compact CSI summary records grouped by reported channel.}",
            r"\label{tab:csi-channels}",
            r"\end{table}",
            "",
        ]
    )


def write_ap_table(lines: list[str], aps: list[dict[str, Any]], limit: int = 10) -> None:
    lines.extend(
        [
            r"\begin{longtable}{rrrlp{0.27\linewidth}p{0.25\linewidth}}",
            r"\caption{Most frequently observed AP identifiers in the long run.}\label{tab:aps}\\",
            r"\toprule",
            r"Obs. & Ch & RSSI & Age s & BSSID & SSID \\",
            r"\midrule",
            r"\endfirsthead",
            r"\toprule",
            r"Obs. & Ch & RSSI & Age s & BSSID & SSID \\",
            r"\midrule",
            r"\endhead",
        ]
    )
    for row in aps[:limit]:
        channels = ",".join(str(channel) for channel in row.get("channels", []))
        lines.append(
            "{} & {} & {} & {} & {} & {} \\\\".format(
                row.get("observations"),
                tex_escape(channels),
                fmt(row.get("rssi_mean")),
                fmt(row.get("age_s")),
                tex_escape(row.get("bssid", "")),
                tex_escape(row.get("ssid", "")),
            )
        )
    lines.extend([r"\bottomrule", r"\end{longtable}", ""])


def build_selected_dataset_fragment(
    pull_root: Path,
    full_summary: dict[str, Any],
    long_summary: dict[str, Any],
    device_windows: list[dict[str, Any]],
) -> str:
    totals = long_summary.get("totals", {})
    full_totals = full_summary.get("totals", {})
    commands = totals.get("commands", {})
    csi_sources = format_counts_map(totals.get("csi_sources", {}))

    lines = [
        f"% Generated by tools/write_flippergotchi_latex_report.py from {repo_relative_tex_path(pull_root)}",
        r"\section{Selected Dataset Results Summary}",
        (
            "The capture is telemetry exported from the Flipper app and Marauder text output; "
            "the generated Wireshark files are Ethernet/IP/UDP pseudo-packets carrying JSON "
            "payloads, not raw 802.11 monitor-mode frames."
        ),
        "",
        r"\begin{itemize}",
        f"\\item Long-run telemetry events: \\textbf{{{totals.get('telemetry_events', 0)}}}.",
        f"\\item Unique AP/BSSID identifiers in the long-run analysis: \\textbf{{{totals.get('unique_aps', 0)}}}.",
        f"\\item Estimated timed span: \\textbf{{{duration_minutes(long_summary):.1f} minutes}}.",
        (
            f"\\item Passive commands observed: scanall={commands.get('scanall', 0)}, "
            f"sniffbeacon={commands.get('sniffbeacon', 0)}, "
            f"channel={commands.get('channel', 0)}, "
            f"stopscan={commands.get('stopscan', 0)}."
        ),
        (
            f"\\item CSI summary records: \\textbf{{{totals.get('csi_events', 0)}}} across "
            f"\\textbf{{{totals.get('csi_channels', 0)}}} channels; "
            f"\\textbf{{{totals.get('csi_first_word_invalid_events', 0)}}} marked first-word-invalid."
        ),
        f"\\item CSI sources observed in summaries: {tex_escape(csi_sources)}.",
        f"\\item On-device dwell-window records: \\textbf{{{len(device_windows)}}}.",
        (
            f"\\item Full SD pull also contains earlier sessions: {full_totals.get('telemetry_events', 0)} "
            f"total event records and {full_totals.get('unique_aps', 0)} total AP/BSSID identifiers."
        ),
        r"\end{itemize}",
        "",
    ]
    return "\n".join(lines) + "\n"


def build_analysis_fragment(
    long_summary: dict[str, Any],
    device_windows: list[dict[str, Any]],
) -> str:
    recommendation = long_summary.get("recommendation", {})
    device_window_summary = summarize_device_windows(device_windows)
    lines = [
        "% Generated by tools/write_flippergotchi_latex_report.py from selected-dataset summaries",
        r"\section{Channel-Level Findings}",
        (
            "Channel 1 remains the dominant beacon source, but channel 6 is now clearly "
            "a second high-value channel rather than just a scan-only candidate. "
            "Channel 11 is useful but much lower yield than channels 1 and 6 in this run."
        ),
        "",
    ]

    write_channel_table(lines, long_summary.get("channels", []))

    if long_summary.get("csi_channels"):
        lines.extend(
            [
                r"\section{CSI Summary Readiness}",
                (
                    "When the ESP32 firmware emits compact CSI summary lines instead of raw CSI "
                    "buffers, the Flipper app and offline tools can store and group them separately "
                    "from AP-mapping telemetry. This keeps beacon/AP scheduler statistics stable "
                    "while still preserving CSI-derived RSSI, amplitude summary, buffer length, "
                    "first-word-invalid status, and the passive versus router source."
                ),
                "",
            ]
        )
        write_csi_table(lines, long_summary.get("csi_channels", []))

    lines.extend(
        [
            r"\section{On-Device Dwell Windows}",
            (
                "The on-device window log confirms that the app no longer stayed on one channel. "
                "It produced multiple dwell windows across the channels discovered in this run. "
                "This is the correct shape for the scan/sniff/scheduler loop: scanall provides "
                "the coarse map, then short sniff windows provide per-channel yield estimates."
            ),
            "",
        ]
    )
    write_device_window_table(lines, device_window_summary)

    lines.extend(
        [
            r"\section{Scheduler Interpretation}",
            r"\begin{itemize}",
            (
                "\\item Offline recommendation after this long run: sniff channel "
                f"\\textbf{{{recommendation.get('next_channel', '--')}}} for about "
                f"\\textbf{{{recommendation.get('dwell_s', '--')}}} seconds."
            ),
            f"\\item Recommendation reason: {tex_escape(recommendation.get('reason', '--'))}.",
            (
                "\\item Channel selections observed in the raw command stream: "
                f"{tex_escape(selected_channel_string(long_summary))}."
            ),
            (
                "\\item The scheduler is still beacon-heavy. This is acceptable for the current "
                "passive AP-mapping stage, but client/probe/EAPOL behavior is not yet represented "
                "strongly in the reward."
            ),
            r"\end{itemize}",
            "",
            r"\section{Top AP Observations}",
        ]
    )
    write_ap_table(lines, long_summary.get("top_aps_by_observations", []))
    return "\n".join(lines) + "\n"


def determine_out_dir(args: argparse.Namespace) -> Path:
    if args.out_dir is not None:
        return args.out_dir.resolve()
    if args.out is not None:
        candidate = args.out.resolve()
        if candidate.suffix.lower() == ".tex":
            return candidate.parent / "generated"
        return candidate
    return GENERATED_REPORT_DIR


def write_fragment(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "pull_root",
        type=Path,
        nargs="?",
        help="Root of a pulled FlipperGotchi dataset. Required when regenerating selected-dataset fragments.",
    )
    parser.add_argument(
        "--full-summary",
        type=Path,
        help="analysis_summary.json or equivalent full-summary JSON.",
    )
    parser.add_argument(
        "--long-summary",
        type=Path,
        help="long_run_summary.json or equivalent selected-dataset JSON.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        help="Directory where generated report fragments should be written.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="Deprecated compatibility option. If a .tex path is provided, fragments are written to its sibling generated/ directory.",
    )
    parser.add_argument(
        "--keep-legacy",
        action="store_true",
        help="Keep old flippergotchi_long_run_report.* and flippergotchi_architecture_telemetry_report.* files",
    )
    args = parser.parse_args()

    if bool(args.full_summary) != bool(args.long_summary):
        parser.error("Pass both --full-summary and --long-summary together, or omit both.")

    out_dir = determine_out_dir(args)
    out_dir.mkdir(parents=True, exist_ok=True)

    wrote: list[Path] = []

    if args.full_summary and args.long_summary:
        if not args.pull_root:
            parser.error("pull_root is required when regenerating selected-dataset fragments.")

        pull_root = args.pull_root.resolve()
        app_dir = pull_root / "flippergotchi"
        full_summary = load_json(args.full_summary.resolve())
        long_summary = load_json(args.long_summary.resolve())
        device_windows = load_device_windows(app_dir)

        selected_dataset_path = out_dir / SELECTED_DATASET_FRAGMENT
        analysis_path = out_dir / ANALYSIS_FRAGMENT

        write_fragment(
            selected_dataset_path,
            build_selected_dataset_fragment(pull_root, full_summary, long_summary, device_windows),
        )
        write_fragment(
            analysis_path,
            build_analysis_fragment(long_summary, device_windows),
        )
        wrote.extend([selected_dataset_path, analysis_path])
    else:
        print("Skipped selected-dataset fragment regeneration; pass --full-summary and --long-summary to refresh them.")

    if not args.keep_legacy:
        cleanup_legacy_reports(CANONICAL_REPORT_TEX)

    for path in wrote:
        print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
