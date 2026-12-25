# ESP32-S2 / S3 RF Characterization Campaign

Status: **in progress (updated 2026-12-25)** — S2 direct-USB baseline (E05, E11–E19, E21, E14),
S3 CH343-UART bring-up (E01–E04), paired S2/S3 runs (E05/E07, E10 passive CSI, E12 freq,
E13 rate, E15 gain, E16/E17, CAP16 E11/E14, >=60 s E21 stability; 9 paired SVG figures),
live Flipper Zero <-> S3 Unified E03/E20/E22 + endurance (`78/78` `r2` + `36/36` `r6`,
`SEQ:0..739`, 3×60 s `720`-frame `SDRSpec` @ `4.00 FPS`, `0` drops, `0` parser errors), and
**live `COM9` `unified-r8-3` (`532da4e0...`, `822,016 B`): 19/19 `test_unified_r7.py --cell`
PASS**, `fgcell selftest` `OK:1`, `fgcell lte/nr`, `fgcell bad` -> `FGRADIO ERR ARG`, **Flipper
`COM5` 5/5 MD5 SD sync w/ bridge FAP `403C63EF...` (`139,936 B`) & live `COM6` dual-CDC bridge
at `115200`/`230400`**, plus prior `COM5` `BLEObs` **43/43 sessions (`session_482..524`)**
(`820/820` `SDRSpec` `SEQ:0..819` @ `4.00 FPS`, `57/57` `CSI_SUM` ramp-free, `0` drops/reboots)
are recorded under [`experiments/sdr_integration/`](../experiments/sdr_integration/README.md).
Golden vectors pass (`cell_nr_vectors.py` 10/10, `lte_mib_vectors.py` 10/10,
`nr_mib_vectors.py` 7/7); R9 hardware replay (`analysis/r9_hardware_replay.py`) is
`"simulated": true`. All RF measurements are **uncalibrated**; unplugging `COM9` for live
Flipper `LTEScan`/`NRScan` + `flash_s3_via_flipper.py` end-to-end, outdoor/high-gain OTA
LTE/NR sync & PBCH/MIB, S3 native-USB ring `SPEC`, 60-min R8 soak, distance/orientation sweeps
(E08/E09), and calibrated RF (E25) remain open.
Canonical detailed execution plan for roadmap §8.12 of
[`sdr_lte_integration_plan.md`](sdr_lte_integration_plan.md). The roadmap owns stage gates;
this document owns experiment IDs, matrices, tooling layout and reporting requirements.

## 1. Overall design

This is a benchmark campaign, not a contest to see which board has a stronger signal. It
measures both boards under independent operation, mutual communication, SDR reception and
Flipper control, with an explicit separation of four comparisons:

| Comparison | Scientific question |
| --- | --- |
| S2 → S3 and S3 → S2 | Is bidirectional communication performance asymmetric? |
| Router → S2 and Router → S3 | With one common reference source, how do the receive paths differ? |
| USB vs Flipper | What data-rate and timing overhead does Flipper mediation add? |
| Standalone S3 vs unified-firmware S3 | Does firmware integration degrade previously verified capability? |

The second comparison is essential: swapping transmitter and receiver between the two boards
alone cannot separate transmit ability from receive ability. Every Wi-Fi and SDR benchmark
therefore uses the router (or another independent owned/authorized reference source) as a
common source in addition to board-to-board tests.

Available equipment: the two ESP32 boards, one router as common reference, a PC, and the
Flipper. Both boards can alternate between standard Wi-Fi transmitter and receiver. Choose
the connection path per experiment. No professional RF instrument is needed for Stages 0–5;
Stage 6 requires calibrated equipment.

## 2. Complete experiment list (7 stages, 25 tests)

### Stage 0 — Hardware and communication baseline (P0)

| ID | Experiment | Measurements |
| --- | --- | --- |
| E01 | Hardware identification | Chip/module/revision, flash, PSRAM, antenna type |
| E02 | Direct USB connection | Enumeration, communication, firmware identity |
| E03 | Flipper connection | UART communication, supply, capability query |
| E04 | Baseline firmware | Independent Wi-Fi and ESP-SDR builds for both boards; restore-image verification |

Both boards must be controllable independently from the PC before the Flipper path is tested.
The existing `tools/build_espsdr_s2.ps1` and `tools/build_espsdr_flipper.ps1` target S2;
S3 standalone build support is a prerequisite software task. Vendor upstreams remain read-only.

### Stage 1 — Wi-Fi RF communication capability (P0)

