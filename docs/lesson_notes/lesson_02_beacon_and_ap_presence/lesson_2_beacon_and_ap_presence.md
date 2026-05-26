# Lesson 2 Note - Beacon And AP Presence

## Theory Focus

- A beacon frame is the periodic AP advertisement that makes passive AP discovery possible.
- Passive sniffing does not require joining the network.
- `channel dwell` is the bounded time the observer spends listening on one RF channel.
- `new_in_window`, `new_in_session`, and `known_repeat` separate novelty from repetition.

## Core Action

- `Beacon Sniffer`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_02_beacon_and_ap_presence/data/`

Primary retained run:

- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/`
  - `run_info.json`
  - `flippergotchi/logs/session_114.log`
  - `flippergotchi/telemetry/session_114.jsonl`
  - `flippergotchi/windows/windows_28.jsonl`
  - `flippergotchi/modules/module_108.jsonl`

Supporting retained runs:

- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/`
  - `flippergotchi/windows/windows_20.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/`
  - `flippergotchi/windows/windows_31.jsonl`

## Latest Live Refresh Status (2026-05-25)

Rejected fresh attempt:

- `experiments/flipper_sd/supplemental/refresh_2026-05-25/rejected/devrun_2026-05-25_174235_Beacon/`

Why this refresh is rejected:

- the raw log shows bootstrap `scanall` traffic only
- the action never reached a visible `sniffbeacon` dwell in the captured raw log
- `flippergotchi/telemetry/session_3.jsonl` is zero bytes
- `flippergotchi/windows/windows_0.jsonl` is zero bytes

So the May 25 Beacon launch is kept for debugging traceability only and is **not** used as lesson
evidence. This lesson continues to rely on the validated retained May 23 beacon windows.

## Actual Retained Observations

- The retained manual `Beacon Sniffer` run proves a real cold-start dwell window on channel `1`.
- The manual retained window on channel `1` recorded:
  - `dwell_s = 5`
  - `beacons = 84`
  - `aps_seen = 23`
  - `new_in_window = 23`
  - `new_in_session = 3`
  - `known_repeat = 81`
  - `score = 24.99`
- The retained `Bench` and `Auto` windows show why beacon-rich channels get revisited: channels `1` and `11` are both strong in the retained data, while channel `3` is noticeably weaker in the `Auto` run.
- This is the right lesson for reading `beacons`, `aps_seen`, `new_in_window`, `new_in_session`, `known_repeat`, and score.

## Data Figures

### Beacon Yield Comparison

```mermaid
xychart-beta
    title "Beacon Yield Across Retained Dwell Windows"
    x-axis ["Manual ch1", "Bench ch11", "Bench ch1", "Auto ch1", "Auto ch11", "Auto ch3"]
    y-axis "beacons" 0 --> 520
    bar [84, 499, 423, 277, 215, 77]
```

### Novelty Versus Repetition In Manual Beacon Window

```mermaid
xychart-beta
    title "Manual Beacon Window Novelty Versus Repeat"
    x-axis ["new_in_window", "new_in_session", "known_repeat"]
    y-axis "count" 0 --> 90
    bar [23, 3, 81]
```

### Manual Beacon Window

| Channel | Dwell s | Beacons | APs Seen | New In Window | New In Session | Known Repeat | RSSI Mean | Score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 5 | 84 | 23 | 23 | 3 | 81 | -69 | 24.99 |

### Benchmark And Auto Dwell Comparison

| Run | Channel | Dwell s | Beacons | APs Seen | New In Session | Known Repeat | Score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `Bench` | 11 | 5 | 499 | 21 | 1 | 498 | 98.25 |
| `Bench` | 1 | 5 | 423 | 31 | 10 | 413 | 91.27 |
| `Auto` | 1 | 5 | 277 | 30 | 8 | 269 | 63.82 |
| `Auto` | 11 | 5 | 215 | 16 | 0 | 215 | 45.45 |
| `Auto` | 3 | 5 | 77 | 3 | 0 | 77 | 17.50 |

### What The Numbers Mean

- `beacons` is the gross AP advertisement volume in that dwell.
- `aps_seen` is how many AP identities were seen in that window.
- `new_in_window` can still be high even when `new_in_session` is low.
- `known_repeat` grows quickly on channels that stay informative but repetitive.

## Suggested Reading Order

1. `docs/lesson_notes/lesson_02_beacon_and_ap_presence/data/README.md`
2. `windows_28.jsonl`
3. `session_114.log`
4. `windows_20.jsonl`
5. `windows_31.jsonl`
6. `module_108.jsonl`
7. `docs/lesson_notes/lesson_02_beacon_and_ap_presence/lesson_2_beacon_and_ap_presence_worked_sheet.md`

## What This Lesson Can Answer

- Why can APs be seen passively?
- What does a beacon dwell window actually count?
- Which channels are beacon-dominant in the retained data?

## What This Lesson Cannot Answer Yet

- packet composition
- client behavior
- router-session state
- CSI interpretation

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_02_beacon_and_ap_presence/lesson_2_beacon_and_ap_presence_worked_sheet.md`
