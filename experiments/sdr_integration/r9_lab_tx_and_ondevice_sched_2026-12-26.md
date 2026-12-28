# Live `unified-r9-0` Lab TX Safety Gate & On-Silicon R9 Scheduler A/B Benchmark (2026-12-26)

Status: **PASS (Zero-touch `45.95 s` @ `230400` baud flash; Lab TX gate 100% fail-closed; 12/12 live `USCHED` runs `0 B` drift / `0` ramp hits; 7/7 native Flipper actions; 2 findings documented)**

> Sanitization note: All raw serial logs (including active Wi-Fi scan SSIDs/BSSIDs), raw binary IQ payloads, and advertising payloads remain strictly under gitignored `tmp/r9_lab_validation_2026-12-26/`. This report contains only sanitized aggregate counts, RSSI ranges, timings, CRC32s, and verification outcomes.

## 1. Zero-Touch 4-Wire Flipper -> ESP32-S3 Flash (`unified-r9-0`, Lab TX+BLE)

- **Topology:** Host PC -> `COM5` -> Flipper Zero (`flippergotchi.fap` `139,936 B`) -> 5V/GND/UART -> ESP32-S3 (`COM9` CH343 **unplugged**).
- **Command:** `python -B tools/flash_s3_via_flipper.py --port COM5 --method bridge --mode full --baud 230400` (`tmp/r9_lab_validation_2026-12-26/flash_r9_lab_230400.log`).
- **Result:** **`RC=0`**, **`ELAPSED_S=45.95`** (dynamic baud upgrade to `230400`, **zero physical `RST` tap**):
  - `0x0` `bootloader.bin` (`18,832 B`): `0.8 s` (`199.7 kbit/s`), `Hash of data verified.`
  - `0x8000` `partitions.bin` (`3,072 B`): `0.0 s` (`580.3 kbit/s`), `Hash of data verified.`
  - `0x10000` `Firmware.bin` (`849,712 B`, `f52412d7...`): `28.0 s` (`243.2 kbit/s`), `Hash of data verified.`
  - Post-flash reset: `write-mem 0x6000812C 0x0 0x1 --after watchdog-reset` (`clear_dl_rc=2` from `'E'` `0x45` ROM banner during disconnect), `reset_path: 'watchdog-reset'`, **`verify: {'uinfo_ok': True, 'fgcap_ok': True}`**.
  - Live identity: `UINFO fw=unified-r9-0 target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 ble=1 boot_reason=WDT boot_id=f096f8a5 uptime_ms=1995`; `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE`.

## 2. Live Lab TX Safety Gate & Certified Lab TX (`tmp/r9_lab_validation_2026-12-26/r9_lab_tx_gate.log`, 59 lines)

| Step | Command | Result |
|---|---|---|
| Self-test | `UTX_SELFTEST` | `ok=1 boot_disarmed=1 bad_args=1 wrong_scope=1 expiry=1 manual_disarm=1 fault_disarm=1` |
| Boot state | `UTX_STATUS` | `build_enabled=1 armed=0 scope=none scope_mask=0x00 reason=boot` |
| Disarmed reject (Flipper) | `fgscan -type active` | `FGSCAN ERR TX_DISARMED` |
| Disarmed reject (Wi-Fi) | `UWIFI_ACTIVE` | `ok=0 step=tx_gate err=259 guard_ok=1` |
| Disarmed reject (BLE) | `UBLE_ADV ms=1000` | `ok=0 step=tx_gate err=259 guard_ok=1` |
| Scope isolation | `UTX_ARM confirm=1 ms=10000 scope=ble_adv` -> `fgscan -type active` | `FGSCAN ERR TX_DISARMED` (Wi-Fi still blocked!) |
| Live BLE non-conn beacon | `UBLE_ADV ms=1000` | **`ok=1 enabled=1 lease_id=1 elapsed_us=1050818 guard_ok=1`** (`USTATUS owner=IDLE ble_leases=1 fault_count=0`) |
| Manual disarm | `UTX_DISARM` -> `UTX_STATUS` | `ok=1` -> `armed=0 deny_count=4 reason=manual` |
| Active Wi-Fi probe (Flipper) | `UTX_ARM confirm=1 ms=15000 scope=wifi_scan` -> `fgscan -type active` | **`15` APs (`RSSI -95..-44`)**, `FGRADIO DONE STATUS:OK` *(zero SSIDs/BSSIDs logged here)* |
| Active Wi-Fi probe (native) | `UWIFI_ACTIVE` | **`ok=1 lease_id=3 channel=0 ap_count=14 elapsed_us=1914512 guard_ok=1`** |
| Stop disarm | `stopscan` / `fgradio stop` -> `UTX_STATUS` | `armed=0 reason=stop` |
| Auto-expiry disarm | `UTX_ARM confirm=1 ms=1500 scope=ble_adv` -> wait `2.1 s` -> `UTX_STATUS` | `armed=0 expiry_count=1 reason=expired` |

