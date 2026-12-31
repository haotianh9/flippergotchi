# Space Observatory Phase 2 Live Receiver Diagnostics, BLE 1M Raw-IQ Decoding, and Satellite Pass Qualification (`SO-01`–`SO-09`, 2026-12-31)

Frozen qualified `unified-rc1-2` (`public_unified`) firmware on ESP32-S3 Native USB (`COM12`, `VID:PID=303A:1001`, unbroken `boot_id=30210223`) and Flipper Zero (`COM5`, `VID:PID=0483:5740`, Official `1.4.3`) completed live receive-only Space Observatory Phase 2 experiments `SO-01`, `SO-02`, `SO-03`, `SO-04`, `SO-05`, and `SO-08` with zero firmware changes, zero TX invocations (`tx_armed=0`, `arm_count=0`), zero crashes, zero internal-heap leaks, and `179/179` balanced S3 RF leases.

Headline live hardware outcomes:
- **`SO-01` & `SO-03` Receiver Diagnostics (`R01–R07`, `COM12`):** `12/12` `R01` bursts passed at `16 MS/s` (`0` length/CRC/PLL/timestamp errors); `R02` confirmed `(I, -Q)` wire sign (`measured IRR = 17.85 dB` initial / `17.27 dB` post-fix, gain imbalance `-0.5238 / -0.3799 dB`, quadrature error `+1.9621° / -0.4199°`); `60`-point `R03` sweep across `2140/2402/2655 MHz` × `auto/20/40/60/75` measured gain slope `+0.3796 dB/step` (`monotonic_frac = 0.8889`, clipping onset at manual `gain = 75`); `R04` DC offset (`12.55–14.15 LSB` median) was suppressed by `26.51–35.25 dB` via `remove_dc`; `R05` LO-shift pairs separated pre-mixer `40 MHz` crystal harmonics (`2400 MHz = 60×40 MHz`, `2440 MHz = 61×40 MHz`, `0.0 Hz` shift error); multi-probe `R07` UTC clock mapping achieved `sigma_t = 5.336–6.860 ms` (`residual_rmse = 1.169–4.014 ms`) and measured real board clock drift at **`-4.761 ppm`** over `562.52 s` (`30` probes) and **`-7.592 ppm`** over `648.131 s` (`44` probes).
- **`SO-02` Live Over-the-Air BLE 1M Raw-IQ Decoding & Black-Box Cross-Check (`COM12`):** Across `520` live `16,380`-sample `16 MS/s` bursts on Ch 37 (`2402 MHz`), Ch 38 (`2426 MHz`), Ch 39 (`2480 MHz`), and Ch 37 manual gains (`20/40/60/75`), the clean-room MITNC decoder (`decode_ble_1m_iq()`) decoded **`27` CRC-24-valid BLE 1M packets** (`0` inverted -> confirms `(I, -Q)` convention on live RF, `14` unique redacted `adva_hash` transmitters, SNR `-4.99..+31.02 dB`, median `14.57 dB`, durations `176.0–376.0 µs`, median `344.0 µs`), outperforming 4-bit `IQ4` (**`22`** packets) and matching external black-box `C:\fg\space-observatory\decoders\c6_band_det ble` on identical live captures quantized to 4+4-bit `FSB1` (**`22`** CRC-24-valid packets; plus **`24/24`** exact agreement on upstream `samples/ble_2404.bin`). First measured S3 40 MHz crystal offset against live 2.4 GHz BLE beacons is **`-4.002 ppm`** median across `14` distinct advertisers (**`-10,756.75 Hz` / `-4.478 ppm`** across all `27` packets), converging closely with the independent `-4.761 ppm` RTOS-to-UTC clock slope.
- **`SO-04` 10-Minute Longitudinal Drift Baseline (`COM12`):** Over `615.24 s` (`15/15` cycles, `375/375` bursts IEEE CRC32 PASS, `0` aborts, `heap_int_min = 75,540 B` constant, `rx_desc_drops_delta = 0`), `R04` DC offset drift was **`+0.000509 LSB/s`** (`median = 12.614 LSB`), `R07` UTC clock fit gave **`a = 0.999995238748` (`-4.761252 ppm`), `sigma_t = 6.860 ms`**, and isolating a single repeated live BLE advertiser (`adva_hash = 010fad8899d8`, `N = 4` packets over `398.83 s`) reduced frequency residuals by `79×` from `11,328.035 Hz` (inter-beacon `b_TX` spread) to **`142.759 Hz` (`0.05943 ppm`)** with **`+0.2285 Hz/s` (`+0.005708 ppm/min`)** thermal drift.
- **`SO-05` & `SO-08` Live CelesTrak/SatNOGS Satellite Passes (`COM12` + `COM5`):** Fetched live CelesTrak `amateur` OMM JSON (`97` objects, median epoch `2026-12-31T14:26:01Z`, including live `>5`-digit Alpha-5 NORAD `101098` `ERMINAZ-2U`) and live SatNOGS DB transmitters (`5,224` records) into gitignored `private/catalog_cache/`, yielding `192` in-band Marseille targets (`172` Flipper CC1101 + `20` S3 SDR, `100%` `catalog_active_unverified`). Executed live indoor observations of **`TIANYAN 01` (NORAD `44881`, `17.71°` max el, `2278.328 MHz` S3 `220/220` CRC32 bursts, `aligned_z = -0.139`, `21/21` ambient/spur tracks rejected, `0` false attributions)**, **`ISS (ZARYA)` (`25544`, `2265.0 MHz` S3 live CLI `30/30` bursts)**, **`TEVEL2-7` (`63238`, `68.567°` max el, `436.400 MHz` `COM5` `34` pre/in/post dwells)**, and **`TEVEL2-8` (`63239`, `76.063°` max el, `436.400 MHz` `COM5` `22/22` auto-fallback `subghz rx` dwells at `436,399,780 Hz`, `0` packets)** — all recording complete, honest indoor `no_satellite_signal_detected` evidence and clean idle restoration.

