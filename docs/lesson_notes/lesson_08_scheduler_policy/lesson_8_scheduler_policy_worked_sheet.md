# Lesson 8 Worked Study Sheet - Scheduler And Auto Agent

This is one filled example using `docs/flippergotchi_wifi_study_template.md`.

---

# Lesson 8 - Scheduler And Auto Agent

## 1. Theory Keywords

- `exploration`: spend time on channels or actions that may reveal something new.
- `exploitation`: revisit places already known to be productive.
- `policy_reason`: the stored explanation for a chosen action.
- `benchmark`: a bounded scheduler-oriented run used for comparison.
- `auto agent`: the integrated policy loop over the action catalog.

## 2. Retained Runs Used

- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto`
- curated bundle:
  - `docs/lesson_notes/lesson_08_scheduler_policy/data`

## 3. Files Opened

- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/flippergotchi/modules/module_75.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/flippergotchi/windows/windows_20.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/flippergotchi/modules/module_112.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/flippergotchi/windows/windows_31.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/flippergotchi/logs/session_118.log`

## 4. Key Table Or Diagram

| Run | Key Decision Pattern |
| --- | --- |
| `Bench` | bootstrap scan, then beacon windows, then passive CSI insertion |
| `Auto` | bootstrap scan, passive observation loop, passive CSI insertion, then more passive observation |

## 5. What This Action Actually Observed

- The benchmark run showed how the scheduler scores channels and revisits productive beacon channels.
- The auto run proved that the system records a policy trace rather than hiding action choices.
- The retained auto run also showed that passive CSI can be scheduled as a periodic first-class action.
- The current retained auto sample stayed inside passive discovery plus passive CSI, which is still useful because it isolates the planner loop.

## 6. What This Action Still Could Not Observe

- It did not prove a universally best scheduler.
- It did not include packet counters in the reward in a strong way yet.
- It did not include router escalation inside this specific bounded retained sample.
- It did not demonstrate full future active-policy integration.

## 7. Signal And Telemetry Notes

- `module_*.jsonl` is the most important structured file family for this lesson.
- `windows_*.jsonl` gives the per-channel evidence that the scheduler was acting on.
- `session_118.log` is useful for matching policy decisions with raw UART behavior.
- This lesson is more about control logic than about one specific RF metric.

## 8. My Conclusion

Lesson 8 makes the project architecture feel intentional. The system is not just running one module
at a time in isolation; it is making bounded decisions about what to do next and recording why.
The retained benchmark and auto runs are enough to show that the current policy is still beacon-
heavy, that passive CSI has already been integrated into the loop, and that better packet-aware
reward design is a sensible next project priority.

## 9. Bridge To The Next Lesson

`This lesson was useful, but to understand what happens when the system stops being only a passive observer, I need the next lesson because Router Link Check turns the ESP32 into a station in a controlled session.`

## 10. Completion Check

- I can explain this lesson's Wi-Fi concept: yes
- I can explain why this action exists in FlipperGotchi: yes
- I can identify the most important output files: yes
- I can explain one limitation of this action: yes
