# Lesson 9 Worked Study Sheet - Router Link Check

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 9 - Router Link Check

## 1. Theory Keywords

- `station session`: the ESP32 joins the AP as a client.
- `WIFI_EVENT`: router lifecycle transition event.
- `WIFI_STATUS`: current router-session state snapshot.
- `RSSI_LINK`: connected-session signal strength.
- `maintain`: bounded reconnect and monitoring behavior for the active router session.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink`
- curated bundle:
  - `docs/lesson_notes/lesson_09_router_link_check/data`

## 3. Files Opened

- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/flippergotchi/telemetry/session_106.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/flippergotchi/logs/session_106.log`
- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/flippergotchi/modules/module_100.jsonl`

## 4. Key Table Or Diagram

| Signal | Example Meaning |
| --- | --- |
| `WIFI_EVENT CONNECTING` | session start |
| `WIFI_EVENT GOT_IP` | association succeeded and IP was assigned |
| `WIFI_STATUS CONNECTED` | stable connected state snapshot |
| `WIFI_EVENT MAINTAIN_ON` | maintain loop enabled |
| `RSSI_LINK` | repeated connected-link RSSI stream |

## 5. What This Action Actually Observed

- The retained run proved that the Flipper path can stage a router session with redacted credentials.
- The session connected to `<redacted-target>`, obtained IP `192.0.2.1`, and stayed on channel `6`.
- The system then emitted a repeated `RSSI_LINK` stream with values between `-43` and `-28 dBm`.
- This is the first lesson where the ESP32 stops being only a passive observer and becomes an active participant in the network.

## 6. What This Action Still Could Not Observe

- It did not explain CSI structure yet.
- It did not describe the broader passive multi-channel environment.
- It did not say anything about scheduler tradeoffs.
- It did not by itself prove router CSI behavior, only router link/session behavior.

## 7. Signal And Telemetry Notes

- `session_106.jsonl` is the main structured file for this lesson.
- `session_106.log` is valuable because it shows the exact command ordering and redacted runtime behavior.
- `module_100.jsonl` confirms that this action is profile-dependent and router-transport based.
- This lesson is the cleanest place to distinguish passive observed RSSI from connected-link RSSI.

## 8. My Conclusion

Lesson 9 marks the transition from passive sensing to active session control. The retained run shows
the whole story clearly: connect, obtain IP, enter maintain mode, and stream link RSSI. That makes
`WIFI_EVENT`, `WIFI_STATUS`, and `RSSI_LINK` much easier to understand than if they were introduced
inside a more complex CSI or auto-policy run.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to see how the connected session changes the sensing signal itself, I need the next lesson because Router CSI adds CSI structure on top of the active router link.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
