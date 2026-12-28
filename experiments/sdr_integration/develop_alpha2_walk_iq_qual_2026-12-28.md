# `develop` (`v1.0.0-alpha.2` Candidate) Live Hardware Qualification Report (2026-12-28)

Live hardware qualification of the `develop` branch passed across all four post-alpha tracks on the attached Flipper Zero + ESP32-S3 4-wire UART bridge (`115200` baud), closing paired synthetic UART stress (`8/8` `complete` up to `10,000 B/s` with `0` drops), live Walk Survey HUD and button MARK export (`0` drops), zero-malloc `16,380`-sample `USDR_CAP` IQ8 streaming (`32,760 B`, `100%` CRC32, `0 B` steady-state leak), strictly RX-only EU Band 1/7 sweep (`9/9` CRC32, honest `no_indoor_decode`), canonical `10/10` BLE GATT Server peer repeatability (`-9 dBm`, `30/30/30` W/R/N, `0` CRC errors), and Flipper `public_release` fail-closed admission (`5/5` excluded actions `0` logs). Live testing also uncovered and closed two integration issues (`StressSink` triggering `fgstress` over 4-wire UART and static DC-offset removal in Stage 4 wide-CFO LTE/NR decoders), verified via a clean CI rebuild (`2d1312a`, CI run `52373586097`, `6/6` GREEN).

---

## 1. Exact CI Binaries and Test Configuration

All firmware and Flipper application binaries tested on hardware came directly from GitHub Actions CI artifacts with `vendor/` uninitialized and `LICENSE` (`LicenseRef-MITNC-1.0`) unchanged.

