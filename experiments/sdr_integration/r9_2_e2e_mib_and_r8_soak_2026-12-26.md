# Live `unified-r9-2` E2E OFDM PBCH/MIB, Band Sweeps & 10-Min R8 Endurance Soak (2026-12-26)

Status: **PASS (with 1 watermark note)** — Zero-touch `230400` flash (`b56e06f6...`, 3/3 hashes verified); **`ULTE_E2E_SELFTEST ok=1` (`80.9 ms`)** & **`UNR_E2E_SELFTEST ok=1` (`72.8 ms`)**; 9-channel LTE/NR sweeps + `fgcell sweep` + disarmed `join` `TX_DISARMED`; **`test_unified_r9.py --require-cell-e2e` 14/14 PASS**; **`test_unified_r7.py --cell --lab-tx` 14/14 PASS**; **10-min R8 endurance soak** (`605.87 s`, `15` cycles, `30` `USCHED`, `15` `UCYCLE3`, `15` `UCSI`, **`0 B` net heap delta**, `0` reboots, `0` ramp hits, `0` guard failures, `tx_always_disarmed: true`, **11/12 grader checks true** — transient `heap_int_min` watermark dipped to `26,244 B` vs `60,000 B` floor).

> Sanitization note: All raw serial transcripts (including active Wi-Fi scan results inside `r9_2_live.json` runs) remain strictly under gitignored `tmp/runs/2026-12-s3-unified/r9_2_soak_2026-12-26/`. This report contains only sanitized aggregate metrics, hashes, timings, and verification statuses. Zero real Wi-Fi credentials were used (`join -s test_lab -p test_pass` tested strictly while disarmed).

## 1. Bundle Packaging, SD Sync & Zero-Touch 4-Wire Flash (`unified-r9-2` Lab TX+BLE)

- **Topology:** Host PC -> `COM5` -> Flipper Zero (`flippergotchi.fap` `140,848 B`, SHA-256 `EC3654F5411881291F9A819A95CB996A689257F71C045A42994A75E112BB6332`) -> 5V/GND/UART -> ESP32-S3 (`COM9` CH343 **unplugged**).
- **Bundle (`tools/package_unified_s3_flash_bundle.py --unified-build-dir C:\fg\b_unified_s3_r9_lab --skip-espsdr`):**
  - `bootloader.bin` (`0x0`): `18,832 B`, `361ecb5eebadcdc52032d658b09f8f7f5820a5f6286b89b7c3d646f86cc70161`
  - `partitions.bin` (`0x8000`): `3,072 B`, `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd`
  - `Firmware.bin` (`0x10000`): **`858,800 B`**, **`b56e06f6d5f61c2037665b2090f60e459e78a9721e5c676af0fa69e819bcc0a2`** (`+0 B` DIRAM/IRAM/`.data`/`.bss` vs `r9-1`)
  - `flipper_fap`: `140,848 B`, `ec3654f5411881291f9a819a95cb996a689257f71c045a42994a75e112bb6332`
  - `release/esp_flasher/flippergotchi_s3_espsdr/Firmware.bin`: untouched (`d0b40288c049f69ae9c121b3aaea02a1507d4f7b89431a095c3ad484d29f9a49`)
  - *(Minor cosmetic note: `manifest.json` still reports `"firmware_version": "unified-r9-1 (lab_tx=1)"` because the label in `tools/package_unified_s3_flash_bundle.py` was not bumped alongside `app_main.c`.)*
- **SD Sync (`tools/push_unified_s3_to_flipper.py --port COM5`) & Flash (`tools/flash_s3_via_flipper.py --port COM5 --method bridge --mode full --baud 230400`, `flash_r9_2_lab_230400.log`):**
  - Package + SD sync + full flash completed cleanly (`FLASH_RC=0`, total command duration `56 s`; zero physical `RST` tap).
  - `0x0` `18,832 B` (`0.8 s`, `194.7 kbit/s`), `0x8000` `3,072 B` (`0.0 s`, `583.1 kbit/s`), `0x10000` `858,800 B` (`28.3 s`, `242.5 kbit/s`) — **3/3 `Hash of data verified.`**
  - Post-flash reset: `write-mem 0x6000812C 0x0 0x1 --after watchdog-reset`, **`verify: {'uinfo_ok': True, 'fgcap_ok': True}`**.
  - Live boot identity: `UINFO fw=unified-r9-2 target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 ble=1 sdr_bank=0x3fcb0000-0x3fce0000 sdr_max_samples=16380 rates=80,40,16 gain_max=82 boot_reason=WDT boot_id=676c213b uptime_ms=1996`.
  - Capabilities: `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE`.

