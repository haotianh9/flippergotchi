# Live 4-Wire Flipper Zero -> ESP32-S3 Flashing & 9-Action 4-Radio Coexistence (2026-12-25)

Status: **PASS on `bridge` flashing (Proof 1 `app-only` @ `115200` + Proof 2 `full` @ `230400`) & 33/33 live Flipper `LTEScan`/`NRScan`/9-action loop; PARTIAL on `esp-flasher` UI automation (Proof 3)**

> Sanitization note: All raw session logs, raw binary IQ payloads, Wi-Fi SSIDs, BSSIDs/MAC addresses, and BLE advertising payloads remain strictly under gitignored `tmp/flipper_s3_m15_2026-12-25/`. This report contains only sanitized metrics, sequence ranges, CRC32s, register addresses, and verification outcomes.

## 1. Topology & Images

- **Topology:** Host PC -> USB CDC `COM5` (`0483:5740`) -> **Flipper Zero** (`flippergotchi.fap` `139,936 B`, SHA-256 `403C63EF6B253AA5951B5F630050372CB82A0C283E63DEC2F0F6A3FFB2B2F110`) -> 5V + GND + GPIO13/14 UART -> **ESP32-S3** (`COM9` CH343 **unplugged**).
- **Target bundle:** `release/esp_flasher/flippergotchi_s3_unified/` (`fw=unified-r8-3`, `BLE:1`): `bootloader.bin` (`18,832 B`, `949939be...`), `partitions.bin` (`3,072 B`, `c9a826e8...`), `Firmware.bin` (`822,016 B`, `532da4e0...`).

## 2. Zero-Wire Post-Flash Reboot Discovery (`RTC_CNTL_OPTION1_REG`)

- Initial Proof 1 run (`proof1_bridge_app_115200.log`) flashed `0x10000 Firmware.bin` (`822,016 B`, `50.7 s`, `Hash of data verified.`), then called `power 5v 0/1`. On this 4-wire harness, `power 5v 0/1` (and Flipper-native `ESPPwr`) did **not** cleanly cold-reset S3 (`0` bytes on `COM6` across `115200/74880/9600`, `esptool rc=2`, `BLEObs` `session_525` `0` RX bytes; UART TX back-powering/cap hold until a physical `RST` tap).
- **Root-cause fix (`tools/flash_s3_via_flipper.py`):** keep `FORCE_DOWNLOAD_BOOT` set during `write-flash --after no-reset` (stub stays running), then execute `esptool write-mem 0x6000812C 0x0 0x1 --after watchdog-reset` (clearing bit 0 of `RTC_CNTL_OPTION1_REG` and triggering hardware RTC WDT reset), wait `2.0 s`, and verify `UINFO` + `fgcap` directly on `COM6` (**zero `RST` tap, zero 5V drop**).

## 3. Live 4-Wire Flashing Proofs (`COM5` -> `COM6` -> ESP32-S3)

| Proof | Command / Mode | Baud | Elapsed | Flash Verification | Reset Path | Post-Flash Verify | Result |
|---|---|---|---|---|---|---|---|
| **Proof 1** (`proof1_reverify_115200_wdt.log`) | `--method bridge --mode app-only` | `115200` | `72.98 s` | `0x10000` `822,016 B` in `53.2 s` (`123.7 kbit/s`), `Hash of data verified.` | `watchdog-reset` (`boot_reason=WDT`, `boot_id=3f130d38`) | `uinfo_ok: True`, `fgcap_ok: True` (`BLE:1`) | **PASS** |
| **Proof 2** (`proof2_bridge_full_230400_wdt.log`) | `--method bridge --mode full` | `230400` (dynamic upgrade) | **`59.10 s`** | `0x0` `18,832 B` (`0.8 s`, `186.8 kbit/s`) + `0x8000` `3,072 B` (`0.0 s`, `517.3 kbit/s`) + `0x10000` `822,016 B` (`30.4 s`, `216.1 kbit/s`), **3/3 `Hash of data verified.`** | `watchdog-reset` (`clear_dl_rc=0`, `boot_reason=TASK_WDT`, `boot_id=14e8ec1b`) | `uinfo_ok: True`, `fgcap_ok: True` (`BLE:1`) | **PASS** |
| **Proof 3** (`proof3_esp_flasher_180.log`) | `--method esp-flasher --mode app-only --flash-wait 180` | `115200` | `215.53 s` | Picker indices `(2, 1)` matched live FAT order (`[2] flippergotchi_s3_unified`, `[1] Firmware.bin`). | `esp_flasher.fap` exit -> `clear-force-dl` `rc=2` (`No serial data received`) | `uinfo_ok: False`, `fgcap_ok: False` | **PARTIAL** (needs physical `RST`/screen check) |

