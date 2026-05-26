# Lesson 7 Note - CSI

## Theory Focus

- CSI is richer than scalar RSSI because it captures channel-state structure rather than only one signal-strength value.
- `OFDM`, multipath, `noise_floor`, and `first_word_invalid` matter for interpretation.
- Passive CSI and router CSI are collected in different contexts.
- `CSI_SUM` is the compact structured form; `CSI_DATA` is the raw retained form.

## Core Actions

- `Passive CSI Summary`
- `Passive CSI Raw`
- `Router CSI Summary`
- `Router CSI Raw`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_07_csi/data/`

Passive retained runs:

- `experiments/flipper_sd/devrun_2026-05-23_200435_CSIPSum/`
  - `flippergotchi/logs/session_107.log`
  - `flippergotchi/telemetry/session_107.jsonl`
  - `flippergotchi/modules/module_101.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_200535_CSIPRaw/`
  - `flippergotchi/logs/session_109.log`
  - `flippergotchi/modules/module_103.jsonl`

Router retained runs:

- `experiments/flipper_sd/devrun_2026-05-23_200502_CSIRSum/`
  - `flippergotchi/logs/session_108.log`
  - `flippergotchi/telemetry/session_108.jsonl`
  - `flippergotchi/modules/module_102.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_205324_CSIRRaw/`
  - `flippergotchi/logs/session_117.log`
  - `flippergotchi/modules/module_111.jsonl`

## Latest Live Refresh (2026-05-25)

Accepted fresh comparison run:

- `experiments/flipper_sd/supplemental/refresh_2026-05-25/accepted/devrun_2026-05-25_174330_CSIPSum/`
  - `run_info.json`
  - `flippergotchi/logs/session_5.log`
  - `flippergotchi/telemetry/session_5.jsonl`
  - `flippergotchi/modules/module_5.jsonl`

Why this refresh is accepted:

- it produced `14` structured `csi_summary` records
- all `14` rows reported `SRC: passive`
- all `14` rows stayed on channel `6`
- the fresh run saw `5` distinct BSSIDs
- RSSI ranged from `-82` to `-33 dBm`
- `13` rows used `csi_len = 128`, and `1` row used `csi_len = 256`

This makes the May 25 run a valid fresh confirmation that passive CSI summary is still working on
the current hardware path, even though the retained May 23 run remains the canonical validation
baseline.

## Actual Accepted Observations

- `session_107.jsonl` proves passive `CSI_SUM` on the Flipper path:
  - `5` structured passive `csi_summary` records
  - `SRC: passive`
  - record lengths of `128` and `256`
  - RSSI values from `-32` to `-79 dBm`
- `session_108.jsonl` proves router-linked `CSI_SUM`:
  - `4` structured router `csi_summary` records
  - `SRC: router`
  - all four retained samples from `BSSID <redacted-bssid>`
  - stable `csi_len = 384`
  - repeated `RSSI = -34 dBm`
  - plus `27` auxiliary router lifecycle records in the same run
- `session_109.log` preserves passive raw `CSI_DATA,...` records in raw logs only.
- `session_117.log` preserves router raw `CSI_DATA,...` records while structured telemetry stays focused on summary and router state.
- The accepted May 25 live refresh strengthens the passive side of this lesson:
  - it more than doubled the passive-summary record count compared with the retained May 23 sample
  - it confirmed that passive CSI summary is still emitting structured data on the current setup
  - it showed that the passive path can still observe multiple nearby BSSIDs in one short dwell
- The retained data supports the practical intuition you want from this lesson:
  - passive CSI sees whatever nearby frames satisfy the passive capture path
  - router CSI is tied to a controlled station session and is much more stable in source identity
  - summary and raw are different products, not two views of the same file

## Data Figures

### Summary Sample Counts

```mermaid
xychart-beta
    title "CSI Summary Record Counts"
    x-axis ["Passive retained", "Router retained", "Passive live refresh"]
    y-axis "records" 0 --> 16
    bar [5, 4, 14]
```

### Example Structured CSI Lengths

```mermaid
xychart-beta
    title "Example CSI Lengths"
    x-axis ["Passive A", "Passive B", "Router A", "Router B"]
    y-axis "csi_len" 0 --> 400
    bar [128, 256, 384, 384]
```

### Passive And Router Summary Comparison

| Mode | Summary Records | Example RSSI | Example LEN | Example AMP_MEAN x100 | Example AMP_STD x100 | Noise Floor | SRC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Passive CSI Summary | 5 | -32 | 128 | 1021 | 610 | -93 | `passive` |
| Passive CSI Summary | 5 | -68 | 256 | 1615 | 1593 | -93 | `passive` |
| Passive CSI Summary Live Refresh | 14 | -33 | 128 | 964 | 757 | -96 | `passive` |
| Router CSI Summary | 4 | -34 | 384 | 1578 | 1602 | -93 | `router` |

### What Changes Between Passive And Router CSI

| Dimension | Passive CSI | Router CSI |
| --- | --- | --- |
| source identity | multiple observed MACs in the retained run | one controlled AP BSSID in the retained run |
| RSSI stability | varies from frame to frame | much more stable in the retained run |
| context | passive listening on a chosen channel | active station session on your AP |
| structured telemetry | `CSI_SUM` rows only | `CSI_SUM` plus router lifecycle records |
| raw log behavior | `CSI_DATA,...` retained in log only | `CSI_DATA,...` retained in log only |

### Raw CSI Boundary

- A passive raw retained line begins like:
  - `CSI_DATA,1,<redacted-mac>,-43,...`
- A router raw retained line begins like:
  - `CSI_DATA,1,<redacted-bssid>,-34,...`
- The raw form is intentionally not parsed into the same compact UI-facing schema as `CSI_SUM`.

## Suggested Reading Order

1. `docs/lesson_notes/lesson_07_csi/data/README.md`
2. passive summary `session_107.jsonl`
3. fresh passive summary refresh `supplemental/refresh_2026-05-25/accepted/.../session_5.jsonl`
4. passive raw `session_109.log`
5. router summary `session_108.jsonl`
6. router raw `session_117.log`
7. compare all five module files
8. `docs/lesson_notes/lesson_07_csi/lesson_7_csi_worked_sheet.md`

## What This Lesson Can Answer

- What is different between passive and router CSI?
- What stays structured in `CSI_SUM` and what stays raw in `CSI_DATA`?
- What fields does CSI provide beyond plain RSSI?

## What This Lesson Cannot Answer Yet

- full DSP interpretation of CSI tensors
- complete motion or environment inference models
- model-quality conclusions from one short retained sample set

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_07_csi/lesson_7_csi_worked_sheet.md`
