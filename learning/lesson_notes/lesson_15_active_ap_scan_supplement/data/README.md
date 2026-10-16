# Lesson 15 Data Bundle

## Current-Hardware Evidence

Current diagnostic runs:

- `experiments/flipper_sd/devrun_2026-06-08_220328_ActScan`
  - `session_27.log`
  - evidence:
    - `TX fgscan -type active -channel 6 -duration 5000`
    - `FGSCAN DONE COUNT:0`
- `experiments/flipper_sd/devrun_2026-06-08_220419_DirScan`
  - `session_28.log`
  - evidence:
    - `TX fgscan -type active -ssid "<redacted-target>" -channel 1 -duration 5000`
    - `FGSCAN DONE COUNT:0`
  - `module_28.jsonl`
    - `transport_kind=active`
    - `requires_allowlist=true`

## Current Lesson Conclusion

Available now:

- active-scan action lifecycle
- active-scan command emission
- active-scan completion count

Not yet retained in this lesson bundle:

- nonzero `FGSCAN RESULT`
- parsed `active_scan_ap` telemetry event

So Lesson 15 is now a real current-hardware evidence lesson, but still at the
`command-path validated, AP-result not yet retained` stage.
