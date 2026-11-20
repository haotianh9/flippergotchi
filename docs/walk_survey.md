# Walk Survey (Issue #1) — one-start passive field survey

Walk Survey is a **minimal viable implementation** of the one-button, no-laptop field
survey described in
[GitHub Issue #1 — One-start Walk Survey & Automated Multi-site A/B](https://github.com/haotianh9/flippergotchi/issues/1).
It is a distinct on-device mode, **not** a reuse of the ordinary Auto mission.

> **Status: MVP implemented and hardware-smoke-tested (2026-11-20, COM5).** Two short runs
> (40 s and 135 s) confirmed one-start launch, unbounded operation, the passive-only gate under
> load, reference scans, health records, MARK-free export and offline analysis. The report is
> [`experiments/walk_survey/walk_smoke_report.md`](../experiments/walk_survey/walk_smoke_report.md).
> Automatic AB/BA time blocks (issue stage 4), the ≥30-minute field walk (stage 5) and the
> multi-site formal A/B (stage 6) are **not** done. A Walk Survey is exploratory continuous
> movement, never a controlled A/B on its own.

## Why a separate mode

The ordinary Auto agent has a 10-minute / 60-cycle autonomous stop and may run allowlisted
active tests (e.g. Active Deauth) when an owned target becomes ready. Neither is acceptable for
"start once, walk around, come home". Walk Survey therefore:

- sets mission `budget_ms = 0`, `max_cycles = 0`, marginal floor `0` — **operator-stop only**;
- sets `passive_only` on the policy context, and the policy's readiness gate rejects every
  non-passive-transport action (router and active families) before any allowlist check,
  so a session that later sees an owned target **cannot** begin active testing mid-walk;
- keeps the same belief-driven passive survey core (AP Scan / Beacon / Packet) as Auto.

## On-device use

1. Power the Flipper, confirm the ESP32 board is connected and the SD card has space.
2. Open **apps → GPIO → FlipperGotchi → Walk** mode, select **Walk Survey**, press **OK**.
3. Walk normally. No laptop or phone is needed. The agent continuously records to the SD card.
4. **Up** (short press) = **MARK** — tags a location/transition moment without stopping capture.
5. **OK** or **Back** = stop. Data is flushed and logs closed on stop.

## What is recorded

All records go to the existing append-only SD logs under `/ext/apps_data/flippergotchi/`:

| File | Content |
| --- | --- |
| `modules/module_N.jsonl` | `action` cycle metadata, `outcome` records, and `walk` event records |
| `telemetry/session_N.jsonl` | passive observations (beacon BSSID, channel, RSSI, frame stats) |
| `windows/windows_N.jsonl` | per-dwell window summaries |
| `logs/session_N.log` | raw UART stream |
| `raw_frames/session_N.pcap` | optional 802.11 frames (32 KB cap) |

`walk` event records carry a `walk_event` tag and a single consistent health/context schema:

- `walk_event`: `start`, `reference`, `health`, `mark`, `stop`
- `walk_segment`, `walk_marks`, `walk_references`, `elapsed_ms`
- `battery_pct`, `charging`, `otg_enabled`, `sd_total_bytes`, `sd_free_bytes`
- `rx_bytes`, `uart_dropped`, `rx_queue_peak`, `parser_errors`

**Reference scans** are injected every
`FLIPPERGOTCHI_WALK_REFERENCE_INTERVAL_CYCLES` (default 6) survey cycles: a standard passive
AP Scan on the scheduler channel, tagged `"walk-reference:"` in the policy reason. They are
deliberately **not** chosen by the belief policy, so RF-context segmentation does not inherit
the action-selection bias. Device health is appended on the same cadence
(`FLIPPERGOTCHI_WALK_HEALTH_INTERVAL_CYCLES`, default 6).

## Export and analysis (back at the computer)

```bash
# Export the latest walk session from the Flipper (never launches/stops an app)
python tools/export_walk_survey.py --control-port COM5 --label home-loop

# Derive the discovery curve, RF-context segments, MARK timeline and reliability report
python analysis/analyze_walk_survey.py \
  experiments/walk_survey/walk_<timestamp>_home-loop \
  --json-out experiments/walk_survey/walk_report.json \
  --md-out experiments/walk_survey/walk_report.md
```

The bundle's `run_info.json` records control port, export time, session/since indices and the
pulled file list. Raw captures are git-ignored (regenerable); the JSON/MD reports are the
committed evidence. Windows and raw-frame logs use their own file-index counters and are pulled
in full (the analyser correlates them by tick/session_id); logs, telemetry and modules are
filtered by the session index.

## Interpretation rules (important)

- The analyser splits RF contexts by **BSSID fingerprint overlap** between consecutive reference
  scans (Jaccard, threshold `--overlap-threshold`, default 0.5). A changed fingerprint means the
  *RF environment* changed — channel drift, occlusion and AP load can also cause this. It is
  **not** proof of a distinct physical location. Confirm sites with MARK or an independent
  time/location label.
- **Discovery rate** uses first-observation time of each unique BSSID. Always also report the
  fixed-budget discovery count so a strategy cannot gain by skipping observation overhead.
- UART drops / 2048-byte queue saturation confound discovery comparisons for the affected
  windows. The report flags this; do not treat such windows as policy evidence.
- A walk is a **single strategy stream over time**. Any apparent baseline/adaptive difference is
  confounded by time and environment. It is exploratory only and must not be reported as a
  discovery win.
- The marginal-value stop rule stays **off** (see the 2026-11-20 calibration).

## Acceptance order (from Issue #1)

| Stage | Work | Status |
| --- | --- | --- |
| 1 | Validate UART diagnostic counters on real firmware | Done — 2026-11-20 Experiment 1 |
| 2 | Walk Survey passive mode, one-start, continuous SD write | Implemented; hardware smoke passed |
| 3 | Auto segmentation + optional MARK | Implemented; reference scan fired on hardware, MARK handler not key-tested (no physical button injection) |
| 4 | Automatic randomised AB/BA time blocks | Not implemented |
| 5 | ≥30-minute field walk, complete export/explanation | Not run (smoke only: 40 s + 135 s) |
| 6 | Multi-site formal A/B with statistics + reliability gates | Not run |

### 2026-11-20 hardware smoke (COM5)

- 40 s run: launched via `Auto`/`Walk` autostart, wrote `start` + `stop` walk events, battery 92 %,
  charging, OTG, SD-free and UART health counters present. No autonomous stop (budget/cycles = 0).
- 135 s run: 11 passive cycles (AP Scan ×2, Beacon ×6, Passive CSI ×2, Packet ×1), **all**
  `transport_kind:"passive"` — the `passive_only` gate held under load; a reference scan fired at
  cycle 6 (`walk_event:"reference"`, segment advanced) and a health record appeared at cycle 6.
  The Packet Sniffer cycle hit the RX cap again (2,833 bytes dropped, queue peak 2,050), matching
  Experiment 1 — a reminder that such windows are not policy evidence.
- Export produced a self-contained bundle; the analyser reported 70 unique BSSIDs, 1 RF-context
  segment and the reliability flags. No MARK was pressed (key injection is not available over USB
  CLI), so the MARK handler remains compile-verified only.

## Related

- [2026-11-20 experiment roadmap](next_experiments_2026-11-20.md)
- [Experiment 1 UART diagnostic results](../experiments/uart_diagnostics_2026-11-20/uart_diagnostics.md)
- [Multi-location A/B runbook](../experiments/ab_multilocation/README.md)
- [Agent action contract](agent_action_contract.md)
