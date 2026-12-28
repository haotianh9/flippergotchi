# FlipperGotchi Unified Radio OS Campaign Summary (R0–R9, 2026-12-25)

- **Scope:** End-to-end engineering closeout for ESP32-S3 Unified Radio OS (`R0`–`R9`, ESP-IDF `v6.1.1`, zero upstream IDF patches) and Flipper Zero (`COM5` ↔ `GPIO43/44`) integration.
- **License:** `LicenseRef-MITNC-1.0` (`vendor/` untouched; 8/8 submodules clean; §8.13 licensing note remains open for undocumented S3 dump registers in `sdr_rx.c`).
- **Safety:** Strictly receive-only across Wi-Fi RX, raw-IQ RX-SDR, passive Wi-Fi CSI, passive BLE 5.0 observer, and clean-room LTE/NR PSS/SSS/PBCH/MIB. `no_tx.cmake` + `xtensa-esp32s3-elf-nm` report **0 forbidden Wi-Fi/SDR/BLE TX or connect symbols** on every built unified ELF.
- **Sanitization:** Zero raw captures, SSIDs, MAC addresses, advertising payloads, or passphrases appear in this summary. Raw transcripts reside strictly under gitignored `tmp/`.
- **Repo baseline:** `30b3998` (Milestone 14) + Milestone 15 live 4-wire Flipper→S3 flashing proofs & 9-action coexistence loop (detailed in §6 and [flipper_s3_self_update_and_cell_2026-12-25.md](flipper_s3_self_update_and_cell_2026-12-25.md)).

## 1. Milestone & Firmware Progression (R0–R8-3)

| Milestone | Commit | Firmware / Artifact | `unified_r2.bin` Size & SHA-256 (prefix) | Key Verified Outcome |
|---|---|---|---|---|
| **R0** | `d6884ee` | Offline feasibility & S3 memory baseline | Build-only | Fixed `SOC_RESERVE_MEMORY_REGION` (`0x3fcb0000..0x3fce0000`, 192 KiB) & guard assertions confirmed. |
| **R2** | `d6884ee` | `unified-r2` (`COM9`) | `8fe2b59a...` | 43/43 non-overlapping Wi-Fi/RX-SDR leases, 0 resets, 0 B warm drift. |
| **R2 compat** | `beb9365` | `unified_r2.bin` (`COM5` ↔ S3) | `337f06f3...` | 10/10 `COM9` + **23/23 live Flipper `COM5` sessions** (`session_325..347`, 0 drops, `SDRSpec`/`SDRIQ`/`Beacon`/`APScan`/`Packet`). |
| **R3 + R4** | `f9f756b` | `unified-r4-1` | `660,400 B` / `f8ef672d...` | `radio_kernel` + shared `dsp` + immutable `obs_v1` ring; **22/22 Flipper soak** (`session_348..369`, 180 s Walk, 30 s `SDRSpec` `4.00 FPS`). |
| **R5 + R6** | `afb93ca` | `unified-r5-1` / `r6` | `664,704 B` / `33f190eb...`; `666,528 B` / `44bd4f04...` | R5a `CSI_SUM`, R5b `UBLE` probe, `fg_phy_abi.h`, clean-room LTE PSS (`69.1 ms`); **152-transition check** + **36/36 Flipper `r6` live** (`session_403..438`). |
| **R7-3** | `d04d943` | `unified-r7-3` | `677,840 B` / `9787dbdb...` | **CSI `0x6001cd0c` ramp bug root-caused & fixed**; 504-PCI LTE SSS + 1008-PCI NR PSS/SSS; **12/12 `test_unified_r7.py`**, **202-transition soak**, live `UBOOTLOADER confirm=1`. |
| **R8-0** | `7a92ee0` | `unified-r8-0` (`BLE:1`) | `813,264 B` / `7e2b837b...` | **4-service RX-only NimBLE unlocked** (zero IDF patches via `CONFIG_BT_NIMBLE_SECURITY_ENABLE=n`); `UBLE` 126 adv/27 uniq, 2× `UCYCLE3 count=5`, **43/43 Flipper live** (`session_439..481`, `1,200`-frame waterfall `SEQ:0..1199`). |
| **R8-1 / R8-2** | `d6c68f6` | `unified-r8-2` (`BLE:1`) | `821,072 B` / `786bec72...` | Clean-room C **LTE PBCH/MIB** (`82.6 ms`, `6,552 B`) & **5G NR Polar CA-SCL `L=4` PBCH/MIB** (`43.0 ms`, `24,096 B`), `ble -start [ms]` `BLE_SUM`; **8/8 selftests `ok=1`**, **17/17 `test_unified_r7.py`**, **43/43 Flipper `BLEObs` live** (`session_482..524`, `9/9` `BLEObs`, `57/57` `CSI_SUM`, `0` ramp hits, `820/820` `SDRSpec`). |
| **R8-3** | `30b3998` | `unified-r8-3` (`BLE:1`) | `822,016 B` / `532da4e0...` | Flipper-compatible `fgcell lte|nr|selftest` (`CELL_SUM`/`CELL_SELFTEST`), non-BLE `b_unified_s3_r8_cell` (`689,120 B`, `12541cdc...`, `+0 B` DIRAM) & BLE `b_unified_s3_r8_cell_ble` (`+16 B` DIRAM); **19/19 `test_unified_r7.py --cell` PASS**, **5/5 MD5 SD sync**, rebuilt bridge FAP `139,936 B` (`403C63EF...`), dual-CDC `COM6` bridge verified at `115200`/`230400`. |

