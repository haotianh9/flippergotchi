# Space Observatory Automated Desktop Campaign (`D01`–`D07`, 2027-01-01)

A single automated run of [`tools/run_desktop_campaign.ps1`](../../tools/run_desktop_campaign.ps1) executed all Part 1 desktop Space Observatory experiments (`D01`–`D07`) end-to-end on frozen qualified `unified-rc1-2` (`public_unified`) ESP32-S3 firmware (`COM12`, Native USB `303A:1001`, unbroken `boot_id=81e21ab8`) and Flipper Zero (`COM5`, Official `1.4.3`) in **`12 m 01 s`**, completing **`9/9` steps PASS (`overall_ok=True`)** with **`68/68` balanced S3 SDR leases**, `0` faults, `0` UART overflows, `rx_desc_drops=0`, `tx_armed=0`, `heap_int_min=119,596 B`, and final `UFAULT_SELFTEST ok=1`.

Headline live outcomes:
- **Turnkey automation (`D07`):** Added unified CLI [`tools/space_observatory_cli.py`](../../tools/space_observatory_cli.py) (`desk`, `field`, `satellite`, `portable`, `report`) and single-command Part 1 runner [`tools/run_desktop_campaign.ps1`](../../tools/run_desktop_campaign.ps1) (`-Full12h` for unattended 12-hour `D02`, `-SkipLive` for offline smoke verification). Zero edits to `firmware/**`, `LICENSE`, `vendor/`, or `master`.
- **Satellite validity & phase-classification fixes (`D01`):** Every burst and CC1101 dwell is now classified by its own UTC timestamp (`out_of_window_before`, `pre_pass`, `in_pass`, `post_pass`, `out_of_window_after`), separating `receiver_operational` from `observation_valid` (`invalid_observation_off_window`, `invalid_observation_no_telemetry`, `packet_rx_only_no_packets_rssi_unavailable`, `valid_rssi_telemetry`, `valid_iq8_in_pass`), wrapping live S3 captures in fail-closed recovery, and scheduling non-overlapping passes per receiver independently.
- **Live `D02` 10-minute multi-band characterization (`600.01 s`, `10` cycles, `420/420` CRC32 OK, `0` USB errors):** Recovered `16` CRC-24-valid BLE 1M packets across `8` redacted `adva_hash` emitters (`4` repeated emitters over `244–422 s`), yielding emitter-median RX XTAL offset **`-6.011 ppm`** (95% bootstrap CI `[-12.076, -2.602] ppm`; `between_emitter_spread=4.268 ppm`, `within_emitter_residual=431.78 Hz` / `0.166 ppm`), matching the independent `120`-probe UTC clock fit **`-5.075 ppm`** (`sigma_t=5.486 ms`, `residual_rmse=1.460 ms`). Measured stable `40 MHz` spurs (`2280 MHz = 16.52 ± 1.10 dB`, `2400 MHz = 24.88 ± 0.92 dB`) and frequency-dependent static DC offset (`1.55–62.45 LSB`, drift `|slope| <= 0.0124 LSB/s`).
- **Live `D03` Band 1 black-box cellular cross-check:** Verified `FSB1` conversion and WSL subprocess invocation against external `C:\fg\space-observatory\decoders\{c6_band_det,tower_sib1,nr_sync}` — positive control `lte_2140.bin` decoded `PCI=150, bw=10 MHz, PLMN=001-01, TAC=1, eNB=4242`, while `2` real indoor Band 1 `.iq8` files (`10` bursts each × `ppm=-4.5, 0.0`) returned `0` cells (`rc=1`), agreeing with FlipperGotchi's indoor `0` LTE/NR detections.
- **Live `D04` Marseille screening & `F1e` 24-hour pass manifest:** Joined cached CelesTrak `amateur` OMM (`97` objects) and SatNOGS DB (`5,224` records) into `192` in-band targets (`172` CC1101 + `20` S3 SDR): **`70` `tier1_verified_or_cited_recent`**, `0` `tier2`, `107` `tier3_active_unconfirmed_or_stale`, and `15` `excluded_inactive_or_unverified_region`; `625` passes predicted over 24 h.
- **Offline `D05` weak-signal injection on `100` real S3 S-band bursts (`2278 MHz`, `bg_rms=6.993 LSB`, `bin=15,625 Hz`, `doppler_span=99,776 Hz` = `6.39` bins):** Achieved `100%` detection in `N=5` bursts down to `-15.0 dB` time-domain SNR, `confirmed=True` multi-satellite discrimination (`delta_bic_vs_null=38,376.8`, `delta_bic_vs_runner_up=2,382,569.2`), and **`0/3` (`0.0%`) negative-control false attributions** (`bg-only z=0.137`, stationary tone `rejected_stationary_terrestrial`, drifting spur `rejected_linear_drift`).
- **Live `D06` (`D01`-hardened) indoor pass & replay check + Stage 2 `F1a` baseline:** Live execution caught an overhead **`72.9°` `TIANYAN 01` (`44881`, `2278.328 MHz`)** pass (`30/30` valid in-pass `IQ8` bursts, `observation_valid=True`, `no_satellite_signal_detected`, `idle_restored=True`), while `D06_REPLAY` correctly flagged timestamp-mismatched `OSCAR 7` replay as **`invalid_observation_off_window`** (`0` in-pass, `10` off-window). `F1a` indoor baseline captured `50/50` CRC32 OK bursts with `3` live BLE packets (`-3.909 ppm` RX XTAL median).

