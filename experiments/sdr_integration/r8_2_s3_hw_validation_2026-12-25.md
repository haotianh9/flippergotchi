# ESP32-S3 Unified `r8-1` & `r8-2` (`BLE:1`) Hardware Validation: All 8 On-Silicon Selftests, `BLE_SUM` & `BLEObs` SD Deployment (2026-12-25)

Status: **PASS (Phase A `r8-1` 15/15; Phase B `r8-2` 17/17 `tools/test_unified_r7.py`, `ramp_hits: 0`)**

> Sanitization note: All raw serial logs, BLE/Wi-Fi MAC addresses, SSIDs, advertising payloads, passphrases, and raw IQ captures remain strictly under gitignored `tmp/r8_1_s3_hw_2026-12-25/`. This report contains only sanitized metrics, register values, hashes, and verification outcomes.

## 1. Summary

| Phase | Firmware | `unified_r2.bin` Size / SHA-256 (prefix) | Verifier | Key Result |
|---|---|---|---|---|
| **Phase A** | `unified-r8-1` (`BLE:1`) | `816,736 B` / `ade2b4b0c067ffb9...` | **15/15 PASS** | First live `ULTE_MIB_SELFTEST ok=1` (`6,552 B`, `82.6 ms`), `ble -start 2000` (`BLE_SUM ADV:88 UNIQ:20`), `UCYCLE3` `0 B` warm delta, `ramp_hits=0`. |
| **Phase B** | `unified-r8-2` (`BLE:1`) | `821,072 B` / `786bec729ba5e037...` | **17/17 PASS** | **All 8 on-silicon selftests `ok=1`** (incl. `UNR_MIB_SELFTEST` Polar CA-SCL `L=4`: `24,096 B`, `43.0 ms`), `ble -start 2000` (`ADV:108 UNIQ:21`), 5/5 `UTASK`, 2x `UCYCLE3 count=5` `0 B` drift, staged & Flipper SD synced (`4/4` bundle + `BLEObs` `.fap`). |

## 2. Phase A — `unified-r8-1` (`BLE:1`) Live Silicon Validation (`COM9`)

- **Transcript:** `tmp/r8_1_s3_hw_2026-12-25/r8_1_ble_hw_transcript.log` (`boot_id=fe07a14d`, 82 lines).
- **Flashed hashes (`C:\fg\b_unified_s3_r8_mib_ble`, `--flash-size 4MB`):** `bootloader.bin` `18,832 B` (`090567275f45728723d7e12716ae07fb418a8e1c6d20fa0cb788d6634c0d6fb0`), `partitions.bin` `3,072 B` (`c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd`), `unified_r2.bin` `816,736 B` (`ade2b4b0c067ffb98e88472ba46607a11c053c97502a842debd68d3d901d598a`).
- **Key results:** `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE`; `ULTE_MIB_SELFTEST ok=1` (`mib0/1/2_ok=1`, `neg_pci_ok=1`, `neg_crc_ok=1`, `scratch_bytes=6552`, `elapsed_us=82561`); `ble -start 2000` -> `BLE_SUM ADV:88 UNIQ:20 RSSI_MIN:-96 RSSI_MAX:-23 RSSI_MEAN:-65` (`FGRADIO DONE STATUS:OK`); `UBLE ms=1500` `ok=1 adv=74 unique_addr=20`; `UCYCLE3 count=3` warm `heap_int_delta=0 ramp_hits=0 cd0c_last=0x00000007`; `UCYCLE count=5 order=wifi_first` `heap_int_delta=0`; `UCSI channel=6 ms=3000` `frames=18 distinct_means=18 ramp_detected=0 cd0c=0x00000007`; `UBOOTLOADER` no-confirm -> `EINVAL`.
- **Verifier:** `python tools/test_unified_r7.py --log tmp/r8_1_s3_hw_2026-12-25/r8_1_ble_hw_transcript.log` -> **`"passed": true` (15/15, `ramp_hits: 0`)**.
- **Cold-boot note:** Earlier cold runs before `UTASK wifi_rx` confirmed the one-time `-412 B` lazy LwIP/Wi-Fi init (`123212 -> 122800`) on whichever Wi-Fi command ran first; all subsequent warm `UCYCLE` and `UCYCLE3` runs held `heap_int_delta=0`.

## 3. Phase B — `unified-r8-2` (`BLE:1`) Full 8-Selftest Live Validation (`COM9`)

