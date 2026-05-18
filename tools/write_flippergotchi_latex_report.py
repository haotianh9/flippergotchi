#!/usr/bin/env python3
"""Write a LaTeX report for a FlipperGotchi SD pull."""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

CANONICAL_REPORT_BASENAME = "flippergotchi_report"
REPO_ROOT = Path(__file__).resolve().parents[1]
CANONICAL_REPORT_DIR = REPO_ROOT / "docs"
LEGACY_REPORT_STEMS = (
    "flippergotchi_long_run_report",
    "flippergotchi_architecture_telemetry_report",
)


CODE_STRUCTURE_ROWS = [
    ("README.md", "Project goals and passive/authorized-lab scope."),
    ("docs/flippergotchi_v0_5_architecture.md", "v0.5 modular app architecture, services, data structures, scheduler design, log schemas, and active-module boundaries."),
    ("docs/flippergotchi_v0_5_experiments.md", "Short modular learning-run guide for AP scan, sniffing, scheduler benchmark, tracking, validation, and owned-network active trials."),
    ("flipper_app/application.fam", "Flipper external-app manifest used by the firmware build."),
    ("flipper_app/flippergotchi.c", "Main Flipper application: modular UI, lifecycle, OTG setup, UART callback, worker dispatch, JSONL writers, dwell-window accounting, and stop/start behavior."),
    ("flipper_app/flippergotchi.png", "Application icon asset."),
    ("flipper_app/services/app_config.h", "Computer-side compile-time UART orchestration config: command strings, dwell timings, report basename, and owned-network active-trial allowlist values."),
    ("flipper_app/services/module_catalog.c/.h", "First-class passive and active module catalog: names, strategies, UART commands, scheduler/window behavior, and allowlist flags."),
    ("flipper_app/services/active_trials.c/.h", "Owned-AP active deauth-trial guard: compile-time BSSID/channel allowlist, timing cap, bounded UART command, and JSONL logging."),
    ("flipper_app/services/uart_link.c/.h", "USART acquisition, interrupt receive path, stream buffer, RX worker thread, transmit helpers, and callback registration."),
    ("flipper_app/services/storage_log.c/.h", "SD-card app-data folder creation, unique log-name allocation, write/sync/close helpers, and path/byte accounting."),
    ("flipper_app/services/telemetry_parser.c/.h", "Marauder text parser for sniffbeacon rows, scan AP-list rows, and compact CSI summary rows, normalized into a compact telemetry record."),
    ("flipper_app/services/marauder_automation.c/.h", "Default passive command sequence: scanall, stopscan, repeated sniffbeacon windows, and channel-settle timing."),
    ("flipper_app/services/channel_scheduler.c/.h", "Dynamic channel scheduler: scan-derived candidates, visits, dwell time, score breakdown, smoothed score, and next-channel choice reason."),
    ("tools/analyze_flippergotchi.py", "Offline analyzer for raw logs and telemetry JSONL; produces channel scores, AP summaries, aggregate windows, recommendations, Markdown, and JSON."),
    ("tools/export_wireshark.py", "Exporter that wraps telemetry, windows, channel summaries, and AP summaries as Ethernet/IPv4/UDP pseudo-PCAP packets with matching TSV indexes."),
    ("tools/inspect_wireshark.py", "Wireshark-export inspector using pyshark/tshark when available and a standard-library PCAP fallback otherwise."),
    ("tools/verify_wireshark_setup.py", "Local checker for Wireshark GUI, tshark, pyshark, and readable telemetry PCAP output."),
    ("tools/write_flippergotchi_latex_report.py", "This report generator; reads summary JSON and on-device windows, then writes the LaTeX source."),
    ("tools/clean_flippergotchi_report.ps1", "Windows helper that removes LaTeX intermediate files for the canonical report in docs/ on demand, while keeping the .tex and optional PDF."),
    ("tools/pull_flippergotchi_logs.ps1", "Windows helper that copies /ext/apps_data/flippergotchi from the device into a timestamped local experiment folder, with optional analyzer/report steps."),
    ("tools/clean_flippergotchi_logs.ps1", "Windows helper that removes /ext/apps_data/flippergotchi from the device after logs have been copied."),
    ("experiments/flipper_sd/pull_2026-05-14_0847/", "Current pulled SD-card dataset and derived outputs: app-data logs, JSONL telemetry, summaries, and Wireshark exports."),
    ("vendor/ESP32Marauder/", "Vendored upstream ESP32 Marauder firmware, release binaries, setup headers, assets, and hardware references."),
    ("vendor/flipperzero-firmware/", "Vendored upstream Flipper Zero firmware reference tree."),
    ("vendor/unleashed-firmware/", "Vendored Unleashed firmware reference tree used for Flipper app/build context."),
]


