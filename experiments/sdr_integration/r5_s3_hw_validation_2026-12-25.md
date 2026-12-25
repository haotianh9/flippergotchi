# Live ESP32-S3 hardware validation: `unified-r5-1` (R3, R4, R5a, R5b & R8 endurance, 2026-12-25)

Companion to [`r5_unified_2026-12-25.md`](r5_unified_2026-12-25.md) and
[`r3_r4_unified_2026-12-25.md`](r3_r4_unified_2026-12-25.md). Documents live ESP32-S3
(`COM9`, CH343 `VID_1A86:PID_55D3` @ 115200 8N1) validation of **`unified-r5-1`**
(`C:\fg\b_unified_s3\unified_r2.bin`, `664,704 B`, SHA-256
`33f190eb7fcbee7c2ceb1281a0a6bf52cf216439c354fb99caf3fdcfc2b31463`).

All raw serial transcripts stay under gitignored `tmp/r5_s3_hw_2026-12-25/r5_s3_hw_transcript.log`.
No Wi-Fi passphrases, SSIDs, MAC addresses, or raw IQ/CSI payloads are committed.

## Flash & baseline identity (`COM9`)

1. Sent `loader close` on Flipper Zero (`COM5`) so the UART/app was idle before flashing.
2. Flashed `C:\fg\b_unified_s3` (`--baud 460800 --before default-reset --after hard-reset --flash-mode dio --flash-freq 80m --flash-size 4MB`):
   - `0x0` `bootloader.bin` (`18,832 B`, hash verified)
   - `0x8000` `partition-table.bin` (`3,072 B`, hash verified)
   - `0x10000` `unified_r2.bin` (`664,704 B`, SHA-256 `33F190EB7FCBEE7C2CEB1281A0A6BF52CF216439C354FB99CAF3FDCFC2B31463`, hash verified)
3. Baseline responses:
   - `UINFO` → `fw=unified-r5-1 target=esp32s3 idf=v6.1.1 rx_only=1 ble=0 sdr_bank=0x3fcb0000-0x3fce0000 sdr_max_samples=16380 rates=80,40,16 gain_max=82 boot_reason=POWERON boot_id=4143e7b1`
   - `UMEM` → `_iram_end=0x40382500` (margin `121,600 B`), `_data_end=0x3fc97a1a` (`99,814 B`), `_bss_end=0x3fc9c3f0` (`80,912 B`), `heap_int_free=148,424 B`, `stack_hwm=4,032 B`, `guard_ok=1 guard_b0=1 guard_b1=1 guard_b2=1`
   - `fgcap` → `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:0 LTE_RX:0 FLAGS:CSI,SDR`

## Results matrix — 100% PASS

| Milestone | Command / Test | Result |
| --- | --- | --- |
| **R3** Kernel selftest | `UTASK_SELFTEST` | `ok=1 complete_ok=1 dup_rejected=1 invalid_rejected=1 cancel_ok=1 deadline_miss_ok=1 busy_rejected=1` |
| **R3** Real tasks | `UTASK submit` (`wifi_rx`, `sdr_rx`, `sdr_power`, `sdr_spec`) | **4/4 `state=COMPLETED`**, `err=0`, `deadline_missed=0`, linked to `obs_id=1..4` |
| **R3** Accounting | `UTASK stats` | `admitted=4 rejected=0 completed=4 failed=0 canceled=0 deadline_misses=0 restoration_failures=0 queue_depth=0 queue_peak=1` |
| **R4** DSP selftest | `UDSP_SELFTEST` | `ok=1 peak_bin=144 expected_bin=144 freq_err_hz=1000000 snr_contrast_db=140.89 hann_sym_ok=1 iq8_roundtrip_ok=1 clip_detect_ok=1` |
| **R4** Observation selftest | `UOBS_SELFTEST` | `ok=1 recorded=18 wrapped=2 lookup_ok=1 immutable_crc_ok=1 coverage_ok=1` |
| **R4** Real `obs_v1` records | `UOBS list` (post-R3) | 4 valid records (`wifi_rx` `-61.07 rssi_dbm`, `99.83%` cov; 3× `sdr_rx` `7353.76`, `9010.30`, `2290.97 code2`, `100.00%` cov, CRC32 `9c49ec88`/`17eb3a41`/`b612b607`) |
| **R5a** Passive CSI summary | `channel -s 6`, `csi -start -src passive -fmt summary -sample 32`, `stopscan` | **2 live `CSI_SUM` lines** (`CH:6`, `RSSI:-33` and `-43`, `LEN:128`, `AMP_MEAN_X100:4527`, `AMP_STD_X100:2611`, MACs redacted), `FGRADIO DONE STATUS:OK`, recorded **`obs_v1 obs_id=5`** (`power_val=-43.00`, `capture_us=5,094,573`, `coverage_pct=100.00`) |
| **R5b** BLE guard | `UBLE ms=1000` | **`UERR code=ENOTSUP msg=ble_disabled_mem_guard`** |
| **R8** Endurance (`wifi_first`) | `UCYCLE count=50 channel=6 ms=200 freq=2437 samples=4096 rate=80 gain=auto order=wifi_first` | `ok=1`, `wifi_runs=51 wifi_ok=51`, `sdr_runs=50 sdr_ok=50`, `overlap_rejects=0`, `fault_count=0`, `cleanup_count=107`, **`heap_int_delta=0`** (`147,836 → 147,836 B`), `guard_ok=1` |
| **R8** Endurance (`sdr_first`) | `UCYCLE count=25 channel=6 ms=200 freq=2437 samples=4096 rate=80 gain=auto order=sdr_first` | `ok=1`, `wifi_runs=25 wifi_ok=25`, `sdr_runs=26 sdr_ok=26`, `overlap_rejects=0`, `fault_count=0`, `cleanup_count=158`, **`heap_int_delta=0`** (`147,836 → 147,836 B`), `guard_ok=1` |

