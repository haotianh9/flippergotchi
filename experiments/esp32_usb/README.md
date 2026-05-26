# ESP32 USB Experiment Data

This folder keeps the direct-USB ESP32 validation artifacts that were used to isolate firmware-side
issues before returning to the Flipper UART path.

Kept runs:

- USB CDC transport proof
- direct USB CSI probe proof
- direct USB Marauder Wi-Fi and RSSI proof
- direct USB passive CSI proof
- direct USB router CSI proof

These runs are important as firmware bring-up evidence, but they are not the main study path for
the current lesson sequence. The current course focuses on the Flipper-path data in
`experiments/flipper_sd/`.
