# CSI: Passive vs Router — Data Pack

This bundle backs the merged *CSI: Passive vs Router* topic (former Lessons 7 and 10) in
`../rf_discovery.md` (Topic 5).

Contents:

- `summary_retained/`
  - passive `CSI_SUM` summary records — structured `csi_summary` rows, `SRC: passive`
- `raw_retained/`
  - passive `CSI_DATA,...` raw lines, retained in the raw log only (not promoted to the compact schema)
- `router_summary/`
  - router-linked `CSI_SUM` summary records — `SRC: router`, one controlled AP BSSID
- `router_raw/`
  - router `CSI_DATA,...` raw lines, raw log only
- `live_2026-05-25/`
  - accepted fresh passive comparison run; `14` structured `csi_summary` records on channel 6,
    RSSI `-82` to `-33 dBm`, `csi_len` `128`/`256`

Canonical experiment-store sources:

- `experiments/flipper_sd/devrun_2026-05-23_200435_CSIPSum`
- `experiments/flipper_sd/devrun_2026-05-23_200535_CSIPRaw`
- `experiments/flipper_sd/devrun_2026-05-23_200502_CSIRSum`
- `experiments/flipper_sd/devrun_2026-05-23_205324_CSIRRaw`
- `experiments/flipper_sd/supplemental/refresh_2026-05-25/accepted/devrun_2026-05-25_174330_CSIPSum`

Open these first:

- `summary_retained/flippergotchi/telemetry/session_107.jsonl`
- `router_summary/flippergotchi/telemetry/session_108.jsonl`
- `live_2026-05-25/flippergotchi/telemetry/session_117.jsonl`
- `raw_retained/flippergotchi/logs/session_109.log`
- `router_raw/flippergotchi/logs/session_117.log`

What the pack proves:

- passive CSI sees whatever nearby frames satisfy the passive capture path, so source identity varies
  frame to frame
- router CSI is tied to a controlled station session, so its source identity is a single BSSID and its
  RSSI is far more stable
- summary and raw are **different products**, not two views of one file: only `CSI_SUM` reaches the
  compact schema, while `CSI_DATA` stays in the raw log

Boundary: CSI is a signal-layer observation, not a decoding path. Nothing here recovers payloads, and
the raw form is intentionally left unparsed.
