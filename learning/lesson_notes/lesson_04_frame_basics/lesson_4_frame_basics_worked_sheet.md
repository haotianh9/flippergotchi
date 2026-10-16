# Lesson 4 Worked Study Sheet - Management / Control / Data Frame Basics

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 4 - Management / Control / Data Frame Basics

## 1. Theory Keywords

- `management frame`: Wi-Fi coordination traffic such as beacon, probe, association, authentication, and deauth.
- `control frame`: delivery-support traffic such as ACK, RTS, and CTS.
- `data frame`: encrypted or plaintext carrier of higher-layer traffic.
- `probe request`: client-side attempt to discover candidate APs.
- `EAPOL`: link-layer security exchange associated with join or reconnect behavior.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet`
- curated bundle:
  - `docs/lesson_notes/lesson_04_frame_basics/data`

## 3. Files Opened

- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/flippergotchi/windows/windows_29.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/flippergotchi/logs/session_115.log`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/flippergotchi/telemetry/session_115.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/flippergotchi/modules/module_109.jsonl`

## 4. Key Table Or Diagram

| Observation Layer | Channel | Dwell s | Probes | Data Frames | EAPOL | Beacons |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `sniffraw` packet window | 1 | 5 | 2 | 1 | 1 | 0 |
| bootstrap scan context | 1 | 15 scan stage | -- | -- | -- | 25 rows |

### Practical Information Ranking

| Rank | Packet Family | Why I Care |
| --- | --- | --- |
| 1 | `beacon` | AP identity and passive AP presence |
| 2 | `probe` | client discovery behavior |
| 3 | `assoc / deauth` | session lifecycle |
| 4 | `EAPOL` | security/reconnect hint |
| 5 | `data` | real traffic activity |
| 6 | `control` | deeper airtime/link mechanics |

## 5. What This Action Actually Observed

- The validated packet window on channel `1` saw more than AP presence. It recorded `2` probes, `1` data frame, and `1` EAPOL event.
- The same retained run also preserved the broader AP context through bootstrap telemetry, with `58` structured beacon rows across multiple channels.
- This means the system can distinguish:
  - broad AP inventory context from the scan stage
  - packet-family activity from the dedicated `sniffraw` dwell

## 6. What This Action Still Could Not Observe

- It did not decode full encrypted application payloads.
- It did not provide a full per-frame Wireshark-style 802.11 dissection.
- It did not explain CSI or connected-link state.
- It only provided a short sample window, not a complete long-duration traffic census.

## 7. Signal And Telemetry Notes

- `record_type`: mostly `beacon` in bootstrap telemetry
- `kind`: mostly `beacon` in telemetry, but packet-family counts live in window records
- `channel`: explicit and important because packet windows are channel-bounded
- `rssi`: useful in bootstrap context, not central in the packet counter window
- `bssid` and `ssid`: still important for AP context
- `score_*`: helpful for understanding why the window was worth keeping
- `detail/status`: not the main focus here

## 8. My Conclusion

Lesson 4 is where the project stops being only an AP-mapping tool. `Packet Sniffer` still begins
with coarse AP context, but its important retained result is the packet-family counter window. In
this run, even a short five-second dwell already captured probes, a data-frame event, and an EAPOL
event. That is enough to teach the difference between "an AP exists here" and "traffic activity is
happening here."

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand whether packet activity really means client presence, I need the next lesson because station observation is sparse, indirect, and not guaranteed on every passive run.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