*(Restore bundle `release/esp_flasher/flippergotchi_s3_espsdr/Firmware.bin` remains untouched at `675,056 B`, `d0b40288...`.)*

## 2. Key Technical Breakthroughs

1. **ESP-IDF 6.1.1 / ESP32-S3 `0x6001cd0c` CSI Byte-Ramp Root Cause & Fix (`r7-0` → `r7-3`):**
   - `register_chipv7_phy()` clears bits 10–11 (`0x00000c00`) of `0x6001cd0c` once per boot (`0x17`). After Wi-Fi power-down/re-init, `0x6001cd0c` reverts to `0x00000c00` and `phy_wakeup_init()` / `phy_chan_dump_cfg()` leave `0x00000c07`, locking CSI payloads to a linear byte ramp (`AMP_MEAN_X100:4527 / AMP_STD_X100:2611`).
   - Surgical fix: `REG_CLR_BIT(0x6001cd0cU, 0x00000c00U)` in `wifi_rx_csi_start()` (plus `saved_dump_ctrl` ROM teardown in `sdr_rx.c`). Result: **`0` ramp hits** across 202 transitions (`r7-3`), `r8-0` (`115/115` `CSI_SUM`), `r8-2` (`57/57` `CSI_SUM`), and `r8-3` (`12/12` `UCSI` + `UCYCLE3`).
2. **Zero-Patch Passive BLE 5.0 Observer (`sdkconfig.defaults.ble`):**
   - Disabling `CONFIG_BT_NIMBLE_SECURITY_ENABLE=n` avoids the upstream ESP-IDF 6.1.1 `ble_hs.c:1189` `ble_sm_deinit()` link error when `CENTRAL`/`PERIPHERAL=n`, unlocking 4-service passive coexistence with `DIRAM = 107,549 / 341,760 B` (`_bss_end` margin `56,112 B`, `_iram_end` margin `99,072 B` on `r8-3` BLE).
   - `no_tx.cmake` enforces zero `ble_gap_adv_start`, `ble_gap_ext_adv_start`, or `ble_gap_connect` symbols alongside Wi-Fi and SDR TX symbols.
