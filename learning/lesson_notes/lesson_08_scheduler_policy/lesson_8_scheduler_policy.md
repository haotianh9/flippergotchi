# Lesson 8 Note - Scheduler And Auto Agent

## Theory Focus

- The ESP32 can only listen on one channel at a time.
- `exploration vs exploitation` is the main scheduling tension.
- `policy_reason` is the explanation layer for why one action or channel was selected next.
- Auto behavior should be understood as a planner over first-class actions, not as a hidden mode.

## Core Actions

- `Scheduler Benchmark`
- `Auto Agent`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_08_scheduler_policy/data/`

Primary retained runs:

- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/`
  - `run_info.json`
  - `flippergotchi/logs/session_81.log`
  - `flippergotchi/telemetry/session_81.jsonl`
  - `flippergotchi/windows/windows_20.jsonl`
  - `flippergotchi/modules/module_75.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/`
  - `run_info.json`
  - `flippergotchi/logs/session_118.log`
  - `flippergotchi/telemetry/session_118.jsonl`
  - `flippergotchi/windows/windows_31.jsonl`
  - `flippergotchi/modules/module_112.jsonl`

## Actual Retained Observations

- The retained `Bench` run is the passive-only scheduler view:
  - action trace: `AP Scan -> Beacon Sniffer -> Beacon Sniffer -> Passive CSI Summary`
  - cycle reasons include:
    - `bootstrap: no channel candidates`
    - `benchmark: scheduler beacon dwell`
    - `csi: periodic passive CSI summary on discovered channels`
- The retained `Auto` run is the integrated policy loop:
  - action trace: `AP Scan -> Beacon Sniffer -> Beacon Sniffer -> Passive CSI Summary -> Beacon Sniffer`
  - cycle reasons include:
    - `bootstrap: no channel candidates`
    - `baseline: scheduler-driven passive observation`
    - `csi: periodic passive CSI summary on discovered channels`
- The retained benchmark windows show a two-channel passive comparison:
  - channel `1`: `423` beacons, score `91.27`
  - channel `11`: `499` beacons, score `98.25`
- The retained bounded auto run stayed passive:
  - channel `1`: `277` beacons, score `63.82`
  - channel `11`: `215` beacons, score `45.45`
  - channel `3`: `77` beacons, score `17.50`
- That is an important honest teaching point:
  - the current retained auto sample proves the planner loop and its policy reasons
  - it does **not** prove router escalation inside this specific bounded auto run
  - router-capable behavior is proven separately by `RLink` and `CSIRSum`
- The current retained evidence is still beacon-heavy, which is why packet counters remain a future reward-tuning priority.

## Data Figures

### Channel Yield In Retained Bench And Auto Runs

```mermaid
xychart-beta
    title "Retained Beacon Yield By Run And Channel"
    x-axis ["Bench ch1", "Bench ch11", "Auto ch1", "Auto ch11", "Auto ch3"]
    y-axis "beacons" 0 --> 520
    bar [423, 499, 277, 215, 77]
```

### Action Trace Pattern

```mermaid
flowchart LR
    A1[Bench: AP Scan] --> A2[Beacon Sniffer]
    A2 --> A3[Beacon Sniffer]
    A3 --> A4[Passive CSI Summary]

    B1[Auto: AP Scan] --> B2[Beacon Sniffer]
    B2 --> B3[Beacon Sniffer]
    B3 --> B4[Passive CSI Summary]
    B4 --> B5[Beacon Sniffer]
```

### Action Trace Comparison

| Run | Cycle Trace |
| --- | --- |
| `Bench` | `AP Scan -> Beacon Sniffer -> Beacon Sniffer -> Passive CSI Summary` |
| `Auto` | `AP Scan -> Beacon Sniffer -> Beacon Sniffer -> Passive CSI Summary -> Beacon Sniffer` |

### Window Distribution Comparison

| Run | Channel | Windows | Beacon Sum | Last Window Score |
| --- | ---: | ---: | ---: | ---: |
| `Bench` | 1 | 1 | 423 | 91.27 |
| `Bench` | 11 | 1 | 499 | 98.25 |
| `Auto` | 1 | 1 | 277 | 63.82 |
| `Auto` | 11 | 1 | 215 | 45.45 |
| `Auto` | 3 | 1 | 77 | 17.50 |

### What The Retained Auto Run Proves

- It proves that the system is not a fixed round-robin script.
- It proves that policy reasons are recorded per cycle.
- It proves that passive CSI can be inserted as a periodic action in the middle of a passive discovery loop.
- It does **not** prove that every bounded auto run will always escalate to router sensing or active actions.

## Suggested Reading Order

1. `docs/lesson_notes/lesson_08_scheduler_policy/data/README.md`
2. `module_75.jsonl`
3. `windows_20.jsonl`
4. `module_112.jsonl`
5. `windows_31.jsonl`
6. `session_118.log`
7. `docs/lesson_notes/lesson_08_scheduler_policy/lesson_8_scheduler_policy_worked_sheet.md`

## What This Lesson Can Answer

- Why does the system need a scheduler?
- What does the current reward function emphasize?
- How does the system move from discovery into CSI-capable behavior?

## What This Lesson Cannot Answer Yet

- a universally optimal scheduler
- full future signal integration after reward redesign
- guaranteed router escalation inside every short auto run

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_08_scheduler_policy/lesson_8_scheduler_policy_worked_sheet.md`
