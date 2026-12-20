# Phase 2 bridge validation — ESP32-S2 USB CDC (2026-12-19)

Companion: [`docs/sdr_lte_integration_plan.md`](../../../docs/sdr_lte_integration_plan.md) (Phase 2),
[`phase1_validation_2026-12-19.md`](../phase1_validation_2026-12-19.md).

**Verdict: the Phase 2 `fg*` bridge command surface is validated on hardware over the
ESP32-S2 native USB CDC port.** All seven host-facing commands returned complete,
parseable replies. IQ snapshot is CRC-clean. The Flipper UI/action layer is **not**
wired yet, and the 115200-baud Flipper UART path has not been exercised here; this
run used native USB CDC (where the configured UART baud does not limit throughput).

## Firmware / transport

| Item | Value |
| --- | --- |
| Board | ESP32-S2 (rev v0.0), 4 MB flash, native USB-OTG, COM11 |
| Source | `vendor/esp-sdr` @ `3ab3b65` + `firmware/esp32_firmware/sdr_bridge` overlay |
| Build | `tools/build_espsdr_flipper.ps1`, pinned IDF `C:/fg/esp-idf-espsdr` |
| UART setting | `CONFIG_ESP_SDR_UART_BAUD=115200` (Flipper link; USB CDC validation below) |
| Final app | `esp_sdr.bin`, 649,312 B, SHA-256 `b9859fc24f972d96c18e6ee9018e4397e5215cbbe92f5ee315913a84cd74550b` |
| Flash | esptool v5.2.0, app at `0x10000`, **hash verified**, hard reset via RTS |
| Host client | `tools/flipper_sdr_bridge.py` with ufbt-bundled Python (pyserial 3.5) |

## Results

| Command | Result | Evidence |
| --- | --- | --- |
| `fgcap` | PASS | `FGCAP CHIP:ESP32S2 SDR:1 LTE_RX:0` |
| `fgradio status` | PASS | `FGRADIO MODE:SDR STATE:READY` |
| `fgradio reset` | PASS | `FGRADIO DONE STATUS:OK` |
| `fgsdr config -freq 2437 -rate 16 -fft 256 -avg 4 -gain auto` | PASS | `FREQ:2437 RATE:16 FFT:256 AVG:4`; no stray `OK` |
| `fgsdr spectrum 1000` | PASS | 5 frames, 256 bins, 16 MS/s, 2437 MHz, `FGRADIO DONE STATUS:OK` |
| `fgsdr power 1000` | PASS | `MEAN:65 PEAK:136 UNIT:CODE`, `FGRADIO DONE STATUS:OK` |
| `fgsdr snapshot 2048` | PASS | 2048 samples, 16 MS/s, 2437 MHz, CRC `6a74622d`, **CRC OK**, 139 µs capture |

Sanitized machine-readable results are retained beside this report as `cap.json`,
`status.json`, `reset.json`, `config.json`, `spectrum.json`, `power.json`, and
`snapshot.json`. The snapshot JSON contains a hex rendering of the IQ8 payload; no
raw capture is tracked by Git.

## Fixes made during validation

1. **Boot-log noise on the console.** ESP-IDF log lines were concatenated directly
   with `FGCAP` replies on native USB CDC. `tools/flipper_sdr_bridge.py` now recovers
   the last `FG*` token from a noisy line and ignores log-only lines. Regression tests
   cover the exact observed `Calling aFGCAP ...` case.
2. **Stray `OK` before `FGSDR CONFIG`.** `fb_config()` called `gain_command()`, which
   emits `OK`. Gain is now applied silently by setting `gain_mode`/`gain_code` and
   calling `gain_apply()` directly; the reset path does the same.
3. **Snapshot payload was not byte-exact.** A hand-rolled ASCII-hex snapshot path
   produced zero-filled tails after ~512 bytes on the S2 ROM CDC console. Replacing it
   with the upstream-proven `burst_send_capture(samples, 16, ...)` IQ8 binary path
   fixed this. The bridge now emits a `FGSDR SNAPSHOT ...` metadata line, then the
   upstream `DATA <n> <crc32> <us>` header and binary payload, then
   `FGRADIO DONE STATUS:OK`. The host client parses this as a bounded binary frame and
   still exposes a hex `data` field plus `crc_ok` in JSON.

Offline regression: `tests/test_flipper_sdr_bridge.py` — 13 tests, all passing.

## Not yet proven

- Flipper-side menu/action integration (`sdr_session` exists, but no UI action yet).
- 115200-baud Flipper UART throughput and backpressure with spectrum/snapshot frames.
- Known-emitter spectrum peak and RF lock-range sweep (same Phase 1 remainder).
- 30-minute spectrum/waterfall soak and heap-leak/UART-overflow gate.

## Reproduce

```bash
# Build and flash only on explicit hardware-authorized runs.
powershell -ExecutionPolicy Bypass -File tools/build_espsdr_flipper.ps1

PY="C:/Users/<user>/.ufbt/toolchain/x86_64-windows/python/python.exe"
OUT=experiments/sdr_integration/phase2_validation_2026-12-19_141506
"$PY" tools/flipper_sdr_bridge.py --port COM11 --out "$OUT/cap.json" cap
"$PY" tools/flipper_sdr_bridge.py --port COM11 --out "$OUT/status.json" status
"$PY" tools/flipper_sdr_bridge.py --port COM11 --out "$OUT/reset.json" reset
"$PY" tools/flipper_sdr_bridge.py --port COM11 --out "$OUT/config.json" config \
  --freq 2437 --rate 16 --fft 256 --avg 4 --gain auto
"$PY" tools/flipper_sdr_bridge.py --port COM11 --out "$OUT/spectrum.json" spectrum --ms 1000
"$PY" tools/flipper_sdr_bridge.py --port COM11 --out "$OUT/power.json" power --ms 1000
"$PY" tools/flipper_sdr_bridge.py --port COM11 --out "$OUT/snapshot.json" snapshot --samples 2048
```
