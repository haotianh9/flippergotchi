# ESP32 Firmware Dependencies (pinned)

Separate the actual build dependencies from the optional developer reference library. The Flipper app and intended public unified S3 build do not require initialization of the nine peer [vendor references](../../vendor/README.md). The historical S2 Marauder flasher bundle does require its separate ignored working fork; standalone ESP-SDR builds use their pinned reference checkout. The exact public S3 SDK/toolchain and clean packaging remain RC2 acceptance work.

## Backend inventory

| Backend | Source and current SDK | Status |
| --- | --- | --- |
| Marauder | Owned working fork below; Arduino core 2.0.11 / IDF 4.4.5 in the recorded R0 environment | Validated Wi-Fi release |
| ESP-SDR | `vendor/esp-sdr` at `3ab3b65bb62f2d9427ee33c2c3b627427e729294`; IDF 6.2.0, pinned `25fe69f946` | Separate S2 standalone/bridge images; S3 standalone verified on CH343 UART (native-USB ring `SPEC` open) |
| NoModem | `vendor/NoModem` at `c47d28d62d4e1b0a96826e987c8fd857d81acecb`; IDF 6.1.1 | Optional cellular reference, not a linked modem stack |
| newmodem / nrwave | `vendor/newmodem` at `68d3b533c653906fca58b8353e505f27dad5e092` | Ninth equal peer developer reference; no current linked Rust runtime |

The [R0–R9 evidence index](../../experiments/sdr_integration/README.md) links the measured SDK, memory, and hardware reports. The common runtime is ESP-IDF 6.1.1 + FreeRTOS with public-IDF Wi-Fi migration ([unified/](unified/README.md)), built and validated on ESP32-S3 hardware (Field RX-only and Lab TX-gated BLE profiles; zero IDF patches). Separate standalone SDK pins remain unchanged. The [Radio OS roadmap](../../docs/sdr_lte_integration_plan.md) owns forward acceptance gates. The SDR overlay and its separate build helpers are documented in [SDR build notes](../../experiments/sdr_integration/build_notes.md).
Only list a gitlink as an actual build input where it is used. Reference-only pins are provenance, not linked objects. The gitlink pins and per-backend build provenance must agree. Each upstream retains its own
license; review compatibility before distributing a combined image.

## Marauder working dependency

| Item | Value |
|---|---|
| Upstream reference | https://github.com/justcallmekoko/ESP32Marauder.git |
| Working fork | https://github.com/haotianh9/ESP32Marauder.git |
| Working branch | `flippergotchi-csi` |
| Pinned working commit | `fe356c4c6115899ed87237344189cdb742188dbc` |
| Local path (ignored) | `firmware/esp32_firmware/ESP32Marauder/` |
| Sketch | `firmware/esp32_firmware/ESP32Marauder/esp32_marauder` |
| Flipper-UART build flags | `CDCOnBoot=default`, `UploadMode=cdc`, `-DMARAUDER_FLIPPER -DMARAUDER_DEBUG_USB_BOOT` |

`vendor/ESP32Marauder` remains the clean pinned *upstream reference* submodule
(`d9197cf063cede379104ca8673c2d952d66575a3`, v1.21.0). It is not the code we
flash, and it is never edited directly. Upstream features are ported into the
owned `flippergotchi-v121-features` branch one at a time.

## Legacy Marauder fresh-clone setup (optional)

```powershell
pwsh tools/init_esp32_firmware.ps1
```

The script clones the working fork, checks out the pinned commit, and verifies
HEAD. If the directory already exists it only verifies; it never discards local
work. To update the pin deliberately, commit a new hash here *and* in
`tools/package_esp_flasher_bundle.py`, then re-run the full Flipper-UART
validation before publishing a bundle.

## Build provenance

`tools/package_esp_flasher_bundle.py` writes `Pinned ESP32 fork commit`, the
actual worktree HEAD, the FlipperGotchi repo HEAD, and the `Firmware.bin`
SHA-256 into the bundle `README.txt`. It warns if the worktree is not at the
pinned commit. Treat a bundle without a matching provenance block as unverified.

Do not validate the Flipper app against a `CDCOnBoot=cdc` USB-debug image: it
speaks over USB CDC and can look silent on the Flipper GPIO UART path.
