# Lesson 3 Note - AP Scan Vs Beacon Sniffer

## Theory Focus

- `AP Scan` is a coarse map of what exists.
- `Beacon Sniffer` is a bounded time-window view of what is active on one channel.
- A channel can appear important in the scan map but still have lower real-time yield than another channel.

## Core Actions

- `AP Scan`
- `Beacon Sniffer`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_03_ap_scan_vs_beacon/data/`

Retained comparison runs:

- `experiments/flipper_sd/devrun_2026-05-23_200337_APScan/`
  - `flippergotchi/telemetry/session_105.jsonl`
  - `flippergotchi/logs/session_105.log`
- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/`
  - `flippergotchi/telemetry/session_2.jsonl`
  - `flippergotchi/logs/session_2.log`
- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/`
  - `flippergotchi/windows/windows_28.jsonl`
  - `flippergotchi/logs/session_114.log`
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/`
  - `flippergotchi/windows/windows_20.jsonl`

## Actual Retained Observations

- The validated retained `AP Scan` run is the behavioral baseline, but its `session_105.jsonl` structured telemetry is empty.
- So this lesson uses the fresh structured `APScan` supplement from `2026-05-24` for the inventory side while keeping the validated retained `APScan` run as the action baseline.
- `AP Scan` gives the environment map and candidate channels.
- `Beacon Sniffer` shows the yield of a real dwell window after channel selection.
- The retained windows confirm the intended system structure: `scanall` provides the coarse map, then dwell windows provide the dynamic estimate of what is worth revisiting.
- This is why scheduler design depends on both inventory and per-channel window yield, not on scan inventory alone.

### Coarse Map Versus Window Yield

| Channel | Fresh AP Inventory Unique APs | Manual Beacon Beacons | Manual Beacon APs Seen | Bench Beacon Beacons | Bench Beacon APs Seen |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 20 | 84 | 23 | 423 | 31 |
| 11 | 14 | -- | -- | 499 | 21 |
| 6 | 14 | -- | -- | -- | -- |
| 3 | 1 | -- | -- | -- | -- |

### What The Comparison Shows

- Channel `1` has the largest coarse AP inventory and also strong beacon yield.
- Channel `11` has fewer unique APs in the fresh coarse map than channel `1`, but in one retained benchmark dwell it produced even more beacons than channel `1`.
- That means `how many APs exist on a channel` and `how much passive yield a short dwell produces` are related, but not identical.
- Channel `6` is important in the coarse AP map, but this retained short-window lesson set does not include a matched beacon dwell on `6`.

## Data Figures

### Coarse Inventory By Channel

```mermaid
xychart-beta
    title "Coarse AP Inventory"
    x-axis ["ch1", "ch11", "ch6", "ch3"]
    y-axis "unique APs" 0 --> 22
    bar [20, 14, 14, 1]
```

### Dwell Yield Snapshot

```mermaid
xychart-beta
    title "Beacon Dwell Yield Snapshot"
    x-axis ["Manual ch1", "Bench ch1", "Bench ch11"]
    y-axis "beacons" 0 --> 520
    bar [84, 423, 499]
```

## Suggested Reading Order

1. `docs/lesson_notes/lesson_03_ap_scan_vs_beacon/data/README.md`
2. fresh `session_2.jsonl`
3. retained `session_105.log`
4. `windows_28.jsonl`
5. `windows_20.jsonl`
6. `docs/lesson_notes/lesson_03_ap_scan_vs_beacon/lesson_3_ap_scan_vs_beacon_worked_sheet.md`

## What This Lesson Can Answer

- What is the difference between a global inventory and a channel dwell?
- Why is `scanall` not enough for a scheduler?
- Why does a dynamic window matter after a coarse AP map exists?

## What This Lesson Cannot Answer Yet

- packet-type detail
- client activity dynamics
- connected-link behavior
- CSI structure
- what an additive active AP discovery path should look like on the same hardware stack

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_03_ap_scan_vs_beacon/lesson_3_ap_scan_vs_beacon_worked_sheet.md`

## Planned Follow-On Supplement

If you want the planned active extension of this topic, open:

- `docs/lesson_notes/lesson_15_active_ap_scan_supplement/lesson_15_active_ap_scan_supplement.md`
