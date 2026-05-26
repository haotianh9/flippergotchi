# Lesson 3 Worked Study Sheet - AP Scan Vs Beacon Sniffer

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 3 - AP Scan Vs Beacon Sniffer

## 1. Theory Keywords

- `coarse map`: broad inventory of what exists.
- `window yield`: what a bounded dwell actually returns.
- `candidate channel`: a channel worth revisiting later.
- `scanall`: coarse passive inventory stage.
- `sniffbeacon`: short passive dwell stage for yield.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_200337_APScan`
- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan`
- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon`
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench`
- curated bundle:
  - `docs/lesson_notes/lesson_03_ap_scan_vs_beacon/data`

## 3. Files Opened

- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/flippergotchi/telemetry/session_2.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_200337_APScan/flippergotchi/logs/session_105.log`
- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/flippergotchi/windows/windows_28.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/flippergotchi/windows/windows_20.jsonl`

## 4. Key Table Or Diagram

| Channel | Fresh AP Inventory Unique APs | Manual Beacon Beacons | Bench Beacon Beacons |
| --- | ---: | ---: | ---: |
| 1 | 20 | 84 | 423 |
| 11 | 14 | -- | 499 |
| 6 | 14 | -- | -- |
| 3 | 1 | -- | -- |

## 5. What This Action Actually Observed

- `AP Scan` provided the list of candidate channels and AP identities.
- `Beacon Sniffer` provided time-window yield after channel selection.
- Channel `11` had fewer unique APs than channel `1` in the fresh inventory, but one benchmark dwell on `11` produced more beacons than one benchmark dwell on `1`.
- The system really is doing two different jobs here, not the same job twice.

## 6. What This Action Still Could Not Observe

- It still did not explain packet-type composition.
- It still did not show connected-link state.
- It still did not show CSI.
- It could not make a matched short-window comparison for every inventory-important channel in the retained runs.

## 7. Signal And Telemetry Notes

- `record_type`: `beacon` in the structured AP inventory supplement
- `kind`: `beacon`
- `channel`: both coarse inventory and dwell context matter
- `rssi`: useful, but not the whole comparison
- `bssid`: the identity layer for the coarse map
- `ssid`: label only
- `status/detail`: not central in this lesson
- `csi_*`: not used in this lesson
- `score_*`: indirectly important through window-level scheduling

## 8. My Conclusion

Lesson 3 makes the system architecture intuitive. `AP Scan` tells me what exists and where I might
want to look. `Beacon Sniffer` tells me what a short passive dwell actually yields on a chosen
channel. The most useful insight is that these are not identical metrics: a channel can look
important in coarse inventory and still behave differently in a dwell window.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand what happens beyond AP presence, I need the next action because Packet Sniffer starts exposing packet-family activity instead of only beacon-based yield.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