| ID | Experiment | Measurements |
| --- | --- | --- |
| E05 | Common source reception | RSSI distribution under the same router signal |
| E06 | Reciprocal link | S2→S3 and S3→S2 reception and communication performance |
| E07 | Channel dependence | Performance across Wi-Fi channels |
| E08 | Distance dependence | RSSI and reception rate vs distance |
| E09 | Antenna orientation | Antenna direction and polarization effects |
| E10 | CSI quality | CSI availability, amplitude stability, repeatability |

First-round Wi-Fi benchmark matrix (scalable; common source, both boards separately):

| Factor | Levels |
| --- | --- |
| Wi-Fi channel | CH 1, CH 6, CH 11 |
| Reference-source to receiver distance | 0.5 m, 1 m, 2 m, 3 m, 5 m |
| Paired repetitions | 5 |
| Observation per run | 30 s |
| Total runs | 90 |
| Net observation time | 45.0 min |

The 45 min excludes cabling, configuration, device swaps, data export, the separate
bidirectional link tests and antenna-orientation tests. Expected result: RSSI vs distance with
repetition error bars for S2 and S3. **Do not infer absolute receive sensitivity from distance** —
indoor reflection, multipath and antenna directionality dominate. Every figure must retain raw
values and repeated-measurement dispersion, not only a best-run screenshot.

### Stage 2 — SDR reception and spectrum capability (P0)

| ID | Experiment | Measurements |
| --- | --- | --- |
| E11 | Known signal detection | Whether a known Wi-Fi signal is identified correctly |
| E12 | Frequency response | Spectral position and verifiable receive range |
| E13 | Signal bandwidth | Spectrum integrity at different sample rates |
| E14 | Noise and SNR | Background spectrum, relative noise, signal-to-noise ratio |
| E15 | Gain response | Gain change, linear region, saturation fraction |

Use the two boards against each other: one transmits normal, standards-compliant traffic on an
owned Wi-Fi network; the other runs ESP-SDR. Compare background vs reference-traffic spectra.
Ordinary Wi-Fi transmission cannot cover ESP-SDR's full extended tuning range, so E12's first
round validates only bands with a known signal. Absence of a signal elsewhere is **not** evidence
that the hardware cannot receive there.

### Stage 3 — IQ sampling and compute performance (P1)

| ID | Experiment | Measurements |
| --- | --- | --- |
| E16 | Sampling rate | Actual sample rate and acquisition time |
| E17 | Snapshot size | Maximum valid IQ sample count |
| E18 | Capture coverage | Valid-sample fraction during continuous observation |
| E19 | FFT performance | FFT processing speed, spectrum update rate |

Capability differences documented by the pinned `vendor/esp-sdr` (`3ab3b65`) README and
`docs/iq-stream.md`; these are upstream claims to be re-verified on the pinned build and on
real hardware:

| Capability | S2 | S3 |
| --- | --- | --- |
| Nominal maximum snapshot rate | 80 MS/s | 80 MS/s |
| Maximum snapshot samples | 12,284 | 16,380 |
| Theoretical max snapshot at 16 MS/s | 0.768 ms | 1.024 ms |
| Native USB continuous capture | not supported | supported |
| CPU cores | 1 | 2 |

S3 upstream also supports a decimated continuous IQ USB output at roughly 15.625–250 kS/s. This
is **not** the same as 16 MS/s internal capture; verify it against the pinned revision and
hardware before treating it as a measured capability.

### Stage 4 — Flipper system performance (P1)

| ID | Experiment | Measurements |
| --- | --- | --- |
| E20 | USB vs Flipper | Latency, effective data rate, data integrity |
| E21 | Long-duration observation | 30/60 min stability, memory trend |
| E22 | Repeated task lifecycle | Repeated start/stop, resource restoration |

E20 must keep the same reference signal and observation configuration, and record counters on
both the ESP32 and Flipper sides where available. If the two transports require different
firmware, compare only end-to-end system behavior; do not attribute every difference to UART.

### Stage 5 — Synthesis and unified-firmware regression (P1)

| ID | Experiment | Measurements |
| --- | --- | --- |
| E23 | Independent benchmark comparison | All common S2/S3 metrics, uncertainty and capability boundaries |
| E24 | Unified firmware regression | Standalone S3 vs future unified-firmware S3 |

Freeze data and acceptance criteria after E23. Execute E24 only after the unified firmware exists.

### Stage 6 — Professional RF calibration (P2, non-blocking)

| ID | Experiment | Measurements |
| --- | --- | --- |
| E25 | Calibrated RF characterization | Absolute sensitivity, full frequency response, absolute power, dynamic range, frequency accuracy |

