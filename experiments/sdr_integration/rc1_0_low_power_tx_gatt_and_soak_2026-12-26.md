# Live `unified-rc1-0` RC1 Validation: 3 Profiles, Low-Power TX, BLE GATT, SoftAP, ESP-NOW & `12/12` Endurance Soak (2026-12-27)

Status: **PASS (with honest ambient-RF & 2nd-BLE-peer notes)** — All **3 explicit profiles** staged (`public_unified` `8c7a2eb7...`, `rx_only` `d373139f...`, `private_lab` `b69fd146...`); **`public_unified` flashed zero-touch (`230400`, `FLASH_RC=0`, `3/3` hashes)**; **unbroken single-binary 10-min RC3/R8 soak on `8c7a2eb7...` `12/12 PASSED` (`heap_int_min_floor=61,312 B >= 60,000 B`, `0 B` delta)**; **`test_rc1_tx_suite.py` `10/11` (all `10/10` S3 checks TRUE, incl. `UBLE_GATT_SRV ok=1`, `UBLE_ADV ok=1`, `UWIFI_AP ch=11 ok=1`, `UESPNOW ch=11 5/5 ok=1`, `UCSI ramp_detected=0`)**; **`test_unified_r9.py --require-cell-e2e` `14/14 PASS` (`boot_auto_arm=false`)**; **`test_unified_r7.py --cell --lab-tx` `14/14 PASS`**; **8/8 native Flipper Zero actions (`session_596..603.log`, `0` drops, `0` parse errors)**.

> Privacy & safety note: All raw transcripts remain strictly under gitignored `tmp/runs/2026-12-s3-unified/rc1_0_validation_2026-12-26/`. Live Wi-Fi SoftAP and ESP-NOW ran strictly at minimum legal power (`2.0 dBm`, `wifi_req_qdbm=8`) on `ch=11` (`2462 MHz`); BLE GATT server and non-connectable advertising ran at `-9 dBm`. Zero personal workstation paths, real MACs, SSIDs, or passphrases appear in this report.

## 1. Staged Release Profiles (`unified-rc1-0`)

All 3 profiles were staged with `tools/package_rc1_release.py` alongside `firmware/flipper_app/dist/flippergotchi.fap` (`141,816 B`, SHA-256 `ce5fd66d3e9ae3fd76096d0fe11fab0668a4896ca757437f74a9b6d96191ba79`, MD5 `c8ec270d7bf7da714976cb1ba71e52ca`):

| Profile | `Firmware.bin` Size (B) | `Firmware.bin` SHA-256 | `bootloader.bin` SHA-256 | `no_tx.cmake` | Static `.bss` Margin | Boot TX Policy |
|---|---:|---|---|---|---|---|
| **`public_unified`** *(flashed)* | `910,416` | `8c7a2eb7ff69266ac2fe1289adbb790bb50680d65362438378fe83437e6945c0` | `8ba5b7137f235c5f4359c553bdcc09386e4cba96a1f8e0521bf717cd43a138a3` | `PASS [PUBLIC_UNIFIED]` (`sdr_tx_run` absent) | `57,296 B` | `lab_tx=1 sdr_tx=0 auto_tx=0` (**boots DISARMED**) |
| `rx_only` | `804,448` | `d373139f096ee6287b2459eb1fd7ccba8893f1b76b56be4847b92b8e025acc47` | `e453ddbba18c97fed014dff2af4b202b4ed856210ff98e8e82c9e71786bdeba4` | `PASS [RX_ONLY]` (`0` TX symbols) | `57,840 B` | Compile-time RX-only |
| `private_lab` | `911,968` | `b69fd14600f2852ed167b91620cf2003ef00c18f4f3eb9ec7c92586f9cda9d69` | `5ef8fcef3a34065107e03dafd8a0026e9e0c8c1e74e9c513c12dc58f101b9887` | `PASS [PRIVATE_LAB]` | `57,296 B` | `lab_tx=1 sdr_tx=1 auto_tx=1` (bench only) |
| ESP-SDR restore (`flippergotchi_s3_espsdr`) | `675,056` | `d0b40288c049f69ae9c121b3aaea02a1507d4f7b89431a095c3ad484d29f9a49` | — | Untouched | — | Standalone RX |

