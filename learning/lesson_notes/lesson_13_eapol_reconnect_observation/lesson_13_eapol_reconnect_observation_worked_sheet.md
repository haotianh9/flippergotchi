# Lesson 13 Worked Study Sheet - EAPOL And WPA Reconnect Observation

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 13 - EAPOL And WPA Reconnect Observation

## 1. Theory Keywords

- `EAPOL`: link-layer security exchange.
- `reconnect`: a station re-establishes a Wi-Fi session.
- `channel accuracy`: a reconnect capture can fail if the sniffer is pinned to the wrong channel.
- `layering`: Wi-Fi security and HTTPS belong to different layers.
- `counter evidence`: a count is not the same as a full frame decode.
- `controlled trigger`: a bounded owned-network way to provoke reconnect behavior.

## 2. Retained Runs Used

- `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data/manual_reconnect_primary_2026-06-17`
- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink`
- optional `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth`
- curated bundle:
  - `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data`

## 3. Files Opened

- `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data/manual_reconnect_primary_2026-06-17/flippergotchi/modules/module_87.jsonl`
- `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data/manual_reconnect_primary_2026-06-17/flippergotchi/windows/windows_47.jsonl`
- `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data/manual_reconnect_primary_2026-06-17/flippergotchi/logs/session_87.log`
- `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data/manual_reconnect_primary_2026-06-17/flippergotchi/raw_frames/session_25.pcap`
- `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data/manual_reconnect_primary_2026-06-17/raw_pcap_summary.json`
- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/flippergotchi/telemetry/session_106.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/flippergotchi/logs/session_106.log`

## 4. Key Table Or Diagram

| Signal | Retained Value |
| --- | --- |
| `observed_eapol` in `module_87.jsonl` | 8 |
| `eapol` in `windows_47.jsonl` | 8 |
| `Complete EAPOL` in `session_87.log` | 1 |
| raw `eapol_like_frames` in `session_25.pcap` | 8 |
| capture channel | 11 |
| target BSSID | `<redacted-bssid>` |
| router connect lifecycle | present |
| controlled reconnect trigger path | available separately through the bounded deauth lab |

## 5. What This Action Actually Observed

- The successful retained run used `EAPOL Capture Manual`, not only a generic packet sniff.
- The run observed eight `EAPOL` frames during one passive manual reconnect window.
- The raw bounded `.pcap` retained eight `EAPOL-like` data frames, so this is not just a counter with no packet artifact behind it.
- The session log also showed `Complete EAPOL: 1`, which means one full 4-way sequence was recognized by the firmware handshake tracker.
- The router retained run observed the station-side connection lifecycle clearly.
- A key practical lesson from this run is that the capture only worked after correcting the target from stale `channel 6` to actual `channel 11`.
- Together, these runs are enough to teach the difference between reconnect-related Wi-Fi evidence and payload inspection.
- The optional controlled deauth context can help motivate reconnect scenarios, but it is not the core of the lesson.

## 6. What This Action Still Could Not Observe

- It did not decode full higher-layer traffic.
- It did not provide a raw handshake-analysis workflow.
- It did not justify treating Wi-Fi security and HTTPS as the same layer.
- It did not turn the retained handshake bytes into arbitrary payload decryption.

## 7. Signal And Telemetry Notes

- `module_87.jsonl` is the key module-level source for `observed_eapol = 8`.
- `windows_47.jsonl` is the key window-level source for `eapol = 8`.
- `session_87.log` is the key operator log because it contains repeated `Received EAPOL: ...` lines and `Complete EAPOL: 1`.
- `raw_pcap_summary.json` is the quickest packet-level confirmation because it reports `data_frames = 8` and `eapol_like_frames = 8`.
- `session_106.jsonl` is the key structured source for router reconnect lifecycle states.
- The raw logs are useful for operator context, but the teaching boundary is already visible in the structured files.

## 8. My Conclusion

Lesson 13 is now much stronger than the earlier rough version. On current hardware, the project can
passively capture real reconnect evidence through the normal Flipper path, including `EAPOL`
counters, repeated `Received EAPOL` log lines, one `Complete EAPOL`, and retained raw packet bytes
whose packet summary classifies all eight data frames as `EAPOL-like`. That is real lesson-grade
evidence. At the same time, it still does not mean the project is decoding arbitrary encrypted
traffic, and that layer boundary remains important.

## 9. Bridge To The Next Lesson

`This lesson was useful, but now I want to compare three things more carefully: window-level counts, bounded retained raw packet bytes, and the stronger raw-monitor ideas discussed in the next lesson.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