RUNTIME_FLOW_ROWS = [
    ("Boot and allocation", "The app disables expansion, enables OTG power for the Wi-Fi board, opens GUI/storage records, allocates the view dispatcher, view model, mutex, storage logs, module config, dynamic scheduler, and UART link."),
    ("Module selection", "The idle UI cycles first-class modules with left/right. OK starts the selected module; OK while running stops it."),
    ("Start run", "OK resets per-run counters, records the selected module and strategy, opens raw log, telemetry JSONL, module JSONL, and optional window JSONL files under apps_data/flippergotchi, then starts the worker."),
    ("Automation loop", "Auto Agent and Scheduler Benchmark run the default Marauder sequence. Scan stages send scanall/stopscan. Sniff stages ask the dynamic scheduler for a discovered candidate, send channel -s N, wait for settle, start a window, send sniffbeacon, then finish and score the window."),
    ("Single-module run", "AP Scan, Beacon Sniffer, Tracked AP, Active Validation, and Active Deauth Trial dispatch one bounded UART command plan and log module metadata around the run."),
    ("UART receive path", "The serial IRQ pushes bytes into a Furi stream buffer. The UART worker drains chunks and calls the app RX callback."),
    ("Line processing", "The RX callback writes raw bytes to the raw log, assembles newline-terminated text, parses AP/beacon telemetry and optional CSI summary telemetry, updates scheduler observations for AP events, updates the active window, remembers BSSIDs, and writes event JSONL."),
    ("Window finish", "A sniff window is converted into FlipperGotchiDwellWindow, scored with a component breakdown, written to windows_N.jsonl, and used to select the next channel/dwell."),
    ("Stop and cleanup", "Stop sends stopscan, joins the automation thread, closes any active window, syncs/closes logs, frees UART/storage/UI resources, restores OTG state, and re-enables expansion."),
    ("Active modules", "Active modules are first-class module entries. Validation and deauth trials require owned-AP configuration, are operator-started, and are not reachable from Auto Agent scheduling."),
    ("Offline analysis", "The analyzer merges JSONL telemetry and raw Marauder logs into normalized Observation records, channel summaries, AP summaries, aggregate windows, and a recommendation."),
    ("Wireshark export", "The exporter serializes telemetry/analysis records as JSON UDP payloads inside pseudo Ethernet/IPv4 packets, preserving tick-derived timing for Wireshark and pyshark workflows."),
]


