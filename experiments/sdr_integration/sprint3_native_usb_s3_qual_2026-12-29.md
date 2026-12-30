# Sprint 3 ESP32-S3 Native USB Live Hardware Qualification Report (2026-12-29)

Live hardware qualification of the exact CI-built `develop` (`576a926`, [CI run 52609916952](https://github.com/haotianh9/flippergotchi/actions/runs/52609916952), `6/6` GREEN) Unified ESP32-S3 `public_unified` firmware passed across Native USB-Serial/JTAG (`COM12`, `VID:PID=303A:1001`) on one unbroken `1,193.5 s` boot (`boot_id=2937d1cb`, `65/65` leases, `65/65` cleanups, `0` faults, `0` reboots, `0` watchdog resets). All `100/100` bursts (`3,276,000 B` @ `16 MS/s`) passed IEEE CRC32 with `0` sequence gaps in `9.118 s` (`359.31 KB/s`, `10.97` bursts/s, `eta_capture=0.011252`, `0 B` steady-state heap delta), mid-burst `STOP` cancel and abrupt host port close both restored `rf_owner=IDLE` and `rf_uncertain=0` without reboot, `465` live indoor EU Band 1/Band 7/ISM bursts yielded `0/465` LTE and `0/465` 5G NR detections (honest `no_indoor_decode` under unverified indoor signal presence — not a verified no-signal negative control; see §4.2), the local 6-tab Observatory UI returned `200 OK` on every live session endpoint with `403` path-traversal rejection, and live passive S3 modality timings calibrated the WP6 multi-protocol replay model with explicit `measured` vs. `modeled` provenance.

Live testing also caught and resolved a host-side Windows `usbser.sys` RX buffer overflow bug in [`tools/s3_iq_capture.py`](../../tools/s3_iq_capture.py) under `360 KB/s` Native USB bulk streaming (zero firmware edits), covered by a new regression test in [`tests/test_s3_iq_capture.py`](../../tests/test_s3_iq_capture.py).

> **Evidence and privacy boundary:** All raw `.iq8` captures, `.npz` archives, JSON telemetry, and Observatory bundles remain strictly outside Git under local `C:\fg\sprint3_hw_runs\` (and CI staging under `C:\fg\develop_usbjtag_ci_artifacts\`). No real hardware MAC addresses, SSIDs, passphrases, Flipper device names, or personal workstation paths appear in this report. All RF operations on the S3 were strictly receive-only (`tx_armed=0`, `sdr_tx=0`, `auto_tx=0`).

---

## 1. Exact CI Build Baseline (`576a926` / CI Run `52609916952`)

All firmware binaries flashed to the ESP32-S3 came directly from the single-candidate GitHub Actions artifact `flippergotchi-rc-candidate` of [CI run 52609916952](https://github.com/haotianh9/flippergotchi/actions/runs/52609916952) on `develop` commit `576a9267c5ca47106e8d16977d5b11fe5a4a4df8` (`vendor/` uninitialized, `LICENSE` unchanged, `master` untouched at `f4cd52474f`, `9/9` `SHA256SUMS.txt` verified locally before flashing):

| CI Artifact (`576a926` / CI `52609916952`) | Size | SHA-256 | Deployment / Audit Status |
| --- | ---: | --- | --- |
| `s3/public_unified/bootloader.bin` | `18,832 B` | `0484f091dd73366ffda34a9543b67d3f4a4fae93aa84b603c8a4af5945afc1f7` | Flashed at `0x0` via `COM12` (`0.3 s`, `Hash of data verified`) |
| `s3/public_unified/partitions.bin` | `3,072 B` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | Flashed at `0x8000` via `COM12` (`0.0 s`, `Hash of data verified`) |
| `s3/public_unified/Firmware.bin` | `1,020,848 B` | `f984be91184aa3761dd061c7b642a3218cc822db8c4010c24fd6ae17b560efe3` | Flashed at `0x10000` via `COM12` (`9.2 s`, `884.1 kbit/s`, `Hash of data verified`, `no_tx: PASS [PUBLIC_UNIFIED]`, dual `UART0` + `USB_SERIAL_JTAG`) |
| `s3/public_unified/manifest.json` | `4,963 B` | `d072e20a7fe50ffd8d4a502d314d3d967b7cfbe36c61163ca4e05366a64d7f24` | Verified in `SHA256SUMS.txt` |
| `s3/rx_only/Firmware.bin` | `827,328 B` | `9b5fa72f26fa82f06f2d3e2a2d069e8b3bd1d9b5a96d39ebbfe29b18a7639dc8` | CI built & `no_tx: PASS [RX_ONLY]`; verified in `SHA256SUMS.txt` (not flashed in this session) |
| `s3/rx_only/bootloader.bin` | `18,832 B` | `bfceedfd32abbb5eba771f27b1c773b27848a1b865027eca1e395b203996ab69` | Verified in `SHA256SUMS.txt` |
| `s3/rx_only/partitions.bin` | `3,072 B` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | Verified in `SHA256SUMS.txt` |
| `s3/rx_only/manifest.json` | `4,622 B` | `ad7bc212eca02237648eb1376e6af7a8052ce79af74111edd1554127696c3136` | Verified in `SHA256SUMS.txt` |
| `fap/flippergotchi.fap` (`public_release`) | `156,528 B` | `c16e2a726c1c06b53bda283de7ddb835d27203caa33693e765769c04bff074f3` | Verified in `SHA256SUMS.txt` (`f7`, SDK `1.4.3`, API `87.1`) |

**Attached hardware during this qualification run:**
- **ESP32-S3 (`COM12`, Native USB-Serial/JTAG `VID:PID=303A:1001`):** `ESP32-S3 (QFN56) rev v0.2`, `40 MHz` XTAL, `16 MB` quad flash (`Mfr 0x68 / Dev 0x4018`, `3.3 V`), `8 MB` embedded PSRAM (`AP_3v3`).
- **CH343 (`1A86:55D3`) UART jack:** Physically unplugged during this session (`Present=False`); Flipper Zero (`COM5`, `0483:5740`) remained idle at Desktop with no competing 5 V OTG connection to the S3.
- **Earlier baseline check (`2d92c17`, CI `52500114827`):** Prior to enabling `CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE` in `576a926`, `2d92c17` (`Firmware.bin` `1,016,768 B`, SHA-256 `53d76b7b...`) also flashed `3/3` cleanly over `COM12` in `11.0 s` (`770.3 kbit/s`) and returned `0 B` on `COM12` console as expected under UART0-only `CONFIG_ESP_CONSOLE_SECONDARY_NONE=y`.

---

## 2. Native USB Console, No-Reset Reopen, and Host RX Fix

### 2.1 Console Identity and Zero-Reset Reopen (`b1_identity_noreset.json`)

Opening `COM12` via `tools/s3_iq_capture.py:open_s3_serial()` (`rtscts=False`, `dsrdtr=False`, `dtr=False`, `rts=False` set before `open()`), closing, waiting `0.6 s`, and reopening confirmed:
- `UINFO`: `fw=unified-rc1-2 profile=public_unified target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0 sdr_max_samples=16380 rates=80,40,16 baud=115200 iq_tx=usb_jtag console=usb_jtag usb_jtag=1 boot_reason=USB boot_id=2937d1cb stage=idle rf_uncertain=0 teardown_faults=0`.
- **Zero unintended reset on port close/reopen:** `boot_id_1 == boot_id_2 == 2937d1cb`, `uptime_ms` advanced monotonically (`21,584 -> 22,576 ms`).
- **Initial memory & safety:** `rf_owner=IDLE`, `armed=0`, `rf_uncertain=0`, `heap_int_free=123,544 B`, `heap_int_min=123,456 B` (`+63,456 B` above the `60,000 B` floor), `iram_margin=98,816 B`, `data_margin=75,930 B`, `bss_margin=56,832 B`, `stack_hwm=3,704 B`, `guard_ok=1`.
- **Safe `UBAUD` query on Native USB:** `UBAUD ok=1 baud=115200 default=115200 revert_s=0 remaining_s=0 console=usb_jtag iq_tx=usb_jtag usb_jtag=1` (preserves `UART0` default `115200` baud for Flipper compatibility).

### 2.2 Live Hardware-in-the-Loop Catch: Host `usbser.sys` RX Overflow Fix

On the first 100-burst `tools/s3_iq_capture.py` run over `COM12` (`360 KB/s`), bursts `seq=1..7` passed CRC32 while `seq=8` failed with `IqCaptureError: burst seq=8 CRC32 mismatch`. An immediate raw tight-read capture (`ser.read(max(4096, in_waiting))`) on the unmodified S3 firmware passed **`30/30` (`3.087 s`)** and **`100/100` (`3,276,000 B`, `9.124 s`, `0` errors)**, isolating the bug to three host-side bottlenecks in [`tools/s3_iq_capture.py`](../../tools/s3_iq_capture.py):
1. `S3IqCaptureClient.__init__` defaulted `timeout_s=1.0` while `_fill()` called blocking `ser.read(4096)`, stalling up to `1.0 s` on short control lines (`USDR_CAP_HDR`/`USDR_CAP_END`) when `< 4096` B were queued.
2. `validate_iq8_burst()` ran pure-Python `unpack_iq8_qneg()` + `compute_iq_stats()` (`41.45 ms`/burst) inside the live serial RX loop.
3. `open_s3_serial()` requested only a `65,536 B` Windows `usbser.sys` RX ring buffer (~2 bursts at `32,760 B`), causing kernel RX overflow during the combined host read stalls.

**Surgical host fix (zero firmware edits):**
- Raised Windows RX buffer in `open_s3_serial()` from `65,536 B` to `524,288 B` (`512 KiB`).
- Changed `S3IqCaptureClient` default `timeout_s` to `0.05 s` and updated `_fill()` to drain `min(in_waiting, 65536)` immediately without waiting for `4096 B`.
- Added `compute_stats: bool = True` to `validate_iq8_burst()`: active serial RX checks C-speed `zlib.crc32`, exact length, footer parity, and sequence continuity immediately (`compute_stats=False`), then populates exact `rec["stats"]` in `_build_capture_result()` once the burst chunk finishes.
- Added regression test `test_fill_drains_in_waiting_and_defers_python_stats_until_post_chunk` in [`tests/test_s3_iq_capture.py`](../../tests/test_s3_iq_capture.py).

---

## 3. H3 / H4 / H5 / H6 Native USB Live Qualification Matrix

| Gate | Scope & Measured Evidence (`COM12`, `303A:1001`, CI `52609916952`) | Verdict |
| --- | --- | --- |
| **H6 — Native USB Throughput** | `3,276,000 B` (`100 × 16,380` IQ8 @ `16 MS/s`, `2437 MHz`) in **`9.118 s` device wall** (`91.18 ms/burst`, **`10.97` bursts/s**, **`359.31 KB/s`** effective payload goodput; CLI wall `18.958 s` incl. `.npz` serialization). **3.6× faster than `1 Mbaud` UART (`~100 KB/s`)** and **31.2× faster than `115200` baud (`~11.5 KB/s`)**. | **PASS** |
| **H3 — `100`-Burst Batch Integrity & Replay** | `tools/s3_iq_capture.py --port COM12 --transport auto --bursts 100 --samples 16380 --rate 16` (auto dynamic timeout `41.848 s`, no manual `--timeout`): **`100/100` IEEE CRC32 PASS** (`overall_crc32=34747499`), **`0` sequence gaps**, `all_guard_ok=true`, **`gap_us` min/med/p95/max = `89,977 / 91,054 / 91,640 / 92,693 us`** (`2.7 ms` total jitter across 99 gaps), **`eta_capture=0.011252` (`1.125%`)**, **`0 B` steady-state heap delta** (`123,368 -> 123,368 B`, `heap_int_min=121,356 B`), `rf_owner=IDLE`, `rf_uncertain=0`, same `boot_id=2937d1cb`. `analysis/sdr_signal_analysis.py:replay_iq8_capture()` confirmed `multi_burst_discontinuous` (`12,600` non-coherent Welch segments, `iq_gain_imbalance=0.026 dB`, `quad_err=-0.169 deg`, `image_rej=40.76 dB`) and raised **`DiscontinuousBurstError`** on `require_contiguous=True`. | **PASS** |
| **H4 — Mid-Burst `STOP` Cancel** | Started `USDR_CAP bursts=100 samples=16380`, sent `STOP` at `0.734 s` (`253,719 B` received). S3 aborted mid-burst at `burst_idx=7` (`24,064/32,760 B`, `224.0 ms` drain) emitting `USDR_CAP_ABORT reason=operator_stop rf_owner=IDLE rf_uncertain=0`, `USDR_CAP_DONE aborted=1`, and `USDR_CAP_SUMMARY ok=0 aborted=1 guard_ok=1 rf_owner=IDLE rf_uncertain=0 transport=usb_jtag`. Same `boot_id=2937d1cb`, `0 B` heap delta (`123,368 B`), follow-up `2/2` `USDR_CAP` IEEE CRC32 PASS (`fcb4c3c2`). | **PASS** |
| **H5 — Abrupt Host Disconnect Recovery** | Started `USDR_CAP bursts=100 samples=16380`, abruptly closed `COM12` at `0.818 s` (`220,221 B`) without sending `STOP`. After `1.2 s` pause, reopened via `open_s3_serial()`: **before any `STOP` command**, S3 had already self-recovered via bounded USB-JTAG TX timeout to `owner=IDLE`, `rf_uncertain=0`, `fault_count=0`, `cleanup_count=8/8`, `same_boot_id=True` (`2937d1cb`), `heap_int_free=123,368 B`, `heap_int_min=121,356 B`. Follow-up `STOP` returned `USTOP ok=1 rf_owner=IDLE tx_armed=0`; follow-up `2/2` `USDR_CAP` IEEE CRC32 PASS (`1d7922f7`). | **PASS** |
| **H1 / H2 — CH343 `115200` & `1 Mbaud` + Idle Auto-Revert** | CH343 (`1A86:55D3`) port was not physically attached during this session (cable remained on Native USB `COM12`). Remains open for direct CH343 verification when connected to the board's `UART` jack. | **OPEN (CH343 not attached)** |

### Throughput & Duty-Cycle Comparison (`16,380`-Sample Burst @ `16 MS/s`, `1.024 ms` ADC Capture)

| Transport Link | Payload Goodput (`KB/s`) | Measured / Theoretical Time per `32,760 B` Burst | `100`-Burst Device Wall Time | Capture Duty Cycle ($\eta_{\text{capture}}$) | Evidence Basis |
| --- | ---: | ---: | ---: | ---: | --- |
| Flipper Bridge / `UART0` (`115200` 8N1) | `10.78 KB/s` | `3,039 ms` | `~304 s` | `~0.034%` | Measured (`develop_alpha2_walk_iq_qual_2026-12-28.md`) |
| CH343 `UART0` (`1,000,000` 8N1) | `~92–100 KB/s` | `~328–356 ms` | `~33–36 s` | `~0.29–0.31%` | Theoretical / wire floor (CH343 live check pending) |
| **Native USB-Serial/JTAG (`COM12`, `303A:1001`)** | **`359.31 KB/s`** | **`91.18 ms`** | **`9.118 s`** | **`1.125%`** | **Measured live (`100/100` bursts, CI `52609916952`)** |

*Transient host-contention observation:* During the initial `2625 MHz` `K=100` run, an overlapping background Observatory UI decode saturated host CPU for `>80 ms`, triggering S3's bounded `USB_JTAG_WRITE_TIMEOUT_MS=80 ms` (`USDR_CAP_ABORT reason=tx_write_err`). The firmware released `rf_owner=IDLE` with `rf_uncertain=0`, `fault_count=0`, `cleanup_count=43/43`, and `0 B` heap leak, and the subsequent uncontended `2625 MHz` and `2655 MHz` `K=100` runs both completed `100/100` CRC32 PASS.

---

## 4. Live Automated Radio Observatory Sweeps, `K=100` Band 1/7 Decodes, Replay Parity, and Live UI

### 4.1 Automated Radio Observatory (`auto_radio_observatory.py --source live --port COM12`)

Three live band sweeps ran via [`tools/auto_radio_observatory.py`](../../tools/auto_radio_observatory.py) with WP3 hardened decoding, adaptive burst escalation (`--bursts 10 --escalate-bursts 50`), and static `40 MHz` harmonic spur rejection:

| Preset Band | Sweep Centers | Auto-Filtered `40 MHz` Spurs | Selected Candidates (`MHz`) | Bursts Captured (`Failures`) | Spur Notches (Max Supp.) | $\eta_{\text{capture}}$ | LTE / NR PCI & MIB | Final Device State |
| --- | :---: | --- | --- | :---: | --- | ---: | :---: | --- |
| `eu_band1` | `7/7` | `2120.0`, `2160.0 MHz` | `2164`, `2156`, `2112` | `30` (`0`) | `40` (`57.04 dB`) | `0.012422` | `0/0` / `0/0` (`no_decode=30`) | `IDLE`, `armed=0`, `baud=115200`, `heap_min=121,356 B` |
| `eu_band7` | `7/7` | `2640.0`, `2680.0 MHz` | `2625`, `2688` | `20` (`0`) | `1` (`32.21 dB`) | `0.012456` | `0/0` / `0/0` (`no_decode=20`) | `IDLE`, `armed=0`, `baud=115200`, `heap_min=121,356 B` |
| `ism_24` (ref) | `9/9` | `2400.0`, `2440.2`, `2480.0 MHz` | `2448`, `2421`, `2446` | `15` (`0`) | `5` (`47.41 dB`) | `0.013922` | `0/0` / `0/0` (`no_decode=15`) | `IDLE`, `armed=0`, `baud=115200`, `heap_min=121,356 B` |

- **Bundle completeness & deterministic `--source replay` parity (`replay_parity_check.json`):** `live_obs_band1` wrote all `9` expected bundle artifacts (`run_config.json`, `device_state.json`, `failures.json`, `live_status.json`, `observatory_summary.json`, `observatory_report.md`, `spectrum_sweep.csv`, `waterfall_timeline.csv`, `decode_summary.csv`). Replaying `live_obs_band1` offline via `--source replay` reproduced **exact 100% parity** (`totals_exact_match=True`, identical candidates `[2164, 2156, 2112] MHz`, `2` filtered spurs, `40` notches, `eta_capture=0.012422`, `0` false alarms).

### 4.2 Direct `K=100` Indoor Band 1 / Band 7 Batches + Full WP3 Hardened Decode

Four direct `K=100` batches (`400` live `16,380`-sample `16 MS/s` IQ8 bursts = `13.104 MB` total) were captured over `COM12` and evaluated strictly per-burst with `detect_and_notch_spurs()`, `detect_lte_stress_hardened()`, `detect_nr_stress_hardened()`, and `combine_multiburst_observations(..., target_motion="static_terrestrial")`:

| Target (`K=100`) | Freq (`MHz`) | CRC32 / Seq Gaps | Device Wall (`s`) | `gap_us` Med (`us`) | $\eta_{\text{capture}}$ | Med DC (`LSB`) | Spur Notches | LTE PSS / PCI / MIB (`Max PAPR`) | NR PSS / PCI / MIB (`Max PAPR`) | Honest Verdict |
| --- | ---: | :---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: | --- |
| Band 1 top candidate | `2164` | `100/100` (`6fa33578`) / `0` | `9.060` | `90,381` | `0.011322` | `50.06` | `100` | `0 / 0 / 0` (`14.92 dB`) | `0 / 0 / 0` (`15.83 dB`) | `no_indoor_decode` |
| Band 1 center | `2140` | `100/100` (`dcf7a8fb`) / `0` | `9.089` | `90,687` | `0.011286` | `57.77` | `19` | `0 / 0 / 0` (`14.81 dB`) | `0 / 0 / 0` (`14.11 dB`) | `no_indoor_decode` |
| Band 7 top candidate | `2625` | `100/100` (`83990203`) / `0` | `9.241` | `90,730` | `0.011101` | `25.93` | `11` | `0 / 0 / 0` (`15.06 dB`) | `0 / 0 / 0` (`15.89 dB`) | `no_indoor_decode` |
| Band 7 center | `2655` | `100/100` (`c7a4af83`) / `0` | `9.354` | `92,466` | `0.010967` | `25.31` | `0` | `0 / 0 / 0` (`14.93 dB`) | `0 / 0 / 0` (`13.81 dB`) | `no_indoor_decode` |

- **Indoor live detection count and negative-control boundary:** Across all **`465` live indoor bursts** (`400` direct `K=100` + `65` observatory bursts), the WP3 hardened decoder produced **`0/465` LTE** and **`0/465` 5G NR** detections (`95%` Clopper-Pearson one-sided upper bound on the observed detection rate: **`0.642%`** per RAT and **`0.322%`** pooled across `930` RAT-burst evaluations). This shows that real indoor `25–58` LSB out-of-band DC offsets and `40 MHz` crystal harmonics did not induce spurious PCI or MIB decodes during these runs. However, **`0/465` reflects observed detection counts under unverified indoor signal presence** (no independent reference receiver or RF-shielded load confirmed signal absence) and **MUST NOT be treated as a verified no-signal negative control for real-world false-alarm upper bounds**. The statistically valid `< 1%` (`95%` confidence) false-alarm upper bound remains the synthetic negative-control suite (**`0/900`** pooled, `0.3323%`; `0/300` per impairment class, `0.9936% < 1.0%`) in [`cellular_blind_phase_multipath_benchmark_2026-12-29.md`](cellular_blind_phase_multipath_benchmark_2026-12-29.md). Because no indoor cell synced, `xtal_ppm_estimate_valid` remained `False` (`apparent_cfo_hz=None`). Outdoor reception with line-of-sight cellular signal levels remains required for real OTA MIB decoding and board XTAL ppm measurement.

### 4.3 Local 6-Tab Radio Observatory UI Live Verification (`live_ui_verification.json`)

Launching [`tools/radio_observatory_ui.py`](../../tools/radio_observatory_ui.py) on `127.0.0.1:59808` with `--sessions-dir C:\fg\sprint3_hw_runs\` verified every endpoint against the live `COM12` captures and clean process teardown:
- `/` (`25,536 B` offline SPA), `/api/health`, `/api/sessions` (`15` dynamically discovered live/replay/demo sessions), `/api/sessions?q=burst100` (`1` match), `/api/live/status` (`4` live run checkpoints): all **`200 OK`**.
- `iq-h3_h6_100burst_usbjtag-burst100_2437`: `/overview` (`200 OK`, `burst_count=100`), `/spectrum?fft_size=256` (`200 OK`, `256` bins), `/waterfall?fft_size=128` (`200 OK`, `2,399` rows, **`gap_count=99`**), `/iq?burst=0` (`200 OK`, `16,380` samples).
- `obs-live_obs_band1`: `/cellular?standard=lte&max_cfo_hz=60000` (`200 OK`, `30` bursts analyzed, `cfo_attribution` metadata present).
- `/api/sky/passes?hours=12&min_el=5&freq_mhz=137.1&propagator=sgp4`: `200 OK` (`15` SGP4 passes).
- Security confinement check `/api/session/..%2F..%2FLICENSE/overview`: **`403 Forbidden`**.

---

## 5. WP6 Live S3 Hardware Timing Calibration (`measured_hw_calibration.json`)

Five strictly passive trials per S3 modality on `COM12` (`tx_armed=0`) measured actual command setup/restore overhead, combined with the `100`-burst Native USB IQ transfer rate:

| Modality | Command / Measurement Basis (`5` trials each) | Median Measured Overhead / Rate | WP6 Provenance Tag |
| --- | --- | --- | --- |
| `wifi` (`esp32s3`) | `UWIFI channel=6 ms=500` (`wall - 500 ms`) | `53.76 ms` (`setup=26.88 ms`, `restore=26.88 ms`) | `measured` (`measured_live_s3_com12`) |
| `ble` (`esp32s3`) | `UBLE ms=500` (`wall - 500 ms`) | `62.05 ms` (`setup=31.02 ms`, `restore=31.02 ms`) | `measured` (`measured_live_s3_com12`) |
| `sdr_iq` (`esp32s3`) | `USDR freq=2437 samples=16380 rate=16` (`no transfer`) + `100×` `USDR_CAP` | `101.14 ms` (`setup=50.06 ms`, `restore=50.06 ms`); `91.18 ms/burst` (`359.31 KB/s`) over Native USB | `measured` (`measured_live_s3_com12_usb_jtag`) |
| `cellular` (`esp32s3`) | Shared S3 SDR RX front end | `101.14 ms` (`setup=50.06 ms`, `restore=50.06 ms`); `91.18 ms/burst` over Native USB | `measured` (`measured_live_s3_com12_usb_jtag`) |
| `subghz` (`flipper_cc1101`) | Not attached during direct S3 USB run | `setup=45.0 ms`, `restore=35.0 ms` (retained default) | `modeled` (`modeled_cc1101_pending_live_ref`) |

Feeding `C:\fg\sprint3_hw_runs\measured_hw_calibration.json` into [`tools/run_multiprotocol_replay.py`](../../tools/run_multiprotocol_replay.py) (`N=20` paired `120 s` traces × 5 regimes, output `wp6_calibrated_replay.json`; offline simulated replay — not live field superiority) verified all 4 S3 modalities carried `provenance="measured"` while `subghz` stayed `provenance="modeled"`:
- `stationary`: `FixedScan` `0.4442` info/s (`0.60%` miss, Jain `0.999`), `EDF` `0.4697` (`0.00%` miss, Jain `0.985`), `UCB` `0.6490` (`8.23%` miss, Jain `0.779`), `ucb_fair` `0.5680` (`0.28%` miss, Jain `0.878`).
- `nonstationary_bursty`: `FixedScan` `0.4713` (`2.14%` miss), `EDF` `0.4786` (`0.65%` miss), `UCB` `0.7708` (`6.69%` miss), `ucb_fair` `0.5942` (`1.60%` miss, Jain `0.830`).
- `bandwidth_constrained` (`115200` baud): `FixedScan` `0.4040` (`15.10%` miss), `UCB` `0.7092` (`6.95%` miss, Jain `0.582`), `ucb_fair` `0.5281` (`9.18%` miss, Jain `0.746`).
- `uniform_matched_overhead` (symmetric negative control): `FixedScan` / `RoundRobin` `0.3751` (`0.00%` miss, Jain `1.000`), `EDF` `0.3735` (`0.00%` miss, Jain `1.000`), `ucb_fair` `0.3695` (`0.00%` miss, Jain `0.986`), `UCB` `0.3689` (`5.58%` miss).

---

## 6. Final S3 Health, Teardown, and Remaining Field Gates

Final health verification on unbroken boot `2937d1cb` (`uptime_ms=1,193,466 ms`, ~`19.9 min` continuous operation):
- **`UFAULT_SELFTEST` (`77.61 ms`):** `ok=1 wdt_ok=1 teardown_lockout_ok=1 tx_disarmed_ok=1 admission_blocked_ok=1 bounded_timeout_ok=1 rtc_diag_ok=1 restore_ok=1 rf_uncertain=0 rf_owner=IDLE tx_armed=0 guard_ok=1`.
- **`USTATUS`:** `owner=IDLE`, `total_leases=65` (`wifi=5`, `sdr=55`, `ble=5`), `cleanup_count=65`, `fault_count=0`, `overlap_rejects=0`, `teardown_faults=0`, `uart_overflows=0`, `rf_uncertain=0`, `tx_armed=0`, `guard_ok=1`.
- **`UMEM`:** `heap_int_free=122,932 B`, `heap_int_min=76,872 B` (`+16,872 B` above the `60,000 B` floor after exercising Wi-Fi + NimBLE BLE + 55 SDR leases; SDR-only steady-state remained `123,368 -> 123,368 B`, `0 B` delta), `stack_hwm=2,824 B`, `bss_margin=56,832 B`, `iram_margin=98,816 B`, `guard_ok=1`.

**Remaining physical, field, and release-freeze gates:**
1. **CH343 `1 Mbaud` UART verification (`H1`/`H2`):** Plug USB-C into the S3 `UART`/`COM` (CH343 `1A86:55D3`) jack and verify `115200` baseline, `1,000,000` baud capture, explicit `UBAUD 115200` revert, and `UBAUD 1000000 6` idle auto-revert.
2. **Flipper 4-wire bridge reconnect (`H7`):** Unplug S3 USB-C, reconnect the 4-wire Flipper harness (`5V`, `GND`, `TX->G44`, `RX<-G43`), confirm `UINFO console=uart0` over Flipper bridge (`115200` baud), and verify matching `public_release` FAP operations.
3. **Portable Walk Survey & enclosure (`3 × 30 min`):** Complete physical enclosure/mount, battery/OTG runtime check, and three independent battery-powered `>=30 min` Walk Surveys with real manual `MARK` button events and verified SD export.
4. **Outdoor LTE/NR broadcast & CC1101 reference:** Capture outdoor EU Band 1 / Band 7 `K=50..100` batches for repeatable OTA PCI/MIB CRC-valid decodes and board XTAL ppm measurement; calibrate Flipper CC1101 `subghz_obs` against an owned RF reference.
5. **Release freeze (`alpha.2`):** Freeze one CI candidate (`public_unified`, `rx_only`, `public_release` FAP) and pass separate `>=3,600 s` passive and representative mixed-service endurance soaks (`>=60,000 B` floor, `0 B` drift, `0` unanswered commands, clean restoration) before merging to `master`.
