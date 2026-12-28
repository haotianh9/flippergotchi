# ESP32-S3 Unified R7 Hardware Validation & CSI Ramp Bug Fix (2026-12-25)

Status: **PASS (12/12 `tools/test_unified_r7.py`, `ramp_hits: 0`)**

> Sanitization note: All raw serial logs, Wi-Fi MAC addresses, SSIDs, passphrases, and raw IQ captures remain strictly under gitignored `tmp/r7_s3_hw_2026-12-25/`. This report contains only sanitized metrics, register values, hashes, and verification outcomes.

## 1. Summary

Hardware validation of the ESP32-S3 receive-only unified firmware (`COM9`, CH343 `VID_1A86:PID_55D3`, ESP-IDF `v6.1.1`) progressed through four builds to reproduce, isolate, explain at the register/disassembly level, and eliminate the CSI `4527 / 2611` ramp bug:

| Build | `fw` banner | `unified_r2.bin` size / SHA-256 (prefix) | Outcome |
|---|---|---|---|
| `C:\fg\b_unified_s3_r7` | `unified-r7-0` | `675,104 B` / `6924e78be583190e...` | Controlled A/B repro confirmed (`boot_id=3fbc87b6`): real CSI before `USDR`, locked `4527/2611` after `USDR`. All R6/R7 selftests & scans OK. |
| `C:\fg\b_unified_s3_r7_fix` | `unified-r7-1` | `677,072 B` / `4703322c4780553b...` | Isolated trigger (`boot_id=cabcdbc0`): ramp triggered **before any SDR command** on the 2nd Wi-Fi/CSI session. `test_unified_r7.py` 11/12 (only `csi_no_ramp_bug` failed, `hits=2`). |
| `C:\fg\b_unified_s3_r7_2` | `unified-r7-2` | `678,512 B` / `9d6d5d4b1fbf05d8...` | Smoking-gun register isolated (`boot_id=a31739e9`, `3bdd62c5`, `19ece46b`): `0x6001cd0c` flipped `0x00000007 -> 0x00000c07` on session 2 (byte ramp `b0..b15=0..15`, `b_end=-8..-1`). |
| `C:\fg\b_unified_s3_r7_3` | `unified-r7-3` | `677,840 B` / `9787dbdbb0b10577...` | Clean surgical fix (`REG_CLR_BIT(0x6001cd0cU, 0x00000c00U)`). **12/12 `tools/test_unified_r7.py` PASS**, `ramp_hits=0`, `cd0c=0x00000007` across all sessions, `UCYCLE count=10` `heap_int_delta=0`. Staged to release bundle & Flipper SD (4/4). |

## 2. Root Cause & Fix of the `4527 / 2611` CSI Ramp Bug

### 2.1 Controlled Reproduction (`r7-0` -> `r7-1` -> `r7-2`)
- **`r7-0` (`boot_id=3fbc87b6`):** Before `USDR`, 11 `CSI_SUM` frames on CH 6 showed real varying CSI (`AMP_MEAN_X100: 808-1147`, `AMP_STD_X100: 441-732`). After a single `USDR freq=2437 samples=4096 rate=80 gain=auto` (`ok=1`, `capture_us=56`), 7 consecutive `CSI_SUM` frames locked at `AMP_MEAN_X100:4527 AMP_STD_X100:2611`.
- **`r7-1` (`boot_id=cabcdbc0`):** Session 1 `UCSI` returned real CSI (`frames=4`, `amp_mean_x100=924`, `amp_std_x100=617`, `distinct_means=4`), while SDR dump registers (`dump_ctrl`, `dump_cfg`, `sram_u3`) were all `0x00000000`. Session 2 (`csi -start`, **zero SDR commands**) immediately locked at `4527/2611`.
- **`r7-2` (`boot_id=a31739e9`, fresh boot, zero SDR):**
  - Session 1 `UCSI channel=6 ms=6000 mode=default`: `frames=322 len=256 amp_mean_x100=1474 amp_std_x100=1106 ramp_detected=0 distinct_means=32 cd0c=0x00000007`.
  - Session 2 `UCSI channel=6 ms=6000 mode=default`: `frames=212 len=256 b0..b15=0,1,2,...,15 b_end=-8,-7,...,-1 amp_mean_x100=4527 amp_std_x100=2611 ramp_detected=1 distinct_means=1 cd0c=0x00000c07`.
