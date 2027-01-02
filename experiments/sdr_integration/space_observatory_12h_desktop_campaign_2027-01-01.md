# Space Observatory 12-Hour Unattended Desktop Campaign (`D01`–`D07`, 2027-01-01)

An unattended 12-hour execution of [`tools/run_desktop_campaign.ps1`](../../tools/run_desktop_campaign.ps1) (`-Full12h`) completed **`9/9` steps PASS (`overall_ok=True`)** on frozen qualified `unified-rc1-2` (`public_unified`, ESP-IDF `v6.1.1`) ESP32-S3 firmware (`COM12`, Native USB `303A:1001`) and Flipper Zero (`COM5`, Official `1.4.3`) between `2027-01-01T10:37:39Z` and `2027-01-01T22:40:53Z`. Across the unbroken `boot_id=81e21ab8` session (continuing directly from the preceding 15-minute default rerun to **`uptime_ms=47,943,013` / `13.32 h`** on S3 and **`13h19m3s`** on Flipper Zero), the hardware finished **`720` multi-band cycles**, **`29,884/29,884` IEEE CRC32-valid `IQ8` bursts**, **`849` CRC-24-valid live BLE 1M packets**, **`4,494/4,494` balanced SDR leases**, `0` faults, `0` UART overflows, `rx_desc_drops=0`, `tx_armed=0`, `heap_int_min=119,596 B`, and final `UFAULT_SELFTEST ok=1`.

Key findings:
- **12-hour hardware & runtime endurance:** The S3 Native USB receiver ran `43,200.42 s` (`12.00 h`) inside `D02` (`43,203.46 s` step wall time) with zero unintended resets, zero internal heap drift (`heap_int_min_seen=119,596 B`), zero `libpp.a` descriptor drops (`rx_desc_drops_delta=0`), and `4,328` new balanced SDR leases (`166` → `4,494`).
- **Multi-hour BLE 1M drift decomposition (`849` packets / `245` redacted `adva_hash` emitters / `77` repeated):** Pooled emitter-median RX XTAL estimate is **`-2.740 ppm`** (95% bootstrap CI `[-3.016, -2.565] ppm`, IQR `3.805 ppm`, MAD `1.750 ppm`, `between_emitter_spread=5.668 ppm`). Three clean ~11–12 h beacons show sub-`0.24 ppm` residual RMSE and tiny drift (`-0.000158` to `-0.000577 ppm/min`), while four high-count beacons exhibit occasional demod outliers inflating naive OLS RMSE (`6.66–15.41 kHz`) even though their medians remain stable.
- **Host NTP slew discovery (`8,558` UTC probes):** A global 12-hour OLS fit reports `slope_a=1.000000071` (`+0.071 ppm`) and `residual_rmse=46.562 ms` (`sigma_t=46.864 ms`, `max_abs=86.666 ms`), not because of hardware instability, but because host NTP gradually slewed UTC forward by **`+183.03 ms`** during `13:09–14:18Z` (apparent `~+44 ppm` slope). Local pre-slew (`<13:00Z`) and post-slew (`15:00–22:00Z`) fits recover **`-5.153 ppm`** (`rmse=1.604 ms`) and **`-4.678 ppm`** (`rmse=1.820 ms`), respectively. Multi-hour campaigns must fit UTC clock models **per pass window (~10–15 min)** instead of globally.
- **Frequency-dependent DC offset and stable spurs:** Across `707–718` cycles per band, static DC offset spanned **`2.061 LSB` (`2426 MHz`) to `61.800 LSB` (`2140 MHz`)** with negligible thermal drift (`|slope| <= 1.35×10^-4 LSB/s`, `< 0.5 LSB/h`). Always keep `remove_dc=True` enabled.
- **Windows USB-JTAG error rate & recovery accounting:** `D02` logged **`41` USB errors** across `~4,320` 6-band capture slots (`~0.95%`: `23` `IqCaptureError` `tx_write_err` aborts and `18` `TimeoutError` truncations/line timeouts). Each per-error JSON row logged `idle_recovered=False` (inline handler did not assert a reset flag), yet every subsequent cycle continued on `boot_id=81e21ab8` and final `TEARDOWN` confirmed `owner=IDLE`, `rf_uncertain=0`, `fault_count=0`, `teardown_faults=0`, and `4,494/4,494` cleanups.