- **Flash (`flash_rc1_0_public_v2_230400.log`):** `manifest.json` auto-detected `"firmware_version": "unified-rc1-0 (lab_tx=1)"`, `"profile": "public_unified"`. Zero-touch `bridge` full flash @ `230400`: **`FLASH_RC=0`**, `3/3 Hash of data verified.` (`0x0` `18,832 B`, `0x8000` `3,072 B`, `0x10000` `910,416 B` in `29.8 s` @ `244.1 kbit/s`), `watchdog-reset`, **`verify: {'uinfo_ok': True, 'fgcap_ok': True}`**.
- **Live identity:** `UINFO fw=unified-rc1-0 profile=public_unified target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0 ble=1 sdr_bank=0x3fcb0000-0x3fce0000 sdr_max_samples=16380 rates=80,40,16 gain_max=82 boot_reason=WDT boot_id=82912c6f`.
- **ESP32-S2 peer:** `COM11` (`VID_303A:PID_0002`), `S2SDR 6 burst 12284`.

## 2. Unbroken 10-Min RC3/R8 Endurance Soak (`soak_8c7a2eb7/soak_summary.json`)

- **Primary RC3 soak proof directly on final `public_unified` (`8c7a2eb7...`, `boot_id=82912c6f`, `bss_margin=57,296 B`):**
  - **`passed: true` — `12/12` checks TRUE (`failures: []`)!**
  - `608.886 s` (`10.15 min`), **`15` complete cycles** (`30` `USCHED`, `15` `UCYCLE3`, `15` `UCSI`), `109` records.
  - `boot_ids: ["82912c6f"]` (0 reboots), `ramp_hits_total: 0`, `guard_failures: 0`, `usched_failures: 0`, `ucycle3_failures: 0`, `ucsi_failures: 0`, `tx_always_disarmed: true` (`16/16` `UTX_STATUS`).
  - **`heap_baseline=126,396 B -> heap_end=126,396 B (heap_net_delta=0 B)`**, **`heap_int_min_floor=61,312 B >= 60,000 B`** (`+1,312 B` margin above threshold; `iram_margin_min=99,072 B`, `bss_margin_min=57,296 B`).
- **Prior progression milestone (`soak_v2/soak_summary.json`, `29d4f197...`, `boot_id=709d9585`, `bss_margin=56,784 B`):** also passed **`12/12`** (`607.925 s`, `15` cycles, `0 B` delta `127,040 -> 127,040`, `heap_int_min_floor=60,800 B`).

### RAM Headroom Progression Across Milestones

| Build | Static `.bss` Margin (B) | `heap_int_free` (B) | `heap_int_min_floor` (B) | Soak Grader |
|---|---:|---:|---:|---|
| `unified-r9-2` (M20) | `56,032` | `122,696` | `26,244` | `11/12` |
| `unified-r9-4` (M22, non-overlapping scratch) | `56,032` | `122,704` | `59,960` | `11/12` (`-40 B`) |
| `unified-rc1-0` initial (`FLOW_CTRL_NUM=50` + GATT+SEC) | `55,488` | `122,160` | `59,416` | `11/12` (`-584 B`) |
| `unified-rc1-0` `#330` (+`5.5 KB` task stacks) | `55,488` | `125,744` | `59,504` | `11/12` (`-496 B`) |
| `unified-rc1-0` `#345` (`OBS_RING_CAP=8` + unused Wi-Fi/IPv6 off) | `56,784` | `127,040` | `60,800` | **`12/12 PASS`** |
| **`unified-rc1-0` `#354` (`8c7a2eb7...`, `MAX_ACT=2`, `OBS_RING_CAP=4`)** | **`57,296`** | **`126,396`** | **`61,312`** | **`12/12 PASS`** |