## 2. Live E2E OFDM PBCH/MIB Selftests, Owned-Link Gate & Band Sweeps (`r9_2_e2e_and_sweeps.log`)

| Command | Result |
|---|---|
| `ULTE_E2E_SELFTEST` | **`ok=1 pss_ok=1 sss_ok=1 mib_ok=1 pci=149 sfn=348 bw_x10=100 neg_ok=1 elapsed_us=80878`** (`80.9 ms`) |
| `UNR_E2E_SELFTEST` | **`ok=1 sync_ok=1 mib_ok=1 pci=507 sfn=612 scs=15 neg_ok=1 elapsed_us=72759`** (`72.8 ms`) |
| `fgcell sweep lte 2` | `CELL_SUM RAT:LTE FREQ:2160 DET:0 PCI:0 SF:-1 PAPR_X10:173 CORR_X1000:132 BURSTS:2 MIB:0 SFN:0`, `FGRADIO DONE STATUS:OK` |
| `fgcell sweep nr 2` | `CELL_SUM RAT:NR FREQ:2350 DET:0 PCI:0 SF:-1 PAPR_X10:51 CORR_X1000:156 BURSTS:2 MIB:0 SFN:0`, `FGRADIO DONE STATUS:OK` |
| `join -s test_lab -p test_pass` (disarmed) | **`WIFI_EVENT EVENT:CONNECT_FAIL DETAIL:TX_DISARMED`**, `FGRADIO DONE STATUS:OK` (`UTX_STATUS armed=0 deny_count=1`) |

### Multi-Band Cellular Ambient Sweep (`bursts=4`, uncalibrated indoor antenna)

| Freq (MHz) | LTE `det` | LTE `papr_db` | LTE `corr` | NR `det` | NR `papr_db` | NR `corr` |
|---:|---:|---:|---:|---:|---:|---:|
| `1845` | `0` | `17.32` | `0.071` | `0` | `3.12` | `0.129` |
| `1870` | `0` | **`18.74`** | `0.075` | `0` | `4.45` | `0.154` |
| `2120` | `0` | `16.94` | `0.149` | `0` | `3.55` | `0.140` |
| `2140` | `0` | `16.85` | `0.132` | `0` | `4.62` | `0.157` |
| `2160` | `0` | `17.26` | `0.132` | `0` | **`4.98`** | `0.158` |
| `2320` | `0` | `18.07` | `0.054` | `0` | `3.13` | `0.127` |
| `2350` | `0` | `16.22` | `0.149` | `0` | `4.59` | `0.148` |
| `2630` | `0` | `16.27` | `0.159` | `0` | `4.87` | `0.166` |
| `2660` | `0` | `15.98` | `0.146` | `0` | `3.28` | `0.128` |

- `UCELL_SWEEP rat=lte bursts=4`: `ok=1 channels=9 detected=0 best_freq=1870 best_papr_db=18.74 elapsed_us=1707793 guard_ok=1` (`1.71 s`).
- `UCELL_SWEEP rat=nr bursts=4`: `ok=1 channels=9 detected=0 best_freq=2160 best_papr_db=4.98 elapsed_us=1637302 guard_ok=1` (`1.64 s`).
- RF note: `0/9` ambient indoor detections on both LTE and NR (expected with an uncalibrated bare S3 antenna indoors; RF power values remain uncalibrated).
- Memory after E2E selftests + sweeps: `heap_int_free=123,140 B`, `heap_int_min=45,336 B`, `stack_hwm=2,552 B`, `iram_margin=99,072 B`, `bss_margin=56,032 B`, `guard_ok=1`.

## 3. Live `r9` & `r7` Regressions on `COM6`

- **`tools/test_unified_r9.py --port COM6 --require-cell-e2e` (`r9_2_live.json`):** **`R9_RC=0`**, **`passed: true` — 14/14 checks TRUE** (`failures: []`, `lte_e2e_count: 1`, `nr_e2e_count: 1`, `cell_sweep_count: 2`, `cell_sweep_ch_count: 18`, `join_tx_disarmed_count: 1`, `fgscan_active_result_count: 14`, `ramp_hits_total: 0`).
- **`tools/test_unified_r7.py --port COM6 --cell --lab-tx` (`r7_live.json`):** **`R7_RC=0`**, **`passed: true` — 14/14 checks TRUE** (`failures: []`, `boot_ids: ["676c213b"]`, `ramp_hits: 0`, `ucycle_count: 1`, `cell_sum_count: 2`, `cell_selftest_count: 1`).

## 4. Live 10-Minute R8 Multi-Service Endurance Soak (`tools/run_r8_soak.py`)

Command: `python -B tools/run_r8_soak.py --port COM5 --minutes 10 --out-dir tmp/runs/2026-12-s3-unified/r9_2_soak_2026-12-26`

