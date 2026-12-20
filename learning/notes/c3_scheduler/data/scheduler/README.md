# Scheduler & Auto Agent — Data Pack

This bundle corresponds to:

- `../scheduler.md` (whole cluster)

Contents:

- `bench_primary/`
  - the retained benchmark scheduler run
- `auto_primary/`
  - the retained bounded auto-policy run
- `v08_2026-10-17/`
  - first real-hardware run of the v0.8 app, recorded to confirm the refactor did
    not change policy behaviour
  - source: `experiments/flipper_sd/devrun_2026-10-17_101533_Auto`
  - 22.4 s run: `AP Scan` -> `Beacon Sniffer` -> `Beacon Sniffer`
  - ESP32 API v2 with all four capabilities (`CSI`, `WIFI_SESSION`,
    `LINK_RSSI`, `RAW_CSI`)
  - the module metadata JSON no longer contains an `auto_allowed` key: the
    always-true field and the old compile-time gating flags were removed.
    Current eligibility is the registry's per-action `auto_eligible` flag plus
    runtime gates (`runnable`, `requires_profile`, `requires_router_session`,
    `requires_allowlist`, capabilities and mission state); most manual actions
    are not auto-eligible
  - compare against `auto_primary/flippergotchi/modules/module_112.jsonl` to see
    that the emitted schema is unchanged apart from that one dropped key

Open these first:

- `bench_primary/flippergotchi/modules/module_75.jsonl`
- `bench_primary/flippergotchi/windows/windows_20.jsonl`
- `auto_primary/flippergotchi/modules/module_112.jsonl`
- `auto_primary/flippergotchi/windows/windows_31.jsonl`
- `v08_2026-10-17/flippergotchi/modules/module_103.jsonl`
- `v08_2026-10-17/flippergotchi/windows/windows_58.jsonl`
## Shared Evidence

Bundles shared with other topics are retained once in `learning/evidence/` rather than copied here:

- [`auto_primary`](../../../../evidence/auto_primary/) — used by the system logs and scheduler topics