### Final state after 158 total leases (same boot `4143e7b1`)

- `UINFO`: `boot_id=4143e7b1` **unchanged**, `uptime_ms=29942` (**0 unplanned resets**).
- `USTATUS`: `owner=IDLE lease_id=158 total_leases=158 wifi_leases=79 sdr_leases=79 ble_leases=0 overlap_rejects=0 fault_count=0 cleanup_count=158 guard_ok=1 guard_b0=1 guard_b1=1 guard_b2=1`.
- `UMEM`: `heap_int_free=147,836 B` (one-time `-588 B` on first `esp_wifi_init` from `148,424 B`, **`0 B` drift across all 152 R8 transitions**), `heap_int_min=105,780 B`, `stack_hwm=2,672 B`.
- `UTASK stats`: `admitted=4 rejected=0 completed=4 failed=0 canceled=0 deadline_misses=0 restoration_failures=0`.

## Caveats & observations

- All RF metrics (RSSI, `code2`, `AMP_MEAN_X100`/`AMP_STD_X100`) are **uncalibrated, relative values** — not dBm.
- Both `CSI_SUM` lines printed identical `AMP_MEAN_X100:4527 AMP_STD_X100:2611` while `RSSI` differed (`-33` vs `-43`), reflecting the summary window snapshot recorded during the 5 s capture.
- **Note:** `stack_hwm` dropped from `4,032 B` to `2,672 B` after the full R3/R4/R5a/R8 run (still comfortable headroom, worth monitoring as R6/R7 code grows).

## Live `b_unified_s3_r6` (`ULTE_PSS_SELFTEST`) smoke (`COM9`, 2026-12-25)

Flashed **`C:\fg\b_unified_s3_r6`** (`bootloader.bin` `0x0` `ee55d21a...`, `partitions.bin` `0x8000` `c9a826e8...`, `unified_r2.bin` `0x10000` `666,528 B`, SHA-256 `44bd4f0446bb8a7eddcb2a54c60bf481ec6d112f1029d6e5a208d00690bf4c43`, `--flash-size 4MB`; all 3 hashes verified) to `COM9`. Raw transcript: `tmp/r5_s3_hw_2026-12-25/r6_pss_hw_transcript.log` (54 lines).

| Command | Result |
| --- | --- |
| `UINFO` | `fw=unified-r5-1` (banner unchanged in `r6` build), `target=esp32s3 idf=v6.1.1 rx_only=1 ble=0 boot_id=21193a86` |
| `UMEM` (baseline) | `iram_margin=121,600 B`, `data_margin=99,814 B`, `bss_margin=80,912 B` (**`+0 B` vs `r5`**), `heap_int_free=148,424 B`, `stack_hwm=4,000 B`, `guard_ok=1 guard_b0=1 guard_b1=1 guard_b2=1` |
| `fgcap` | `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:0 LTE_RX:0 FLAGS:CSI,SDR` |
| **`ULTE_PSS_SELFTEST`** | **`ok=1 nid0=1 nid1=1 nid2=1 neg_rejected=1 scratch_bytes=18436 elapsed_us=69125`** (69.1 ms on-chip @ 240 MHz!) |
| `UTASK_SELFTEST` / `UDSP_SELFTEST` / `UOBS_SELFTEST` | All **`ok=1`** (`peak_bin=144/144`, `snr_contrast_db=140.89`, `recorded=18 wrapped=2`) |
| `channel -s 6`, `csi -start -src passive -fmt summary -sample 32`, `stopscan` | Live `CSI_SUM` (`CH:6`, `RSSI:-45`, `LEN:128`, `AMP_MEAN_X100:1002`, `AMP_STD_X100:603`, MAC redacted), `FGRADIO DONE STATUS:OK` |
| `UBLE ms=1000` | `UERR code=ENOTSUP msg=ble_disabled_mem_guard` |
| `UCYCLE count=5 wifi_first` | `ok=1`, `wifi=6/6`, `sdr=5/5`, `fault_count=0`, **`heap_int_delta=0`** (`147,836 → 147,836 B`), `guard_ok=1` |
| Post `USTATUS` / `UMEM` | `boot_id=21193a86` unchanged, **`13/13` leases** (`8` Wi-Fi / `5` SDR, `0` faults, `0` resets), `heap_int_free=147,836 B`, `stack_hwm=2,672 B`, `guard_ok=1 guard_b0=1 guard_b1=1 guard_b2=1` |

- **Local Flipper ESP Flasher bundle refreshed** (`release/esp_flasher/flippergotchi_s3_unified/` via `tools/package_unified_s3_flash_bundle.py --unified-build-dir C:\fg\b_unified_s3_r6 --skip-espsdr`): `bootloader.bin` (`18,832 B`, `ee55d21a...`), `partitions.bin` (`3,072 B`, `c9a826e8...`), `Firmware.bin` (`666,528 B`, `44bd4f04...`), `README.txt` (`1,278 B`, `7e8ef3b5...`). Restore bundle `flippergotchi_s3_espsdr/` untouched (`d0b40288...`).
- **Flash/SD state:** ESP32-S3 (`COM9`) now runs `b_unified_s3_r6` (`44bd4f04...`, `COM9` closed & idle); Flipper SD (`/ext/apps_data/esp_flasher/flippergotchi_s3_unified/`) still holds `unified-r5-1` (`33f190eb...`) until next SD sync.
