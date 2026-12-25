# FlipperGotchi Validation Matrix

This is the canonical current-hardware validation map for FAP `v1.0`, reviewed 2026-12-25 (hardware evidence through 2026-12-25).
Backend-specific functional acceptance does not imply scientific policy or combined-image acceptance.

Status labels used here:

- `accepted`
  - canonical retained evidence exists and is suitable for lessons or product claims
- `smoke`
  - the path runs and is useful engineering evidence, but not yet a stronger lesson-grade retained
    set
- `partial`
  - code path exists, but the intended retained result is still missing

Use it together with:

- `README.md`
- `docs/flippergotchi_architecture.md`
- `docs/current_hardware_development_guide.md`
- `docs/current_hardware_bandwidth_constraints.md`
- `learning/notes/`

## Evidence Organization

Keep evidence in three layers:

- raw development pulls:
  - `experiments/flipper_sd/devrun_*`
- grouped supplemental passes:
  - `experiments/flipper_sd/supplemental/`
- canonical lesson-facing copies:
  - `learning/notes/<cluster>/data/<topic>/`

When a lesson already has a curated `data/` copy, that lesson-local copy is the first place to
read.

## Action Matrix

| Surface | Status | Canonical evidence | Notes |
| --- | --- | --- | --- |
| `AP Scan` | accepted | `experiments/flipper_sd/devrun_2026-05-23_200337_APScan/` and Lesson 1 data | accepted passive AP inventory baseline |
| `Active Scan` | partial | `learning/notes/c1_rf_discovery/data/ap_discovery/ascan_2026-06-08/run_2026-06-08_220328/` | command path works; still missing accepted `FGSCAN RESULT` dataset |
| `Directed Active Scan` | partial | `learning/notes/c1_rf_discovery/data/ap_discovery/ascan_2026-06-08/run_2026-06-08_220419/` | structured path exists; still missing accepted `FGSCAN RESULT` dataset |
| `Beacon Sniffer` | accepted | `experiments/flipper_sd/devrun_2026-05-23_201230_Beacon/` and Lesson 2 data | accepted passive beacon/window evidence |
| `Packet Sniffer` | accepted | `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/`, `experiments/flipper_sd/devrun_2026-06-08_224621_Packet/`, Lesson 17 data | packet windows, `FGPKT_SUM`, and bounded raw-ish samples are retained |
| `Tracked AP` | accepted | `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/` | accepted tracked-observation baseline |
| `Scheduler Benchmark` | accepted | `experiments/flipper_sd/devrun_2026-05-23_171419_Bench/` | accepted scheduler-window baseline |
| `Auto Agent` | accepted | `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/` | accepted integrated policy-loop baseline |
| `Passive CSI Summary` | accepted | `experiments/flipper_sd/devrun_2026-05-23_200435_CSIPSum/` and Lesson 7 data | accepted passive CSI summary path |
| `Passive CSI Raw` | smoke | `experiments/flipper_sd/devrun_2026-05-23_200535_CSIPRaw/` | engineering smoke path, not a heavy retained raw export workflow |
| `Router Link Check` | accepted | `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/`, `experiments/flipper_sd/devrun_2026-06-08_205719_RLink/`, Lesson 9 data | accepted known-profile join and `GOT_IP` evidence |
| `Router Speed Test 20A` | accepted | `learning/evidence/router_speed_20a_primary_2026-06-17/` | accepted `GOT_IP + LINK_PING + RSSI_LINK` lesson bundle |
| `Router Speed Test 20B` | accepted | `learning/evidence/router_speed_20b_primary_2026-06-17/` | accepted UDP throughput lesson bundle with receiver confirmation |
| `Router CSI Summary` | accepted | `experiments/flipper_sd/devrun_2026-05-23_200502_CSIRSum/` and Lesson 10 data | accepted joined-link CSI summary path |
| `Router CSI Raw` | smoke | `experiments/flipper_sd/devrun_2026-05-23_205324_CSIRRaw/` | engineering smoke path, not a full retained raw curriculum path |
| `Targeted Beacon Sniffer` | accepted | `experiments/flipper_sd/devrun_2026-05-23_180047_Validate/` and Lesson 11 data | passive validation path remains separate from deauth |
| `Active Deauth` | accepted | `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth/` and Lesson 12 data
| `EAPOL Capture Manual` | accepted | `learning/evidence/manual_reconnect_primary_2026-06-17/` | accepted manual reconnect EAPOL evidence |
| `EAPOL Capture Deauth Lab` | partial | support material under Lesson 13 and Lesson 12 data | workflow boundary is documented, but a standalone accepted closed-loop retained bundle still needs to be recaptured cleanly |

