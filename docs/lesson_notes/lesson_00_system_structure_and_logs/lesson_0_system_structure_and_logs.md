# Lesson 0 Note - System Structure And Log Flow

## Theory Focus

- The Flipper app is the orchestration layer.
- The ESP32 firmware is the command receiver and RF sensing side.
- UART is the live control and raw text transport.
- `logs/session_N.log` keeps the raw Marauder UART stream.
- `telemetry/session_N.jsonl` keeps parsed structured events.
- `windows/windows_N.jsonl` keeps dwell-window summaries and scheduler scores.
- `modules/module_N.jsonl` keeps action/session metadata.
- The offline analyzer and pseudo-PCAP exporter are host-side views over those retained files.

## Core Tools

- `tools/analyze_flippergotchi.py`
- `tools/export_wireshark.py`
- `tools/inspect_wireshark.py`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_00_system_structure_and_logs/data/`

Primary retained run:

- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/`
  - `run_info.json`
  - `flippergotchi/start_debug.txt`
  - `flippergotchi/logs/session_118.log`
  - `flippergotchi/telemetry/session_118.jsonl`
  - `flippergotchi/windows/windows_31.jsonl`
  - `flippergotchi/modules/module_112.jsonl`

Supporting retained run:

- `experiments/flipper_sd/devrun_2026-05-23_200337_APScan/`
  - `flippergotchi/logs/session_105.log`
  - `flippergotchi/telemetry/session_105.jsonl`
  - `flippergotchi/modules/module_99.jsonl`

## Actual Retained Observations

- The retained `Auto Agent` run is the best single example of the full on-device data path because it writes all four output families: raw log, telemetry, windows, and module metadata.
- `session_118.log` shows the raw UART control stream.
- `session_118.jsonl` shows the same run after parsing into structured records.
- `windows_31.jsonl` shows how scheduler windows are stored separately from per-event telemetry.
- `module_112.jsonl` shows action boundaries and policy-level metadata.
- The retained set keeps source JSONL and raw logs. Pseudo-PCAP files are rebuilt on demand from those retained sources instead of being stored as the primary artifact.

## Data Figures

### Stored Artifact Volume In One Retained Auto Run

```mermaid
xychart-beta
    title "Retained Auto Run Artifact Counts"
    x-axis ["raw log", "telemetry", "windows", "modules"]
    y-axis "line / record count" 0 --> 800
    bar [764, 659, 3, 7]
```

### Pipeline View

```mermaid
flowchart LR
    A[Flipper app] --> B[UART text stream]
    B --> C[raw log<br/>session_118.log]
    B --> D[parsed telemetry<br/>session_118.jsonl]
    D --> E[dwell windows<br/>windows_31.jsonl]
    D --> F[action metadata<br/>module_112.jsonl]
    D --> G[host analyzers]
    G --> H[pseudo-PCAP export]
```

## Suggested Reading Order

1. `run_info.json`
2. `docs/lesson_notes/lesson_00_system_structure_and_logs/data/auto_primary/`
3. `module_112.jsonl`
4. `session_118.log`
5. `session_118.jsonl`
6. `windows_31.jsonl`
7. `tools/export_wireshark.py`
8. `docs/lesson_notes/lesson_00_system_structure_and_logs/lesson_0_system_structure_and_logs_worked_sheet.md`

## What This Lesson Can Answer

- What does the current system write on the Flipper SD card?
- Why are raw log, telemetry JSONL, windows JSONL, and module JSONL separate?
- Where does host-side analysis start?

## What This Lesson Cannot Answer Yet

- AP identity details
- packet-type interpretation
- CSI interpretation
- router-session semantics

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_00_system_structure_and_logs/lesson_0_system_structure_and_logs_worked_sheet.md`
