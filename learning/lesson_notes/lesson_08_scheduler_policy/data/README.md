# Lesson 08 Data Pack

This bundle corresponds to:

- `docs/lesson_notes/lesson_08_scheduler_policy/lesson_8_scheduler_policy.md`

Contents:

- `bench_primary/`
  - the retained benchmark scheduler run
- `auto_primary/`
  - the retained bounded auto-policy run
- `auto_v08_refactor_2026-10-17/`
  - first real-hardware run of the v0.8 app, recorded to confirm the refactor did
    not change policy behaviour
  - source: `experiments/flipper_sd/devrun_2026-10-17_101533_Auto`
  - 22.4 s run: `AP Scan` -> `Beacon Sniffer` -> `Beacon Sniffer`
  - ESP32 API v2 with all four capabilities (`CSI`, `WIFI_SESSION`,
    `LINK_RSSI`, `RAW_CSI`)
  - the module metadata JSON no longer contains an `auto_allowed` key: the
    always-true field and the compile-time gating flags were removed, so
    auto-eligibility is now decided by runtime readiness only
    (`requires_profile`, `requires_router_session`, `requires_allowlist`,
    `runnable`)
  - compare against `auto_primary/flippergotchi/modules/module_112.jsonl` to see
    that the emitted schema is unchanged apart from that one dropped key

Open these first:

- `bench_primary/flippergotchi/modules/module_75.jsonl`
- `bench_primary/flippergotchi/windows/windows_20.jsonl`
- `auto_primary/flippergotchi/modules/module_112.jsonl`
- `auto_primary/flippergotchi/windows/windows_31.jsonl`
- `auto_v08_refactor_2026-10-17/flippergotchi/modules/module_103.jsonl`
- `auto_v08_refactor_2026-10-17/flippergotchi/windows/windows_58.jsonl`
## Shared Evidence

These bundles are retained once in `learning/evidence/` and referenced by several
lessons, so this lesson does not carry its own copy:

- [`auto_primary`](../../../evidence/auto_primary/) — used by Lesson 00, Lesson 08
