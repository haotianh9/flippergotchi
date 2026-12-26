# Firmware (`firmware/`)

Device-side code for FlipperGotchi: the Flipper Zero FAP, ESP32-S2/S3 baseline and Unified Radio OS firmware, and historical USB bring-up probes.
Read-only upstream reference submodules live under [vendor/](../vendor), not here.

| Directory | Purpose |
| --- | --- |
| [flipper_app/](flipper_app/README.md) | Flipper Zero FAP (`flippergotchi.fap`, `v1.0`), action catalog, dual-CDC UART bridge, storage, telemetry, and policy |
| [esp32_firmware/](esp32_firmware/README.md) | ESP32-S2/S3 firmware index: [Unified S3 Radio OS](esp32_firmware/unified/README.md), `sdr_bridge/`, `rf_benchmark/`, `uart_stress/`, and gitignored `ESP32Marauder/` fork |
| [usb_cdc_probe/](usb_cdc_probe) | Historical USB CDC bring-up probe (not a product backend) |
| [usb_csi_probe/](usb_csi_probe) | Historical USB CSI bring-up probe (not a product backend) |

For dependency pins and build/flashing rules, see [DEPENDENCIES.md](esp32_firmware/DEPENDENCIES.md) and the [hardware development guide](../docs/current_hardware_development_guide.md).
