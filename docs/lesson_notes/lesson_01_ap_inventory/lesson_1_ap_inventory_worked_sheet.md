# Lesson 1 Worked Study Sheet - AP Inventory

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 1 - AP / SSID / BSSID / Channel / RSSI

## 1. Theory Keywords

- `AP`: the radio endpoint advertising a Wi-Fi network.
- `STA`: the client side that may associate with an AP.
- `SSID`: the network name a human usually sees.
- `BSSID`: the radio identity of one AP instance.
- `channel`: the RF channel on which the AP was observed.
- `RSSI`: observed signal strength at the receiver at capture time.
- `AP Scan`: broad passive inventory of visible AP identities.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_200337_APScan`
- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan`
- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP`
- curated bundle:
  - `docs/lesson_notes/lesson_01_ap_inventory/data`

## 3. Files Opened

- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/flippergotchi/telemetry/session_2.jsonl`
- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/flippergotchi/logs/session_2.log`
- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/flippergotchi/telemetry/session_77.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/flippergotchi/logs/session_77.log`
- `experiments/flipper_sd/devrun_2026-05-23_200337_APScan/flippergotchi/logs/session_105.log`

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

## 5. What This Action Actually Observed

- The fresh structured `APScan` teaching run observed `55` unique AP records.
- Channels `1`, `6`, and `11` dominate the AP inventory in this environment.
- `BSSID` is directly present in the data and is a better unique identifier than `SSID`.
- `Tracked AP` is still discovery-oriented, but its raw log shows `ap -> sta` and `sta -> ap` relationship hints.

## 6. What This Action Still Could Not Observe

- It did not measure beacon interval or dwell-window dynamics.
- It did not summarize packet-type activity such as probes or EAPOL.
- It did not show connected-link RSSI.
- It did not show CSI.

## 7. Signal And Telemetry Notes

- `record_type`: `beacon`
- `kind`: `beacon`
- `channel`: passive observed RF channel
- `rssi`: passive observed RSSI for that AP record
- `bssid`: the most important identifier in this lesson
- `ssid`: useful label, but not a unique identity guarantee
- `status/detail`: not central in this lesson
- `csi_*`: not used in this lesson
- `score_*`: not used in this lesson

## 8. My Conclusion

Lesson 1 shows that FlipperGotchi can already serve as a practical AP inventory tool on the current
hardware stack. The most important insight is that `SSID` is only a label, while `BSSID` is the
identity that should anchor analysis. The current environment is concentrated on channels `1`, `6`,
and `11`, and the strongest observed AP in the fresh structured teaching run is
`<redacted-target> / <redacted-bssid> / ch 6 / -25 dBm`. `Tracked AP` is useful here because it
starts to hint at AP/client relationships, not because it replaces `AP Scan` as the inventory map.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand why APs can be seen repeatedly over time on one channel, I need the next action because Beacon Sniffer adds dwell-window and beacon-yield behavior instead of only coarse AP identity.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
