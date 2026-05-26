# Lesson 13 Worked Study Sheet - EAPOL And WPA Reconnect Observation

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 13 - EAPOL And WPA Reconnect Observation

## 1. Theory Keywords

- `EAPOL`: link-layer security exchange.
- `reconnect`: a station re-establishes a Wi-Fi session.
- `layering`: Wi-Fi security and HTTPS belong to different layers.
- `counter evidence`: a count is not the same as a full frame decode.
- `controlled trigger`: a bounded owned-network way to provoke reconnect behavior.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet`
- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink`
- optional `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth`
- curated bundle:
  - `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data`

## 3. Files Opened

- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/flippergotchi/windows/windows_29.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/flippergotchi/logs/session_115.log`
- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/flippergotchi/telemetry/session_106.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/flippergotchi/logs/session_106.log`

## 4. Key Table Or Diagram

| Signal | Retained Value |
| --- | --- |
| `eapol` packet counter | 1 |
| router connect lifecycle | present |
| controlled reconnect trigger path | available separately through the bounded deauth lab |

## 5. What This Action Actually Observed

- The packet retained run observed one `EAPOL` event in a short dwell.
- The router retained run observed the station-side connection lifecycle clearly.
- Together, those two runs are enough to teach the difference between reconnect-related Wi-Fi evidence and payload inspection.
- The optional controlled deauth context can help motivate reconnect scenarios, but it is not the core of the lesson.

## 6. What This Action Still Could Not Observe

- It did not decode full higher-layer traffic.
- It did not provide a raw handshake-analysis workflow.
- It did not justify treating Wi-Fi security and HTTPS as the same layer.
- It did not turn one `EAPOL` count into a full protocol transcript.

## 7. Signal And Telemetry Notes

- `windows_29.jsonl` is the key structured source for the `EAPOL` count.
- `session_106.jsonl` is the key structured source for router reconnect lifecycle states.
- The raw logs are useful for operator context, but the teaching boundary is already visible in the structured files.

## 8. My Conclusion

Lesson 13 clarifies an easy confusion point. The project can observe evidence related to Wi-Fi
security and reconnect behavior, but that does not mean it is decoding arbitrary encrypted traffic.
The retained data is enough to make that layer boundary concrete and worth remembering.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand what the Wireshark export really is, I need the next lesson because the project's PCAP path wraps structured JSON telemetry instead of raw 802.11 frames.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
