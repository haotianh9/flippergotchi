# Walk Survey (Issue #1) — one-start passive field survey

Walk Survey is the on-device, one-start collector described in
[GitHub Issue #1 — One-start walk-along passive multi-site Survey](https://github.com/haotianh9/flippergotchi/issues/1).
It is a distinct receive-only Survey capture profile, **not** the ordinary Auto mission.

> **Status (2026-11-20): schema v2 implemented and build-verified; hardware smoke of the
> earlier MVP passed.** The expanded schema, pseudonymous export, AB/BA crossover, safety
> stops and analysis gates are implemented and test-covered. A new hardware run with the
> v2 firmware is required before claiming those additions are field-validated. The ≥30-minute
> walk, synthetic UART stress run and multi-site confirmatory A/B remain **not executed**.

## Why a separate mode

The ordinary Auto agent stops at 10 minutes / 60 cycles and may run allowlisted active
tests. Walk Survey instead:

- sets mission `budget_ms = 0`, `max_cycles = 0`, marginal-floor stop `0` — no
  discovery-based early stop;
- sets `passive_only` on the policy context. The registry-level gate rejects every
  non-passive-transport action before allowlist checks, so an owned target appearing
  mid-walk cannot widen permissions;
- uses explicit battery / SD-space / optional-duration **safety stops**, which are unrelated
  to the deferred marginal-value rule;
- writes pseudonymous telemetry by default: BSSIDs become `ap_xxxxxxxx` session hashes,
  SSIDs and free-text detail/IP fields are blanked.

## On-device use

1. Charge the Flipper, check ESP32 connection and SD space.
2. **apps → GPIO → FlipperGotchi → Walk → Walk Survey → OK**.
3. Walk normally. No laptop or phone is needed. Data is continuously appended to the SD card.
4. **Up (short)** = `MARK` — tags a moment without stopping capture.
5. **OK / Back** = stop. The session footer and final counters are written before close.

`Walk → UART Stress Sink` is a diagnostic sink for the synthetic ESP32 link test; it sends
no radio commands, only holds the Flipper RX path open for a fixed window.

## Schema v2 records

| File | Content |
| --- | --- |
| `modules/module_N.jsonl` | `start`/`header` provenance, `cycle` metadata, `outcome`, `walk_window`, `mark`, `reference`, `health`, `arm-start`, `safety-stop`, `stop`, `footer` |
| `telemetry/session_N.jsonl` | pseudonymous BSSID fingerprints, channel/RSSI, frame summaries |
| `windows/windows_N.jsonl` | existing scheduler windows |
| `logs/` (opt-in export) | raw UART stream, may contain real identifiers |
| `raw_frames/` (opt-in export) | bounded 32 KB 802.11 capture |

Every walk record carries `schema_version`, monotonic `seq`, `session_id`, `boot_id`,
`build_id`, `config_hash`, UTC validity/time when available, `receive_only`,
`privacy_mode`, scan band, segment, arm/pair metadata and cumulative **and delta** link
counters. `walk_window` adds planned vs actual dwell, target/observed channel, candidate
count, decision scores, outcome, bounded BSSID sketch, RSSI missingness and frame counts.

Session end records include completion reason, last sequence, final health counters,
per-arm exposure and gaps. Memory is bounded (512-entry session BSSID hash table and
32-entry per-segment fingerprint sketch); saturation is reported, never silently ignored.

## Reference scans and crossover

Every 6 survey cycles a strategy-independent passive AP Scan is injected and tagged
`walk-reference:`. It is common to both arms and is deliberately excluded from belief
updates and policy notes, so one arm's observations cannot leak into the other.

Balanced AB/BA blocks are enabled by default (`FLIPPERGOTCHI_WALK_CROSSOVER_ENABLED`):
6 cycles per arm, 12 pairs maximum, belief and policy reset at each arm boundary, first
arm order derived from boot ID and pair index. Warmup windows and reference scans are
excluded by the analyser and the exclusions are counted. A non-crossover exploratory
stream is available by compiling with the flag set to `false`.

## Export and analysis (back at the computer)

```bash
python tools/export_walk_survey.py --control-port COM5 --label home-loop
# or pull a specific session completely:
python tools/export_walk_survey.py --session-id <session_id> --label site-2

python tools/verify_walk_manifest.py experiments/walk_survey/walk_<timestamp>_home-loop

python analysis/analyze_walk_survey.py \
  experiments/walk_survey/walk_<timestamp>_home-loop \
  --json-out experiments/walk_survey/walk_report.json \
  --md-out experiments/walk_survey/walk_report.md \
  --annotations experiments/walk_survey/site_annotations.json   # optional
```

The default export is **summary-first**: raw UART logs and PCAP frames are excluded and
require `--include-raw`. The manifest records SHA-256 for every artifact, FAP SHA-256,
session header/provenance and the privacy mode; paths are bundle-relative. The verifier
fails on missing files, checksum mismatch, absolute paths or raw artifacts in a default
export.

The analyser emits discovery curves, RF-context segments, MARK timeline, device
reliability, cluster-bootstrap paired intervals for AB/BA blocks, and an explicit
stable-site gate. Optional annotations look like:

```json
[{"site_id": "home-desk", "stable": true, "pair_ids": ["p01", "p02", "p03", "p04", "p05"]}]
```

Without such independent labels the confirmatory gate **cannot** pass. RF context change
is not physical-location proof: channel drift, occlusion and AP load also change fingerprints.

## UART synthetic stress (P0 tooling)

The ESP32 source sketch is `firmware/esp32_firmware/uart_stress/uart_stress.ino`. It emits
numbered, checksummed ASCII frames at 115200 baud with no RF activity. Configure target
rate (2/5/8/10 kB/s), payload burst (256/1024/4096) and duration, flash the ESP32, then
run `Walk → UART Stress Sink` on the Flipper and export with `--include-raw`:

```bash
python analysis/verify_uart_stress.py <bundle> \
  --json-out experiments/uart_stress/verify.json \
  --md-out experiments/uart_stress/verify.md
```

The verifier reconciles sender start/end counts, sequence gaps, checksum/length errors,
achieved source rate and Flipper RX drops/queue peak. **No stress run has been performed
yet**, so the bottleneck hypothesis remains open.

## Stop-rule shadow evaluation (P3)

```bash
python analysis/shadow_stop_eval.py <bundle> \
  --json-out experiments/walk_survey/shadow_stop.json \
  --md-out experiments/walk_survey/shadow_stop.md
```

It replays candidate floors/streaks over `walk_window` records and applies the
preregistered ≥90% retention / ≥10% time-saving / no-skipped-environment-change gate.
Firmware floor stays **off** unless that gate passes.

## Acceptance order (from Issue #1)

| Stage | Work | Status |
| --- | --- | --- |
| P0 | UART diagnostic hardware acceptance | Done — 2026-11-20 Experiment 1 |
| P0 | Synthetic ESP32→Flipper UART stress | Tooling implemented; hardware run pending |
| P1 | Walk Survey passive profile, one-start, persistent SD | Implemented; MVP smoke passed, v2 run pending |
| P1 | Portable export + analysis with checksums/fixtures | Implemented; CI tests green |
| P2 | Automated moving AB/BA crossover | Implemented; hardware validation pending |
| P2 | Confirmatory sites with ground truth | Analysis gate implemented; field data not collected |
| P3 | Stop/novelty shadow evaluation | Implemented; floor remains off |
| P3 | Regression/release, soak, cross-mission | Unit/CI coverage in place; 30-min soak and field logs pending |

### Earlier hardware smoke (COM5, pre-v2)

- 40 s and 135 s runs: one-start, operator-stop only, all actions passive, reference scan
  and health records fired, export→analysis produced 70 BSSIDs.
- Packet Sniffer hit the 2048-byte RX cap (2,833 dropped), matching Experiment 1.
- No MARK or AB/BA data: MARK cannot be injected over USB CLI and crossover had not been
  implemented. These remain unverified on hardware.

## Related

- [2026-11-20 experiment roadmap](next_experiments_2026-11-20.md)
- [Experiment 1 UART diagnostic results](../experiments/uart_diagnostics_2026-11-20/uart_diagnostics.md)
- [Multi-location A/B runbook](../experiments/ab_multilocation/README.md)
- [Agent action contract](agent_action_contract.md)
