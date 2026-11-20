# Walk Survey analysis

Bundle: `experiments/walk_survey/walk_2026-11-20_012835_smoke2` · exported 2026-11-20T01:29:05.683773+01:00 · device COM5

**Exploratory only.** A Walk Survey is continuous movement with a single strategy stream; it is not a controlled A/B. Any baseline/adaptive comparison here is confounded by time and environment and must not be reported as a discovery win.

## Discovery

- Unique BSSIDs observed: **70**
- Discovery curve points: 70

## RF context segmentation

- Segments detected: **1** (on-device tags: 1)
- Reference scans: 1
- Method: reference-scan BSSID fingerprint Jaccard overlap

RF context change is not proof of a distinct physical location. Channel changes, occlusion and AP load can also alter fingerprints; confirm sites with MARK or an independent time/location label.

| Reference tick | BSSIDs | Overlap | Segment |
|---|---|---|---|
| 1720352 | 69 | — | 0 |

## MARK events

No MARK events recorded.

## Device reliability

- Health records: 4, outcome records: 11
- UART dropped (cumulative max): 2833
- RX queue peak: 2050 / 2048 (cap hit)
- Parser errors (max): 0
- Battery: 93–94 %
- SD free (min): 62913511424 bytes

Counters are cumulative per record. A rising uart_dropped and a 2048-byte queue peak indicate RX saturation, which confounds any discovery-rate comparison for the affected windows.
