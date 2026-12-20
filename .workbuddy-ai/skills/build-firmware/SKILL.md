---
name: build-firmware
description: Build the Flipper Zero app and the separate Marauder or receive-only ESP-SDR firmware backend; distinguish build, staging and deployment.
triggers:
  - build firmware
  - build flipper app
  - build esp32
  - build marauder
  - ufbt
  - arduino-cli
  - build release
  - flash firmware
  - package release
  - push to flipper
---

# Build Firmware Skill

## Build the Flipper App

```bash
cd firmware/flipper_app
ufbt
```

### Upload to Flipper

```bash
cd firmware/flipper_app
ufbt launch
```

Installs to `/ext/apps/GPIO/flippergotchi.fap`

## Build ESP32 Firmware

### Flipper-path runtime (validated, default)

This is the image that works when ESP32 is connected to Flipper via GPIO UART:

```powershell
C:\fg\arduino-cli.exe compile --config-file C:\fg\arduino-cli-local.yaml `
  --libraries C:\fg\arduino-user\libraries `
  --library C:\fg\arduino-user\libraries\EspSoftwareSerial `
  --fqbn esp32:esp32:esp32s2:PartitionScheme=min_spiffs,FlashSize=4M,PSRAM=enabled,CDCOnBoot=default,UploadMode=cdc `
  --build-property "compiler.cpp.extra_flags=-DMARAUDER_FLIPPER -DMARAUDER_DEBUG_USB_BOOT" `
  --build-path C:\fg\b_flipper_uart_dbg `
  firmware\esp32_firmware\ESP32Marauder\esp32_marauder
```

Key flags:
- `CDCOnBoot=default` — Marauder console stays on ESP32 UART pins for Flipper to talk to
- `UploadMode=cdc` — still allows flashing over ESP32-S2 native USB
- `-DMARAUDER_FLIPPER` — enables Flipper-specific code paths
- `-DMARAUDER_DEBUG_USB_BOOT` — validated for end-to-end runtime

### USB-debug path (development only, NOT for Flipper runtime)

```powershell
C:\fg\arduino-cli.exe compile --config-file C:\fg\arduino-cli-local.yaml `
  --libraries C:\fg\arduino-user\libraries `
  --library C:\fg\arduino-user\libraries\EspSoftwareSerial `
  --fqbn esp32:esp32:esp32s2:PartitionScheme=min_spiffs,FlashSize=4M,PSRAM=enabled,CDCOnBoot=cdc,UploadMode=cdc `
  --build-property compiler.cpp.extra_flags=-DMARAUDER_FLIPPER `
  --build-path C:\fg\b_usb_debug `
  firmware\esp32_firmware\ESP32Marauder\esp32_marauder
```

**Warning**: The flagless experimental build at `C:\fg\b_flipper_uart\` hits `BROWN_OUT_RST` loops
during Flipper-path smoke tests. Always use the `-DMARAUDER_DEBUG_USB_BOOT` build for Flipper runtime.

## Build Marauder v1.0 Release (historical v08 helper name)

One-pass build of Flipper app + ESP32 firmware + flasher bundle:

```powershell
powershell -ExecutionPolicy Bypass -File tools/build_v08_release.ps1
```

## Package ESP Flasher Bundle

```bash
python tools/package_esp_flasher_bundle.py --build-dir C:\fg\b_flipper_uart_dbg
```

Creates the bundle that the Flipper ESP Flasher app can use to flash the ESP32 from Flipper GPIO.

## Push Release to Flipper

```bash
python tools/push_v08_release_to_flipper.py
```

Stages on Flipper SD:
- `/ext/apps/GPIO/flippergotchi.fap`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/esp32_marauder.ino.bootloader.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/esp32_marauder.ino.partitions.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/Firmware.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/README.txt`

## Blind Flash via Flipper

For unattended ESP32 flashing (requires Flipper ESP Flasher app):

```bash
python tools/blind_flash_v08_via_flipper.py
```

## Flash ESP32 Direct (development)

Direct USB flashing bypasses the Flipper:

```bash
esptool.py --chip esp32s2 --port COM7 --baud 115200 write_flash -z 0x0 esp32_marauder.ino.bin
```

## Backend and provenance boundary

The Marauder commands above apply only to that Wi-Fi firmware. ESP-SDR is a separate pinned
ESP-IDF backend; consult `firmware/esp32_firmware/DEPENDENCIES.md` and the SDR build notes for its
build profile. No combined Radio OS image is available. Building or staging never authorizes
flashing; use the relevant hardware acceptance evidence before any release claim.

## Prerequisites

- `ufbt` installed (Flipper build tool)
- `arduino-cli` at `C:\fg\arduino-cli.exe` with config at `C:\fg\arduino-cli-local.yaml`
- Libraries at `C:\fg\arduino-user\libraries` including `EspSoftwareSerial`
- For ESP32 direct flash: `esptool.py` installed
