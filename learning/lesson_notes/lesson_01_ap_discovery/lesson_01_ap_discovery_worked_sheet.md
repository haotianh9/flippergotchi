# Lesson 1 Worked Study Sheet - AP Discovery

This is one filled example using `learning/study_guides/flippergotchi_wifi_study_template.md`.
It consolidates the former Lessons 1, 2, 3, and 15 into a single AP Discovery walkthrough.

---

# Lesson 1 - AP Discovery (Inventory, Beacon Presence, Scan vs Beacon, Active Scan)

## 1. Theory Keywords

- `AP`: the radio endpoint advertising a Wi-Fi network.
- `STA`: the client side that may associate with an AP.
- `SSID`: the network name a human usually sees.
- `BSSID`: the radio identity of one AP instance; the better unique identifier than `SSID`.
- `channel`: the RF channel on which the AP was observed.
- `RSSI`: observed signal strength at the receiver at capture time.
- `AP Scan`: broad passive inventory of visible AP identities.
- `beacon`: periodic AP advertisement frame enabling passive discovery.
- `channel dwell`: bounded listening time on one RF channel.
- `aps_seen` / `new_in_window` / `new_in_session` / `known_repeat`: dwell-window novelty vs repetition counters.
- `active discovery`: sending probe traffic to elicit AP responses; `transport_kind=active` marks the active RF path.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_200337_APScan` (validated `AP Scan` baseline)
- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan` (fresh structured AP inventory)
- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP` (Tracked AP)
- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon` (manual beacon dwell)
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench` (benchmark dwell windows)
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto` (auto dwell windows)
- `experiments/flipper_sd/devrun_2026-06-08_220328_ActScan` and `devrun_2026-06-08_220419_DirScan` (active scan)
- curated bundle: `learning/lesson_notes/lesson_01_ap_discovery/data`

## 3. Files Opened

- `structured_teaching_apscan/flippergotchi/telemetry/session_2.jsonl`
- `structured_teaching_apscan/flippergotchi/logs/session_2.log`
- `tracked_ap_compare/flippergotchi/logs/session_77.log`
- `tracked_ap_compare/flippergotchi/telemetry/session_77.jsonl`
- `manual_beacon_primary/flippergotchi/windows/windows_28.jsonl`
- `manual_beacon_primary/flippergotchi/logs/session_114.log`
- `bench_compare/flippergotchi/windows/windows_20.jsonl`
- `auto_support/flippergotchi/windows/windows_31.jsonl`
- `active_scan_primary_2026-06-08/devrun_2026-06-08_220328_ActScan/flippergotchi/logs/session_27.log`

## 4. Key Table Or Diagram

### AP Inventory Table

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

### Manual Beacon Window

| Channel | Dwell s | Beacons | APs Seen | New In Window | New In Session | Known Repeat | Score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 5 | 84 | 23 | 23 | 3 | 81 | 24.99 |

### Coarse Map Versus Window Yield

| Channel | Fresh AP Inventory Unique APs | Manual Beacon Beacons | Bench Beacon Beacons |
| --- | ---: | ---: | ---: |
| 1 | 20 | 84 | 423 |
| 11 | 14 | -- | 499 |
| 6 | 14 | -- | -- |
| 3 | 1 | -- | -- |

## 5. What This Action Actually Observed

- The fresh structured `APScan` teaching run observed `55` unique AP records.
- Channels `1`, `6`, and `11` dominate the AP inventory in this environment.
- `BSSID` is directly present in the data and is a better unique identifier than `SSID`.
- `Tracked AP` is still discovery-oriented, but its raw log shows `ap -> sta` and `sta -> ap` relationship hints.
- The manual `Beacon Sniffer` run really performed a 5-second dwell on channel `1`, seeing `84` beacons and `23` APs.
- `AP Scan` provides the coarse map and candidate channels; `Beacon Sniffer` provides time-window yield after channel selection. Channel `11` had fewer unique APs than channel `1` in the coarse map, yet one benchmark dwell on `11` produced more beacons than one on `1`.
- The current active-scan path is real: `fgscan -type active` is emitted, `FGSCAN DONE COUNT:0` is returned, and module metadata carries `transport_kind=active`. The current retained runs returned `COUNT:0`, so active discovery is not automatically richer than passive inventory.

## 6. What This Action Still Could Not Observe

- It did not separate packet families such as probes or EAPOL.
- It did not show client behavior dynamics.
- It did not show connected-link state or `RSSI_LINK`.
- It did not show CSI.
- It could not make a matched short-window comparison for every inventory-important channel in the retained runs.

## 7. Signal And Telemetry Notes

- `record_type`: `beacon` in the structured AP inventory; `window` records matter most for dwell analysis.
- `kind`: `beacon` for inventory; dwell summary for beacon windows.
- `channel`: both coarse inventory and dwell context matter.
- `rssi`: useful, but not the whole comparison.
- `bssid`: the most important identifier in this lesson.
- `ssid`: useful label, not a unique identity guarantee.
- `csi_*`: not used in this lesson.
- `score_*`: very important in beacon windows because they explain scheduler preference.
- `transport_kind`: `active` marks the active discovery path.

## 8. My Conclusion

Lesson 1 shows that FlipperGotchi is already a practical AP discovery tool on the current hardware
stack. The most important insight is that `SSID` is only a label, while `BSSID` is the identity that
should anchor analysis. The environment concentrates on channels `1`, `6`, and `11`. Passive `AP Scan`
gives the coarse map, `Beacon Sniffer` gives per-channel dwell yield, and the two are not interchangeable
metrics - a channel can look important in inventory and still behave differently in a dwell. The active
discovery path is now real on the Flipper product path but, in the current retained runs, returns
`COUNT:0`, so it complements rather than replaces passive inventory.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand what happens beyond AP presence and packet yield, I need the next action because Packet Sniffer starts exposing packet-family activity instead of only beacon-based yield.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concepts: yes
- I can explain why each action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of each action: yes
