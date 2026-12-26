# Current Hardware Development Guide

This is the engineering guide for development and recovery, not a public installation promise. For the planned disarmed-by-default public unified S3 pair with qualified standard low-power lab communication, see [quickstart](quickstart.md), [first-release gates](first_public_release.md) and [low-power TX contract](low_power_radio_tx.md). Current private r9-3 bench images are not the release candidate.

Use it together with:

- `README.md`
- `docs/flippergotchi_architecture.md`
- `docs/flippergotchi_validation_matrix.md`
- `docs/current_hardware_bandwidth_constraints.md`
- `pentest/docs/auto_agent_data_summary.md`
- `learning/study_guides/flippergotchi_wifi_study_plan.md`
- `learning/notes/README.md`
- `learning/study_guides/future_extensions.md`

## Current Hardware Boundary

The current product supports this stack; the established Wi-Fi curriculum remains narrower.

- `Flipper Zero`
- ESP32-S2 reference board and ESP32-S3 integration board (both available per operator)
- `current v1.0 FlipperGotchi app`
- separate S2 Marauder-compatible Wi-Fi and ESP-SDR receive-only firmware images
- `Flipper SD`
- `Windows Python / Wireshark analysis tools`

Anything requiring Linux monitor-mode adapters, GPS, ESP32-C5, LoRa, HaLow, or other new boards is
out of scope for the current-hardware completion line and belongs in `learning/study_guides/future_extensions.md`.

## Firmware and hardware tracks

| Track | Status | Build / evidence |
| --- | --- | --- |
| S2 Marauder | Validated Wi-Fi baseline | Existing release workflow below; [dependency pin](../firmware/esp32_firmware/DEPENDENCIES.md) |
| S2 ESP-SDR | Direct USB Phase 1 and Flipper UART Phase 2 passed | `tools/build_espsdr_s2.ps1`, `tools/build_espsdr_flipper.ps1`; [build notes](../experiments/sdr_integration/build_notes.md) |
| S3 / Unified Radio OS | **Live deployed (`unified-r9-4` Lab, `a675c273...`, `866,272 B`, `auto_tx=1` + FAP `CE5FD66D...`, `141,816 B`, `R9Sched` + `SDRTx`, `manifest.json` `unified-r9-4`):** fresh-boot 10-min soak (`heap_int_min=59,960 B`, `+33,716 B` vs `r9-2`, `40 B` shy of `60,000 B`, `0 B` delta), `AUTO_ARM_PRESERVED: True`, concurrent S3→S2 `2472 MHz gain=4` CW (`+21/+51/+47` SPEC codes), honest *2.4 GHz ISM bench two-board RF loopback* (`8/8` CRC32; `lte_cell` `2/4` PSS, `0/4` `PCI=149`; `nr_ssb` `0/4`), **`N=5` R9 A/B (`15/15` OK, `EDF` `1.0` vs `RR` `6.0` misses `p=0.0625`, `UCB` `92.8%` med duty)**, **`r9` 14/14**, **`r7` 14/14**, **6/6 native actions (`session_590..595`)** | `tools/flash_s3_via_flipper.py`, `tools/run_r8_soak.py`, `tools/run_r9_ab_stats.py`, `tools/test_sdr_tx_trial.py`, `tools/test_ota_cell_loopback.py`, `tools/test_unified_r9.py`, [Unified S3 README](../firmware/esp32_firmware/unified/README.md), [M22 report](../experiments/sdr_integration/r9_4_p0_ram_ota_and_ab_stats_2026-12-26.md) |

