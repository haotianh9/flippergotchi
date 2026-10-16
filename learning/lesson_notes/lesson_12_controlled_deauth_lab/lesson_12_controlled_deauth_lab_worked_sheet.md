# Lesson 12 Worked Study Sheet - Controlled Deauth Lab

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 12 - Controlled Deauth Lab

## 1. Theory Keywords

- `deauth`: a Wi-Fi management action that forces session teardown behavior.
- `manual trigger`: the operator must explicitly start it.
- `bounded trial`: hard time cap rather than open-ended execution.
- `allowlist`: the action is constrained to owned targets.
- `audit trail`: structured metadata proving what happened and when.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth`
- curated bundle:
  - `docs/lesson_notes/lesson_12_controlled_deauth_lab/data`

## 3. Files Opened

- `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth/flippergotchi/modules/module_73.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth/flippergotchi/logs/session_79.log`
- `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth/flippergotchi/telemetry/session_79.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth/run_info.json`

## 4. Key Table Or Diagram

| Control | Retained Evidence |
| --- | --- |
| manual start | `armed` phase in module log |
| allowlisted owned target | fixed BSSID `<redacted-bssid>` |
| bounded duration | `trial_ms = 1000` |
| explicit completion | `complete` phase with time limit reached |

## 5. What This Action Actually Observed

- The retained run demonstrated a controlled, bounded deauth lab path against an owned target.
- The module log is the clearest evidence that this was not a free-running or hidden behavior.
- The raw log shows the exact command and stop sequence.
- The educational value is in constraints and auditability, not in normalizing deauth as a default sensing action.

## 6. What This Action Still Could Not Observe

- It did not justify using deauth outside owned-network conditions.
- It did not belong in the default auto loop.
- It did not replace active validation as the main ground-truth action.
- It did not by itself explain reconnect evidence unless paired with other lessons.

## 7. Signal And Telemetry Notes

- `module_73.jsonl` is the most important artifact for this lesson.
- `session_79.log` shows the actual deauth command path.
- `session_79.jsonl` is less important than the module log for the teaching goal here.
- This lesson is more about policy and control boundaries than about RF diversity.

## 8. My Conclusion

Lesson 12 keeps the project honest. Controlled deauth is present, but it is isolated from the
default sensing flow and documented as a manual, bounded owned-network lab. That is exactly the
right place for it in this course.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand reconnect-related Wi-Fi evidence without making deauth the center of the course, I need the next lesson because EAPOL and reconnect observation can be studied more broadly.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
