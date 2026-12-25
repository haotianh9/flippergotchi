# FlipperGotchi Radio OS — Unified R2 + Flipper Zero compatibility build (2026-12-25)

Companion: [`r2_unified_2026-12-25.md`](r2_unified_2026-12-25.md) (base R2 live S3 hardware pass, 43/43 leases),
[`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md) §8.4, §8.6, §8.7, §8.13.
Status: **Offline build, unit tests, and Flipper ESP Flasher bundle staging PASS.**
No serial port (`COM5` or S3) was opened or flashed during this build task.

## What was added (`firmware/esp32_firmware/unified/`)

| Component | Changes |
| --- | --- |
| `components/sdr_rx/` | Extracted clean `sdr_rx_session_open/capture/close()` and `sdr_rx_capture_cb()` + `sdr_rx_unpack_{i,q}()` helpers so `flipper_compat` reuses the single bank-0 owner with zero duplicated register code. |
| `components/wifi_rx/` | Added `wifi_rx_session_start/set_channel/stop()` sharing the exact same `esp_wifi` init/promisc/teardown lifecycle and `radio_hal` lease. |
| `components/flipper_compat/` | New strictly **receive-only** adapter over UART0 (115200 8N1, GPIO43/44): `fgcap`, `fgradio` (`status`/`mode sdr\|wifi\|lte_rx`/`stop`/`reset`/`selftest`), `fgsdr` (`config`/`spectrum`/`power`/`snapshot`), and passive Wi-Fi Marauder-compatible commands (`stopscan`, `channel -s`, `sniffbeacon`, `scanall`, `sniffraw -serial`). |
| `main/app_main.c` | Dispatches `flipper_compat_handle_line()` before existing R2 commands (`UINFO`, `USTATUS`, `UMEM`, `UWIFI`, `USDR`, `UCYCLE`, `ULEASE_TEST`, `URESET` remain 100% intact) and provides non-blocking `uart_poll_stop()` for clean `stopscan`/`fgradio stop` cancellation. |

### Flipper wire contract (strictly receive-only, 115200 8N1)

- `fgcap` → `FGCAP API:2 CHIP:ESP32S3 SDR:1 LTE_RX:0 FLAGS:CSI,SDR` (matches both `sdr_session_parse_fgcap` and `telemetry_parser.c`).
- `fgradio status|mode sdr|mode wifi|stop|reset|selftest` → `FGRADIO MODE:<IDLE|WIFI|SDR> STATE:READY` / `FGRADIO DONE STATUS:OK` via `radio_hal` (no reboot); `fgradio mode lte_rx` → `FGRADIO ERR MODE_UNSUPPORTED`.
- `fgsdr config -freq M -rate R -fft B -avg N -gain auto|manual[:]K` → validates `128..512` power-of-2 bins, `avg 1..16`, `rate 80|40|16 MS/s`, `freq 1842..2700 MHz`, `gain auto|0..82`; replies `FGSDR CONFIG FREQ:M RATE:R FFT:B AVG:N`.
- `fgsdr spectrum [ms]` → holds one `SDR_RX` lease, runs on-chip iterative radix-2 FFT (Hann window + DC removal + fftshift, heap-allocated scratch freed on exit), paces `FGSDR SPECTRUM SEQ:n BINS:B RATE:R FREQ:M DATA:<hex>` at ≤5 FPS, checks UART stop, releases `SDR_RX`, ends with `FGRADIO DONE STATUS:OK`.
- `fgsdr power [ms]` → `FGSDR POWER MEAN:c PEAK:c UNIT:CODE` (uncalibrated relative code units), releases `SDR_RX`, ends with `FGRADIO DONE STATUS:OK`.
- `fgsdr snapshot [samples]` → `256..4096` samples (default `2048`), IQ8 wire format (**Q negated**), `FGSDR SNAPSHOT SAMPLES:n RATE:R FREQ:M`, `DATA n <crc32> <capture_us>\n<2*n raw bytes>`, releases `SDR_RX`, ends with `FGRADIO DONE STATUS:OK`.
- `sniffbeacon` → `<rssi> Ch: <ch> <bssid> ESSID: <ssid>` (rate-limited/deduped, stops cleanly on `stopscan`/`fgradio stop`).
- `scanall` → hops channels `1..14` (250 ms dwell), emits both `<rssi> Ch: <ch> <bssid> ESSID: <ssid>` and `[CH:<ch>] <ssid> <rssi>`.
- `sniffraw -serial` → emits every 1 s: `FGPKT_SUM CH:<ch> MGMT:<n> CTRL:<n> DATA:<n> EAPOL:<n> FCS_FAIL:0 UNIQUE_TX:<n> UNIQUE_RX:<n> RSSI_MIN:<n> RSSI_MAX:<n> RSSI_MEAN:<n>` (matches `telemetry_parser.c` `UNIQUE_TX:`/`UNIQUE_RX:` field names).

## Build provenance, memory margins, and checksums

| Item | Value |
| --- | --- |
| SDK / Toolchain | ESP-IDF **v6.1.1** (`C:\fg\esp-idf`), `xtensa-esp-elf` `esp-15.2.0_20251204`, `HEAD` `d6884ee0` |
| Binary | `C:\fg\b_unified_s3\unified_r2.bin` (**650,272 B**, +13,984 B vs base R2; 84% of `0x3f0000` app partition free) |
| App SHA-256 | `337f06f3cfab130777c0f84b1c1d4881adef9838aec3dd1ad33e419779bf4386` |
| Bootloader | `0x4990` B (`18,832 B`), SHA-256 `17209b65366761825b91ed1c0b14a9fcb5524f216920d7ed0d6461d5adcfd8f7` |
| Partition table | `3,072 B`, SHA-256 `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` |
| DIRAM | **78,293 / 341,760 B** (22.91%, **263,467 B** remain) |
| `_iram_end` | `0x40382300` (limit `0x403a0000`, margin **122,112 B** `[OK]`) |
| `_data_end` | `0x3fc977da` (limit `0x3fcb0000`, margin **100,390 B** `[OK]`) |
| `_bss_end` | `0x3fc9b200` (limit `0x3fcb0000`, margin **85,504 B** `[OK]`) |
| `no_tx.cmake` | **PASS** — zero forbidden TX symbols (`reserved_region_s3_rf_dump` present; `rom_pbus_xpd_tx_on` appears only as `A` ROM address table entry) |

## Staged Flipper ESP Flasher bundles (`tools/package_unified_s3_flash_bundle.py`)

Both bundles are staged locally under gitignored `release/esp_flasher/` with `bootloader.bin` (`0x0`), `partitions.bin` (`0x8000`), `Firmware.bin` (`0x10000`), and `README.txt`:

1. **Unified R2 + Flipper compat:** `release/esp_flasher/flippergotchi_s3_unified/`
   - `0x0` `bootloader.bin` (`18,832 B`, `17209b65...`)
   - `0x8000` `partitions.bin` (`3,072 B`, `c9a826e8...`)
   - `0x10000` `Firmware.bin` (`650,272 B`, `337f06f3cfab130777c0f84b1c1d4881adef9838aec3dd1ad33e419779bf4386`)
2. **Standalone ESP-SDR S3 restore:** `release/esp_flasher/flippergotchi_s3_espsdr/`
   - `0x0` `bootloader.bin` (`20,896 B`, `98d190e8...`)
   - `0x8000` `partitions.bin` (`3,072 B`, `7f00b6c0...`)
   - `0x10000` `Firmware.bin` (`675,056 B`, `d0b40288c049f69ae9c121b3aaea02a1507d4f7b89431a095c3ad484d29f9a49`)

## Tests and caveats

- Offline unit tests: `python -m unittest discover -s tests -p "test_unified_r2_host.py" -v` → **12/12 OK** (includes Flipper protocol token checks, `esp_wifi_connect`/TX exclusion check, and bundle staging/SHA-256 test).
- Uncalibrated relative FFT power codes only (not dBm).
- §8.13 licensing gate (`MITNC-1.0` vs `GPL-3.0`/`AGPL-3.0` + proprietary Espressif PHY blob terms) remains open before redistribution.

## Live S3 hardware verification (`COM9`, 2026-12-25)

Flashed `C:\fg\b_unified_s3\unified_r2.bin` (`337f06f3...`) to ESP32-S3 **`COM9`** (`--baud 460800 --flash-mode dio --flash-freq 80m --flash-size 4MB`, offsets `0x0`/`0x8000`/`0x10000`; all three images hash-verified).

- **`tools/test_unified_r2.py` on `COM9` @ 115200** (`tmp/r2_flipper_compat_com9_2026-12-25.json`): **PASS (10/10)** — `boot_id=5b54af97` (`POWERON`, 0 resets), `ULEASE_TEST ok=1`, cold `USDR` + `UWIFI`, `UCYCLE count=2 wifi_first` (`heap_int_delta=0 B`), `UCYCLE count=2 sdr_first` (`heap_int_delta=0 B`), `13/13` leases, `guard_b0=1 guard_b1=1 guard_b2=1`.
- **Direct `COM9` Flipper-compat probe** (`tmp/r2_flipper_compat_direct_2026-12-25.log`, sanitized):
  - `fgcap` → `FGCAP API:2 CHIP:ESP32S3 SDR:1 LTE_RX:0 FLAGS:CSI,SDR`
  - `fgradio status` → `FGRADIO MODE:IDLE STATE:READY`; `fgradio selftest` → `FGRADIO DONE STATUS:OK`
  - `fgsdr config -freq 2437 -rate 16 -fft 256 -avg 4 -gain auto` → `FGSDR CONFIG FREQ:2437 RATE:16 FFT:256 AVG:4`
  - `fgsdr power 600` → `FGSDR POWER MEAN:36 PEAK:144 UNIT:CODE` + `FGRADIO DONE STATUS:OK`
  - `fgsdr spectrum 600` → 3 valid 256-bin `FGSDR SPECTRUM` frames (`SEQ:0..2`) + `FGRADIO DONE STATUS:OK`
  - `fgsdr snapshot 2048` → `DATA 2048 8c2e3b2a 134`, **4096/4096 B, CRC32 `8c2e3b2a` OK** + `FGRADIO DONE STATUS:OK`
  - `channel -s 6`, `sniffbeacon`, `sniffraw -serial` (`FGPKT_SUM CH:6 MGMT:55 CTRL:0 DATA:6 ... UNIQUE_TX:9 UNIQUE_RX:5 ...`), `scanall`, and `stopscan` → all live & stopped cleanly with `FGRADIO DONE STATUS:OK`.
  - Post-probe state: `boot_id=5b54af97` unchanged, **`19/19` leases** (`wifi_leases=10`, `sdr_leases=9`, `cleanup_count=19`), `heap_int_free=152,428 B` (`0 B` drift), `guard_b0=1 guard_b1=1 guard_b2=1`.
- **Flipper `COM5` path status:** **`[blocked-ch343]`** — live Flipper `SDRPwr` probe (`session_324`) logged `rx_bytes=0` while PC USB stayed attached to the S3 CH343 bridge (S3 `USTATUS` remained at `total_leases=19`, `last_release_ms=66594`, confirming CH343 contention on `GPIO43/44` or UART wiring). Unplug S3 PC USB before re-running Flipper `COM5` tests; `unified_r2.bin` (`337f06f3...`) remains flashed on S3. See [`flipper_s3_bringup_2026-12-25.md`](flipper_s3_bringup_2026-12-25.md).
