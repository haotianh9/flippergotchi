# Live `unified-r9-1` + Matched Flipper FAP Validation (2026-12-26)

Status: **100% PASS** (Zero-touch `47.68 s` @ `230400` baud flash; `fglab status` + Lab TX gate 100% fail-closed; `USCHED_SELFTEST ok=1`; UCB dwell **`14.4–23.7% -> 93.9–96.0%`**; `test_unified_r9.py` **11/11 PASS**; `test_unified_r7.py --cell --lab-tx` **14/14 PASS**; **10/10** native Flipper Zero actions PASS incl. **`LabArm -> ActScan (22 APs) -> LabDisarm`** with `0` drops and `0` parse errors)

> Sanitization note: All raw serial logs (including active Wi-Fi scan SSIDs/BSSIDs), raw binary IQ payloads, and advertising payloads remain strictly under gitignored `tmp/runs/2026-12-s3-unified/r9_1_validation_2026-12-26/`. This report contains only sanitized aggregate counts, RSSI ranges, timings, CRC32s, and verification outcomes.

## 1. Bundle Packaging, SD Sync & Zero-Touch 4-Wire Flash (`unified-r9-1` Lab TX+BLE)

- **Topology:** Host PC -> `COM5` -> Flipper Zero -> 5V/GND/UART -> ESP32-S3 (`COM9` CH343 **unplugged**).
- **Firmware:** `C:\fg\b_unified_s3_r9_lab` (`profile: "ble_lab_tx"`, `Firmware.bin` `850,000 B`, SHA-256 `1a4dbcfb58c1c45d362d8f29caf791834d6a4653f5b95f480ed5748520849ce3`). `release/esp_flasher/flippergotchi_s3_espsdr/` untouched (`d0b40288...`).
- **Flipper FAP (final polish build):** `firmware/flipper_app/dist/flippergotchi.fap` **`140,848 B`**, SHA-256 **`EC3654F5411881291F9A819A95CB996A689257F71C045A42994A75E112BB6332`** (`Target: 7, API: 87.1`; adds harmless read-only `""` + `fgcap` UART RX flush before `fgscan`/`fglab` without sending `stopscan`). Initial `r9-1` flash ran with `140,636 B` (`A4FAE8CD...`); final SD sync pushed `140,848 B` (`EC3654F5...`) + refreshed `manifest.json` (`6/6` MD5 verified: `flippergotchi.fap` `b5ea033d...`, `bootloader.bin` `dfe88cc1...`, `Firmware.bin` `ec74c5c9...`, `manifest.json` `e968510a...`, `partitions.bin` `ce84da71...`, `README.txt` `86cbbc1e...`).
- **Flash (`tools/flash_s3_via_flipper.py --port COM5 --method bridge --mode full --baud 230400`, `flash_r9_lab_230400.log`):**
  - **`RC=0`**, **`47.68 s`** (zero physical `RST` tap), **3/3 `Hash of data verified.`**
    - `0x0` `bootloader.bin` (`18,832 B`): `0.8 s`
    - `0x8000` `partitions.bin` (`3,072 B`): `0.0 s`
    - `0x10000` `Firmware.bin` (`850,000 B`): `28.8 s` (`236.5 kbit/s`)
  - Post-flash reset: `write-mem 0x6000812C 0x0 0x1 --after watchdog-reset`, **`verify: {'uinfo_ok': True, 'fgcap_ok': True}`**.
  - Live identity: `UINFO fw=unified-r9-1 target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 ble=1 sdr_bank=0x3fcb0000-0x3fce0000 sdr_max_samples=16380 rates=80,40,16 gain_max=82 boot_reason=WDT boot_id=66024af4`.
  - Capabilities: `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE`.

## 2. Live Lab TX Safety Gate & `fglab status` (`r9_1_tx_and_sched.log`)