## 3. Live `tools/test_rc1_tx_suite.py` (`rc1_tx_suite_v2.json` & `rc1_tx_v2_transcript.log`)

**Result: `10/11` checks TRUE — `10/10` S3 checks PASS!**

| Check / Command | Result | Details |
|---|---|---|
| `uinfo_public_unified` | **PASS** | `fw=unified-rc1-0 profile=public_unified lab_tx=1 sdr_tx=0 auto_tx=0` |
| `boot_disarmed_and_sdr_disabled` | **PASS** | `UTX_STATUS armed=0 auto_arm=0 reason=boot`; `USDR_TX ok=0 step=build_disabled err=262` |
| `tx_power_contract` | **PASS** | `UTX_POWER_SELFTEST ok=1 sdr_calibrated=0`; `UTX_POWER` readback **`wifi_req=8 -> wifi_actual=8` (`2.0 dBm`, cap `34`), `ble_req=-9 -> ble_actual=-9` (`-9 dBm`, cap `0`), `sdr_calibrated=0`**; `wifi_qdbm=80` & `ble_dbm=9` rejected (`err=258`) |
| `wifi_tx_selftest_ok` | **PASS** | `UWIFI_TX_SELFTEST ok=1 built=1 ap_disarmed=1 espnow_disarmed=1 bad_pass=1 bad_ch=1 bad_count=1` |
| `ble_gatt_selftest_ok` | **PASS** | `UBLE_GATT_SELFTEST ok=1 built=1 init=1 svcs=1 power=1 ble_pwr_dbm=-9 guard_ok=1` |
| `disarmed_rejects_all_5` | **PASS** | `UWIFI_ACTIVE`, `UBLE_ADV`, `UBLE_GATT_SRV`, `UWIFI_AP`, `UESPNOW` all `ok=0 step=tx_gate err=259` |
| `armed_ble_gatt_srv_ok` | **PASS** | **`UBLE_GATT_SRV ok=1 connected=0 lease_id=7 ms=3000 writes=0 reads=0 ble_pwr_dbm=-9 elapsed_us=3043148 guard_ok=1`** *(ADV split: `flags+uuid128` `21 B` primary, `name` `13 B` scan-rsp; `MAX_ACT=2`; `CONN_HDL0` moved to GAP connect event)* |
| `UBLE_ADV` (extra transcript check) | **PASS** | **`UBLE_ADV ok=1 enabled=1 lease_id=8 ms=1000 ble_pwr_dbm=-9 elapsed_us=1050768 guard_ok=1`** |
| `armed_wifi_ap_ok` | **PASS** | **`UWIFI_AP ok=1 lease_id=9 ch=11 ms=3000 sta_joined=0 tx_pwr_qdbm=8 elapsed_us=3062558 guard_ok=1`** |
| `armed_espnow_ok` | **PASS** | **`UESPNOW ok=1 lease_id=10 ch=11 sent=5 req=5 tx_pwr_qdbm=8 elapsed_us=93352 guard_ok=1`** |
| `post_tx_passive_restore` | **PASS** | **`UCSI ok=1 frames=9 ramp_detected=0 guard_ok=1 cd0c=0x00000007`**, final `UTX_STATUS armed=0 reason=manual` |
| `two_board_s2_rf_ok` | **HONEST MISS** | `freq=2462 MHz` (`ch=11`), `base_peak=158.0`, `ap_peak=156.0`, `post_peak=162.0`, `delta_peak_codes=-2.0`, `return_to_baseline=1` — busy ambient CH11 Wi-Fi beacons (`158–162` codes) mask a minimum-power `2.0 dBm` SoftAP beacon in an unshielded room. |