- **`r7-2` all-mode A/B (`boot_id=3bdd62c5`, `19ece46b`):**
  - `default` / `reset`: `cd0c=0x00000c07`, ramp `4527/2611` pre-SDR (`frames=2..12`), `frames=0` in short post-SDR checks.
  - `nofilter`: `cd0c=0x00000c07`, `cd04=cd08=0x18269168`, `frames=0`.
  - `recal` (`phy_module_enable(); esp_phy_load_cal_and_init(); phy_module_disable();`): reset `cd0c` from `0x00000c07` back to `0x00000007`, but yielded `frames=0` across all 7 windows (3 s, 3x8 s, CH 1/6/11 5 s, fresh boot 6 s), and a subsequent `csi -start` reverted to `4527/2611` (9 frames/4 s on `3bdd62c5`, 1 frame/4 s on `19ece46b`).
  - Throughout all tests, `dump_ctrl=dump_cfg=sram_u3=0x00000000`, `m309c=0x08900201`, `m3100=m3104=0x05000000`.

### 2.2 Disassembly Root Cause (`unified_r2.elf`, ESP-IDF `v6.1.1`)
- `register_chipv7_phy()` (`0x4202c671` in `libphy.a`) writes `0x00000017` to `0x6001cd0c` **once on first boot**, clearing bits 10-11 (`0x00000c00`, hardware CSI test-ramp enable).
- When `esp_wifi_deinit()` or `sdr_rx_session_close()` powers off the Wi-Fi baseband domain, `0x6001cd0c` reverts to its silicon reset value `0x00000c00`.
- Subsequent Wi-Fi sessions run `phy_wakeup_init()` (skipping `register_chipv7_phy()`), and `phy_chan_dump_cfg()` (`0x4202da3c`) modifies only bits `0..7`, leaving `0x6001cd0c = 0x00000c07` (hardware byte-ramp mode `0,1,...,15`, `4527/2611`).

### 2.3 Surgical Fix (`unified-r7-3`)
- Removed experimental `mode=` / `recal` / `reset` / `nofilter` / `wifi_rx_csi_start_ex` code.
- Immediately after `esp_wifi_set_csi_config(&csi_cfg)` and before `esp_wifi_set_csi(true)`, `wifi_rx_csi_start()` clears `WIFI_BB_CSI_TEST_RAMP_MASK` (`0x00000c00U`) in `WIFI_BB_CSI_CTRL_REG` (`0x6001cd0cU`) via `REG_CLR_BIT`.
- `wifi_rx_csi_stop()` cleanly disables CSI, zeroes the config, and clears the callback before `wifi_rx_session_stop()`.

## 3. `unified-r7-3` Build, Flash & Memory Guards

Build directory: `C:\fg\b_unified_s3_r7_3` (`--flash-mode dio --flash-freq 80m --flash-size 4MB`, hash-verified on `COM9`):

| Offset | Artifact | Size (B) | SHA-256 |
|---|---|---|---|
| `0x0` | `bootloader.bin` | `18,832` | `b3f38a5a1545588cec8ba2ed4aa7dde5bd47d2fe3d72f6a10229b3c4e38de347` |
| `0x8000` | `partitions.bin` (`partition-table.bin`) | `3,072` | `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` |
| `0x10000` | `Firmware.bin` (`unified_r2.bin`) | `677,840` | `9787dbdbb0b10577a8d0f04f9bdbe7621919075a07d2bb638f41cda2fde41a95` |

Memory guards (unchanged vs `r5`-`r7-2`, `+0 B` DIRAM/IRAM/`.data`/`.bss`):
- `DIRAM`: `82,813 / 341,760 B` (`24.23%`)
- `iram_end=0x40382500` (limit `0x403a0000`, margin `121,600 B`)
- `data_end=0x3fc97a1a` (limit `0x3fcb0000`, margin `99,814 B`)
- `bss_end=0x3fc9c3f0` (limit `0x3fcb0000`, margin `80,912 B`)
- Final `UMEM` (`boot_id=e13a3585`, `uptime_ms=53002`): `heap_int_free=147,836 B` (initial `148,424 B`, `-588 B` one-time init), `heap_int_min=94,100 B`, `heap_int_largest=77,824 B`, `stack_hwm=2,544 B`, `guard_ok=1`, `guard_b0=guard_b1=guard_b2=1`.

