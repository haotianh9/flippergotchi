# Walk bundle report

Report version: `walk-bundle-report-v1` · bundles: 3

This report is offline and exploratory. It does not tune the scheduler, claim a multi-location result, or treat missing evidence as a zero.

## experiments/walk_survey/live_validation_2026-12-10/devrun_2026-12-10_201428_Beacon

- Manifest: **unavailable** — run_info.json predates portable checksums; raw artifacts are covered by evidence-policy ignore rules, not verified here
- Duration: 14515 ms (ticks 31899–46414)
- Discoveries: 39 unique BSSIDs · **161.213 per minute**
- Channel coverage: walk [] · scheduler [] · telemetry [1, 3, 4, 5, 6, 11, 13] · union [1, 3, 4, 5, 6, 11, 13]
- UART: dropped 0 cumulative · queue peak 0 · parser errors 0
- Incomplete records: **0** — {"json_parse_errors": 0, "telemetry_rows_missing_bssid": 0, "walk_windows_missing_time": 0, "window_records_missing_choice_reason": 0}
- Radio cleanup observed: **yes** · startup recovery 1 · commands ["stopscan"]

### Scheduler decisions

- Status: **unavailable**
- Reason: no scheduler-window records found; branch usage cannot be inferred

### Analyzer highlights

- RF context segments: 0 · MARK events: 0
- First crackable material available: no · tick-aligned: no
- A/B decision: **insufficient-data** · classification: insufficient paired data — cannot judge A/B effect
- Reliability gate: no · co-primary gate: unavailable

## experiments/walk_survey/live_validation_2026-12-10/devrun_2026-12-10_201507_RLink

- Manifest: **unavailable** — run_info.json predates portable checksums; raw artifacts are covered by evidence-policy ignore rules, not verified here
- Duration: 14430 ms (ticks 70253–84683)
- Discoveries: 0 unique BSSIDs · **0.0 per minute**
- Channel coverage: walk [] · scheduler [] · telemetry [11] · union [11]
- UART: dropped 0 cumulative · queue peak 0 · parser errors 0
- Incomplete records: **0** — {"json_parse_errors": 0, "telemetry_rows_missing_bssid": 0, "walk_windows_missing_time": 0, "window_records_missing_choice_reason": 0}
- Radio cleanup observed: **yes** · startup recovery 1 · commands ["stopscan", "wifi -disconnect"]

### Scheduler decisions

- Status: **unavailable**
- Reason: no scheduler-window records found; branch usage cannot be inferred

### Analyzer highlights

- RF context segments: 0 · MARK events: 0
- First crackable material available: no · tick-aligned: no
- A/B decision: **insufficient-data** · classification: insufficient paired data — cannot judge A/B effect
- Reliability gate: no · co-primary gate: unavailable

## experiments/walk_survey/live_validation_2026-12-10/devrun_2026-12-10_201624_Beacon

- Manifest: **unavailable** — run_info.json predates portable checksums; raw artifacts are covered by evidence-policy ignore rules, not verified here
- Duration: 14359 ms (ticks 146565–160924)
- Discoveries: 39 unique BSSIDs · **162.964 per minute**
- Channel coverage: walk [] · scheduler [] · telemetry [1, 3, 4, 6, 10, 11, 13] · union [1, 3, 4, 6, 10, 11, 13]
- UART: dropped 0 cumulative · queue peak 0 · parser errors 0
- Incomplete records: **0** — {"json_parse_errors": 0, "telemetry_rows_missing_bssid": 0, "walk_windows_missing_time": 0, "window_records_missing_choice_reason": 0}
- Radio cleanup observed: **yes** · startup recovery 1 · commands ["stopscan"]

### Scheduler decisions

- Status: **unavailable**
- Reason: no scheduler-window records found; branch usage cannot be inferred

### Analyzer highlights

- RF context segments: 0 · MARK events: 0
- First crackable material available: no · tick-aligned: no
- A/B decision: **insufficient-data** · classification: insufficient paired data — cannot judge A/B effect
- Reliability gate: no · co-primary gate: unavailable
