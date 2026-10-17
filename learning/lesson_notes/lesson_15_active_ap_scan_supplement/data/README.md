# Lesson 15 Data Bundle

## Curated Local Bundles

- `active_scan_primary_2026-06-08/`
  - local curated copy of the two current-hardware active-scan runs
  - `devrun_2026-06-08_220328_ActScan/flippergotchi/logs/session_27.log`
    - `TX fgscan -type active -channel 6 -duration 5000`
    - `FGSCAN DONE COUNT:0`
  - `devrun_2026-06-08_220419_DirScan/flippergotchi/logs/session_28.log`
    - `TX fgscan -type active -ssid "<redacted-target>" -channel 1 -duration 5000`
    - `FGSCAN DONE COUNT:0`
  - `devrun_2026-06-08_220419_DirScan/flippergotchi/modules/module_28.jsonl`
    - `transport_kind=active`
    - `requires_allowlist=true`

## Experiment Store Sources

Current diagnostic runs live in the experiment store:

- `experiments/flipper_sd/devrun_2026-06-08_220328_ActScan`
- `experiments/flipper_sd/devrun_2026-06-08_220419_DirScan`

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
