# ESP32-S3 Unified `r8-3` (`fgcell`) Validation & Flipper Dual-CDC Bridge Check (2026-12-25)

Status: **PASS (Phase A `COM9` 19/19 `tools/test_unified_r7.py --cell`, `ramp_hits: 0`; Phase B `COM5` MD5 sync 5/5 + dual-CDC `COM6` bridge + CH343 guardrail + `power 5v 1/0`)**

> Sanitization note: All raw serial logs, BLE/Wi-Fi MAC addresses, SSIDs, passphrases, and raw IQ captures remain strictly under gitignored `tmp/`. This report contains only sanitized metrics, register values, hashes/MD5s, and verification outcomes.

## 1. Phase A — Live `unified-r8-3` (`BLE:1`, `fgcell`) Validation on `COM9`

- **Build flashed (`C:\fg\b_unified_s3_r8_cell_ble`, `--flash-size 4MB`, hash-verified on `COM9`):**
  - `0x0` `bootloader.bin`: `18,832 B`, SHA-256 `949939be8bdff0aee89a3e94fe674fb28b85f6d1bcc734816682b5c00977aa24`
  - `0x8000` `partitions.bin` (`partition-table.bin`): `3,072 B`, SHA-256 `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd`
  - `0x10000` `Firmware.bin` (`unified_r2.bin`): `822,016 B`, SHA-256 `532da4e066994d22c74a594f6ac61f0cd440eff85a4a55c8c89df30a084d0223`
- **Transcript / Verifier:** `tmp/r8_3_com9_validation.log` (102 lines) & `tmp/r8_3_com9_validation.json` -> **`python -B tools/test_unified_r7.py --log tmp/r8_3_com9_validation.log --cell --out tmp/r8_3_com9_validation.json` -> `"passed": true` (19/19 checks, `failures: []`, `ramp_hits: 0`, `boot_ids: ["c4cdd739"]`)**.

### 1.1 New `fgcell` Wire Contract Results
| Command | Response | Status |
|---|---|---|
| `fgcell selftest` | `CELL_SELFTEST LTE_PSS:1 LTE_CELL:1 LTE_MIB:1 NR_SYNC:1 NR_MIB:1 OK:1` | `FGRADIO DONE STATUS:OK` |
| `fgcell lte 2140 12` | `CELL_SUM RAT:LTE FREQ:2140 DET:0 PCI:0 SF:-1 PAPR_X10:170 CORR_X1000:155 BURSTS:12` | `FGRADIO DONE STATUS:OK` |
| `fgcell nr 2140 8` | `CELL_SUM RAT:NR FREQ:2140 DET:0 PCI:0 SF:-1 PAPR_X10:11 CORR_X1000:101 BURSTS:8` | `FGRADIO DONE STATUS:OK` |
| `fgcell bad` | `FGRADIO ERR ARG` | Clean error |
| `USTATUS` (after `fgcell bad`) | `owner=IDLE lease_id=2 total_leases=2 sdr_leases=2 fault_count=0 cleanup_count=2 guard_ok=1` | Idle & clean |

### 1.2 Full Coexistence & Regression Summary (`boot_id=c4cdd739`)
- `UINFO`: `fw=unified-r8-3 target=esp32s3 idf=v6.1.1 rx_only=1 ble=1`.
- `fgcap`: `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE`.
- **All 8 `U*_SELFTEST`s `ok=1`:** `UTASK`, `UDSP` (`snr_contrast_db=140.89`), `UOBS` (`recorded=18 wrapped=2`), `ULTE_PSS` (`18,436 B`, `69,179 us`), `ULTE_CELL` (`18,436 B`, `87,537 us`), `ULTE_MIB` (`6,552 B`, `82,553 us`), `UNR_SYNC` (`24,580 B`, `73,365 us`), `UNR_MIB` (`24,096 B`, `42,976 us`).
- **BLE & `UTASK`:** `ble -start 2000` -> `BLE_SUM ADV:103 UNIQ:20 RSSI_MIN:-99 RSSI_MAX:-25 RSSI_MEAN:-67`; `UBLE ms=2000` -> `ok=1 adv=104 unique_addr=21 guard_ok=1`; `UTASK submit` **5/5** (`wifi_rx`, `ble_rx`, `sdr_rx`, `lte_rx`, `nr_rx`, `obs_id=1..5`, `restoration_failures=0`, `UOBS list_done count=5`).
- **Soak, Scans & Guard:** `UCYCLE3 count=5` `ok=1 wifi=5/5 sdr=5/5 ble=5/5 csi=5/5 ramp_hits=0 cd0c_last=0x00000007 heap_int_start=122784 heap_int_end=122784 heap_int_delta=0 guard_ok=1`; `ULTE_SCAN freq=2140 bursts=12` (`best_papr_db=16.98 corr=0.155 status=-5`); `UNR_SCAN freq=2140 bursts=8` (`best_papr_db=4.32 corr=0.172 status=-5`); `UCYCLE count=5 order=wifi_first` `ok=1 heap_int_delta=0 guard_ok=1`; `UCSI channel=6 ms=2000` `frames=12 len=128 amp_mean_x100=1034 amp_std_x100=643 distinct_means=12 ramp_detected=0 cd0c=0x00000007`; `UBOOTLOADER` no-confirm -> `EINVAL`.
- **Memory margins (`UMEM`):** `iram_end=0x40387d00` (`99,072 B`), `data_end=0x3fc9d712` (`76,014 B`), `bss_end=0x3fca24d0` (`56,112 B`); final `heap_int_free=122,784 B`, `heap_int_min=64,600 B`, `stack_hwm=2,488 B`, `guard_ok=1`, `guard_b0=b1=b2=1`.

