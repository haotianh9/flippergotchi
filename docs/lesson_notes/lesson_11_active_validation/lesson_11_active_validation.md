# Lesson 11 Note - Active Validation

## Theory Focus

- `ground truth` means checking whether a passive belief matches a targeted observation.
- Active behavior must stay bounded, allowlisted, and auditable.
- In this project, active validation is more important pedagogically than deauth.

## Core Action

- `Active Validation`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_11_active_validation/data/`

Primary retained run:

- `experiments/flipper_sd/devrun_2026-05-23_180047_Validate/`
  - `run_info.json`
  - `flippergotchi/logs/session_86.log`
  - `flippergotchi/telemetry/session_86.jsonl`
  - `flippergotchi/modules/module_80.jsonl`

## Actual Retained Observations

- The retained validation run is a distinct owned-target preflight, not a relabeled passive scan.
- `module_80.jsonl` records the validation phases explicitly:
  - `armed`
  - `start`
  - `observed`
- The retained target was:
  - SSID `<redacted-target>`
  - BSSID `<redacted-bssid>`
  - channel `1`
- The retained observed target RSSI was `-47 dBm`.
- The raw log confirms the bounded workflow:
  - `channel -s 1`
  - `sniffbeacon`
  - repeated sightings of the owned target
  - bounded stop
- The retained telemetry file is still large because it keeps the observed passive beacon stream during the validation dwell, but the module file is the cleanest audit record.
- This is the current-hardware ground-truth lesson for checking passive assumptions against an owned target.

## Data Figures

### Validation Phase Timeline

```mermaid
flowchart LR
    A[armed<br/>owned target staged] --> B[start<br/>sniffbeacon dwell]
    B --> C[observed<br/>target seen at -47 dBm]
```

### Validation Phase Trace

| Phase | Meaning | Retained Value |
| --- | --- | --- |
| `armed` | validation target staged | owned target preflight |
| `start` | bounded validation dwell started | `sniffbeacon` |
| `observed` | target actually seen | `observed_rssi = -47` |

### Why This Matters

- Passive discovery can suggest that an AP is present.
- Active validation checks that belief on a chosen channel and chosen target.
- The point is not aggression. The point is auditability and ground truth.

## Suggested Reading Order

1. `docs/lesson_notes/lesson_11_active_validation/data/README.md`
2. `module_80.jsonl`
3. `session_86.log`
4. `session_86.jsonl`
5. `run_info.json`
6. `docs/lesson_notes/lesson_11_active_validation/lesson_11_active_validation_worked_sheet.md`

## What This Lesson Can Answer

- How is an owned-network target checked actively after passive observation?
- What metadata makes active validation auditable?
- Why is active validation the right bridge between passive sensing and controlled active behavior?

## What This Lesson Cannot Answer Yet

- unrestricted active experimentation
- offensive workflow design outside allowlisted conditions
- generalized validation over arbitrary third-party targets

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_11_active_validation/lesson_11_active_validation_worked_sheet.md`
