# Lesson 01 AP Discovery - Data Pack

This bundle backs the merged Lesson 1 (AP Discovery), which combines the former
Lessons 1 (AP Inventory), 2 (Beacon And AP Presence), 3 (AP Scan Vs Beacon
Sniffer), and 15 (Active AP Scan Supplement).

It corresponds to:

- `learning/lesson_notes/lesson_01_ap_discovery/lesson_01_ap_discovery.md`

## Local Retained Bundles

- `tracked_ap_compare/`
  - the retained `Tracked AP` comparison run (`devrun_2026-05-23_171036_TrackAP`)
  - `47` unique AP records, raw-log `ap -> sta` / `sta -> ap` relationship hints
- `manual_beacon_primary/`
  - the validated retained manual beacon dwell (`devrun_2026-05-23_201230_Beacon`)
  - `windows_28.jsonl` is the canonical manual dwell window
- `auto_support/`
  - auto-run dwell-window evidence (`devrun_2026-05-23_205433_Auto`, `windows_31.jsonl`)
- `bench_compare/`
  - benchmark beacon dwell comparison (`devrun_2026-05-23_171419_Bench`, `windows_20.jsonl`)
- `rejected_refresh_beacon/`
  - the May 25 rejected fresh Beacon attempt, kept only for traceability
  - raw log shows bootstrap `scanall` only; never reached a `sniffbeacon` dwell
- `active_scan_primary_2026-06-08/`
  - current-hardware active-scan runs (`ActScan`, `DirScan`)
  - both return `FGSCAN DONE COUNT:0`; `transport_kind=active` present in module metadata

Open these first:

- `tracked_ap_compare/flippergotchi/logs/session_77.log`
- `manual_beacon_primary/flippergotchi/windows/windows_28.jsonl`
- `manual_beacon_primary/flippergotchi/logs/session_114.log`
- `bench_compare/flippergotchi/windows/windows_20.jsonl`
- `auto_support/flippergotchi/windows/windows_31.jsonl`
- `active_scan_primary_2026-06-08/devrun_2026-06-08_220328_ActScan/flippergotchi/logs/session_27.log`

## Key Structured Summary

Fresh accepted AP-inventory teaching run (`session_2.jsonl`):

- `55` unique AP records
- strongest AP: `<redacted-target>` / `<redacted-bssid>` / channel `6` / `-25 dBm`

Fresh AP inventory by channel:

| Channel | Unique APs |
| --- | ---: |
| 1 | 20 |
| 3 | 1 |
| 4 | 3 |
| 6 | 14 |
| 11 | 14 |
| 13 | 3 |

Manual beacon dwell (channel 1, 5 s):

| Dwell s | Beacons | APs Seen | New In Window | New In Session | Known Repeat | Score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 5 | 84 | 23 | 23 | 3 | 81 | 24.99 |

## Deduplication Note

The former Lesson 3 carried a `manual_beacon_compare/` bundle that was a strict
subset (identical `session_114.log` and `windows_28.jsonl`) of this lesson's
`manual_beacon_primary/`. It was dropped during the merge to avoid duplicate
evidence.

## Shared Evidence

These bundles are retained once in `learning/evidence/` and referenced by several
lessons, so this lesson does not carry its own copy:

- [`structured_teaching_apscan`](../../../evidence/structured_teaching_apscan/) - used by Lesson 01, Lesson 03
- [`validated_apscan_baseline`](../../../evidence/validated_apscan_baseline/) - used by Lesson 01, Lesson 03, Lesson 06
