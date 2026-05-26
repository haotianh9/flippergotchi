# Lesson 7 Worked Study Sheet - CSI

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 7 - CSI

## 1. Theory Keywords

- `CSI`: channel-state information.
- `subcarrier response`: structure that RSSI alone cannot express.
- `noise floor`: background noise estimate associated with the sample.
- `first_word_invalid`: a validity flag carried in the CSI summary.
- `summary vs raw`: compact parsed telemetry versus retained raw UART payloads.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_200435_CSIPSum`
- `experiments/flipper_sd/devrun_2026-05-23_200535_CSIPRaw`
- `experiments/flipper_sd/devrun_2026-05-23_200502_CSIRSum`
- `experiments/flipper_sd/devrun_2026-05-23_205324_CSIRRaw`
- curated bundle:
  - `docs/lesson_notes/lesson_07_csi/data`

## 3. Files Opened

- `experiments/flipper_sd/devrun_2026-05-23_200435_CSIPSum/flippergotchi/telemetry/session_107.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_200535_CSIPRaw/flippergotchi/logs/session_109.log`
- `experiments/flipper_sd/devrun_2026-05-23_200502_CSIRSum/flippergotchi/telemetry/session_108.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_205324_CSIRRaw/flippergotchi/logs/session_117.log`

## 4. Key Table Or Diagram

| Mode | Count | Typical RSSI | Typical LEN | Source Pattern |
| --- | ---: | ---: | ---: | --- |
| Passive summary | 5 | -32 to -79 | 128 or 256 | multiple observed MACs |
| Router summary | 4 | -34 | 384 | one AP BSSID |
| Passive raw | raw log only | present | present | unparsed `CSI_DATA,...` |
| Router raw | raw log only | present | present | unparsed `CSI_DATA,...` |

## 5. What This Action Actually Observed

- Passive summary captured several CSI summaries from multiple observed sources on channel `6`.
- Router summary captured stable CSI summaries from the connected AP during an active router session.
- Raw CSI remained in the raw UART logs rather than being promoted into the same compact telemetry schema.
- The retained data shows that CSI gives more structure than RSSI because it carries length, amplitude statistics, noise floor, and validity flags.

## 6. What This Action Still Could Not Observe

- It did not provide a full DSP analysis pipeline.
- It did not prove any environment-inference model by itself.
- It did not make raw CSI the main structured UI signal.
- It did not replace the need for context from passive discovery or router lifecycle data.

## 7. Signal And Telemetry Notes

- `csi_summary` is the main structured event type for this lesson.
- `rssi` is still present, but it is no longer the only interesting field.
- `csi_len`, `csi_amp_mean_x100`, `csi_amp_std_x100`, `noise_floor`, `first_word_invalid`, and `csi_source` are the core fields.
- Raw `CSI_DATA,...` lines are evidence, not the main structured teaching interface.

## 8. My Conclusion

Lesson 7 is where the project clearly moves beyond scalar signal strength. The passive retained run
shows mixed CSI samples from observed traffic, while the router retained run shows more stable CSI
from a controlled session. That makes the passive/router distinction intuitive, and it also shows
why `CSI_SUM` is the right structured teaching layer while raw `CSI_DATA` stays in the raw log.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand how the system chooses where and when to collect signals, I need the next lesson because CSI still depends on a scheduling and policy layer.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
