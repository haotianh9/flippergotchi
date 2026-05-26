# Lesson 2 Worked Study Sheet - Beacon And AP Presence

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 2 - Beacon And AP Presence

## 1. Theory Keywords

- `beacon`: periodic AP advertisement frame.
- `passive sniffing`: listening without joining the network.
- `channel dwell`: bounded listening time on one RF channel.
- `aps_seen`: AP identities observed during one dwell.
- `new_in_window`: AP observations counted as new within that dwell.
- `new_in_session`: AP observations that are truly new to the current session.
- `known_repeat`: repeated observations of already-known APs.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon`
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto`
- curated bundle:
  - `docs/lesson_notes/lesson_02_beacon_and_ap_presence/data`

## 3. Files Opened

- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/flippergotchi/windows/windows_28.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/flippergotchi/logs/session_114.log`
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/flippergotchi/windows/windows_20.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/flippergotchi/windows/windows_31.jsonl`

## 4. Key Table Or Diagram

### Manual Beacon Window

| Channel | Dwell s | Beacons | APs Seen | New In Window | New In Session | Known Repeat | Score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 5 | 84 | 23 | 23 | 3 | 81 | 24.99 |

### Benchmark And Auto Comparison

| Run | Channel | Beacons | APs Seen | New In Session | Known Repeat | Score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `Bench` | 11 | 499 | 21 | 1 | 498 | 98.25 |
| `Bench` | 1 | 423 | 31 | 10 | 413 | 91.27 |
| `Auto` | 1 | 277 | 30 | 8 | 269 | 63.82 |
| `Auto` | 11 | 215 | 16 | 0 | 215 | 45.45 |
| `Auto` | 3 | 77 | 3 | 0 | 77 | 17.50 |

## 5. What This Action Actually Observed

- The manual `Beacon Sniffer` run really performed a 5-second dwell on channel `1`.
- That one dwell saw `84` beacons and `23` APs.
- `Bench` and `Auto` show that channels `1` and `11` are both high-yield beacon channels in the retained data.
- The scheduler distinguishes strong and weak channels by more than one count.

## 6. What This Action Still Could Not Observe

- It did not separate packet families such as probes or EAPOL.
- It did not show connected-link state.
- It did not show CSI.

## 7. Signal And Telemetry Notes

- `record_type`: not the main file family here; `window` records matter more
- `kind`: not central in this lesson
- `channel`: dwell channel
- `rssi`: useful as context, but not the main lesson output
- `bssid`: present in raw/telemetry, but window summary is the focus
- `ssid`: present in raw/telemetry, but window summary is the focus
- `status/detail`: not central in this lesson
- `csi_*`: not used in this lesson
- `score_*`: very important here because they explain scheduler preference

## 8. My Conclusion

Lesson 2 shows why passive beacon observation is enough to build a meaningful first-stage scheduler.
The key point is not just that APs can be seen without joining, but that dwell windows reveal
differences in beacon density, novelty, and repetition. In the retained runs, channels `1` and `11`
both look strong, while channel `3` is much weaker in the `Auto` example.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand why AP Scan and Beacon Sniffer are not interchangeable, I need the next action because AP Scan gives a coarse map while Beacon Sniffer gives a time-window yield view.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