3. **Clean-Room Embedded Cellular Sync & MIB Suite (`LicenseRef-MITNC-1.0`):**
   - All working buffers are caller-owned (**zero mutable static working arrays** in `components/cell_pss/` and `components/nr_sync/`).
   - Measured on-silicon ESP32-S3 (`240 MHz`) selftests (`8/8 ok=1` in `r8-2` and `r8-3`): `ULTE_PSS` `69.2 ms` (`18,436 B`), `ULTE_CELL` `87.5 ms` (`18,436 B`), `ULTE_MIB` `82.6 ms` (`6,552 B`), `UNR_SYNC` `73.3 ms` (`24,580 B`), `UNR_MIB` CA-SCL `L=4` `43.0 ms` (`24,096 B`), plus `UTASK`/`UDSP`/`UOBS`.
   - Exact golden-vector parity verified against `analysis/cell_nr_vectors.py`, `analysis/lte_mib_vectors.py`, and `analysis/nr_mib_vectors.py`.
4. **Flipper-to-S3 Flashing Architecture (`30b3998` + M15 `watchdog-reset` fix):**
   - Eliminated 5V OTG drop-on-exit (with UAF fix capturing `keep_otg` before `flippergotchi_app_free()`), added dual-CDC `uart_bridge.{h,c}` (`bridge=1`), `ESPBoot`/`ESPPwr`, CH343 contention guard, `push_unified_s3_to_flipper.py` (5/5 MD5 SD sync), and `flash_s3_via_flipper.py` (`--method bridge` and `--method esp-flasher` with verified 0xchocolate Browse indices `0, 2, 3, 6, 8, 9` and `COM5` single↔dual CDC re-enumeration reopen).
   - **Zero-wire post-flash reboot (M15):** On the 4-wire harness, `power 5v 0/1` (`ESPPwr`) does not cleanly cold-reset S3 due to UART TX back-powering/cap hold; running `esptool write-flash --after no-reset` followed by `write-mem 0x6000812C 0x0 0x1 --after watchdog-reset` (clearing `RTC_CNTL_FORCE_DOWNLOAD_BOOT` bit 0 while keeping the stub alive) cleanly reboots straight into `unified-r8-3` (`boot_reason=TASK_WDT`) with zero physical `RST` tap and zero 5V drop.

## 3. Cumulative Live Hardware Verification Snapshot (through M14)

- **Flipper `COM5` ↔ S3 Unified sessions (`session_325..524` + M15 `session_529..561`):** **233 verified live sessions** (`200` through M14 + `6` standalone cellular + `27` 9-action coexistence in M15) with **`0` UART drops, `0` parser errors, `0` unplanned S3 reboots**, and **`0` `4527/2611` CSI ramp hits** on all `r7-3`+ images.
- **Direct `COM9` coexistence & selftest proofs:** `r7-3` 202 transitions (`heap_int_delta=0`), `r8-0` `12/12`, `r8-1` `15/15`, `r8-2` `17/17` (`heap_int_min=57,952 B`, `stack_hwm=2,504 B`), `r8-3` **`19/19` `--cell`** (`heap_int_min=64,600 B`, `stack_hwm=2,488 B`, `guard_b0=b1=b2=1`).
- **Continuous `SDRSpec` & Walk Surveys:** unbroken `SEQ:0..1199` (`5×60 s` in `r8-0`) and `SEQ:0..819` (`r8-2`) at exact **`4.00 FPS`**; Walk surveys verified end-to-end (`verify_walk_manifest.py` OK, `50–53` BSSIDs, `0` drops).
- **Repo verification gate (`30b3998`):** **231/231 unit tests OK**, `8/8` submodules clean, `check_doc_links.py` (`145` md), `check_no_secrets.py` (`867` files), `check_reward_parity.py`, `verify_evidence_manifest.py` (`6/6`), `git diff --check` exit `0`.

## 4. R9 Hardware-Grounded Replay Benchmark *(SIMULATED)*

