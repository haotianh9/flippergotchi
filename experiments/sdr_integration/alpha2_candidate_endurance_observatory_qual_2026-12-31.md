# `v1.0.0-alpha.2` Single-Candidate Live Endurance, 1-Hour Observatory, and `rx_only` Qualification Report (2026-12-31)

Exact-CI binaries from `develop` commit `96f9e1471bc9bd4b77a4d15ed144b8db09cedc75` ([CI run 52984950681](https://github.com/haotianh9/flippergotchi/actions/runs/52984950681), **6/6 jobs GREEN**, all 9 `vendor/` submodules uninitialized, `17/17` CI `SHA256SUMS.txt` verified, `all_artifacts_same_commit=true`) completed all four live bench qualification gates across ESP32-S3 Native USB (`COM12`, `VID:PID=303A:1001`) and Flipper Zero (`COM5`, `VID:PID=0483:5740`), resolving an ESP-IDF `v6.1.1` `libpp.a` CSI RX-descriptor underflow caught during earlier `754937c` and `0b2e31d` endurance runs.

Headline outcomes on exact CI `96f9e14` binaries:
- **Gate 2 — Strict 60-Min Passive Soak (`COM12`, Fresh Boot #1 `8bbaccaf`):** **`PASSIVE_60MIN_QUALIFIED` (`24/24` PASS, exit `0`)** — `s3_uptime_delta_s = 3,605.791 s` (`24,468 -> 3,630,259 ms`), `elapsed_s = 3,606.753 s` (skew `0.228 s`), `307` cycles, **`1,227` cross-service transitions**, `6,140` `USCHED` steps, **`3,081/3,081` commands answered (`0` unanswered)**, **`heap_int_min_floor = 75,104 B >= 60,000 B`**, **`heap_net_delta = 0 B`** (`121,172 -> 121,172 B`), `0` reboots/WDT/`rf_uncertain`/ramps/faults/drops, `tx_always_disarmed=true`, `UFAULT_SELFTEST ok=1`. The RX-descriptor bounds guard intercepted and cleanly recycled **`10`** truncated HT A-MPDU CSI killer frames (`rx_desc_drops=10` out of `308,791` total RX frames / `43,270` CSI frames).
- **Gate 3 — Strict 60-Min Mixed Soak + Live Windows BLE GATT Peer (`COM12`, Distinct Fresh Boot #2 `8e729c50`):** **`MIXED_60MIN_QUALIFIED` (`28/28` PASS, exit `0`)** — `s3_uptime_delta_s = 3,611.303 s` (`24,277 -> 3,635,580 ms`), `elapsed_s = 3,612.557 s` (skew `0.623 s`), `125` cycles, **`874` cross-service transitions**, `250` admitted low-power TX operations (`125` SoftAP `<= 8 qdBm` [`sta_joined=0`] + `125` BLE GATT `-9 dBm`, `0` SDR TX, `0` cap violations), **`121/125` real authenticated encrypted BLE GATT peer passes** (`242` W / `242` R / `242` N, `0` integrity errors on passes, `0` S3 CRC errors across `125/125` `UBLE_GATT_SRV ok=1`; `4` host-side `bleak` failures documented in §4.1), `125/125` post-TX CSI restores, **`2,261/2,261` commands answered (`0` unanswered)**, **`heap_int_min_floor = 70,304 B >= 60,000 B`**, **`heap_net_delta = 0 B`** (`116,780 -> 116,780 B`), `0` reboots/WDT/`rf_uncertain`/ramps/faults, `UFAULT_SELFTEST ok=1`, and **`9`** killer frames cleanly recycled (`rx_desc_drops=9` out of `54,633` total RX frames / `15,939` CSI frames).
- **Gate 1 — 1-Hour Continuous Segmented Observatory Soak + Concurrent UI (`COM12`, Distinct Fresh Boot #3 `4977c650`):** Ran **`3,605.478 s`** (`3,611.18 s` wall, `obs_rc=0`, `budget_stop_reason=duration_budget_reached`), `83` cycles, **`235/235` completed segments = `2,350/2,350` bursts (`0` CRC32 errors)**, separate `async_process` decode worker PID `27464` (`q_hw=1/16`, `0` lost/failed/deferred segments), **`107.45 MiB <= 512 MiB`** bounded disk (`107.82 MiB` directory total), `0` RX overflows, `0` S3 faults, same `boot_id=4977c650` (`2,977/2,977` S3 SDR leases/cleanups), **`heap_int_min = 119,596 B`**, `rf_owner=IDLE`, `tx_armed=0`, `UFAULT_SELFTEST ok=1`, and **`0` UI HTTP errors** across `60/60` endpoint polls, live session discovery/tabs, `403` path-traversal rejection, and **`60/60` bounded async `202 -> completed` cellular decode jobs (`max_workers=1`, `max_concurrent_observed=1`)**. Over the 1-hour Windows run, `8/2,977` (`0.269%`) SDR captures hit transient USB-JTAG aborts (`6` `tx_write_err` + `2` truncated payloads); all `8/8` recovered fail-closed to `IDLE`/`armed=0` with `0` corrupted persisted bursts (§5.2). An earlier attempt hit a Windows `os.replace()` concurrent-reader `PermissionError` at `1,174.35 s`, resolved in host-only `analysis/observatory_pipeline.py` with zero firmware changes (§5.1).
- **Gate 4 — Live `rx_only` Fail-Closed Regression + Verified Rollback & `COM5` FAP Sync:** Exact CI `96f9e14` `rx_only` (`831,792 B`, SHA-256 `b8c8599d...`) flashed `3/3` in `11.49 s` (`boot_id=465a4cd8`), passed `test_rc1_tx_suite.py --direct-port COM12 --profile rx_only --require-fault-selftest` **`6/6` PASS** (`UTX_STATUS build_enabled=0 reason=build_disabled deny_count=1`) and Native USB `s3_iq_capture.py --bursts 5` **`5/5` CRC32 PASS** (`heap_int_min=93,488 B`). Verified rollback to `public_unified` (`1,025,264 B`, SHA-256 `cfd08a0d...`) flashed `3/3` in `12.94 s` (`boot_id=30210223`), passed `5/5` IQ8 CRC32 (`heap_int_min=119,596 B`), `UFAULT_SELFTEST ok=1`, and restored `owner=IDLE`, `tx_armed=0`, `rf_uncertain=0`. Matching `public_release` FAP (`156,528 B`, SHA-256 `8696d862...`, MD5 `f63e50350c26f6095546a0a53bda2119`) deployed to Flipper `COM5` SD and verified `size_ok=True, md5_ok=True`.
- **Single-Candidate Bundle Staging (`C:\fg\v1_0_0_alpha_2_candidate\`):** Assembled all 8 `v1.0.0-alpha.2` candidate files from exact CI `96f9e14` artifacts (`7/7` top-level `SHA256SUMS.txt`, `4/4` inner S3 ZIP `SHA256SUMS.txt`, verbatim `examples/rc1_sample_session` reproduction, and validated `sbom_rc1.spdx.json` with `39` packages / `59` relationships).

> **Evidence, calibration, and privacy boundary:** All raw `.iq8` captures, endurance JSONL logs, CI downloads, and staged release bundles stay outside Git under `C:\fg\alpha2_candidate_ci_v3\`, `C:\fg\alpha2_qual_runs\`, `C:\fg\alpha2_qual_runs_v2\`, `C:\fg\alpha2_qual_runs_v3\`, and `C:\fg\v1_0_0_alpha_2_candidate\`. Zero real SSIDs, passphrases, hardware MACs, private LAN IPs, Flipper serial names, or personal user paths appear in this report. Wi-Fi SoftAP ran at nominal `tx_pwr_qdbm=8` (`2.0 dBm`) and BLE GATT Server at nominal `-9 dBm` (`sdr_calibrated=0`, driver readback only). Remaining physical/field and owner governance gates before merging to `master` or tagging `v1.0.0-alpha.2` are listed in §7.

---

## 1. Exact Frozen CI Binary Baseline (`96f9e14` / CI Run `52984950681`)

All four live qualification gates executed on the exact unmodified binaries produced by [CI run 52984950681](https://github.com/haotianh9/flippergotchi/actions/runs/52984950681) on `develop` commit `96f9e1471bc9bd4b77a4d15ed144b8db09cedc75` (**6/6 jobs `success`**, `vendor_submodules_uninitialized=true`, `17/17` CI `SHA256SUMS.txt` verified across all 5 uploaded CI artifacts, `all_artifacts_same_commit=true`):

| Artifact (`96f9e14` / CI `52984950681`) | Size | SHA-256 | Key Identity / Guard / Linker Facts |
| --- | ---: | --- | --- |
| `s3/public_unified/Firmware.bin` | `1,025,264 B` | `cfd08a0dc9fc5d2b2dae42ce4628049d4e6b13b9dbadd8c2fcbb8c24d2164f7a` | `unified-rc1-2`, `no_tx: PASS [PUBLIC_UNIFIED]`, boots `DISARMED`, `sdr_tx=0`; `_iram_end=0x40388400` (`97,280 B`), `_data_end=0x3fc9dd86` (`74,362 B`), `_bss_end=0x3fca28e0` (`55,072 B`) |
| `s3/public_unified/bootloader.bin` | `18,832 B` | `8499ccc055801cbafaef4b5c0619af41aea1699bfb3675ac2f8520c3246bea61` | Offset `0x0` (ESP-IDF `v6.1.1`) |
| `s3/public_unified/partitions.bin` | `3,072 B` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | Offset `0x8000` (tracked `partitions.csv`) |
| `s3/rx_only/Firmware.bin` | `831,792 B` | `b8c8599d0b56338cbfcff427092bcaa54e3936d2213ea5537d75a30ee4025d1a` | `unified-rc1-2`, `no_tx: PASS [RX_ONLY]` (`0` TX symbols); `_iram_end=0x40388400` (`97,280 B`), `_data_end=0x3fc9dd62` (`74,398 B`), `_bss_end=0x3fca2460` (`56,224 B`) |
| `s3/rx_only/bootloader.bin` | `18,832 B` | `8499ccc055801cbafaef4b5c0619af41aea1699bfb3675ac2f8520c3246bea61` | Offset `0x0` (ESP-IDF `v6.1.1`) |
| `fap/flippergotchi.fap` (`public_release`) | `156,528 B` | `8696d862c18b4a1849d093d3bbca8ab2aa259f834f0e2c360bca880c47dd4923` | `f7`, SDK `1.4.3`, API `87.1`, `ufbt 0.2.6`; MD5 `f63e50350c26f6095546a0a53bda2119` verified on `COM5` SD |
| `fap/flippergotchi.fap` (`dev`, CI parity only) | `175,340 B` | `34849308a953d2d86ea2658f65ca78dde6945b1eae4082f8517988d7db437b34` | Built in CI for parity only; excluded from public release staging |

---

## 2. Pre-Qualification Silicon Defect Caught & Fixed (`754937c` -> `0b2e31d` -> `96f9e14`)

Strict fail-closed Gate 2 endurance testing on `develop` caught a genuine ESP-IDF `v6.1.1` Wi-Fi driver memory-corruption bug before candidate freeze:

| Iteration & CI Commit | Failure Observed on `COM12` | Root Cause & Permanent Fix |
| --- | --- | --- |
| **Attempt 1 (`754937c`, CI `52932159102`)** (`C:\fg\alpha2_qual_runs\`) | Gate 1 ran `3,604.54 s` (`241/241` segments, `2,410` bursts, `0` CRC errors, `3/3,128` transient `80 ms` USB-JTAG `tx_write_err`). Gate 2 failed at `1,228.472 s` (`s3_uptime_delta_s=1,216.407 s`, `105` cycles, `1,050` cmds, `boot_id=c32938c2`) with `boot_reason=WDT`, `prev_fault_svc=wifi_csi`, `prev_fault_stage=wifi_run`, `prev_fault_uptime_ms=1247168`, `prev_fault_lease=2520`. | Hardened `ucsi_diag_cb`/`fc_csi_pkt_cb` to `IRAM_ATTR` 32-bit integer-only with `portENTER_CRITICAL_ISR` + atomic `inflight` drain, added 5 CSI RTC micro-stages (`csi_open/start/dwell/stop/close`), and upgraded `USB_JTAG` writes/flushes to `80 ms`-sliced `400 ms` bounded loops (`0b2e31d`). |
| **Attempt 2 (`0b2e31d`, CI `52955248442`)** (`C:\fg\alpha2_qual_runs_v2\`) | Gate 2 failed at `736.381 s` (`s3_uptime_delta_s=731.592 s`, `63` cycles, `629` cmds, `boot_id=ab3b811a`) with `boot_reason=WDT`, `prev_fault_svc=wifi_csi`, **`prev_fault_stage=csi_dwell`**, `prev_fault_uptime_ms=784298`, `prev_fault_lease=1492` (`996 ms` into `1,200 ms` dwell, proving teardown was not the cause). | Added zero-DRAM `RTC_NOINIT` panic/reset telemetry (`-Wl,--wrap=esp_panic_handler`, `rom_rst0/1`, `UPANIC`). Live repro captured `rom_rst0=0x10` (`RESET_REASON_SYS_RTC_WDT`), `exccause=0x1d` (`StoreProhibited`), `vaddr=0xfffffec0`, wiped `wifi` TCB, and interrupted `task_pc=0x40056f5e` (ROM `memcpy`) called from `libpp.a:wDev_IndicateFrame+0xf1` (`0x420b74ad`). |
| **Root-Cause Fix (`96f9e14`, CI `52984950681`)** (`C:\fg\alpha2_qual_runs_v3\`) | ESP-IDF `v6.1.1` `libpp.a` `wDev_IndicateFrame` computes unchecked unsigned `(first_desc->length - 44) - csi_len`; when an HT A-MPDU CSI RX descriptor arrives with `first_len < 44 + csi_len` (e.g., `152 < 300`), `memcpy` underflows to `0xFFFFFFxx` and wipes DRAM heap through the `wifi` TCB. | Installed `-Wl,--wrap=wdev_funcs_init` bounds guard (`fg_guarded_process_rx_suc_data` in `components/wifi_rx/wifi_rx.c`) validating `first_len >= (csi_len ? 48+csi_len : 44)` and descriptor bounds before dispatching to `libpp.a`, recycling malformed descriptors cleanly via `wDev_DiscardFrame(rx_desc_end, cnt)` and exposing `rx_desc_drops` in `UINFO`/`UPANIC`. Zero watchdogs disabled. |

During the final `96f9e14` 2-hour endurance pair (Gates 2 and 3), the descriptor guard intercepted **`19` live killer frames** (`10` passive + `9` mixed) with `0` crashes, `0` faults, and `0 B` steady-state heap drift.

---

## 3. Binary Deployment & Hardware Identity Verification (`COM5` + `COM12`)

- **Flipper Zero (`COM5`, `step1_fap_com5.json`, `rollback_probe.json`):** Uploaded exact CI `96f9e14` `public_release` FAP (`156,528 B`, SHA-256 `8696d862...`) to `/ext/apps/GPIO/flippergotchi.fap`. Verified `storage stat` = `File, size: 156528b` (`size_ok=True`) and `storage md5` = `f63e50350c26f6095546a0a53bda2119` (`md5_ok=True`). Flipper remained idle at Desktop across the campaign (`Uptime: 70h35m26s -> 74h7m6s`, `0` reboots, final `Free heap size: 134,280 B`).
- **ESP32-S3 (`COM12`, `step1_s3_public_unified_probe.json`):** Flashed exact CI `96f9e14` `public_unified` (`bootloader.bin` `0x0`, `partitions.bin` `0x8000`, `Firmware.bin` `0x10000`, `1,025,264 B`) via `esptool v5.2.0` at `460800` baud in **`13.27 s`** with **`3/3 Hash of data verified.`**. Live fresh boot #1 (`boot_id=8bbaccaf`, `uptime_ms=5,193`, `rom_rst0=0x15`, `console=usb_jtag`, `iq_tx=usb_jtag`) confirmed `owner=IDLE`, `tx_armed=0`, `rf_uncertain=0`, `heap_int_free=121,784 B`, `heap_int_min=121,696 B`, `bss_margin=55,072 B`, `guard_ok=1`, and `UFAULT_SELFTEST ok=1`.

---

## 4. Gates 2 & 3 — Strict Fresh-Boot 60-Min Passive & Mixed Endurance Soaks (`COM12`)

Both 60-minute endurance soaks ran on **distinct fresh S3 boots** (`uptime_ms_start < 25,000 ms`) with exact CI `96f9e14` `public_unified` over reset-safe direct Native USB (`tools/run_rc1_endurance.py --direct-port COM12 --duration-s 3600 --min-transitions 100`), preserving all unrelaxed RC3/TX-E floors (`>= 3,600.0 s` S3 uptime, `>= 100` cross-service transitions, `>= 60,000 B` internal heap floor, `0` unanswered commands):

| Strict Gate Metric | Gate 2 — 60-Min PASSIVE (`gate2_passive_60min`) | Gate 3 — 60-Min MIXED + `--ble-peer` (`gate3_mixed_60min`) |
| --- | --- | --- |
| Qualification verdict & score | **`PASSIVE_60MIN_QUALIFIED` (`24 / 24` PASS, exit `0`)** | **`MIXED_60MIN_QUALIFIED` (`28 / 28` PASS, exit `0`)** |
| Distinct fresh `boot_id` / `boot_reason` / `rom_rst0` | `8bbaccaf` / `USB` / `0x15` | `8e729c50` / `USB` / `0x15` (distinct fresh boot) |
| `uptime_ms_start -> uptime_ms_end` | `24,468 -> 3,630,259 ms` | `24,277 -> 3,635,580 ms` |
| Measured S3 uptime (`s3_uptime_delta_s`) | **`3,605.791 s`** (`>= 3,600.0 s`) | **`3,611.303 s`** (`>= 3,600.0 s`) |
| Host monotonic `elapsed_s` / max clock skew | `3,606.753 s` / `0.228 s` | `3,612.557 s` / `0.623 s` |
| Cycles / valid ops / cross-service transitions | `307` / `1,228` / **`1,227`** (`>= 100`) | `125` / `875` / **`874`** (`>= 100`) |
| `USCHED` steps / observation records | `6,140` / `1,535` | `0` (mixed cycle) / `625` |
| Commands answered / unanswered / final probes | **`3,081 / 3,081`** (`0` unanswered, `True`) | **`2,261 / 2,261`** (`0` unanswered, `True`) |
| Admitted TX ops / nominal power readback | `0` (`tx_always_disarmed=True`) | `250` (`125` SoftAP `<= 8 qdBm` + `125` BLE GATT `-9 dBm`, `0` SDR TX, `0` cap violations) |
| Real OTA peer exchanges & post-TX CSI restores | N/A (passive) | **`121 / 125` real BLE GATT peer PASS** (`242` W / `242` R / `242` N, `0` S3 CRC err across `125/125` `UBLE_GATT_SRV ok=1`; SoftAP `sta_joined=0`); **`125 / 125`** post-TX CSI restores |
| Internal heap baseline -> end (`heap_net_delta`) | **`121,172 -> 121,172 B` (`0 B` delta)** | **`116,780 -> 116,780 B` (`0 B` delta)** |
| Internal heap floor (`>= 60,000 B`) / largest min | **`75,104 B`** (`+15,104 B`) / `53,248 B` | **`70,304 B`** (`+10,304 B`) / `43,008 B` |
| Stack HWM min / BSS margin / IRAM margin | `1,992 B` / `55,072 B` / `97,280 B` | `1,992 B` / `55,072 B` / `97,280 B` |
| Reboots / WDT / `rf_uncertain` / faults / teardown faults | **`0` / `0` / `0` / `0` / `0`** | **`0` / `0` / `0` / `0` / `0`** |
| CSI ramps / obs drops / UART drops / parser errors | **`0` / `0` / `0` / `0`** | **`0` / `0` / `0` / `0`** |
| Truncated CSI killer frames cleanly dropped (`UPANIC`) | **`rx_desc_drops = 10`** (`308,791` RX / `43,270` CSI) | **`rx_desc_drops = 9`** (`54,633` RX / `15,939` CSI) |
| Final `rf_owner` / `tx_armed` / post-soak `UFAULT_SELFTEST` | `IDLE` / `0` / **`ok=1`** | `IDLE` / `0` / **`ok=1`** |
| Offline raw JSONL SHA-256 | `50e6c22d5eceebe7e05d6a2f9dccdba4f39b37e77ca7fc697dd9fe99e97748fa` | `44243d39dbdde82e7bcf91a8088d280e1de4756f98ecaa25887a0ee4ed24b18b` |

### 4.1 Gate 3 Host-Side BLE Peer Non-Pass Accounting (`4 / 125`)

All `125 / 125` S3 `UBLE_GATT_SRV` invocations returned `ok=1, crc_err=0` with `125 / 125` unauthenticated Read/Write `ATT 0x05` rejections and clean `IDLE` teardown. Four cycles recorded host `bleak` `BLE_PEER_CHECK status=FAIL`:
- `seq=508` (`667.612 s`), `seq=2294` (`3,423.853 s`), and `seq=2313` (`3,479.595 s`): unauthenticated Read/Write rejection succeeded (`unauth_read_rej=1, unauth_write_rej=1`), then the Windows host missed the post-unauth reconnection scan (`connected=0, integrity_errors=0`) while S3 restored cleanly.
- `seq=1762` (`2,551.418 s`): host reconnected (`connected=1, auth=1`) but encountered a transient Windows GATT characteristic exchange error (`writes=0, reads=0, notifies=0, integrity_errors=2, clean_disconnect=1`) while S3 recorded `ok=1, crc_err=0` and restored cleanly.

---

## 5. Gate 1 — 1-Hour Continuous Segmented Observatory Soak + Concurrent UI (`COM12`)

### 5.1 Host Windows Atomic-Write Fix (Attempt 1 -> Full 1-Hour Run)

The first `96f9e14` Gate 1 attempt (`boot_id=edf50e74`, archived intact under `C:\fg\alpha2_qual_runs_v3\gate1_observatory_1h_attempt1_winerr5\`) ran cleanly on S3 for `1,174.35 s` (`67` completed segments, `670` bursts, `841/841` S3 SDR leases, `heap_int_min=119,596 B`, `0` UI HTTP errors) before `analysis/observatory_pipeline.py` raised `PermissionError: [WinError 5] Access is denied` on `os.replace()` for `observatory_summary.json` while the concurrent UI server held a read handle longer than the original `60 ms` (`4`-attempt) retry loop. Widening the host-only `_replace_with_retry()` window in [`analysis/observatory_pipeline.py`](../../analysis/observatory_pipeline.py) to `30` attempts (`~3.5 s` capped backoff) with a unit test in [`tests/test_auto_radio_observatory.py`](../../tests/test_auto_radio_observatory.py) (zero firmware edits) eliminated the error completely across the subsequent full 1-hour run.

### 5.2 Full 1-Hour Segmented Observatory + Concurrent UI Results (`boot_id=4977c650`)

[`tools/auto_radio_observatory.py`](../../tools/auto_radio_observatory.py) (`--source live --port COM12 --transport usb_jtag --decode-mode async_process --phase-mode jitter --jitter-min-ms 1 --jitter-max-ms 20 --band eu_band1 --bursts 10 --segment-bursts 10 --duration-s 3600 --max-disk-mb 512`) ran concurrently with [`tools/radio_observatory_ui.py`](../../tools/radio_observatory_ui.py) on loopback `127.0.0.1` and a 60-second periodic HTTP polling + async job client (`C:\fg\alpha2_qual_runs_v3\gate1_observatory_1h\gate1_summary.json`):

| Verification Criterion | Measured 1-Hour Result (`boot_id=4977c650`) | Verdict |
| --- | --- | :---: |
| Wall / acquisition duration & clean stop | `3,605.478 s` acquisition (`3,611.18 s` wall incl. worker drain), `obs_rc=0`, `budget_stop_reason=duration_budget_reached` | **PASS** |
| Cycles, bursts & persisted burst CRC integrity | `83` cycles, **`2,350 / 2,350` persisted bursts IEEE CRC32 PASS (`0` CRC errors)**, `eta_capture_overall=0.003740`, `2,259` FFT spur notches (max `123.52 dB`), honest `0/2,350` indoor LTE/NR detections (`no_decode_bursts=2,350`) | **PASS** |
| Segmented storage & decoupled worker isolation | **`235 / 235` segments completed** (`seg_0001..seg_0235`, clean `segments_index.json`), separate `async_process` worker PID `27464`, `decode_queue_high_water=1/16`, `0` pending/deferred/failed/lost segments | **PASS** |
| Bounded disk budget (`<= 512 MiB`) | **`107.4465 MiB`** indexed bundle (`112,665,791 B`; `107.819 MiB` directory total) `<= 512.0 MiB` | **PASS** |
| S3 device stability, memory & restoration | Same unbroken `boot_id=4977c650` (`uptime_ms=3,661,904`), **`2,977 / 2,977` S3 SDR leases/cleanups**, `0` RX overflows (`uart_overflows=0`), `0` S3 faults/teardown faults, **`heap_int_min=119,596 B`** (`+59,596 B` margin), `heap_int_free=121,608 B`, `rf_owner=IDLE`, `tx_armed=0`, `rf_uncertain=0`, `UFAULT_SELFTEST ok=1` | **PASS** |
| Concurrent UI polling & bounded async queue | **`0` HTTP errors** across `60/60` `/api/health`, `60/60` `/api/live/status`, `60/60` `/api/sessions`, `60/60` `/api/jobs`, live `obs-run_live` discovery + `2/2` `/overview`, `/spectrum`, `/waterfall`, `GET /cellular`, `403` path-traversal rejection, and **`60/60` bounded async `202 -> completed` cellular decode jobs** (`max_workers=1`, `max_concurrent_observed=1`, `high_water_pending=1`, `0` failed, `0` `429`) | **PASS** |
| Transient Windows USB-JTAG capture aborts | **`8 / 2,977` (`0.269%`)** SDR captures aborted (`6` `tx_write_err` + `2` truncated payloads at `11,776/32,760 B` and `16,384/32,760 B`) during transient Windows host USB stalls exceeding the `400 ms` write slice budget; **all `8/8` recovered fail-closed (`revert_baud_and_recover_idle` -> `rf_owner=IDLE, armed=0, baud=115200`), `0` corrupt bursts persisted, `0` segments lost** | **RECORDED (0.27% recoverable)** |

---

## 6. Gate 4 — Live `rx_only` Fail-Closed Regression & Verified Rollback (`COM12`)

- **Exact CI `96f9e14` `rx_only` (`C:\fg\alpha2_qual_runs_v3\gate4_rx_only\`):**
  - Flashed `rx_only` (`831,792 B`, SHA-256 `b8c8599d...`) via `COM12` in **`11.49 s`** with **`3/3 Hash of data verified.`** (`boot_id=465a4cd8`).
  - `UINFO`: `fw=unified-rc1-2 profile=rx_only rx_only=1 lab_tx=0 sdr_tx=0 auto_tx=0 ble=1 gatt=0 wifi_ap=0 espnow=0 console=usb_jtag iq_tx=usb_jtag`.
  - `tools/test_rc1_tx_suite.py --direct-port COM12 --profile rx_only --require-fault-selftest`: **`6 / 6` PASS** (`uinfo_rx_only`, `fault_selftest_ok`, `rf_uncertain_clear`, `rx_only_arm_rejected`, `rx_only_all_tx_rejected`, `rx_only_passive_restore`), `UTX_STATUS build_enabled=0 reason=build_disabled deny_count=1`.
  - `tools/s3_iq_capture.py --port COM12 --transport usb_jtag --freq 2140 --rate 16 --samples 16380 --bursts 5`: **`5 / 5` IEEE CRC32 PASS** (`163,800 B`, `overall_crc32=fb76c215`, `all_guard_ok=True`, `eta_capture=0.013672`, `gap_us_median=92,767 us`, `heap_int_min=93,488 B`, `owner=IDLE`, `rf_uncertain=0`).
- **Verified Rollback back to `public_unified` (`rollback_probe.json`):**
  - Re-flashed exact CI `96f9e14` `public_unified` (`1,025,264 B`, SHA-256 `cfd08a0d...`) via `COM12` in **`12.94 s`** with **`3/3 Hash of data verified.`** (`boot_id=30210223`).
  - `tools/s3_iq_capture.py --port COM12 --transport usb_jtag --freq 2140 --rate 16 --samples 16380 --bursts 5`: **`5 / 5` IEEE CRC32 PASS** (`163,800 B`, `overall_crc32=a1a09f38`, `all_guard_ok=True`, `eta_capture=0.013989`, `gap_us_median=90,415.5 us`).
  - Post-rollback live health: `profile=public_unified`, `rx_only=0`, `lab_tx=1`, `owner=IDLE`, `tx_armed=0`, `rf_uncertain=0`, `fault_count=0`, `guard_ok=1`, `heap_int_free=121,608 B`, `heap_int_min=119,596 B`, `UFAULT_SELFTEST ok=1`.

---

## 7. Staged `v1.0.0-alpha.2` Candidate Bundle & Remaining Pre-Promotion Gates

### 7.1 Staged Candidate Bundle (`C:\fg\v1_0_0_alpha_2_candidate\`, `step6_staging_verify.json`)

All 7 release assets plus `SHA256SUMS.txt` were staged outside Git from exact CI `52984950681` (`96f9e14`) artifacts and independently verified (**`7/7`** top-level `SHA256SUMS.txt`, **`4/4`** inner S3 ZIP `SHA256SUMS.txt` on both archives, verbatim `analysis/analyze_flippergotchi.py` reproduction on unpacked `flippergotchi-example-v1.0.0-alpha.2.zip`, and `generate_release_sbom.py --validate` OK across `39` packages / `59` relationships):

| Staged File (`C:\fg\v1_0_0_alpha_2_candidate\`) | Size | SHA-256 |
| --- | ---: | --- |
| `flippergotchi-v1.0.0-alpha.2.fap` | `156,528 B` | `8696d862c18b4a1849d093d3bbca8ab2aa259f834f0e2c360bca880c47dd4923` |
| `flippergotchi-s3-unified-v1.0.0-alpha.2.zip` | `726,505 B` | `27ae1b5d1a6aa1c6f7e82d5c49727b6f84bd7ada34620058455cf1eb2a439ef6` |
| `flippergotchi-s3-rx-only-v1.0.0-alpha.2.zip` | `593,389 B` | `370595aac2dbac08c5e0fe6a38fd56804646720638e60a792832ee7dbc66e4f6` |
| `flippergotchi-example-v1.0.0-alpha.2.zip` | `9,938 B` | `670b306cd59aa3f3cefc02ca6796f991dc1100d794746d7f2e01810bc4e50d4b` |
| `candidate_manifest.json` | `13,192 B` | `87f3d1db969883a5b4f3f86994132601f2bc546b3d304475b8c52f1906bc22e7` |
| `sbom_rc1.spdx.json` | `41,046 B` | `75f0f05c753233073237dd06afddb82294c31381a2a2a3a89eeb63dd7a80261d` |
| `THIRD_PARTY_NOTICES.md` | `40,841 B` | `84e270beb0ca7c95f4173680913b4d4a8ace2be357ed28429d3aee8ccea946bc` |

### 7.2 Remaining Operator, Field, and Governance Gates Before `master` Merge / `v1.0.0-alpha.2` Tag

This bench qualification closes `alpha.2` Gates **A3** (2×60-min passive & mixed soaks), **A4** (`rx_only` regression + rollback), and the single-candidate binary freeze/staging portion of **A5** (plus the 1-hour Observatory soak). The following items remain explicitly **OPEN** before merging `develop` into `master` (`b23763d`) or publishing tag `v1.0.0-alpha.2`:

| Gate | Remaining Requirement | Current Status |
| --- | --- | --- |
| **A1 (remaining wired checks)** | CH343 `UART` jack (`1A86:55D3`) `115200` + `1 Mbaud` + `UBAUD` idle revert AND Flipper 4-wire bridge reconnect (`UINFO console=uart0`, Flipper `LabStat` against `rx_only` & `public_unified`, `0` drops/errors) | **PARTIAL** (Native USB `COM12` PASS; CH343 & 4-wire Flipper harness reconnect OPEN) |
| **A2 (portable field walks)** | Physical 3D-printed enclosure fit/power stability check and `3 × 30 min` independent battery-powered Walk Surveys with physical `MARK` button events and verified framed SD exports | **OPEN** |
| **Field RF / outdoor cellular** | Outdoor EU Band 1/7 captures (`A1`/`A2`/`A5`), repeatable CRC-valid OTA LTE/NR MIB decoding, board-specific XTAL ppm calibration, and confirmatory multi-location paired scheduler field trials | **OPEN** (deferred beyond indoor bench freeze) |
| **RC6 (owner governance)** | **Git history rewrite & remote purge COMPLETED (`2026-12-31`, `0` effective leaks); outside-Git follow-up OPEN:** confirm rotation of historically exposed Wi-Fi credentials, inspect Issue `#1`/`#2` Web UI edit history, and submit GitHub Support unreachable-object purge citing `4fa3e70b1931f5fd4b69efd391a6f3a025f8631d` ([`docs/publication_privacy.md`](../../docs/publication_privacy.md)) | **PARTIAL (Git Rewrite DONE; Outside-Git Owner Actions OPEN)** |
| **RC7 (owner governance)** | Owner sign-off on Gate G1 (`52` FAP C/H files), Gate G2 (`6` `components/sdr_rx/*` files + S2 `sdr_bridge`), and FAP G4 SPDX headers ([`docs/mitnc_permissions_and_clearance_pack.md`](../../docs/mitnc_permissions_and_clearance_pack.md)); Gate G5 remains `CLEAR` | **OPEN OWNER ACTION** |

---

## 8. Post-Rewrite Commit & CI Provenance Addendum (`96f9e14` ↔ `88de856`, 2026-12-31)

All live hardware measurements recorded in §§1–7 above executed on exact pre-rewrite CI `52984950681` (`96f9e14`) binaries and remain preserved verbatim. On `2026-12-31`, the owner-approved RC6 multi-branch Git history rewrite ([`docs/publication_privacy.md`](../../docs/publication_privacy.md)) remapped `96f9e14` to `3fdd463` on rewritten `develop` (`58e9bcd10b7c` → RC6 closure commit `88de8566f124498051378928d576da6d023c9fdd`) with **`0` files changed (`0 B` diff)** under `firmware/` (`git diff --stat 3fdd463..88de856 -- firmware/`).

Freshly downloaded post-rewrite [CI run 53026867577](https://github.com/haotianh9/flippergotchi/actions/runs/53026867577) artifacts (`C:\fg\alpha2_post_rewrite_ci\`, `6/6` jobs `success`, `vendor_submodules_uninitialized=true`, `all_artifacts_same_commit=true`) match the hardware-qualified `96f9e14` binaries (`C:\fg\alpha2_candidate_ci_v3\`) in byte length, `sdkconfig_sha256`, `config_fingerprint_sha256`, and all linker margins (`_iram_end`, `_data_end`, `_bss_end`), differing solely in embedded build metadata:

| Artifact | Size | Pre-Rewrite `96f9e14` (`CI 52984950681`) | Post-Rewrite `88de856` (`CI 53026867577`) | Verified Difference |
| --- | ---: | --- | --- | --- |
| `s3/public_unified/Firmware.bin` | `1,025,264 B` | `cfd08a0dc9fc5d2b2dae42ce4628049d4e6b13b9dbadd8c2fcbb8c24d2164f7a` | `55e0f83e01193c14304cc785b65df1526ea87fd7308d6eb30b8965cff416c4f2` | `77 B` metadata-only (`esp_app_desc_t` git SHA `96f9e14`→`88de856`, build time `14:52:02`→`19:41:36`, 32 B `app_elf_sha256`, 33 B trailing XOR+SHA-256); `0` code/data bytes changed |
| `s3/public_unified/bootloader.bin` | `18,832 B` | `8499ccc055801cbafaef4b5c0619af41aea1699bfb3675ac2f8520c3246bea61` | `dc69525a4040fcfac59ce4a80c62413d6658a4168463f7b3d3a2a586378767d3` | `35 B` metadata-only (build time + 33 B trailing XOR+SHA-256) |
| `s3/public_unified/partitions.bin` | `3,072 B` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | `0 B` (bit-for-bit identical) |
| `s3/rx_only/Firmware.bin` | `831,792 B` | `b8c8599d0b56338cbfcff427092bcaa54e3936d2213ea5537d75a30ee4025d1a` | `4d969b574976622de8f105b35fcdf9607afcbd52563e5e8dc5baedbe674eb658` | `76 B` metadata-only (`esp_app_desc_t` git SHA, build time `14:51:59`→`19:41:15`, 32 B `app_elf_sha256`, 33 B trailing XOR+SHA-256); `0` code/data bytes changed |
| `s3/rx_only/bootloader.bin` | `18,832 B` | `8499ccc055801cbafaef4b5c0619af41aea1699bfb3675ac2f8520c3246bea61` | `1560945ce0b6a03b84c4d774f9c1ab0b4cc29d50b69a4240114fc71161ac764e` | `37 B` metadata-only (build time + 33 B trailing XOR+SHA-256) |
| `s3/rx_only/partitions.bin` | `3,072 B` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | `0 B` (bit-for-bit identical) |
| `fap/flippergotchi.fap` (`public_release`) | `156,528 B` | `8696d862c18b4a1849d093d3bbca8ab2aa259f834f0e2c360bca880c47dd4923` | `c2583a126fb8ff696b1559f5e624500f8559008aff084d7dccc1f21c53661ffd` | `9 B` metadata-only (`__TIME__` `14:50:05`→`19:39:29` + 4 B `.gnu_debuglink` CRC32); `0` machine-code bytes changed |

Because `firmware/**` is unchanged (`0 B` diff) and all executable segments are bit-identical, the `96f9e14` live bench qualification evidence carries directly to post-rewrite `88de856` (`CI 53026867577`).
