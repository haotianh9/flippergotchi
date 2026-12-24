# S2 ESP-SDR baseline — E11–E19 / E21 (2026-12-24)

Companion: [`docs/rf_characterization_campaign.md`](../../docs/rf_characterization_campaign.md)
(E11–E19, E21), roadmap §8.10 WP2. **Read-only measurements on the already-flashed S2
ESP-SDR image; no S3, no Flipper transport, no calibrated RF reference.** A flash-backup
attempt for E05 is recorded at the end; no flash write occurred.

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

## E21 — short stability (10 s, 16 MS/s, 256 bins, manual gain 40)

4,729 frames in 10.0015 s (472.8 frames/s), valid coverage 0.7565%, **0 drops, 0 abandoned**.
This is a short stability check, not the 60-minute endurance gate.

## E11 — known channel-6 signal, fixed manual gain 40 (80 MS/s, 256 bins, 2 s)

Power codes are relative uncalibrated values (higher = stronger; 20·log10 in normalized Q15
FFT domain, `db_multiplier` 2). AGC was disabled (`GAIN MANUAL 40`) after an initial AGC run
showed gain indices swinging from 12 to 82 frame-to-frame. Five repeated blocks per channel;
table shows median [min–max]. Passband = `|f| ≤ 10 MHz` around the tuned center; stopband =
20–35 MHz offset.

| Center | Channel | Passband mean code (median [range]) | Stopband mean code | Contrast |
| ---: | --- | --- | ---: | ---: |
| 2437 MHz | 6 (owned AP) | **51.4** [45.5–56.9] | 15.2 | **36.2** [30.3–41.4] |
| 2412 MHz | 1 | 35.2 [30.5–36.2] | 11.9 | 23.4 [19.3–24.2] |
| 2462 MHz | 11 | 32.0 [30.9–33.3] | 12.7 | 19.3 [18.6–19.8] |

At fixed gain, tuning to the occupied channel raises near-center power relative to the two
other channels (about +16 codes vs ch 1 and +19 codes vs ch 11 in passband median). The
spectral shape is dominated by the analog filter response around DC; this is a **relative
known-channel occupancy observation**, not a calibrated sensitivity or narrowband peak
measurement. Ambient/other APs were not excluded, and no external reference instrument was
used. Single-block runs varied (e.g. one 2437 block gave 78.2), which is why five repeats
are reported.

## E12 — frequency sweep at fixed gain (80 MS/s, 2 s, 256 bins, manual gain 40)

| Center MHz | Passband mean code | Stopband mean code | Contrast |
| ---: | ---: | ---: | ---: |
| 2400 | 30.5 | 11.8 | 18.7 |
| 2410 | 34.5 | 12.1 | 22.3 |
| 2420 | 36.8 | 13.1 | 23.7 |
| 2427 | 49.1 | 17.1 | 32.0 |
| 2437 | 78.2 | 14.8 | 63.4 |
| 2447 | 51.2 | 15.0 | 36.1 |
| 2454 | 46.5 | 14.0 | 32.5 |
| 2462 | 50.1 | 13.6 | 36.5 |
| 2472 | 33.2 | 12.0 | 21.2 |

The passband rises across the channel-6 span (2427–2447 MHz) and peaks at 2437 MHz. The
elevated 2462 point is not explained by the channel-6 source alone (possible ambient AP on
channel 11 or filter response) and is reported without interpretation. One frame in the
2454 run reported `gain_index` 168 while the other 951 frames reported 40 (single-frame
metadata anomaly; frame CRC still valid). This sweep is one block per point, not a calibrated
frequency-response measurement.

## E13 — sample-rate comparison (2437 MHz, 2 s, 256 bins, manual gain 40)

| Rate | Frames | Frames/s | Coverage | Mean code | Max code | Min code |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 16 MS/s | 941 | 470.4 | 0.7526% | 51.6 | 65.1 | 47.3 |
| 40 MS/s | 942 | 470.9 | 0.3014% | 30.9 | 66.9 | 15.0 |
| 80 MS/s | 936 | 467.4 | 0.1496% | 30.1 | 90.8 | 13.7 |

Frame rate is similar across rates; coverage falls as the same 256-sample FFT spans less
time. Mean/max/min codes are not directly comparable across rates because bin bandwidth and
window normalization change; they are retained as relative shape descriptors only.

## E15 — manual gain sweep (2437 MHz, 80 MS/s, 2 s, 256 bins)

| Gain index | Passband mean code | Stopband mean code | Max code | Saturated bins |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 12.4 | 6.1 | 37.0 | 0 |
| 20 | 21.3 | 7.2 | 41.7 | 0 |
| 40 | 36.3 | 11.7 | 52.2 | 0 |
| 60 | 71.2 | 19.3 | 85.5 | 0 |
| 82 | 109.0 | 44.2 | 119.7 | 0 |

Gain indices are PHY table entries, not dB. Passband power rises monotonically with index
and no bin reached the 255 code ceiling at the strongest setting for this ambient signal;
saturation/compression at higher input levels was not tested. Each run reported a single
constant `gain_index` matching the requested value.

## E05 preparation — flash backup attempt and board state

To run E05 (common-source Wi-Fi RSSI with the `rf_benchmark` firmware), a full 4 MB flash
backup was attempted with esptool v5.7.0 (`read-flash 0x0 0x400000`) before any write.
The read aborted at about 100 KB with `Serial data stream stopped: Possible serial noise or
corruption`. **No flash write occurred.** Afterward COM11 remained present in Windows but
serial open calls hung or were denied; a physical unplug/replug (or BOOT/RESET) is required
before further S2 work. The board state must be verified before attempting E05 again.

## Not done / open

- E05 common-source Wi-Fi RSSI benchmark requires flashing the `rf_benchmark` firmware and is
  blocked by the board transport state above; flashing needs explicit approval.
- E10 CSI is not implemented (`CSI:0`).
- S3 (E01–E04 for S3, paired S2/S3 comparison) still has no enumerated port.
- Flipper-mediated transport (RF5/E20) and calibrated RF (E25) remain open.
- Raw IQ/spectrum artifacts are kept only in ignored `tmp/`; only sanitized manifests and this
  report are committed.