| Component | Commit / CI Run | Size | SHA-256 | Hardware Deployment Check |
| --- | --- | ---: | --- | --- |
| S3 `public_unified` `Firmware.bin` | `7c08738` / [CI 52365150436](https://github.com/haotianh9/flippergotchi/actions/runs/52365150436) | `1,014,080 B` | `a8fde76bda0a0c347f78cef4e14d65668a842685f5eb4f9955721c9a52211a43` | Flashed via Flipper bridge (`230400` baud, `58 s`, `3/3` hashes verified, `watchdog-reset`, `boot_id=27137b2f`, `baud=115200 iq_tx=uart0`) |
| S3 `public_unified` `bootloader.bin` | `7c08738` / CI `52365150436` | `18,832 B` | `3febd41f1d9c5d6c289cbbfe1341b259f912830f26ffab40f158c416ab7f3e82` | Offset `0x0`, verified on flash |
| S3 `public_unified` `partitions.bin` | `7c08738` / CI `52365150436` | `3,072 B` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | Offset `0x8000`, verified on flash |
| Flipper `public_release` FAP (initial) | `7c08738` / CI `52365150436` | `156,264 B` | `9d11bde0f6775f2b05894fbb8da022d5ad05ff558d95ff602892854e02bd51f0` | Verified on Flipper SD (`size_ok=true`, MD5 `d5d31568...`); used for Stage 1 UI, Walk Survey, and admission tests |
| Flipper `public_release` FAP (with `StressSink` trigger fix) | `2d1312a` / [CI 52373586097](https://github.com/haotianh9/flippergotchi/actions/runs/52373586097) | `156,528 B` | `aa80a5d837b7c7b6258dc06ff239e01164e7354d54941b81be83b9bfc78178b0` | Verified on Flipper SD (`size_ok=true`, MD5 `ff798c66...`); used for the paired `2/5/8/10 kB/s` `USTRESS` -> `StressSink` matrix (S3 firmware unchanged) |

Baseline S3 health after flashing (`boot_id=27137b2f`, `idf=v6.1.1`, `profile=public_unified`):
- `UINFO`: `rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0 ble=1 gatt=1 wifi_ap=1 espnow=1 sdr_max_samples=16380 rates=80,40,16 baud=115200 iq_tx=uart0 rf_uncertain=0 teardown_faults=0`.
- `UMEM`: `iram_margin=99,072 B`, `data_margin=76,186 B`, `bss_margin=57,120 B`, `heap_int_free=126,944 B`, `heap_int_min=126,856 B`, `stack_hwm=4,152 B`, `guard_ok=1`.
- `UFAULT_SELFTEST`: `ok=1` across all 7 sub-checks (`wdt_ok=1`, `teardown_lockout_ok=1`, `tx_disarmed_ok=1`, `admission_blocked_ok=1`, `bounded_timeout_ok=1`, `rtc_diag_ok=1`, `restore_ok=1`, `rf_owner=IDLE`, `tx_armed=0`).

> **Evidence and privacy boundary:** Raw UART logs, `.iq8` captures, `.npz` archives, Flipper OLED screenshots, and Walk Survey exports remain in gitignored local storage (`private/hw_runs/` and outside-repo scratch archives). No real MAC/BSSID addresses, SSIDs, device serials, or workstation paths appear in this report.

---

## 2. Stage 2 — Walk Survey UART Integrity (`USTRESS` + `StressSink` + Walk HUD)

### 2.1 Hardware Finding on `7c08738` and Surgical Fix (`2d1312a`)

Direct S3 `USTRESS` verification over the Flipper bridge (`len=128`, `ms=5000`) passed `4/4` on `7c08738` with `analysis/verify_uart_stress.py`:
- `2,000 B/s`: `57/57` frames (`2,006.40 B/s`, `0` missing, `0` errors, `rf_owner=IDLE`, `complete`).
- `5,000 B/s`: `142/142` frames (`4,998.39 B/s`, `0` missing, `0` errors, `rf_owner=IDLE`, `complete`).
- `8,000 B/s`: `228/228` frames (`8,025.58 B/s`, `0` missing, `0` errors, `rf_owner=IDLE`, `complete`).
- `10,000 B/s`: `284/284` frames (`9,996.78 B/s`, `0` missing, `0` errors, `rf_owner=IDLE`, `complete`).

However, running Flipper `StressSink` on unmodified `7c08738` returned `verdict=no_source_frames` (`0` frames, `final_rx_bytes=23`, `final_rx_dropped=0`, `rx_queue_peak=22/4096`) because `flippergotchi_uart_stress_sink_worker()` acted solely as a passive listener for an external sketch and never transmitted `fgstress` to the unified S3 over the 4-wire link. Commit `2d1312a` added optional `stress_rate` (`100..100000`) and `stress_len` (`16..4096`) launch arguments to `StressSink` (preserving passive-only behavior when omitted) and passthrough flags `--stress-rate` / `--stress-len` in [`tools/run_flippergotchi_action.py`](../../tools/run_flippergotchi_action.py), plus `4096 B` RX cap auto-detection in [`analysis/analyze_walk_survey.py`](../../analysis/analyze_walk_survey.py).

### 2.2 Paired `USTRESS` -> Flipper `StressSink` Matrix (`2d1312a` CI FAP + `7c08738` S3)

All 8 paired `10 s` trials (`payload_len=128 B`, `2,000` to `10,000 B/s`, both without and with `--capture-stream` on the secondary USB CDC port) completed with **`0` UART drops, `0` missing frames, `0` sequence gaps, `0` checksum/length errors, `0` parser errors, and `100%` byte conservation** across both [`analysis/verify_uart_stress.py`](../../analysis/verify_uart_stress.py) and [`analysis/audit_uart_diagnostics.py`](../../analysis/audit_uart_diagnostics.py):

| Offered Rate (`len=128`, `10 s`) | Host Stream (`--capture-stream`) | Achieved Source Rate | Frames Rx / Tx | Gaps / CRC Err | Flipper `rx_bytes` | `uart_dropped` | `rx_queue_peak / 4096` | Conservation Residual | Parser Errors | Verdict |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `2,000 B/s` | Off | `2,006.40 B/s` | `114 / 114` | `0 / 0` | `17,322 B` | `0` | `25 / 4096` (`0.6%`) | `0 B` (OK) | `0` | `complete` |
| `2,000 B/s` | On (`6` NDJSON lines) | `2,006.40 B/s` | `114 / 114` | `0 / 0` | `17,322 B` | `0` | `25 / 4096` (`0.6%`) | `21 B` (OK) | `0` | `complete` |
| `5,000 B/s` | Off | `4,998.39 B/s` | `284 / 284` | `0 / 0` | `43,162 B` | `0` | `25 / 4096` (`0.6%`) | `0 B` (OK) | `0` | `complete` |
| `5,000 B/s` | On (`7` NDJSON lines) | `4,998.39 B/s` | `284 / 284` | `0 / 0` | `43,162 B` | `0` | `27 / 4096` (`0.7%`) | `21 B` (OK) | `0` | `complete` |
| `8,000 B/s` | Off | `8,007.99 B/s` | `455 / 455` | `0 / 0` | `69,154 B` | `0` | `138 / 4096` (`3.4%`) | `0 B` (OK) | `0` | `complete` |
| `8,000 B/s` | On (`7` NDJSON lines) | `8,007.99 B/s` | `455 / 455` | `0 / 0` | `69,154 B` | `0` | `37 / 4096` (`0.9%`) | `21 B` (OK) | `0` | `complete` |
| `10,000 B/s` | Off | `9,996.79 B/s` | `568 / 568` | `0 / 0` | `86,331 B` | `0` | `74 / 4096` (`1.8%`) | `0 B` (OK) | `0` | `complete` |
| `10,000 B/s` | On (`7` NDJSON lines) | `9,996.79 B/s` | `568 / 568` | `0 / 0` | `86,331 B` | `0` | `59 / 4096` (`1.4%`) | `21 B` (OK) | `0` | `complete` |

- Peak Flipper RX queue occupancy across all 8 stress runs reached `138 / 4,096 B` (`3.4%`), compared with historical `2,048 / 2,048 B` saturation before the 4096 B stream buffer, 512 B SD write coalescing, IRQ FIFO drain, and non-blocking host-stream telemetry mirror.
- Flipper heap remained flat across the entire 8-run matrix (`idle_before=136,168 B` -> `idle_after=136,232 B`).
- Post-matrix S3 status confirmed `rf_owner=IDLE`, `total_leases=0` on the non-RF boot (`boot_id=d438b371`), `tx_armed=0`, `uart_overflows=0`, `heap_int_min=126,856 B`, and `UFAULT_SELFTEST ok=1`.

### 2.3 Live Walk Survey, Stage 1 OLED UI Verification, and Export Pipeline

Live OLED screen captures via Flipper RPC confirmed every Stage 1 UI element on the deployed `public_release` FAP:
- Outer menu header: `FlipperGotchi v1.0` with right-aligned `1/11` mode index (`11` admitted `public_release` modes).
- `LogsSession` (`Logs`): displayed `Last:#701 SD:59746MB`.
- Live Walk Survey (`action=Walk`, host stream active with `194` NDJSON lines captured, `stream_error=null`):
  - Initial HUD: `MK:0 DRP:0 [Up:MK]` (`RX:1865 AP:46 W:0`).
  - After first CLI `input send up short`: status `MARK #1 recorded`, HUD `MK:1 DRP:0 [Up:MK]` (`RX:3521 AP:90 W:0`).
  - After second CLI `input send up short`: HUD `MK:2 DRP:0 [Up:MK]` (`RX:10115 AP:243 W:0`).
- Export and verification (`session_index=702`, `pseudonymous-summary` privacy mode):
  - [`tools/export_walk_survey.py`](../../tools/export_walk_survey.py): exported `68` files (`1` telemetry, `1` module, `66` historical windows) with `69` SHA-256 manifest entries into gitignored `private/hw_runs/`.
  - [`tools/verify_walk_manifest.py`](../../tools/verify_walk_manifest.py): exit `0`, all checksums verified, zero raw UART/PCAP files in default export.
  - [`tools/report_walk_bundle.py`](../../tools/report_walk_bundle.py): `25` unique BSSIDs, **`uart_dropped_max_cumulative=0`**, **`rx_queue_peak_max=216 / 4,096 B`** (`queue_cap_hit=false` after `2d1312a`), `parser_errors_max=0`, `incomplete_records_total=0`, `marks=2` (`source=button`), `cleanup_observed=yes` (`stopscan`).
  - A companion `10 s` live `Packet` sniffer run with `--capture-stream` also passed with `rx_bytes=5,308 B`, `uart_dropped=0`, `rx_queue_peak=192 / 4,096 B`, and `parser_errors=0`.

---

## 3. Stage 3 — `USDR_CAP` Zero-Malloc `16,380`-Sample IQ8 Streaming and Replay

Over the Flipper bridge at `115200` baud (bridge kept strictly at `115200`; `UBAUD` confirmed `115200` before and after every capture), [`tools/s3_iq_capture.py`](../../tools/s3_iq_capture.py) captured `2048`, `4096`, and `16380` samples at `2437 MHz`, `16 MS/s`, `gain=auto`, and replayed every `.iq8` + `.json` directly through [`analysis/sdr_signal_analysis.py`](../../analysis/sdr_signal_analysis.py):

| Samples | Bytes Rx / Exp | Transfer Wall Time (`115200` baud) | IEEE CRC32 (Live & Replay) | `pll_in_window` | S3 `heap_int_free` Before -> After (`delta`) | S3 `heap_int_min` | Spectrum SNR (`segments`) | Waterfall Frames | CFAR Hits | Clipping |
| ---: | ---: | ---: | --- | :---: | --- | ---: | ---: | ---: | ---: | ---: |
| `2,048` | `4,096 / 4,096` | `0.501 s` | `102ebc37` (PASS) | `1` | `126,944 -> 126,768 B` (`-176 B` one-time init) | `124,756 B` | `8.99 dB` (`15`) | `15` | `1` | `0.00%` |
| `4,096` | `8,192 / 8,192` | `0.800 s` | `13c625e9` (PASS) | `1` | `126,768 -> 126,768 B` (`0 B`) | `124,756 B` | `18.79 dB` (`31`) | `31` | `2` | `0.00%` |
| `16,380` | `32,760 / 32,760` | `3.039 s` | `9f5d0ab9` (PASS) | `1` | `126,768 -> 126,768 B` (`0 B`) | `124,756 B` | `14.94 dB` (`126`) | `126` | `2` | `0.00%` |

- `USDR_CAP_HDR` and `USDR_CAP_END` framing matched `100%` (`guard_ok=1`, `iq_fmt=iq8_qneg`).
- After the one-time `-176 B` lazy subsystem allocation on the first SDR capture of the boot, `4,096` and `16,380`-sample captures exhibited **`0 B` net heap delta** and maintained **`heap_int_min = 124,756 B`** (`+64,756 B` above the `60,000 B` floor).
- IQ Explorer metrics on the `16,380`-sample burst: `rms_mag=7.23`, `dc_offset_mag=2.83`, `papr_db=10.34 dB`, `iq_gain_imbalance_db=0.11 dB`, `iq_quadrature_error_deg=-0.01 deg`, `image_rejection_est_db=43.70 dB`, `headroom_db=14.84 dB`.

---

## 4. Stage 4 — Strictly RX-Only Live EU LTE Band 1 & Band 7 Capture Sweep

Nine strictly receive-only `16,380`-sample `16 MS/s` IQ8 bursts (`tx_armed=0`, `gain=auto`, `115200` baud bridge) spanned EU LTE Band 1 (`2118`–`2165 MHz`; `USDR_CAP` accepts integer MHz, so `2118 MHz` at `16 MS/s` covers `2110–2126 MHz`), EU LTE Band 7 (`2630`–`2670 MHz`), and a `2437 MHz` 2.4 GHz ISM control burst. All `9/9` bursts verified `32,760 / 32,760 B`, `100%` IEEE CRC32 PASS, `pll_in_window=1`, `guard_ok=1`, and `0 B` net heap delta (`126,768 -> 126,768 B`, `heap_int_min=124,756 B`).

### 4.1 Live Hardware DSP Finding: Direct-Conversion Out-of-Band DC Offset

Live Band 1 and Band 7 captures revealed a strong static DC offset (`40.1–54.6` LSB in Band 1, `20.6–23.1` LSB in Band 7; `36.3–45.5 dB` DC spur prominence) versus `6.5` LSB (`7.4 dB`) in the 2.4 GHz ISM band. In `7c08738`, `detect_lte_wide_cfo()` and `detect_nr_wide_cfo()` did not subtract the complex DC mean before FIR decimation and PSS correlation, collapsing `pss_papr_db` to `0.20–2.25 dB` across all Band 1/7 bursts. Adding `remove_dc: bool = True` in `2d1312a` restored the expected ~`9.5–10.5 dB` noise baseline across the sweep:

| Band | Freq (MHz) | CRC32 | `dc_offset_mag` (LSB) | Band Power (`10 log10 P`) | Spectrum SNR (dB) | Clipping | CFAR Hits | LTE PAPR Raw -> DC-Removed (dB) | LTE `corr` / PCI / MIB | NR PAPR DC-Removed (dB) / PCI | Live Verdict |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- | --- |
| EU Band 1 | `2118` | `d2e8ccbb` | `53.9` | `34.67 dB` | `17.95` | `0.000%` | `2` | `0.22 -> 9.54` | `0.358` / `None` / `False` | `9.64` / `None` | `no_indoor_decode` |
| EU Band 1 | `2130` | `1fa44355` | `54.6` | `34.77 dB` | `15.68` | `0.000%` | `1` | `0.20 -> 10.09` | `0.327` / `None` / `False` | `10.49` / `None` | `no_indoor_decode` |
| EU Band 1 | `2140` | `3da2ee66` | `40.1` | `33.21 dB` | `14.00` | `0.000%` | `2` | `0.66 -> 14.74` | `0.284` / `None` / `False` | `1.17` / `None` | `no_indoor_decode` |
| EU Band 1 | `2155` | `7b56877c` | `40.6` | `33.53 dB` | `25.49` | `0.000%` | `2` | `2.16 -> 10.15` | `0.326` / `None` / `False` | `10.38` / `None` | `no_indoor_decode` |
| EU Band 1 | `2165` | `69c02787` | `44.0` | `33.81 dB` | `24.98` | `0.006%` | `2` | `2.25 -> 2.95` | `0.277` / `None` / `False` | `8.10` / `None` | `no_indoor_decode` |
| EU Band 7 | `2630` | `8f40e4fe` | `23.1` | `27.46 dB` | `15.66` | `0.000%` | `2` | `0.45 -> 10.20` | `0.351` / `None` / `False` | `10.94` / `None` | `no_indoor_decode` |
| EU Band 7 | `2650` | `0e18b83f` | `22.0` | `27.02 dB` | `11.86` | `0.000%` | `1` | `0.60 -> 10.50` | `0.357` / `None` / `False` | `10.48` / `None` | `no_indoor_decode` |
| EU Band 7 | `2670` | `1856955c` | `20.6` | `26.47 dB` | `3.44` | `0.000%` | `0` | `0.86 -> 10.35` | `0.347` / `None` / `False` | `10.95` / `None` | `no_indoor_decode` |
| 2.4 GHz Control | `2437` | `d79c150e` | `6.5` | `32.06 dB` | `3.53` | `0.000%` | `0` | `9.81 -> 9.79` | `0.292` / `None` / `False` | `10.64` / `None` | Live ISM control (`noise_floor=31.67 dB`, `rms=40.11`) |

- **Honest verdict:** No indoor LTE or 5G NR PCI/MIB decoded across the 8 single-burst (`1.024 ms` each) indoor Band 1/7 captures (`no_indoor_decode`). At `2140 MHz` DC-removed LTE PAPR reached `14.74 dB` (`cfo_hz=+56.6 kHz`), but normalized correlation remained `0.284` (`< 0.35` threshold) with `sss_score=0.0`. Narrowband CFAR peaks at `2120 MHz` (`53 x 40 MHz`) and `2160 MHz` (`54 x 40 MHz`) align with ESP32-S3 `40 MHz` crystal harmonics rather than wideband cellular carriers. Outdoor reception with a Band 1/7 antenna and multi-burst capture (`>= 5 ms` PSS/SSS periodicity) remains required for live OTA cellular MIB decoding.

---

## 5. Stage 1 — `ble_gatt_peer_test.py` `10/10` and Flipper `public_release` Admission

### 5.1 Standalone `ble_gatt_peer_test.py` Repeatability (`10/10` PASS at Canonical `45 s` Window)

Against S3 `UBLE_GATT_SRV auth=enc` at default nominal power `-9 dBm` (`UTX_POWER ble_req_dbm=-9`, `sdr_calibrated=0`, `discovery_attempts=3`, `reconnect_attempts=5`, `rounds=3`, post-stop silence rescan + post-TX `UCSI` restore):

- **Canonical `ms=45000` run (`boot_id=27137b2f`, unbroken single boot):** **`10 / 10` PASS** (`100%`).
  - Discovery succeeded on attempt `1` in **`10 / 10`** trials (`0` `BLOCKED_NO_PEER` misses); Step 3 reconnect after unauthenticated disconnect took `2–4` attempts.
  - **`10 / 10`** unauthenticated Read and Write rejected (`ATT 0x05`).
  - **`30` writes / `30` reads / `30` notifies** completed with **`0` IEEE CRC32 errors** (`RTT min 57.767 ms`, `max 241.984 ms`, trial means `64.971–169.700 ms`).
  - **`10 / 10`** clean disconnect, **`10 / 10`** post-stop RF silence confirmed, **`10 / 10`** post-TX `UCSI ramp_detected=0`, `rf_owner=IDLE`, `tx_armed=0`.
  - S3 internal heap: **`126,332 -> 126,332 B` (`0 B` net delta)**, **`heap_int_min_floor = 79,904 B >= 60,000 B`**.
- **Earlier shortened `ms=25000` run (recorded for completeness):** **`9 / 10` peer PASS** (Trials 2–10 passed `9/9` with `27/27/27` W/R/N and `0` CRC errors; Trial 1 expired at `25,045 ms` during initial Win11 pairing on reconnect attempt 3 while S3 reported `ok=1 connected=1 authenticated=1 stop_reason=completed`). Trial 4 in the canonical run needed 4 reconnect attempts, confirming why `tools/test_rc1_tx_suite.py` specifies `DEFAULT_BLE_PEER_MS = 45000`.

### 5.2 Flipper `public_release` Admission and Heap Measurements

Tested on deployed CI `public_release` FAP (`7c08738`) with Flipper CLI `free` and `uptime` tracking (`3h9m18s` -> `3h42m18s`, **`0` Flipper reboots**):

- **Qualified actions (`10 / 10` PASS, `--capture-stream`):** `APScan`, `CSIPSum`, `BLEObs`, `SDRSpec`, `SDRPwr`, `Packet`, `LabStat`, `LabArm`, `BLEAdv`, and `LabDisarm` all exited `rc=0` with **`0` UART drops**, **`0` parser errors**, and peak RX queue `22–192 / 4,096 B`.
- **Fail-closed app-exit disarm verified:** `LabArm` armed S3 (`scope=std_all`, `30 s`, `arm_count=12`), and exiting the standalone `public_release` app automatically sent `UTX_DISARM` (`disarm_count=12`, `reason=manual`), so a subsequent separate `BLEAdv` launch observed `tx_armed=0` (`Disarmed: run LabArm`) as required by TX-A.
- **Deferred and excluded actions (`5 / 5` FAIL CLOSED):** `LabAP`, `GattCli`, `LabESPNow`, `Deauth`, and `SDRTx` each created **`0` new SD session, telemetry, module, window, or raw-frame logs** and displayed `Action blocked (release)` on the Flipper OLED (`1/11` outer menu).
- **Flipper Zero CLI heap (`total=190,144 B`):**
  - Idle before / after: `136,160 B` -> `136,176 B` (`0 B` leak).
  - App open idle (start): **`37,648 B`** (`>= 35,840 B` / `35 KB` start threshold; `max_block=33,352 B`).
  - Active `CSIPSum` running (no RPC): `22,504 B` (`max_block=21,272 B`).
  - Active `Walk` running (no RPC): `20,760 B` (`max_block=19,504 B`; minimum recorded in Walk module JSONL `27,416 B`; lowest transient watermark `6,496 B` occurred only while an external RPC screen-stream session ran concurrently with `Walk`).

---

## 6. Final Hardware State and Open Items

- **Final verified state:** Flipper Zero idle on single CDC (`COM5`), secondary CDC closed, Expansion and 5V OTG restored, `0` reboots, `free_heap=136,176 B`, `2d1312a` CI `public_release` FAP verified on SD. ESP32-S3 idle and disarmed (`rf_owner=IDLE`, `armed=0`, `rf_uncertain=0`, `teardown_faults=0`, `uart_overflows=0`, `heap_int_min=126,856 B` on clean boot / `79,904 B` under active BLE GATT, `UFAULT_SELFTEST ok=1`).
- **Remaining limits (unchanged from `v1.0.0-alpha.1`):**
  - `sdr_calibrated=0`: Wi-Fi/BLE TX powers are driver readbacks only, not externally calibrated RF power measurements.
  - Indoor Band 1/7 sweep produced `no_indoor_decode`; outdoor multi-burst capture with a Band 1/7 antenna is needed to verify live OTA cellular MIB decoding.
  - `UBLE_GATT_CLI`, `LabAP`, and `LabESPNow` remain excluded from `public_release` pending non-Win32 BLE peripheral and dual-board peers.
