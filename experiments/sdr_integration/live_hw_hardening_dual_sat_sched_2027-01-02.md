# Connected-Hardware Hardening, Dual-Receiver `SALSAT` Pass & 5-Modality Scheduler Replay Parity (2027-01-02)

Five host/analysis hardening packages (`WP-HW1`–`WP-HW5`) were implemented, unit-tested, and verified end-to-end on the live connected ESP32-S3 (`COM12`, Native USB `303A:1001`, frozen `unified-rc1-2` `public_unified`, IDF `v6.1.1`) and Flipper Zero (`COM5`, Official `1.4.3`, `0483:5740`) with zero edits under `firmware/**`, `LICENSE`, `vendor/`, or `master`. Across the unbroken `boot_id=81e21ab8` session reaching **`22.35 h` (`80,458,682 ms`)** on S3 and **`22h20m59s`** on Flipper Zero, final teardown verified **`5,307/5,307` balanced leases** (`wifi=402`, `sdr=4,785`, `ble=120`), `fault_count=0`, `teardown_faults=0`, `rx_desc_drops=0`, `guard_ok=1`, `tx_armed=0`, and `UFAULT_SELFTEST ok=1`.

Headline verified outcomes:
- **`WP-HW1` — Live recovery & bounded retry:** Implemented missing `revert_baud_and_recover_idle()` in [`tools/s3_iq_capture.py`](../../tools/s3_iq_capture.py) plus bounded 1-retry recovery accounting in [`analysis/receiver_diagnostics.py`](../../analysis/receiver_diagnostics.py) and [`tools/auto_satellite_observatory.py`](../../tools/auto_satellite_observatory.py). Passed live idle probe (`idle_recovered=True`) and **caught and recovered a real mid-pass `SALSAT` `tx_write_err` abort** (`seg_idx=8`, `idle_recovered=True`, `recovered_via_retry=True`).
- **`WP-HW2` — Slew-aware windowed UTC clock model:** Added `fit_windowed_device_utc_clock()` and local-window selection in `map_device_time_to_utc()`. Re-validated on the real **`8,558` probes** from the [2027-01-01 12-hour campaign](space_observatory_12h_desktop_campaign_2027-01-01.md): detected **`8` NTP slew windows** (`+182.12 ms` detrended excursion), reducing median timing RMSE **`32×`** from **`46.562 ms` → `1.456 ms`** (`sigma_t` `46.864 ms` → `5.500 ms`, steady drift `-4.575 ppm`).
- **`WP-HW3` — Outlier-resistant BLE drift estimator:** Added pure-Python `_theil_sen_fit()` and MAD inlier screening to `estimate_multi_source_ble_cfo_model()`. On synthetic 20-packet tracks with two `+32 kHz` demod outliers, OLS RMSE exploded (`9,600 Hz`) while robust Theil–Sen recovered exact drift (`-0.020 Hz/s`, `0.0 Hz` RMSE, `outlier_count=2`).
- **`WP-HW4` — Concurrent dual-receiver `SALSAT` (`46495`) live pass:** Added `ThreadPoolExecutor(max_workers=2)` dual-COM execution in [`tools/auto_satellite_observatory.py`](../../tools/auto_satellite_observatory.py) and executed both receivers simultaneously over the `30.5°` pass (`07:22:34Z → 07:34:14Z`): `COM5` (`435.950 MHz`) `24` in-pass dwells (`94.4%` cov, `604.1 s`, honest `packet_rx_only_no_packets_rssi_unavailable`), `COM12` (`2266.000 MHz`) `230` in-pass bursts (`96.0%` cov, `614.2 s`). **Offline negative-control analysis refuted the `SALSAT` weak candidate as a static DC-leakage sidelobe false positive** (`FWD z=28.551` vs `NEG z=28.673` vs `ZERO z=362.564`).
- **`WP-HW5` — Live 5-modality paired scheduler & `100%` replay parity:** Added `LedgerReplayExecutor` and `verify_live_ledger_replay_parity()` to [`analysis/multiprotocol_scheduler.py`](../../analysis/multiprotocol_scheduler.py) and [`tools/run_live_scheduler_experiment.py`](../../tools/run_live_scheduler_experiment.py). Live `10`-run paired bench execution (`5` policies × `2` trials × `45 s`, **`1,017` real steps** across `wifi`, `ble`, `sdr_iq`, `cellular`, `subghz`) achieved **`1,017/1,017` (`100.00%`) deterministic action replay parity (`max_j_err=0.0`)**, **`0` `invalid_data`**, **`0` new `uart_overflows`**, and **`5/5` `total_provenance="measured"`** calibration export.

