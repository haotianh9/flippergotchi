# AP Discovery — Data Pack

Privacy note: measured network and device identifiers have been replaced with local labels. Numerical observations are retained; labels are not identities or join keys across reports.

This bundle backs the merged Lesson 1 (AP Discovery), which combines the former
Lessons 1 (AP Inventory), 2 (Beacon And AP Presence), 3 (AP Scan Vs Beacon
Sniffer), and 15 (Active AP Scan Supplement).

It corresponds to:

- `../rf_discovery.md` (Topic 2, *AP Discovery*)

## Local Retained Bundles

- `tracked_compare/`
  - the retained `Tracked AP` comparison run (`devrun_2026-05-23_171036_TrackAP`)
  - `47` unique AP records, raw-log `ap -> sta` / `sta -> ap` relationship hints
- `beacon_manual/`
  - the validated retained manual beacon dwell (`devrun_2026-05-23_201230_Beacon`)
  - `windows_28.jsonl` is the canonical manual dwell window
- `auto_support/`
  - auto-run dwell-window evidence (`devrun_2026-05-23_205433_Auto`, `windows_31.jsonl`)
- `bench_compare/`
  - benchmark beacon dwell comparison (`devrun_2026-05-23_171419_Bench`, `windows_20.jsonl`)
- `rejected_beacon/`
  - the May 25 rejected fresh Beacon attempt, kept only for traceability
  - raw log shows bootstrap `scanall` only; never reached a `sniffbeacon` dwell
- `ascan_2026-06-08/`
  - current-hardware active-scan runs (`ActScan`, `DirScan`)
  - both return `FGSCAN DONE COUNT:0`; `transport_kind=active` present in module metadata

Open these first:

- `tracked_compare/flippergotchi/logs/session_77.log`
- `beacon_manual/flippergotchi/windows/windows_28.jsonl`
- `beacon_manual/flippergotchi/logs/session_114.log`
- `bench_compare/flippergotchi/windows/windows_20.jsonl`
- `auto_support/flippergotchi/windows/windows_31.jsonl`
- `ascan_2026-06-08/run_2026-06-08_220328/flippergotchi/logs/session_27.log`

## Key Structured Summary

Fresh accepted AP-inventory teaching run (`session_2.jsonl`):

- `55` unique AP records
- strongest AP: `Network-01` / `[address-01]` / channel `6` / `-25 dBm`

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
subset (identical `session_114.log` and `windows_28.jsonl`) of this topic's
`beacon_manual/`. It was dropped during the merge to avoid duplicate
evidence.

## Shared Evidence

Bundles shared with other topics are retained once in `learning/evidence/` rather than copied here:

- [`structured_teaching_apscan`](../../../../evidence/structured_teaching_apscan/) - used by the AP discovery topic
- [`validated_apscan_baseline`](../../../../evidence/validated_apscan_baseline/) - used by the AP discovery and RSSI topics
