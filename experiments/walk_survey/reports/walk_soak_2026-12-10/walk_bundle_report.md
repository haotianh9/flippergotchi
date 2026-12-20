# Walk bundle report

Report version: `walk-bundle-report-v1` · bundles: 1

This report is offline and exploratory. It does not tune the scheduler, claim a multi-location result, or treat missing evidence as a zero.

## experiments/walk_survey/devrun_2026-12-10_223806_Walk

- Manifest: **unavailable** — run_info.json predates portable checksums; raw artifacts are covered by evidence-policy ignore rules, not verified here
- Duration: 1799598 ms (ticks 8649564–10449162)
- Discoveries: 153 unique BSSIDs · **5.101 per minute**
- Channel coverage: walk [1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14] · scheduler [1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14] · telemetry [1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14] · union [1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14]
- UART: dropped 135889 cumulative · queue peak 2051 · parser errors 0
- Incomplete records: **0** — {"json_parse_errors": 0, "telemetry_rows_missing_bssid": 0, "walk_windows_missing_time": 0, "window_records_missing_choice_reason": 0}
- Radio cleanup observed: **yes** · startup recovery 1 · commands ["stopscan"]

### Scheduler decisions

- Status: **available**
- Window records: 107 (scheduler-driven: 107)
- On-device branch usage: available — {"no-candidates": 1, "score-coverage": 95, "unvisited-observed": 11}
- Score-branch windows: on-device 95 · replay 106
- Replay branch usage: {"score-coverage": 106}
- Replay agreement: 4.7% over 106 comparable decisions

Device counts come from retained choice_reason values; replay counts come from the Python port. No policy tuning is performed by this report.

### Analyzer highlights

- RF context segments: 1 · MARK events: 5
- First crackable material available: yes · tick-aligned: no
- A/B decision: **exploratory** · classification: moving exploratory blocks — not a stationary multi-location result
- Reliability gate: no · co-primary gate: unavailable