## 4. `unified-r7-3` Single-Boot Silicon Verification (`boot_id=e13a3585`)

Transcript: `tmp/r7_s3_hw_2026-12-25/r7_3_hw_transcript.log` (119 lines).
Verifier: `python tools/test_unified_r7.py --log tmp/r7_s3_hw_2026-12-25/r7_3_hw_transcript.log` -> **`"passed": true` (12/12 checks, `"ramp_hits": 0`, `"failures": []`)**.

### 4.1 Multi-Session CSI Verification (`cd0c=0x00000007`, `ramp_detected=0`)
| Phase | Command | Frames | Len | `amp_mean_x100` | `amp_std_x100` | `distinct_means` | `cd0c` | `ramp_detected` |
|---|---|---|---|---|---|---|---|---|
| Pre-SDR Session 1 | `UCSI channel=6 ms=4000` | 12 | 256 | `1434` | `1102` | 12 | `0x00000007` | `0` |
| Pre-SDR Session 2 (zero SDR) | `UCSI channel=6 ms=4000` | 13 | 128 | `962` | `620` | 13 | `0x00000007` | `0` |
| Pre-SDR Flipper-compat | `csi -start -src passive -fmt summary -sample 8` | 2 | 128 | `945`, `1177` | `564`, `673` | 2 | n/a | `0` |
| Post-SDR & Post-`UCYCLE` | `UCSI channel=6 ms=4000` | 49 | 128 | `1134` | `653` | 32 | `0x00000007` | `0` |
| Post-SDR & Post-`UCYCLE` Flipper-compat | `csi -start -src passive -fmt summary -sample 8` | 5 | 128 | `1009, 944, 1120, 948, 1141` | `608-776` | 5 | n/a | `0` |

Note: Earlier `r7-3` sanity run (`task-770`, `boot_id=0c4cba86`) also passed Session 1 (`frames=12`, `948/576`, `cd0c=0x00000007`), Session 2 (`frames=4`, `944/580`, `cd0c=0x00000007`), and continuous `CSI_SUM` across `USDR`, cellular scans, and `UCYCLE` (`AMP_MEAN_X100: 956-2827`, zero `4527/2611`).

### 4.2 Selftests, Cellular Scans, Soak & Negative Controls
- `fgcap`: `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:0 LTE_RX:0 FLAGS:CSI,SDR` (`rx_only=1`, `ble=0`).
- `USDR freq=2437 samples=4096 rate=80 gain=auto`: `ok=1`, `pll_in_window=1`, `crc32=ac2c6bea`, `clipped=0`, `sentinel_hits=0`, `acquire_us=3813`, `capture_us=57`, `release_us=280`, `guard_ok=1`.
- `ULTE_SCAN` (`2140 / 2650 / 2437 MHz`): 3/3 `ok=1`, `detected=0`, `status=-5`, `capture_us=539-540`, `elapsed_us=38.5-39.8 ms`.
- `UNR_SCAN` (`2140 / 2650 / 2437 MHz`): 3/3 `ok=1`, `detected=0`, `status=-5`, `capture_us=272-273`, `elapsed_us=18.8-21.9 ms`.
- `UCYCLE count=10 order=wifi_first`: `ok=1`, `wifi_runs=11 wifi_ok=11`, `sdr_runs=10 sdr_ok=10`, `overlap_rejects=0`, `fault_count=0`, `cleanup_count=31`, `heap_int_start=147836`, `heap_int_end=147836`, `heap_int_delta=0`, `heap_int_min=94116`, `guard_ok=1`. (All 10 SDR captures returned `pll_in_window=1`, `sentinel_hits=0`, `capture_us=57`, `acquire_us=3729-3736`, `release_us=309-317`.)
- `UTASK_SELFTEST`: `ok=1` (`complete_ok=1 dup_rejected=1 invalid_rejected=1 cancel_ok=1 deadline_miss_ok=1 busy_rejected=1`).
- `UDSP_SELFTEST`: `ok=1` (`peak_bin=144 expected_bin=144 freq_err_hz=1000000 snr_contrast_db=140.89`).
- `UOBS_SELFTEST`: `ok=1` (`recorded=18 wrapped=2 lookup_ok=1 immutable_crc_ok=1 coverage_ok=1`).
- `ULTE_PSS_SELFTEST`: `ok=1` (`nid0=1 nid1=1 nid2=1 neg_rejected=1 scratch_bytes=18436 elapsed_us=69111`).
- `ULTE_CELL_SELFTEST`: `ok=1` (`pci0=36 sf0=0 pci1=256 sf1=5 pci2=503 sf2=0 neg_rejected=1 scratch_bytes=18436 elapsed_us=87441`).
- `UNR_SYNC_SELFTEST`: `ok=1` (`pci0=30 pci1=451 pci2=1007 neg_rejected=1 scratch_bytes=24580 elapsed_us=73289`).
- `UTASK submit` (`lte_rx` / `nr_rx` at `2140 MHz`): both `COMPLETED`, `obs_id=3` / `obs_id=4`, `err=0`, `deadline_missed=0`, `coverage_pct=100.00`, `restoration_failures=0`.
- `UOBS list`: `UOBS list_done count=4` (`wifi_rx` `valid=1` x2, `lte_rx`/`nr_rx` `valid=0` x2, all `calibration=uncalibrated`).
- `UBOOTLOADER` (without `confirm=1`): `UERR code=EINVAL msg=ubootloader_confirm_required` (invariant `boot_id=e13a3585`).
- `UBLE ms=1000`: returned `ENOTSUP` (`ble_disabled_mem_guard`) in earlier `task-775` run (`boot_id=869fa936`); in `task-788` the `2.0 s` line read window timed out before printing the `UERR` line (no reboot; final `boot_id=e13a3585`).

