# Lesson 12 Note - Controlled Deauth Lab

## Theory Focus

- Deauth is a management action, not a passive sensing signal.
- In this course it exists only as a controlled owned-network lab.
- It must stay manual, bounded, allowlisted, and separately logged.

## Core Action

- `Active Deauth Trial`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_12_controlled_deauth_lab/data/`

Primary retained run:

- `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth/`
  - `run_info.json`
  - `flippergotchi/logs/session_79.log`
  - `flippergotchi/telemetry/session_79.jsonl`
  - `flippergotchi/modules/module_73.jsonl`

## Actual Retained Observations

- The retained run proves a bounded owned-network deauth path, not a free-running default behavior.
- `module_73.jsonl` records the control phases explicitly:
  - `armed`
  - `start`
  - `complete`
- The retained trial metadata shows:
  - channel `1`
  - trial duration `1000 ms`
  - BSSID `<redacted-bssid>`
- The raw log confirms the exact bounded command path:
  - `channel -s 1`
  - `attack -t deauth -s <redacted-bssid> -d ff:ff:ff:ff:ff:ff`
  - `stopscan`
- The important project lesson is not "how to deauth." It is:
  - this action is separate
  - this action is manual
  - this action is allowlist-gated
  - this action is time-bounded
  - this action is auditable

## Data Figures

### Deauth Lab Timeline

```mermaid
flowchart LR
    A[armed<br/>operator started] --> B[start<br/>bounded 1000 ms trial]
    B --> C[complete<br/>time limit reached]
```

### Deauth Trial Phase Trace

| Phase | Meaning | Retained Value |
| --- | --- | --- |
| `armed` | operator explicitly started the lab | yes |
| `start` | bounded deauth trial began | `trial_ms = 1000` |
| `complete` | trial stopped by time cap | `time limit reached` |

## Suggested Reading Order

1. `docs/lesson_notes/lesson_12_controlled_deauth_lab/data/README.md`
2. `module_73.jsonl`
3. `session_79.log`
4. `session_79.jsonl`
5. `run_info.json`
6. `docs/lesson_notes/lesson_12_controlled_deauth_lab/lesson_12_controlled_deauth_lab_worked_sheet.md`

## What This Lesson Can Answer

- What is the role of deauth in this project?
- Why must the deauth lab stay manual and bounded?
- What evidence shows that the current path is controlled and audited?

## What This Lesson Cannot Answer Yet

- general-purpose deauth experimentation outside owned hardware
- default auto-loop behavior, because this action is explicitly outside that boundary
- any justification for removing the current manual/allowlist guardrails

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_12_controlled_deauth_lab/lesson_12_controlled_deauth_lab_worked_sheet.md`
