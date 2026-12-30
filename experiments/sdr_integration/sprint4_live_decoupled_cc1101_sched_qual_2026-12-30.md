# Sprint 4 Live Decoupled Acquisition, Controlled RF (A3/A4/Phase), Flipper CC1101, and Multi-Protocol Scheduler Qualification Report (2026-12-30)

Live hardware qualification of Sprint 4 on `develop` (`517fc82` plus the Official Flipper `1.4.3` CLI parser/flag update documented in §4.2) passed across **ESP32-S3 Native USB (`COM12`, `VID:PID=303A:1001`, exact CI `576a926` `public_unified` firmware)** and **Flipper Zero (`COM5`, `VID:PID=0483:5740`, Official `1.4.3` `8622f1a2`)** with zero firmware edits, zero flashing, and strictly passive receive-only RF operation (`tx_armed=0`, `sdr_tx=0`, `auto_tx=0`, strict Flipper Sub-GHz RX-only allowlist). Across all five qualification stages, the S3 remained on a single unbroken `66,894.8 s` (`18.58 h`) boot (`boot_id=2937d1cb`, `644/644` leases and cleanups, `+579` new Sprint 4 leases, `0` faults, `0` UART/USB overflows, `0` reboots, `0 B` steady-state heap drift at `122,932 B`, `heap_int_min=72,112 B >= 60,000 B`, `UFAULT_SELFTEST ok=1`) and Flipper `COM5` remained cleanly idle at the `>: ` Desktop prompt (`uptime=47h 04m 03s`, `Free heap=109,792 B`).

Headline outcomes:
- **P0 Concurrent UI + Decoupled Acquisition Stress (`COM12`):** `150 s` live `eu_band1` run (`157.20 s` wall incl. worker drain) under `--decode-mode async_process --phase-mode jitter --segment-bursts 10` captured **`160/160` bursts across `16/16` segments (`7.399 MiB`)** with **`0` `tx_write_err`, `0` RX overflows, `0` CRC32 errors, `0` lost/deferred segments**, distinct decode worker PID (`56144` vs. parent `51024` vs. UI `37592`), observable `live_status.json` queue metrics (`checkpoint_seq=46`, `q_hw=1/16`), and **`0` HTTP errors** while a concurrent client polled all live UI endpoints and completed **`14/14` bounded `202 -> completed` async cellular decode jobs (`max_workers=1`, `max_concurrent_observed=1`)**.
- **P1 Controlled RF A3 / A4 / Phase Jitter (`COM12`):** A3 gain sweeps (`auto, 20, 40, 60, 75` at `2140` & `2437 MHz`, `100/100` bursts CRC32 PASS) confirmed AGC tracks near `gain=75` on weak indoor Band 1 (`0.017%` clipping) while backing off on live 2.4 GHz ISM traffic (`0.065%` clipping, `34.40 dB` max SNR vs. `15.49%` clipping at manual `gain=75`). A4 `+2.0 MHz` LO center-shift pairs (`2140/2142`, `2655/2657`, `2437/2439 MHz`) separated real external RF carriers shifting by `-2.0 MHz` (`-1,999.6 kHz` at `2140->2142 MHz`, `-1,982.1 kHz` at `2437->2439 MHz`) from a stationary `-5.000 MHz` internal baseband spur (`-63.8 kHz` shift) and `+2.0 MHz` I/Q image products. Fifty-burst jittered phase capture (`1–20 ms`) doubled `gap_us mod 20 ms` bin occupancy (`3/10 -> 6/10`), cut $\chi^2$ by `60.6%` (`179.78 -> 70.80`), lifted uniformity (`0.5923 -> 0.8395`), and reduced aliasing risk from `high` to `moderate`.
- **P1 Flipper CC1101 Strictly Passive Sub-GHz (`COM5`):** Verified both stock Official `1.4.3` (`Debug` OFF) automatic passive fallback (`24/24` `subghz rx` probes, `0` false decoded lines) and live 4-band CC1101 RSSI floor & repeatability (`36/36` `subghz rx_carrier` probes, `1.000` valid bin fraction, pooled RSSI std `0.094–0.167 dB` across `433.92 / 435–438 / 868.35 MHz` and `1.569 dB` across `400–406 MHz`, median tune `86.75 ms`, dwell `600.72 ms`, teardown `147.90 ms`, `idle_recovered=True`).
- **P2 5/5-Measured Calibration, WP6 Replay & Live Paired Scheduler Pilot (`COM12` + `COM5`):** Executed `2` randomized paired `30 s` trials (`FixedScan`, `EDF`, `ucb_fair`) across all `5` live modalities (`411/411` valid live steps, `0` faults, `0.00%` misses, `rx_only_verified=True`), exported the first **5/5-measured** hardware calibration JSON (`total_provenance="measured"`, honest `split_provenance="estimated_from_total"`), and verified WP6 20-seed offline replay (`ucb_fair` `+0.116 / +0.108 / +0.115` info/s over `FixedScan` with `0.33% / 1.78% / 8.33%` misses; symmetric negative control `uniform_matched_overhead` CIs crossing `0`).