## 5. Release Bundle & Flipper SD Sync

- Staged local bundle via `python tools/package_unified_s3_flash_bundle.py --unified-build-dir C:\fg\b_unified_s3_r7_3 --skip-espsdr`:
  - `release/esp_flasher/flippergotchi_s3_unified/bootloader.bin`: `18,832 B` (`b3f38a5a1545588cec8ba2ed4aa7dde5bd47d2fe3d72f6a10229b3c4e38de347`)
  - `release/esp_flasher/flippergotchi_s3_unified/partitions.bin`: `3,072 B` (`c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd`)
  - `release/esp_flasher/flippergotchi_s3_unified/Firmware.bin`: `677,840 B` (`9787dbdbb0b10577a8d0f04f9bdbe7621919075a07d2bb638f41cda2fde41a95`)
  - `release/esp_flasher/flippergotchi_s3_unified/README.txt`: `1,280 B` (`b868feff9e7d761f8e5efeeea177440527787fa69fa5e464858febf95fd27040`)
- Restore bundle `release/esp_flasher/flippergotchi_s3_espsdr/` left untouched (`Firmware.bin` `675,056 B`, `d0b40288...`).
- Synced `/ext/apps_data/esp_flasher/flippergotchi_s3_unified/` onto Flipper Zero SD (`COM5`): **4/4 exact byte-size match** (`bootloader.bin=18832`, `partitions.bin=3072`, `Firmware.bin=677840`, `README.txt=1280`). Both `COM9` and `COM5` closed cleanly.

<a name="6-caveats--honest-limits"></a>

## 6. Limitations

- RF power values are **uncalibrated**; cellular scans (`ULTE_SCAN`, `UNR_SCAN`) at `2140/2650/2437 MHz` returned `detected=0 status=-5` (expected indoors without resonant external cellular antenna/strong downlink on ESP32-S3 RF front end).
- `BLE` remains disabled under the memory guard (`ble=0`, `ENOTSUP`).
- One `UCYCLE` SDR capture (cycle 10) had `clipped=1` (`power_mean=16261.21`, `q_min=-512`) under `gain=auto` with live nearby 2.4 GHz traffic; `sentinel_hits=0` on all captures.
- Note for future ESP-IDF upgrades: verify whether `register_chipv7_phy()` / `phy_wakeup_init()` changes the handling of `0x6001cd0c` bits 10-11 (`0x00000c00`), and note `task-788` `UBLE` wait window only missed capturing the echoed `UERR` line (confirmed `ENOTSUP` in `task-775` on the exact same flashed binary).