- **Tool:** `analysis/r9_hardware_replay.py` (`tests/test_r9_hardware_replay.py`, `--selftest` OK).
- **Tagging:** Every record is explicitly stamped `"simulated": true`, `"parameter_source": "measured_s3_hardware"` — discrete-event replay driven by measured M7–M13 ESP32-S3 timings, **NOT live simultaneous RF capture**.
- **Byte-identical determinism check (M15):** Two independent runs (`--budget-s 60 --seeds 5 --json-out tmp/r9_replay_{a,b}.json`) produced identical **`121,970 B`** files, SHA-256 **`b1e295950674136c5f30d22290918a5b93466bd9e8f56db52c41c192190f8a37`**.
- **Measured overhead inputs (ms, acquire / release):** `wifi_rx` `8.432 / 3.096`, `sdr_rx` `3.850 / 0.310`, `ble_rx` `40.835 / 10.000`, `wifi_csi` `8.432 / 3.096`, `lte_scan` `3.850 / 0.310` (`423.988 ms` 12-burst total), `nr_scan` `3.850 / 0.310` (`127.589 ms` 8-burst total).

| Profile (`60 s × 5 seeds`) | Policy | Mean Leases | Active Dwell % | Overhead Tax % | Utility/s | Total Misses | Max Revisit (ms) |
|---|---|---:|---:|---:|---:|---:|---:|
| `4service` | `fixed_cycle3` / `round_robin` | `187.0` | `93.86%` | `6.13%` | `12.12` | `0` | `1,279.0` |
| `4service` | `deadline_edf` | `232.0` | `93.65%` | `6.35%` | `12.44` | `0` | `1,595.7` |
| `4service` | `adaptive_ucb` | `1,153.4` | `96.71%` | `3.29%` | `20.04` | `64` | `13,015.5` |
| `6service_cell` | `fixed_cycle3` / `round_robin` | `196.0` | `95.25%` | `4.75%` | `8.85` | `160` | `1,830.6` |
| `6service_cell` | `deadline_edf` | `230.0` | `94.47%` | `5.53%` | `10.39` | `5` | `4,264.9` |
| `6service_cell` | `adaptive_ucb` | `1,160.6` | `96.66%` | `3.34%` | `19.69` | `97` | `27,045.9` |

*(For comparison, the earlier synthetic `analysis/radio_os_scheduler.py` simulation reported `+71.42%` `mixed_dynamic`, `+332.64%` `lte_sparse`, and `+2.54%` `uniform_control` vs `round_robin` — also strictly `"simulated": true`.)*

<a name="5-honest-open-items"></a>

## 5. Open Items

1. **60-minute continuous thermal/endurance soak:** not yet executed (longest verified runs so far: 10-min Walk, 5×60 s `SDRSpec`, 202-transition `UCYCLE`).
2. **Live over-the-air cellular cell decode:** indoor scans with no resonant cellular antenna returned `detected=0 status=-5` (expected; requires Band 1/3/7/40 antenna or strong downlink / wired vector bench).
3. **On-device R9 adaptive scheduler A/B trials:** `analysis/r9_hardware_replay.py` and `analysis/radio_os_scheduler.py` are offline replays/simulations (`"simulated": true`); deploying the winning policy onto `radio_kernel` for live A/B evaluation remains future work.
4. **Licensing (§8.13):** `sdr_rx.c` references undocumented S3 RF dump registers informed by read-only `vendor/` analysis; confirm provenance/distribution license gate before any external binary redistribution.
5. **Stack headroom & calibration:** `r8-3` BLE `stack_hwm` reached `2,488 B` (`heap_int_min=64,600 B`); monitor stack depth before adding larger frames. All RF power metrics remain **uncalibrated**.

## 6. Milestone 15 Live 4-Wire Flipper→S3 Flashing & 9-Action Loop

