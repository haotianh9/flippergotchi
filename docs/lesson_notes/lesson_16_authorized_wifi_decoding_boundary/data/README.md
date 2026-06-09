# Lesson 16 Data Bundle

## Accepted Known-Profile Validation Evidence

- `authorized_profile_validation_2026-06-08/`
  - source:
    - `experiments/flipper_sd/devrun_2026-06-08_205719_RLink`
  - key files:
    - `session_7.log`
    - `module_7.jsonl`
    - `start_debug.txt`
    - `run_info.json`
  - key result:
    - the saved selected profile for `<redacted-target>` really associates
    - the raw log includes a real IP address and gateway

## Additional Current-Hardware Diagnostics

- `experiments/flipper_sd/devrun_2026-06-08_215425_RSpeed`
- `experiments/flipper_sd/devrun_2026-06-08_220054_RSpeed`
- `experiments/flipper_sd/devrun_2026-06-08_221844_RSpeed`

These runs are useful because they show the richer v0.7 router-session telemetry path:

- `FGCAP`
- `link_ping`
- throughput command emission

## Lesson 16 Teaching Point

Known-profile data is different from passive-only data because it can produce:

- router-session state
- IP/gateway evidence
- `RSSI_LINK`
- `link_ping`

Passive-only data cannot produce those artifacts.
