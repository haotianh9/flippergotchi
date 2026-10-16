# Lesson 10 Worked Study Sheet - Router CSI

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 10 - Router CSI

## 1. Theory Keywords

- `router CSI`: CSI gathered during a connected station session.
- `controlled sensing`: sensing with an explicitly chosen AP context.
- `session health`: router lifecycle plus link-RSSI context.
- `csi_source`: structured field distinguishing router versus passive CSI.
- `interleaving`: lifecycle and CSI records appearing in the same retained run.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_200502_CSIRSum`
- `experiments/flipper_sd/devrun_2026-05-23_205324_CSIRRaw`
- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink`
- curated bundle:
  - `docs/lesson_notes/lesson_10_router_csi/data`

## 3. Files Opened

- `experiments/flipper_sd/devrun_2026-05-23_200502_CSIRSum/flippergotchi/telemetry/session_108.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_200502_CSIRSum/flippergotchi/logs/session_108.log`
- `experiments/flipper_sd/devrun_2026-05-23_205324_CSIRRaw/flippergotchi/logs/session_117.log`
- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/flippergotchi/telemetry/session_106.jsonl`

## 4. Key Table Or Diagram

| Layer | What The Retained Run Shows |
| --- | --- |
| lifecycle | `CONNECTING -> GOT_IP -> CONNECTED -> MAINTAIN_ON` |
| link quality | repeated `RSSI_LINK` |
| CSI summary | `4` router `csi_summary` rows, all `LEN=384` |
| raw CSI | raw `CSI_DATA,...` lines retained in the router raw log |

## 5. What This Action Actually Observed

- The retained router CSI run combined a working router session with CSI summary records.
- The CSI source stayed stable because the run was tied to one connected AP.
- The retained data shows why router CSI can be easier to reason about than passive CSI: the network context is controlled and explicit.
- The raw router CSI log still exists for debugging, but the teaching interface remains the structured summary plus router lifecycle signals.

## 6. What This Action Still Could Not Observe

- It did not benchmark many different APs.
- It did not prove general CSI stability across time, hardware, or environments.
- It did not replace the need for passive CSI as a complementary view.
- It did not become a full DSP workflow by itself.

## 7. Signal And Telemetry Notes

- `session_108.jsonl` is the main structured file for this lesson.
- `session_117.log` is important because raw router CSI intentionally stays in raw UART form.
- `session_106.jsonl` is the cleanest comparison point for router lifecycle without CSI.
- This lesson is best understood as "connected session plus CSI" rather than "CSI alone."

## 8. My Conclusion

Lesson 10 shows what connected sensing buys you. The retained router CSI sample is not just another
CSI file; it is a CSI run embedded inside a controlled router session with explicit lifecycle and
link-quality context. That makes it much easier to reason about where the samples came from and why
they are more stable than fully passive observations.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand how active behavior can validate passive beliefs without becoming an unrestricted lab, I need the next lesson because Active Validation is the ground-truth bridge.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