Only with suitable signal generators, spectrum analyzers and contained RF fixtures. Its absence
does not block Stages 0–5; unmeasured absolute quantities must be labeled, never invented.

## 3. Software modules (proposed layout; implement incrementally)

Do not create another repository. Add benchmark support to FlipperGotchi and reuse
`tools/espsdr_probe.py`, the SDR bridge and the Flipper action runner wherever possible.

```text
firmware/esp32_firmware/rf_benchmark/   shared S2/S3 standard Wi-Fi benchmark firmware
tools/build_espsdr_s3.ps1               S3 standalone ESP-SDR build
tools/build_rf_benchmark.ps1            S2/S3 benchmark firmware build
tools/rf_benchmark_runner.py            experiment execution
tools/rf_benchmark_manifest.py          per-run configuration and provenance records
analysis/analyze_rf_benchmark.py        per-run statistics
analysis/compare_rf_boards.py           paired S2/S3 comparison and figures
experiments/sdr_integration/rf_benchmark/   configurations and results
experiments/sdr_integration/baseline/       frozen independent baselines
experiments/sdr_integration/reports/        charts and statistical reports
tests/test_rf_benchmark.py                  offline tests
```

Implemented so far: `tools/build_espsdr_s3.ps1`, `firmware/esp32_firmware/rf_benchmark/`
(shared passive Wi-Fi benchmark firmware, S2/S3/S3-UART builds pass offline), `tools/build_rf_benchmark.ps1`,
`tools/rf_benchmark_runner.py`, `tools/run_s2_e14_noise_snr.py`,
`tools/run_paired_cap16_benchmark.py`, `tools/run_paired_e05.py`,
`tools/rf_benchmark_manifest.py`, `analysis/analyze_rf_benchmark.py`,
`analysis/compare_rf_boards.py`, `analysis/plot_rf_benchmark.py`,
`analysis/esp_sdr_noise.py`, `analysis/esp_sdr_iq.py`,
`analysis/make_s2_first_round_report.py`, `analysis/make_paired_s2_s3_report.py`,
`tests/test_rf_benchmark.py`,
`tests/test_rf_benchmark_runner.py`, `tests/test_esp_sdr_noise.py` and `tests/test_esp_sdr_iq.py`.
On-device S2 execution (E05, E11–E19, E21, E14) and S3 solo + paired S2/S3 execution
(E01–E04, E05/E07, E11/E14 CAP16, E16/E17) are done; CSI capture (E10), S3 native-USB
ring SPEC, Flipper transport and unified-firmware regression (E24) remain future work. Paths
above are the target layout, not proof that every module exists. Raw captures stay outside Git
under the [evidence policy](evidence_policy.md); commit only sanitized manifests, tables,
aggregate figures and acceptance reports.

Manifest schema (`rf-bench-v1`) records run/experiment IDs, board, chip, firmware hash and SDK,
transport, reference-source calibration status, conditions, timestamps, numeric metrics, failure
flags and raw-evidence availability. The analyzer emits per-condition median/MAD/min/max; the
comparator pairs identical conditions across boards and emits a dependency-free SVG. Neither
tool invents missing data or converts an accepted command into a measured RF capability.

## 4. Required figures

| Figure | Content |
| --- | --- |
| Fig. 1 | Hardware and benchmark experiment architecture |
| Fig. 2 | Wi-Fi RSSI and reception rate vs distance |
| Fig. 3 | Channel and antenna-orientation dependence |
| Fig. 4 | SDR spectrum and reference-signal detection |
| Fig. 5 | SNR, gain, saturation and relative noise |
| Fig. 6 | IQ snapshot length and capture coverage |
| Fig. 7 | FFT and signal-processing performance |
| Fig. 8 | USB vs Flipper transport performance |
| Fig. 9 | Long-duration stability |
| Fig. 10 | Independent S2/S3 performance and later unified-firmware comparison |

## 5. First round — minimum closed loop, not all 25 experiments

Priority: **E01–E05 and E11**. Hardware identification, independent firmware builds, common-source
reception, and known-signal spectrum verification. Only after these pass, expand to full parameter
sweeps, reciprocal tests, sampling performance and Flipper transport.

- [x] Connect S3 directly to the PC; identify module, USB interface, flash, PSRAM and antenna.
      Done 2026-12-25 on `COM9` (CH343 UART bridge): ESP32-S3 QFN56 rev v0.2, 16 MB flash,
      8 MB PSRAM, dual-core 240 MHz, MAC `<redacted-mac>`. Native USB Serial/JTAG not attached.
