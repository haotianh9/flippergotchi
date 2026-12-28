# ESP32-S3 Unified R8 Hardware Validation: 202-Transition Soak, Software Download Mode & 4-Service BLE 5.0 Coexistence (2026-12-25)

Status: **PASS (Phase A + Phase B; 12/12 `tools/test_unified_r7.py`, `ramp_hits: 0`)**

> Sanitization note: All raw serial logs, BLE/Wi-Fi MAC addresses, SSIDs, advertising payloads, passphrases, and raw IQ captures remain strictly under gitignored `tmp/r8_s3_hw_2026-12-25/`. This report contains only sanitized metrics, register values, hashes, and verification outcomes.

## 1. Summary

| Phase | Firmware | Build | Key Result |
|---|---|---|---|
| **Phase A1** | `unified-r7-3` (`9787dbdb...`) | `C:\fg\b_unified_s3_r7_3` | **202 transitions** (`UCYCLE 50 wifi_first` + `50 sdr_first`) on single boot `943dead8`: `fault_count=0`, `heap_int_delta=0`, `cd0c=0x00000007`, `ramp_detected=0`. |
| **Phase A2** | `unified-r7-3` (`9787dbdb...`) | `C:\fg\b_unified_s3_r7_3` | Live `UBOOTLOADER confirm=1` -> `rst:0xc (RTC_SW_CPU_RST),boot:0x0 (DOWNLOAD)` -> `esptool --before no-reset --after hard-reset chip-id` `rc=0` -> clean boot (`boot_id=430bd84c`). |
| **Phase B** | `unified-r8-0` (`BLE:1`, `7e2b837b...`) | `C:\fg\b_unified_s3_r8_ble` | **4-service RX-only coexistence verified on silicon** (`FGCAP ... BLE:1 FLAGS:CSI,SDR,BLE`): `UBLE` 126 adv / 27 unique, 5/5 `UTASK` types `COMPLETED`, 2x `UCYCLE3 count=5` `ramp_hits=0` `heap_int_delta=0`, multi-burst OTA sweeps, 6/6 selftests, **12/12 `test_unified_r7.py` PASS**. Staged & Flipper SD synced 4/4. |

## 2. Phase A — Extended Soak & Live `UBOOTLOADER` Proof (`unified-r7-3`, `COM9`)

### 2.1 202-Transition Stress (`tmp/r8_s3_hw_2026-12-25/r7_3_r8_202x.log`, `boot_id=943dead8`)
- Pre-stress `UCSI channel=6 ms=3000`: `frames=9 len=256 amp_mean_x100=1419 amp_std_x100=1133 distinct_means=9 cd0c=0x00000007 ramp_detected=0`.
- `UCYCLE count=50 order=wifi_first`: `ok=1`, `wifi_runs=51 wifi_ok=51`, `sdr_runs=50 sdr_ok=50`, `overlap_rejects=0`, `fault_count=0`, `cleanup_count=102`, `heap_int_start=147836`, `heap_int_end=147836`, `heap_int_delta=0`, `heap_int_min=96060`, `guard_ok=1`.
- `UCYCLE count=50 order=sdr_first`: `ok=1`, `wifi_runs=50 wifi_ok=50`, `sdr_runs=51 sdr_ok=51`, `overlap_rejects=0`, `fault_count=0`, `cleanup_count=203`, `heap_int_start=147836`, `heap_int_end=147836`, `heap_int_delta=0`, `heap_int_min=96060`, `guard_ok=1`.
- Post-stress `UCSI channel=6 ms=3000` (after 202 transitions): `frames=3 len=256 amp_mean_x100=1474 amp_std_x100=1160 distinct_means=3 cd0c=0x00000007 ramp_detected=0`.
- Final `UINFO`/`UMEM` (`uptime_ms=118321`): invariant `boot_id=943dead8`, `heap_int_free=147836`, `heap_int_min=96060`, `stack_hwm=3616`, `guard_ok=1`, `guard_b0=guard_b1=guard_b2=1`.

### 2.2 Live `UBOOTLOADER confirm=1` Proof (`tmp/r8_s3_hw_2026-12-25/ubootloader_proof.log`)
- Pre `UINFO` (no DTR/RTS toggle): `boot_id=943dead8 uptime_ms=169072`.
- `UBOOTLOADER confirm=1` -> `UBOOTLOADER ok=1` -> `rst:0xc (RTC_SW_CPU_RST),boot:0x0 (DOWNLOAD(USB/UART0))` -> `waiting for download`.
- `python -m esptool --chip esp32s3 --port COM9 --before no-reset --after hard-reset chip-id`: `rc=0`, connected to ESP32-S3 (`QFN56 rev v0.2`, 8 MB embedded PSRAM), stub uploaded, hard-reset via RTS pin.
- Post `UINFO` (no DTR/RTS toggle): `fw=unified-r7-3`, fresh `boot_id=430bd84c`, `uptime_ms=1381`.

