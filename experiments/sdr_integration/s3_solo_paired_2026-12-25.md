# S3 solo + paired S2/S3 RF benchmark (2026-12-25)

Companion: [`docs/rf_characterization_campaign.md`](../../docs/rf_characterization_campaign.md)
(Stage 0 E01–E04, Stage 1 E05/E07, Stage 2 E11/E14, Stage 3 E16/E17), roadmap §8.10 WP2.
**Both boards were attached simultaneously on distinct USB ports** (S2 native USB CDC,
S3 CH343 UART bridge). S3 was brought up from the R0 `lte_sockets` image to standalone
ESP-SDR, then both boards were measured solo and paired, and both were restored to
standalone ESP-SDR. All results are **uncalibrated, relative**; no professional RF
instrument, no calibrated reference source, no Flipper path.

## Board identity and transport (E01 / E02 / E04)

| Item | S2 | S3 |
| --- | --- | --- |
| Port | `COM10`, native USB CDC, VID:PID `303A:0002`, 2 Mbaud | `COM9`, CH343 USB-UART bridge, VID:PID `1A86:55D3`, UART0 GPIO43/44 |
| Chip | ESP32-S2 | ESP32-S3 (QFN56, rev v0.2), dual-core + LP core 240 MHz, **8 MB PSRAM** |
| Flash | 4 MB | 16 MB (manufacturer 0x68 / device 0x4018, quad eFuse) |
| MAC | not re-read this session | `<redacted-mac>` |
| Pre-session firmware | ESP-SDR `S2SDR 6 burst 12284` | R0 `lte_sockets` (ESP-IDF 6.1.1, project `lte_sockets` app version `c47d28d`) |
| ESP-SDR identity | `S2SDR 6 burst 12284`, `TRANSPORT USB 0` | `S3SDR 6 burst 16380`, `TRANSPORT UART 2000000` |
| ESP-SDR CAPS | `... RXLIMITS SERIALLEASE DUALSERIAL TUNEEXT RX40 RX16 LPFANA GAIN HWAGC IQ8` | `... RING SPEC SPECN SPECCAPS SPECSTAT DCT` (adds ring/continuous SPEC) |
| ESP-SDR LIMITS | gain [0,82,1], bandwidth [15,60,1,0], rates [80M,40M,16M], bits [8,10] | gain [0,82,1], bandwidth [13,69,1,0], rates [80M,40M,16M], bits [8,10] |
| ESP-SDR app SHA-256 | `d402bb74…` (644,416 B) | `d0b40288…` (675,056 B) |

S3 CH343 bridge drops bytes intermittently at 2 Mbaud; `BAUD 1000000` gives 12/12
CRC-verified CAP16 captures, so S3 CAP16 measurements ran at **1 Mbaud UART**.
The native USB Serial/JTAG port of S3 was not attached, so S3's ring-capture `SPEC`
(USB-only: `SPEC` over UART returns `ERR transport`) could not be exercised.

## Flash / restore record (S3)

1. Backed up S3 `0x0..0x100000` (bootloader + partition table + full `lte_sockets` app)
   to ignored `tmp/s3_backup_2026-12-25/s3_preflash_0x0_0x100000.bin`,
   SHA-256 `ab5b1e5b24b5ff1cc5a5191b6a64c090b671ec1183b9c651657bc558603cafdb`.
2. Flashed S3 ESP-SDR (`vendor/esp-sdr/build-s3/`, `--flash-mode dio --flash-freq 80m
   --flash-size 2MB`, bootloader `0x0`, partitions `0x8000`, app `0x10000`), verified
   `INFO` → `S3SDR 6 burst 16380`.
3. For paired Wi-Fi E05/E07, built a UART0-console `rf_benchmark` S3 variant
   (`tools/build_rf_benchmark.ps1 -Target s3_uart`, `CDCOnBoot=default,USBMode=default`;
   app 685,152 B, SHA-256 `d52349f4…`) and flashed it to S3; S2 used the existing
   `rf_benchmark` build (`88592801…`). Both reported `RBINFO CHIP:ESP32S? FW:rf-benchmark-1`.
4. Restored standalone ESP-SDR to both boards, hash-verified, and confirmed
   `S2SDR 6 burst 12284` (COM10) and `S3SDR 6 burst 16380` (COM9 @2 Mbaud).
   The `lte_sockets` backup remains in ignored `tmp/` if the pre-session S3 image is
   needed again.

## E16 — sampling rate / capture duration (4096 CAP16, paired)

| Rate | S2 `capture_us` | S2 overhead | S3 `capture_us` | S3 overhead |
| ---: | ---: | ---: | ---: | ---: |
| 16 MS/s | 269 µs | 13.0 µs | 262 µs | 6.0 µs |
| 40 MS/s | 115 µs | 12.6 µs | 108 µs | 5.6 µs |
| 80 MS/s | 64 µs | 12.8 µs | 58 µs | 6.8 µs |