Before unified firmware acceptance, independently characterize both boards with direct USB and
Flipper paths; see [RF0–RF6](sdr_lte_integration_plan.md#812-independent-rf-characterization-campaign-rf0rf6).
S2 is the stable reference, S3 is the integration target. Verify the actual S3 module, antenna,
board pinout and power requirements before electrical connection. Availability is not hardware acceptance.

Keep firmware provenance and rollback artifacts distinct. Installing the FAP alone does not
change the ESP32 backend. Building/staging does not authorize flashing.

## Keep This Doc Set Small

The [documentation index](README.md) owns document responsibilities. This guide owns current
hardware deployment and recovery; the [validation matrix](flippergotchi_validation_matrix.md)
owns accepted results, the [Radio OS roadmap](sdr_lte_integration_plan.md) owns future R0–R10
gates, and the [RF campaign](rf_characterization_campaign.md) owns detailed reference experiments.
Do not maintain a competing status or future-roadmap table here.

## Current Accepted State

Historical Wi-Fi results (reviewed 2026-11-08, retained from the 2026-06 campaign):

- unified `v1.0` Flipper-side action catalog
- two-level `outer mode -> inner action` on-device menu
- per-action parameter pane on the inner action screen
- accepted `Lesson 13` manual reconnect EAPOL evidence
- accepted `Lesson 19` repeatability bundle
- accepted `Lesson 20A` no-PC router/gateway run
- accepted `Lesson 20B` receiver-assisted UDP throughput run
- analyzer outputs that summarize:
  - passive RSSI
  - packet yields
  - CSI summary
  - `RSSI_LINK`
  - ping
  - throughput
- documented Flipper-path raw-bandwidth boundary
- bounded retained raw-ish packet exemplars on the Flipper path

Use the [validation matrix](flippergotchi_validation_matrix.md) for the December cleanup, archive,
Walk Survey and SDR results, including the open reliability and scientific acceptance gates.

The main remaining curriculum tail gap is `Lesson 15`: the implementation path exists, but the repo
still needs one accepted retained run with real `FGSCAN RESULT`.

The main remaining raw-ish evidence gaps are:

- one canonical raw `EAPOL` frame-byte sample retained on the normal Flipper path
- one canonical protected/encrypted data-frame sample retained on the normal Flipper path

## Most Important Functional Split: Without Password vs With Known Password

Without a saved profile or successful join, the current stack can still show:

- AP inventory
- beacon presence
- packet-family summaries
- bounded raw-ish packet samples during passive sniffing
- passive RSSI
- passive CSI

With a known saved profile, the current stack can additionally show:

- `WIFI_EVENT`
- `WIFI_STATUS`
- `GOT_IP`
- router/gateway context
- `RSSI_LINK`
- `LINK_PING`
- router-session CSI
- retained throughput telemetry when a LAN receiver is configured

That is the clean practical split:

- `without password` -> passive environment observation
- `with known password` -> owned-link validation and link measurement

## Highest-Value Next Work

The `P*` labels below are historical Wi-Fi engineering work-tracks. Current system priorities are
in [README](../README.md); the R0–R8 gates are in [the integration roadmap](sdr_lte_integration_plan.md).

### P0: Keep One Shared Signal Model

Keep passive sensing, router-session sensing, and CSI aligned around one evidence model.

Required shared retained fields:

- `beacons`
- `probes`
- `mgmt_frames`
- `ctrl_frames`
- `data_frames`
- `eapol`
- `fcs_fail_reported`
- `unique_transmitter_count`
- `unique_receiver_count`
- `rssi_mean`
- `rssi_min`
- `rssi_max`
- `RSSI_LINK`
- `link_ping`
- `speed_test`
- explicit CSI source and format:
  - `passive_summary`
  - `passive_raw`
  - `router_summary`
  - `router_raw`

### P1: Close the EAPOL Loop on the Flipper Path

Both of these should remain explicit and separate:

- `EAPOL Capture Manual`
  - passive transport
  - operator-triggered reconnect on owned client
  - no RF transmission
- `EAPOL Capture Deauth Lab`
  - strict owned-lab workflow
  - own AP only
  - own client only
  - allowlist required
  - bounded duration
  - separate logs

Completion target:

- one accepted manual reconnect run with packet-summary and bounded raw evidence
- one accepted deauth-assisted owned-lab run with allowlist metadata and bounded raw evidence

### P1.5: Finish Lesson 15

The `Active Scan / Directed Active Scan` code surface is present. What remains is accepted retained
data with real `FGSCAN RESULT`, not just `FGSCAN DONE COUNT:0`.

### P2: Push Raw-Ish Capture to the Real Flipper-Path Ceiling

Keep testing what the current product path can truly retain:

- canonical raw `EAPOL` frame-byte sample
- canonical protected/encrypted data-frame sample
- one same-session bundle that links:
  - join or reconnect context
  - packet summary
  - bounded `.pcap`
  - channel identity

Direct `PC -> ESP32` debugging is allowed to prove upper bounds, but a lesson/product claim is only
done when the normal `Flipper -> UART -> ESP32` path can retain it.

### P2.5: Repeat Joined-Link Measurements

`Lesson 20A` and `20B` are implemented and accepted once. The next value comes from repetition:

- more `RSSI_LINK / ping / throughput / CSI` comparison runs
- optional TCP only when it is stable enough to teach honestly

### P3: Keep The Operational UI Consistent

The current app now ships with a two-level menu of ten outer modes (three missions):

- `Auto`
- `Walk` — one-start passive Walk Survey and UART Stress Sink
- `SDR` — three manual receive-only actions with the SDR bridge
- `Discovery`
- `CSI`
- `Connect`
- `Active`
- `Utility`
  - `WiFi Profiles`
  - `Logs/Session`
  - `Help`
- `Owned Link` — router-transport-only mission
- `Protocol Lab` — passive-only, authorization-gated mission

The full mode → action mapping is canonical in `docs/flippergotchi_architecture.md`.

Important UI rules to preserve:

- `Targeted Beacon Sniffer` stays in `Discovery`
- `EAPOL Capture Manual` stays in `Discovery`
- `Active Scan` and `Directed Active Scan` stay in `Active`
- `Active Deauth` stays visually separate from the passive targeted beacon sniff and EAPOL capture
- `tx` is derived from `transport_kind`, not stored as a separate `active_rf` field
- hold `OK` opens per-action parameters without changing start/stop behavior
- `Utility -> Help` stays available as the on-device explanation of button behavior

Current parameter-pane contract:

- `Up/Down` selects a parameter
- `Left/Right` edits the selected parameter
- `OK` edits the selected text field when the parameter is textual
- `Back` closes the parameter pane
- `OK` still starts the selected action

Current editable parameters:

- fixed channel on channel-sensitive sensing actions
- duration / dwell / trial time on most runnable actions
- `Router Speed Test` duration and `TCP on/off`, persisted through the SD config file
- `Router Speed Test` `target IP / UDP port / TCP port` through the on-device text-input view
- primary owned-target `SSID / BSSID / channel` for `Directed Active Scan`, `Targeted Beacon Sniffer`,
  and `EAPOL Capture Manual`
- secondary lab-target `SSID / BSSID / client MAC / channel` for `EAPOL Capture Deauth Lab` and
  `Active Deauth`

## Updating Real Hardware (Marauder)

The default field update path is:

- `computer USB -> Flipper`
- `Flipper UART/GPIO -> ESP32`
- Flipper `ESP Flasher` for ESP32 updates

Direct `computer USB -> ESP32` flashing remains the engineering fallback path.

### 1. Build the Flipper App

For a normal app build:

```powershell
cd firmware/flipper_app
ufbt
```

For the release helper flow (the script keeps its historical `v08` name and emits the v1.0
build):

```powershell
powershell -ExecutionPolicy Bypass -File tools\build_v08_release.ps1
```

### 2. Build the Validated ESP32 Runtime Image

The validated runtime profile keeps Marauder on the Flipper UART pins while still allowing USB
flashing. The recorded Flipper-path build uses the USB boot-debug flag; the earlier flagless experimental image exhibited brownout reset loops and is not the deployment baseline:

```powershell
C:\fg\arduino-cli.exe compile --config-file C:\fg\arduino-cli-local.yaml `
  --libraries C:\fg\arduino-user\libraries `
  --library C:\fg\arduino-user\libraries\EspSoftwareSerial `
  --fqbn esp32:esp32:esp32s2:PartitionScheme=min_spiffs,FlashSize=4M,PSRAM=enabled,CDCOnBoot=default,UploadMode=cdc `
  --build-property "compiler.cpp.extra_flags=-DMARAUDER_FLIPPER -DMARAUDER_DEBUG_USB_BOOT" `
  --build-path C:\fg\b_flipper_uart_dbg `
  firmware\esp32_firmware\ESP32Marauder\esp32_marauder
```

### 3. Package and Push the Release to Flipper

```powershell
python tools\package_esp_flasher_bundle.py --build-dir C:\fg\b_flipper_uart_dbg
python tools\push_v08_release_to_flipper.py
```

That stages (the flasher bundle folder keeps its historical `flippergotchi_v0_8` name; the FAP
inside is the current v1.0 build):

- `/ext/apps/GPIO/flippergotchi.fap`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/esp32_marauder.ino.bootloader.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/esp32_marauder.ino.partitions.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/Firmware.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/README.txt`

The push helper already uses the safer app-replacement flow:

1. `loader close`
2. remove old `/ext/apps/GPIO/flippergotchi.fap`
3. copy the fresh `.fap`

### 4. Flash the ESP32 from Flipper

On the Flipper:

1. confirm the app title / Help shows `v1.0`
2. open `ESP Flasher`
3. choose `flippergotchi_v0_8`
4. flash:
   - bootloader
   - partitions
   - firmware
5. use the slower flash option when stability is more important than speed
6. reset the ESP32 after flashing

### 5. Run Post-Flash Smoke Tests

Use these in order:

1. `Router Link Check`
2. `Router Speed Test 20A`
3. `Router Speed Test 20B` when the LAN receiver is ready
4. `EAPOL Capture Manual` when an operator is available to reconnect the owned client

If those succeed and the new logs look sane, the field image is good enough to continue lesson or
development work.

### 6. Use Direct USB Flashing Only as a Debug Fallback

Direct `computer USB -> ESP32` flashing is still useful when:

- the ESP32 image needs low-level debugging
- the Flipper-side flash provenance is unclear
- you need to inspect the direct USB runtime before packaging a field bundle

It should not replace the normal field workflow in the documentation or lesson path.

## Flipper-Mediated ESP32-S3 Unified Update Guide (`unified-r8-3+`)

Unplug the S3 PC USB cable (`COM9`, CH343 `1A86:55D3`) before any Flipper-mediated flash —
CH343 contends with Flipper on `GPIO43/44` UART0 (`tools/flash_s3_via_flipper.py` refuses
automatically unless `--allow-ch343` or `--dry-run` is passed).

1. **Stage FAP + bundle on Flipper SD (MD5-verified):**
   ```powershell
   python -B tools/push_unified_s3_to_flipper.py --port COM5 --clean-legacy-s2-root
   ```
   Verifies `/ext/apps/GPIO/flippergotchi.fap` and all 4 files under
   `/ext/apps_data/esp_flasher/flippergotchi_s3_unified/`; removes only the 3 stale S2 root
   copies (`00/01/02_flippergotchi_*.bin`).
2. **PC-via-Flipper transparent dual-CDC bridge (`--method bridge`, recommended — PROVEN zero-touch):**
   ```powershell
   python -B tools/flash_s3_via_flipper.py --dry-run
   python -B tools/flash_s3_via_flipper.py --port COM5 --method bridge --mode full --baud 230400
   ```
   Opens `flippergotchi.fap` with `bridge=1,baud=115200` (enumerates `COM6` `MI_02`), sends
   `stopscan` + `UBOOTLOADER confirm=1` at `115200`, runs `esptool write-flash --after no-reset`
   (dynamically upgrading to `--baud`, e.g. `230400`: `0x0`/`0x8000`/`0x10000` verified in
   **`59.10 s`** on live hardware), then clears sticky `RTC_CNTL_FORCE_DOWNLOAD_BOOT`
   (`0x6000812C` bit 0) with `esptool write-mem --after watchdog-reset` (no `--no-stub`, no
   5V power drop, no `RST` tap), waits `2.0 s`, flushes `\r\n`, and verifies `UINFO` + `fgcap`
   on the same open `COM6` (`COM5` is closed/reopened across Windows single↔dual CDC switches).
   Note: `power 5v 0/1` (`ESPPwr`) does **not** cleanly cold-reset S3 on the 4-wire harness due
   to UART TX back-powering/cap hold; use `watchdog-reset` above.
3. **Untethered Flipper (`ESPBoot` → `ESP Flasher` → `ESPPwr` — experimental / honestly partial):**
   - Utility → **`ESPBoot`**: sends `UBOOTLOADER confirm=1` and keeps 5V OTG enabled on exit
     (`keep_otg_on_exit` captured before `flippergotchi_app_free()`).
   - Open `ESP Flasher` (`esp_flasher.fap` 0xchocolate): toggle `[ ] Select for S3, C3 or C6`
     (Browse `0`, switches Bootloader `0x1000 → 0x0`), pick `Bootloader` (`2`), `Part Table`
     (`3`, no No/Yes dialog), `FirmwareA` (`6`) from `flippergotchi_s3_unified/` (picker
     supports `--flash-wait 180` for uncompressed `115200` `FLASH - slow`), then `FLASH - slow` (`9`).
   - *Caveat (Milestone 15 Proof 3):* `esp_flasher.fap` appears to drop 5V OTG on exit, which
     can leave the 4-wire-powered S3 in the same back-powered silent state until a physical
     `RST` tap. Prefer `--method bridge` above whenever a PC is attached.

## ESP-SDR deployment boundary

Phase 1 and Phase 2 use separate ESP-IDF images, documented in [SDR build notes](../experiments/sdr_integration/build_notes.md).
Preserve a verified rollback image and record the installed backend. These historical S2 phases are separate from the later validated S3 unified deployment above. See the [firmware index](../firmware/esp32_firmware/README.md) for target separation.

## Transport and recovery boundary

The existing Flipper connection and host-stream procedure lives in [AGENTS.md](../AGENTS.md#usb-cdc-stream).
The documented mirror uses 63-byte writes on the 64-byte USB endpoint with a bounded 30 ms wait per line; raw CSI remains in SD logs rather than the live mirror. Port numbers are examples. If the host tool lacks pyserial, use the project's documented uFBT Python fallback. See [transport limits](current_hardware_bandwidth_constraints.md) and [archive/resume contract](walk_survey.md).
PC-via-Flipper updating of an already compatible S3 image has been verified above. Untethered update, blank-board installation and general recovery are not yet accepted. Do not equate automated measurement with automated flashing.

## Engineering Guardrails

- `Flipper canonical evidence` is the completion bar for product and lesson claims.
- `Targeted Beacon Sniffer` stays passive and must not be confused with deauth or packet injection.
- `Active Deauth` remains separate, bounded, and allowlisted.
- The bounded raw packet path is a product-path sample path, not an unlimited monitor-mode capture
  path.

## Done Rule

Do not call work done just because code compiles.

A current-hardware feature is done only when:
- the normal Flipper path runs it
- logs, telemetry, module records, and windows are retained when relevant
- the analyzer can read the new evidence
- at least one lesson-facing dataset exists when the feature is curriculum-facing
- the top-level docs and lesson-facing docs are updated

## Future Development Boundary

The repo should keep future-development material, but keep it clearly separated:

- current-hardware next steps belong here and in the lesson notes
- Radio OS feasibility and S3 engineering belong in `docs/sdr_lte_integration_plan.md`
- extra-hardware teaching branches belong in `learning/study_guides/future_extensions.md`

That keeps the codebase useful for future work without forcing the main docs to carry parallel current vs future narratives everywhere.
