# Phase 1 on-device validation — ESP-SDR on ESP32-S2 (2026-12-19)

Companion: [`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md) (Phase 1),
[`baseline.md`](baseline.md), [`build_notes.md`](build_notes.md).

**Verdict: Phase 1 receive-only bring-up PASSED on hardware.** ESP-SDR runs standalone
on the ESP32-S2 and delivers valid IQ captures and spectrum frames over the board's
native USB. No transmit path exists (ESP-SDR is receive-only).

## Hardware / flash

| Item | Value |
| --- | --- |
| Chip | ESP32-S2 (rev v0.0), 4 MB flash, USB-OTG, MAC `<redacted-mac>` |
| Firmware | ESP-SDR `esp32s2`, built from `vendor/esp-sdr` @ `3ab3b65` (IDF pin `25fe69f946`) |
| Flash tool | esptool v5.7.0 over native USB (COM10, then app enumerates on COM11) |
| Write result | 644,416 B written at `0x10000` (bootloader `0x1000`, partition `0x8000`), **hash verified** |
| App identity | `INFO` → `S2SDR 6 burst 12284` (burst mode, 12,284-sample S2 max) |
| Rollback | `tmp/esp_flasher/marauder_restore_stage/` (checksummed Marauder restore) |

`CAPS` → `VERSION GPIO SPEC SPECN SPECCAPS SPECSTAT DCT UARTBAUD RXLIMITS SERIALLEASE DUALSERIAL TUNEEXT RX40 RX16 LPFANA GAIN HWAGC IQ8`.
`LIMITS?` → gain `[0,82,1]`, bandwidth `[15,60,1,0]`, rates `[80M,40M,16M]`, bits `[8,10]`.

## Tests

| Test | Result | Evidence |
| --- | --- | --- |
| INFO / CAPS / LIMITS | PASS | see above |
| IQ capture (≥2048 samples) | PASS | 2048/4096/8192 samples; CRC32 verified; `capture_us` 141/269/525 (≈ n/16 MS/s + overhead) |
| Spectrum (FFT) | PASS | 935 frames in 2.0 s, 256 bins @16 MS/s, **0 drops, 0 abandoned** |
| Frequency command | PASS | `FREQ` accepted across 100–6000 MHz (command range); RF lock range is narrower (~1850–2650 MHz, upstream-measured — not re-measured with a known source here) |
| Gain control | PASS | `GAIN?`, `GAIN MANUAL 0/40/82`, `GAIN HARDWARE` all OK; capture at each gain |
| Repeated capture stability | PASS | 5× 2048-sample captures, all payloads complete, no crash |
| Known Wi-Fi channel peak | INCONCLUSIVE | ambient only; no controlled signal source — edge/DC energy dominates; needs a known emitter to assert a bin |
| Synthetic selftest | N/A | no selftest command exposed by the S2 firmware; FFT path exercised by spectrum frames |

## Finding: S2 USB-console small-capture quirk

Captures with **< 2048 samples** (payload < 4096 B, both CAP16 and CAP20) return the
`DATA` header line but the binary payload stalls in the S2 USB-console TX buffer until
the **next device write** (verified: a following `INFO` flushes the payload, then the
`INFO` reply). Captures **≥ 2048 samples** flush normally.

- Workaround baked into `tools/espsdr_probe.py`: for payloads < 4096 B, `capture()`
  nudges with `INFO`, reads the payload, then drains the `INFO` reply. Regression tests
  in `tests/test_espsdr_probe.py` (`CaptureFlushTest`, fake serial simulating the quirk).
- Practical guidance: use **≥ 2048 samples** for IQ snapshots on the S2 USB path.

## Retained artifacts (raw, gitignored under `experiments/sdr_integration/devrun_*/`)

- `devrun_2026-12-19_093933_capture` — 4096-sample CAP16 (CRC `be360c18`)
- `devrun_2026-12-19_093951_spectrum` — 2 s / 256-bin spectrum, 935 frames
- `devrun_2026-12-19_094535_capture` — 1024-sample CAP16 via flush fallback (CRC `58fb4d1d`)

## How to prepare a known spectrum (easiest first)

You do not need lab equipment to sanity-check the peak position. Pick whichever is
handiest:

1. **Phone hotspot or Wi-Fi router on a fixed 2.4 GHz channel (easiest).**
   - Set the AP to **channel 6 = 2437 MHz** (or channel 1 = 2412 MHz). On Android
     hotspot pick 2.4 GHz + channel 6; most routers let you pin the channel.
   - Put the board ~1 m away and keep traffic flowing (ping/stream) so the channel
     is busy.
   - Run `freq 2437` then a spectrum; expect elevated power codes near the center
     bins. Switch the AP to channel 1 and confirm the energy moves/drops when you
     retune to 2437 — that proves the peak tracks frequency.
   - Caveat: a Wi-Fi channel is ~20 MHz wide, wider than the 16 MS/s (16 MHz)
     capture span, so it fills the span rather than a single sharp bin.
2. **A second ESP32 / USB Wi-Fi adapter in AP mode** — same idea, more controllable
   than a phone (fixed channel, known SSID, can beacon-flood).
3. **Signal generator / CW source (sharpest test).** Set a continuous carrier at
   2437 MHz (e.g. -30 dBm) and expect a single narrow peak at the center bin.
   This is the cleanest way to verify the FFT bin mapping and to measure the RF
   lock range by sweeping the generator while holding `freq` fixed.

For any of these, the current ESP32 cannot be the emitter while it is running
ESP-SDR — use a separate device (phone/router/dongle/another board).

## Next (Phase 1 remainder / Phase 2)

- Known-emitter peak check using one of the setups above; then RF lock-range sweep
  with a controlled source (upstream says ~1850–2650 MHz).
- Phase 2: Flipper-controlled SDR — UART bridge + Flipper services, respecting the
  115200-baud link budget (all DSP stays on the ESP32). See
  `firmware/esp32_firmware/sdr_bridge/flipper_bridge.h` and
  `tools/flipper_sdr_bridge.py`.