## Recent hardware and system acceptance

| Surface / gate | Status | Evidence and scope |
| --- | --- | --- |
| Walk Survey / offline review | Functional pass | [Walk Survey](walk_survey.md); 30-minute run and five scripted MARKs; reliability gate failed |
| UART diagnostics | Hardware pass | [November diagnostics](../experiments/uart_diagnostics_2026-11-20/uart_diagnostics.md); RX saturation observed |
| Synthetic UART stress | Blocked / not accepted | [December attempt](../experiments/uart_stress/attempt_2026-12-10.md); no valid source frames |
| Router v2 successful join and teardown, passive stop, forced reboot recovery | Hardware pass | [December validation](../experiments/walk_survey/live_validation_2026-12-10/validation_summary.md) |
| Host stream / framed v2 resume | Representative pass | Same December validation; 82/82 representative verified exports, not exhaustive 968-file sweep |
| ESP-SDR Phase 1, S2 direct USB | Hardware pass | [Phase 1](../experiments/sdr_integration/phase1_validation_2026-12-19.md) |
| SDR Spectrum, Power, IQ Snapshot (Phase 2, UART) | Hardware pass | [Phase 2](../experiments/sdr_integration/phase2_uart_acceptance_final_20261219_234724/report.md); 10 runs per action, 30/30 complete, zero UART drops/parser errors, 10/10 snapshot CRCs |
| SDR endurance / RF calibration | Open | Phase 2 was ~17 minutes repeated cycles, not a continuous 30-minute waterfall; no direct heap trend or known-emitter calibration |
| Independent S2/S3 RF characterization (RF0–RF6) | Partial (S2 + paired S2/S3) / open | [S2 E11–E19/E21 baseline](../experiments/sdr_integration/s2_esp_sdr_baseline_2026-12-24.md), [E14 noise/SNR](../experiments/sdr_integration/s2_e14_2026-12-24.md), [S3 solo + paired S2/S3](../experiments/sdr_integration/s3_solo_paired_2026-12-25.md) and [extended sweeps + E10 CSI](../experiments/sdr_integration/s2_s3_extended_2026-12-25.md): S3 ESP-SDR (`S3SDR 6 burst 16380` via CH343 UART), paired E16/E17, CAP16 E11/E14, E12/E13/E15 sweeps, >=60 s E21 stability (100% CRC32 OK; S2 native-USB `SPEC` 0 drops), concurrent E05/E07 (CH 1/6/11) and passive E10 CSI (`CSI:1`/`RBCSI`); 9 paired SVGs in [paired report bundle](../experiments/sdr_integration/reports/paired_s2_s3_2026-12-25/README.md); uncalibrated, no S3 native-USB ring SPEC, no Flipper E03/E20/E22 paired data |
| S2 E05 common-source Wi-Fi RSSI | Smoke (single condition) | [E05 report](../experiments/sdr_integration/s2_e05_2026-12-24.md): 5×30 s channel 6, desk position, RSSI median -46 dBm (range -49..-45); firmware flashed and ESP-SDR restored; distance/orientation and calibration open |
| S3 Flipper bring-up (R1) | **Hardware pass (CH343 + Flipper Zero UART; native USB open)** | [S3 solo + paired S2/S3](../experiments/sdr_integration/s3_solo_paired_2026-12-25.md) and [live Flipper + S3 bring-up](../experiments/sdr_integration/flipper_s3_bringup_2026-12-25.md): ESP32-S3 QFN56 rev v0.2, 16 MB flash, 8 MB PSRAM, CH343 `COM9` verified, and live Flipper `COM5` <-> `GPIO43/44` <-> S3 **23/23 runs pass** (E03/E20/E22, `60,475 B`, `0` drops, `0` parser errors, max queue `325 B`); native USB Serial/JTAG (ring `SPEC`) remains open |
| R0 common SDK / memory | Offline only | [SDK feasibility](../experiments/sdr_integration/r0_common_sdk_feasibility_2026-12-20.md), [S3 memory baseline](../experiments/sdr_integration/r0_s3_memory_baseline_2026-12-20.md); pure-IDF direction selected, combined layout unverified |
| Independent RF benchmark firmware | Hardware pass (USB / UART0; partial matrix) | [Build receipt](../experiments/sdr_integration/build_rf_benchmark_2026-12-20.md), [S2 E05](../experiments/sdr_integration/s2_e05_2026-12-24.md), [paired S2/S3 E05/E07](../experiments/sdr_integration/s3_solo_paired_2026-12-25.md) and [paired E10 passive CSI](../experiments/sdr_integration/s2_s3_extended_2026-12-25.md) (`CSI:1`/`RBCSI`, `s3_uart` verified); distance/orientation matrix (E08/E09) and Flipper path (E03/E20/E22) remain open |
| Unified Radio OS / R2 | **Hardware pass + 10-min Walk & 78-run endurance (`session_325..402`, `840,598 B`, `SEQ:0..659`, 0 drops, 0 parser errors, 0 reboots)** | [R2](../experiments/sdr_integration/r2_unified_2026-12-25.md) (`8fe2b59a...`, 43/43 leases). [Flipper compat](../experiments/sdr_integration/r2_unified_flipper_2026-12-25.md) (`337f06f3...`), [bring-up](../experiments/sdr_integration/flipper_s3_bringup_2026-12-25.md) (`session_325..347`, 23/23), [endurance](../experiments/sdr_integration/flipper_s3_endurance_2026-12-25.md) (`session_348..369`, 22/22), and [R5 endurance](../experiments/sdr_integration/flipper_s3_r5_endurance_2026-12-25.md) (`session_370..402`, 33/33, `620,932 B`, `max qpk=744 B`): 10-min Walk Survey (`53` BSSIDs, 21 checksums OK), 2×60 s `SDRSpec` (`480` frames @ `4.00 FPS`), 30-run cross-service loop (`14/14` cumulative IQ CRC32 OK). §8.13 license gate open |
| Unified Radio OS / R3–R5 | **Hardware pass on `COM9` + Flipper `COM5` `CSIPSum` closed (BLE gated)** | [R5 HW validation](../experiments/sdr_integration/r5_s3_hw_validation_2026-12-25.md): R3/R4/R5a/R5b passed on `COM9` (`33f190eb...`, `BLE` gated `ENOTSUP`). [R6 live Flipper report](../experiments/sdr_integration/flipper_s3_r6_live_2026-12-25.md): `CSIPSum` closed **3/3** (`session_403..405`, `22` `csi_summary`) + **5/5** in loop (`27` `csi_summary`), `0` drops, `0` parser errors, `BLE:0` parsed (note: constant `AMP_MEAN_X100:4527 / AMP_STD_X100:2611` observed across `len=256/128`, flagged for `wifi_rx` scaling check) |
| Unified Radio OS / R6 clean-room LTE | **PSS live on S3 & Flipper (`36/36`); SSS 504-PCI built offline (`r7`)** | `r6` (`44bd4f04...`, `666,528 B`, `+0 B` DIRAM/IRAM/`.bss`) is flashed on S3, Flipper SD, & local bundle: `ULTE_PSS_SELFTEST ok=1` (`69.1 ms`, [R5/R6 HW](../experiments/sdr_integration/r5_s3_hw_validation_2026-12-25.md)) and **36/36 live Flipper `COM5` runs** (`session_403..438`, `473,987 B`, `SEQ:0..739`, `0` drops, `0` parser errors, 30-run loop + `5/5` IQ CRC32 OK, 3×60 s `720`-frame `SDRSpec` @ `4.00 FPS`; [R6 live](../experiments/sdr_integration/flipper_s3_r6_live_2026-12-25.md)). `r7` (`unified-r7-0`, `6924e78b...`) adds clean-room LTE SSS (504 PCI + sf 0/5) + real `sdr_rx` decimation (**offline build/ELF pass**, unflashed; [R7 report](../experiments/sdr_integration/r7_lte_sss_nr_sync_2026-12-25.md)); golden vectors in [`cell_nr_vectors.py`](../analysis/cell_nr_vectors.py) (7/7, `--selftest` 10/10) |
| Unified Radio OS / R7 clean-room NR | **Offline build & vectors pass (unflashed)** | [R7 report](../experiments/sdr_integration/r7_lte_sss_nr_sync_2026-12-25.md) (`C:\fg\b_unified_s3_r7`, `675,104 B`, `6924e78b...`, `+8,576 B` flash vs `r6`, **`+0 B` DIRAM/IRAM/`.data`/`.bss`**, `no_tx.cmake` PASS, 0 TX symbols): `components/nr_sync/` (TS 38.211 1008-PCI PSS/SSS + real `sdr_rx` decimation, `test_unified_r7_cell_nr.py` 6/6) + [`cell_nr_vectors.py`](../analysis/cell_nr_vectors.py) (`--selftest` 10/10); awaiting `COM9` flash + live `UNR_SYNC_SELFTEST`/`UNR_SCAN` |
| Unified Radio OS / R8 | **Partial (152 transitions + 36-run `r6` Flipper + 720-frame waterfall; 60-min soak open)** | [R5 HW validation](../experiments/sdr_integration/r5_s3_hw_validation_2026-12-25.md) (`total_leases=158`, `0 B` drift, `guard_b0=b1=b2=1`) + [R6 live](../experiments/sdr_integration/flipper_s3_r6_live_2026-12-25.md) (`session_403..438`, `36/36`, `720` contiguous frames @ `4.00 FPS`, `0` drops, `0` reboots; cumulative `114/114` Flipper sessions across `r2`+`r6`); 60-min multi-service soak open |
| Unified Radio OS / R9–R10 | Not accepted (R9 **SIMULATED** only) | [R9 scheduler sim](../experiments/sdr_integration/r9_scheduler_sim_2026-12-25.md) (`analysis/radio_os_scheduler.py`, `"simulated": true` — NOT live RF measurements); R9 requires R8 + matched on-device A/B trials |