C_DATA_STRUCTURE_ROWS = [
    ("FlipperGotchiRunState", "flipper_app/flippergotchi.c", "UI/run state enum: Idle, Running, Stopping, and Error."),
    ("FlipperGotchiModuleKind", "flipper_app/services/module_catalog.h", "First-class module enum for Auto Agent, AP Scan, Beacon Sniffer, Packet Sniffer, Scheduler Benchmark, Tracked AP, Active Validation, Connection Diagnostic, Active Deauth Trial, and Logs/Session."),
    ("FlipperGotchiModuleDescriptor", "flipper_app/services/module_catalog.h", "Static module metadata: names, strategy, UART command, dwell, active RF flag, runnable flag, scheduler/window usage, and allowlist requirement."),
    ("FlipperGotchiModuleConfig", "flipper_app/services/module_catalog.h", "Per-run module config: module kind, strategy, optional target, allowed channel list, dwell/time limits, and allowlist status."),
    ("FlipperGotchiWindowStats", "flipper_app/flippergotchi.c", "Live on-device sniff-window accumulator: active flag, start tick, cycle, dwell, channel, AP counts, split novelty, repeat count, activity counters, RSSI summary, and hashed per-window BSSID memory."),
    ("FlipperGotchiViewModel", "flipper_app/flippergotchi.c", "Locked GUI model: run state, selected/running module, RX counters, telemetry and window counters, scheduler score, cycle, dwell, channel, mode/status strings, log labels, and last-RX preview."),
    ("FlipperGotchiApp", "flipper_app/flippergotchi.c", "Top-level app object: GUI, storage, view handles, mutex, automation thread, UART link, raw, telemetry, window and module logs, scheduler, module config, active window, counters, mode/strategy, line buffer, JSON buffers, and hashed global BSSID memory."),
    ("FlipperGotchiTelemetryKind", "flipper_app/services/telemetry_parser.h", "Telemetry kind enum: unknown, beacon, scan_ap, and csi_summary."),
    ("FlipperGotchiTelemetry", "flipper_app/services/telemetry_parser.h", "Parsed Marauder record: valid flag, kind, channel, RSSI, BSSID string, SSID string, and optional CSI summary fields such as buffer length, amplitude mean/std, noise floor, and first-word-invalid flag."),
    ("FlipperGotchiDwellWindow", "flipper_app/services/channel_scheduler.h", "Completed sniff-window summary passed into the scheduler: channel, dwell_ms, AP counts, split novelty, repeat count, activity counters, and RSSI mean."),
    ("FlipperGotchiScoreBreakdown", "flipper_app/services/channel_scheduler.h", "Per-window score components: yield, novelty, RSSI, exploration, coverage, recent penalty, repeat penalty, and total."),
    ("FlipperGotchiChannelScheduler", "flipper_app/services/channel_scheduler.h", "Dynamic scheduler state: bounded candidate list, per-channel observations, visits, windows, scores, score breakdowns, spent-ms arrays, current/previous channel, decision count, dwell_ms, and choice reason."),
    ("FlipperGotchiAutomationStage", "flipper_app/services/marauder_automation.h", "One automation step: Marauder command string, dwell_ms, and capture_output flag."),
    ("FlipperGotchiStorageLog", "flipper_app/services/storage_log.c", "Opaque storage wrapper: Storage pointer, File pointer, active path buffer, and bytes-written counter."),
    ("FlipperGotchiUartLink", "flipper_app/services/uart_link.c", "Opaque UART wrapper: RX worker thread, stream buffer, serial handle, RX chunk buffer, callback pointer, and callback context."),
    ("FlipperGotchiUartWorkerEvent", "flipper_app/services/uart_link.c", "Worker event bits for stop and RX notifications."),
    ("FlipperGotchiActiveTrialPlan", "flipper_app/services/active_trials.h", "Validated manual owned-network deauth-trial plan: configured channel, capped duration, allowlisted BSSID, channel command, and bounded UART trial command."),
]


PYTHON_DATA_STRUCTURE_ROWS = [
    ("Observation", "tools/analyze_flippergotchi.py", "Normalized telemetry observation from JSONL or raw logs: source, kind, mode, module, strategy, channel, reported channel, RSSI, BSSID, SSID, tick, cycle, active channel, dwell_ms, and optional CSI summary fields."),
    ("RawMetrics", "tools/analyze_flippergotchi.py", "Raw-log side counters: Marauder commands, data-frame line count, AP data-frame counters, and selected-channel counts."),
    ("PacketRecord", "tools/export_wireshark.py", "Pseudo-PCAP packet model: timestamp_ms, source and destination IP, source and destination UDP port, and JSON payload bytes."),
    ("PacketView", "tools/inspect_wireshark.py", "Decoded packet model used by pyshark or fallback reader: source file, frame number, timestamp, IP and UDP addresses, payload, and backend label."),
]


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


def tex_tt(value: Any) -> str:
    return r"\texttt{" + tex_escape(value) + "}"


def tex_path(value: Any) -> str:
    return r"\path{" + str(value).replace("\\", "/") + "}"


def fmt(value: Any, digits: int = 2) -> str:
    if value is None:
        return "--"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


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
        rssi = [float(row.get("rssi_mean") or 0.0) for row in rows if row.get("rssi_mean") is not None]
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
    return ", ".join(parts)