> **Evidence and privacy boundary:** All raw `.iq8` captures, Observatory bundles, calibration JSONs, replay outputs, and serial logs stay outside Git under local `C:\fg\sprint4_hw_runs\`. No real MAC addresses, SSIDs, passphrases, Flipper device serial/names, or personal workstation paths appear in this report. Short bench pilots and offline replays do not claim comparative field superiority.

---

## 1. Exact Software and Hardware Baseline

| Component | Exact Identity / Hash | Role & Status |
| --- | --- | --- |
| Repository branch (`develop`) | Base `517fc8224b61bf86a0f56fbe027ccea842f528eb` (Sprint 4 Phase 1, [CI run 52775434806](https://github.com/haotianh9/flippergotchi/actions/runs/52775434806), `6/6` GREEN) + minimal Official `1.4.3` Sub-GHz parser & `--out-dir` fix (§4.2) | Active test & integration branch (`master` untouched at `b23763d`, `LICENSE`/`vendor/`/`firmware/**` untouched) |
| ESP32-S3 Firmware (`COM12`, `303A:1001`) | Exact CI `576a9267c5` ([CI run 52609916952](https://github.com/haotianh9/flippergotchi/actions/runs/52609916952)) `public_unified`: `Firmware.bin` `1,020,848 B` (`f984be91184aa3761dd061c7b642a3218cc822db8c4010c24fd6ae17b560efe3`), `bootloader.bin` `18,832 B` (`0484f091...`), `partitions.bin` `3,072 B` (`c9a826e8...`) | Already flashed prior to Sprint 4; `fw=unified-rc1-2`, `idf=v6.1.1`, `console=usb_jtag`, `iq_tx=usb_jtag`, `boot_id=2937d1cb`, `tx_armed=0` |
| Flipper Zero (`COM5`, `0483:5740`) | Official firmware `1.4.3` (`8622f1a2`, `firmware_commit_dirty=false`), `radio_alive=true`, `radio_stack=1.20.0.2`; matched CI `public_release` FAP `156,528 B` (`c16e2a72...`) | Strictly passive USB CDC CLI Sub-GHz CC1101 receiver (`0` TX commands; `Debug` mode OFF before and after session) |

Pre-session `COM12` baseline (`uptime_ms=65,748,676`): `owner=IDLE`, `lease_id=65`, `total_leases=65` (`wifi=5`, `sdr=55`, `ble=5`), `cleanup_count=65`, `fault_count=0`, `uart_overflows=0`, `heap_int_free=122,932 B`, `heap_int_min=76,872 B`, `UFAULT_SELFTEST ok=1`. Pre-session `COM5` baseline: `Uptime: 46h 44m 39s`, `Free heap size: 109,784 B`.

---

## 2. P0 — Live Concurrent UI + Decoupled Acquisition CPU Stress Test (`COM12`)

[`tools/radio_observatory_ui.py`](../../tools/radio_observatory_ui.py) ran on loopback `127.0.0.1:60055` (`--sessions-dir C:\fg\sprint4_hw_runs\p0_stress`) simultaneously with [`tools/auto_radio_observatory.py`](../../tools/auto_radio_observatory.py) (`--source live --port COM12 --transport usb_jtag --decode-mode async_process --phase-mode jitter --jitter-min-ms 1 --jitter-max-ms 20 --band eu_band1 --bursts 10 --segment-bursts 10 --duration-s 150 --out-dir C:\fg\sprint4_hw_runs\p0_stress\run_live --exact-out-dir`) while a background HTTP stress client continuously polled all live status, session, spectrum, waterfall, and cellular endpoints and submitted asynchronous cellular decode jobs (`POST /api/session/<id>/cellular?async=1` -> `202 Accepted` -> `/api/jobs/<id>`).

| Verification Criterion | Measured P0 Result (`p0_stress_summary.json`) | Verdict |
| --- | --- | :---: |
| Acquisition duration & clean budget stop | `152.98 s` acquisition (`157.20 s` wall incl. worker drain), `cycles_completed=6`, `budget_stop_reason=duration_budget_reached`, exit code `0` | **PASS** |
| Bursts, segments & zero data loss | **`160/160` bursts IEEE CRC32 PASS** across **`16/16` completed segments** (`segments_index.json`), `0` pending, `0` deferred, `0` lost segments (`7.399 MiB` on disk) | **PASS** |
| Serial/USB error counters | **`0` `tx_write_err`**, **`0` `uart_overflows`**, **`0` CRC32 errors**, **`0` `failures_count`** (`+202` S3 SDR leases `65 -> 267`, `267/267` cleanups) | **PASS** |
| Separate OS worker process isolation | Observatory parent PID `51024`, UI server PID `37592`, decoupled `async_process` decode worker PID **`56144`** (distinct PID) | **PASS** |
| Observable queue & `live_status.json` metrics | `checkpoint_seq=46`, `decode_queue_max=16`, `decode_queue_high_water=1`, `decode_segments_queued=16`, `decode_segments_completed=16`, `decode_segments_failed=0`, `decode_backpressure_waits=0`, `decode_backpressure_deferred=0` | **PASS** |
| Concurrent UI endpoint stress (`0` HTTP errors) | `/api/live/status` `21/21` `200 OK` (`17` observed `active=true`), `/api/sessions` `21/21` `200 OK` (dynamically discovered `obs-run_live` mid-capture), `/overview` `21/21`, `/spectrum` `21/21`, `/waterfall` `21/21`, `GET /cellular` `7/7`, **`0` HTTP/client errors** | **PASS** |
| Bounded async UI cellular job queue (`202` -> `/api/jobs/<id>`) | **`14/14` jobs completed (`0` failed, `0` `429`)** incl. `11` async `202` jobs submitted during live capture plus a full `160`-burst post-run decode (`52.44 s`, `no_indoor_decode`); **`max_workers=1`**, **`max_concurrent_observed=1`**, `high_water_pending=2` | **PASS** |
| Spur rejection & indoor cellular honesty | `3` static spurs filtered (`2` `40 MHz` internal clock harmonics at `2120.0` & `2160.0 MHz` + `1` `static_dc_residual` at `2123.875 MHz`, LO `2124.0 MHz`), `159` FFT spur notches applied (max `82.21 dB` suppression), `0/160` LTE and `0/160` NR false alarms (`no_decode_bursts=160`) | **PASS** |
| Post-run S3 device health & restoration | `rf_owner=IDLE`, `tx_armed=0`, `rf_uncertain=0`, `baud=115200`, `heap_int_free=122,932 B` (`0 B` drift), `heap_int_min=76,872 B`, same `boot_id=2937d1cb`, `UFAULT_SELFTEST ok=1` | **PASS** |

---

## 3. P1 — Controlled RF Experiments A3, A4, and Fixed vs. Jittered Phase (`COM12`)

### 3.1 Experiment A3 — Manual Gain Sweep vs. AGC (`2140 MHz` Band 1 & `2437 MHz` ISM Control)

Ten `16,380`-sample `16 MS/s` bursts (`K=10` per setting, `100/100` bursts CRC32 PASS, `100/100` `pll_in_window=1`, `rf_owner=IDLE` after every capture) were acquired over `COM12` across `gain = auto, 20, 40, 60, 75` (`a3_summary.json`, with `clipping_pct` computed by `sdr.analyze_noise_spur_clipping(..., full_scale=127.0)`):

| Center (`MHz`) | Gain Setting | Reported `gain_code` | Mean Noise Floor (`dB`) | Floor Std (`dB`) | Mean RMS (`LSB`) | Mean DC Offset (`LSB`) | Mean Clipping (`%`) | Max Clipping (`%`) | Mean SNR (`dB`) | Max SNR (`dB`) |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `2140` (Band 1) | `auto` | `-1` (AGC) | `14.86` | `1.14` | `59.65` | `56.67` | `0.0171%` | `0.1709%` | `7.42` | `12.55` |
| `2140` (Band 1) | `20` | `20` | `-3.96` | `0.69` | `1.84` | `1.71` | `0.0000%` | `0.0000%` | `2.19` | `2.73` |
| `2140` (Band 1) | `40` | `40` | `-3.51` | `0.28` | `3.84` | `3.77` | `0.0000%` | `0.0000%` | `3.14` | `3.98` |
| `2140` (Band 1) | `60` | `60` | `2.00` | `0.58` | `8.42` | `8.31` | `0.0000%` | `0.0000%` | `5.41` | `6.29` |
| `2140` (Band 1) | `75` | `75` | `15.07` | `3.18` | `52.36` | `51.68` | `0.0208%` | `0.2076%` | `6.25` | `7.64` |
| `2437` (ISM 2.4) | `auto` | `-1` (AGC) | `20.29` | `4.91` | `18.67` | `3.94` | `0.0653%` | `0.2992%` | `14.55` | `34.40` |
| `2437` (ISM 2.4) | `20` | `20` | `6.03` | `10.22` | `4.24` | `0.50` | `0.0000%` | `0.0000%` | `6.02` | `6.89` |
| `2437` (ISM 2.4) | `40` | `40` | `2.19` | `6.93` | `2.70` | `1.07` | `0.0000%` | `0.0000%` | `7.46` | `17.75` |
| `2437` (ISM 2.4) | `60` | `60` | `17.97` | `16.71` | `34.93` | `1.58` | `8.1911%` | `64.0415%` | `8.16` | `12.72` |
| `2437` (ISM 2.4) | `75` | `75` | `28.29` | `11.14` | `60.45` | `1.83` | `15.4890%` | `46.7827%` | `11.62` | `26.24` |

**Physical interpretation:** On weak indoor Band 1 (`2140 MHz`), noise floor and RMS rise monotonically from `gain=20` (`-3.96 dB`, `1.84 LSB`) to `gain=75` (`15.07 dB`, `52.36 LSB`), and `gain=auto` tracks near `gain=75` with minimal clipping (`0.017%` mean, `0.171%` max) and the highest SNR (`7.42 dB` mean / `12.55 dB` max). On live 2.4 GHz ISM traffic (`2437 MHz`), fixed high gains saturate the 8-bit ADC heavily (`8.19%` mean / `64.04%` max single-burst clipping at `gain=60`; `15.49%` mean / `46.78%` max single-burst clipping at `gain=75`), whereas `gain=auto` backs off dynamically to hold mean clipping to `0.065%` (`0.299%` max, `237×` lower mean clipping than `gain=75`) while achieving `14.55 dB` mean / `34.40 dB` max SNR.

### 3.2 Experiment A4 — LO Center-Shift External-vs.-Spur Classification (`--compare-dirs`)

Three `+2.0 MHz` paired observatory runs (`K=20` `16,380`-sample `16 MS/s` bursts per center, `auto_radio_observatory.py --compare-dirs` + `classify_external_vs_spur_by_lo_shift()`, `a4_summary.json`) tested whether detected baseband peaks shift by $-\Delta f_{\text{LO}} = -2.0\text{ MHz}$ (real external RF), remain fixed at $0\text{ Hz}$ (internal baseband spur), or shift by $+\Delta f_{\text{LO}} = +2.0\text{ MHz}$ (I/Q image/mirror):

| Frequency Pair ($\Delta f_{\text{LO}} = +2.0\text{ MHz}$) | Prominence Threshold | Floor A / B (`dB`) | `external_rf` (`-2.0 MHz`) | `internal_baseband_spur` (`0 Hz`) | `image_or_inverted` (`+2.0 MHz`) | `ambiguous_both` / `other` | Dominant Classification & Key Observed Peaks |
| --- | :---: | :---: | ---: | ---: | ---: | ---: | --- |
| `2140` vs. `2142 MHz` (Band 1) | `8 dB` (default) | `14.97 / 15.79` | `0` | `0` | `1` | `0 / 1` | `image_or_inverted_lo_shift`: `-7.062 MHz` shifted `+2,004.9 kHz` (`+4.9 kHz` err) |
| `2140` vs. `2142 MHz` (Band 1) | `6 dB` (sensitive) | `14.97 / 15.79` | `4` | `0` | `3` | `0 / 2` | `external_rf`: **`-4.000 MHz` shifted `-1,999.6 kHz` (`0.43 kHz` err)**; `+7.957 MHz` shifted `-1,957.0 kHz`; plus `3` I/Q image peaks at `-7.06..-7.92 MHz` |
| `2655` vs. `2657 MHz` (Band 7) | `8 dB` / `6 dB` | `12.78 / 12.22` | `0` / `0` | `0` / `0` | `0` / `0` | `0 / 0` (`1 / 0` @ `6 dB`) | `no_peaks_detected` at `8 dB` (quiet indoor Band 7 floor); `1` weak `6.01 dB` peak at `+6.288 MHz` |
| `2437` vs. `2439 MHz` (ISM 2.4 control) | `8 dB` (default) | `28.22 / 29.30` | `1` | `1` | `0` | `3 / 0` | `mixed_external_and_spur`: **`-1.770 MHz` (`8.61 dB`) shifted `-1,982.1 kHz` (`external_rf`, `17.9 kHz` err)**; **`-5.000 MHz` (`10.33 dB`) stayed stationary (`-63.8 kHz`, `internal_baseband_spur`)**; `3` wideband Wi-Fi OFDM peaks present at both offsets (`ambiguous_both_present`) |
| `2437` vs. `2439 MHz` (ISM 2.4 control) | `6 dB` (sensitive) | `28.22 / 29.30` | `3` | `1` | `0` | `12 / 0` | `mixed_external_and_spur`: separates `3` shifted external ISM features from the stationary `-5.000 MHz` internal spur amid `12` wideband 20 MHz Wi-Fi OFDM bins |

All three `--compare-dirs` runs automatically detected `varied_axes=["A4_center_shift_lo"]` and persisted `comparison_summary.json` and `comparison_report.md`.

### 3.3 Fixed vs. Jittered Sampling Phase (`50` Live Bursts @ `2140 MHz`, `COM12`)

Fifty live `16,380`-sample `16 MS/s` bursts (`50/50` IEEE CRC32 PASS, `0` sequence gaps, `rf_owner=IDLE`) were captured with `--phase-mode fixed` vs. `--phase-mode jitter --jitter-min-ms 1 --jitter-max-ms 20` (`phase_summary.json`):

| Mode (`50` Bursts @ `2140 MHz`) | `gap_us` Min / Med / P95 / Max (`ms`) | $\eta_{\text{capture}}$ | Period Mod | Bin Occupancy (`10` Bins) | $\chi^2$ (`df=9`) | $p$-Value | Uniformity Score | Aliasing Risk |
| --- | --- | ---: | :---: | :---: | ---: | ---: | ---: | :---: |
| `fixed` (back-to-back) | `88.84 / 89.91 / 91.94 / 93.67` | `0.011476` | `5 ms` | `8/10 (0.80)` | `44.67` | `1.0e-6` | `0.8987` | `low` |
| `fixed` (back-to-back) | `88.84 / 89.91 / 91.94 / 93.67` | `0.011476` | `10 ms` | `6/10 (0.60)` | `114.47` | `<1e-16` | `0.7404` | `moderate` |
| `fixed` (back-to-back) | `88.84 / 89.91 / 91.94 / 93.67` | `0.011476` | **`20 ms`** | **`3/10 (0.30)`** | **`179.78`** | `<1e-16` | **`0.5923`** | **`high`** |
| `jitter` (`1–20 ms`) | `284.97 / 299.96 / 315.02 / 325.97` | `0.003484` | `5 ms` | `8/10 (0.80)` | `33.24` | `1.21e-4` | `0.9246` | `low` |
| `jitter` (`1–20 ms`) | `284.97 / 299.96 / 315.02 / 325.97` | `0.003484` | `10 ms` | `6/10 (0.60)` | `71.20` | `<1e-16` | `0.8385` | `moderate` |
| `jitter` (`1–20 ms`) | `284.97 / 299.96 / 315.02 / 325.97` | `0.003484` | **`20 ms`** | **`6/10 (0.60)`** | **`70.80`** | `<1e-16` | **`0.8395`** | **`moderate`** |

**Quantitative improvement & OS timing finding:** Under `fixed` cadence, `gap_us` clusters within `4.8 ms` around `89.91 ms` (`4.5 × 20 ms`), collapsing `gap_us mod 20 ms` into `3/10` bins (`counts=[0,0,0,0,26,21,2,0,0,0]`, `aliasing_risk=high`). Enabling `--phase-mode jitter --jitter-min-ms 1 --jitter-max-ms 20` widens `gap_us` to a `41.0 ms` span (`2.05×` the `20 ms` 5G NR SSB period), **doubling `mod 20 ms` occupancy (`3/10 -> 6/10`), reducing $\chi^2$ by `60.6%` (`179.78 -> 70.80`), raising uniformity by `+0.2471` (`0.5923 -> 0.8395`), and lowering overall aliasing risk from `high` to `moderate`**. Jittered `mod 20 ms` counts (`[0,0,13,13,2,0,0,15,4,2]`) remain bimodal rather than `10/10` flat because default Windows `time.sleep()` timer resolution (`~15.6 ms`) quantizes short host sleeps into discrete ~15.6 ms buckets; `ts_start_mod_us` already spans `10/10` bins (`U=0.9822`, `risk=low`) at both `10 ms` and `20 ms`.

---

## 4. P1 — Live Flipper Zero CC1101 Strictly Passive Sub-GHz Verification (`COM5`)

### 4.1 Live Official `1.4.3` Sub-GHz Verification Across All Four Passive Bands

[`tools/run_subghz_passive_test.py`](../../tools/run_subghz_passive_test.py) was verified against the attached Flipper Zero (`COM5`, Official `1.4.3` `8622f1a2`) strictly over pure-MITNC [`tools/flipper_serial_cli.py`](../../tools/flipper_serial_cli.py) (`Gate G5: CLEAR`, zero TX/chat commands):

1. **Stock Official `1.4.3` default (`Debug` OFF, `24/24` probes, `dwell_ms=200`, `subghz_com5_rx_fallback`):** `subghz rx_carrier` returned `Usage:` immediately because Official `1.4.3` gates `rx_carrier` behind `sysctl debug`. The harness automatically fell back to strictly passive `subghz rx <freq_hz> 0`, tuned all 4 bands cleanly (`rx_carrier_fallback_triggered=True`, `effective_cli_mode=rx`, `rx_only_guard_verified=True`, `idle_recovered=True`, `0` false decoded protocol lines), with median `total_elapsed_s=250.56 ms`, `teardown_s=49.92 ms`, `overhead_s=50.56 ms`.
2. **Live CC1101 RSSI floor, repeatability, and direct split timing (`36/36` probes, `dwell_ms=600`, `subghz_com5`):** Temporarily enabled `sysctl debug 1` strictly for passive `subghz rx_carrier` RSSI sampling (keeping the harness allowlist unchanged and immediately restoring `sysctl debug 0` in a `finally` block). Flipper `1.4.3` emitted live CC1101 RSSI readings at `~200 ms` cadence (`3` samples per `600 ms` dwell) and reported exact quantized CC1101 PLL frequencies (`rx_only_guard_verified=True`, `idle_recovered=True`, `0` false decoded lines):

| Passive Band | Range (`MHz`) | Probe Frequencies (`MHz`) | Live PLL Peak Readback (`Hz`) | Repeats | Valid Bin Frac | Noise Floors Across 3 Sweeps (`dBm`) | Peak Mean (`dBm`) | Pooled RSSI Std (`dB`) | Peak Jitter (`Hz`) |
| --- | --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| `radiosonde_400` | `400.00–406.00` | `400.10, 403.00, 405.90` | `400,099,914` | `3` | `1.000` | `-90.17 / -94.33 / -91.50` | `-85.50` | `1.569` | `0` |
| `ism_433` | `433.05–434.79` | `433.15, 433.92, 434.69` | `433,919,830` | `3` | `1.000` | `-97.67 / -97.83 / -97.67` | `-96.89` | `0.125` | `0` |
| `amateur_sat_435` | `435.00–438.00` | `435.10, 436.50, 437.90` | `436,499,755` | `3` | `1.000` | `-97.67 / -97.50 / -97.67` | `-97.28` | `0.094` | `0` |
| `ism_868_eu` | `868.00–868.60` | `868.10, 868.35, 868.50` | `868,099,914` / `868,349,853` | `3` | `1.000` | `-103.17 / -103.00 / -102.83` | `-102.72` | `0.167` | `249,939`\* |

\*On the flat `-103 dBm` indoor 868 MHz noise floor, `868.10` and `868.35 MHz` differed by `<0.5 dB` (one CC1101 RSSI quantization step), causing the flat-floor maximum to alternate between adjacent bins. All RSSI values are uncalibrated relative CC1101 dBm readouts (`calibrated=false`).

- **Direct CC1101 CLI timing (`36` probes, `subghz_calibration.json`):** `median_total_elapsed_s=835.28 ms` (`mean 837.30 ms`, `max 879.39 ms`), `median_tune_setup_s=86.75 ms` (`send -> Receiving at frequency`), `median_actual_dwell_s=600.72 ms`, `median_teardown_s=147.90 ms` (`Ctrl-C -> >: ` prompt), `median_overhead_s=234.51 ms` (`total_provenance="measured"`, `split_provenance="measured"`).

### 4.2 Minimal Live-Hardware Parser Fix (`tools/run_subghz_passive_test.py`)

Live probing on Official `1.4.3` revealed that `subghz rx` emits status banners (`Load_keystore keeloq_mfcodes OK`, `Load_keystore keeloq_mfcodes_user Absent`, `Packets received 0`) and exact PLL frequency banners (`Listening at frequency: 433919830 device: 0` / `Receiving at frequency 433919830 Hz`). Without filtering status banners, `parse_flipper_subghz_output()` appended them to `decoded_lines`, which would cause false `OBSERVED_SIGNAL` counts under stock `Debug` OFF fallback. We applied a minimal fix in [`tools/run_subghz_passive_test.py`](../../tools/run_subghz_passive_test.py) (preserving the strict fail-closed RX-only allowlist untouched) to filter `Load_keystore`, `Packets received <N>`, and CLI `Usage:` lines, parse exact reported CC1101 PLL frequencies, and add optional `--out-dir` support to both [`tools/run_subghz_passive_test.py`](../../tools/run_subghz_passive_test.py) and [`tools/run_live_scheduler_experiment.py`](../../tools/run_live_scheduler_experiment.py), covered by `test_official_143_output_parsing_filters_status_lines_and_extracts_pll_hz` in [`tests/test_subghz_passive_obs.py`](../../tests/test_subghz_passive_obs.py) (`17/17` OK).

---

## 5. P2 — 5/5-Measured Hardware Calibration, WP6 Replay, and Live Paired Multi-Protocol Scheduler Pilot (`COM12` + `COM5`)

### 5.1 Live Paired Multi-Protocol Scheduler Pilot (`COM12` + `COM5`)

[`tools/run_live_scheduler_experiment.py`](../../tools/run_live_scheduler_experiment.py) executed `2` randomized paired `30.0 s` trial blocks (`seed=20261230`; Trial 0 order `FixedScan -> ucb_fair -> EDF`, Trial 1 order `ucb_fair -> FixedScan -> EDF`) across all `5` live modalities (`wifi`, `ble`, `sdr_iq`, `cellular` on ESP32-S3 `COM12` plus `subghz` on Flipper `COM5`, `live_sched_pilot/live_scheduler_report.json`):

| Policy (`N=2 × 30 s` Live) | Mean Steps | Mean Elapsed (`s`) | Info Rate (`ΔI/s`) | Paired $\Delta$ vs. `FixedScan` | Valid Cov % | Deadline Miss % (Misses/Checks) | Jain Fairness | `signal / no_signal / invalid_data` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `FixedScan` | `68.0` | `30.13` | `1.1642` | `0.0000` (baseline) | `72.0%` | `0.00%` (`0/136`) | `0.9971` | `86 / 50 / 0` |
| `EDF` | `67.0` | `29.83` | `1.1373` | `-0.0268 ± 0.0180` | `73.1%` | `0.00%` (`0/134`) | `0.9929` | `86 / 48 / 0` |
| `ucb_fair` | `70.5` | `29.96` | `1.1552` | `-0.0089 ± 0.0014` | `70.3%` | `0.00%` (`0/141`) | `0.9466` | `85 / 56 / 0` |

- **Execution integrity:** **`411/411` live steps valid (`0` `invalid_data`, `0` faults)** across `302` passive S3 commands (`UWIFI`, `UBLE`, `USDR`, `ULTE_SCAN`, `UINFO`/`USTATUS`/`STOP`) and `111` passive Flipper CC1101 commands (`subghz rx`), `rx_only_verified=True`, `flipper_idle_ok=True`, and clean `rf_owner=IDLE` teardown.
- **Honest interpretation:** In this short `30 s` stationary indoor pilot (`~68–71` steps across `8` tasks), `FixedScan` (`1.1642` info/s) slightly exceeded `ucb_fair` (`1.1552` info/s, $\Delta=-0.0089$) and `EDF` (`1.1373` info/s, $\Delta=-0.0268$) because indoor Wi-Fi/BLE/SDR are continuously active while indoor LTE/Sub-GHz are quiet, and UCB exploration/fairness allocated more visits to `subghz` (`18.4%` vs. `13.7%` valid coverage share). This pilot confirms end-to-end live multi-protocol scheduling mechanics, zero-fault execution, and real timing export; comparative field superiority remains an open multi-location paired field study under [`AUTONOMOUS_AGENT_OPTIMIZATION.md`](../../AUTONOMOUS_AGENT_OPTIMIZATION.md).

### 5.2 5/5-Measured Hardware Calibration (`full_measured_hw_calibration.json`) and WP6 Replay (`wp6_full_measured_replay.json`)

Merging the `411` live step timings from `COM12` + `COM5` into `C:\fg\sprint4_hw_runs\full_measured_hw_calibration.json` closed the final modeled modality (`subghz`) so all `5/5` modalities now carry `total_provenance="measured"` with honest `split_provenance="estimated_from_total"` (and cross-referenced against the `36`-probe `COM5` `rx_carrier` direct split `86.75 / 147.90 ms`):

| Modality | RF Chain | Live Steps | `total_provenance` | `split_provenance` | Median Total (`ms`) | Median Obs (`ms`) | Median Overhead (`ms`) | `t_setup / t_restore` (`ms`) |
| --- | --- | ---: | --- | --- | ---: | ---: | ---: | ---: |
| `wifi` | `esp32s3` | `152` | `measured` | `estimated_from_total` | `520.73` | `499.22` | `21.51` | `10.75 / 10.75` |
| `ble` | `esp32s3` | `50` | `measured` | `estimated_from_total` | `550.56` | `500.00` | `50.56` | `25.28 / 25.28` |
| `sdr_iq` | `esp32s3` | `55` | `measured` | `estimated_from_total` | `24.14` | `0.26` | `23.88` | `11.94 / 11.94` |
| `cellular` | `esp32s3` | `43` | `measured` | `estimated_from_total` | `530.93` | `8.02` | `522.91` | `261.45 / 261.45` |
| `subghz` | `flipper_cc1101` | `111` | `measured` | `estimated_from_total` | `489.13` | `250.50` | `238.63` | `119.32 / 119.32`\* |

\*Cross-checked by the independent `36`-probe `COM5` `subghz rx_carrier` pass measuring `234.51 ms` total overhead (`86.75 ms` setup + `147.90 ms` teardown).

Running [`tools/run_multiprotocol_replay.py`](../../tools/run_multiprotocol_replay.py) with `--calibration-json full_measured_hw_calibration.json --seeds 20 --budget-s 120 --walk-input examples/rc1_sample_session` (`OFFLINE SIMULATED REPLAY`, NOT live field superiority):

| Regime (`N=20 × 120 s`, 5/5-Measured Calibration) | `UCB - FixedScan` (`ΔI/s`, 95% CI) | `UCB` Miss % | `ucb_fair - FixedScan` (`ΔI/s`, 95% CI) | `ucb_fair` Miss % | `ucb_fair` Jain |
| --- | --- | ---: | --- | ---: | ---: |
| `stationary` (`1 Mbaud`, `80 J`) | `+0.1693` (`[+0.1609, +0.1780]`) | `8.24%` | **`+0.1156`** (`[+0.0991, +0.1299]`) | **`0.33%`** | `0.911` |
| `nonstationary_bursty` (`1 Mbaud`, `80 J`) | `+0.2488` (`[+0.2203, +0.2763]`) | `7.81%` | **`+0.1082`** (`[+0.0970, +0.1197]`) | **`1.78%`** | `0.894` |
| `bandwidth_constrained` (`115200`, `55 J`, `450 KB`) | `+0.2875` (`[+0.2746, +0.3004]`) | `8.18%` | **`+0.1152`** (`[+0.1019, +0.1298]`) | **`8.33%`** | `0.767` |
| `uniform_control` (heterogeneous overhead) | `+0.0478` (`[+0.0335, +0.0624]`) | `6.01%` | `+0.0225` (`[+0.0129, +0.0320]`) | `0.34%` | `0.978` |
| `uniform_matched_overhead` (symmetric negative control) | **`-0.0062`** (`[-0.0158, +0.0030]`) | `5.58%` | **`-0.0055`** (`[-0.0172, +0.0057]`) | **`0.00%`** | `0.986` |

---

## 6. Final Hardware Idle Health and Honest Remaining Physical/Field Work

### 6.1 Post-Session Hardware Health (`final_hw_health.json`)

- **ESP32-S3 (`COM12`):** `UINFO` `fw=unified-rc1-2`, `profile=public_unified`, `boot_id=2937d1cb` (unchanged across entire session), `uptime_ms=66,894,837` (`18.58 h` unbroken); `USTATUS` `owner=IDLE`, `lease_id=644`, `total_leases=644` (`wifi=161`, `sdr=427`, `ble=56`), `cleanup_count=644`, `overlap_rejects=0`, `fault_count=0`, `teardown_faults=0`, `uart_overflows=0`, `tx_armed=0`, `rf_uncertain=0`, `guard_ok=1`; `UMEM` `heap_int_free=122,932 B` (`0 B` net delta vs. pre-session), `heap_int_min=72,112 B` (`+12,112 B` above the `60,000 B` floor), `stack_hwm=2,824 B`; `UFAULT_SELFTEST` **`ok=1`** (`wdt_ok=1`, `teardown_lockout_ok=1`, `tx_disarmed_ok=1`, `admission_blocked_ok=1`, `bounded_timeout_ok=1`, `rtc_diag_ok=1`, `restore_ok=1`).
- **Flipper Zero (`COM5`):** Cleanly idle at `>: ` Desktop prompt (`Debug` OFF), `Uptime: 47h 04m 03s` (`0` reboots), `Free heap size: 109,792 B` (`0 B` leak vs. pre-session `109,784 B`).

### 6.2 Open Physical, Field, and Governance Items

This indoor bench qualification does **not** close the following items, which remain explicitly open:
1. **Controlled RF field experiments A1 / A2 / A5 & outdoor OTA cellular MIB decode:** Indoor vs. window vs. outdoor reception walks (A1), antenna orientation sweeps (A2), bare vs. enclosure comparisons (A5), repeatable outdoor Band 1 / Band 7 CRC-valid LTE/NR MIB decoding, and board-specific XTAL ppm calibration.
2. **Mechanical & portable hardware validation:** 3D-printed Flipper + S3 enclosure fit/retention, portable 5 V OTG battery draw, and `3 × 30 min` independent real-button Walk Survey sessions.
3. **Wired transport reconnect checks (`H4`/`H7`):** Direct CH343 (`1A86:55D3`) `115200`/`1 Mbaud` + `UBAUD` idle revert on the board `UART` jack and Flipper 4-wire harness reconnect verification.
4. **Long-duration endurance soaks:** `1 h` and `12 h` segmented continuous Observatory soaks, plus final frozen `alpha.2` single-candidate CI binary `2 × 60 min` passive and representative mixed-service soaks (`>=3,600 s` each, `>=60,000 B` heap floor) before any release merge into `master`.
5. **Confirmatory multi-location scheduler field trials & optional peers:** Randomized multi-location paired hardware trials (`>=3` locations, `>=3` reliability-matched trials per arm) for comparative scheduler superiority; optional authenticated `SoftAP` (`LabAP`) and non-Win32 `BLE Client` (`GattCli`) peer exchanges.
6. **Owner-only governance (`RC6` / `RC7`):** Immediate rotation of historically exposed Wi-Fi credentials, owner-executed multi-branch RC6 history rewrite and remote cleanup ([`docs/publication_privacy.md`](../../docs/publication_privacy.md)), and RC7 G1/G2 rights scope sign-off ([`docs/mitnc_permissions_and_clearance_pack.md`](../../docs/mitnc_permissions_and_clearance_pack.md)).