### 1.3 Local Release Bundle Refresh
- `python -B tools/package_unified_s3_flash_bundle.py --unified-build-dir C:\fg\b_unified_s3_r8_cell_ble --skip-espsdr`:
  - `bootloader.bin`: `18,832 B` (`949939be8bdff0aee89a3e94fe674fb28b85f6d1bcc734816682b5c00977aa24`)
  - `Firmware.bin`: `822,016 B` (`532da4e066994d22c74a594f6ac61f0cd440eff85a4a55c8c89df30a084d0223`)
  - `partitions.bin`: `3,072 B` (`c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd`)
  - `README.txt`: `1,287 B` (`729fe8d9f458e96dba9d01a92382ca872373ba3451c0034042dab0770d8b8657`)
- Restore bundle `release/esp_flasher/flippergotchi_s3_espsdr/` untouched (`Firmware.bin` `675,056 B`, `d0b40288...`).

## 2. Phase B — Flipper SD Sync, Dual-CDC Bridge & Guardrails (`COM5`)

*(Note: `COM9` remained plugged in during Phase B, so CH343 held GPIO43/44; Phase B tested Flipper-side storage, dual-CDC transport, power CLI, and CH343 contention refusal.)*

### 2.1 MD5-Verified Push (`tools/push_unified_s3_to_flipper.py --port COM5 --clean-legacy-s2-root`)
Removed `3` legacy S2 root files (`00/01/02_flippergotchi_*.bin`) and verified **5/5 MD5 matches** on Flipper SD:
- `/ext/apps/GPIO/flippergotchi.fap` (`139,936 B`, SHA-256 `403C63EF...`): `md5=84a2b77c4758170254a2f49cef97ef44`
- `/ext/apps_data/esp_flasher/flippergotchi_s3_unified/bootloader.bin`: `md5=9aa03cdc97205f3db392ec02a355fec6`
- `/ext/apps_data/esp_flasher/flippergotchi_s3_unified/Firmware.bin`: `md5=6627c0769447f3463529776c92ed9532`
- `/ext/apps_data/esp_flasher/flippergotchi_s3_unified/partitions.bin`: `md5=ce84da71239a89d1a530c39589b3aca5`
- `/ext/apps_data/esp_flasher/flippergotchi_s3_unified/README.txt`: `md5=284810a5038069431bcc7d29b63f2fd5`

### 2.2 Flasher CLI Guardrails (`tools/flash_s3_via_flipper.py`)
- `--dry-run`: `rc=0`, printed full `bridge` / `app-only` plan (`115200` baud, `power 5v 1` -> `bridge=1` -> `UBOOTLOADER confirm=1` -> `esptool --before no-reset --after no-reset` -> `loader close` -> `power 5v 0/1` -> verify).
- Without `--allow-ch343` (with `COM9` plugged in): `rc=1`, refused cleanly with `CH343 USB-UART bridge detected on COM9 (1A86:55D3), which holds ESP32-S3 GPIO43/44 UART0. Unplug the S3 PC USB cable and retry, or pass --allow-ch343 to override.`

### 2.3 Live Dual-CDC Bridge & `power 5v 1/0` Check (`COM5` + `COM6`)
- `power 5v 1` -> OK (`>:` prompt); `loader close` -> `No application is running`.
- `loader open "/ext/apps/GPIO/flippergotchi.fap" bridge=1,baud=115200`:
  - Enumerated second Flipper CDC port **`COM6`** (`USB VID:PID=0483:5740 LOCATION=1-1:x.2`) alongside **`COM5`** (`LOCATION=1-1:x.0`).
  - `COM6` opened and closed cleanly at both **`115200`** and **`230400`** baud.
  - After re-opening `COM5`, `loader info` responded cleanly: `Application "FlipperGotchi" is running`.
- `loader close` tore down `COM6` cleanly (only `COM5` remained enumerated).
- After re-opening `COM5`, `power 5v 0` and `loader info` (`No application is running`) succeeded cleanly. Both ports left closed/idle.

<a name="3-caveats--honest-notes"></a>

## 3. Limitations

- **Windows USB CDC re-enumeration behavior:** Switching Flipper between single-CDC and dual-CDC (`loader open ... bridge=1` and `loader close`) causes Windows to re-enumerate `COM5`, raising `ClearCommError failed` on any previously open `COM5` serial handle. Callers (including `tools/flash_s3_via_flipper.py`) should close and reopen `COM5` after those two transitions rather than reusing an open handle across them.
- Live Flipper-mediated flashing (`tools/flash_s3_via_flipper.py --method bridge`) and live Flipper `--action LTEScan` / `--action NRScan` over GPIO43/44 await unplugging `COM9` PC USB.
- RF power values are **uncalibrated**; indoor OTA LTE/NR scans returned `DET:0` / `status=-5`.