def write_two_column_table(
    lines: list[str],
    rows: list[tuple[str, str]],
    left_heading: str,
    right_heading: str,
    caption: str,
    label: str,
    path_left: bool = False,
) -> None:
    lines.extend(
        [
            r"\begingroup",
            r"\small",
            r"\begin{longtable}{@{}p{0.34\linewidth}@{\hspace{0.02\linewidth}}p{0.61\linewidth}@{}}",
            rf"\caption{{{tex_escape(caption)}}}\label{{{label}}}\\",
            r"\toprule",
            rf"{tex_escape(left_heading)} & {tex_escape(right_heading)} \\",
            r"\midrule",
            r"\endfirsthead",
            r"\toprule",
            rf"{tex_escape(left_heading)} & {tex_escape(right_heading)} \\",
            r"\midrule",
            r"\endhead",
        ]
    )
    for left, right in rows:
        left_cell = tex_path(left) if path_left else tex_tt(left)
        lines.append(f"{left_cell} & {tex_escape(right)} \\\\")
    lines.extend([r"\bottomrule", r"\end{longtable}", r"\endgroup", ""])


def write_three_column_table(
    lines: list[str],
    rows: list[tuple[str, str, str]],
    caption: str,
    label: str,
) -> None:
    lines.extend(
        [
            r"\begingroup",
            r"\small",
            r"\begin{longtable}{@{}p{0.33\linewidth}@{\hspace{0.015\linewidth}}p{0.22\linewidth}@{\hspace{0.015\linewidth}}p{0.38\linewidth}@{}}",
            rf"\caption{{{tex_escape(caption)}}}\label{{{label}}}\\",
            r"\toprule",
            r"Structure & Location & Stored state / role \\",
            r"\midrule",
            r"\endfirsthead",
            r"\toprule",
            r"Structure & Location & Stored state / role \\",
            r"\midrule",
            r"\endhead",
        ]
    )
    for name, location, role in rows:
        lines.append(f"{tex_tt(name)} & {tex_path(location)} & {tex_escape(role)} \\\\")
    lines.extend([r"\bottomrule", r"\end{longtable}", r"\endgroup", ""])


def write_project_structure(lines: list[str]) -> None:
    lines.extend(
        [
            r"\section{Project Organization}",
            (
                "The FlipperGotchi project has three layers: the Flipper external app, "
                "local Python analysis/export tools, and vendored firmware references. "
                "The owned project code is fully enumerated below; the large third-party "
                "vendor trees are included as dependency roots because expanding every "
                "upstream firmware file would drown out the FlipperGotchi architecture."
            ),
            "",
            r"\begin{verbatim}",
            "flippergotchi/",
            "|-- README.md",
            "|-- docs/",
            "|   |-- flippergotchi_v0_5_architecture.md",
            "|   `-- flippergotchi_v0_5_experiments.md",
            "|-- flipper_app/",
            "|   |-- application.fam",
            "|   |-- flippergotchi.c",
            "|   |-- flippergotchi.png",
            "|   `-- services/",
            "|       |-- app_config.h",
            "|       |-- active_trials.c / active_trials.h",
            "|       |-- channel_scheduler.c / channel_scheduler.h",
            "|       |-- marauder_automation.c / marauder_automation.h",
            "|       |-- module_catalog.c / module_catalog.h",
            "|       |-- storage_log.c / storage_log.h",
            "|       |-- telemetry_parser.c / telemetry_parser.h",
            "|       `-- uart_link.c / uart_link.h",
            "|-- tools/",
            "|   |-- analyze_flippergotchi.py",
            "|   |-- export_wireshark.py",
            "|   |-- inspect_wireshark.py",
            "|   |-- pull_flippergotchi_logs.ps1",
            "|   |-- clean_flippergotchi_logs.ps1",
            "|   |-- verify_wireshark_setup.py",
            "|   `-- write_flippergotchi_latex_report.py",
            "|-- experiments/",
            "|   `-- flipper_sd/",
            "|       `-- pull_2026-05-14_0847/",
            "|           |-- flippergotchi/",
            "|           |   |-- logs/",
            "|           |   |-- telemetry/",
            "|           |   `-- windows/",
            "|           |-- long_run_summary.json",
            "|           |-- long_run_report.md",
            "|           `-- wireshark/",
            "|-- docs/",
            "|   `-- flippergotchi_report.*",
            "`-- vendor/",
            "    |-- ESP32Marauder/",
            "    |-- flipperzero-firmware/",
            "    `-- unleashed-firmware/",
            r"\end{verbatim}",
            "",
        ]
    )
    write_two_column_table(
        lines,
        CODE_STRUCTURE_ROWS,
        "Path",
        "Role",
        "Repository code/data structure and responsibilities.",
        "tab:code-structure",
        path_left=True,
    )