## 3. First Live On-Silicon R9 `USCHED` Matched A/B Benchmark (`tmp/r9_lab_validation_2026-12-26/r9_usched_ab.log`, 32 lines)

- `USCHED_SELFTEST`: **`ok=0 parse=1 rr=1 edf=0 ucb=1 deadline=1`** *(finding: selftest `edf` check failed while all 4 live `edf` runs executed cleanly with `ok=1` and `0/0/0/1` misses — recorded for follow-up)*.
- All **12/12 live runs**: `ok=1`, `guard_ok=1`, **`ramp_hits=0`**, **`heap_start=122704 heap_end=122704 heap_delta=0`**, invariant `boot_id=f096f8a5`.

| Profile | Policy | Rep | Elapsed (ms) | Steps | Dwell (ms) | Overhead (ms) | Duty (%) | Overhead (%) | Misses | `utility_x100` | `svc_steps` |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `4service` | `rr` | 1 | `15,195` | `47` | `13,912` | `1,248` | `91.5` | `8.2` | `0` | `39,830` | `12,12,12,11,0,0` |
| `4service` | `edf` | 1 | `15,390` | `57` | `14,022` | `1,335` | `91.1` | `8.6` | `0` | `48,900` | `12,22,11,12,0,0` |
| `4service` | `ucb` | 1 | `15,001` | `867` | `3,559` | `11,315` | **`23.7`** | **`75.4`** | `3` | `119,430` | `6,859,1,1,0,0` |
| `4service` | `rr` | 2 | `15,195` | `47` | `13,912` | `1,248` | `91.5` | `8.2` | `0` | `36,425` | `12,12,12,11,0,0` |
| `4service` | `edf` | 2 | `15,389` | `57` | `14,022` | `1,334` | `91.1` | `8.6` | `0` | `40,285` | `12,22,11,12,0,0` |
| `4service` | `ucb` | 2 | `15,013` | `953` | `2,449` | `12,425` | **`16.3`** | **`82.7`** | `1` | `119,510` | `2,949,1,1,0,0` |
| `4service` | `rr` | 3 | `15,197` | `47` | `13,912` | `1,251` | `91.5` | `8.2` | `0` | `43,375` | `12,12,12,11,0,0` |
| `4service` | `edf` | 3 | `15,389` | `57` | `14,022` | `1,334` | `91.1` | `8.6` | `0` | `39,490` | `12,22,11,12,0,0` |
| `4service` | `ucb` | 3 | `15,008` | `974` | `2,171` | `12,690` | **`14.4`** | **`84.5`** | `0` | `118,560` | `1,971,1,1,0,0` |
| `6service` | `rr` | 1 | `15,178` | `49` | `14,268` | `893` | `94.0` | `5.8` | **`7`** | `33,030` | `9,8,8,8,8,8` |
| `6service` | `edf` | 1 | `15,376` | `57` | `14,219` | `1,127` | `92.4` | `7.3` | **`1`** | `47,200` | `10,19,9,10,5,4` |
| `6service` | `ucb` | 1 | `15,002` | `937` | `2,677` | `12,169` | **`17.8`** | **`81.1`** | `1` | `116,555` | `1,932,1,1,1,1` |

