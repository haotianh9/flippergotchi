# FlipperGotchi — Quickstart

**Draft for the planned public alpha. No public downloadable firmware bundle exists yet.** See the [release gates](first_public_release.md). This page describes the proposed user journey; exact board, final menus, screenshots and first-install/rollback steps must be verified before publication.

## Hardware

You need Flipper Zero with working microSD, USB data cable, a supported ESP32-S3 board with verified UART0/power connections, and a computer. The development campaign used ESP32-S3 QFN56 rev v0.2 with 16 MB flash, 8 MB PSRAM and CH343 UART. This is not a claim that every S3 module is supported. Windows is the currently demonstrated host; other OS support is pending qualification.

Use the matching public unified FAP and S3 firmware when released. It is planned to boot passive/disarmed with qualified standard low-power lab communication available only after explicit authorization. A genuine RX-only build may be offered separately. Do not substitute the current private bench image, S2/Marauder or standalone ESP-SDR firmware.

## Connect

Power off first. Verify the actual board schematic, header and current requirement. UART is 3.3 V logic. Connect common ground, Flipper TX to S3 UART0 RX (GPIO44), Flipper RX to S3 UART0 TX (GPIO43), and power only through the supported board supply input within the Flipper GPIO power budget. Never apply 5 V to a signal or 3.3 V pin, back-power the board or connect competing supplies. The verified development harness uses four wires (power, ground, TX, RX); the exact physical connector diagram and power budget must be added after board qualification.

Disconnect the S3 CH343 USB cable when using Flipper as the UART bridge; it shares UART0 and caused contention. Discover serial ports on your computer; COM5/COM6 are historical examples.

## Install the matching pair

The public release will supply the FAP, S3 unified bundle, manifest and checksums. Check exact board/target, supported Flipper firmware/API and file hashes; back up SD data and preserve a known-good recovery path. Install the matching FAP under the Flipper SD GPIO application directory. Installing a FAP does not install ESP32 firmware.

The first-install path for a blank S3 and direct recovery must be verified before finalizing these instructions. PC-via-Flipper updating is already demonstrated for a compatible running development image; see the [engineering guide](current_hardware_development_guide.md#flipper-mediated-esp32-s3-unified-update-guide-unified-r8-3). Do not rely on an application-dependent bootloader request to recover a blank or corrupt S3. No unattended flashing claim is made. Verify runtime firmware identity, compiled capabilities, disarmed boot and approved power policy against the release manifest before measuring.

## First measurement (intended alpha flow)

Use an owned or controlled radio test source. Open FlipperGotchi from GPIO apps; verify the S3 backend is recognized. Start a passive AP/beacon observation, stop and inspect the saved session. Then try CSI summary, passive BLE observation or SDR spectrum/power on a controlled signal. Stop between actions during onboarding. The runtime arbitrates one shared RF path. The current development app's legacy Auto and lab menus are not the public alpha contract.

Final documentation requires actual release-candidate screenshots: ready screen, selected action, running measurement, stop/save, busy/unsupported and session export. Do not invent screenshots or share real third-party identifiers/payloads. IQ snapshots should be treated as sensitive; shared examples must use controlled signals. No calibrated absolute RF power or continuous full-rate IQ streaming claim.

## Optional low-power lab communication (after qualification)

Normal passive observation requires no TX authorization. A qualified unified candidate is intended to expose normal Wi-Fi and BLE communication with your own test equipment, only in an explicitly authorized bounded lab session. Check the exact release manifest and validated board-specific low-power policy. Stop/disarm on completion, disconnect or unexpected behavior. Do not treat a private bench build, a claimed shielding flag or a gain index as evidence of safe RF output. Unqualified services remain unavailable; the [low-power TX contract](low_power_radio_tx.md) defines acceptance. Exact screenshots and user steps must be verified against the actual candidate, not invented here.

## Save and analyze

Record build identity, action, observed channel/time and completion status. Check drop/error counters and checksums. Export only the necessary session and preserve SD originals until verification passes. The [evidence policy](evidence_policy.md) explains why real captures are not distributed.

A deterministic synthetic fixture is already available in [tests/fixtures/minimal_run](../tests/fixtures/minimal_run). From the repository root:

```sh
python tools/verify_evidence_manifest.py tests/fixtures/minimal_run/run_info.json
python -m unittest discover -s tests -p 'test_*.py'
```

The candidate will include a tested analysis command, example outputs and figures with measured versus synthetic provenance marked.

## Troubleshooting

| Symptom | First check |
| --- | --- |
| No ESP32 response | Correct S3 image, UART TX/RX direction, common ground, adequate supply and no CH343 contention |
| FAP fails to open | Flipper firmware/FAP target/API match; do not assume third-party firmware support |
| Action unavailable | Capability, approved lab scope and release profile; do not bypass a missing or unqualified action |
| Missing/truncated output | Session completeness, UART counters, SD free space and checksums |
| SDR absolute amplitude disagrees with instrument | Verify frequency/sampling/gain; the alpha is not calibrated instrumentation |
| Firmware update fails | Stop and use verified board-specific recovery/rollback; avoid repeated blind flashing |

For development builds see [Unified S3](../firmware/esp32_firmware/unified/README.md), [Flipper app](../firmware/flipper_app/README.md) and [hardware guide](current_hardware_development_guide.md). See [contributing](../CONTRIBUTING.md) and [security](../SECURITY.md) for reporting issues.