def write_runtime_flow(lines: list[str]) -> None:
    lines.extend(
        [
            r"\section{Runtime Flow}",
            (
                "The system starts at the Flipper UI and moves through UART capture, "
                "line parsing, in-memory scheduling, SD-card logging, offline analysis, "
                "and Wireshark export."
            ),
            "",
        ]
    )
    write_two_column_table(
        lines,
        RUNTIME_FLOW_ROWS,
        "Phase",
        "Flow",
        "End-to-end control and data flow.",
        "tab:runtime-flow",
    )


def write_data_structures(lines: list[str]) -> None:
    lines.extend(
        [
            r"\section{In-Memory Data Structures}",
            (
                "These are the concrete C and Python structures that carry state from "
                "the first button press through the final analysis files."
            ),
            "",
            r"\subsection{Flipper C Structures}",
        ]
    )
    write_three_column_table(
        lines,
        C_DATA_STRUCTURE_ROWS,
        "C structs and enums used by the on-device Flipper app.",
        "tab:c-data-structures",
    )
    lines.append(r"\subsection{Python Analysis Structures}")
    write_three_column_table(
        lines,
        PYTHON_DATA_STRUCTURE_ROWS,
        "Python dataclasses used by the local analysis and Wireshark tools.",
        "tab:python-data-structures",
    )