Detailed report: [flipper_s3_self_update_and_cell_2026-12-25.md](flipper_s3_self_update_and_cell_2026-12-25.md) (`COM5` only, `COM9` unplugged; raw logs under `tmp/flipper_s3_m15_2026-12-25/`).

- **Live Proof 1 (`bridge`, `app-only`, `115200`):** **PASS** (`RC=0`, `72.98 s`, `0x10000` `822,016 B` in `53.2 s` @ `123.7 kbit/s`, `Hash of data verified.`, `watchdog-reset`, `verify: {'uinfo_ok': True, 'fgcap_ok': True}`, `boot_reason=WDT`, `boot_id=3f130d38`, **zero `RST` tap**).
- **Live Proof 2 (`bridge`, `full`, `230400`):** **PASS** (`RC=0`, `59.10 s`, dynamic baud upgrade to `230400`, `0x0` `18,832 B` `0.8 s` + `0x8000` `3,072 B` `0.0 s` + `0x10000` `822,016 B` `30.4 s` @ `216.1 kbit/s`, **3/3 `Hash of data verified.`**, `clear_dl_rc=0`, `reset_path='watchdog-reset'`, `verify: {'uinfo_ok': True, 'fgcap_ok': True}`, `boot_reason=TASK_WDT`, `boot_id=14e8ec1b`, **zero `RST` tap**). Recommended zero-touch 4-wire Flipper→S3 update path.
- **Live Proof 3 (`esp-flasher`, `app-only`, `--flash-wait 180`):** **PARTIAL** (`RC=0`, `215.53 s`; picker indices `(2, 1)` matched live FAT order `[2] flippergotchi_s3_unified` / `[1] Firmware.bin`, but post-exit `clear-force-dl` returned `rc=2` `No serial data received` and `verify: {'uinfo_ok': False, 'fgcap_ok': False}` — likely `esp_flasher.fap` drops 5V OTG on exit triggering the same back-powered silent state as `power 5v 0/1`, awaiting one physical `RST` tap / screen check).
- **Live Proof 4A (Standalone `3× LTEScan` + `3× NRScan`, `session_529..534`):** **6/6 PASS** (`CELL_SUM` raw + `cell_summary` JSONL; `LTEScan` `BURSTS:12` `PAPR_X10: 188/175/169`, `CORR_X1000: 31/85/157`; `NRScan` `BURSTS:8` `PAPR_X10: 7/14/9`, `CORR_X1000: 96/104/97`; `0` drops, `0` parse errors).
- **Live Proof 4B (27-run 9-action 4-radio coexistence loop, `session_535..561`):** **27/27 PASS** (`3 × {APScan, Beacon, CSIPSum, SDRSpec, SDRPwr, SDRIQ, BLEObs, LTEScan, NRScan}`, `0` drops, `0` parse errors, `0` `rx_zero`, `0` reboots):
  - `CSIPSum`: **3/3** (`4` frames: `1066/613`, `1031/726`, `896/609`, `1014/612`, **`0` ramp hits**)
  - `SDRSpec`: **3/3** (**`60/60` unbroken `SEQ:0..59`**)
  - `SDRIQ`: **3/3** (`4,096 B` CRC32 OK: `d452dfd3`, `1b98a32f`, `d85e0a7e`)
  - `BLEObs`: **3/3** (`171/26`, `175/23`, `166/29` adv/uniq)
  - `LTEScan`: **3/3** (`PAPR_X10: 178/168/170`, `BURSTS:12`)
  - `NRScan`: **3/3** (`PAPR_X10: 6/6/12`, `BURSTS:8`)
- **4-wire `power 5v 0/1` (`ESPPwr`) note:** confirmed on silicon (`session_526`) that Flipper 5V cycling does not cleanly cold-reset S3 on the 4-wire harness (UART TX back-powering/cap hold); use `bridge` + `watchdog-reset` for zero-touch flashing/reboots.
