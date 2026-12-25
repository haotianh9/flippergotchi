# R8 Passive BLE 5.0 Observer Overlay, Multi-Burst Cellular Scan, and `UCYCLE3` (Offline Build)

- **Date:** 2026-12-25
- **Firmware banner:** `fw=unified-r8-0`
- **Target / SDK:** ESP32-S3, ESP-IDF 6.1.1 (`C:\fg\esp-idf`), zero upstream IDF patches
- **Status:** Offline builds + static/unit checks **PASS**; live silicon testing is pending `@rf-hw` Phase B (`COM9`).
- **License:** `LicenseRef-MITNC-1.0` (`vendor/` untouched; existing §8.13 note on `sdr_rx.c` undocumented S3 dump registers remains unchanged)

## 1. Changes

1. **R5b passive observer-only BLE 5.0 overlay (`firmware/esp32_firmware/unified/sdkconfig.defaults.ble`):**
   - Enables `CONFIG_BT_ENABLED=y`, `CONFIG_BT_NIMBLE_ENABLED=y`, `CONFIG_BT_NIMBLE_ROLE_OBSERVER=y`, `CONFIG_BT_CTRL_BLE_MAX_ACT=1`, `CONFIG_FG_ENABLE_BLE_RX=y`.
   - Disables `CENTRAL`, `PERIPHERAL`, `BROADCASTER`, `GATT_CLIENT`, `GATT_SERVER`, and `CONFIG_BT_NIMBLE_SECURITY_ENABLE=n` (avoids the upstream ESP-IDF 6.1.1 `ble_hs.c:1189` `ble_sm_deinit` link error when `CENTRAL`/`PERIPHERAL=n` with zero IDF patches).
   - `components/ble_rx/Kconfig.projbuild` remains `default n` for the standard non-BLE build.
   - `components/ble_rx/ble_rx.c`: verified reusable across repeated `ble_rx_run()` calls (no `esp_bt_controller_mem_release()`, strictly `params.passive = 1`, clean `nimble_port_stop()` / 10 ms yield / `nimble_port_deinit()`, guard status populated on error paths too).
   - `no_tx.cmake`: extended post-build `nm` gate to also reject `ble_gap_adv_start`, `ble_gap_ext_adv_start`, and `ble_gap_connect`.
2. **Multi-burst cellular scanner (`ULTE_SCAN` / `UNR_SCAN`):**
   - Accepts optional `bursts=<1-20>` (default `12` LTE, `8` NR) under a **single** `sdr_rx_session_open()`/`sdr_rx_session_close()` lease so LO and AGC remain locked across bursts.
   - Decimates directly into caller-allocated `cap_re`/`cap_im` (`1024` complex float samples) with inline CRC32 inside the burst callback (only `+8 KiB` transient heap beyond scratch; zero 64 KiB dump copy, zero static working arrays in `cell_pss`/`nr_sync`).
   - Emits `bursts_tried`, `best_papr_db`, `best_corr`, `best_nid2`, `detected`, `pci`, `sf` (LTE), `snr_db`, `status`, `crc32`, `capture_us`, `elapsed_us` (retaining all `tools/test_unified_r7.py` fields).
3. **4-service coexistence harness (`UCYCLE3`):**
   - `UCYCLE3 count=<1-20> [channel=6] [ms=300] [freq=2437] [samples=4096] [ble_ms=400] [csi_ms=1500]`
   - Cycles Wi-Fi RX → SDR RX → BLE RX (cleanly skipped when `ble_rx_is_enabled()==false`) → Wi-Fi CSI (checking `0x6001cd0c` and `ramp_detected` via shared `run_ucsi_window()`), reporting per-cycle `UEVT3` and summary `UCYCLE3`.
4. **Tests:**
   - Updated `tests/test_unified_r7_cell_nr.py` banner assertion to `fw=unified-r8-0`.
   - Added `tests/test_unified_r8_multiservice.py` covering the BLE overlay, `Kconfig` default, `ble_rx.c` observer-only/reusability invariants, `no_tx.cmake` BLE TX regex, multi-burst scan + `UCYCLE3`, forbidden TX substrings, and zero static arrays in `cell_pss`/`nr_sync`.

## 2. Build Artifacts & Memory Margins

| Build | Directory | `unified_r2.bin` | SHA-256 | `bootloader.bin` SHA-256 | `partition-table.bin` SHA-256 | DIRAM Used / Remain | `_iram_end` Margin | `_data_end` Margin | `_bss_end` Margin |
|---|---|---:|---|---|---|---|---:|---:|---:|
| Non-BLE (`BLE:0`) | `C:\fg\b_unified_s3_r8` | `680,496 B` | `72529d73e89a31ae075ea92b4c1171226a9dac90267fe61b55000a1ffe0b07c7` | `c696fcd7c91ee5ea0940ba1dbf2ab4778ffe8733e00271b1fa09488a535d2b2a` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | `82,813 / 258,947 B` (`24.23%`, `+0 B` vs `r5`–`r7-3`) | `121,600 B` (`0x40382500`) | `99,814 B` (`0x3fc97a1a`) | `80,912 B` (`0x3fc9c3f0`) |
| 4-Service BLE (`BLE:1`) | `C:\fg\b_unified_s3_r8_ble` | `813,264 B` | `7e2b837b9999fd25ab05d18f892f6ac322afae7fc0ceccf759c8d8b98f80e903` | `814a15608b58bc6bcad4f3caf3fcd0687501cb4de76de1f866dd37df70215c40` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | `107,533 / 234,227 B` (`31.46%`, `+24,720 B` vs non-BLE) | `99,072 B` (`0x40387d00`) | `76,014 B` (`0x3fc9d712`) | `56,128 B` (`0x3fca24c0`) |

Guard limits: `_iram_end <= 0x403a0000`, `_data_end <= 0x3fcb0000`, `_bss_end <= 0x3fcb0000` (192 KiB S3 RF dump banks reserved via `SOC_RESERVE_MEMORY_REGION`).

## 3. Offline Verification

- `no_tx.cmake`: **PASS** on both `C:\fg\b_unified_s3_r8\unified_r2.elf` and `C:\fg\b_unified_s3_r8_ble\unified_r2.elf`.
- `xtensa-esp32s3-elf-nm` (`T`/`W` forbidden TX/connect check incl. `ble_gap_adv_start`, `ble_gap_ext_adv_start`, `ble_gap_connect`): **0 matches** on both ELFs.
- Required symbols present: `reserved_region_s3_rf_dump`, `fg_lte_rx_scan`, `fg_lte_sss_detect`, `fg_nr_rx_scan`, `fg_nr_sync_detect` (both ELFs), and `ble_gap_disc` (`r8_ble` ELF).
- Unit tests (`test_unified_r2_host`, `test_unified_r3_r4`, `test_unified_r5`, `test_unified_r6_pss`, `test_unified_r7_cell_nr`, `test_unified_r7_driver`, `test_unified_r8_multiservice`): **52/52 OK** (`1.353 s`).