- **Honest scope notes:**
  - `UTX_POWER` reports **controller/driver readback values** (`wifi_actual_qdbm=8`, `ble_actual_dbm=-9`); conducted RF output power has **not** been externally calibrated (`sdr_calibrated=0`).
  - Bidirectional **OTA BLE peer GATT Write/Read** (`UBLE_GATT_CLI` -> `UBLE_GATT_SRV` echo round-trip) awaits a second BLE peer board.

## 4. `r9` / `r7` Regressions & 8/8 Native Flipper Zero Actions

- **`tools/test_unified_r9.py --port COM6 --require-cell-e2e` (`r9_rc1_v2_live.json`):** **`R9_RC=0`, `passed: true` — `14/14` checks TRUE** (`boot_auto_arm: false`, `fgscan_active_result_count: 21`, `ramp_hits_total: 0`, `lte_e2e_count: 1`, `nr_e2e_count: 1`, `cell_sweep_count: 2`, `join_tx_disarmed_count: 1`).
- **`tools/test_unified_r7.py --port COM6 --cell --lab-tx` (`r7_rc1_v2_live.json`):** **`R7_RC=0`, `passed: true` — `14/14` checks TRUE** (`boot_ids: ["82912c6f"]`, `ramp_hits: 0`, `ucycle_count: 1`, `cell_sum_count: 2`, `cell_selftest_count: 1`).
- **8/8 Native Flipper Zero Actions on `COM5` (`flipper_native_v2/`, `0` drops, `0` parse errors):**

| # | Tag | Action | Session | Drops / PerR | Result |
|---:|---|---|---|---|---|
| 1 | `r9sched` | `R9Sched` | `session_596.log` | `0 / 0` | **PASS:** `R9_SCHED POL:edf PROF:6service STEPS:52 DUTY_X10:848 OV_X10:149 MISSES:1 UTIL:29290 RAMP:0 GUARD:1` |
| 2 | `disarmed_before` | `ActScan` | `session_597.log` | `0 / 0` | **PASS:** Fail-closed `TX_DISARMED`, `0` results |
| 3 | `arm_30s` | `LabArm` | `session_598.log` | `0 / 0` | **PASS:** `FGLAB ARMED SCOPE:all MS:30000` |
| 4 | `armed_active` | `ActScan` | `session_599.log` | `0 / 0` | **PASS:** **`16` APs (`RSSI -96..-34`), `16/16` `active_scan_ap` JSONL** *(zero SSIDs/MACs logged)* |
| 5 | `disarm` | `LabDisarm` | `session_600.log` | `0 / 0` | **PASS:** `FGLAB DISARMED` |
| 6 | `disarmed_after` | `ActScan` | `session_601.log` | `0 / 0` | **PASS:** Fail-closed `TX_DISARMED`, `0` results |
| 7 | `ble` | `BLEObs` | `session_602.log` | `0 / 0` | **PASS:** **`165` adv / `27` uniq** |
| 8 | `sdrspec` | `SDRSpec` | `session_603.log` | `0 / 0` | **PASS:** **`12/12` contiguous (`SEQ:0..11`)** |

## 5. Remaining Follow-Ups Before Public RC1 Tag

1. Extended 60-minute continuous RC3 endurance soak (10-min `12/12` soak on final `8c7a2eb7...` is complete at `61,312 B` floor / `0 B` delta).
2. Add a second BLE peer board to verify OTA `UBLE_GATT_CLI` <-> `UBLE_GATT_SRV` Echo Write/Read/Notify.
3. Optional shielded fixture (or higher allowed test power within `<= 8.5 dBm` cap) to observe `UWIFI_AP` CH11 unambiguously above ambient beacons on S2 `COM11`.

Port state at completion: `COM5` closed cleanly back to single-CDC idle (`0483:5740`); `COM11` S2 idle (`303A:0002`, `S2SDR 6`); ESP32-S3 left on `unified-rc1-0` `public_unified` (`8c7a2eb7...`, `armed=0 auto_arm=0`).
