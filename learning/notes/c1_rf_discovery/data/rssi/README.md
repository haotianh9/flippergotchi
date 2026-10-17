# RSSI & Channel Observability - Data Pack

This bundle backs the merged "RSSI & Channel Observability" topic (Lesson 6) in
`rf_discovery.md`.

Unlike the other topics, this topic keeps no separate local bundle — its evidence is the shared
AP-inventory supplement plus the beacon/packet windows already listed under AP Discovery and Frame
Basics. The canonical sources are:

- `experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/`
  — fresh structured AP inventory (strongest observed RSSI per channel)
- `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/` — manual beacon dwell (`windows_28.jsonl`)
- `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/` — benchmark dwell comparison (`windows_20.jsonl`)
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/` — packet-window comparison (`windows_29.jsonl`)

Open these first:

- `supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/flippergotchi/telemetry/session_2.jsonl`
- `devrun_2026-05-23_201230_Beacon/flippergotchi/windows/windows_28.jsonl`
- `devrun_2026-05-23_171419_Bench/flippergotchi/windows/windows_20.jsonl`
- `devrun_2026-05-23_201302_Packet/flippergotchi/windows/windows_29.jsonl`

## Shared Evidence

Bundles shared with other topics are retained once in `learning/evidence/` rather than copied here:

- [`validated_apscan_baseline`](../../../../evidence/validated_apscan_baseline/) — used by the AP discovery and RSSI topics
