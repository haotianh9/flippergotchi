# SDR integration — Phase 0 baseline (2026-12-19)

Offline baseline recorded before any ESP-SDR work touches the board. Companion
plan: [`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md).
Hardware was **not connected** when this was recorded; chip identity below comes
from the official board spec and prior validated builds, and must be re-confirmed
with `esptool chip_id` / flash ID on the next connection.

## Hardware

| Item | Value | Source |
| --- | --- | --- |
| Board | Official Flipper Zero Wi-Fi Dev Board | docs/current_hardware_development_guide.md |
| Module | ESP32-S2-WROVER-N4R2 (single core 240 MHz, 320 KB SRAM, 4 MB flash, 2 MB PSRAM) | official spec; pending on-device confirmation |
| Wiring | Flipper GPIO13 (TX) → ESP32 RX, GPIO14 (RX) ← ESP32 TX, 5V OTG, GND; **no BOOT/EN lines** | AGENTS.md, hardware-connect skill |
| Known issue | ESP32 in boot loop since 2026-12-10 flash attempts; manual `BOOT`/`RESET` recovery required | experiments/uart_stress/attempt_2026-12-10.md (follow-up 2026-12-11: 443 boot records in 12 s, 0 FGSTRESS/FGCAP) |

## Current validated firmware (restore target)

- Custom Marauder fork, Flipper-path build: `CDCOnBoot=default`, `UploadMode=cdc`,
  `-DMARAUDER_FLIPPER -DMARAUDER_DEBUG_USB_BOOT`, FQBN
  `esp32:esp32:esp32s2:PartitionScheme=min_spiffs,FlashSize=4M,PSRAM=enabled`.
- Build source: `C:\fg\b_flipper_uart_dbg`; pinned fork commit
  `fe356c4c6115899ed87237344189cdb742188dbc`.
- **Caveat:** the staged restore bundle's README warns the ESP32 worktree HEAD
  (`c9052f2f723cac67610400889091370a08d259c3`) was *not* the pinned commit when
  it was built. The image itself is the one validated on hardware 2026-12-10
  (FGCAP API:2, router connect/disconnect, recovery contract). Keep it as the
  restore reference; re-derive from the pinned commit before any release.

Restore images (`tmp/esp_flasher/marauder_restore_stage/`, verified 2026-12-19):

| File | Size | MD5 |
| --- | ---: | --- |
| Firmware.bin | 1,001,408 | `4b8dd1246cbdb1bcffd78bc2c2a8bc7a` |
| esp32_marauder.ino.bootloader.bin | 14,720 | `0627a801b7177d2ce3ec293dfad9ebc3` |
| esp32_marauder.ino.partitions.bin | 3,072 | `2ddc2d5f85b2c5288013adbe45d9cb7b` |

Firmware.bin SHA-256 (matches bundle README):
`febd4cba2dbcee48e3100f31aab2a761cd608ed0ccf45401082616e47c59fec6`.

## Flipper side

- FAP: Target 7 / API 87.1, last installed 2026-12-10 (`ufbt launch`).
- Repo HEAD at baseline: `ca21fc5` (master) plus uncommitted v1.1 work; SDR work
  continues on branch `feature/sdr-lte-integration`.
- UART: 115200 baud (`flippergotchi.c` `FLIPPERGOTCHI_UART_BAUD`), RX stream
  buffer 2048 B (`uart_link.c` `FLIPPERGOTCHI_UART_STREAM_SIZE`), host-stream
  line max 2048 B (`host_stream.c`).
- Device data state: all 1002 generated files archived and pruned 2026-12-11
  (`experiments/device_archive/archive_2026-12-10_212432_device_prune_2026-12-10/`);
  config/profile files intact.

## Host toolchains

| Tool | Version / revision | Location |
| --- | --- | --- |
| arduino-cli | 1.5.0-rc.1 (c429714f3) | `C:/fg/arduino-cli.exe` |
| ESP-IDF | v6.1.1 (`051e4c4e`), tools installed for **esp32s3 only** | `C:/fg/esp-idf`, tools `C:/fg/espressif` (python_env `idf6.1_py3.13_env`) |
| ESP-SDR reference | `3ab3b65` (2026-11-14) + esp-dsp submodule `a53a075` | `vendor/esp-sdr` (read-only pinned submodule; was `C:/fg/esp-sdr`) |
| NoModem reference | `c47d28d` (2026-12-17) | `vendor/NoModem` (read-only pinned submodule; S3-only, AGPL-3.0) |
| ufbt Python | bundled, has pyserial | `~/.ufbt/toolchain/x86_64-windows/python/python.exe` |

ESP-SDR pins ESP-IDF master commit `25fe69f946311abdaf9ad56591f25fedbc20ac98`
(2026-07-11) for the esp32s2 profile — **not** v6.1.1. A fetch of that commit
into `C:/fg/esp-idf` was started 2026-12-19; build strategy (pinned worktree vs
v6.1.1 compatibility attempt) is recorded in `build_notes.md` once resolved.
The esp32s2 target toolchain is not installed yet (`install.bat esp32s2`
pending).

## Phase 0 gate status

- [x] Baseline recorded (this file).
- [x] Restore images present and checksummed; SHA-256 matches bundle README.
- [x] Upstream licenses checked (ESP-SDR GPL-3.0-or-later, NoModem AGPL-3.0).
- [ ] On-device chip/flash confirmation (needs hardware).
- [ ] Manual ESP32 BOOT/RESET recovery (needs hardware + user).
- [ ] Explicit user approval before flashing any experimental image.