> **Evidence, calibration, and privacy boundary:** All raw `.iq8` captures and live JSON outputs stay outside Git under `C:\fg\live_hw_sprint_2027-01-02\`. Zero raw BLE AdvA MACs, SSIDs, credentials, or personal paths appear here. All hardware steps were strictly passive RX-only (`tx_armed=0`, `0` Flipper TX commands) on uncalibrated onboard antennas (`sdr_calibrated=0`).

---

## 1. Software Hardening Summary (`WP-HW1`–`WP-HW5`)

| Package | Modified Modules | Key Addition | Verification |
| --- | --- | --- | --- |
| `WP-HW1` | `tools/s3_iq_capture.py`, `analysis/receiver_diagnostics.py`, `tools/auto_satellite_observatory.py` | `revert_baud_and_recover_idle()` + bounded 1-retry error tracking (`recovered_via_retry`); injectable `s3_recover_fn` for offline tests | Unit PASS + live `L1a` + real `L2` `tx_write_err` abort recovered |
| `WP-HW2` | `tools/s3_iq_capture.py`, `analysis/receiver_diagnostics.py`, `tools/auto_satellite_observatory.py` | `fit_windowed_device_utc_clock()` (`900 s` window / `450 s` step) + local window dispatch in `map_device_time_to_utc()` | Unit PASS + `8,558`-probe real 12h replay (`46.562 → 1.456 ms`) |
| `WP-HW3` | `analysis/receiver_diagnostics.py` | Pure-Python `_theil_sen_fit()` + MAD screening (`outlier_count`, `robust_drift_*`, `within_emitter_robust_residual_*`) | Unit PASS (`9,600 → 0.0 Hz` RMSE with `+32 kHz` outliers) |
| `WP-HW4` | `tools/auto_satellite_observatory.py` | Simultaneous `s3_sdr` + `flipper_cc1101` pass execution (`--sequential-receivers` opt-out) + ISO `start_utc` normalization | Unit PASS (`Barrier(2)`) + live `SALSAT` dual-RX pass (`L2`) |
| `WP-HW5` | `analysis/multiprotocol_scheduler.py`, `tools/run_live_scheduler_experiment.py` | `LedgerReplayExecutor`, `tasks_snapshot`, `realized_discovery`, `verify_live_ledger_replay_parity()` (`--verify-replay-parity` default ON) | Unit PASS (all 5 policies) + live `1,017/1,017` (`100.00%`) parity (`L3`) |

## 2. Real 12-Hour `8,558`-Probe Windowed UTC Validation (`WP-HW2`)

Re-evaluating the `8,558` probes captured on `2027-01-01` ([12-hour report](space_observatory_12h_desktop_campaign_2027-01-01.md)) with `fit_windowed_device_utc_clock(window_s=900, step_s=450)`:

| Metric | Global OLS (prior) | Windowed Local Fit (`95` windows) |
| --- | ---: | ---: |
| Apparent / steady drift (ppm) | `+0.070747` | **`-4.575465`** |
| Residual RMSE (ms) | `46.562` | **`1.456`** (median across windows; `32×` reduction) |
| Uncertainty `sigma_t` (ms) | `46.864` | **`5.500`** (median across windows; `8.5×` reduction) |
| NTP slew detection | not detected | **`slew_detected=True`** (`8` windows, `13,622–17,672 s`, `+34.86..+44.92 ppm`) |
| Detrended offset excursion (ms) | — | **`182.12`** |
| Midpoint probe mapping error (ms) | — | **`+0.953`** (`mapping_mode=windowed_local`, `unc=6.25 ms`) |

## 3. Live `L1` — Recovery Probe & 2-Minute `D02` Verification (`COM12`)

- **`L1a` live `revert_baud_and_recover_idle("COM12", transport="usb_jtag")`:** Returned `idle_recovered=True`, `rf_owner="IDLE"`, `tx_armed=False`, `guard_ok=True`, `rx_desc_drops=0`, `fault_count=0`, `cleanup_count=4499`, `boot_id="81e21ab8"`.
- **`L1b` live `120.0 s` `D02` (`interval=30 s`, `4` cycles):** Completed `168/168` IEEE CRC32-valid `IQ8` bursts (`eta_capture=0.013221`), `0` USB errors (`0` retries), `3` CRC-24-valid BLE 1M packets (`-3.137 ppm` median, `0` outliers), `windowed_fit` present (`1` window, `steady_drift=-9.769 ppm`, `local_rmse=1.474 ms`, `local_sigma_t=5.531 ms`), `heap_int_min_seen=119,596 B`, `rx_desc_drops_delta=0`, `cleanup_count=4523`.

## 4. Live `L2` — Concurrent Dual-Receiver `SALSAT` (`46495`) Pass & Negative-Control Refutation

Executed simultaneously on `COM12` (`2266.000 MHz` S3 SDR) and `COM5` (`435.950 MHz` Flipper CC1101) over `pre_pass 07:22:34Z → AOS 07:23:04Z → LOS 07:33:44Z → post_pass 07:34:14Z` (`30.5°` max el, `concurrent_receivers=True`):

| Receiver | Freq (MHz) | `pre / in / post / off` | In-Pass Cov / Span | Errors | Idle Restored | Verdict |
| --- | ---: | --- | --- | ---: | :---: | --- |
| `flipper_cc1101` (`COM5`) | `435.950` | `2 / 24 / 2 / 0` | `94.4%` / `604.1 s` | `0` | `True` | `packet_rx_only_no_packets_rssi_unavailable` (stock `1.4.3` lacks `rx_carrier`) |
| `s3_sdr` (`COM12`) | `2266.000` | `20 / 230 / 16 / 4` | `96.0%` / `614.2 s` | `1` (`recovered_via_retry=True`) | `True` | `weak_signal_doppler_integrated_candidate` → **REFUTED offline (DC-leakage sidelobe)** |

During `in_pass` segment `8` (`07:25:38Z`), `USDR_CAP aborted mid-payload (reason=tx_write_err)` occurred; **`revert_baud_and_recover_idle` confirmed `idle_recovered=True` and the bounded retry recovered the segment (`recovered_via_retry=True`)**.

### Offline Negative-Control Refutation of the `2266.0 MHz` Weak Candidate

Testing the saved `230` `in_pass` bursts against reversed (`NEG`) and stationary (`ZERO`) Doppler curves, plus comparing `pre_pass` (`n=20`), `in_pass` (`n=230`), and `post_pass` (`n=16`) PSD around `2266.0 MHz` (`15.625 kHz/bin`):

| Doppler Curve | Peak Rest Freq (Hz) | Offset vs `2266.0 MHz` | `aligned_z` | `unaligned_z` | Single-Burst Hits |
| --- | ---: | ---: | ---: | ---: | ---: |
| `FWD` (predicted `SALSAT`: `-51.9..+52.0 kHz`) | `2,266,046,875` | `+46,875 Hz` | `28.551` | `12.431` | `61/230` |
| **`NEG` (reversed negative control)** | `2,265,953,125` | **`-46,875 Hz`** | **`28.673`** | `12.431` | `62/230` |
| **`ZERO` (stationary DC control)** | `2,266,000,000` | **`0 Hz`** | **`362.564`** | `12.431` | `131/230` |

Mean PSD (`bins -1, 0, +1`, dB above band median) was virtually identical in `pre_pass` (`20.36, 14.16, 19.85`), `in_pass` (`18.60, 13.35, 18.17`), and `post_pass` (`18.29, 12.92, 17.69`), and stationary across all 5 `in_pass` time slices despite `+50.3 → -50.8 kHz` predicted Doppler. **`confirmed_attribution` remains `0`**. *Next hardening item (`WP-HW6`):* subtract `pre_pass`/`post_pass` baseline PSD around DC and require `FWD > ZERO` and `FWD > NEG` before emitting `weak_signal_doppler_integrated_candidate`.

## 5. Live `L3` — 5-Modality Paired Scheduler & `100%` Replay Parity (`COM12` + `COM5`)

Executed `10` randomized paired live policy runs (`5` policies × `2` trials × `45 s`, `seed=20270102`, `rx_only_verified=True`, `flipper_idle_ok=True`, `0` `invalid_data`, `0` `unsampled_tasks`):

| Policy | Mean Steps | Info Rate (`ΔI/s`) | Valid Cov % | Deadline Miss % (`M/C`) | Jain | `signal / no_signal / invalid` | Replay Parity |
| --- | ---: | ---: | ---: | ---: | ---: | --- | :---: |
| `FixedScan` | `99.5` | `1.1212` | `69.7%` | `0.00%` (`0/199`) | `0.9989` | `125 / 74 / 0` | `199/199` (`max_j_err=0.0`) |
| `RoundRobin` | `100.5` | `1.1413` | `71.6%` | `0.00%` (`0/201`) | `0.9986` | `128 / 73 / 0` | `201/201` (`max_j_err=0.0`) |
| `EDF` | `100.5` | `1.1318` | `71.8%` | `0.00%` (`0/201`) | `0.9957` | `126 / 75 / 0` | `201/201` (`max_j_err=0.0`) |
| `UCB` | `105.5` | `1.2288` | `76.0%` | `4.27%` (`9/211`) | `0.9091` | `142 / 69 / 0` | `211/211` (`max_j_err=0.0`) |
| `ucb_fair` | `102.5` | `1.1735` | `74.5%` | `0.00%` (`0/205`) | `0.9591` | `135 / 70 / 0` | `205/205` (`max_j_err=0.0`) |

- **Total deterministic offline replay parity:** **`1,017 / 1,017` (`100.00%`, `all_parity_ok=True`, `max_predicted_j_abs_err=0.0`)**.
- **Scope caveat:** `N=2` stationary desktop trials (`45 s`) confirm software execution, RX-only safety, replay parity, and timing calibration — **not** multi-location comparative field superiority under [`AUTONOMOUS_AGENT_OPTIMIZATION.md`](../../AUTONOMOUS_AGENT_OPTIMIZATION.md).

### Exported `5/5` Measured Hardware Calibration (`fg-hw-calibration-v2`)

| Modality | Samples | `total_provenance` | `split_provenance` | Median Total (ms) | Obs (ms) | Overhead (ms) |
| --- | ---: | --- | --- | ---: | ---: | ---: |
| `wifi` | 402 | `measured` | `estimated_from_total` | `520.39` | `499.17` | `21.22` |
| `ble` | 120 | `measured` | `estimated_from_total` | `551.16` | `500.00` | `51.16` |
| `sdr_iq` | 135 | `measured` | `estimated_from_total` | `24.16` | `0.26` | `23.90` |
| `cellular` | 99 | `measured` | `estimated_from_total` | `531.25` | `8.02` | `523.23` |
| `subghz` | 261 | `measured` | `estimated_from_total` | `495.53` | `250.59` | `244.95` |

## 6. Final Hardware Teardown (`COM12` + `COM5`)

- **`COM12` (`UINFO` / `USTATUS` / `UFAULT_SELFTEST`):** `boot_id=81e21ab8`, `uptime_ms=80,458,682` (`22.35 h`), `owner=IDLE`, `total_leases=5,307` (`wifi=402`, `sdr=4,785`, `ble=120`), `cleanup_count=5,307`, `overlap_rejects=0`, `fault_count=0`, `teardown_faults=0`, `rx_desc_drops=0`, `guard_ok=1`, `tx_armed=0`, `rf_uncertain=0`, `UFAULT_SELFTEST ok=1`. Note: `uart_overflows=6` was already `6` prior to `L3.open()` (`uptime_ms=79,991,422`) and remained `6` at final teardown (`0` new overflows during `L3`).
- **`COM5`:** `Uptime: 22h20m59s`, idle prompt verified.

## 7. Offline Artifact Map (`C:\fg\live_hw_sprint_2027-01-02\`)

- `d02_verify\long_term_rx_report.{json,md}` & `long_term_rx_checkpoint.json`
- `dual_sat_pass\pass_plan.json`, `satellite_observatory_report.{json,md}`, `raw_iq\` (`27` segment pairs)
- `live_scheduler\live_scheduler_report.{json,md}` & `live_scheduler_calibration.json`