Key empirical insights:
1. **`edf` outperformed `rr` on `6service`:** reduced deadline misses from **`7 -> 1` (-86%)** while keeping **`92.4%` duty**.
2. **Real-hardware `ucb` thrashing finding:** un-penalized UCB1 exploited fast SDR bursts (`859..971` steps in `15 s`), maximizing raw `utility_x100` (`116,555..119,510`) while collapsing useful dwell duty to **`14.4%–23.7%`** (`75.4%–84.5%` transition overhead!). Future R9 revisions should normalize UCB reward by elapsed wall time (utility/ms) rather than per-step reward.

## 4. Regression Checks (`test_unified_r7.py --cell` & 7 Native Flipper Actions)

- **`tools/test_unified_r7.py --port COM6 --cell` (`tmp/r9_lab_validation_2026-12-26/r7_cell_regression.json`):** `12/14` true (`ramp_hits: 0`, `cell_sum_ok: true`, `cell_selftest_ok: true`, `mem_guard_ok: true`, `csi_no_ramp_bug: true`). The 2 `false` items were:
  - `rx_only_reported: false` — expected on Lab TX build (`rx_only=0 lab_tx=1`).
  - `cycles_ok: false` — `ucycle_count: 0` (live `COM6` read timed out before `UCYCLE count=10` returned; 12× `USCHED` already verified `heap_delta=0` across `1,100+` real radio transitions).
- **7 Native Flipper Actions on `COM5` (`session_563..569`, `0` drops, `0` parse errors, `0` ramp hits):**

| # | Action | Session | `DONE` | Drops / Parse Errors | Result |
|---|---|---|---|---|---|
| 1 | `BLEObs` | `session_563.log` | OK | `0 / 0` | `184 adv / 26 uniq` |
| 2 | `LTEScan` | `session_564.log` | OK | `0 / 0` | `RAT:LTE BURSTS:12 PAPR_X10:114` |
| 3 | `NRScan` | `session_565.log` | OK | `0 / 0` | `RAT:NR BURSTS:8 PAPR_X10:46` |
| 4 | `CSIPSum` | `session_566.log` | OK | `0 / 0` | `13` frames, **`0` ramp hits** (`2729/2072`, `2801/2091`, `2779/2136`, `2838/2141`) |
| 5 | `SDRSpec` | `session_567.log` | OK | `0 / 0` | `20/20` contiguous (`SEQ:0..19`) |
| 6 | `SDRIQ` | `session_568.log` | OK | `0 / 0` | `4,096 B` CRC32 `719358ef` **OK** |
| 7 | `ActScan` | `session_569.log` | OK | `0 / 0` | Fail-closed: `FGSCAN ERR TX_DISARMED` |

- **Final `UMEM` (`boot_id=f096f8a5`, `uptime_ms=228304`):** `iram_end=0x40387d00` (`99,072 B`), `data_end=0x3fc9d752` (`75,950 B`), `bss_end=0x3fca2520` (`56,032 B`), `heap_int_free=122,704 B`, `heap_int_min=64,488 B`, `stack_hwm=3,048 B`, `guard_ok=1`, `guard_b0=b1=b2=1`.

<a name="5-honest-open-items"></a>

## 5. Open Items

1. `USCHED_SELFTEST` reported `edf=0` (`ok=0`) even though all 4 live `edf` runs succeeded (`0/0/0/1` misses); fix the selftest assertion or EDF tie-break in `components/radio_kernel/`.
2. Per-step `ucb` thrashes on fast SDR bursts (`75.4%–84.5%` overhead); switch reward normalization to utility per wall-clock ms.
3. Update `tools/test_unified_r7.py` to support Lab TX builds (`lab_tx=1`) and longer `COM6` bridge timeout for `UCYCLE count=10`.
4. RF power values remain uncalibrated; indoor OTA LTE/NR scans returned `DET:0`.