def write_file_data_schemas(lines: list[str]) -> None:
    lines.extend(
        [
            r"\section{On-Disk Data Structures}",
            (
                "The app writes four primary on-device products: raw UART text, "
                "event telemetry JSONL, dwell-window JSONL, and module/session JSONL. The tools then build "
                "summary JSON, Markdown, TSV, and pseudo-PCAP views from those records."
            ),
            "",
            r"\subsection{SD-Card Layout}",
            r"\begin{verbatim}",
            "/ext/apps_data/flippergotchi/",
            "|-- logs/session_N.log        raw Marauder UART text",
            "|-- telemetry/session_N.jsonl parsed AP/beacon event JSONL",
            "|-- windows/windows_N.jsonl   completed sniff dwell-window JSONL",
            "`-- modules/module_N.jsonl    module start/stop and active-trial JSONL",
            r"\end{verbatim}",
            "",
            r"\subsection{Telemetry Event JSONL}",
            r"\begin{verbatim}",
            '{"type":"event","kind":"beacon|scan_ap|csi_summary","tick":uint32,',
            ' "cycle":uint32,"module":"Auto Agent|...","strategy":"name",',
            ' "stage":"scanall|sniffbeacon|...","active_channel":uint8,',
            ' "reported_channel":int,"channel":int,"channel_mismatch":bool,"rssi":int,',
            ' "bssid":"aa:bb:cc:dd:ee:ff","ssid":"name","dwell_ms":uint32,',
            ' "csi_len":int,"csi_amp_mean_x100":int,"csi_amp_std_x100":int,',
            ' "noise_floor":int,"first_word_invalid":bool}',
            r"\end{verbatim}",
            "",
            r"\subsection{On-Device Window JSONL}",
            r"\begin{verbatim}",
            '{"type":"window","tick":uint32,"cycle":uint32,"module":"name",',
            ' "strategy":"name","mode":"sniff","ch":uint8,"active_channel":uint8,',
            ' "dwell_s":uint32,"aps_seen":uint16,"new_aps":uint16,',
            ' "new_in_window":uint16,"new_in_session":uint16,"known_repeat":uint16,',
            ' "beacons":uint16,"probes":uint16,"data_frames":uint16,"eapol":uint16,',
            ' "rssi_mean":int,"rssi_min":int,"rssi_max":int,',
            ' "score_*_x100":uint32,"penalty_*_x100":uint32,',
            ' "score":float,"score_x100":uint32,"reason":"text","choice_reason":"text"}',
            r"\end{verbatim}",
            "",
            r"\subsection{Module JSONL}",
            r"\begin{verbatim}",
            '{"type":"module","phase":"start|stop","tick":uint32,"cycle":uint32,',
            ' "module":"name","strategy":"name","active_rf":bool,',
            ' "runnable":bool,"requires_allowlist":bool,"allowlist_ok":bool,',
            ' "raw_log":"path","telemetry_log":"path","windows_log":"path"}',
            r"\end{verbatim}",
            "",
            r"\subsection{Offline Summary JSON}",
            r"\begin{verbatim}",
            "{",
            '  "input": {"telemetry_files": [], "raw_files": [],',
            '            "malformed_jsonl_lines": int},',
            '  "totals": {"telemetry_events": int, "raw_ap_observations": int,',
            '             "unique_aps": int, "raw_data_frames": int,',
            '             "csi_events": int, "csi_channels": int,',
            '             "commands": {}, "selected_channels": {},',
            '             "tick_start": int|null, "tick_end": int|null},',
            '  "channels": [channel_summary],',
            '  "csi_channels": [csi_channel_summary],',
            '  "top_aps_by_observations": [ap_summary],',
            '  "windows": [analysis_window],',
            '  "recommendation": {"next_channel": int, "dwell_s": int,',
            '                     "reason": "text"}',
            "}",
            r"\end{verbatim}",
            "",
            r"\subsection{Wireshark Pseudo-PCAP Mapping}",
            r"\begin{itemize}",
            r"\item UDP 57770: telemetry event records from \path{telemetry_events.pcap}.",
            r"\item UDP 57771: on-device and offline window records from \path{analysis_windows.pcap}.",
            r"\item UDP 57772: channel-summary records from \path{channel_summary.pcap}.",
            r"\item UDP 57773: AP-summary records from \path{top_aps.pcap}.",
            r"\item Source IP format: \path{10.70.<channel>.<stream-host>}; each UDP payload is one JSON record.",
            r"\end{itemize}",
            "",
        ]
    )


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


