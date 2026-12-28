# Walk Survey (Issue #1) — one-start passive field survey

Walk Survey is the on-device, one-start collector described in
[GitHub Issue #1 — One-start walk-along passive multi-site Survey](https://github.com/haotianh9/flippergotchi/issues/1).
It is a distinct receive-only Survey capture profile, **not** the ordinary Auto mission.

> **Status (2026-11-29): schema v2/v2.1 implemented and hardware-validated, including a
> 20.5-minute on-device session and a startup/heap fix.** The session exercised pseudonymous telemetry, AB/BA
> crossover, reference scans, export/manifest verification and analysis. Later short runs
> validated scripted MARKs, non-zero per-window discovery counters, startup radio recovery,
> framed v2 export/resume, router fallback teardown and complete host-stream capture. The
> ≥30-minute *walking* field walk, manual MARK button press, synthetic UART stress run and
> multi-site confirmatory A/B remain **not executed**.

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

> If a Walk Survey stopped immediately with `cycles=0`, a duplicated short OK from the
> start press was being treated as a stop 38 ms later. Firmware now ignores stop keys
> for 500 ms after a run starts. A deliberate stop after that window still works.

For unattended validation, the launcher can inject MARKs at fixed offsets from session
start instead of pressing Up:

```bash
python tools/run_flippergotchi_action.py --action Walk --control-port COM5 \
  --wait-seconds 220 --mark-ms 20000 --mark-ms 80000 --mark-ms 150000 \
  --capture-stream --destination-root experiments/walk_survey_realtime
```

Up to 16 `--mark-ms` values are accepted; they use the same record writer as the button,
with `source=scripted` in the MARK detail. Manual button MARKs remain available during an
unattended run.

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
counters. `health` records also carry `heap_free_bytes` and
`heap_max_block_bytes`. `walk_window` adds planned vs actual dwell, target/observed
channel, candidate count, decision scores, outcome, bounded BSSID sketch, RSSI
missingness and frame counts.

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

### One-command offline review

For an operator-selected bundle (or a parent folder containing retained `devrun_*`
bundles), use the combined report instead of running the three tools by hand:

```bash
python tools/report_walk_bundle.py \
  experiments/walk_survey/live_validation_2026-12-10 \
  --out-dir experiments/walk_survey/live_validation_2026-12-10/reports
```

It reuses the manifest verifier, the Walk analyzer and scheduler replay, then writes
`walk_bundle_report.json` and `walk_bundle_report.md`. The report covers discoveries
per minute, channel coverage, UART drops, incomplete records, cleanup evidence, RF
segments, MARK events, capture-material availability and A/B status. A legacy manifest
without `artifact_sha256` is reported as `unavailable`, not as corruption. If the
scheduler-window file is empty, scheduler branch usage is `unavailable` — the report
does not infer branches from `walk_window` records and does not tune policy.

To move all generated session data off the Flipper instead of leaving it on the SD
card, use the archive tool. It downloads logs/telemetry/modules/windows/raw frames,
MD5-verifies each copy against the device, writes `manifest.json`, and only then
removes the device files when `--apply` is given. Wi-Fi profiles and other config
files are never touched:

```bash
python tools/archive_flipper_data.py --port COM5 --label site-1 --apply
```

If the Flipper CLI bulk-read path stalls on a large archive, use the framed
host-stream transport instead. The FAP launches with `stream=<device-path>`,
emits base64 records with size and CRC32 over COM6, and exits. The host verifies
size, CRC32 and MD5 before any deletion:

```bash
python tools/archive_flipper_data.py --port COM5 --stream --stream-port COM6 \
  --label site-1 --apply
```

Without `--apply` it is a verified dry run. Archives land under
`experiments/device_archive/archive_<timestamp>_<label>/`. The manifest is written
after every file, so an interrupted run can be continued with
`--resume <archive-directory>`. A checksum/size mismatch blocks every deletion
in that run; resumed copies are re-verified rather than trusted from the
manifest.

The framed export now uses the v2 contract: the FAP first emits
`@FGC:FILE HELLO version=fgc-file-v2`, `BEGIN` carries `offset` and a
`prefix_crc32` for the skipped bytes, and each `DATA` frame is labelled with its
absolute byte offset. The archive tool resumes an interrupted `.part` file only
after that prefix CRC matches the device; CRC32/MD5 and the pre-deletion safety
gate are unchanged. The COM6 host-stream CDC can appear or re-enumerate only after the app
launches, so the archive tool rediscovers it and retries the control port after the framed
stream exits. It also refreshes the control CDC handle, waits for the COM6 reader to release, and
retries a transient stream launch with a fresh handle. If a CDC window is lost mid-transfer, the
contiguous `.part` prefix is preserved and retried with `stream_offset` and prefix-CRC verification
before MD5. This keeps sequential `--stream` exports and `--resume` reliable on Windows.

For `run_flippergotchi_action.py --capture-stream`, capture also starts only after launch,
verifies the stream port, retries serial open, and stays open through worker teardown and
`loader close`. A late read error after lines have been captured is not reported as a
`stream_error`; an empty capture still is.

The analyser emits discovery curves, RF-context segments, MARK timeline, device
reliability, cluster-bootstrap paired intervals for AB/BA blocks, and an explicit
stable-site gate. It also classifies raw PCAP evidence with an Airgorah-style
bitmask (see below). Optional annotations look like:

```json
[{"site_id": "home-desk", "stable": true, "pair_ids": ["p01", "p02", "p03", "p04", "p05"]}]
```

Without such independent labels the confirmatory gate **cannot** pass. RF context change
is not physical-location proof: channel drift, occlusion and AP load also change fingerprints.

## Crackable-material classifier (co-primary A/B metric)

`analysis/capture_classifier.py` classifies raw 802.11 PCAPs with the same core
state rules as Airgorah's `handshake.rs`: per `(bssid, station)` M1–M4 bitmasks,
a handshake is crackable when `M2 && (M1 || M3)`, and PMKID is tracked separately
with EAPOL-Key descriptor version `1..=3`. It emits `handshake`, `pmkid` and
first-seen timestamps, but performs **no password recovery** and writes no
hashcat lines. Flipper never runs this stage.

```bash
python analysis/capture_classifier.py experiments/walk_survey/walk_<timestamp>_<label> \
  --json-out experiments/walk_survey/capture_material.json
```

The Walk Survey analyser runs this automatically. When `utc_time` is valid in
the session header, pcap epoch timestamps are converted to device ticks using
header `utc_time - tick`, so “first crackable material per BSSID” becomes a
**co-primary** AB/BA metric alongside first BSSID discovery. It uses the same
pairs, per-arm first-sighting rule, actual observation time and reliability gate.
If raw PCAP was not exported (`--include-raw`) or UTC was invalid, the metric is
reported as unavailable; it is never silently treated as zero. When the metric
is available and fails its paired gate, the stable-site confirmatory gate also
fails (`co-primary crackable-material gate failed`).

```bash
python analysis/analyze_walk_survey.py <bundle> \
  --json-out ... --md-out ... \
  [--check-recovery-tools] [--check-tshark]
```

Optional recovery tools are checked only when explicitly requested, and missing
tools degrade the report instead of aborting analysis. The existing
`analysis/audit_handshake.py --use-hashcat` path also falls back to its bounded
built-in dictionary with a `dependency_fallbacks` report entry when hashcat is
absent.

## Radio state restore checklist

Normal stops write `radio_state` module records (`stop-command`, `worker-idle`);
the analyser reports `radio_cleanup_logged` and counts
`radio_startup_recovery_events`, `radio_router_teardown_events` and
`radio_disconnect_commands`. Each record carries `disconnect_command`, naming the
command actually used.

Router-transport actions always keep teardown in the worker so `stopscan` cannot race it.
API v2 uses worker-owned `wifi -disconnect`; if `wifi -connect` reports `CONNECT_FAILED`
twice, the worker tries one legacy `join` fallback and the recorded command becomes
worker-owned `stopscan` even when that fallback fails. Crash and power-cycle recovery
are verified by the next boot, not by the crashed process: the next launch sends one
`stopscan` and records `event=startup-recovery` before new telemetry is written.

The authoritative hardware checklist and 2026-11-29 evidence are in
[`radio_state_restore_acceptance.md`](radio_state_restore_acceptance.md).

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
achieved source rate and Flipper RX drops/queue peak. A 2026-12-10 attempt compiled and staged
the source but could not put the ESP32 into bootloader mode through the TX/RX-only Flipper
wiring; no `FGSTRESS` frames were captured, and the verifier correctly reports
`no_source_frames`. A 12 s diagnostic on 2026-12-11 still showed 443 boot records, zero `FGSTRESS`
frames and zero `FGCAP` responses; see `experiments/uart_stress/attempt_2026-12-10.md` for the
manual `BOOT`/`RESET` recovery required before repeating the run. The bottleneck hypothesis remains
open.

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

The [post-release plan](sdr_lte_integration_plan.md#93-stage-2--portable-observation-and-data-integrity) prioritizes a complete portable data path before new scientific comparisons. The historical tests below retain their original results; M26 stationary endurance does not establish a completed portable field survey.

| Stage | Work | Status |
| --- | --- | --- |
| P0 | UART diagnostic hardware acceptance | Done — 2026-11-20 Experiment 1 |
| P0 | Synthetic ESP32→Flipper UART stress | Attempted 2026-12-10; blocked on manual BOOT/RESET, no valid frames |
| P1 | Walk Survey passive profile, one-start, persistent SD | Implemented; v2 run validated on hardware |
| P1 | Portable export + analysis with checksums/fixtures | Implemented; CI tests green |
| P1 | One offline review command for an operator-selected bundle | Implemented — `tools/report_walk_bundle.py` |
| P2 | Automated moving AB/BA crossover | Implemented; 4 arm starts seen in v2 hardware run |
| P2 | Confirmatory sites with ground truth | Analysis gate implemented; field data not collected |
| P3 | Stop/novelty shadow evaluation | Implemented; floor remains off |
| P3 | Regression/release, soak, cross-mission | 30-min Walk completed 2026-12-10; field logs still limited to one site |

### v2 hardware validation (COM5, 2026-11-20)

- 220 s unattended run with MARKs at 20/80/150 s: 3 scripted MARK records, 4 arm starts,
  3 reference scans, 3 health records, complete stop/footer.
- Export verified 144 checksums; analyser found 67 pseudonymous BSSIDs, 1 RF segment and
  3 MARKs. AB/BA remains explicitly exploratory (reliability gate false, no ground truth).
- Host stream captured 1,729/1,729 valid NDJSON lines after the 63-byte CDC chunk fix.

### On-device session and window-counter fix (COM5, 2026-11-22)

- A 20.5-minute operator-stopped session ran 112 cycles / 18 AB/BA arm starts with
  18 reference scans and a complete footer. Export verified 155 checksums; analysis
  found 240 pseudonymous BSSIDs and 4 RF-context segments. No MARK was pressed and the
  reliability gate failed (RX queue saturation), so the A/B result stays exploratory.
- That session exposed a data bug: `walk_window` rows reported zero `aps_seen` /
  `new_in_session` because the standard window writer resets `app->window` before the
  walk trace row is written. The firmware now snapshots the completed window and the
  analyser reports the footer's final `completion_reason`.
- Revalidated with a 75 s run: `walk_window` rows carry real counters (up to 24
  `aps_seen`, 9 `new_in_session`), the scripted MARK fired at 30.6 s, and the host
  stream had 0 invalid NDJSON lines.

### Startup and heap fix (COM5, 2026-11-22)

- The first Walk event used to appear ~15.4 s after launch because log discovery
  issued one storage RPC per existing session index (4 logs × ~200 checks). It
  also left free heap near 18 kB, consistent with the reported out-of-memory
  restart. `storage_log.c` now finds the first free index by binary search.
- After the fix, the first Walk event appears at **2.17 s** and heap at session
  start is **43 kB free / 38 kB max block** (was ~18 kB / ~18 kB). Health records
  now carry `heap_free_bytes` and `heap_max_block_bytes` so future sessions can
  confirm there is no memory regression.
- The FAP's JSON scratch buffers and the host-stream in-flight line were sized to
  the largest observed NDJSON record (~1.2 kB), and the UART worker stack was
  trimmed to 5 kB after measuring a <3.8 kB peak.

### Session-index cache (COM5, 2026-11-22 late)

- Binary search removed the 15 s startup, but each action still paid ~32 storage
  RPCs to probe four log folders. A tiny persisted counter at
  `/ext/apps_data/flippergotchi/session_index.txt` now supplies the next index;
  the firmware checks all five artifact paths for collisions, opens every log at
  one shared index, then advances the counter. The counter is configuration, not
  session data, so the archive/prune tool deliberately leaves it on the Flipper.
- On-device validation after pushing this build: first Walk header at **874 ms**
  (then **446 ms** on the immediately following run), versus 2.38 s with binary
  search alone and 15.4 s originally. Heap at header was 43,016 bytes free /
  40,584-byte max block; at arm start 34,504 / 32,384; at the 60 s footer 37,016 /
  26,944. Both runs had complete operator-stop footers and no restart.
- If the counter is absent or corrupt, the firmware falls back to the previous
  per-folder scan once, so a pruned or restored SD card is still safe.

### Data-correctness pass (Issue #1 PR 1–3, 2026-11-22)

- Device-side RF fingerprints now come from the `completed_window` snapshot and
  only from strategy-independent reference scans. Telemetry rows carry
  `walk_reference`, and the analyser uses those rows (or the older
  `walk-reference:` reason) for reference fingerprints; action telemetry is no
  longer mistaken for an environment change. `config_hash` is now
  `walk-v2.1-ref` to distinguish this definition from earlier logs.
- A/B pairs are compared as **per-arm first sightings per observed second**,
  where observed time is `actual_dwell_ms` (real dwell including start/stop
  overhead, excluding inter-cycle waits). Per-arm first sightings are derived
  from telemetry inside each predeclared pair/arm block; cumulative
  `new_in_session` remains separate legacy context. Unequal arm time is
  reported and a time ratio above 1.5 fails the clean gate. Fewer than five
  usable pairs, no telemetry, or fewer than five clean pairs now produce an
  explicit `insufficient-data` decision instead of a misleading exploratory
  interval. The default pair budget is 30, above the 3-site × 5-pair
  confirmatory floor, though site annotations are still mandatory.
- Export pseudonyms use a random per-session FNV-1a salt and the walk header
  records `pseudonym_scheme` (`session-fnv1a-salt-v1`); the salt itself is not
  written out. The short hash is still not a cryptographic anonymity guarantee.
- Archive verification moved to `tools/archive_safety.py`. Any checksum/size
  mismatch now becomes a hard failure and blocks **all** deletion; `--resume`
  re-verifies local copies against the device, and `--apply` only removes files
  verified during the current run. A removed device file is skipped without
  treating it as a fresh failure.
- Re-running the old `persistent-check` bundle with these rules gives 2 RF
  segments and an explicit `insufficient-data` A/B decision, so historic logs
  cannot be promoted to confirmatory evidence. 31 regression tests, repository
  checks and the Target 7 / API 87.1 FAP build pass.

### Radio, framed export and host-stream follow-up (COM5/COM6, 2026-11-29)

- Startup recovery was verified after a forced reboot: sessions 224/225 were empty with an
  orphaned radio, while session 226 logged `event=startup-recovery` and produced 47 beacon
  telemetry records. After that fix, `FGCAP API:2 FLAGS:CSI,WIFI_SESSION,LINK_RSSI,RAW_CSI`
  parsed reliably.
- Framed v2 export of `module_222.jsonl` matched CRC32 `f1470dbf`; a 640-byte resume completed
  with device/local MD5 `018c255a3f61c7ce744dd2092c462aa5`.
- Router teardown was verified on both paths. Session 222 used the legacy v1 path and recorded
  `disconnect_command=stopscan` with one worker-owned `TX stopscan`. Session 236 selected API v2;
  the owned AP rejected both `wifi -connect` attempts and the legacy fallback, and the record
  still followed the actual teardown with `disconnect_command=stopscan`.
- Host-stream capture now continues through teardown and `loader close`; session 228 mirrored
  all 6/6 module records, removing the earlier partial-mirror evidence gap.

These observations are summarised in
[`radio_state_restore_acceptance.md`](radio_state_restore_acceptance.md); they do not change the
open confirmatory A/B or walking-field-status.

### 30-minute passive Walk (COM5/COM6, 2026-12-10)

A 1,800 s Walk completed with five scripted MARKs at 5/10/15/20/25 minutes and a live COM6
capture. Raw files stayed in the ignored `devrun_2026-12-10_223806_Walk` bundle; the sanitized
report is `experiments/walk_survey/reports/walk_soak_2026-12-10/walk_bundle_report.{json,md}`.

- 153 unique BSSIDs over 1,799.6 s (5.101/min) across 12 channels; 5 MARK events and 1 advisory
  RF-context segment.
- Radio cleanup was observed (`stop-command` + `worker-idle`); one startup-recovery record and
  `stopscan` were present. Zero JSON parse errors and zero incomplete walk windows.
- UART dropped bytes reached 135,889 and RX queue peak 2051, above the 2048-byte cap. The
  reliability gate therefore fails, as it should; discovery comparisons from this run are not
  confirmatory.
- Fresh `choice_reason` evidence differs sharply from the old six-window sample: on device,
  `score-coverage` was taken in 95/107 windows, `unvisited-observed` in 11 and `no-candidates`
  in 1. Replay took `score-coverage` in 106/106 decisions and agreed with the device on only
  4.7%. This is a reachability and parity result, **not** permission to tune the policy.
- Capture material was classified offline and tick alignment was unavailable; the A/B result
  stays exploratory and the co-primary gate stays unavailable.

### What the current data says about the auto pipeline

- Beacon Sniffer remains the discovery workhorse: in the 240 s soak its 11 windows
  saw 136 APs and 21 new-in-session discoveries, while Packet Sniffer, CSI and
  AP Scan produced no new BSSID discoveries. Keep belief-driven beacon dwell as
  the default discovery instrument; there is no evidence for changing action
  eligibility or intervals from this data.
- RX saturation is bursty and environment-dependent, not tied to one action: the
  20-minute session recorded 17,261 dropped bytes in three Beacon windows and
  4,053 in one Packet window; the soak recorded 797 in one Packet window. The
  existing outcome fault classification and fault backoff caught those windows,
  so the action intervals stay unchanged. The reliability gate stays
  per-window/pair rather than poisoning all arms of a session.
- The 6-cycle reference cadence produced 18 fingerprints and four RF segments in
  the long session; keep it.
- Shadow-stop candidates that previously "passed" did so only because the old
  zero per-window counters made retention 1.0 by definition. The evaluator now
  rejects zero-discovery sessions; the firmware marginal floor stays **OFF**
  until at least three fresh sessions with valid counters pass the gate.
- AB/BA blocks remain exploratory: the old session's per-arm discovery counts
  were zero from the counter bug, and the post-fix soak has too few pairs. No
  adaptive-vs-baseline claim or policy promotion is justified yet.

### Earlier hardware smoke (COM5, pre-v2)

- 40 s and 135 s runs: one-start, operator-stop only, all actions passive, reference scan
  and health records fired, export→analysis produced 70 BSSIDs.
- Packet Sniffer hit the 2048-byte RX cap (2,833 dropped), matching Experiment 1.
- No MARK or AB/BA data: MARK cannot be injected over USB CLI and crossover had not been
  implemented. These remain unverified on hardware.

### Current status pointer — 2026-12-20

The existing functional Walk milestone is independent of Radio OS feasibility. The December
30-minute run used scripted MARKs, failed the UART reliability gate and was exploratory;
no multi-site policy conclusion or clean field acceptance follows. The synthetic stress attempt
also remains unaccepted. Use the [validation matrix](flippergotchi_validation_matrix.md) for
current cross-backend status. The SDR actions remain separate, manual-only functions.

## Related

- [2026-11-20 experiment roadmap](next_experiments_2026-11-20.md)
- [Experiment 1 UART diagnostic results](../experiments/uart_diagnostics_2026-11-20/uart_diagnostics.md)
- [Multi-location A/B runbook](../experiments/ab_multilocation/README.md)
- [Agent action contract](agent_action_contract.md)