Both boards track the requested sample rate with a small fixed overhead (~13 µs on S2,
~6 µs on S3; S3's dual-core/USB-Serial-JTAG backend has lower capture overhead).

## E17 — maximum snapshot (16 MS/s, paired)

| Board | Max samples | `capture_us` | Theoretical | Overhead |
| --- | ---: | ---: | ---: | ---: |
| S2 | 12,284 | 780 µs | 767.75 µs | 12.25 µs |
| S3 | 16,380 | 1030 µs | 1023.75 µs | 6.25 µs |

Matches the pinned `vendor/esp-sdr` capability table (S2 12,284 / 0.768 ms vs S3
16,380 / 1.024 ms) and each board's `INFO` burst number, all CRC32 verified. This is a
confirmed hardware capability difference, not a firmware configuration artifact.

## E11 / E14 — paired CAP16 IQ-burst spectrum (80 MS/s, manual gain 40, 4096 samples × 3 bursts)

Power-averaged 4096-point FFT (relative log-magnitude codes, passband `|f|≤10 MHz`,
stopband `20–35 MHz`; `analysis/esp_sdr_iq.py`, dependency-free, FFT verified against
numpy to ~6e-14):

| Center | S2 pass / stop / contrast | S3 pass / stop / contrast |
| ---: | --- | --- |
| 2437 MHz (CH 6, owned AP) | 68.0 / 29.1 / **38.9** | 38.9 / 29.1 / **9.8** |
| 2400 MHz (quiet low edge) | 35.7 / 28.3 / 7.4 | 39.9 / 29.2 / 10.7 |
| 2472 MHz (quiet high edge) | 35.5 / 26.2 / 9.3 | 44.6 / 29.4 / 15.2 |

S2's CAP16 burst spectrum shows the expected channel-6 contrast (38.9) over the quiet
edges (~7–9), consistent with its SPEC-based E11/E14 results. S3's CAP16 bursts show
**no channel-6 peak** (9.8 at 2437 vs 10.7/15.2 at the edges); S3's intended spectrum
path is the ring-capture `SPEC` which is USB-only and unavailable on the CH343 UART
bridge. Therefore S3's CAP16 contrast is **not** a like-for-like substitute for S2's
SPEC spectrum, and these numbers must not be read as S3 having weaker RF reception.
The CAP16 method difference on S3 is an open capability question for a future native-USB
S3 attachment.

## E05 / E07 — paired common-source Wi-Fi RSSI (concurrent, same desk/time window)

Both boards passively received the owned AP while running `rf_benchmark` in the same
time window. CH 6: 5×30 s; CH 1 and CH 11: 3×15 s each (`distance_m=0` sentinel).

| Channel | S2 RSSI median | S3 RSSI median | Δ S3−S2 (median) | S2 frames median | S3 frames median | S2 mgmt median | S3 mgmt median |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | -81.0 | -81.0 | 0.0 | 491 | 643 | 457 | 629 |
| 6 | -59.0 | -62.0 | -3.0 | 1,663 | 1,256 | 1,402 | 1,032 |
| 11 | -60.0 | -63.0 | -3.0 | 959 | 1,159 | 465 | 622 |

Per-repeat frame counts on CH 6 tracked tightly between the two boards (S2/S3 frame ratio
0.755–0.968 across repeats), confirming a genuine common-source paired observation and
showing that the large RSSI spread (S2 -37..-74, S3 -49..-63) came from time-varying
ambient/AP traffic, not board instability. On CH 6 S3 saw ~25% fewer management frames
than S2 (median -371 per 30 s), while on CH 1/11 S3 saw more total frames; the sign of
the frame-count difference is channel-dependent and not attributed to a single cause.
Paired RSSI medians agree within 0–3 dB on all three channels, with no calibrated
sensitivity claim.

Figures: [`fig10_paired_e05_e07_rssi.svg`](reports/paired_s2_s3_2026-12-25/fig10_paired_e05_e07_rssi.svg),
[`fig03_paired_e07_frames.svg`](reports/paired_s2_s3_2026-12-25/fig03_paired_e07_frames.svg),
[`fig06b_paired_e16_capture_us.svg`](reports/paired_s2_s3_2026-12-25/fig06b_paired_e16_capture_us.svg),
and [`fig04c_paired_cap16_contrast.svg`](reports/paired_s2_s3_2026-12-25/fig04c_paired_cap16_contrast.svg)
(report index: [`reports/paired_s2_s3_2026-12-25/README.md`](reports/paired_s2_s3_2026-12-25/README.md)).
Sanitized manifests: [`rf_benchmark/s3_paired_2026-12-25/`](rf_benchmark/s3_paired_2026-12-25/)
(CAP16/E11/E14) and [`rf_benchmark/s3_paired_e05_2026-12-25/`](rf_benchmark/s3_paired_e05_2026-12-25/)
(E05/E07, 22 manifests).

## Not done / open

- S3 native USB Serial/JTAG attachment to unlock ring-capture `SPEC` (E11–E15/E18/E19/E14
  like-for-like) and continuous IQ streaming.
- S2/S3 SPEC-based E11–E15/E18/E19 paired comparison; full 90-run distance/channel matrix
  (E08/E09), E06 reciprocal link, E10 CSI (`CSI:0`), E20–E22 Flipper transport, E25 calibration.
