# Marauder Bring-Up Log

## Status

- Flipper firmware: Official
- Flipper-side app: ESP32 WiFi Marauder
- ESP32 board: Flipper Wi-Fi Dev Board / ESP32-S2
- ESP32 firmware: ESP32 Marauder

## Result

- [x] Flipper app launches
- [x] ESP32 responds
- [x] Device info works
- [x] Passive AP scan works

## Meaning

The basic chain is confirmed:

Flipper app
  -> GPIO/UART
  -> ESP32 Marauder firmware
  -> Wi-Fi scan
  -> UART response
  -> Flipper display

## Next step

Trace the Flipper-side Marauder UART command path, then build our own minimal FlipperGotchi app.
