# Lesson 1 Note - AP Discovery (Inventory, Beacon Presence, Scan vs Beacon, Active Scan)

This lesson merges the former Lessons 1 (AP Inventory), 2 (Beacon And AP Presence),
3 (AP Scan Vs Beacon Sniffer), and 15 (Active AP Scan Supplement) into one coherent
"AP Discovery" topic. The four notes covered one subject from different angles; this
single note keeps every retained observation and every data figure in one place.

## Theory Focus

### AP identity (was Lesson 1)

- `AP` is the radio endpoint advertising a network.
- `STA` is the client side of Wi-Fi communication.
- `SSID` is the human-facing network name.
- `BSSID` is the radio identity of one AP instance.
- `channel` tells you where the AP was observed in RF space.
- `RSSI` is observed signal strength at capture time, not the same thing as link quality or CSI.

### Beacon presence and dwell (was Lesson 2)

- A beacon frame is the periodic AP advertisement that makes passive AP discovery possible.
- Passive sniffing does not require joining the network.
- `channel dwell` is the bounded time the observer spends listening on one RF channel.
- `new_in_window`, `new_in_session`, and `known_repeat` separate novelty from repetition.

### Scan vs Beacon (was Lesson 3)

- `AP Scan` is a coarse map of what exists.
- `Beacon Sniffer` is a bounded time-window view of what is active on one channel.
- A channel can appear important in the scan map but still have lower real-time yield than another channel.

### Active discovery (was Lesson 15)

- passive AP inventory observes what is already on the air
- active AP discovery sends probe traffic to elicit responses
- `transport_kind=active` matters because this action is no longer purely observational
- directed active scan is most meaningful when tied to a known or allowlisted target
- active results should stay separate from passive inventory in logs and analysis

## Core Actions

- `AP Scan` - coarse inventory map
- `Tracked AP` - discovery-oriented, may preserve `ap -> sta` / `sta -> ap` relationship hints
- `Beacon Sniffer` - bounded passive dwell on one channel
- `Active Scan` / `Directed Active Scan` - explicit probe-based discovery (current-hardware validated path)

## Retained Data

Lesson-oriented data bundle:

- `learning/lesson_notes/lesson_01_ap_discovery/data/`

Local retained bundles (moved here from the former Lessons 1, 2, 3, and 15):

- `tracked_ap_compare/` - retained `Tracked AP` comparison run
- `manual_beacon_primary/` - validated retained manual beacon dwell
- `auto_support/` - auto-run dwell-window evidence
- `bench_compare/` - benchmark beacon dwell comparison
- `rejected_refresh_beacon/` - the May 25 rejected fresh Beacon attempt, kept only for traceability
- `active_scan_primary_2026-06-08/` - current-hardware active-scan runs

Canonical experiment-store sources behind those bundles:

