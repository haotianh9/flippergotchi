# Lesson 11 Worked Study Sheet - Active Validation

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 11 - Active Validation

## 1. Theory Keywords

- `ground truth`: checking whether a passive belief is actually correct.
- `passive validation dwell`: fixed-channel `sniffbeacon` check with no packet injection.
- `allowlist`: default deauth boundary, not the default validation boundary in v0.7.
- `bounded dwell`: fixed, limited observation window.
- `auditable metadata`: phase records that explain what happened.
- `chosen target`: the AP belief you want to verify on a fixed channel.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_180047_Validate`
- curated bundle:
  - `docs/lesson_notes/lesson_11_active_validation/data`

## 3. Files Opened

- `experiments/flipper_sd/devrun_2026-05-23_180047_Validate/flippergotchi/modules/module_80.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_180047_Validate/flippergotchi/logs/session_86.log`
- `experiments/flipper_sd/devrun_2026-05-23_180047_Validate/flippergotchi/telemetry/session_86.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_180047_Validate/run_info.json`

## 4. Key Table Or Diagram

| Target | Channel | Observed? | Observed RSSI |
| --- | ---: | --- | ---: |
| `<redacted-target> / <redacted-bssid>` | 1 | yes | -47 |

## 5. What This Action Actually Observed

- The retained run staged an owned AP target, moved to the fixed channel, and performed a bounded validation dwell.
- On the air, the action stayed passive:
  - `channel -s 1`
  - `sniffbeacon`
- The target was observed successfully, so the passive belief about that AP could be grounded against a controlled active check.
- The word `active` here names the validation role in the workflow, not RF transmission.
- The module file records the action phases more clearly than the raw telemetry flood.
- This is a bridge between passive discovery and explicit validation reasoning, not an attack workflow.

## 6. What This Action Still Could Not Observe

- It did not justify unrestricted active experimentation.
- It did not validate every AP in the environment.
- It did not say anything about deauth or reconnect behavior.
- It did not replace the need for passive multi-channel sensing.

## 7. Signal And Telemetry Notes

- `module_80.jsonl` is the most important structured file in this lesson.
- `session_86.log` is useful because it shows the concrete bounded sniff flow.
- `session_86.jsonl` is more like the evidence stream surrounding the validation dwell.
- This lesson is about auditability and target confirmation more than about raw packet variety.

## 8. My Conclusion

Lesson 11 makes the role of active behavior much clearer. The point is not to turn the project into
an unrestricted active lab. In v0.7 the validation dwell itself stays passive on the air, and that
is exactly why it should stay clearly separate from deauth. Validation can default to no
allowlist; deauth must keep the allowlist. That separation is what keeps the project logic clear.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand why deauth is treated differently, I need the next lesson because Controlled Deauth Lab is a separate, stricter, manual-only boundary.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
