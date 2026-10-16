# Lesson 6 Worked Study Sheet - RSSI, Channel Quality, And Observability

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 6 - RSSI, Channel Quality, And Observability

## 1. Theory Keywords

- `observed RSSI`: passive signal strength from what the sniffer hears.
- `channel quality`: practical usefulness of a channel for discovery or sensing.
- `yield`: what a bounded dwell actually returns.
- `score`: a multi-factor scheduler value, not just RSSI.
- `link RSSI`: connected-session signal strength, deferred to a later lesson.

## 2. Retained Runs Used

- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan`
- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon`
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet`
- curated bundle:
  - `docs/lesson_notes/lesson_06_rssi_observability/data`

## 3. Files Opened

- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/flippergotchi/telemetry/session_2.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/flippergotchi/windows/windows_28.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/flippergotchi/windows/windows_20.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/flippergotchi/windows/windows_29.jsonl`

## 4. Key Table Or Diagram

| Channel | Strongest AP RSSI | Beacon Evidence | Packet Evidence | Main Lesson |
| --- | ---: | --- | --- | --- |
| 1 | -47 | manual `84`, bench `423` | `2/1/1` for probes/data/EAPOL | moderate strongest RSSI can still yield rich passive evidence |
| 6 | -25 | no matched retained beacon dwell | no retained packet dwell | strongest AP RSSI alone does not finish the ranking |
| 11 | -44 | bench `499`, score `98.25` | no retained packet dwell | weaker strongest RSSI can still win beacon yield |

## 5. What This Action Actually Observed

- The fresh AP inventory supplement proved that channel `6` had the strongest single AP RSSI in the retained teaching dataset.
- The beacon windows proved that channel `11` could still beat channel `1` on dwell yield and score.
- The packet window on channel `1` proved that activity counters and RSSI are not the same signal family.
- Taken together, the retained runs show that "best channel" depends on what you are optimizing for.

## 6. What This Action Still Could Not Observe

- It did not provide connected-link RSSI.
- It did not explain CSI-level channel structure.
- It did not give a universal formula for physical-layer quality.
- It still lacked a matched beacon/packet/CSI set for every channel in the environment.

## 7. Signal And Telemetry Notes

- `AP Scan` is the strongest source for passive per-AP observed RSSI.
- `Beacon Sniffer` windows give `rssi_mean` in a dwell context.
- `Packet Sniffer` windows can have useful activity counters even when `rssi_mean` is not meaningful.
- `score` is the closest retained project signal to "operational usefulness," but it is still policy-shaped rather than purely physical.

## 8. My Conclusion

Lesson 6 makes the project more honest. RSSI matters, but it is not enough to explain why one
channel becomes more useful than another. In the retained data, channel `6` had the strongest
single observed AP, but channel `11` still won one benchmark dwell on beacon yield and score. That
is exactly why the system should not reduce channel choice to a one-number RSSI ranking.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand what signal exists beyond RSSI, I need the next lesson because CSI exposes channel behavior that a single scalar RSSI value cannot capture.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
