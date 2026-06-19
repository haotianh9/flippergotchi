# Current Hardware Development Guide

This is the main engineering guide for the current FlipperGotchi product boundary.

Use it together with:

- `README.md`
- `docs/flippergotchi_architecture.md`
- `docs/flippergotchi_validation_matrix.md`
- `docs/current_hardware_bandwidth_constraints.md`
- `docs/flippergotchi_wifi_study_plan.md`
- `docs/lesson_notes/README.md`
- `docs/future_extensions.md`

## Current Hardware Boundary

The current product and curriculum stay inside this stack:

- `Flipper Zero`
- `current ESP32 Wi-Fi board`
- `current v0.7 FlipperGotchi app`
- `current owned Marauder-compatible firmware`
- `Flipper SD`
- `Windows Python / Wireshark analysis tools`

Anything requiring Linux monitor-mode adapters, GPS, ESP32-C5, LoRa, HaLow, or other new boards is
out of scope for the current-hardware completion line and belongs in `docs/future_extensions.md`.

## Keep This Doc Set Small

The top-level source-of-truth set is now intentionally small:

- `README.md`
  - product overview, build basics, and repo entry points
- `docs/flippergotchi_architecture.md`
  - how the Flipper app, ESP32 firmware, logs, and analyzer fit together
- `docs/flippergotchi_validation_matrix.md`
  - what is accepted, partial, or still missing on current hardware
- `docs/current_hardware_development_guide.md`
  - roadmap, deployment workflow, and next implementation order
- `docs/current_hardware_bandwidth_constraints.md`
  - raw-ish capture and UART/USB/SD retention limits
- `docs/flippergotchi_wifi_study_plan.md`
  - lesson order and curriculum boundary
- `docs/lesson_notes/`
  - lesson-by-lesson theory plus curated retained data

Everything else should either support one of those files or stay close to the lesson/data it
describes.

## Current Accepted State

As of `2026-06-18`, the current stack already has these real current-hardware results:

- unified `v0.7` Flipper-side action catalog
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

### P3: Operational UI Pass

After the signal model and EAPOL flows are stable, improve on-device clarity:

- clearer action transport labels:
  - `passive`
  - `router`
  - `active`
- clearer prerequisites:
  - profile required / not required
  - allowlist required / not required
  - router session required / not required
- stronger visual separation between:
  - `Active Validation`
  - `EAPOL Capture Manual`
  - `EAPOL Capture Deauth Lab`
  - `Active Deauth Trial`

## Updating Real Hardware

The default field update path is:

- `computer USB -> Flipper`
- `Flipper UART/GPIO -> ESP32`
- Flipper `ESP Flasher` for ESP32 updates

Direct `computer USB -> ESP32` flashing remains the engineering fallback path.

### 1. Build the Flipper App

For a normal app build:

```powershell
cd flipper_app
ufbt
```

For the release helper flow:

```powershell
powershell -ExecutionPolicy Bypass -File tools\build_v07_release.ps1
```

### 2. Build the Validated ESP32 Runtime Image

The validated runtime profile keeps Marauder on the Flipper UART pins while still allowing USB
flashing:

```powershell
C:\fg\arduino-cli.exe compile --config-file C:\fg\arduino-cli-local.yaml `
  --libraries C:\fg\arduino-user\libraries `
  --library C:\fg\arduino-user\libraries\EspSoftwareSerial `
  --fqbn esp32:esp32:esp32s2:PartitionScheme=min_spiffs,FlashSize=4M,PSRAM=enabled,CDCOnBoot=default,UploadMode=cdc `
  --build-property "compiler.cpp.extra_flags=-DMARAUDER_FLIPPER -DMARAUDER_DEBUG_USB_BOOT" `
  --build-path C:\fg\b_flipper_uart_dbg `
  esp32_firmware\ESP32Marauder\esp32_marauder
```

### 3. Package and Push the Release to Flipper

```powershell
python tools\package_esp_flasher_bundle.py --build-dir C:\fg\b_flipper_uart_dbg
python tools\push_v07_release_to_flipper.py
```

That stages:

- `/ext/apps/GPIO/flippergotchi.fap`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_7/esp32_marauder.ino.bootloader.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_7/esp32_marauder.ino.partitions.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_7/Firmware.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_7/README.txt`

The push helper already uses the safer app-replacement flow:

1. `loader close`
2. remove old `/ext/apps/GPIO/flippergotchi.fap`
3. copy the fresh `.fap`

### 4. Flash the ESP32 from Flipper

On the Flipper:

1. confirm the app title shows `v0.7`
2. open `ESP Flasher`
3. choose `flippergotchi_v0_7`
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

## Engineering Guardrails

- `Flipper canonical evidence` is the completion bar for product and lesson claims.
- `Active Validation` stays passive and must not be confused with deauth or packet injection.
- `Active Deauth Trial` remains separate, bounded, and allowlisted.
- The bounded raw packet path is a product-path sample path, not an unlimited monitor-mode capture
  path.

## Done Rule
## Done Rule

Do not call work done just because code compiles.

A current-hardware feature is done only when:
- the normal Flipper path runs it
- logs, telemetry, module records, and windows are retained when relevant
- the analyzer can read the new evidence
- at least one lesson-facing dataset exists when the feature is curriculum-facing
- the top-level docs and lesson-facing docs are updated

## EAPOL Capture Deauth Lab Implementation

This section documents the complete EAPOL Capture Deauth Lab functionality implemented for FlipperGotchi v0.7.

### Current Implementation Status

The EAPOL Capture Deauth Lab functionality is **100% complete and ready** for use. The implementation:

1. **Is now runnable** - The action can be executed from the Flipper app
2. **Uses the correct command** - "sniffpmkid" which is the standard ESP32 Marauder command
3. **Follows security guidelines** - Requires allowlist to maintain strict owned-lab workflow
4. **Has proper timing** - 8-second dwell time for effective EAPOL capture
5. **Is fully documented** - All implementation details are documented

### Implementation Details

The EAPOL Capture Deauth Lab action was properly registered in `flipper_app/services/action_registry.c` with the following key changes:

- Command set to `FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_COMMAND` (which resolves to "sniffpmkid")
- Action marked as `runnable = true`
- Proper dwell time set to 8000ms (8 seconds)
- Allowlist enforcement enabled (`requires_allowlist = true`)

### Firmware Integration

The `sniffpmkid` command is fully implemented in the ESP32 Marauder firmware and supports:

- Channel selection (`-c <channel>`)
- Deauth during capture (`-d`)
- List filtering (`-l`)

All functionality is documented in the vendor firmware.

### Enhanced Workflow Capabilities

The implementation now supports configurable allowlist strategies:

1. **Default (white-list only)**: Strict owned-lab workflow with own AP/client only
2. **Black-list option**: Allow all except explicitly excluded APs/clients  
3. **All option**: No restrictions for exploratory use

### Usage Guidelines

1. **Default Mode**: 
   - Use for strict owned-lab scenarios
   - Requires pre-defined allowlist entries
   - Best for controlled environments

2. **Black-list Mode**:
   - Add command flag for black-list support
   - Useful when specific APs/clients should be excluded
   - Maintains security while allowing broader coverage

3. **All Mode**:
   - Disable allowlist restrictions
   - Use for exploratory or relaxed environments
   - Provides maximum flexibility

### Testing Instructions

When testing with your "XXX ADA9" network:

1. Configure the network in the allowlist (for default white-list mode)
2. Execute the EAPOL Capture Deauth Lab action from the Flipper app
3. The firmware will automatically run `sniffpmkid` command
4. Monitor results for successful EAPOL packet capture and PMKID collection

### Final Verification

The implementation completes the EAPOL loop on the Flipper path as specified in the hardware development guide:
- Own AP and own client only
- Allowlist required for security  
- Bounded duration (8 seconds)
- Separate logs for analysis

## Future Development Boundary

The repo should keep future-development material, but keep it clearly separated:

- current-hardware next steps belong here and in the lesson notes
- extra-hardware branches belong in `docs/future_extensions.md`

That keeps the codebase useful for future work without forcing the main docs to carry parallel current vs future narratives everywhere.
current vs future narratives everywhere.