- `experiments/flipper_sd/devrun_2026-05-23_200337_APScan/` (validated `AP Scan` baseline)
- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/` (fresh structured AP inventory teaching sample)
- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/` (Tracked AP)
- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/` (manual beacon dwell)
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/` (benchmark dwell windows)
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/` (auto dwell windows)
- `experiments/flipper_sd/devrun_2026-06-08_220328_ActScan/` (active scan)
- `experiments/flipper_sd/devrun_2026-06-08_220419_DirScan/` (directed active scan)

## Actual Retained Observations

### AP inventory (was Lesson 1)

- The retained `AP Scan` run is still the validated current-hardware baseline for the action itself.
- Its structured telemetry file `session_105.jsonl` is empty, so the lesson uses the fresh `2026-05-24` `APScan` run as the structured AP-inventory teaching dataset while keeping the validated retained run as the action baseline.
- The fresh structured AP-inventory run contains `55` unique AP records.
- The strongest AP in that fresh run is `<redacted-target> / <redacted-bssid> / ch 6 / -25 dBm`.
- The fresh May 24 environment is strongest on channels `1`, `6`, and `11`, which becomes important in the later dwell and scheduler lessons.
- The retained `Tracked AP` run contains `47` unique AP records and, in the raw log, explicit `ap -> sta` and `sta -> ap` relationship lines.

### Beacon presence and dwell (was Lesson 2)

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

### Scan vs Beacon (was Lesson 3)

- `AP Scan` gives the environment map and candidate channels.
- `Beacon Sniffer` shows the yield of a real dwell window after channel selection.
- The retained windows confirm the intended system structure: `scanall` provides the coarse map, then dwell windows provide the dynamic estimate of what is worth revisiting.
- This is why scheduler design depends on both inventory and per-channel window yield, not on scan inventory alone.
- Channel `1` has the largest coarse AP inventory and also strong beacon yield.
- Channel `11` has fewer unique APs in the fresh coarse map than channel `1`, but in one retained benchmark dwell it produced even more beacons than channel `1`.
- That means `how many APs exist on a channel` and `how much passive yield a short dwell produces` are related, but not identical.
- Channel `6` is important in the coarse AP map, but this retained short-window lesson set does not include a matched beacon dwell on `6`.

### Active discovery (was Lesson 15)

- The current v0.8 stack proves on the real Flipper product path:
  - `fgscan -type active ...` is emitted from the Flipper app
  - `FGSCAN DONE COUNT:<n>` is returned by the ESP32
  - `Active Scan` and `Directed Active Scan` module metadata are written with `transport_kind=active`
- Current diagnostic runs:
  - blind active scan: `devrun_2026-06-08_220328_ActScan` -> `FGSCAN DONE COUNT:0`
  - directed active scan: `devrun_2026-06-08_220419_DirScan` -> `FGSCAN DONE COUNT:0`
- So the current lesson result is no longer "the feature is only planned". It is now:
  - the active-scan command path is real
  - the active-scan completion record is real
  - the current retained runs did not yet contain a nonzero `FGSCAN RESULT`
- Comparison that already teaches: passive `AP Scan` shows many AP rows immediately; active `fgscan` completes cleanly but returns `COUNT:0`. Active discovery is not automatically richer than passive discovery; channel choice, target choice, and firmware behavior matter.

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

## Suggested Reading Order

1. `learning/lesson_notes/lesson_01_ap_discovery/data/README.md`
2. fresh `session_2.jsonl` (AP inventory)
3. fresh `session_2.log`
4. retained `session_77.jsonl` / `session_77.log` (Tracked AP)
5. `windows_28.jsonl` (manual beacon dwell)
6. `windows_20.jsonl` (benchmark dwell)
7. `windows_31.jsonl` (auto dwell)
8. `active_scan_primary_2026-06-08/` (active scan current-hardware runs)
9. `experiments/flipper_sd/README.md`
10. `learning/lesson_notes/lesson_01_ap_discovery/lesson_01_ap_discovery_worked_sheet.md`

## What This Lesson Can Answer

- What identifies an AP in practice, and why `BSSID` beats `SSID`?
- Which channels dominate the current local AP inventory?
- Why can APs be seen passively without joining?
- What does a beacon dwell window actually count (beacons, aps_seen, novelty, repetition, score)?
- What is the difference between a global inventory and a channel dwell, and why does a scheduler need both?
- How does active AP discovery differ from passive inventory on the current hardware?

## What This Lesson Cannot Answer Yet

- packet-type detail (probes, EAPOL, data-frame composition)
- client behavior dynamics
- connected-link behavior and `RSSI_LINK`
- CSI structure
- what a matched short-window comparison for every inventory-important channel would show

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `learning/lesson_notes/lesson_01_ap_discovery/lesson_01_ap_discovery_worked_sheet.md`

## Shared Evidence

These bundles are retained once in `learning/evidence/` and referenced by several
lessons, so this lesson does not carry its own copy:

- [`structured_teaching_apscan`](../../../evidence/structured_teaching_apscan/) - used by Lesson 01, Lesson 03
- [`validated_apscan_baseline`](../../../evidence/validated_apscan_baseline/) - used by Lesson 01, Lesson 03, Lesson 06