| Step | Command | Result |
|---|---|---|
| Status (disarmed) | `fglab status` | **`FGLAB ENABLED:1 ARMED:0 SCOPE:none`**, `FGRADIO DONE STATUS:OK` |
| Self-test | `UTX_SELFTEST` | `ok=1 boot_disarmed=1 bad_args=1 wrong_scope=1 expiry=1 manual_disarm=1 fault_disarm=1` |
| Boot state | `UTX_STATUS` | `build_enabled=1 armed=0 scope=none scope_mask=0x00 remaining_ms=0 reason=boot` |
| Disarmed reject (Flipper) | `fgscan -type active` | `FGSCAN ERR TX_DISARMED` |
| Disarmed reject (Wi-Fi) | `UWIFI_ACTIVE` | `ok=0 step=tx_gate err=259 guard_ok=1` |
| Disarmed reject (BLE) | `UBLE_ADV ms=1000` | `ok=0 step=tx_gate err=259 guard_ok=1` |
| Scope arm + status | `UTX_ARM confirm=1 ms=10000 scope=ble_adv` -> `fglab status` | `UTX_ARM ok=1` -> **`FGLAB ENABLED:1 ARMED:1 SCOPE:ble_adv`**, `FGRADIO DONE STATUS:OK` |
| Scope isolation | `fgscan -type active` (under `ble_adv`) | `FGSCAN ERR TX_DISARMED` |
| Live BLE non-conn beacon | `UBLE_ADV ms=1000` | **`ok=1 enabled=1 lease_id=1 elapsed_us=1051372 guard_ok=1`** |
| Manual disarm | `UTX_DISARM` -> `UTX_STATUS` | `ok=1` -> `armed=0 deny_count=4 reason=manual` |
| Active Wi-Fi probe (Flipper) | `UTX_ARM confirm=1 ms=15000 scope=wifi_scan` -> `fgscan -type active` | **`15` APs (`RSSI -94..-28`)** *(zero SSIDs/BSSIDs logged here)* |
| Active Wi-Fi probe (native) | `UWIFI_ACTIVE` | **`ok=1 lease_id=3 channel=0 ap_count=24 elapsed_us=1914829 guard_ok=1`** |
| Stop disarm | `stopscan` -> `UTX_STATUS` | `FGRADIO DONE STATUS:OK` -> `armed=0 reason=stop` |
| Auto-expiry disarm | `UTX_ARM confirm=1 ms=1500 scope=ble_adv` -> wait `2.1 s` -> `UTX_STATUS` | `armed=0 expiry_count=1 reason=expired` |
| Flipper `fglab` arm/disarm (`COM6`) | `fglab arm 30000 all` -> `fglab status` -> `fglab disarm` -> `fglab status` | `FGLAB ARMED SCOPE:all MS:30000` -> `ARMED:1 SCOPE:all` -> `FGLAB DISARMED` -> `ARMED:0 SCOPE:none` |

## 3. On-Silicon `USCHED_SELFTEST` & 12x `USCHED` (`r9-0` vs `r9-1`)