### 3.1 Flashed Artifacts & Memory Margins (`C:\fg\b_unified_s3_r8_nrmib_ble`, `--flash-size 4MB`)
| Offset | Artifact | Size (B) | SHA-256 |
|---|---|---|---|
| `0x0` | `bootloader.bin` | `18,832` | `825dcb55ef93cc7b1d757a1965ecbc17552109c56c230aa798e8c8184c2a4d27` |
| `0x8000` | `partitions.bin` (`partition-table.bin`) | `3,072` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` |
| `0x10000` | `Firmware.bin` (`unified_r2.bin`) | `821,072` | `786bec729ba5e0377426c160ee6eaece22ab4c679b71b6098e7e4d28b3a9a594` |

Memory margins (`+0 B` DIRAM/IRAM/`.data`/`.bss` vs `r8_ble` / `r8_mib_ble`):
- `iram_end=0x40387d00` (limit `0x403a0000`, margin `99,072 B`)
- `data_end=0x3fc9d712` (limit `0x3fcb0000`, margin `76,014 B`)
- `bss_end=0x3fca24c0` (limit `0x3fcb0000`, margin `56,128 B`)
- Baseline `UMEM` (`boot_id=4653beba`, `uptime_ms=1595`): `heap_int_free=123,412 B`, `heap_int_largest=53,248 B`, `stack_hwm=3,784 B`, `guard_ok=1`, `guard_b0=b1=b2=1`.
- Final `UMEM` (`uptime_ms=56638`): `heap_int_free=122,800 B`, `heap_int_min=57,952 B`, `heap_int_largest=53,248 B`, `stack_hwm=2,504 B`, `guard_ok=1`, `guard_b0=b1=b2=1`.

### 3.2 All 8 On-Silicon Selftests (`tmp/r8_1_s3_hw_2026-12-25/r8_2_ble_hw_transcript.log`, 116 lines)

| # | Command | Result | Scratch (B) | Elapsed (us) | Key Check Fields |
|---|---|---|---|---|---|
| 1 | `UTASK_SELFTEST` | `ok=1` | n/a | n/a | `complete/dup/invalid/cancel/deadline_miss/busy=1` |
| 2 | `UDSP_SELFTEST` | `ok=1` | n/a | n/a | `peak_bin=144 expected=144 snr_contrast_db=140.89` |
| 3 | `UOBS_SELFTEST` | `ok=1` | n/a | n/a | `recorded=18 wrapped=2 lookup/crc/coverage=1` |
| 4 | `ULTE_PSS_SELFTEST` | `ok=1` | `18,436` | `69,180` | `nid0=nid1=nid2=1 neg_rejected=1` |
| 5 | `ULTE_CELL_SELFTEST` | `ok=1` | `18,436` | `87,526` | `pci0=36(sf0) pci1=256(sf5) pci2=503(sf0) neg_rejected=1` |
| 6 | **`ULTE_MIB_SELFTEST`** | **`ok=1`** | **`6,552`** | **`82,556`** | `mib0/1/2_ok=1 neg_pci_ok=1 neg_crc_ok=1` |
| 7 | `UNR_SYNC_SELFTEST` | `ok=1` | `24,580` | `73,320` | `pci0=30 pci1=451 pci2=1007 neg_rejected=1` |
| 8 | **`UNR_MIB_SELFTEST`** | **`ok=1`** | **`24,096`** | **`42,987`** | `mib0/1/2_ok=1 neg_pci_ok=1 neg_crc_ok=1` (CA-SCL `L=4`) |

### 3.3 Live Radio Coexistence, Scans & Negative Controls
- **Identity & Caps:** `UINFO fw=unified-r8-2 rx_only=1 ble=1`; `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE`.
- **Flipper-compat `ble -start 2000`:** `BLE_SUM ADV:108 UNIQ:21 RSSI_MIN:-100 RSSI_MAX:-35 RSSI_MEAN:-65` + `FGRADIO DONE STATUS:OK`.
- **Standalone `UBLE ms=2000`:** `ok=1 adv=104 unique_addr=20 rssi_min=-97 rssi_max=-35 capture_us=2050835 guard_ok=1`.
- **`UTASK submit` (all 5 radio types):** `wifi_rx` (`obs_id=1`, `-70.59 dBm`), `ble_rx` (`obs_id=2`, `-63.63 dBm`), `sdr_rx` (`obs_id=3`, `crc32=b6366b3a`, `capture_us=57`), `lte_rx` (`obs_id=4`, `capture_us=540`, `valid=0`), `nr_rx` (`obs_id=5`, `capture_us=273`, `valid=0`). `UTASK stats`: `admitted=5 rejected=0 completed=5 failed=0 canceled=0 deadline_misses=0 restoration_failures=0`. `UOBS list_done count=5`.
- **2x `UCYCLE3 count=5` (4-way `Wi-Fi -> SDR -> BLE -> CSI`):**
  - Run #1: `ok=1`, `wifi=5/5 sdr=5/5 ble=5/5 csi=5/5`, `ramp_hits=0`, `cd0c_last=0x00000007`, `heap_int_start=122800 heap_int_end=122800 heap_int_delta=0 guard_ok=1` (`ble_adv=19..23`).
  - Run #2: `ok=1`, `wifi=5/5 sdr=5/5 ble=5/5 csi=5/5`, `ramp_hits=0`, `cd0c_last=0x00000007`, `heap_int_start=122800 heap_int_end=122800 heap_int_delta=0 guard_ok=1` (`ble_adv=16..27`, `csi_frames=0..295`).
- **Multi-burst OTA cellular scans (`detected=0 status=-5`):**
  - `ULTE_SCAN freq=2140 bursts=12`: `best_papr_db=16.91 best_corr=0.150 best_nid2=0 crc32=8e5cd4b7 capture_us=6438 elapsed_us=423988`.
  - `UNR_SCAN freq=2140 bursts=8`: `best_papr_db=1.77 best_corr=0.122 best_nid2=0 crc32=56764415 capture_us=2153 elapsed_us=127589`.
- **Soak, CSI & Guard:** `UCYCLE count=10 order=wifi_first` `ok=1 wifi=11/11 sdr=10/10 fault_count=0 cleanup_count=71 heap_int_delta=0 heap_int_min=57952 guard_ok=1`; post-cycle `UCSI channel=6 ms=3000` `frames=7 len=128 amp_mean_x100=895 amp_std_x100=511 distinct_means=7 ramp_detected=0 cd0c=0x00000007`; `UBOOTLOADER` no-confirm -> `EINVAL msg=ubootloader_confirm_required`.
- **Verifier:** `python tools/test_unified_r7.py --log tmp/r8_1_s3_hw_2026-12-25/r8_2_ble_hw_transcript.log` -> **`"passed": true` (17/17 checks, `failures: []`, `ramp_hits: 0`, `boot_ids: ["4653beba"]`)**.

## 4. Release Bundle & Flipper SD Deployment

- **Local bundle** refreshed via `python tools/package_unified_s3_flash_bundle.py --unified-build-dir C:\fg\b_unified_s3_r8_nrmib_ble --skip-espsdr`:
  - `release/esp_flasher/flippergotchi_s3_unified/bootloader.bin`: `18,832 B` (`825dcb55ef93cc7b1d757a1965ecbc17552109c56c230aa798e8c8184c2a4d27`)
  - `release/esp_flasher/flippergotchi_s3_unified/partitions.bin`: `3,072 B` (`c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd`)
  - `release/esp_flasher/flippergotchi_s3_unified/Firmware.bin`: `821,072 B` (`786bec729ba5e0377426c160ee6eaece22ab4c679b71b6098e7e4d28b3a9a594`)
  - `release/esp_flasher/flippergotchi_s3_unified/README.txt`: `1,288 B` (`5fb2a1bd063b2dff0db9d0b588f46802271169e7242340c414ff10be279e6096`)
- **Restore bundle** `release/esp_flasher/flippergotchi_s3_espsdr/` left untouched (`Firmware.bin` `675,056 B`, `d0b40288...`).
- **Flipper Zero SD (`COM5`) verified exact byte sizes:**
  - `/ext/apps_data/esp_flasher/flippergotchi_s3_unified/`: **4/4** (`18832`, `3072`, `821072`, `1288`).
  - `/ext/apps/GPIO/flippergotchi.fap`: **`132,500 B`** (rebuilt `BLEObs` FAP, SHA-256 `80456D1EC41170E37E5DDBC08BDBE70CBF4618225B3CD8C960E8BE076D162A0B`, `Target: 7, API: 87.1`).
  - Both `COM9` and `COM5` closed cleanly.

<a name="5-caveats--honest-limits"></a>

## 5. Limitations

- RF power values are **uncalibrated**; indoor OTA LTE/NR scans returned `detected=0 status=-5` (expected indoors without resonant cellular antenna/strong downlink).
- BLE is strictly **passive observer-only** (`BLE_SUM` emits only counts and aggregate RSSI, zero MACs/payloads).
- `stack_hwm=2,504 B` and `heap_int_min=57,952 B` under full 4-service coexistence (`task-1010` reached `stack_hwm=2,360 B` right after `UNR_MIB_SELFTEST`); monitor stack headroom before adding larger stack frames.
- Live Flipper `COM5` `--action BLEObs` end-to-end execution over GPIO43/44 awaits unplugging `COM9` PC USB (CH343 contention on GPIO43/44).