Note on Proof 1/2: `clear-force-dl` exited `rc=2` (`Invalid head of packet (0x45)`) on Proof 1 purely because `'E'` of `ESP-ROM:esp32s3-20210327` arrived during disconnect; on Proof 2 it exited `clear_dl_rc=0`. Both booted straight into `unified-r8-3` (`BLE:1`) with zero physical touch.

## 4. Live Proof 4 — `LTEScan`, `NRScan` & 27-Run 9-Action 4-Radio Loop (Flipper-Flashed `unified-r8-3`)

### 4.1 Standalone `3x LTEScan` + `3x NRScan` (`session_529..534`)
| Action | Session | `CELL_SUM` Raw Line | JSONL `cell_rat` / `cell_bursts` | Drops / Parse Errors |
|---|---|---|---|---|
| `LTEScan` 1/3 | `session_529.log` | `RAT:LTE FREQ:2140 DET:0 PCI:0 SF:-1 PAPR_X10:188 CORR_X1000:31 BURSTS:12` | `LTE / 12` | `0 / 0` |
| `LTEScan` 2/3 | `session_530.log` | `RAT:LTE FREQ:2140 DET:0 PCI:0 SF:-1 PAPR_X10:175 CORR_X1000:85 BURSTS:12` | `LTE / 12` | `0 / 0` |
| `LTEScan` 3/3 | `session_531.log` | `RAT:LTE FREQ:2140 DET:0 PCI:0 SF:-1 PAPR_X10:169 CORR_X1000:157 BURSTS:12` | `LTE / 12` | `0 / 0` |
| `NRScan` 1/3 | `session_532.log` | `RAT:NR FREQ:2140 DET:0 PCI:0 SF:-1 PAPR_X10:7 CORR_X1000:96 BURSTS:8` | `NR / 8` | `0 / 0` |
| `NRScan` 2/3 | `session_533.log` | `RAT:NR FREQ:2140 DET:0 PCI:0 SF:-1 PAPR_X10:14 CORR_X1000:104 BURSTS:8` | `NR / 8` | `0 / 0` |
| `NRScan` 3/3 | `session_534.log` | `RAT:NR FREQ:2140 DET:0 PCI:0 SF:-1 PAPR_X10:9 CORR_X1000:97 BURSTS:8` | `NR / 8` | `0 / 0` |

### 4.2 Full 9-Action 4-Radio Coexistence Loop (`session_535..561`, 3 cycles x 9 = 27 runs)
Order per cycle: `APScan`, `Beacon`, `CSIPSum`, `SDRSpec`, `SDRPwr`, `SDRIQ`, `BLEObs`, `LTEScan`, `NRScan`.

- **Execution & framing:** **`27/27` `DONE`**, **`0` `uart_dropped`**, **`0` `parse_errors`**, **`0` `rx_bytes=0`**.
- **`CSIPSum` (3/3 PASS, `4` frames, `0` `4527/2611` ramp hits):** `session_537` `1066/613`, `session_546` `1031/726`, `896/609`, `session_555` `1014/612`.
- **`SDRSpec` (3/3 contiguous):** **`60/60` unbroken frames (`SEQ:0..19`, `20..39`, `40..59`)** -> zero S3 reboots.
- **`SDRIQ` (3/3 raw binary `4,096 B` CRC32 OK):** `session_540` `d452dfd3`, `session_549` `1b98a32f`, `session_558` `d85e0a7e`.
- **`BLEObs` (3/3 PASS, live `ble_summary`, zero MACs/payloads):** `session_541` `171 adv / 26 uniq`, `session_550` `175 adv / 23 uniq`, `session_559` `166 adv / 29 uniq`.
- **`LTEScan` (3/3 PASS):** `session_542` `PAPR_X10=178`, `session_551` `168`, `session_560` `170` (`BURSTS:12`).
- **`NRScan` (3/3 PASS):** `session_543` `PAPR_X10=6`, `session_552` `6`, `session_561` `12` (`BURSTS:8`).

<a name="5-honest-caveats--open-items"></a>

## 5. Caveats & Open Items

- **Recommended Flipper-to-S3 update method:** `--method bridge` (`--mode full --baud 230400`, `59.10 s`, zero-wire `watchdog-reset`) is **100% verified end-to-end** on silicon.
- **`--method esp-flasher` (`0xchocolate` `esp_flasher.fap`):** picker navigation `(2, 1)` matched live FAT directory order exactly, and the script exited cleanly, but post-exit `clear-force-dl` and `UINFO`/`fgcap` returned no serial data (likely `esp_flasher.fap` drops 5V OTG on exit, triggering the same back-powered silent state as `power 5v 0/1`, or slow uncompressed write requires on-screen confirmation + physical `RST` tap).
- **RF power & OTA cellular:** RF power values are **uncalibrated**; indoor OTA LTE/NR scans at `2140 MHz` returned `DET:0` (expected indoors without resonant Band 1/3/7/40 antenna/strong downlink).
- Both `COM5` (`loader close`) and test scripts exited cleanly.