def build_report(
    pull_root: Path,
    full_summary: dict[str, Any],
    long_summary: dict[str, Any],
    device_windows: list[dict[str, Any]],
) -> str:
    totals = long_summary["totals"]
    recommendation = long_summary["recommendation"]
    full_totals = full_summary["totals"]
    device_window_summary = summarize_device_windows(device_windows)
    try:
        pull_label = pull_root.relative_to(Path.cwd()).as_posix()
    except ValueError:
        pull_label = pull_root.name

    lines: list[str] = [
        r"\documentclass[11pt]{article}",
        r"\usepackage[margin=1in]{geometry}",
        r"\usepackage{booktabs}",
        r"\usepackage{longtable}",
        r"\usepackage{array}",
        r"\usepackage{hyperref}",
        r"\usepackage{xcolor}",
        r"\usepackage{enumitem}",
        r"\setlist{nosep}",
        r"\title{FlipperGotchi Modular UART Architecture and Telemetry Report}",
        r"\author{FlipperGotchi learning build}",
        r"\date{2026-05-14}",
        r"\begin{document}",
        r"\maketitle",
        "",
    ]

    write_project_structure(lines)
    write_runtime_flow(lines)
    write_data_structures(lines)
    write_file_data_schemas(lines)

    lines.extend(
        [
        r"\section{Capture and Analysis Workflow}",
        (
            "This report documents a FlipperGotchi learning run copied from "
            f"\\path{{{pull_label}}}. The app sends "
            "Marauder UART commands, receives text output, writes raw UART logs, writes "
            "per-event JSONL telemetry, writes compact on-device dwell-window JSONL records, "
            "and in v0.5 records module/session metadata."
        ),
        "",
        r"\begin{enumerate}",
        (
            "\\item The Flipper app was run in automation mode. It alternated "
            "\\texttt{scanall} sweeps with multiple \\texttt{channel -s <n>} / "
            "\\texttt{sniffbeacon} dwell windows."
        ),
        (
            "\\item The Flipper SD app-data folder was copied to the workstation."
        ),
        (
            "\\item The current long run was separated from earlier sessions on the SD card "
            "by focusing the main analysis on \\texttt{session\\_3.log}, "
            "\\texttt{session\\_3.jsonl}, and \\texttt{windows\\_0.jsonl}."
        ),
        (
            "\\item Raw Marauder text and event telemetry were analyzed with the local "
            "Python analyzer to produce channel, AP, dwell, "
            "RSSI, and scheduler summaries."
        ),
        (
            "\\item The telemetry was exported into Wireshark-openable pseudo-PCAP files. "
            "These files wrap JSON records as Ethernet/IP/UDP packets so that Wireshark, "
            "tshark, and pyshark can filter and inspect them."
        ),
        (
            "\\item This LaTeX report and PDF were generated from the machine-readable "
            "analysis outputs."
        ),
        r"\end{enumerate}",
        "",
        r"\section{Generated Artifacts}",
        r"\begin{itemize}",
        r"\item Raw UART logs: \path{flippergotchi/logs/*.log}.",
        r"\item Main long-run raw log: \path{flippergotchi/logs/session_3.log}.",
        r"\item Event telemetry: \path{flippergotchi/telemetry/session_3.jsonl}.",
        r"\item On-device dwell windows: \path{flippergotchi/windows/windows_0.jsonl}.",
        r"\item Module/session records: \path{flippergotchi/modules/module_N.jsonl}.",
        r"\item Offline long-run summary: \path{long_run_summary.json}.",
        r"\item Offline long-run Markdown report: \path{long_run_report.md}.",
        rf"\item Canonical LaTeX report: \path{{docs/{CANONICAL_REPORT_BASENAME}.tex}} and \path{{docs/{CANONICAL_REPORT_BASENAME}.pdf}}.",
        r"\item Wireshark pseudo-PCAP export: \path{wireshark/}.",
        r"\end{itemize}",
        "",
        r"\section{Long-Run Results Summary}",
        (
            "The capture is telemetry exported from the Flipper app and Marauder text output; "
            "the generated Wireshark files are Ethernet/IP/UDP pseudo-packets carrying JSON payloads, "
            "not raw 802.11 monitor-mode frames."
        ),
        "",
        r"\begin{itemize}",
        f"\\item Long-run telemetry events: \\textbf{{{totals['telemetry_events']}}}.",
        f"\\item Unique AP/BSSID identifiers in the long-run analysis: \\textbf{{{totals['unique_aps']}}}.",
        f"\\item Estimated timed span: \\textbf{{{duration_minutes(long_summary):.1f} minutes}}.",
        (
            f"\\item Passive commands observed: scanall={totals['commands'].get('scanall', 0)}, "
            f"sniffbeacon={totals['commands'].get('sniffbeacon', 0)}, "
            f"channel={totals['commands'].get('channel', 0)}, "
            f"stopscan={totals['commands'].get('stopscan', 0)}."
        ),
        (
            f"\\item CSI summary records: \\textbf{{{totals.get('csi_events', 0)}}} across "
            f"\\textbf{{{totals.get('csi_channels', 0)}}} channels; "
            f"\\textbf{{{totals.get('csi_first_word_invalid_events', 0)}}} marked first-word-invalid."
        ),
        f"\\item On-device dwell-window records: \\textbf{{{len(device_windows)}}}.",
        (
            f"\\item Full SD pull also contains earlier sessions: {full_totals['telemetry_events']} "
            f"total event records and {full_totals['unique_aps']} total AP/BSSID identifiers."
        ),
        r"\end{itemize}",
        "",
        r"\section{Channel-Level Findings}",
        (
            "Channel 1 remains the dominant beacon source, but channel 6 is now clearly "
            "a second high-value channel rather than just a scan-only candidate. "
            "Channel 11 is useful but much lower yield than channels 1 and 6 in this run."
        ),
        "",
        ]
    )

    write_channel_table(lines, long_summary["channels"])

    if long_summary.get("csi_channels"):
        lines.extend(
            [
                r"\section{CSI Summary Readiness}",
                (
                    "When the ESP32 firmware emits compact CSI summary lines instead of raw CSI buffers, "
                    "the Flipper app and offline tools can store and group them separately from AP-mapping telemetry. "
                    "This keeps beacon/AP scheduler statistics stable while still preserving CSI-derived RSSI, "
                    "amplitude summary, buffer length, and first-word-invalid status."
                ),
                "",
            ]
        )
        write_csi_table(lines, long_summary["csi_channels"])

    lines.extend(
        [
            r"\section{On-Device Dwell Windows}",
            (
                "The on-device window log confirms that the app no longer stayed on one channel. "
                "It produced multiple dwell windows across the channels discovered in this run. "
                "This is the correct shape for the scan/sniff/scheduler loop: scanall provides the "
                "coarse map, then short sniff windows provide per-channel yield estimates."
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
                f"\\textbf{{{recommendation['next_channel']}}} for about "
                f"\\textbf{{{recommendation['dwell_s']}}} seconds."
            ),
            f"\\item Recommendation reason: {tex_escape(recommendation['reason'])}.",
            f"\\item Channel selections observed in the raw command stream: {tex_escape(selected_channel_string(long_summary))}.",
            (
                "\\item The scheduler is still beacon-heavy. This is acceptable for the current passive AP-mapping stage, "
                "but client/probe/EAPOL behavior is not yet represented strongly in the reward."
            ),
            r"\end{itemize}",
            "",
            r"\section{Top AP Observations}",
        ]
    )
    write_ap_table(lines, long_summary["top_aps_by_observations"])

    lines.extend(
        [
            r"\section{Limitations}",
            r"\begin{itemize}",
            (
                "\\item The Wireshark files are pseudo-PCAP telemetry containers. "
                "They are useful for filtering, stream-following, and plotting JSON records, "
                "but they are not raw Wi-Fi frames."
            ),
            (
                "\\item Probe, EAPOL, and client dynamics remain mostly absent in this dataset. "
                "The current evidence is strongest for AP distribution, beacon activity, channel dwell, and RSSI."
            ),
            (
                "\\item Legacy logs only have a single \\texttt{new\\_aps} counter. "
                "The v0.5 app splits novelty into \\texttt{new\\_in\\_window}, "
                "\\texttt{new\\_in\\_session}, and \\texttt{known\\_repeat} using hashed BSSID memory."
            ),
            (
                "\\item Active modules are separate first-class modules in v0.5. They are not invoked by "
                "\\texttt{Auto Agent} and require explicit owned-AP configuration where applicable."
            ),
            r"\end{itemize}",
            "",
            r"\section{Next Experiment}",
            r"\begin{enumerate}",
            r"\item Run the v0.5 module sequence after clearing or isolating old SD sessions.",
            r"\item Start with AP Scan, then Beacon Sniffer, then Auto Agent or Scheduler Benchmark.",
            r"\item Confirm module/session records exist for every run.",
            r"\item Compare on-device windows against offline windows and tune score component weights.",
            r"\item Use Active Validation and Active Deauth Trial only as separate owned-network modules.",
            r"\end{enumerate}",
            "",
            r"\end{document}",
            "",
        ]
    )

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pull_root", type=Path)
    parser.add_argument("--full-summary", type=Path, required=True)
    parser.add_argument("--long-summary", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--keep-legacy",
        action="store_true",
        help="Keep old flippergotchi_long_run_report.* and flippergotchi_architecture_telemetry_report.* files",
    )
    args = parser.parse_args()

    pull_root = args.pull_root.resolve()
    app_dir = pull_root / "flippergotchi"
    full_summary = load_json(args.full_summary)
    long_summary = load_json(args.long_summary)
    device_windows = load_device_windows(app_dir)
    out_path = args.out or (CANONICAL_REPORT_DIR / f"{CANONICAL_REPORT_BASENAME}.tex")

    report = build_report(pull_root, full_summary, long_summary, device_windows)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    if not args.keep_legacy:
        cleanup_legacy_reports(out_path)
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
