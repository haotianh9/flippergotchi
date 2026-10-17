# Lesson 01 Data Pack

This bundle corresponds to:

- `docs/lesson_notes/lesson_01_ap_inventory/lesson_1_ap_inventory.md`

Contents:

- `validated_apscan_baseline/`
  - the validated retained `AP Scan` baseline
- `structured_teaching_apscan/`
  - the fresh structured AP inventory teaching sample
- `tracked_ap_compare/`
  - the retained `Tracked AP` comparison run

Open these first:

- `structured_teaching_apscan/flippergotchi/telemetry/session_2.jsonl`
- `structured_teaching_apscan/flippergotchi/logs/session_2.log`
- `tracked_ap_compare/flippergotchi/logs/session_77.log`
- `validated_apscan_baseline/flippergotchi/logs/session_105.log`

## Key Structured Summary

Fresh accepted teaching run:

- `55` unique AP records
- strongest AP:
  - `<redacted-target>`
  - `<redacted-bssid>`
  - channel `6`
  - `-25 dBm`

Fresh AP inventory by channel:

| Channel | Unique APs |
| --- | ---: |
| 1 | 20 |
| 3 | 1 |
| 4 | 3 |
| 6 | 14 |
| 11 | 14 |
| 13 | 3 |

Strongest AP examples:

| SSID | BSSID | Channel | RSSI |
| --- | --- | ---: | ---: |
| `<redacted-target>` | `<redacted-bssid>` | 6 | -25 |
| `NUMERICABLE-81BF` | `<redacted-mac>` | 4 | -35 |
| `NUMERICABLE-21EE` | `<redacted-mac>` | 11 | -44 |
| `<redacted-target>` | `<redacted-bssid>` | 1 | -47 |
| `NUMERICABLE-0627` | `<redacted-mac>` | 11 | -56 |

Tracked AP comparison summary:

- retained comparison run contains `47` unique AP records
- raw log includes `ap -> sta` and `sta -> ap` relationship hints
- a fresh `TrackAP` autostart attempt on `2026-05-24` fell back to `AP Scan`, so it is kept only
  under the rejected supplemental trace set and is not used as canonical lesson evidence
## Shared Evidence

These bundles are retained once in `learning/evidence/` and referenced by several
lessons, so this lesson does not carry its own copy:

- [`structured_teaching_apscan`](../../../evidence/structured_teaching_apscan/) — used by Lesson 01, Lesson 03
- [`validated_apscan_baseline`](../../../evidence/validated_apscan_baseline/) — used by Lesson 01, Lesson 03, Lesson 06
