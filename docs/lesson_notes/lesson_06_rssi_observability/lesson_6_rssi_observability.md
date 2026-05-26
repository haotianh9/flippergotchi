# Lesson 6 Note - RSSI, Channel Quality, And Observability

## Theory Focus

- RSSI is useful, but it is not the whole story.
- A channel can look strong in one metric and only moderate in another.
- `observed RSSI` is a passive sensing value tied to what the observer hears.
- Scheduler score is multi-factor, not just a direct RSSI sort.
- `link RSSI` from an active router session is a different signal family and belongs later in the course.

## Core Actions

- `AP Scan`
- `Beacon Sniffer`
- `Packet Sniffer`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_06_rssi_observability/data/`

Retained comparison runs:

- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/`
  - `flippergotchi/telemetry/session_2.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/`
  - `flippergotchi/windows/windows_28.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/`
  - `flippergotchi/windows/windows_29.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/`
  - `flippergotchi/windows/windows_20.jsonl`

Reference-only note:

- the validated retained `APScan` baseline run is still `experiments/flipper_sd/devrun_2026-05-23_200337_APScan/`
- its structured telemetry file is empty, so this lesson uses the fresh structured supplement for the AP-inventory side

## Actual Retained Observations

- The fresh AP inventory supplement shows the strongest per-channel observed AP RSSI values:
  - channel `6`: `-25 dBm` for `<redacted-target>`
  - channel `11`: `-44 dBm` for `NUMERICABLE-21EE`
  - channel `1`: `-47 dBm` for `<redacted-target>`
- That might tempt you to rank channel `6` as the single best channel just from strongest AP RSSI.
- But the retained beacon windows show a more complicated picture:
  - manual channel `1` beacon dwell: `84` beacons, `23` APs seen, `rssi_mean = -69`, `score = 24.99`
  - benchmark channel `1` dwell: `423` beacons, `31` APs seen, `rssi_mean = -73`, `score = 91.27`
  - benchmark channel `11` dwell: `499` beacons, `21` APs seen, `rssi_mean = -69`, `score = 98.25`
- So channel `11` won one benchmark dwell on beacon yield and score even though its strongest observed AP RSSI in inventory was weaker than channel `6`.
- The retained packet window on channel `1` adds another boundary:
  - `probes = 2`
  - `data_frames = 1`
  - `eapol = 1`
  - `rssi_mean = 0`
- That `rssi_mean = 0` is useful evidence in itself. Packet-activity windows are not a substitute for passive RSSI summaries.
- This is the right lesson for the core conclusion:
  - strong RSSI helps
  - beacon yield helps
  - packet activity helps
  - none of those alone is a complete channel-quality metric

## Data Figures

### Strongest Observed AP RSSI By Channel

```mermaid
xychart-beta
    title "Strongest Observed AP RSSI By Channel"
    x-axis ["ch1", "ch6", "ch11"]
    y-axis "RSSI dBm" -50 --> -20
    bar [-47, -25, -44]
```

### Retained Beacon Yield Comparison

```mermaid
xychart-beta
    title "Retained Beacon Yield Comparison"
    x-axis ["Manual ch1", "Bench ch1", "Bench ch11"]
    y-axis "beacons" 0 --> 520
    bar [84, 423, 499]
```

### AP Inventory And Dwell Comparison

| Channel | Fresh AP Inventory Unique APs | Strongest AP RSSI | Beacon Dwell Evidence | Packet Dwell Evidence |
| --- | ---: | ---: | --- | --- |
| 1 | 20 | -47 | manual `84` beacons, bench `423` beacons | `probes=2`, `data_frames=1`, `eapol=1` |
| 6 | 14 | -25 | no matched retained beacon dwell in the final set | no retained packet dwell |
| 11 | 14 | -44 | bench `499` beacons | no retained packet dwell |

### Why RSSI Alone Is Not Enough

| Signal | Example | What It Tells You | What It Does Not Tell You |
| --- | --- | --- | --- |
| strongest observed AP RSSI | channel `6` has `-25 dBm` | at least one AP is very strong there | not whether that channel wins dwell yield |
| beacon `rssi_mean` | channel `1` and `11` both around `-69` in retained beacon windows | average beacon strength in that dwell | not packet activity or connected-link quality |
| packet counters | channel `1` had `2/1/1` for probes/data/EAPOL | active traffic hints existed in that window | not a passive RSSI summary |
| scheduler score | channel `11` bench score `98.25` > channel `1` bench score `91.27` | multi-factor usefulness in that dwell | not a pure physical-layer quality value |

## Suggested Reading Order

1. `docs/lesson_notes/lesson_06_rssi_observability/data/README.md`
2. `session_2.jsonl`
3. `windows_28.jsonl`
4. `windows_20.jsonl`
5. `windows_29.jsonl`
6. `docs/lesson_notes/lesson_06_rssi_observability/lesson_6_rssi_observability_worked_sheet.md`

## What This Lesson Can Answer

- What does passive observed RSSI tell you?
- Why can a channel with high beacon yield still need more than one metric?
- Why is scheduler scoring a better framing than RSSI alone?

## What This Lesson Cannot Answer Yet

- connected-link RSSI
- CSI-level channel structure
- exact physical-layer quality modeling
- controlled router-session behavior

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_06_rssi_observability/lesson_6_rssi_observability_worked_sheet.md`