- [x] Complete the S3 standalone ESP-SDR build (offline build PASS: `esp_sdr.bin` 675,056 B,
      SHA-256 `d0b40288…`; see [`build_s3_2026-12-20.md`](../experiments/sdr_integration/build_s3_2026-12-20.md)).
      Flashed and verified on 2026-12-25 over CH343 UART (`COM9`): `S3SDR 6 burst 16380`; see
      [`s3_solo_paired_2026-12-25.md`](../experiments/sdr_integration/s3_solo_paired_2026-12-25.md).
      S2 image and restore images are retained; vendor upstreams were not modified.
- [x] Verify `INFO` / `CAPS` / `LIMITS` on both boards to establish real firmware capability.
      S2 done on 2026-12-24 (`S2SDR 6 burst 12284`); S3 done on 2026-12-25
      (`S3SDR 6 burst 16380`, `TRANSPORT UART 1000000` after `BAUD 1000000`).
- [x] Run the common-source Wi-Fi reception test: fixed channel, distance and orientation, five paired repetitions.
      S2 E05 first pass done 2026-12-24: 5×30 s, channel 6, desk position, RSSI median -46 dBm
      (range -49..-45). Paired concurrent S2/S3 E05 + E07 done 2026-12-25 (CH 6 5×30 s,
      CH 1/11 3×15 s): paired RSSI medians agree within 0–3 dB; see
      [`s3_solo_paired_2026-12-25.md`](../experiments/sdr_integration/s3_solo_paired_2026-12-25.md).
- [ ] Run the common-source SDR spectrum test: confirm the reference Wi-Fi signal is visible on both boards.
      S2 fixed-gain channel-6 occupancy (5 repeats), E12 sweep, E13 rate comparison and E15
      gain sweep measured 2026-12-24 (uncalibrated). S3 CAP16 IQ-burst E11/E14 ran 2026-12-25
      (not like-for-like with S2 `SPEC`); S3 native-USB ring `SPEC` remains pending.
- [x] Establish unified data recording and automatic analysis; generate the first S2/S3 comparison figure.
      Schema, analyzer, comparator and dependency-free SVG figure generators are implemented and
      unit-tested; see [`reports/README.md`](../experiments/sdr_integration/reports/README.md):
      9 standalone S2 figures under
      [`reports/s2_first_round_2026-12-24/`](../experiments/sdr_integration/reports/s2_first_round_2026-12-24/)
      and 4 paired S2/S3 figures + 22-manifest summary under
      [`reports/paired_s2_s3_2026-12-25/`](../experiments/sdr_integration/reports/paired_s2_s3_2026-12-25/).
- [ ] Verify S3–Flipper communication: safe wiring and supply first, then repeat the independent tests.

Existing capability query commands (implemented in `tools/espsdr_probe.py`):

```bash
python tools/espsdr_probe.py --port COMX info
python tools/espsdr_probe.py --port COMX caps
python tools/espsdr_probe.py --port COMX limits
```

Replace `COMX` with the actual port. These require the board to enumerate correctly.

## 6. Research route

```text
Independent RF Benchmark      current task: S2/S3 physical capability
Independent Firmware Benchmark  Wi-Fi / SDR functional baselines
Flipper System Benchmark        transport and system performance
Unified Radio OS                single S3 firmware
Regression Benchmark            quantify integration cost
Autonomous Radio Agent          optimal information gathering under resource constraints
```

## 7. Current status and blockers (updated 2026-12-25)

- Remote roadmap is synced to a single `master` branch.
- **S2 baseline measured (2026-12-24):** COM11 native USB, standalone ESP-SDR `S2SDR 6 burst 12284`.
  E16/E17 capture timing and max snapshot, E18 snapshot coverage (0.736% at 16 MS/s, 0.152% at
  80 MS/s), E19 FFT rate (~460–474 frames/s, zero drops), E21 10 s stability (0 drops), E11
  five-repeat fixed-gain channel-6 occupancy, E12 frequency sweep, E13 sample-rate comparison
  and E15 manual gain sweep were recorded in
  [`s2_esp_sdr_baseline_2026-12-24.md`](../experiments/sdr_integration/s2_esp_sdr_baseline_2026-12-24.md).
  Uncalibrated, no S3, no Flipper path, no flash write.