- **`USCHED_SELFTEST`:** **`ok=1 parse=1 rr=1 edf=1 ucb=1 deadline=1`** (fixes `r9-0`'s `edf=0 ok=0`).
- **All 12/12 live runs:** `ok=1`, `guard_ok=1`, **`ramp_hits=0`**, **`heap_start=122704 heap_end=122704 heap_delta=0`**, invariant `boot_id=66024af4`.

| Profile | Policy | Rep | Elapsed (ms) | Steps | Dwell (ms) | Overhead (ms) | Duty (%) | Overhead (%) | Misses | `utility_x100` | `svc_steps` |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `4service` | `rr` | 1 | `15,206` | `47` | `13,912` | `1,260` | `91.4` | `8.2` | `0` | `42,625` | `12,12,12,11,0,0` |
| `4service` | `edf` | 1 | `15,397` | `57` | `14,022` | `1,343` | `91.0` | `8.7` | `0` | `46,280` | `12,22,11,12,0,0` |
| `4service` | `ucb` | 1 | `15,233` | `40` | `14,503` | `697` | **`95.2`** | **`4.5`** | `4` | `95,340` | `18,3,4,15,0,0` |
| `4service` | `rr` | 2 | `15,207` | `47` | `13,912` | `1,260` | `91.4` | `8.2` | `0` | `46,615` | `12,12,12,11,0,0` |
| `4service` | `edf` | 2 | `15,398` | `57` | `14,022` | `1,343` | `91.0` | `8.7` | `0` | `101,905` | `12,22,11,12,0,0` |
| `4service` | `ucb` | 2 | `15,434` | `42` | `14,504` | `898` | **`93.9`** | **`5.8`** | `4` | `177,115` | `19,4,7,12,0,0` |
| `4service` | `rr` | 3 | `15,207` | `47` | `13,912` | `1,260` | `91.4` | `8.2` | `0` | `49,995` | `12,12,12,11,0,0` |
| `4service` | `edf` | 3 | `15,397` | `57` | `14,022` | `1,342` | `91.0` | `8.7` | `0` | `97,840` | `12,22,11,12,0,0` |
| `4service` | `ucb` | 3 | `15,122` | `41` | `14,204` | `886` | **`93.9`** | **`5.8`** | `4` | `96,125` | `18,4,7,12,0,0` |
| `6service` | `rr` | 1 | `15,185` | `49` | `14,268` | `901` | `93.9` | `5.9` | `7` | `108,730` | `9,8,8,8,8,8` |
| `6service` | `edf` | 1 | `15,379` | `57` | `14,219` | `1,131` | `92.4` | `7.3` | **`1`** | `157,425` | `10,19,9,10,5,4` |
| `6service` | `ucb` | 1 | `15,046` | `40` | `14,448` | `566` | **`96.0`** | **`3.7`** | `3` | `128,885` | `17,3,2,16,1,1` |

### `r9-0` -> `r9-1` UCB Comparison

| Metric | `r9-0` (naive per-step UCB1) | `r9-1` (duty-efficiency + cooldown) | Delta |
|---|---|---|---|
| `USCHED_SELFTEST` | `ok=0` (`edf=0`) | **`ok=1`** (`edf=1`) | Fixed |
| `4service` UCB duty | `14.4%–23.7%` | **`93.9%–95.2%`** | **+70.2 to +80.8 pp** |
| `4service` UCB overhead | `75.4%–84.5%` | **`4.5%–5.8%`** | **-69.6 to -80.0 pp** |
| `4service` UCB steps / 15 s | `867–974` (SDR thrash) | **`40–42`** | Balanced across services |
| `6service` UCB duty / overhead | `17.8%` / `81.1%` | **`96.0%` / `3.7%`** | **+78.2 pp duty** |

Final `UMEM` (`boot_id=66024af4`, `uptime_ms=236136`): `iram_end=0x40387d00` (`99,072 B` margin), `data_end=0x3fc9d752` (`75,950 B` margin), `bss_end=0x3fca2520` (`56,032 B` margin), `heap_int_free=122,704 B`, `heap_int_min=41,528 B`, `stack_hwm=3,144 B`, `guard_ok=1`, `guard_b0=b1=b2=1`.

## 4. Graders (`r9` 11/11, `r7` 14/14) & 10/10 Native Flipper Zero Actions

- **`tools/test_unified_r9.py` (`r9_1_grader.json`, after `fw=unified-r9-*` fix):** **`passed: true` (11/11 checks, `failures: []`, `ramp_hits_total: 0`, `usched_count: 12`, `fgscan_active_result_count: 15`)**.
- **`tools/test_unified_r7.py --port COM6 --cell --lab-tx` (`r7_cell_lab_regression_v2.json`, after `order=wifi_first` fix):** **`passed: true` (14/14 checks, `failures: []`, `boot_ids: ["66024af4"]`, `ramp_hits: 0`, `ucycle_count: 1`, `cell_sum_count: 2`, `cell_selftest_count: 1`)**.
- **Direct `UCYCLE count=5 order=wifi_first` (`ucycle_probe.log`):** **`6.45 s`**, `ok=1 wifi_runs=6 wifi_ok=6 sdr_runs=5 sdr_ok=5 overlap_rejects=0 fault_count=0 cleanup_count=607 heap_int_delta=0 guard_ok=1`.
- **10/10 Native Flipper Zero Actions on `COM5` (`0` drops, `0` parse errors):**

| # | Action | Tag | Session | Drops / PerR | Result |
|---|---|---|---|---|---|
| 1 | `ActScan` | `disarmed_before` | `session_580.log` *(v2)* | `0 / 0` | **PASS:** Fail-closed `FGSCAN ERR TX_DISARMED`, `0` results |
| 2 | `LabArm` | `arm_30s` | `session_581.log` *(v2)* | `0 / 0` | **PASS:** `FGCAP` -> `FGLAB ARMED SCOPE:all MS:30000`, `DONE STATUS:OK` |
| 3 | `ActScan` | `armed_active` | `session_582.log` *(v2)* | `0 / 0` | **PASS:** **`22` APs (`RSSI -95..-32`)**, `errs=[]`, **`22/22` `active_scan_ap` JSONL** *(zero SSIDs/BSSIDs logged)* |
| 4 | `LabDisarm` | `disarm` | `session_583.log` *(v2)* | `0 / 0` | **PASS:** `FGCAP` -> `FGLAB DISARMED`, `DONE STATUS:OK` |
| 5 | `ActScan` | `disarmed_after` | `session_584.log` *(v2)* | `0 / 0` | **PASS:** Fail-closed `FGSCAN ERR TX_DISARMED`, `0` results |
| 6 | `BLEObs` | `ble` | `session_575.log` | `0 / 0` | **PASS:** `180 adv / 26 uniq` |
| 7 | `LTEScan` | `lte` | `session_576.log` | `0 / 0` | **PASS:** `RAT:LTE BURSTS:12 PAPR_X10:134` |
| 8 | `NRScan` | `nr` | `session_577.log` | `0 / 0` | **PASS:** `RAT:NR BURSTS:8 PAPR_X10:8` |
| 9 | `CSIPSum` | `csi` | `session_578.log` | `0 / 0` | **PASS:** `2` summaries, **`0` ramp hits** (`964/626`, `1016/744`) |
| 10 | `SDRIQ` | `sdriq` | `session_579.log` | `0 / 0` | **PASS:** `4,096 B` CRC32 `ac598812` **OK** |

## 5. Polish Fixes Verified (All 3 Initial Issues Closed)

1. **`firmware/flipper_app/` (`EC3654F5...`):** Initial run (`session_570..574.log`, `140,636 B` FAP) hit `UERR code=EUNKNOWN` on the first TX because skipping startup `stopscan` left UART GPIO-init glitch bytes in S3's RX buffer. Fixed by sending harmless read-only `""` + `fgcap` flush (NO `stopscan`) -> **5/5 PASS (`session_580..584.log`)**.
2. **`tools/test_unified_r9.py:149`:** Updated from hardcoded `unified-r9-0` to `unified-r9-*` -> **`11/11 PASS` (`passed: true`)**.
3. **`tools/test_unified_r7.py:397`:** Fixed `UCYCLE count=5 wifi_first` -> `order=wifi_first` -> **`14/14 PASS` (`passed: true`)**.

Port state at completion: `COM5` closed cleanly back to single-CDC idle (`0483:5740`); ESP32-S3 left running `unified-r9-1` Lab TX+BLE (`1a4dbcfb...`, `850,000 B`, disarmed).