> **Evidence, calibration, and privacy boundary:** All raw `.iq8` captures and campaign JSON receipts live strictly outside Git under `C:\fg\so_desktop_campaign\`. Zero raw BLE AdvA MACs, SSIDs, credentials, or personal user paths appear in this report. All RF tests were strictly passive RX-only (`tx_armed=0`, `0` Flipper TX commands) on uncalibrated onboard antennas (`sdr_calibrated=0`).

---

## 1. Automated Campaign Execution Summary (`C:\fg\so_desktop_campaign\`)

Executed `2027-01-01T09:55:23Z` → `2027-01-01T10:07:22Z` via `pwsh tools/run_desktop_campaign.ps1 -Port COM12 -FlipperPort COM5 -OutDir C:\fg\so_desktop_campaign -D02DurationSec 600 -D02IntervalSec 60 -AllowNetwork` (exit `0`, `overall_ok=True`):

| Step | Status | Elapsed | Key Evidence / Result |
| --- | :---: | ---: | --- |
| `PREFLIGHT` | **PASS** | `0.77 s` | `COM12` (`boot_id=81e21ab8`, `owner=IDLE`, `tx_armed=0`, `guard_ok=1`, `rx_desc_drops=0`); `COM5` (`Uptime: 0h33m34s`) |
| `D03` | **PASS** | `8.53 s` | `2` real Band 1 `.iq8` files (`10` bursts each) × `ppm=-4.5, 0.0` via WSL `c6_band_det_lte`/`tower_sib1`/`nr_sync` (`0` cells, matches FlipperGotchi indoor result) |
| `D04_F1E` | **PASS** | `34.18 s` | `97` OMM × `5,224` SatNOGS tx -> `192` in-band (`70` tier1 / `107` tier3 / `15` excluded); `625` 24 h Marseille passes planned |
| `D05` | **PASS** | `23.75 s` | `100` real S-band `2278 MHz` bursts: `100%` hit at `N=5` down to `-15 dB`, `0/3` (`0.0%`) false attributions, multi-sat `confirmed=True` |
| `D02` | **PASS** | `601.36 s` | `10` cycles, `420/420` CRC32 OK, `0` USB errors, `16` BLE packets (`8` `adva_hash`, `4` repeated), `120`-probe UTC fit `-5.075 ppm` |
| `D06_REPLAY` | **PASS** | `27.53 s` | Timestamp-mismatched replay honestly classified `invalid_observation_off_window` (`in_pass=0`, `off_window=10`, `observation_valid=False`) |
| `D06_LIVE` | **PASS** | `12.32 s` | Overhead `TIANYAN 01` (`44881`, `72.9°` max el, `2278.328 MHz`): `30/30` valid in-pass `IQ8` bursts, `no_satellite_signal_detected` |
| `F1A_REPORT` | **PASS** | `9.61 s` | `indoor / desk_default`: `50/50` CRC32 OK, `3` live BLE packets (`-3.909 ppm` median); comparative report written |
| `TEARDOWN` | **PASS** | `0.69 s` | `COM12` (`68/68` SDR leases, `0` faults/overflows, `rx_desc_drops=0`, `heap_int_min=119,596 B`, `UFAULT_SELFTEST ok=1`); `COM5` (`0h45m32s`) |

---

## 2. `D02` Multi-Band Receiver & Multi-Source BLE Drift Baseline (`600.01 s`, `COM12`)

### 2.1 Frequency-Dependent Noise Floor, DC Offset & Spur Stability (`10` Cycles, `420/420` CRC32)

| Freq (MHz) | Cycles | Noise Floor Median (dB) | Noise Std (dB) | DC Offset Median (LSB) | DC Drift (LSB/s) | Nearest `40 MHz` Harmonic SNR (dB) |
| ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `2140` | 10 | `16.840` | `0.586` | `62.453` | `-0.000999` | — |
| `2278` | 10 | `16.286` | `0.704` | `49.456` | `-0.002062` | `2280 MHz`: `16.517 ± 1.100` |
| `2402` | 10 | `22.599` | `1.065` | `12.348` | `-0.007967` | `2400 MHz`: `24.880 ± 0.919` |
| `2426` | 10 | `19.491` | `3.811` | `1.546` | `-0.000264` | — |
| `2480` | 10 | `18.063` | `0.621` | `13.976` | `-0.012362` | `2480 MHz`: `-0.559 ± 1.241` |
| `2655` | 10 | `11.968` | `0.795` | `29.857` | `+0.000680` | — |

Static DC offset depends strongly on RF tune frequency (`1.55` LSB at `2426 MHz` up to `62.45` LSB at `2140 MHz`), while thermal drift stays tiny (`<= 0.0124 LSB/s`). Always keep `remove_dc=True` active across all cellular and satellite analyzers.

### 2.2 Multi-Source vs. Same-Source BLE 1M CFO Decomposition (`16` Packets, `8` `adva_hash`)

Pooled emitter-median RX XTAL estimate: **`-6.011 ppm`** (IQR `8.856 ppm`, MAD `4.179 ppm`, 95% bootstrap CI `[-12.076, -2.602] ppm`; `between_emitter_spread=4.268 ppm`, `within_emitter_residual=431.78 Hz` / `0.166 ppm`). Independent `120`-probe UTC clock fit (`545.855 s` span, `boot_id=81e21ab8`): **`-5.075 ppm`**, `sigma_t=5.486 ms`, `residual_rmse=1.460 ms`, `median_rtt=10.576 ms`.

| Redacted `adva_hash` | Packets | Span (s) | CFO Median (Hz) | CFO Median (ppm) | Drift (Hz/s) | Residual RMSE (Hz / ppm) |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `b97e53ae401e` | 4 | `421.959` | `-9,897.665` | `-4.099` | `+0.4043` | `174.576` / `0.0536` |
| `ae16f409b272` | 3 | `355.942` | `-9,900.590` | `-3.992` | `+1.0606` | `135.594` / `0.0087` |
| `67e2c68a5598` | 3 | `243.529` | `-2,554.270` | `-1.063` | `-17.7782` | `828.682` / `0.3252` |
| `6ba0757487ee` | 2 | `303.360` | `-29,818.385` | `-12.216` | `-2.6573` | `0.000` / `0.0000` |
| `010fad8899d8` | 1 | `0.000` | `-19,032.780` | `-7.924` | `n/a` | `n/a` |

---

## 3. `D03`, `D04`, `D05`, and `D06` Detailed Outcomes

- **`D03` external black-box cellular cross-check (`C:\fg\space-observatory\decoders\`):**
  - Positive control (`samples/lte_2140.bin`, `ppm=2.5`): `c6_band_det_lte` decoded `PCI=150, tier=MIB, ports=1, bw=10 MHz, snr=8.2 dB`; `tower_sib1` decoded `PLMN=001-01, TAC=1, cell_id=0x0109207, enb_id=4242`; `nr_sync` returned `0` NR cells (`rc=0`).
  - Live indoor Band 1 captures (`2` `seg_*.iq8` files, `10` bursts each × `ppm=-4.5, 0.0`): all three external decoders returned `0` cells (`rc=1`), matching FlipperGotchi's WP3 indoor `0` LTE/NR detections.
- **`D04` Marseille catalog screening (`private/catalog_cache/`):** `192` in-band targets (`172` Flipper CC1101 + `20` S3 SDR) classified into `70` `tier1_verified_or_cited_recent` (top examples: `CUBEBUG-2` `437.445 MHz FSK`, `UWE-3` `437.385 MHz FSK`, `LILACSAT-2` `437.225 MHz GFSK`, `GRBBETA` `436.785 MHz GFSK`), `0` `tier2`, `107` `tier3_active_unconfirmed_or_stale`, and `15` `excluded_inactive_or_unverified_region` (including US `1992.5 MHz` D2C flagged `unverified_in_region` in `EU_Marseille`).
- **`D05` weak-signal injection on `100` real S3 S-band `2278 MHz` bursts:** Robust background noise `6.993 LSB`, `fft_size=1024` (`15,625.0 Hz`/bin), LEO pass Doppler span `99,775.9 Hz` (`6.386` bins). Minimum bursts for `100%` hit was `N=5` across the entire `-15.0..+6.0 dB` time-domain SNR grid (due to `~30 dB` `1024`-pt FFT processing gain). Clock jitter `sigma_t = 0.005 / 0.05 / 0.5 s` held `aligned_z = 34.066 / 34.065 / 34.046` (all detected); continuous `91 ms` bursts yielded `aligned_z = 32.262` (`detected=True`). Multi-satellite discrimination passed (`confirmed=True`, `delta_bic_vs_null=38,376.8`, `delta_bic_vs_runner_up=2,382,569.2`). Negative controls produced **`0/3` (`0.0%`) false attributions**. *Caveat:* offline injection characterizes digital host DSP against real digital background, not analog RF noise figure or antenna gain.
- **`D06` (`D01`-hardened) satellite observation:** Live run caught `TIANYAN 01` (`44881`, `72.9°` max el, `2278.328 MHz`, `30/30` valid in-pass `IQ8` bursts, `observation_valid=True`, `observation_tier=valid_iq8_in_pass`, `no_satellite_signal_detected`, `idle_restored=True`). Replay run checked timestamp-mismatched `OSCAR 7` and honestly reported `invalid_observation_off_window` (`observation_valid=False`, `in_pass=0`, `off_window=10`).

---

## 4. Ready-to-Run Turnkey Commands (12h `D02` + Stage 2 Field `F1` & `F2`)

```powershell
# Part 1 — Re-run full automated desktop campaign anytime (15 min default):
pwsh tools/run_desktop_campaign.ps1 -Port COM12 -FlipperPort COM5 -OutDir C:\fg\so_desktop_campaign

