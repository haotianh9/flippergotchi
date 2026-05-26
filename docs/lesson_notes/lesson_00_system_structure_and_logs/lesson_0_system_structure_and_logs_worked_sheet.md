# Lesson 0 Worked Study Sheet - System Structure And Log Flow

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 0 - System Structure And Log Flow

## 1. Theory Keywords

- `orchestration`: the Flipper app decides what to run and what to store.
- `UART`: the live text transport between Flipper and ESP32 firmware.
- `raw log`: the unparsed UART stream retained on the Flipper SD card.
- `telemetry`: structured per-event JSON records derived from the raw stream.
- `window`: aggregate dwell-level or scheduler-level summary records.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto`
- `experiments/flipper_sd/devrun_2026-05-23_200337_APScan`
- curated bundle:
  - `docs/lesson_notes/lesson_00_system_structure_and_logs/data`

## 3. Files Opened

- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/run_info.json`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/flippergotchi/logs/session_118.log`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/flippergotchi/telemetry/session_118.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/flippergotchi/windows/windows_31.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/flippergotchi/modules/module_112.jsonl`
- `tools/export_wireshark.py`

## 4. Key Table Or Diagram

| Artifact Family | Example File | Count In Retained Auto Run |
| --- | --- | ---: |
| raw log | `session_118.log` | 764 lines |
| telemetry | `session_118.jsonl` | 659 records |
| windows | `windows_31.jsonl` | 3 records |
| modules | `module_112.jsonl` | 7 records |

## 5. What This Action Actually Observed

- The retained auto run produced all four main output families used by the project.
- The raw log kept the original UART text stream.
- The telemetry file kept structured event records.
- The window file kept higher-level dwell summaries.
- The module file kept action and policy metadata.

## 6. What This Action Still Could Not Observe

- It did not by itself explain AP identity semantics.
- It did not explain CSI interpretation.
- It did not explain packet-family semantics.
- It did not replace the need to inspect the later lesson-specific runs.

## 7. Signal And Telemetry Notes

- `record_type`: the main event classifier in telemetry JSONL.
- `kind`: often mirrors the event family such as `beacon` or `csi_summary`.
- `channel`: may appear in telemetry and windows, but not every file family uses it the same way.
- `rssi`: appears only when the underlying action emits signal-bearing records.
- `bssid` and `ssid`: action-dependent, not universal to every record.
- `status/detail`: especially important in router-state lessons later.
- `csi_*`: only present for CSI-related records.
- `score_*`: most visible in windows JSONL.

## 8. My Conclusion

Lesson 0 is important because it prevents confusion later. The system does not produce one giant log
file and ask the learner to guess what matters. Instead, it splits the retained evidence into raw
UART text, structured telemetry, dwell windows, and module metadata. Once that storage model is
clear, the later Wi-Fi lessons become much easier to follow.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand what the system is actually observing first, I need the next lesson because AP Scan introduces SSID, BSSID, channel, and RSSI as the core passive inventory concepts.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