## 3. Phase B — `unified-r8-0` (`BLE:1`) Build, Flash & Live Silicon Verification

### 3.1 Flashed Artifacts & Memory Margins (`C:\fg\b_unified_s3_r8_ble`, `--flash-size 4MB`)
Built with ESP-IDF `v6.1.1` and `sdkconfig.defaults.ble` (`CONFIG_BT_NIMBLE_SECURITY_ENABLE=n`, observer-only, **zero IDF patches**, `no_tx.cmake` PASS, 0 forbidden Wi-Fi/SDR/BLE TX/connect symbols):

| Offset | Artifact | Size (B) | SHA-256 |
|---|---|---|---|
| `0x0` | `bootloader.bin` | `18,832` | `814a15608b58bc6bcad4f3caf3fcd0687501cb4de76de1f866dd37df70215c40` |
| `0x8000` | `partitions.bin` (`partition-table.bin`) | `3,072` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` |
| `0x10000` | `Firmware.bin` (`unified_r2.bin`) | `813,264` | `7e2b837b9999fd25ab05d18f892f6ac322afae7fc0ceccf759c8d8b98f80e903` |

Memory margins (baseline `UMEM`, `boot_id=3be5421e`, `uptime_ms=1596`):
- `iram_end=0x40387d00` (limit `0x403a0000`, margin `99,072 B`)
- `data_end=0x3fc9d712` (limit `0x3fcb0000`, margin `76,014 B`)
- `bss_end=0x3fca24c0` (limit `0x3fcb0000`, margin `56,128 B`)
- Initial `heap_int_free=123,412 B`, `heap_int_largest=53,248 B`, `stack_hwm=3,704 B`, `guard_ok=1`, `guard_b0=guard_b1=guard_b2=1`.
- Final `UMEM` (`uptime_ms=55594`): `heap_int_free=122,800 B` (`-612 B` one-time init vs fresh boot, **0 B delta across all warm cycles**), `heap_int_min=57,952 B`, `heap_int_largest=53,248 B`, `stack_hwm=2,504 B`, `guard_ok=1`, `guard_b0=guard_b1=guard_b2=1`.

### 3.2 Live 4-Service Transcript (`tmp/r8_s3_hw_2026-12-25/r8_ble_hw_transcript.log`, 115 lines)
Verifier: `python tools/test_unified_r7.py --log tmp/r8_s3_hw_2026-12-25/r8_ble_hw_transcript.log` -> **`"passed": true` (12/12 checks, `"ramp_hits": 0`, `"failures": []`, single `boot_ids: ["3be5421e"]`)**.

- **Capability & Identity:** `UINFO fw=unified-r8-0 rx_only=1 ble=1`; `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE`.
- **Standalone Passive BLE 5.0 Observer (`UBLE ms=2000`):** `ok=1`, `lease_id=1`, `adv=126`, `unique_addr=27`, `rssi_min=-99`, `rssi_max=-21`, `rssi_sum=-8730`, `capture_us=2050750`, `guard_ok=1`, `step=ok`, `err=0`.
- **`UTASK submit` (all 5 radio task types):** `ble_rx` (`obs_id=1`, `power=-68.24 dBm`, `coverage=100.00%`, `valid=1`), `wifi_rx` (`obs_id=2`, `power=-61.41 dBm`, `coverage=99.88%`, `valid=1`), `sdr_rx` (`obs_id=3`, `crc32=8158c8fa`, `clip=0.42%`, `coverage=100.00%`, `valid=1`), `lte_rx` (`obs_id=4`, `capture_us=539`, `valid=0`), `nr_rx` (`obs_id=5`, `capture_us=273`, `valid=0`). `UTASK stats`: `admitted=5 rejected=0 completed=5 failed=0 canceled=0 deadline_misses=0 restoration_failures=0 queue_peak=1`. `UOBS list_done count=5`.
- **4-Service Coexistence (`UCYCLE3`: Wi-Fi RX -> SDR RX -> BLE RX -> Wi-Fi CSI):**
  - Run #1 (`UCYCLE3 count=5`): `ok=1`, `ble_enabled=1`, `wifi_ok=5 sdr_ok=5 ble_ok=5 csi_ok=5`, `ramp_hits=0`, `cd0c_last=0x00000007`, `heap_int_start=122800`, `heap_int_end=122800`, `heap_int_delta=0`, `guard_ok=1` (`ble_adv=16,20,31,21,26`; `csi_frames=21,16,17,17,20`).
  - Run #2 (`UCYCLE3 count=5`): `ok=1`, `ble_enabled=1`, `wifi_ok=5 sdr_ok=5 ble_ok=5 csi_ok=5`, `ramp_hits=0`, `cd0c_last=0x00000007`, `heap_int_start=122800`, `heap_int_end=122800`, `heap_int_delta=0`, `guard_ok=1` (`ble_adv=29,26,27,33,27`; `csi_frames=16,34,17,18,22`).
- **Multi-Burst OTA Cellular Sweeps (`detected=0`, `status=-5`):**

| Scan | Freq (MHz) | Bursts | `best_papr_db` | `best_corr` | `best_nid2` | `crc32` | `capture_us` | `elapsed_us` |
|---|---|---|---|---|---|---|---|---|
| `ULTE_SCAN` | `1850` | `12` | `16.18` | `0.142` | `0` | `5e938068` | `6,437` | `423,921` |
| `ULTE_SCAN` | `2140` | `12` | `22.62` | `0.071` | `0` | `b0c9bb3f` | `6,438` | `426,595` |
| `ULTE_SCAN` | `2650` | `12` | `15.94` | `0.154` | `0` | `21a2200d` | `6,438` | `424,603` |
| `UNR_SCAN` | `2140` | `8` | `3.02` | `0.149` | `0` | `573b658f` | `2,150` | `125,453` |
| `UNR_SCAN` | `2650` | `8` | `1.61` | `0.106` | `2` | `fca0e404` | `2,150` | `125,052` |

- **All 6 Selftests (`ok=1`):** `UTASK_SELFTEST`, `UDSP_SELFTEST` (`peak_bin=144`, `snr_contrast_db=140.89`), `UOBS_SELFTEST` (`recorded=18 wrapped=2`), `ULTE_PSS_SELFTEST` (`elapsed_us=69158`), `ULTE_CELL_SELFTEST` (`pci=36/256/503`, `elapsed_us=87567`), `UNR_SYNC_SELFTEST` (`pci=30/451/1007`, `elapsed_us=73298`).
- **Negative Control & Post-Soak CSI:** `UBOOTLOADER` (no `confirm=1`) -> `UERR code=EINVAL msg=ubootloader_confirm_required`; `UCYCLE count=10 order=wifi_first` -> `ok=1 wifi=11/11 sdr=10/10 fault_count=0 cleanup_count=73 heap_int_start=122800 heap_int_end=122800 heap_int_delta=0 heap_int_min=57952 guard_ok=1`; post-cycle `UCSI channel=6 ms=3000` -> `frames=15 len=128 amp_mean_x100=917 amp_std_x100=622 distinct_means=12 ramp_detected=0 cd0c=0x00000007`.

## 4. Release Bundle & Flipper SD Sync

- Staged local bundle via `python tools/package_unified_s3_flash_bundle.py --unified-build-dir C:\fg\b_unified_s3_r8_ble --skip-espsdr`:
  - `release/esp_flasher/flippergotchi_s3_unified/bootloader.bin`: `18,832 B` (`814a15608b58bc6bcad4f3caf3fcd0687501cb4de76de1f866dd37df70215c40`)
  - `release/esp_flasher/flippergotchi_s3_unified/partitions.bin`: `3,072 B` (`c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd`)
  - `release/esp_flasher/flippergotchi_s3_unified/Firmware.bin`: `813,264 B` (`7e2b837b9999fd25ab05d18f892f6ac322afae7fc0ceccf759c8d8b98f80e903`)
  - `release/esp_flasher/flippergotchi_s3_unified/README.txt`: `1,282 B` (`f3c3121b06160d3a2766d2fd973eb738a3c3ccde4c59c999835af241173e7262`)
- Restore bundle `release/esp_flasher/flippergotchi_s3_espsdr/` left untouched (`Firmware.bin` `675,056 B`, `d0b40288...`).
- Synced `/ext/apps_data/esp_flasher/flippergotchi_s3_unified/` onto Flipper Zero SD (`COM5`): **4/4 exact byte-size match** (`bootloader.bin=18832`, `partitions.bin=3072`, `Firmware.bin=813264`, `README.txt=1282`). Both `COM9` and `COM5` closed cleanly.

<a name="5-caveats--honest-limits"></a>

## 5. Limitations

- RF power values are **uncalibrated**; indoor OTA LTE/NR scans returned `detected=0 status=-5` (expected without resonant cellular antenna/strong downlink; `2140 MHz` LTE reached `best_papr_db=22.62` with `best_corr=0.071`, properly rejected).
- BLE is strictly **passive observer-only** (`CONFIG_BT_NIMBLE_ROLE_OBSERVER=y`, all TX/connect/GATT/SM roles disabled); no advertising or connection symbols are linked.
- Compared with non-BLE `unified-r7-3`, enabling NimBLE reduces `heap_int_min` during full 4-service operation from `96,060 B` to `57,952 B` and `stack_hwm` to `2,504 B` (both healthy with zero faults and `heap_int_delta=0` across all warm cycles; monitor `stack_hwm` before adding larger stack frames).
- The non-BLE `C:\fg\b_unified_s3_r8` (`72529d73...`, `680,496 B`, `+0 B` vs `r5`-`r7-3`) was built and audited offline by `@r2-unified` but not flashed in this pass since `r8_ble` passed all coexistence and memory checks.