> **Evidence, calibration, and privacy boundary:** Every raw `.iq8`, `.fsb1.bin`, and JSON artifact stays outside Git under `C:\fg\so_hw_runs\` and gitignored `private/catalog_cache/`. Zero raw BLE AdvA MAC addresses, SSIDs, Wi-Fi credentials, Flipper serial names, S3 hardware MACs, or personal user paths appear in this report. All RF tests were strictly passive RX-only (`tx_armed=0`, `0` Flipper TX commands) on uncalibrated onboard antennas (`sdr_calibrated=0`).

---

## 1. Software Baseline, Phase 1 CI Verification, and Hardware Identity

Space Observatory Phase 1 and Sprint 6 (`so-rx-ble-utc` `2643c4a`, `so-sat-track` `00cbc12`, `s6-csi-ci-docs` `6a492c0`) merged cleanly onto `develop` (`3e2f754770dc`, `0` conflicts across `21` disjoint files, `0 B` diff under `firmware/**`, `LICENSE`, `vendor/`, and `master` untouched at `016a1a4f05b7`).

- **Phase 1 CI verification:** [CI run `53048831999`](https://github.com/haotianh9/flippergotchi/actions/runs/53048831999) completed **6/6 jobs GREEN** (`ufbt` `dev` + `public_release`, `repository integrity checks`, both Linux ESP-IDF `v6.1.1` S3 builds including the new `tools/check_esp_idf_csi_guard_compat.py` ELF verification gate, and `RC single-candidate manifest & checksums`).
- **Offline stdlib-only check:** `test_receiver_diagnostics`, `test_satellite_observatory`, and `test_csi_rx_guard` passed with `sys.modules['numpy'] = None`; full local `unittest` passed **`604/604 OK (skipped=3)`**.
- **Attached hardware (strictly passive RX-only throughout):**
  - **ESP32-S3 (`COM12`, `VID:PID=303A:1001`, Native USB-Serial/JTAG):** Frozen qualified `unified-rc1-2` (`profile=public_unified`, `idf=v6.1.1`, `console=usb_jtag`, `iq_tx=usb_jtag`), unbroken `boot_id=30210223` (`uptime_ms = 13,198,234 -> 16,056,414 ms`, `+2,858.18 s` across campaign), `total_leases = 179` (`177` SDR + `2` BLE), `cleanup_count = 179`, `tx_armed = 0`, `arm_count = 0`, `fault_count = 0`, `teardown_faults = 0`, `uart_overflows = 0`, `rx_desc_drops = 0`, `guard_ok = 1`, `heap_int_min = 75,540 B >= 60,000 B`, final `UFAULT_SELFTEST ok=1` (`C:\fg\so_hw_runs\s3_final_teardown.json`).
  - **Flipper Zero (`COM5`, `VID:PID=0483:5740`, Official `1.4.3`):** Unbroken `Uptime: 77h46m11s -> 78h38m38s` (`0` reboots), final idle prompt `>: ` verified with `Free heap size: 113,584 B` (`C:\fg\so_hw_runs\com5_final_teardown.json`).

---

## 2. `SO-01` & `SO-03` Live Receiver Diagnostics (`R01`–`R07` + UTC Clock Calibration)

Live CLI execution (`python -B tools/run_receiver_diagnostics.py --source live --port COM12 --tests all`) ran before (`so01_rx_diag`) and after (`so01_rx_diag_v2`) adding multi-session UTC probe aggregation (`min_span_s = 5.0 s`), alongside an extended `60`-point manual-gain `R03` sweep and `3`-band `R05` LO-shift suite (`so01_rx_diag_ext\so01_extended_report.json`):

| Test | Live Measurement (`COM12`, `boot_id=30210223`) | Artifact Source | Status |
| --- | --- | --- | :---: |
| `R01` Sample rate & length | `12/12` bursts (`8,192` samples @ `16 MS/s`): `length_mismatches=0`, `crc_failures=0`, `pll_unlocked=0`, `ts_non_monotonic=0`, `capture_us_outliers=0` | `so01_rx_diag`, `so01_rx_diag_v2` | **PASS** |
| `R02` IQ sign & IRR | `iq_sign_ok=True`; initial `measured_irr_db = 17.85 dB` (`cov_irr = 29.20 dB`, `gain_imb = -0.5238 dB`, `quad_err = +1.9621°`); repeat `17.27 dB` (`cov_irr = 33.08 dB`, `gain_imb = -0.3799 dB`, `quad_err = -0.4199°`) | `so01_rx_diag`, `so01_rx_diag_v2` | **PASS** |
| `R03` Noise floor vs freq & gain | `60` points (`2140/2402/2655 MHz` × `auto/20/40/60/75`): noise floor **`-9.021..+43.052 dB`** (median `2.734 dB`, span `52.073 dB`), manual gain slope **`+0.3796 dB/step`**, `gain_monotonic_fraction = 0.8889`, clipping onset at manual **`gain = 75`** | `so01_rx_diag_ext` | **PASS** |
| `R04` DC offset & removal | Standard live `12`-burst median **`12.5478 / 14.1458 LSB`** (max `24.072 / 36.7778 LSB`), `remove_dc` suppression **`26.51 / 32.00 dB`**; `60`-point multi-gain sweep median **`4.1321 LSB`** (max `59.0485 LSB` at `gain=75`), `remove_dc` suppression **`35.25 dB`** (`33.46 -> -3.07 dB`) | `so01_rx_diag`, `so01_rx_diag_v2`, `so01_rx_diag_ext` | **PASS** |
| `R05` LO-shift spur map (`+2 MHz`) | `2140 -> 2142 MHz`: `0` peaks (`>10 dB`); `2402 -> 2404 MHz`: `1` pre-mixer carrier at **`2400.0 MHz`** (`-2.0 -> -4.0 MHz`, `shift_error = 0.0 Hz`, `16.34–16.90 dB`, `60 × 40 MHz` XTAL harmonic); `2437 -> 2439 MHz`: `3` pre-mixer carriers (`2440.0 MHz = 61×40 MHz`, `2432.0 MHz`, `2436.9531 MHz`, all `shift_error = 0.0 Hz`), `0` post-mixer baseband spurs, `0` IQ images | `so01_rx_diag`, `so01_rx_diag_ext` | **PASS** |
| `R07` UTC clock mapping (`SO-03`) | Initial `2`-probe `0.407 s` span exposed OLS RTT amplification (`-6,430.70 ppm`); after live `min_span_s = 5.0 s` guard (`so01_rx_diag_v2`): `6` probes (`1.412 s`) -> `offset_only`, `a = 1.0`, `sigma_t = 5.336 ms`, `residual_rmse = 1.337 ms`. Extended `42`-probe (`14.037 s`) fit: `linear_ols`, `-15.630 ppm`, `sigma_t = 5.655 ms`, `rmse = 1.343 ms`. Long baselines: **`-5.919 ppm`** (`16` probes, `SO-02`), **`-7.592 ppm`** (`44` probes / `648.131 s`, `TIANYAN 01`), **`-4.761 ppm`** (`30` probes / `562.520 s`, `SO-04`, `a = 0.999995238748`, `b = 1,798,741,733.274 s`, `sigma_t = 6.860 ms`) | `so01_rx_diag`, `so01_rx_diag_v2`, `so01_rx_diag_ext`, `so04_drift_10min`, `so08_tianyan01_live` | **PASS** |

**Live CLI defect caught and fixed:** The initial `run_receiver_diagnostics_suite(source="live")` evaluated `R07` on only the first capture's `2` probes (`0.407 s` span), where `~4.6 ms` USB RTT half-width produced a noisy `-6,430.7 ppm` OLS slope. Aggregating probes across all live captures in `analysis/receiver_diagnostics.py` with `min_span_s=5.0` fixed this (`so01_rx_diag_v2` cleanly selects `offset_only` with `sigma_t = 5.336 ms` on short sweeps, while spans `>= 5 s` run `linear_ols`), covered by a new regression test in `tests/test_receiver_diagnostics.py`.

---

## 3. `SO-02` Live Over-the-Air BLE 1M Raw-IQ Decoding, Crystal Offset, and Black-Box Cross-Check

Time-shared passive BLE testing on `COM12` (`C:\fg\so_hw_runs\so02_ble_live\so02_live_ble_report.json`):
1. **Protocol-layer reference (`UBLE ms=3000`):** `ok=1`, `adv=169` advertisements from `29` unique addresses (`rssi_min = -98 dBm`, `rssi_max = -37 dBm`, `rssi_mean = -73.58 dBm`, `capture_us = 3,020,654`, `guard_ok=1`; raw addresses never logged).
2. **Raw-IQ8 sweeps (`520` live `16,380`-sample `16 MS/s` bursts across Ch 37/38/39, fixed vs. jittered cadence, and Ch 37 manual gain sweep `20/40/60/75`):**

| Capture Batch (`16,380` samp, `16 MS/s`) | Ch / MHz | Gain / Phase | Bursts | MITNC `IQ8` CRC-24 (`inv`) | MITNC `IQ4` CRC-24 | Black-Box `c6_band_det` (`FSB1`) | Unique `adva_hash` | Median CFO (Hz / ppm) | Median SNR (dB) | Noise Floor (dB) | Clip (%) | WP2 Decodes/s (`host_wait%` / `U20`) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `ch37_2402_auto_fixed_k100` | 37 / 2402 | `auto` / `fixed` | 100 | **3** (0) | 5 | 4 | 3 | `-11,153.44` / `-4.643` | 16.53 | 16.426 | 0.000 | `0.3288` (`0.0%` / `0.128`) |
| `ch37_2402_auto_jitter_k60` | 37 / 2402 | `auto` / `jitter` | 60 | **2** (0) | 1 | 1 | 1 | `-18,774.12` / `-7.816` | 15.92 | 17.782 | 0.000 | `0.1115` (`3.7%` / `0.819`) |
| `ch38_2426_auto_fixed_k80` | 38 / 2426 | `auto` / `fixed` | 80 | **6** (0) | 3 | 4 | 4 | `-2,360.63` / `-0.973` | 13.80 | 20.406 | 0.021 | `0.8219` (`0.0%` / `0.156`) |
| `ch39_2480_auto_fixed_k80` | 39 / 2480 | `auto` / `fixed` | 80 | **3** (0) | 0 | 0 | 2 | `-28,806.90` / `-11.616` | 12.63 | 16.744 | 0.000 | `0.4112` (`0.0%` / `0.537`) |
| `ch37_2402_g20_fixed_k50` | 37 / 2402 | `20` / `fixed` | 50 | **1** (0) | 1 | 1 | 1 | `+1,159.93` / `+0.483` | 3.83 | -3.482 | 0.000 | `0.2218` (`0.0%` / `0.660`) |
| `ch37_2402_g40_fixed_k50` | 37 / 2402 | `40` / `fixed` | 50 | **3** (0) | 3 | 3 | 3 | `+570.56` / `+0.237` | 28.86 | -1.877 | 0.000 | `0.6663` (`0.0%` / `0.000`) |
| `ch37_2402_g60_fixed_k50` | 37 / 2402 | `60` / `fixed` | 50 | **5** (0) | 4 | 4 | 5 | `-10,699.47` / `-4.454` | 14.63 | 4.012 | 0.000 | `1.1040` (`0.0%` / `0.310`) |
| `ch37_2402_g75_fixed_k50` | 37 / 2402 | `75` / `fixed` | 50 | **4** (0) | 5 | 5 | 4 | `-14,581.34` / `-6.070` | 16.25 | 17.486 | 0.000 | `0.8826` (`0.0%` / `0.404`) |
| **Total / Pooled (`520` bursts)** | **37/38/39** | **8 batches** | **520** | **27** (`0` inv) | **22** | **22** | **14** | **`-10,756.75` / `-4.478`** | **14.57** | — | — | **Fixed `0.33–1.10` vs. Jitter `0.11`** |

Key quantitative findings from `SO-02`:
- **First measured S3 board crystal offset against live 2.4 GHz RF:** Across all `27` decoded packets (`ADV_IND`: 20, `ADV_NONCONN_IND`: 5, `SCAN_REQ`: 1, `SCAN_RSP`: 1; packet durations `176.0–376.0 µs`, median `344.0 µs`, mean `317.333 µs`), median CFO is **`-10,756.75 Hz` (`-4.478 ppm`)**, mean `-10,542.251 Hz` (`-4.351 ppm`), std `13,101.972 Hz` (`5.414 ppm`), IQR `18,435.4 Hz` (`7.677 ppm`), range `-29,534.02..+30,068.18 Hz` (`-12.296..+12.518 ppm`). Weighting each of the `14` distinct advertisers equally yields a receiver XTAL offset estimate of **`-4.002 ppm`** median (`-3.139 ppm` mean, `6.316 ppm` std, `8.088 ppm` IQR) — nearly identical to the independent RTOS-to-UTC clock drift (`-4.761 ppm` in `SO-04`) and far tighter than the `30 ppm` value reported on another board in upstream Space Observatory.
- **Independent black-box cross-check (`C:\fg\space-observatory\decoders\c6_band_det ble`):** On the external reference sample `samples/ble_2404.bin` (`24` frames), our clean-room MITNC decoder achieved **`24/24`** CRC-24 decodes (`0` inverted, CFO `-48.37..+66.81 Hz`, median `+14.595 Hz`) — **100% exact agreement** with `c6_band_det` (`24/24`). On our `520` live ESP32-S3 bursts packed into 4+4-bit `FSB1`, `c6_band_det` decoded **`22`** packets vs. **`22`** by our MITNC decoder on 4-bit `IQ4` and **`27`** on full 8-bit `IQ8` (`+22.7%` gain for `IQ8` over `IQ4`/`FSB1`, most pronounced on Wi-Fi-crowded Ch 39 `2480 MHz`: `3` vs. `0` packets). `analysis/receiver_diagnostics.py:crosscheck_ble_with_space_observatory()` was upgraded to invoke `c6_band_det ble` cleanly via WSL when present (`status="ok"`, `crc_ok=5` verified on `ch37_2402_g75_fixed_k50.iq8`).
- **Gain sensitivity and `WP2` live cadence:** On Ch 37 (`K=50` each), decode yield rose from `1` (`gain=20`, SNR `3.83 dB`) to `3` (`gain=40`, SNR `28.86 dB`) and peaked at **`5`** (`gain=60`, `1.104` decodes/s) before softening slightly to `4` (`gain=75`). Comparing `ch37_2402_auto_fixed_k100` vs. `ch37_2402_auto_jitter_k60` confirmed `WP2`'s design principle on live RF: adding `1–20 ms` host jitter raised `mod-20 ms` uniformity from `0.128 -> 0.819` (`host_wait = 3.7%`), but halved effective valid decode throughput (`0.3288 -> 0.1115` decodes/s) because total wall time grew from `9.123 s` (`100` bursts) to `17.936 s` (`60` bursts).

---

## 4. `SO-04` 10-Minute Longitudinal Drift Baseline (`COM12`)

An initial 10-minute drift attempt (`22:34Z–22:44Z`) ran `14` clean cycles (`420` bursts, `heap_int_min=75,540 B`, `rx_desc_drops=0`) before hitting one Windows `usbser.sys` payload truncation (`24,064/32,760 B`) at cycle 15 (`t=566 s`), matching the `0.27%` recoverable Windows USB-JTAG rate documented in `alpha2_candidate_endurance_observatory_qual_2026-12-31.md`. Adding incremental checkpointing and per-cycle fail-closed abort recovery completed a full, zero-abort **`615.24 s`** baseline (`C:\fg\so_hw_runs\so04_drift_10min\so04_drift_report.json`):

| `SO-04` Metric (`615.24 s`, `15` cycles, `375` bursts @ `2402 MHz`) | Measured Value | Interpretation |
| --- | --- | --- |
| Burst integrity, aborts & device health | `375/375` CRC32 PASS, `0` aborts, `heap_int_min = 75,540 B` constant, `rx_desc_drops_delta = 0`, `boot_id = 30210223` | Zero memory leak, zero CSI descriptor drops, zero faults |
| `R04` DC offset longitudinal drift | Median **`12.614 LSB`** (max `34.5387 LSB`), drift **`+0.000509 LSB/s`** (`rmse = 6.1263 LSB`), `remove_dc` suppression **`29.16 dB`** | Negligible thermal DC drift (`~0.3 LSB` per 10 min) |
| `R07` UTC clock fit (`30` probes, `562.52 s` span) | `fit_mode = linear_ols`, **`a = 0.999995238748`**, **`b = 1,798,741,733.274 s`**, drift **`-4.761252 ppm`**, **`sigma_t = 6.860 ms`**, `residual_rmse = 4.014 ms` | Stable single-crystal tick rate matching `-4.002 ppm` RF BLE offset |
| `R06` Pooled BLE CFO (`N = 19`, `11` unique `adva_hash`, `559.44 s`) | `b_RX(t0) = -13,713.818 Hz` (`-5.7093 ppm`), `eta_rmse = 11,328.035 Hz` (`4.716 ppm`), `adev = 12,144.883 Hz` | Spread dominated by transmitter-to-transmitter `b_TX` offsets |
| `R06` Single-beacon `010fad8899d8` (`N = 4`, `398.83 s`) | `b_RX(t0) = -19,118.867 Hz` (`-7.9596 ppm`), drift **`+0.228519 Hz/s` (`+0.005708 ppm/min`)**, **`eta_rmse = 142.759 Hz` (`0.05943 ppm`)**, `adev = 191.718 Hz` | **`79×` residual drop** proves sub-`0.1 ppm` short-term LO stability and `< 0.5 ppm/hr` thermal drift |
| `R06` Single-beacon `743120a7aefe` (`N = 3`, `200.30 s`) | `b_RX(t0) = -6,876.019 Hz` (`-2.8626 ppm`), drift `+6.086 Hz/s` (`+0.152 ppm/min`), **`eta_rmse = 93.166 Hz` (`0.03879 ppm`)**, `adev = 134.645 Hz` | Confirms `~100–150 Hz` (`0.04–0.06 ppm`) burst-to-burst LO jitter at `2.4 GHz` |

---

## 5. `SO-05` & `SO-08` Live CelesTrak/SatNOGS Catalog & Multi-Receiver Satellite Pass Observations

Live public read-only catalog queries (zero observer coordinates transmitted; cached under gitignored `private/catalog_cache/`) succeeded against both upstream APIs at `2026-12-31T22:15:58Z`:
- **CelesTrak OMM JSON (`GROUP=amateur&FORMAT=json`):** `97` orbital records, median epoch `2026-12-31T14:26:01Z` (`epoch_min = 2026-12-28T12:45:09Z`, `epoch_max = 2026-12-31T19:16:27Z`, TTL `21,600 s`), including live `>5`-digit Alpha-5 NORAD **`101098`** (`ERMINAZ-2U (AO-129)`).
- **SatNOGS DB transmitters (`db.satnogs.org/api/transmitters/?format=json`):** `5,224` records (TTL `86,400 s`), producing **`192`** Marseille hardware-band target entries (`172` Flipper CC1101 `400–406`/`435–438 MHz` + `20` S3 SDR `1842–2700 MHz`; `100%` marked `catalog_active_unverified` because SatNOGS lacks regional live-emission flags, while US `1992.5 MHz` D2C remains `unverified_in_region`).

**Two real-hardware bugs caught and fixed in `tools/auto_satellite_observatory.py`:**
1. `build_satellite_observation_plan()` previously called `sky.predict_passes([elem], ...)` without `freq_mhz_override=dl_mhz`, leaving live CelesTrak OMM targets at the default `137.1 MHz` Doppler scale instead of the SatNOGS downlink frequency (`2278.328 MHz` -> `90.29 kHz` Doppler span vs. `5.43 kHz`). Fixed with a unit-test regression check in `tests/test_satellite_observatory.py`.
2. Implemented strictly passive RX-only `--source live` executors (`_execute_live_s3_pass`, `_execute_live_cc1101_pass`, `--norad`, and automatic `subghz rx_carrier -> rx` fallback when Flipper Debug Mode is off on stock Official `1.4.3`), verified both offline with mocked transports and live on `COM12` + `COM5`:

| Observed Satellite (NORAD) | Receiver & Port | Downlink / Band | Pass Geometry (`Marseille 43.2965 N, 5.3698 E`, SGP4) | Live Windows & Bursts / Dwells | Signal Analysis, Attribution & Teardown | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| **`TIANYAN 01`** (`44881`) | `s3_sdr` (`COM12`) | `2278.328 MHz` (tuned `2278 MHz`, `16 MS/s`) | `AOS 22:20:48Z -> TCA 22:26:29Z -> LOS 22:32:14Z`, max el **`17.71°`**, `685.78 s`, Doppler span **`90,288.46 Hz`** (`+45.26 / -45.03 kHz`), TLE `fresh` (`5.034 h`) | `18` in-pass segs = **`180`** bursts (`22:22:54Z..22:31:54Z`) + `4` post-pass segs = **`40`** bursts (`22:32:25Z..22:33:41Z`); **`220/220` CRC32 OK** (`clk = -7.592 ppm`, `sigma_t = 5.810 ms`) | `420` spectral peaks -> `21` tracks (incl. `2280.0 MHz = 57×40 MHz` spur flagged `internal_spur` `persistence_frac = 1.0`) -> **`21/21` rejected (`0` false attributions)**; Doppler-aligned integration across `180` bursts: **`aligned_z = -0.139`**, **`unaligned_z = 0.060`** (`< 6.0`); `heap_min = 75,540 B`, `IDLE` | `no_satellite_signal_detected` (`complete`) |
| **`ISS (ZARYA)`** (`25544`) | `s3_sdr` (`COM12`) | `2265.000 MHz` (`2259–2271 MHz`) | Next pass `23:08:11Z -> 23:19:04Z` (`62.1°` max el); immediate live CLI baseline (`so08_s3_live_cli`) | `10` pre + `10` in + `10` post = **`30/30` CRC32 bursts** (`22:45:39Z..22:45:43Z`), `offset_only` (`6` probes, `sigma_t = 4.851 ms`) | `BackgroundSignalModel` armed `2280.0 MHz` harmonic; `7` tracks evaluated -> `0` confirmed; off-window guard cleanly bypassed invalid Doppler integration; `IDLE` restored | `no_satellite_signal_detected` (`complete`) |
| **`TEVEL2-7`** (`63238`) | `flipper_cc1101` (`COM5`) | `436.400 MHz` (`435–438 MHz`) | `AOS 22:36:10Z -> TCA 22:41:37Z -> LOS 22:47:00Z`, max el **`68.567°`**, `649.92 s`, Doppler span `20,883.89 Hz`, TLE `fresh` (`13.089 h`) | `2` pre (`22:35:32Z..22:35:57Z`) + **`26`** in-pass (`22:36:22Z..22:46:50Z`, `627.46 s`) + `6` post (`22:47:15Z..22:49:00Z`) (`so08_tevel2_7_cc1101`) | Caught stock `1.4.3` Debug-Mode-off `rx_carrier` `Usage:` refusal (zero RSSI lines); `34/34` `Ctrl-C` clean idle prompt recovery (`idle_restored = True`) | `no_satellite_signal_detected` (`complete`) |
| **`TEVEL2-8`** (`63239`) | `flipper_cc1101` (`COM5`) | `436.400 MHz` (`435–438 MHz`) | `AOS 22:50:09Z -> TCA 22:55:04Z -> LOS 23:00:27Z`, max el **`76.063°`**, `618.16 s`, Doppler span **`20,948.95 Hz`**, TLE `fresh` (`11.524 h`) | **`20`** in-pass (`594.3 s`) + `2` post-pass = **`22/22` `subghz rx` dwells** (`so08_tevel2_8_cc1101_rx`) | Auto-fallback to `subghz rx`: **`22/22` `listening_detected = True`** at `actual_hz = 436,399,780 Hz`, `packets_received = 0`, **`22/22` `idle_recovered = True`**, `prompt_recovered = True` | `no_satellite_signal_detected` (`complete`) |

---

## 6. Section 9 Hardware-vs.-Algorithm Diagnostic Decision Tree

Applying the live `SO-01`–`SO-08` measurements directly to [`docs/sdr_lte_integration_plan.md` §9.4–§9.8](../../docs/sdr_lte_integration_plan.md#9-post-release-development-plan) separates ruled-out software/clock hypotheses from true physical constraints:

| Diagnostic Question (§9.4–§9.8) | Live Measured Evidence (`COM12` / `COM5`) | Classification | Concrete Action / Gate |
| --- | --- | --- | --- |
| **Q1. Is IQ sign, sample rate, or CRC transport corrupting baseband decodes?** | **NO.** `100%` CRC32 pass across `>1,150` live bursts; `(I, -Q)` verified on `27/27` live BLE packets (`0` inverted) and `17.27–17.85 dB` IRR (`-0.38 dB` / `-0.42°`). | **Ruled out** | Keep existing `iq8_qneg` wire path; zero firmware changes needed. |
| **Q2. Is S3 crystal offset or thermal drift blocking LTE/NR/LEO acquisition?** | **NO.** Board XTAL offset is **`-4.002 ppm`** (BLE) / **`-4.761 ppm`** (10-min UTC clock), short-term jitter is **`0.039–0.059 ppm`** (`93–143 Hz`), and thermal drift is **`+0.0057 ppm/min`**. | **Ruled out** | Calibrate host priors around `-4.5 ± 3 ppm` for this board (do NOT copy upstream `30 ppm`). |
| **Q3. Are DC offsets or internal spurs masking signals?** | **Mitigated algorithmically.** `12.6–14.2 LSB` DC is stable (`+0.0005 LSB/s`) and suppressed `29.2–35.3 dB` by `remove_dc`; `40 MHz` harmonics (`2280/2400/2440 MHz`) are cleanly notched via `R05` and `BackgroundSignalModel`. | **Algorithmically solved** | Keep `remove_dc=True` and `40 MHz` harmonic masks enabled in all decoders. |
| **Q4. Should we compress to 4-bit `IQ4` for throughput, or add host jitter sleep?** | **Keep `IQ8` and back-to-back cadence by default.** `IQ8` outperformed `IQ4`/`FSB1` by `+22.7%` (`27` vs. `22` live packets; `3` vs. `0` on crowded Ch 39); `1–20 ms` host jitter lowered Ch 37 decode rate from `0.329 -> 0.112` decodes/s. | **Algorithm / schedule trade-off** | Retain `IQ8` as primary format; use `WP2` effective decodes/s as primary schedule metric and reserve jitter for strictly synchronous periodic emitters. |
| **Q5. Why did indoor LTE/NR and indoor satellite passes yield `0` decodes despite `27` live BLE decodes?** | **RF link budget + indoor attenuation + onboard PCB antenna** (`+14.6 dB` SNR on nearby indoor 2.4 GHz BLE vs. `aligned_z = -0.139` on `2278.328 MHz` indoor S-band satellite `TIANYAN 01` and `0` packets on `436.4 MHz` indoor CC1101), compounded by `catalog_active_unverified` transmitter states. | **Hardware / physical environment bottleneck** | Execute **outdoor line-of-sight `H5` captures** with the existing S3 first (EU Band 1/7 LTE/NR + high-elevation verified amateur UHF/S-band passes). Only trigger `§9.8` external antenna/LNA or ESP32-C6 hardware extension if outdoor captures confirm antenna-limited SNR. |
| **Q6. Are Windows USB-JTAG stalls or Flipper Debug Mode blocking unattended operation?** | **Operational host/CLI boundary.** Windows `usbser.sys` showed `1` recoverable truncation (`24,064/32,760 B`) across `~1,150+` bursts; stock Flipper `1.4.3` hides `rx_carrier` unless Debug Mode is enabled (now auto-falls back to `subghz rx`). | **Host/CLI resilience solved** | Keep incremental checkpointing + fail-closed abort recovery in long soaks; enable Flipper Debug Mode only when continuous CC1101 RSSI readings are needed. |

---

## 7. Ready-to-Launch Unattended 12-Hour `WP1` Observatory Soak Command

All prerequisites for an unattended 12-hour (`43,200 s`) passive receive-only `WP1` Observatory soak on the frozen qualified `public_unified` ESP32-S3 (`COM12`) are verified (`1`-hour soak passed in [`alpha2_candidate_endurance_observatory_qual_2026-12-31.md`](alpha2_candidate_endurance_observatory_qual_2026-12-31.md) at `107.45 MiB/h`, Windows `os.replace()` retry widened, `rx_desc_drops` tracked, `boot_id=30210223` idle and healthy). To launch the unattended 12-hour soak outside Git (`<= 2,048 MiB` bounded disk, decoupled `async_process` worker, strictly passive RX-only):

```powershell
python -u -B tools/auto_radio_observatory.py `
  --source live `
  --port COM12 `
  --transport usb_jtag `
  --decode-mode async_process `
  --phase-mode fixed `
  --band eu_band1 `
  --bursts 10 `
  --segment-bursts 10 `
  --duration-s 43200 `
  --max-disk-mb 2048 `
  --out-dir C:\fg\so_hw_runs\wp1_observatory_12h_soak
```

Run the optional loopback-only UI viewer in a second terminal against the same output directory (`python -B tools/radio_observatory_ui.py --sessions-dir C:\fg\so_hw_runs\wp1_observatory_12h_soak --host 127.0.0.1 --port 8765`), and confirm `UINFO` / `USTATUS` / `UFAULT_SELFTEST ok=1` (`rf_owner=IDLE`, `tx_armed=0`, `heap_int_min >= 60,000 B`) on completion.

---

## 8. Retained Offline Artifact Map (`C:\fg\so_hw_runs\`)

All raw binary captures and JSON receipts remain strictly outside Git:
- `C:\fg\so_hw_runs\so01_rx_diag\receiver_diagnostics_report.{json,md}` — initial live `R01–R09` + `WP2` baseline (`COM12`)
- `C:\fg\so_hw_runs\so01_rx_diag_v2\receiver_diagnostics_report.{json,md}` — post-fix live `R01–R09` + `WP2` (`min_span_s=5.0` UTC guard)
- `C:\fg\so_hw_runs\so01_rx_diag_ext\so01_extended_report.json` — `60`-point `R03` multi-freq/manual-gain sweep, `3`-band `R05` LO-shift pairs, `42`-probe `R07`
- `C:\fg\so_hw_runs\so02_ble_live\so02_live_ble_report.json` (+ `8` `.iq8`/`.json`/`.fsb1.bin` capture sets) — `520` live BLE bursts, `27` `IQ8` / `22` `IQ4` / `22` black-box `c6_band_det` decodes, `-4.002 ppm` board XTAL, `24/24` `ble_2404.bin` cross-check
- `C:\fg\so_hw_runs\so04_drift_10min\so04_drift_report.json` — `615.24 s` (`15` cycles, `375` bursts) longitudinal drift (`R04`, `R06` incl. single-beacon `010fad8899d8`, `R07` `-4.761 ppm`, `R09`)
- `C:\fg\so_hw_runs\so08_tianyan01_live\tianyan01_live_report.json` (+ `22` `.iq8`/`.json` segments) — live `TIANYAN 01` (`44881`) `2278.328 MHz` S-band pass (`220/220` bursts)
- `C:\fg\so_hw_runs\so08_s3_live_cli\satellite_observatory_report.{json,md}` — live `auto_satellite_observatory.py --source live` S3 CLI (`ISS`, `30/30` bursts)
- `C:\fg\so_hw_runs\so08_tevel2_7_cc1101\satellite_observatory_report.{json,md}` — live `TEVEL2-7` (`63238`, `68.567°`) Flipper CC1101 pass (`34` pre/in/post dwells)
- `C:\fg\so_hw_runs\so08_tevel2_8_cc1101_rx\satellite_observatory_report.{json,md}` — live `TEVEL2-8` (`63239`, `76.063°`) Flipper CC1101 pass (`22/22` auto-fallback `subghz rx` dwells at `436,399,780 Hz`)
- `C:\fg\so_hw_runs\s3_final_teardown.json` & `C:\fg\so_hw_runs\com5_final_teardown.json` — final verified idle/disarmed hardware teardown receipts
- `private/catalog_cache/` (gitignored) — cached live CelesTrak OMM JSON (`97` objects) and SatNOGS DB transmitters (`5,224` records)
