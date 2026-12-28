# M26 / `unified-rc1-2` Live Hardware Qualification Report (2026-12-28)

**Status:** **EXACT-CI `unified-rc1-2` (`68c1bd6`, CI `52259810259` 6/6 GREEN) HARDWARE-QUALIFIED ACROSS BOTH STRICT 60-MIN PASSIVE (`24/24`) & 60-MIN MIXED `--ble-peer` (`28/28`) ENDURANCE SOAKS, WI-FI STA `10/10`, BLE SERVER `9/10` + `149/150` MIXED, `UFAULT_SELFTEST`, R7/R9 `14/14`, CI-FAP `11/11`, AND LIVE `rx_only` `6/6` + VERIFIED ROLLBACK — PRIVATE STAGING UPDATED; RC6/RC7/RC9 & INSTRUMENT/PEER GATES REMAIN OPEN; REPOSITORY REMAINS `PRIVATE`**

- **Exact CI binary baseline (zero firmware/FAP edits after CI build):** GitHub Actions [CI run 52259810259](https://github.com/haotianh9/flippergotchi/actions/runs/52259810259) on `master` commit `68c1bd6b40246df843b569f99b508a8762a2a9f5` (**6/6 jobs GREEN**, `406/406` unit tests, `vendor/` uninitialized, `Gate G5: CLEAR`, `17/17` CI `SHA256SUMS.txt` verified):
  - **S3 `public_unified` (`Firmware.bin`):** `1,007,440 B` (`76%` app free), SHA-256 `f0b3f9f629569df44245a1c115735e0ba07fd14e3c07ecd71067899c0d24c0e0`, `no_tx: PASS [PUBLIC_UNIFIED]`, boots `DISARMED`, `_iram_end=0x40387d00` (`99,072 B` margin), `_data_end=0x3fc9d656` (`76,202 B`), `_bss_end=0x3fca2070` (`57,232 B`).
  - **S3 `rx_only` (`Firmware.bin`):** `813,840 B` (`80%` app free), SHA-256 `dac6954a8135b42274f9ff0f2432b47683c07905ba528548aa9ef3ae10493ac5`, `no_tx: PASS [RX_ONLY]` (`0` TX symbols), `_iram_end=0x40387d00` (`99,072 B`), `_data_end=0x3fc9d632` (`76,238 B`), `_bss_end=0x3fca1bf0` (`58,384 B`).
  - **Flipper `public_release` FAP (`flippergotchi.fap`):** `157,860 B`, SHA-256 `3e175ff9fba6001d30dc2e02cdac9638549da15ca4f98d12b2d7b5fde8d2757b`, MD5 `e674c77c...` (`f7`, SDK `1.4.3`, API `87.1`, verified `size_ok=True, md5_ok=True` on Flipper SD).
- **M25 53.6-min hang resolved & proven across TWO strict fresh-boot 60-min wall-clock + device-uptime endurance soaks (RC3 / TX-E):**
  - **Phase 3A — Fresh-Boot Strict 60-Min PASSIVE (`boot_id=3c3db584`):** **`PASSIVE_60MIN_QUALIFIED` (`24/24` PASS, exit `0`)** — `s3_uptime_delta_s = 3,613.356 s` (`12,370 → 3,625,726 ms`), `elapsed_s = 3,614.247 s` (UTC wall `3,614.118 s`, skew `0.09 s`), `308` cycles, **`1,231` cross-service transitions**, `6,160` `USCHED` steps, **`3,091/3,091` cmds answered** (`unanswered=0`, `final_probe_answered=True`), **`heap_int_min_floor = 80,380 B >= 60,000 B`**, **`heap_net_delta = 0 B`** (`126,440 → 126,440 B`), `0` reboots/ramps/faults/drops, `tx_always_disarmed=True`, `no_watchdog_resets=True`, `rf_uncertain_never_set=True`.
  - **Phase 3B — Fresh-Boot Strict 60-Min MIXED with `--ble-peer` (`boot_id=fbe7b600`):** **`MIXED_60MIN_QUALIFIED` (`28/28` PASS, exit `0`)** — `s3_uptime_delta_s = 3,609.633 s` (`12,426 → 3,622,059 ms`), `elapsed_s = 3,610.570 s` (UTC wall `3,610.396 s`, skew `0.10 s`), `150` cycles, **`1,049` cross-service transitions**, `300` admitted low-power TX ops (`150` SoftAP `<=8 qdBm` + `150` BLE GATT `-9 dBm`, `0` SDR TX), **`149/150` real authenticated encrypted BLE GATT peer passes** (`298` W / `298` R / `298` N, `0` CRC errors), `150/150` post-TX CSI restores, **`2,711/2,711` cmds answered** (`unanswered=0`, `final_probe_answered=True`), **`heap_int_min_floor = 75,584 B >= 60,000 B`**, **`heap_net_delta = 0 B`** (`122,036 → 122,036 B`), `0` reboots/ramps/faults/drops, `rf_owner_final=IDLE`, `final_tx_armed=0`.
- **Functional & Communication Qualification on `68c1bd6` (Phases 0–2 & 4):**
  - **Phase 2A TX Suite:** **`14/15` PASS** (`UFAULT_SELFTEST ok=1` all 7 sub-checks, all TX-A/B/C/D/F negative checks, real BLE Server `tx_d_ble_gatt_bidi: PASS`, post-TX `UCSI ramp_detected=0`). Single failure in unmodified host script (`ble_gatt_client_peer_bidi`) traced to a Win11 async `GattServiceProvider.advertisement_status` `ABORTED → STARTED` (~50–150 ms) race in [`tools/ble_gatt_peer_test.py`](../../tools/ble_gatt_peer_test.py) (fixed & regression-tested after qualification with zero firmware edits).
  - **Phase 2B TX-C Real Wi-Fi STA (`10×`):** **`10/10` PASS** (`5/5` UDP + `5/5` TCP, `30/30` IEEE CRC32 packets, `crc_err=0`, `tx_pwr_qdbm=8`, `10/10` post-TX `UCSI ramp_detected=0`, `heap_int_min_floor = 75,468 B`, `0` timeouts — closing M25's isolated TCP connect timeout).
  - **Phase 2C TX-D Real BLE Server (`10×`):** **`9/10` PASS** (Trials 1–9 strict PASS: `9/9` unauth `ATT 0x05`, `27` W / `27` R / `27` N, `0` CRC errors, RTT `58.116–360.702 ms`, `10/10` silence + CSI restore, `heap_int_min_floor = 75,176 B`; Trial 10 S3 advertised/restored cleanly `ok=1, conn=0, err=0`, host `bleak` missed scan window; complemented by `149/150` mixed-soak passes).
  - **Phase 2D TX-D BLE Client (`UBLE_GATT_CLI svc=1`):** **`0/1` full encrypted echo** — with async-fixed WinRT peripheral harness (`STARTED`), S3 CI firmware proved RC1-2 128-bit UUID LTV RPA **`discovered=1`** and **`connected=1`** (`ble_pwr_dbm=-9`, clean `UCSI ramp_detected=0` restore), stopping at `authenticated=0 step=auth_fail stop_reason=auth_reject err=259` due to Win11 unpackaged Win32 `GattServiceProvider` rejecting unbonded `ENCRYPTION_REQUIRED` pairing without OS interactive consent.
  - **Phase 2E Regressions & CI-FAP:** R7 `--cell --lab-tx` **`14/14` PASS**, R9 `--require-cell-e2e` **`14/14` PASS**; all `11` Flipper CI-FAP actions/exclusions clean (`0` drops, `0` parser errors, `0` reboots; exact Flipper CLI heap: `idle_before=142,632 B`, `running_csipsum=39,432 B`, `idle_after=25,816 B`; `Deauth` & `SDRTx` rejected fail-closed).
  - **Phase 4 Live `rx_only` + Verified Rollback:** CI `rx_only` (`dac6954a...`) flashed `3/3` (`48.28 s`), `test_rc1_tx_suite.py --profile rx_only --require-fault-selftest` **`6/6` PASS**, all `7` TX commands fail-closed `build_disabled err=262`, `UTX_ARM` rejected `err=262`, native passive `UCSI`/`UBLE`/`USDR` `ok=1`, Flipper `LabStat` logged `PROFILE:rx_only LAB_TX:0`; verified rollback to CI `public_unified` (`f0b3f9f6...`, `3/3`, `53.95 s`, live `boot_id=802dfb84`, `armed=0`, `rf_uncertain=0`, `bss_margin=57,232`).

> **Privacy & integrity note:** Raw hardware run logs and private backups stay strictly outside Git (`C:\fg\rc1_2_hw_runs\`, `C:\fg\rc1_2_ci_artifacts\`, `C:\fg\rc1_2_release_assets\`, `C:\fg\backups\`). Zero private SSIDs, passphrases, hardware MAC/BSSIDs, LAN IPs, Flipper device names, personal emails, or workstation user paths appear in this report (raw `s3_flash.cmd` paths in offline `phase1_flash.json` are excluded). Wi-Fi STA/SoftAP ran at minimum nominal power (`tx_pwr_qdbm=8`, `2.0 dBm`); BLE GATT/Adv ran at nominal `-9 dBm`; `sdr_calibrated=0` (driver readback only, not externally calibrated RF power).

---

## 1. Exact CI Build Baseline (`68c1bd6` / CI Run `52259810259`)

Milestone 26 integrated the RC1-2 reliability hardening (`app_main` TWDT subscription, RTC NOINIT fault diagnostics, fail-closed `rf_uncertain` lockout + `UFAULT_SELFTEST`, bounded NimBLE/Wi-Fi teardown, `UBLE_GATT_CLI svc=1` 128-bit UUID LTV RPA scan-and-connect, Wi-Fi TCP connect retry), the strict `3,600 s` device-uptime + observation-completeness endurance grader, and MITNC Gate G5 host-tool decoupling (`0/95` `.py` Flipper SDK imports) onto `master` at commit `68c1bd6b40246df843b569f99b508a8762a2a9f5` without modifying `LICENSE` (`LicenseRef-MITNC-1.0`).

All **6 / 6 jobs** in [CI run 52259810259](https://github.com/haotianh9/flippergotchi/actions/runs/52259810259) passed cleanly with `vendor/` uninitialized and `17/17` CI `SHA256SUMS.txt` verified:

| Artifact (`68c1bd6` / CI `52259810259`) | Size | SHA-256 | Key Guard / Linker / Identity Facts |
| --- | ---: | --- | --- |
| `s3/public_unified/Firmware.bin` | `1,007,440 B` (`76%` free) | `f0b3f9f629569df44245a1c115735e0ba07fd14e3c07ecd71067899c0d24c0e0` | `no_tx: PASS [PUBLIC_UNIFIED]`, boots `DISARMED`, `sdr_tx=0`; `_iram_end=0x40387d00` (`99,072 B`), `_data_end=0x3fc9d656` (`76,202 B`), `_bss_end=0x3fca2070` (`57,232 B`) |
| `s3/public_unified/bootloader.bin` | `18,832 B` | `a9a6557e8d2cefcd61b2931b0ade13de3f237525b777713c4ada338a42f015d2` | Offset `0x0` (ESP-IDF `v6.1.1`) |
| `s3/public_unified/partitions.bin` | `3,072 B` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | Offset `0x8000` (from tracked `partitions.csv` `d79b8f59eb2c...`) |
| `s3/public_unified/manifest.json` | `4,963 B` | `e64b220007a0970e92cb4d974853f4b983bb0b1684fda72d0bdb8ec4b2b8d765` | `firmware_version=unified-rc1-2`, `all_artifacts_same_commit=true` |
| `s3/rx_only/Firmware.bin` | `813,840 B` (`80%` free) | `dac6954a8135b42274f9ff0f2432b47683c07905ba528548aa9ef3ae10493ac5` | `no_tx: PASS [RX_ONLY]`, `0` TX symbols; `_iram_end=0x40387d00` (`99,072 B`), `_data_end=0x3fc9d632` (`76,238 B`), `_bss_end=0x3fca1bf0` (`58,384 B`) |
| `s3/rx_only/bootloader.bin` | `18,832 B` | `ec95a5ef9c0d3cef0aefe7fe6dbc8afb78957eeb5bd8979e21c2a94a13530d18` | Offset `0x0` (ESP-IDF `v6.1.1`) |
| `s3/rx_only/manifest.json` | `4,622 B` | `f6e93b77e17fdcee949e490c316f261908c5f96e88a4c87c1adcf6d5a2fb4e04` | `firmware_version=unified-rc1-2`, `tx_compiled=false` |
| `fap/flippergotchi.fap` (`public_release`) | `157,860 B` | `3e175ff9fba6001d30dc2e02cdac9638549da15ca4f98d12b2d7b5fde8d2757b` | `f7`, SDK `1.4.3`, API `87.1`, `ufbt 0.2.6`; MD5 `e674c77c...` verified on Flipper SD |
| `fap/flippergotchi.fap` (`dev`, CI only) | `171,588 B` | `60418572eda21c1b5864eb8d82185f122ef0691759f3a7396be8bc40abbaed6e` | Built in CI for parity only; excluded from public release staging |

---

## 2. Phase 0 & Phase 1 — Post-Reset Recovery & Exact-CI Flash Verification

- **Phase 0 (`phase0_post_reset.json`):** After physical ESP32-S3 recovery from the M25 Phase 4A hang, S3 responded cleanly on Flipper bridge `COM5 → COM6` (`boot_reason=BROWNOUT`, `boot_id=6e2a1342`, `fw=unified-rc1-1`). Secondary ESP32-S2 (`COM11`, `VID:PID=303A:0002`) was in ROM bootloader and hit a USB-OTG descriptor error (`Unknown USB Device`) after watchdog-reset, so `--s2-port` two-board RF probing could not run without physical S2 USB replug (recorded as open).
- **Phase 1 (`phase1_flash.json`, `phase1_flash_stdout.log`):**
  - Uploaded exact CI `public_release` FAP (`157,860 B`, SHA-256 `3e175ff9...`, MD5 `e674c77c...`) to Flipper SD and verified `size_ok=True`, `md5_ok=True`.
  - Flashed exact CI `public_unified` S3 bundle (`1,007,440 B`, SHA-256 `f0b3f9f6...`) over Flipper bridge at `230400` baud in **`51.03 s`** with **`3/3 Hash of data verified.`**.
  - Live post-flash boot verification passed **`14/14`**: `UINFO fw=unified-rc1-2 profile=public_unified target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0 ble=1 gatt=1 wifi_ap=1 espnow=1 boot_reason=POWERON boot_id=ec143a3f stage=idle rf_uncertain=0 teardown_faults=0 prev_fault_svc=none`, `FGCAP API:2 TX_ARMED:0`, `UTX_STATUS armed=0 rf_uncertain=0`, `UMEM bss_margin=57232 guard_ok=1`.

---

## 3. Phase 2 — Functional, TX-A/B/C/D/F, Regression & CI-FAP Qualification (`boot_id=ec143a3f`)

All Phase 2 tests ran on unbroken boot `ec143a3f` (`152` leases, `0` reboots, `rf_uncertain=0`, `teardown_faults=0`, `prev_fault_svc=none`):

### 3.1 Phase 2A — RC1-2 TX Suite & `UFAULT_SELFTEST` (`14/15` PASS)

- **`phase2a_tx_suite.json` (`14/15` PASS):**
  - **`UFAULT_SELFTEST ok=1`:** All 7 sub-checks passed (simulated teardown fault → `rf_uncertain=1` lockout verified fail-closed on subsequent RF requests → explicit clean recovery → `rf_uncertain=0`).
  - **TX-A/B/C/D/F negative & real BLE Server checks:** All disarmed rejections, wrong-scope rejections, `USDR_TX` `build_disabled`, power-cap enforcement (`wifi_cap=34`, `ble_cap=0`), real BLE Server `tx_d_ble_gatt_bidi: PASS`, and post-TX `UCSI ramp_detected=0` passed.
  - **Single failure (host-side race, not S3 firmware):** `ble_gatt_client_peer_bidi` failed in the unmodified host tool because `tools/ble_gatt_peer_test.py:1464-1478` polled `GattServiceProvider.advertisement_status` synchronously at `0 ms` after `start_advertising_with_parameters()`, catching Win11's transient `ABORTED` state (~50–150 ms before WinRT fires `advertisement_status_changed → STARTED`). Fixed post-qualification in `tools/ble_gatt_peer_test.py` with a bounded event/poll wait up to `1.5 s` + regression tests in `tests/test_rc1_tx_suite_driver.py` (zero firmware edits). `--s2-port` skipped due to Phase 0 S2 USB state.

### 3.2 Phase 2B — TX-C Real Wi-Fi STA Repeatability (`10/10` PASS)

- **`phase2b_wifi_sta_10x.json`:** **`10/10` PASS** (`5/5` UDP + `5/5` TCP, zero host Wi-Fi disruption):
  - **`30/30`** S3 TX/RX IEEE CRC32 `FGECHO`/`FGACK` packets (`3/3` per trial), **`crc_err=0`**, **`0` timeouts** (resolving M25's Trial 10 transient TCP connect timeout via RC1-2 bounded TCP connect retry).
  - Nominal Wi-Fi power readback **`tx_pwr_qdbm=8` (`2.0 dBm`, `10/10`)** (`sdr_calibrated=0`, not externally calibrated).
  - `UWIFI_JOIN` elapsed: min `3,330.50 ms`, median `3,624.01 ms`, max `6,304.51 ms`.
  - **`10/10` post-TX `UCSI ramp_detected=0`**, `rf_uncertain_any=False`, **`heap_int_min_floor = 75,468 B >= 60,000 B`**.

### 3.3 Phase 2C — TX-D Real BLE GATT Server Repeatability (`9/10` PASS + `149/150` Mixed Soak)

- **`phase2c_ble_srv_10x.json`:** **`9/10` PASS**:
  - **Trials 1–9 strict PASS:** `9/9` unauthenticated Read & Write `ATT 0x05` rejections, in-window re-advertising, paired LE SC, **`27` writes / `27` reads / `27` notifies**, **`crc_err=0`**, RTT `58.116–360.702 ms` (median-of-means `79.862 ms`), `ble_pwr_dbm=-9`.
  - **Trial 10 (host scan miss):** S3 CI firmware advertised and restored cleanly (`ok=1, conn=0, auth=0, err=0, rf_owner=IDLE`), while host `bleak` returned `BLOCKED_NO_PEER`.
  - **`10/10` post-stop RF silence**, **`10/10` post-TX `UCSI ramp_detected=0`**, `rf_uncertain_any=False`, **`heap_int_min_floor = 75,176 B >= 60,000 B`**.
  - Complemented by **`149/150`** real authenticated encrypted BLE GATT Server passes (`298` W / `298` R / `298` N, `0` CRC errors) during the Phase 3B 60-min mixed endurance soak (§4.2).

### 3.4 Phase 2D — TX-D BLE Client (`UBLE_GATT_CLI svc=1`, `0/1` Full Encrypted Echo)

- **`phase2d_ble_cli_10x.json` (`1` trial, not `10×`):** Running an async-fixed WinRT peripheral harness (`advertisement_status=STARTED`) against the unmodified S3 CI firmware proved:
  - RC1-2 128-bit UUID LTV RPA scan-and-connect works live on S3: **`discovered=1`**, **`connected=1`**, `ble_pwr_dbm=-9`, clean `UCSI ramp_detected=0` restore (`rf_owner=IDLE`, `rf_uncertain=0`, `heap_int_min_floor=75,176 B`).
  - Stopped cleanly at **`authenticated=0 step=auth_fail stop_reason=auth_reject err=259`** (`elapsed_us=6,494,396`) because Windows 11 unpackaged Win32 `GattServiceProvider` rejects unbonded `ENCRYPTION_REQUIRED` BLE pairing without interactive OS consent (`plain_diagnostic` recorded empty `uble_gatt_cli={}`). Full encrypted `UBLE_GATT_CLI` round-trip remains open pending a non-Win32 BLE peripheral peer (e.g., second ESP32-S3 or Linux BlueZ).

### 3.5 Phase 2E — R7/R9 Regressions & Exact CI-FAP Actions

- **R7 & R9 regressions (`phase2e_r7.json`, `phase2e_r9.json`):** `test_unified_r7.py --cell --lab-tx` **`14/14` PASS**; `test_unified_r9.py --require-cell-e2e` **`14/14` PASS**.
- **Flipper CI-FAP (`phase2e_r7_r9_fap.json`, `11/11` clean):**
  - All `9` admitted actions (`APScan`, `CSIPSum`, `BLEObs`, `SDRSpec`, `SDRPwr`, `LabStat`, `LabArm`, `BLEAdv`, `LabDisarm`) ran cleanly with **`0` UART drops**, **`0` parser errors**, and **`0` Flipper reboots**. *(Precision note: standalone `BLEAdv` observed `armed=0` after `LabArm` exited cleanly as each standalone action opens/closes its own session.)*
  - Excluded intrusive/experimental actions **`Deauth`** and **`SDRTx`** were rejected fail-closed (`rejected non-admitted action in public_release profile`).
  - **Exact Flipper Zero CLI heap measurements (`free`):** `idle_before = 142,632 B`, `running_csipsum = 39,432 B`, `idle_after = 25,816 B` (total `190,144 B`, min `23,456 B`).

---

## 4. Phase 3 — Strict Fresh-Boot 60-Min Passive & Mixed Endurance Soaks (RC3 / TX-E PASS)

Both endurance runs started from **distinct fresh S3 boots** (`uptime_ms_start < 20,000 ms`) and were independently re-graded from raw JSONL with the strict fail-closed RC1-2 grader (`tools/run_rc1_endurance.py --duration-s 3600`, unrelaxed `60,000 B` floor, requiring `s3_uptime_delta_s >= 3,600.0 s`, `unanswered_cmd_count == 0`, `final_probe_answered == True`, `no_watchdog_resets == True`, `rf_uncertain_never_set == True`, `observations_present == True`) with **100% JSON & Markdown parity**:

| Strict Gate Metric | Phase 3A — 60-Min PASSIVE | Phase 3B — 60-Min MIXED (`--ble-peer`) |
| --- | --- | --- |
| Qualification verdict & score | **`PASSIVE_60MIN_QUALIFIED` (`24 / 24` PASS, exit `0`)** | **`MIXED_60MIN_QUALIFIED` (`28 / 28` PASS, exit `0`)** |
| Fresh single `boot_id` / `boot_reason` | `3c3db584` / `SW` | `fbe7b600` / `SW` (distinct fresh boot) |
| `uptime_ms_start` → `uptime_ms_end` | `12,370 → 3,625,726 ms` | `12,426 → 3,622,059 ms` |
| Measured S3 uptime (`s3_uptime_delta_s`) | **`3,613.356 s`** (`>= 3,600.0 s`) | **`3,609.633 s`** (`>= 3,600.0 s`) |
| Host monotonic / UTC wall / max skew | `3,614.247 s` / `3,614.118 s` / `0.09 s` | `3,610.570 s` / `3,610.396 s` / `0.10 s` |
| Cycles / valid ops / cross-service transitions | `308` / `1,232` / **`1,231`** (`>= 100`) | `150` / `1,050` / **`1,049`** (`>= 100`) |
| Commands answered / unanswered / final probe | **`3,091 / 3,091`** (`0` unanswered, `True`) | **`2,711 / 2,711`** (`0` unanswered, `True`) |
| TX ops admitted / power caps | `0` (`tx_always_disarmed=True`) | `300` (`150` SoftAP `<=8 qdBm` + `150` BLE GATT `-9 dBm`, `0` SDR TX, `0` cap violations) |
| Real OTA peer exchanges | N/A (passive) | **`149 / 150` BLE GATT peer PASS** (`298` W / `298` R / `298` N, `0` CRC err; `1` host `bleak` `BLOCKED_NO_PEER` at `seq=925/926` where S3 returned `ok=1 err=0`); SoftAP `sta_joined=0` (`wifi_peer_bidi_passes=0`) |
| Internal heap baseline → end (`heap_net_delta`) | **`126,440 → 126,440 B` (`0 B` delta)** | **`122,036 → 122,036 B` (`0 B` delta)** |
| Internal heap floor (`>= 60,000 B`) / largest min | **`80,380 B`** (`+20,380 B`) / `55,296 B` | **`75,584 B`** (`+15,584 B`) / `49,152 B` |
| Stack HWM min / BSS margin / IRAM margin | `2,488 B` / `57,232 B` / `99,072 B` | `2,488 B` / `57,232 B` / `99,072 B` |
| Reboots / WDT resets / `rf_uncertain` / teardown faults | **`0` / `0` / `0` / `0`** | **`0` / `0` / `0` / `0`** |
| CSI ramps / obs drops / UART drops / parser errors | **`0` / `0` / `0` / `0`** (`308` `UCSI`, `308` unique SDR CRC32s, `1,540` obs) | **`0` / `0` / `0` / `0`** (`300` `UCSI` incl. `150/150` post-TX, `150` unique SDR CRC32s, `750` obs) |
| Final state (`rf_owner` / `tx_armed`) | `IDLE` / `0` | `IDLE` / `0` |
| Offline raw JSONL SHA-256 | `0fa905dd56bf01f832e96633122dea6ea67c98206704ec16a57c6894fb83a51c` | `df8c6a70fd0b968c7cd10dd4bdbe19b89a79cf84a476d996c8ddf20c099ed433` |

---

## 5. Phase 4 — Live CI `rx_only` Qualification & Verified Rollback to `public_unified`

- **CI `rx_only` flash (`phase4_flash_rx_only_stdout.log`):** Flashed exact CI `rx_only` (`813,840 B`, SHA-256 `dac6954a...`) over Flipper bridge in **`48.28 s`** (`3/3 Hash of data verified.`). RTC NOINIT on the subsequent boot (`94b6e817`) independently corroborated Phase 3B's ~60-minute continuous uptime (`prev_fault_uptime_ms=3619491`).
- **Live `rx_only` verification (`phase4_rx_only_tx_suite.json`, `phase4_rx_only_rollback.json`):**
  - `UINFO fw=unified-rc1-2 profile=rx_only rx_only=1 lab_tx=0 sdr_tx=0 auto_tx=0 ble=1 gatt=0 wifi_ap=0 espnow=0`
  - `FGCAP API:2 CHIP:ESP32S3 PROFILE:rx_only SDR:1 BLE:1 LTE_RX:0 LAB_TX:0 TX_ARMED:0 GATT:0 WIFI_AP:0 ESPNOW:0 SDR_TX:0`
  - `UFAULT_SELFTEST ok=1` passed cleanly on `rx_only`.
  - `tools/test_rc1_tx_suite.py --profile rx_only --require-fault-selftest`: **`6 / 6` PASS** (`uinfo_rx_only`, `fault_selftest_ok`, `rf_uncertain_clear`, `rx_only_arm_rejected`, `rx_only_all_tx_rejected`, `rx_only_passive_restore`).
  - `UTX_ARM` rejected (`ok=0 err=262`), all `7` TX commands (`UWIFI_ACTIVE`, `UWIFI_AP`, `UBLE_ADV`, `UBLE_GATT_SRV`, `UBLE_GATT_CLI`, `UESPNOW`, `USDR_TX`) fail-closed with `stop_reason=build_disabled err=262`, and native passive `UCSI`/`UBLE`/`USDR` all passed `ok=1`.
  - Live Flipper `LabStat` against `rx_only` logged `PROFILE:rx_only LAB_TX:0` and `UTX_STATUS build_enabled=0 ... reason=build_disabled`.
  - *(Audit transparency note: offline `phase4_rx_only_rollback.json` recorded `all_passed: false` solely from two strict scratch-script assertions — expecting a literal `build_disabled` token in `UTX_ARM`'s `err=262` reply and sending invalid CLI args to `FGSDR SPEC` — while canonical `test_rc1_tx_suite.py --profile rx_only` passed `6/6` and native `USDR`/`UCSI`/`UBLE` all passed `ok=1`.)*
- **Verified rollback to CI `public_unified` (`phase4_rollback_public_unified_stdout.log`):** Flashed exact CI `public_unified` (`1,007,440 B`, SHA-256 `f0b3f9f6...`) in **`53.95 s`** (`3/3 Hash of data verified.`). Live post-rollback check confirmed `UINFO fw=unified-rc1-2 profile=public_unified rx_only=0 lab_tx=1 boot_id=802dfb84 stage=idle rf_uncertain=0`, `UTX_STATUS armed=0 rf_uncertain=0`, `UMEM bss_margin=57232 guard_ok=1`, and idle/closed `COM6`.

---

<a name="6-independent-audit-summary--honestly-remaining-pre-public-gates"></a>

## 6. Independent Audit Summary & Remaining Pre-Public Gates

An independent read-only audit of all 27 offline files in `C:\fg\rc1_2_hw_runs\` verified:
- Exact `9/9` CI `SHA256SUMS.txt` match against CI `52259810259` (`68c1bd6`), `3/3` flash hash verifications across all three flash operations, and 100% JSON/MD re-grade parity on both 60-minute endurance logs.
- Zero leaked SSIDs, passphrases, hardware MACs, or private IPs across all 27 files (and raw `phase1_flash.json` workstation `s3_flash.cmd` paths excluded from all tracked docs and release assets).
- MITNC Gate G5 (`tools/check_source_provenance.py --fail-on-g5-advisory`) **`CLEAR` (`0/95` `.py`)**, `0` malformed/unexpected SPDX, `0` uninventoried files.

**Open evidence at the end of M26:**

The [current release checklist](../../docs/first_public_release.md) sets the subsequent alpha scope. Additional instruments and a second board are deferred; the observations below record the M26 test status.

| Gate | Open Item | Current Status |
| --- | --- | --- |
| TX-B / RC4 | External calibrated RF power instrument (`sdr_calibrated=0`, driver readback only) | `BLOCKED_NO_INSTRUMENT` |
| TX-D | BLE Client (`UBLE_GATT_CLI`) full encrypted round-trip on non-Win32 peripheral peer | `0/1` (`discovered=1, connected=1` proven; Win11 WinRT `auth_reject` blocks unbonded pairing) |
| TX-D | Dedicated 10/10 BLE Server repeatability run | `9/10` in Phase 2C (Trial 10 host `bleak` scan miss; complemented by `149/150` real BLE peer passes in Phase 3B mixed soak) |
| TX-C / TX-F | SoftAP real client peer (`sta_joined=0` in mixed soak) & 2nd ESP-NOW peer exchange | `BLOCKED_NO_PEER` |
| Two-board RF | Secondary S2 (`COM11`) physical USB replug | Skipped in Phase 0 (ROM-bootloader USB descriptor error) |
| RC5 | Physical blank-second-board USB first-time install & direct rollback | Pending (clean-host rehearsal PASS; 4-wire Flipper bridge flash & `rx_only` rollback verified) |
| RC6 | Owner-executed credential rotation, live Git history rewrite & GitHub log cleanup | `NO-GO` (offline backup bundle refreshed; live repo untouched) |
| RC7 | Owner MITNC Gate G1 (FAP GPL-3.0 linkage) / Gate G2 (`sdr_rx` provenance) / Gate G4 (FAP SPDX) clearance | `NO-GO` (`LICENSE` untouched; Gate G5 `CLEAR`) |
| RC9 | Explicit owner public tag & visibility approval | Pending (private staging draft pre-release only) |
