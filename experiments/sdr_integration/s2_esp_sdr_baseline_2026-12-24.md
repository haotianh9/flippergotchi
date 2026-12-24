# S2 ESP-SDR baseline — E11 / E16–E19 (2026-12-24)

Companion: [`docs/rf_characterization_campaign.md`](../../docs/rf_characterization_campaign.md)
(E11, E16–E19), roadmap §8.10 WP2. **Read-only measurements on the already-flashed S2
ESP-SDR image; no flashing, no S3, no Flipper transport, no calibrated RF reference.**

## Hardware / firmware / transport

| Item | Value |
| --- | --- |
| Board | ESP32-S2 Wi-Fi Dev Board (official baseline); exact MAC not re-read this session |
| Port | `COM11`, USB CDC, VID:PID `303A:0002` |
| Firmware | standalone ESP-SDR, `INFO` → `S2SDR 6 burst 12284` (Phase 1 image, not the Flipper bridge) |
| Firmware provenance | `vendor/esp-sdr` @ `3ab3b65`; recorded build SHA-256 `a10c479f…` (not re-read from device) |
| Capabilities | `CAPS VERSION GPIO SPEC SPECN SPECCAPS SPECSTAT DCT UARTBAUD RXLIMITS SERIALLEASE DUALSERIAL TUNEEXT RX40 RX16 LPFANA GAIN HWAGC IQ8` |
| Limits | `gain [0,82,1]`, `bandwidth [15,60,1,0]`, `rates [80M,40M,16M]`, `bits [8,10]` |
| Reference source | owned AP `<redacted-target>`, channel 6 (2437 MHz), laptop link 86% (known normal Wi-Fi, uncalibrated) |
| Raw evidence | `tmp/s2_rf_2026-12-24/` (ignored, not committed); sanitized manifests in [`rf_benchmark/s2_baseline_2026-12-24/`](rf_benchmark/s2_baseline_2026-12-24/) |

## E16 — sampling rate / capture duration (4096 CAP16 samples)

| Rate | `capture_us` | Theoretical `samples/rate` | Overhead |
| ---: | ---: | ---: | ---: |
| 16 MS/s (code 6) | 266 µs | 256.0 µs | 10 µs |
| 40 MS/s (code 1) | 113 µs | 102.4 µs | 10.6 µs |
| 80 MS/s (code 0) | 61 µs | 51.2 µs | 9.8 µs |

All three captures CRC32-verified by `tools/espsdr_probe.py`. The implied sample rate is
consistent with the requested rate; `capture_us` includes ~10 µs fixed overhead.

## E17 — maximum snapshot

`CAP16` 12,284 samples at 16 MS/s: `capture_us` 778 µs (theoretical 767.75 µs), CRC32
verified (`852f2c5a`). Matches `S2SDR 6 burst 12284`.

## E18 — capture coverage (snapshot spectrum mode, 256 bins)

| Setting | Frames | Pairs | Elapsed | Valid coverage |
| --- | ---: | ---: | ---: | ---: |
| 16 MS/s, ch 6 | 920 | 235,520 | 2.0005 s | **0.7358%** |
| 80 MS/s, ch 6, manual gain 40 | 950 | 243,200 | 2.0025 s | **0.1518%** |

Coverage is valid IQ pairs divided by elapsed time × sample rate. S2 has no continuous
capture: reception is burst snapshots with gaps, so coverage is well under 1% at both
rates. Do not interpret these spectra as gap-free observation.

## E19 — FFT / spectrum update performance (256 bins, native USB)

| Setting | Frames | Frames/s | Drops | Abandoned |
| --- | ---: | ---: | ---: | ---: |
| 16 MS/s, ch 6 | 920 | 459.9 | 0 | 0 |
| 80 MS/s, ch 6, manual gain 40 | 950 | 474.4 | 0 | 0 |

All runs ended `status 0`, `stopped_by_host 0`, zero dropped/abandoned FFTs. This is native
USB throughput, not the 115200-baud Flipper bridge.

## E11 — known channel-6 signal, fixed manual gain 40 (80 MS/s, 256 bins, 2 s)

Power codes are relative uncalibrated values (higher = stronger; 20·log10 in normalized Q15
FFT domain, `db_multiplier` 2). AGC was disabled (`GAIN MANUAL 40`) after an initial AGC run
showed gain indices swinging from 12 to 82 frame-to-frame, which confounded frequency
comparison. Passband = `|f| ≤ 10 MHz` around the tuned center; stopband = 20–35 MHz offset.

| Center | Channel | Passband mean code | Stopband mean code | Contrast |
| ---: | --- | ---: | ---: | ---: |
| 2437 MHz | 6 (owned AP) | 49.6 | 18.6 | **31.1** |
| 2412 MHz | 1 | 36.1 | 13.0 | 23.2 |
| 2462 MHz | 11 | 28.6 | 11.0 | 17.6 |

At fixed gain, tuning to the occupied channel raises near-center power relative to the two
other channels (about +13.5 codes vs ch 1 and +21 codes vs ch 11). The spectral shape is
dominated by the analog filter response around DC; this is a **relative known-channel
occupancy observation**, not a calibrated sensitivity or narrowband peak measurement.
Ambient/other APs were not excluded, and no external reference instrument was used.

## Not done / open

- E05 common-source Wi-Fi RSSI benchmark requires flashing the `rf_benchmark` firmware; the
  connected S2 currently runs ESP-SDR, and flashing needs explicit approval.
- E10 CSI is not implemented (`CSI:0`).
- S3 (E01–E04 for S3, paired S2/S3 comparison) still has no enumerated port.
- Flipper-mediated transport (RF5/E20) and calibrated RF (E25) remain open.
- Raw IQ/spectrum artifacts are kept only in ignored `tmp/`; only sanitized manifests and this
  report are committed.