The 2026-12-10 long Walk dropped 135,889 UART bytes; its comparison is exploratory and the
co-primary gate unavailable. See the [retained report](../experiments/walk_survey/reports/walk_soak_2026-12-10/walk_bundle_report.md).
Do not conflate zero-drop SDR trials with sustained Wi-Fi survey reliability.

## Raw-Ish Retention Matrix

| Raw-ish artifact target | Status | Evidence | Notes |
| --- | --- | --- | --- |
| bounded retained frame bytes on Flipper path | accepted | `experiments/flipper_sd/devrun_2026-06-08_224621_Packet/` and Lesson 17 data | proves retained `.pcap` sample path is real |
| bandwidth-stable post-fix retained raw sample | accepted | `experiments/flipper_sd/devrun_2026-06-15_230559_Packet/` | proves app stays responsive with capped raw export |
| canonical raw `EAPOL` frame-byte sample | partial | EAPOL topic + shared `packet_primary` | packet-summary EAPOL evidence exists; canonical retained raw sample still needs a cleaner accepted capture |
| canonical protected/encrypted data-frame sample | partial | Lesson 17 support bundles | protected-frame retention remains an upper-bound validation target |

## Analyzer Validation

Current generated analyzer outputs already summarize:

- passive RSSI
- packet yields
- CSI summary
- `RSSI_LINK`
- ping
- throughput

Historical generated references (2026-06 campaign; the signal model itself is unchanged, but the
file paths recorded inside these artifacts point at the pre-reorganization `docs/lesson_notes/`
layout and should not be followed literally):

- `docs/generated/signal_model_overview_2026-06-17.md`
- `docs/generated/signal_model_full_current_hardware_2026-06-17.md`
- `docs/generated/bandwidth_stability_2026-06-15.md`

## Current Honest Gaps

The current Wi-Fi curriculum gaps below remain open. System-wide next gates belong to the [Radio OS roadmap](sdr_lte_integration_plan.md), not this list:

1. one accepted `Lesson 15` retained run with real `FGSCAN RESULT`
2. one cleaner retained raw `EAPOL` frame-byte exemplar on the normal Flipper path
3. one cleaner retained protected/encrypted frame exemplar on the normal Flipper path
4. more repeated `Lesson 20` joined-link runs for stronger signal-vs-performance comparison

## Validation Rule

Do not promote a path from `partial` or `smoke` to `accepted` until:

- the normal Flipper path runs it
- retained artifacts are readable
- the analyzer or lesson-facing note can explain the result
- the lesson/data copy is updated when the feature is curriculum-facing