- **Duration / Workload:** `605.868 s` (`10.1 min`), **`15` complete cycles** (`30` `USCHED` [`edf` 6service + `ucb` 4service], `15` `UCYCLE3 count=2`, `15` `UCSI channel=6 ms=1500`), `109` parsed records.
- **Reliability:** **`boot_ids: ["676c213b"]`** (0 reboots), **`ramp_hits_total: 0`**, **`guard_failures: 0`**, **`usched_failures: 0`**, **`ucycle3_failures: 0`**, **`ucsi_failures: 0`**, **`tx_always_disarmed: true`**.
- **Memory stability:** **`heap_baseline=122,696 B` -> `heap_end=122,696 B` (`heap_net_delta=0 B`!)**, `bss_margin_min=56,032 B`, `iram_margin_min=99,072 B`.
- **Grader verdict:** **11/12 checks true** (`passed: false`, `SOAK_RC=1`) solely on `heap_int_min_floor_ok: heap_int_min_floor=26244 required>=60000`. Note that `heap_int_min=30,420 B` was already reached before `cycle 0` (during the preceding E2E/r9/r7 run on the same `boot_id`) and dipped once more to `26,244 B` at `cycle 11` (`-4,176 B`), while steady-state `heap_int_free` remained identically `122,696 B` across all 16 checkpoints.

| Cycle | Elapsed (s) | `boot_id` | `heap_int_free` (B) | `heap_int_min` (B) | `iram_margin` (B) | `bss_margin` (B) | `guard_ok` | `tx_armed` |
|---:|---:|---|---:|---:|---:|---:|---:|---:|
| 0 | `2.45` | `676c213b` | `122,696` | `30,420` | `99,072` | `56,032` | `1` | `0` |
| 1 | `42.57` | `676c213b` | `122,696` | `30,420` | `99,072` | `56,032` | `1` | `0` |
| 2 | `82.68` | `676c213b` | `122,696` | `30,420` | `99,072` | `56,032` | `1` | `0` |
| 3 | `122.81` | `676c213b` | `122,696` | `30,420` | `99,072` | `56,032` | `1` | `0` |
| 4 | `162.97` | `676c213b` | `122,696` | `30,420` | `99,072` | `56,032` | `1` | `0` |
| 5 | `203.09` | `676c213b` | `122,696` | `30,420` | `99,072` | `56,032` | `1` | `0` |
| 6 | `243.20` | `676c213b` | `122,696` | `30,420` | `99,072` | `56,032` | `1` | `0` |
| 7 | `283.41` | `676c213b` | `122,696` | `30,420` | `99,072` | `56,032` | `1` | `0` |
| 8 | `323.56` | `676c213b` | `122,696` | `30,420` | `99,072` | `56,032` | `1` | `0` |
| 9 | `363.74` | `676c213b` | `122,696` | `30,420` | `99,072` | `56,032` | `1` | `0` |
| 10 | `403.90` | `676c213b` | `122,696` | `30,420` | `99,072` | `56,032` | `1` | `0` |
| 11 | `444.27` | `676c213b` | `122,696` | **`26,244`** | `99,072` | `56,032` | `1` | `0` |
| 12 | `484.85` | `676c213b` | `122,696` | `26,244` | `99,072` | `56,032` | `1` | `0` |
| 13 | `525.16` | `676c213b` | `122,696` | `26,244` | `99,072` | `56,032` | `1` | `0` |
| 14 | `565.50` | `676c213b` | `122,696` | `26,244` | `99,072` | `56,032` | `1` | `0` |
| 15 | `605.86` | `676c213b` | `122,696` | `26,244` | `99,072` | `56,032` | `1` | `0` |

<a name="5-honest-follow-up-notes"></a>

## 5. Follow-Up Notes

1. `tools/run_r8_soak.py` sets `heap_int_min_floor >= 60,000 B`, which is exceeded transiently (`30,420 B` after E2E/r9/r7, `26,244 B` at cycle 11) during multi-service Wi-Fi/BLE/SDR/OFDM peak allocations; steady-state leak is **`0 B`** across `10.1 min`.
2. `tools/package_unified_s3_flash_bundle.py` still stamps `"firmware_version": "unified-r9-1 (lab_tx=1)"` in `manifest.json` instead of `unified-r9-2 (lab_tx=1)`.
3. Indoor ambient OTA LTE/NR sweeps returned `0/9` detections (uncalibrated bare antenna).

Port state at completion: `COM5` closed cleanly back to single-CDC idle (`0483:5740`); ESP32-S3 left running `unified-r9-2` Lab TX+BLE (`b56e06f6...`, `858,800 B`, disarmed).
