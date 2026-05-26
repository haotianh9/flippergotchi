# Lesson 1 Note - AP Inventory

## Theory Focus

- `AP` is the radio endpoint advertising a network.
- `STA` is the client side of Wi-Fi communication.
- `SSID` is the human-facing network name.
- `BSSID` is the radio identity of one AP instance.
- `channel` tells you where the AP was observed in RF space.
- `RSSI` is observed signal strength at capture time, not the same thing as link quality or CSI.
- `AP Scan` is a broad inventory action.
- `Tracked AP` is still discovery-oriented, but it can preserve relationship hints in the raw log.

## Core Action

- `AP Scan`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_01_ap_inventory/data/`

Validated retained baseline:

- `experiments/flipper_sd/devrun_2026-05-23_200337_APScan/`
  - `run_info.json`
  - `flippergotchi/start_debug.txt`
  - `flippergotchi/logs/session_105.log`
  - `flippergotchi/telemetry/session_105.jsonl`
  - `flippergotchi/modules/module_99.jsonl`

Structured teaching supplement:

- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/`
  - `run_info.json`
  - `flippergotchi/start_debug.txt`
  - `flippergotchi/logs/session_2.log`
  - `flippergotchi/telemetry/session_2.jsonl`
  - `flippergotchi/modules/module_2.jsonl`

Comparison run:

- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/`
  - `run_info.json`
  - `flippergotchi/start_debug.txt`
  - `flippergotchi/logs/session_77.log`
  - `flippergotchi/telemetry/session_77.jsonl`
  - `flippergotchi/modules/module_71.jsonl`

## Actual Retained Observations

- The retained `AP Scan` run is still the validated current-hardware baseline for the action itself.
- Its structured telemetry file `session_105.jsonl` is empty, so the lesson uses the fresh `2026-05-24` `APScan` run as the structured AP-inventory teaching dataset while keeping the validated retained run as the action baseline.
- The fresh structured AP-inventory run contains `55` unique AP records.
- The strongest AP in that fresh run is `<redacted-target> / <redacted-bssid> / ch 6 / -25 dBm`.
- The fresh May 24 environment is strongest on channels `1`, `6`, and `11`, which becomes important in the next lessons.
- The retained `Tracked AP` run contains `47` unique AP records and, in the raw log, explicit `ap -> sta` and `sta -> ap` relationship lines.

## Data Figures

### Fresh AP Inventory By Channel

```mermaid
xychart-beta
    title "Fresh AP Inventory By Channel"
    x-axis ["1", "3", "4", "6", "11", "13"]
    y-axis "unique APs" 0 --> 22
    bar [20, 1, 3, 14, 14, 3]
```

### Strongest AP RSSI Examples

```mermaid
xychart-beta
    title "Strongest AP Examples"
    x-axis ["2745", "81BF", "21EE", "ADA9", "0627"]
    y-axis "RSSI dBm" -60 --> -20
    bar [-25, -35, -44, -47, -56]
```

### Fresh AP Inventory Table

This is the concrete Lesson 1 inventory derived from `session_2.jsonl`:

| Channel | Unique APs |
| --- | ---: |
| 1 | 20 |
| 3 | 1 |
| 4 | 3 |
| 6 | 14 |
| 11 | 14 |
| 13 | 3 |

### Strongest AP Examples

| SSID | BSSID | Channel | RSSI |
| --- | --- | ---: | ---: |
| `<redacted-target>` | `<redacted-bssid>` | 6 | -25 |
| `NUMERICABLE-81BF` | `<redacted-mac>` | 4 | -35 |
| `NUMERICABLE-21EE` | `<redacted-mac>` | 11 | -44 |
| `<redacted-target>` | `<redacted-bssid>` | 1 | -47 |
| `NUMERICABLE-0627` | `<redacted-mac>` | 11 | -56 |

### AP Scan Vs Tracked AP In This Lesson

- `AP Scan` is the broad inventory map.
- `Tracked AP` is still discovery-oriented, but its retained run shifts the observed channel mix and adds raw-log relationship hints such as:
  - `ap: <redacted-mac> -> sta: <redacted-mac>`
  - `sta: <redacted-mac> -> ap: <redacted-mac>`
- That makes `Tracked AP` useful in Lesson 1 as a bridge from pure AP identity toward later client/activity lessons.

## Suggested Reading Order

1. `docs/lesson_notes/lesson_01_ap_inventory/data/README.md`
2. `docs/lesson_notes/lesson_01_ap_inventory/lesson_1_data_note_2026-05-24.md`
3. fresh `session_2.jsonl`
4. fresh `session_2.log`
5. retained `session_77.jsonl`
6. retained `session_77.log`
7. retained `session_105.log`
8. `experiments/flipper_sd/README.md`
9. `validation_snapshot_2026-05-23.md`

## What This Lesson Can Answer

- What identifies an AP in practice?
- Why is `BSSID` the better unique identifier than `SSID`?
- Which channels dominate the current local AP inventory?
- How does a broad AP inventory differ from a relationship-hinting `Tracked AP` run?

## What This Lesson Cannot Answer Yet

- beacon interval or dwell behavior
- packet activity
- connected-link RSSI
- CSI structure

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_01_ap_inventory/lesson_1_ap_inventory_worked_sheet.md`