> **Evidence, calibration, and privacy boundary:** Raw `.iq8` captures and campaign JSON logs remain outside Git under `C:\fg\so_desktop_campaign_12h\` (and the preceding 15-minute rerun under `C:\fg\so_desktop_campaign\`). Zero raw BLE AdvA MACs, SSIDs, credentials, or personal user paths appear in this report. All RF tests were strictly passive RX-only (`tx_armed=0`, `0` Flipper TX commands) on uncalibrated onboard antennas (`sdr_calibrated=0`).

---

## 1. Execution Summary (`C:\fg\so_desktop_campaign_12h\`)

Executed `2027-01-01T10:37:39Z` → `2027-01-01T22:40:53Z` via `pwsh tools/run_desktop_campaign.ps1 -Full12h -Port COM12 -FlipperPort COM5 -OutDir C:\fg\so_desktop_campaign_12h` (`overall_ok=True`, `full_12h=True`, `d02_duration_s=43200`):

| Step | Status | Elapsed | Key Evidence / Result |
| --- | :---: | ---: | --- |
| `PREFLIGHT` | **PASS** | `0.93 s` | `COM12` (`boot_id=81e21ab8`, `uptime_ms=4,550,748`, `166/166` leases, `tx_armed=0`, `guard_ok=1`, `rx_desc_drops=0`); `COM5` (`Uptime: 1h15m50s`) |
| `D03` | **PASS** | `9.37 s` | `2` real indoor Band 1 `.iq8` files × `2` ppm values (`-4.5`, `0.0`) via WSL `c6_band_det_lte`/`tower_sib1`/`nr_sync` (`0` cells; matches indoor WP3 result) |
| `D04_F1E` | **PASS** | `26.47 s` | `192` in-band targets (`172` CC1101 + `20` S3 SDR): `70` `tier1_verified_or_cited_recent`, `0` `tier2`, `107` `tier3_active_unconfirmed_or_stale`, `15` excluded |
| `D05` | **PASS** | `33.91 s` | `100` real S-band `2278 MHz` bursts (`bg_rms=6.993 LSB`, `bin=15,625 Hz`, `doppler_span=99,775.9 Hz`): `0/3` (`0.0%`) false attributions, multi-sat `confirmed=True` (`delta_bic_vs_null=38,376.8`, `delta_bic_vs_runner_up=2,382,569.2`) |
| `D02` | **PASS** | `43,203.46 s` | `elapsed_s=43,200.42`, `stop_reason=duration_budget_reached`, `720` cycles, `29,884/29,884` CRC32 OK, `eta_capture=0.013171`, `41` USB errors, `849` BLE packets, `8,558` UTC probes |
| `D06_REPLAY` | **PASS** | `78.04 s` | `OSCAR 7 (AO-7)` (`7530`): honestly classified `invalid_observation_off_window` (`observation_valid=False`, `in_pass=0`, `off_window=10` on `2026-12-31T22:22:54Z`) |
| `D06_LIVE` | **PASS** | `24.71 s` | `OTP-2` (`63235`): honestly classified `invalid_observation_off_window` (`observation_valid=False`, `in_pass=0`, `off_window=30` on `2027-01-01T22:40:31Z–22:40:35Z`) |
| `F1A_REPORT` | **PASS** | `15.08 s` | `indoor / desk_default`: `50/50` CRC32 OK, `1` live BLE packet (`ae16f409b272`, `-8,127.42 Hz` / `-3.350 ppm`) |
| `TEARDOWN` | **PASS** | `1.27 s` | `COM12` (`boot_id=81e21ab8`, `uptime_ms=47,943,013`, `4,494/4,494` leases, `0` faults/overflows, `rx_desc_drops=0`, `heap_int_min=119,596 B`, `UFAULT_SELFTEST ok=1`); `COM5` (`Uptime: 13h19m3s`) |

---

## 2. `D02` 12-Hour Multi-Band Stability & BLE Drift Decomposition

### 2.1 Noise Floor, Static DC Offset & `40 MHz` Harmonic Spurs (`720` Cycles)

| Freq (MHz) | Cycles | Noise Floor Median (dB) | Noise Std (dB) | DC Offset Median (LSB) | DC Drift (LSB/s) | Nearest `40 MHz` Harmonic SNR (dB) |
| ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `2140` | 718 | `16.892` | `2.725` | `61.800` | `-0.000087` | — |
| `2278` | 717 | `16.343` | `2.520` | `48.683` | `-0.000086` | `2280 MHz`: `16.158 ± 1.436` |
| `2402` | 712 | `22.616` | `2.475` | `11.112` | `+0.000135` | `2400 MHz`: `24.393 ± 2.093` |
| `2426` | 707 | `22.183` | `2.739` | `2.061` | `+0.000028` | — |
| `2480` | 709 | `18.029` | `1.772` | `11.029` | `-0.000043` | `2480 MHz`: `1.351 ± 2.756` |
| `2655` | 716 | `12.308` | `2.125` | `29.182` | `-0.000025` | — |

The static DC offsets closely match the earlier 10-minute baseline (`1.55–62.45 LSB`, see [2027-01-01 report](space_observatory_desktop_campaign_2027-01-01.md)), confirming they are fixed frequency-dependent hardware offsets rather than thermal transients. Over 12 hours, `|DC drift|` stayed at or below `1.35×10^-4 LSB/s` (`0.49 LSB/h`).

### 2.2 Multi-Source & Same-Source BLE 1M CFO (`849` Packets, `245` `adva_hash`, `77` Repeated)

Pooled emitter-median RX XTAL offset estimate: **`-2.740 ppm`** (IQR `3.805 ppm`, MAD `1.750 ppm`, 95% bootstrap CI `[-3.016, -2.565] ppm`; `between_emitter_spread=5.668 ppm`, pooled `within_emitter_residual=8,506.033 Hz` / `3.491 ppm`). Note that the pooled residual is dominated by occasional demod outliers inside naive OLS fits on four high-count beacons.

Top `8` repeated emitters by packet count:

| Redacted `adva_hash` | Packets | Span (s) | CFO Median (Hz) | CFO Median (ppm) | Drift (Hz/s) | Drift (ppm/min) | OLS Residual RMSE (Hz / ppm) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `010fad8899d8` | 113 | `42,128.613` | `-19,473.56` | `-8.034` | `+0.0573` | `+0.001449` | `15,414.315` / `6.305` |
| `b97e53ae401e` | 85 | `42,963.721` | `-9,967.61` | `-4.084` | `+0.0112` | `+0.000295` | `6,661.347` / `2.692` |
| `c121f0652855` | 82 | `42,785.138` | `-29,489.47` | `-12.159` | `-0.0238` | `-0.000577` | `642.245` / `0.236` |
| `6ba0757487ee` | 75 | `42,248.895` | `-30,558.31` | `-12.473` | `-0.0136` | `-0.000115` | `10,215.055` / `4.238` |
| `f5603d93b341` | 61 | `42,005.331` | `-30,981.95` | `-12.800` | `-0.0115` | `-0.000158` | `362.319` / `0.138` |
| `ae16f409b272` | 53 | `41,400.957` | `-10,696.10` | `-4.409` | `+0.0902` | `+0.002110` | `8,301.795` / `3.428` |
| `165d93f7f3b3` | 32 | `39,663.818` | `-9,903.86` | `-4.064` | `-0.0217` | `-0.000566` | `326.209` / `0.127` |
| `edcc226fe1d1` | 6 | `898.046` | `-14,147.83` | `-5.762` | `+22.0707` | `+0.545243` | `23,532.750` / `9.746` |

Because the three outlier-free ~11–12 h beacons (`c121f0652855`, `f5603d93b341`, `165d93f7f3b3`) exhibit `326–642 Hz` RMSE and `-0.000158` to `-0.000577 ppm/min` drift, future drift estimators should use robust regression (median/Theil–Sen or Huber) to resist sporadic multi-kilohertz demod outliers. Because ambient BLE transmitters carry unknown independent crystal offsets, the `-2.740 ppm` pooled median mixes RX and TX offsets and must be compared against independent UTC clock-drift measurements (`-4.68` to `-5.15 ppm` below).

---

## 3. Host UTC Clock Model & NTP Slew Analysis (`8,558` Probes)

Global `linear_ols` across `43,149.538 s` (`device_t = 4,622.479 → 47,772.017 s`, `boot_id=81e21ab8` consistent, `median_rtt=10.624 ms`, `max_rtt=17.059 ms`) produced:
- `slope_a = 1.000000071` (`+0.070747 ppm`, `slope_uncertainty = 2.158e-6`)
- `residual_rmse = 46.562 ms`, `residual_max_abs = 86.666 ms`, `sigma_t = 46.864 ms` (`max_sigma_t = 47.337 ms`)

Inspecting all `8,558` probe pairs reveals a **gradual host NTP slew**, not a discrete clock step (maximum single-probe `t_UTC - t_dev` jump was `6.704 ms`, consistent with RTT jitter):

| Segment (UTC) | Probes | Local OLS Slope (ppm) | Local RMSE (ms) | Max Abs Residual (ms) | Notes |
| --- | ---: | ---: | ---: | ---: | --- |
| `<13:00Z` (pre-slew) | 1,684 | `-5.153` | `1.604` | `5.521` | Matches 10-min (`-5.075 ppm`) & 15-min (`-5.920 ppm`) runs |
| `13:09–13:18Z` (slew ramp-in) | 118 | `+32.48` | `2.19` | — | `med(y-x) = -42.85 ms` |
| `13:19–14:09Z` (main NTP slew) | 594 | `+43.87` to `+44.90` | `1.20–1.49` | — | `med(y-x)` slewed `-45.67 ms` (`12:59–13:08Z`) → `+109.56 ms` (`14:09–14:18Z`) |
| `14:09–14:18Z` (slew ramp-out) | 120 | `+7.64` | `2.19` | — | Host adjustment extrapolated at `14:00Z`: **`+183.03 ms`** |
| `15:00–22:00Z` (post-slew plateau) | 4,986 | `-4.678` | `1.820` | `7.687` | Clean steady-state drift restored |
| `22:19–22:38Z` (late slew onset) | 226 | `+5.27` to `+5.49` | `1.41–1.43` | — | Second small host correction began near end of run |

**Operational requirement:** Always fit `utc_clock_model` over each local pass window (~10–15 min) rather than globally across multi-hour campaigns so host NTP slews cannot corrupt Doppler epoch alignment or apparent oscillator ppm.

---

## 4. USB-JTAG Error Breakdown (`41` Events in `720` Cycles)

| Error Category | Exception Type | Count | Share of `41` | Notes |
| --- | --- | ---: | ---: | --- |
| `USDR_CAP aborted mid-payload (reason=tx_write_err)` | `IqCaptureError` | 21 | `51.2%` | Firmware aborted streaming write cleanly on stalled host read |
| `IQ8 binary payload truncated` (`1,516–31,744 / 32,760 B`) | `TimeoutError` | 17 | `41.5%` | Host read timeout mid-frame (includes `2× 24,064 B`) |
| `USDR_CAP terminated early (reason=tx_write_err)` | `IqCaptureError` | 1 | `2.4%` | Early stop on `tx_write_err` |
| `USDR_CAP aborted before footer (reason=tx_write_err)` | `IqCaptureError` | 1 | `2.4%` | Aborted after payload before footer |
| `timed out waiting for line from S3` | `TimeoutError` | 1 | `2.4%` | Line timeout waiting for response |
| **Total** | **`23 IqCaptureError` / `18 TimeoutError`** | **41** | **100%** | **`~0.95%`** across `4,328` campaign SDR leases |

By tuned frequency: `2140 MHz: 2`, `2278 MHz: 3`, `2402 MHz: 8`, `2426 MHz: 13`, `2480 MHz: 11`, `2655 MHz: 4` (concentrated in the busier `2.4 GHz` ISM bands where BLE decoding adds host CPU work per cycle). All `41` error rows logged `idle_recovered=False` (the inline error handler did not assert a recovery-reset flag); nonetheless, every subsequent cycle executed without reboot on `boot_id=81e21ab8`, and `TEARDOWN` verified `4,494/4,494` SDR leases released, `fault_count=0`, `teardown_faults=0`, `rf_uncertain=0`, `guard_ok=1`, `tx_armed=0`, and `UFAULT_SELFTEST ok=1`.

---

## 5. Comparison Appendix: 10-Min, 15-Min Default Rerun & 12-Hour Campaign

All three runs on `2027-01-01` executed on the exact same frozen `unified-rc1-2` firmware (`boot_id=81e21ab8` uninterrupted between the 15-min and 12-h runs):

| Metric | 10-min Initial ([report](space_observatory_desktop_campaign_2027-01-01.md)) | 15-min Default Rerun (`C:\fg\so_desktop_campaign\`) | 12-hour Unattended (`C:\fg\so_desktop_campaign_12h\`) |
| --- | ---: | ---: | ---: |
| Campaign window (UTC) | `09:55:23 → 10:07:22` | `10:20:24 → 10:37:38` | `10:37:39 → 22:40:53` |
| Steps PASS | `9/9` | `9/9` | `9/9` |
| `D02` elapsed (s) | `600.01` | `900.01` | `43,200.42` |
| `D02` cycles | `10` | `15` | `720` |
| `IQ8` CRC32 OK / total | `420 / 420` | `620 / 620` | `29,884 / 29,884` |
| `eta_capture` | — | `0.013209` | `0.013171` |
| `D02` USB errors | `0` | `1` (`16,896/32,760 B` trunc) | `41` (`23` `tx_write_err`, `18` timeout/trunc) |
| BLE packets / emitters / repeated | `16` / `8` / `4` | `11` / `7` / `3` | `849` / `245` / `77` |
| BLE median ppm `[95% CI]` | `-6.011 [-12.076, -2.602]` | `-4.085 [-8.261, +0.910]` | `-2.740 [-3.016, -2.565]` |
| Within-emitter residual (Hz) | `431.78` | `180.26` | `8,506.03` (outlier-affected OLS) |
| UTC probe count / drift (ppm) | `120` / `-5.075` | `178` / `-5.920` | `8,558` / `+0.071` global (`-5.153` pre / `-4.678` post slew) |
| UTC `residual_rmse` / `sigma_t` (ms) | `1.460` / `5.486` | `1.402` / `5.509` | `46.562` / `46.864` global (`1.604–1.820` local) |
| `heap_int_min_seen` (B) | `119,596` | `119,596` | `119,596` |
| `rx_desc_drops_delta` | `0` | `0` | `0` |
| Final `TEARDOWN` leases | `68/68` | `166/166` | `4,494/4,494` |

Note on `D06_LIVE`: the 10-minute initial run landed inside a `72.9°` `TIANYAN 01` (`44881`) pass (`30/30` valid in-pass bursts, `no_satellite_signal_detected`), whereas both the 15-minute rerun (`GRBBETA`) and the 12-hour campaign (`OTP-2`, `63235`) started ahead of their next pass window and were honestly labeled `invalid_observation_off_window`.

## 6. Offline Artifact Map (`C:\fg\so_desktop_campaign_12h\`)

- `desktop_campaign_run_manifest.json` — `9/9` step verdicts and elapsed timings (`overall_ok=True`)
- `preflight_receipt.json` & `final_teardown_receipt.json` — `COM12` (`UINFO`/`USTATUS`/`UFAULT_SELFTEST ok=1`) and `COM5` (`13h19m3s`) receipts
- `d02_long_term_rx\long_term_rx_report.json` & `long_term_rx_checkpoint.json` — `720`-cycle metrics, `8,558` UTC probes, `245` redacted BLE emitters, `41` USB error entries
- `d03_cellular_crosscheck\xcheck_*.json` — WSL `c6_band_det_lte`/`tower_sib1`/`nr_sync` cross-check outputs
- `d04_target_catalog\d04_target_screening.json` & `stage2_field_pack\pass_plan.json`
- `d05_weak_signal_real_bg\d05_injection_report.json`
- `d06_replay_check\`, `d06_live_pass\`, `f1a_indoor_baseline\`, `summary\campaign_comparison_report.json`