- **S2 E05 done (2026-12-24):** with user flashing approval, `rf_benchmark` S2 was flashed
  (hash verified), 5×30 s common-source RSSI at channel 6 was recorded (median -46 dBm,
  range -49..-45; frame counts 3,209–27,077), and ESP-SDR was restored from verified build
  artifacts and confirmed (`S2SDR 6 burst 12284`). Full flash backup was not obtained;
  the restored image is the vendor rebuild `d402bb…`, not the pre-flash `a10c479f…` build.
  Details: [`s2_e05_2026-12-24.md`](../experiments/sdr_integration/s2_e05_2026-12-24.md).
- R0 offline evidence exists: NoModem image sizes and fixed-memory headroom
  (`experiments/sdr_integration/r0_s3_memory_baseline_2026-12-20.md`) and the Arduino/IDF
  common-SDK decision (`experiments/sdr_integration/r0_common_sdk_feasibility_2026-12-20.md`).
- The S3 board attached on 2026-12-20 failed native USB enumeration (`VID_0000:PID_0003`,
  configuration descriptor failure). On 2026-12-25 S3 was reachable via its CH343 UART
  bridge (`COM9`, `1A86:55D3`), which resolved E01–E04/E16/E17 and paired E05/E07;
  native USB Serial/JTAG (needed for S3 ring SPEC) is still not attached.
- S3 standalone ESP-SDR build support was added via `tools/build_espsdr_s3.ps1`; the offline
  build passed and is recorded in
  [`build_s3_2026-12-20.md`](../experiments/sdr_integration/build_s3_2026-12-20.md).
  No flashing was performed.
- Shared passive Wi-Fi benchmark firmware (`firmware/esp32_firmware/rf_benchmark/`) compiles for
  both S2 and S3 with Arduino core 2.0.11; hashes and sizes are in
  [`build_rf_benchmark_2026-12-20.md`](../experiments/sdr_integration/build_rf_benchmark_2026-12-20.md).
  Host runner, manifest schema, analyzer and comparator are implemented and unit-tested; the
  offline `--simulate` path was validated end-to-end and is clearly marked simulated.
- **S2 E14 done (2026-12-24):** read-only on the restored ESP-SDR S2 image (COM10, fixed manual
  gain 40, 80 MS/s, 256 bins, 5×2 s at 2437/2400/2472 MHz, 15 captures, 0 drops). Relative
  stopband noise floor 16.56 codes at channel 6 vs ~11.0–11.2 at the quiet band edges; SNR
  contrast 30.96 vs 17.29 / 21.89 codes (uncalibrated relative FFT codes, not dB SNR). Details:
  [`s2_e14_2026-12-24.md`](../experiments/sdr_integration/s2_e14_2026-12-24.md).
- **First-round S2 figures generated (2026-12-24):** 9 dependency-free SVG figures + JSON
  sidecars covering Fig. 2 (E05 RSSI), Fig. 4a/4b (E11/E12), Fig. 5/5b/5c (E15/E14), Fig. 6
  (E18), Fig. 7a/7b (E19/E13) under
  [`reports/s2_first_round_2026-12-24/`](../experiments/sdr_integration/reports/s2_first_round_2026-12-24/),
  reproducible via `analysis/make_s2_first_round_report.py`.
- **S3 solo + paired S2/S3 done (2026-12-25):** both boards attached simultaneously
  (S2 `COM10` native USB CDC 2 Mbaud, S3 `COM9` CH343 UART bridge). S3 brought up from
  R0 `lte_sockets` to standalone ESP-SDR (`S3SDR 6 burst 16380`, 675,056 B, `d0b40288…`),
  backed up `0x0..0x100000` (`ab5b1e5b…`), built a UART0-console `rf_benchmark` S3 variant
  (`d52349f4…`), measured paired E16/E17 (S3 16,380 samples / 1030 µs vs S2 12,284 /
  780 µs), paired CAP16 IQ-burst E11/E14, and concurrent paired E05/E07 (CH 6 5×30 s,
  CH 1/11 3×15 s; RSSI medians within 0–3 dB). Both boards restored to standalone ESP-SDR.
  Details: [`s3_solo_paired_2026-12-25.md`](../experiments/sdr_integration/s3_solo_paired_2026-12-25.md);
  paired S2/S3 figures and 22-manifest summary in
  [`reports/paired_s2_s3_2026-12-25/`](../experiments/sdr_integration/reports/paired_s2_s3_2026-12-25/).
  Limitation: S3 native USB Serial/JTAG not attached, so S3 ring-capture `SPEC` (USB-only)
  and continuous IQ streaming remain untested; S3 CAP16 IQ spectra are not like-for-like
  with S2 SPEC spectra.
- No calibrated RF measurement exists yet (E25). S3 native-USB ring SPEC and the full
  90-run distance/channel matrix remain open.
