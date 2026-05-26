# Lesson 1 Data Note - 2026-05-24

This note captures the current data gathered for Lesson 1 of
`docs/flippergotchi_wifi_study_plan.md`.

Lesson 1 focus:

- AP
- SSID
- BSSID
- channel
- RSSI
- `AP Scan` vs `Tracked AP`

## Data Used

Primary fresh run:

- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/`

Comparison run:

- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/`

Fresh `TrackAP` was attempted on 2026-05-24, but the autostart launch fell back to `APScan`
instead of starting `Tracked AP`. That fresh run is therefore not used as lesson evidence.

Attempted but not accepted as `TrackAP` evidence:

- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/rejected/devrun_2026-05-24_235827_TrackAP/`

Older superseded lesson attempts are also kept under:

- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/rejected/`

## Fresh AP Scan Summary

Source files:

- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/flippergotchi/telemetry/session_2.jsonl`
- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/flippergotchi/logs/session_2.log`
- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/flippergotchi/modules/module_2.jsonl`

Observed result:

- 55 unique AP records in the structured AP/beacon telemetry
- strongest AP in this run: `<redacted-target> / <redacted-bssid> / ch 6 / -25 dBm`

Unique AP counts by channel in the fresh `APScan` run:

| Channel | Unique APs |
| --- | ---: |
| 1 | 20 |
| 3 | 1 |
| 4 | 3 |
| 6 | 14 |
| 11 | 14 |
| 13 | 3 |

Strongest AP examples from the fresh `APScan` run:

| SSID | BSSID | Channel | RSSI |
| --- | --- | ---: | ---: |
| `<redacted-target>` | `<redacted-bssid>` | 6 | -25 |
| `NUMERICABLE-81BF` | `<redacted-mac>` | 4 | -35 |
| `NUMERICABLE-21EE` | `<redacted-mac>` | 11 | -44 |
| `<redacted-target>` | `<redacted-bssid>` | 1 | -47 |
| `NUMERICABLE-0627` | `<redacted-mac>` | 11 | -56 |
| `NUMERICABLE-3401` | `<redacted-mac>` | 11 | -58 |
| `NUMERICABLE-FF30` | `<redacted-mac>` | 11 | -62 |
| `Numericable-8b18` | `<redacted-mac>` | 6 | -64 |
| `NUMERICABLE-8F2F` | `<redacted-mac>` | 13 | -66 |
| `SFR-7ce0` | `<redacted-mac>` | 1 | -68 |

## Tracked AP Comparison Summary

Source files:

- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/flippergotchi/telemetry/session_77.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/flippergotchi/logs/session_77.log`
- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/flippergotchi/modules/module_71.jsonl`

Observed result:

- 47 unique AP records in the structured AP/beacon telemetry
- module metadata confirms this was a real `Tracked AP` run, not an `AP Scan` fallback

Unique AP counts by channel in the retained `TrackAP` run:

| Channel | Unique APs |
| --- | ---: |
| 1 | 24 |
| 6 | 1 |
| 7 | 1 |
| 9 | 1 |
| 10 | 3 |
| 11 | 14 |
| 13 | 3 |

Strongest AP examples from the retained `TrackAP` run:

| SSID | BSSID | Channel | RSSI |
| --- | --- | ---: | ---: |
| `<redacted-target>` | `<redacted-bssid>` | 6 | -47 |
| `NUMERICABLE-FF30` | `<redacted-mac>` | 10 | -53 |
| `NUMERICABLE-21EE` | `<redacted-mac>` | 10 | -55 |
| `NUMERICABLE-0627` | `<redacted-mac>` | 10 | -55 |
| `NUMERICABLE-3401` | `<redacted-mac>` | 11 | -58 |

The raw log also includes station/AP relationship lines such as:

- `1: sta: ... -> ap: ...`
- `5: ap: ... -> sta: ...`

That makes the `Tracked AP` run useful for Lesson 1 because it starts to show that Wi-Fi mapping
is not only about AP identity, but also about AP/client relationships observed during scanning.

## Lesson 1 Takeaways

What this data already supports:

- `SSID` and `BSSID` are not the same thing. Many APs share a naming pattern but still have distinct
  BSSIDs.
- `RSSI` is already available in passive observation data, not only in router-session data.
- channel distribution matters: this fresh `APScan` run was strongest on channels `1`, `6`, and `11`.
- `AP Scan` is good for broad inventory.
- `Tracked AP` is still discovery-oriented, but its retained run shows a different observed mix and
  also preserves station/AP relationship hints in the raw log.

What Lesson 1 still does not answer by itself:

- beacon interval and dwell dynamics in a structured way
- packet activity beyond AP presence
- link-state versus passive observed RSSI
- CSI-level channel behavior

## Current Limitation

The fresh `TrackAP` autostart launch on 2026-05-24 fell back to `APScan`. For Lesson 1 study,
use the fresh `APScan` run plus the retained validated `TrackAP` run above.