# Part 1 — Unattended 12-hour overnight D02 + full D01-D07 suite:
pwsh tools/run_desktop_campaign.ps1 -Full12h -Port COM12 -FlipperPort COM5 -OutDir C:\fg\so_desktop_campaign_12h

# Stage 2 F1 — Guided outdoor/window/antenna-orientation captures (laptop + S3):
python -B tools/space_observatory_cli.py field --source live --port COM12 --env outdoor --antenna-orient vertical --duration-s 300 --interactive --out-dir C:\fg\field_f1

# Stage 2 F1e — Live outdoor satellite pass observation from 24h Marseille manifest:
python -B tools/space_observatory_cli.py satellite --source live --port COM12 --flipper-port COM5 --region EU_Marseille --hours 6 --min-el 20 --cache-dir private/catalog_cache --out-dir C:\fg\field_f1e

# Stage 2 F2 — Import & validate 3 x 30 min portable Walk Survey exports:
python -B tools/space_observatory_cli.py portable --walk-dirs D:\walk1 D:\walk2 D:\walk3 --out-dir C:\fg\field_f2

# Aggregate all desktop + field + satellite + portable results into one comparison report:
python -B tools/space_observatory_cli.py report --campaign-dir C:\fg\so_desktop_campaign --out-dir C:\fg\so_desktop_campaign\summary
```

## 5. Offline Artifact Map (`C:\fg\so_desktop_campaign\`)

- `desktop_campaign_run_manifest.json` — step-by-step PASS/elapsed summary (`overall_ok=True`)
- `preflight_receipt.json` & `final_teardown_receipt.json` — `COM12` (`UINFO`/`USTATUS`/`UFAULT_SELFTEST ok=1`) and `COM5` idle receipts
- `d02_long_term_rx\long_term_rx_report.{json,md}` & `long_term_rx_checkpoint.json`
- `d03_cellular_crosscheck\xcheck_*.json` — WSL `c6_band_det_lte`/`tower_sib1`/`nr_sync` black-box outputs
- `d04_target_catalog\d04_target_screening.{json,md}` & `stage2_field_pack\pass_plan.json`
- `d05_weak_signal_real_bg\d05_injection_report.{json,md}`
- `d06_replay_check\`, `d06_live_pass\`, `f1a_indoor_baseline\`, `summary\campaign_comparison_report.{json,md}`
