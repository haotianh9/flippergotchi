# Cellular Decoder Stress Hardening Benchmark: Blind Phase, Multipath, Multi-Antenna PBCH, DC/Spur Rejection & Negative Controls (2026-12-29)

**Offline synthetic benchmark — NOT live RF measurements.** Across **`900` independent `16,380`-sample (`1.024 ms`) `16 MS/s` IQ8 negative-control bursts** (`300` AWGN, `300` CW/harmonic spur, `300` DC+spur), the stress-hardened LTE and 5G NR host decoders recorded **`0/900`** LTE PSS false alarms (one-sided 95% Clopper-Pearson upper bound **`0.3323%`** pooled; **`0.9936% < 1.0%`** per class at `N=300`), **`0/900`** 5G NR PSS false alarms, and **`0/900` LTE / `0/900` NR** false MIB CRC decodes. Under uniformly random capture phase across full `10 ms` LTE and `20 ms` NR frames, conditional in-window decode rates reach **`100.00%`** LTE PCI / **`100.00%`** LTE MIB and **`100.00%`** NR PCI / **`100.00%`** NR MIB, whereas single-burst unconditional blind-phase hit rates are **`22.00%`** LTE PCI, **`7.60%`** LTE MIB, **`4.40%`** NR PCI, and **`4.00%`** NR MIB (matching analytical finite-window geometry and multi-burst detection curves `1 - (1 - p_blind)^K`). 
Adding 3GPP TS 36.211 CRS-based MRC/SFBC multi-port equalization lifts `10 dB` EVA multipath LTE MIB recovery from `66.7%` to **`100.0%`** on 2-TX SFBC Alamouti (`0xFFFF`) and from `40.0%` to **`100.0%`** on 4-TX SFBC-FSTD (`0x5555`) with zero port-mask misclassifications. 
Under combined EVA multipath + `20–55` LSB static DC offset + `+20 dB` in-band/out-of-band clock-harmonic spurs (`10 dB` SNR), pre-decimation DC removal and FFT spur notching raise LTE MIB decode from `0.0%` to **`95.0%`** and 5G NR MIB decode from `0.0%` to **`100.0%`**.

---

## 1. Scope, Modules, and Reproduction Commands

All code in this benchmark is original `LicenseRef-MITNC-1.0` Python extending the existing Stage 3/4 host analyzers without modifying firmware or existing vector modules:

- [`analysis/cellular_decoder_stress.py`](../../analysis/cellular_decoder_stress.py): full-frame `10 ms` LTE and `20 ms` NR synthesizers, random-phase `16,380`-sample window slicers, 3GPP TS 36.211 2-TX SFBC Alamouti and 4-TX SFBC-FSTD PBCH synthesis and blind MRC/SFBC decoders, 3GPP TS 36.101 EPA/EVA tapped-delay-line channels, static DC and narrowband harmonic spur injectors, FFT-domain narrowband spur detection and coherent+bin notching, discontinuous multi-burst combiner, and exact stdlib Clopper-Pearson upper confidence bounds.
- [`tools/run_cellular_stress_suite.py`](../../tools/run_cellular_stress_suite.py): deterministic CLI benchmark runner and Markdown report generator.
- [`tests/test_cellular_decoder_stress.py`](../../tests/test_cellular_decoder_stress.py): unit tests covering random-phase geometry, 1/2/4-port SFBC encode/decode, EPA/EVA + DC + spur notching, multi-burst ppm consensus, Clopper-Pearson math, and CLI smoke execution.

Related baseline reports: [Stage 3/4 Clean-Room Benchmark](space_observatory_cleanroom_benchmark_2026-12-28.md) and [`develop` Alpha.2 Live Hardware Qualification](develop_alpha2_walk_iq_qual_2026-12-28.md) (which measured `40.1–54.6` LSB Band 1 and `20.6–23.1` LSB Band 7 static DC offsets and `40 MHz` XTAL harmonics on live indoor S3 captures).

```powershell
# Module self-test and unit tests
python -B analysis/cellular_decoder_stress.py --selftest
python -B -m unittest tests/test_cellular_decoder_stress.py -v

# Full deterministic stress benchmark (N=300 independent bursts per negative-control class)
python -B tools/run_cellular_stress_suite.py --seed 20261229 --neg-trials 300 --blind-trials 250 --multipath-trials 20 --multiport-trials 15 --multiburst-sessions 10 --workers 6 --md-out experiments/sdr_integration/cellular_blind_phase_multipath_benchmark_2026-12-29.md
```

Run environment: Python `3.13.3`, NumPy `2.5.2`, seed `20261229`, total wall time `687.11 s`.

---

## 2. Random Sampling Phase & Blind Capture-Window Modeling (`16,380` Samples = `1.024 ms`)

Each trial slices a `16,380`-sample (`1.02375 ms`) window at a uniformly random start index across a full circular `10 ms` LTE frame (`160,000` samples @ `16 MS/s`, subframe 0 SSS+PSS+PBCH and subframe 5 SSS+PSS, continuous background OFDM) or a full `20 ms` 5G NR frame (`320,000` samples @ `16 MS/s`, 1 SSB/20 ms with PBCH DMRS, continuous background OFDM), with random CFO (`±45 kHz` LTE, `±40 kHz` NR), `10 dB` in-band SNR, `20–55` LSB static DC offset, and signed int8 `(I, -Q)` quantization.

### 2.1 Conditional In-Window Decode Rate vs Unconditional Blind-Phase Hit Rate

| RAT / Target | Period | Required Useful Span + FIR Guard | Analytical `p_geom` | Empirical Contained | Conditional Decode Rate (`decoded / contained`) | Unconditional `p_blind` (`decoded / total`) | Partial/Out-of-Window False Decodes | Median CFO Err |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| LTE PCI (SSS+PSS, sf0/sf5) | `5.0 ms` | `265 + 20` @ `1.92 MS/s` (`148.4 us`) | `17.51%` | `54/250` (`21.60%`) | **`100.00%`** | **`22.00%`** (`55/250`) | `0` wrong (`1` edge) | `41.67 Hz` |
| LTE MIB (SSS+PSS+PBCH, sf0) | `10.0 ms` | `814 + 20` @ `1.92 MS/s` (`434.4 us`) | `5.90%` | `19/250` (`7.60%`) | **`100.00%`** | **`7.60%`** (`19/250`) | `0` wrong (`0` edge) | — |
| 5G NR PCI (PSS+SSS, 1 SSB) | `20.0 ms` | `804 + 40` @ `3.84 MS/s` (`219.8 us`) | `4.02%` | `11/250` (`4.40%`) | **`100.00%`** | **`4.40%`** (`11/250`) | `0` wrong (`0` edge) | `100.55 Hz` |
| 5G NR MIB (full 4-sym SSB) | `20.0 ms` | `1,078 + 40` @ `3.84 MS/s` (`291.1 us`) | `3.66%` | `10/250` (`4.00%`) | **`100.00%`** | **`4.00%`** (`10/250`) | `0` wrong (`0` edge) | — |

Finite symbol span matters: a naive point-event ratio `1.024 ms / 10 ms = 10.24%` overstates single-burst LTE MIB hit probability, because SSS+PSS+PBCH spans `424 us` (`814` samples at `1.92 MS/s`), leaving `5.90%` (`1,132 / 19,200`) of start phases with full in-window containment. This directly explains why single-burst `1.024 ms` indoor captures rarely hit an LTE or NR MIB on the first shot.

### 2.2 Multi-Burst Detection Curve `P_det(K) = 1 - (1 - p_blind)^K`

Values list **Analytical Geometric / Analytical from Measured `p_blind` / Empirical Resampled** (`2,000` independent `K`-burst draws):

| Independent Bursts `K` | LTE PCI (`10 ms` frame) | LTE MIB (`10 ms` frame) | 5G NR PCI (`1 SSB / 20 ms`) | 5G NR MIB (`1 SSB / 20 ms`) |
| ---: | --- | --- | --- | --- |
| `1` | `17.5%` / `22.0%` / `21.6%` | `5.9%` / `7.6%` / `8.0%` | `4.0%` / `4.4%` / `4.3%` | `3.7%` / `4.0%` / `3.8%` |
| `5` | `61.8%` / `71.1%` / `70.8%` | `26.2%` / `32.6%` / `31.6%` | `18.6%` / `20.1%` / `20.8%` | `17.0%` / `18.5%` / `18.6%` |
| `10` | `85.4%` / `91.7%` / `90.3%` | `45.5%` / `54.6%` / `54.1%` | `33.7%` / `36.2%` / `37.0%` | `31.2%` / `33.5%` / `34.8%` |
| `20` | `97.9%` / `99.3%` / `99.1%` | `70.3%` / `79.4%` / `79.8%` | `56.0%` / `59.3%` / `61.1%` | `52.6%` / `55.8%` / `54.1%` |
| `50` | `100.0%` / `100.0%` / `100.0%` | `95.2%` / `98.1%` / `98.0%` | `87.2%` / `89.5%` / `90.0%` | `84.5%` / `87.0%` / `86.6%` |

Operational sizing: under unsynchronized `16,380`-sample captures, **`K >= 20` bursts** achieve `>97%` analytical LTE PCI probability, and **`K >= 50` bursts** achieve `~95%` LTE MIB probability (`~84%` for single-beam `1 SSB / 20 ms` NR MIB; multi-beam NR cells transmitting `4` SSBs per `20 ms` scale single-burst hit rate upward accordingly).

---

## 3. Multi-Antenna LTE PBCH: 1-Port, 2-Port SFBC Alamouti & 4-Port SFBC-FSTD

Each cell evaluates `15` independent `16,380`-sample `16 MS/s` IQ8 bursts with per-port independent Rayleigh multipath fading channels (`AWGN`, `EPA`, `EVA`), randomized CFO (`-42` to `+46 kHz`), and blind CRC-16 antenna-port mask detection (`0x0000` for 1-TX, `0xFFFF` for 2-TX, `0x5555` for 4-TX).

| TX Ports (CRC Mask) | Channel | In-Band SNR | Legacy 1-TX PCI / MIB | Hardened CRS+SFBC PCI / MIB | Exact Port ID | Port Confusions |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `1-TX` (`0x0000`) | `AWGN` | `+3 dB` | `100.0%` / `100.0%` | **`100.0%` / `100.0%`** | **`100.0%`** | `0` |
| `1-TX` (`0x0000`) | `AWGN` | `+10 dB` | `100.0%` / `100.0%` | **`100.0%` / `100.0%`** | **`100.0%`** | `0` |
| `1-TX` (`0x0000`) | `EPA` | `+3 dB` | `86.7%` / `66.7%` | **`86.7%` / `86.7%`** | **`86.7%`** | `0` |
| `1-TX` (`0x0000`) | `EPA` | `+10 dB` | `93.3%` / `93.3%` | **`93.3%` / `93.3%`** | **`93.3%`** | `0` |
| `1-TX` (`0x0000`) | `EVA` | `+3 dB` | `86.7%` / `66.7%` | **`86.7%` / `86.7%`** | **`86.7%`** | `0` |
| `1-TX` (`0x0000`) | `EVA` | `+10 dB` | `100.0%` / `100.0%` | **`100.0%` / `100.0%`** | **`100.0%`** | `0` |
| `2-TX` (`0xFFFF`) | `AWGN` | `+3 dB` | `100.0%` / `100.0%` | **`100.0%` / `100.0%`** | **`100.0%`** | `0` |
| `2-TX` (`0xFFFF`) | `AWGN` | `+10 dB` | `100.0%` / `100.0%` | **`100.0%` / `100.0%`** | **`100.0%`** | `0` |
| `2-TX` (`0xFFFF`) | `EPA` | `+3 dB` | `80.0%` / `26.7%` | **`80.0%` / `80.0%`** | **`80.0%`** | `0` |
| `2-TX` (`0xFFFF`) | `EPA` | `+10 dB` | `93.3%` / `73.3%` | **`93.3%` / `93.3%`** | **`93.3%`** | `0` |
| `2-TX` (`0xFFFF`) | `EVA` | `+3 dB` | `93.3%` / `53.3%` | **`93.3%` / `93.3%`** | **`93.3%`** | `0` |
| `2-TX` (`0xFFFF`) | `EVA` | `+10 dB` | `100.0%` / `66.7%` | **`100.0%` / `100.0%`** | **`100.0%`** | `0` |
| `4-TX` (`0x5555`) | `AWGN` | `+3 dB` | `100.0%` / `13.3%` | **`100.0%` / `100.0%`** | **`100.0%`** | `0` |
| `4-TX` (`0x5555`) | `AWGN` | `+10 dB` | `100.0%` / `40.0%` | **`100.0%` / `100.0%`** | **`100.0%`** | `0` |
| `4-TX` (`0x5555`) | `EPA` | `+3 dB` | `86.7%` / `26.7%` | **`86.7%` / `86.7%`** | **`86.7%`** | `0` |
| `4-TX` (`0x5555`) | `EPA` | `+10 dB` | `100.0%` / `53.3%` | **`100.0%` / `100.0%`** | **`100.0%`** | `0` |
| `4-TX` (`0x5555`) | `EVA` | `+3 dB` | `93.3%` / `26.7%` | **`93.3%` / `93.3%`** | **`93.3%`** | `0` |
| `4-TX` (`0x5555`) | `EVA` | `+10 dB` | `100.0%` / `40.0%` | **`100.0%` / `100.0%`** | **`100.0%`** | `0` |

The legacy Stage 4 PBCH equalizer assumes 1-TX port and applies PSS zero-forcing, so 2-TX SFBC Alamouti cells decode only on draws where Port 0 happens to dominate Port 1 (`|H_0| > |H_1|`) and 4-TX SFBC-FSTD cells collapse because Port 0 is silent on half of all PBCH REs. CRS-interpolated MRC/SFBC equalization recovers 1-, 2-, and 4-TX cells blindly with exact CRC-16 port-mask identification and zero port-mask confusions across all cells.

---

## 4. Realistic RF Impairments: EPA/EVA Multipath, `20–55` LSB DC Offset & Spur Notching

Channel models follow 3GPP TS 36.101 Annex B.2.1 tapped delay lines: **EPA** (`tau_rms = 43.1 ns`) and **EVA** (`tau_rms = 356.6 ns`, creating deep frequency-selective fades across the `1.08–3.6 MHz` sync/PBCH passband). Static DC offsets are drawn uniformly in `20–55` LSB with random phase; spur trials inject both a `+20 dB` in-band narrowband spur and a `+22 dB` out-of-band `40 MHz`-harmonic-like spur prior to IQ8 quantization.

### 4.1 LTE Paired A/B Ablation (`1-TX` Isolated Mitigation Comparison)

| Scenario | Channel | SNR | Unmitigated PCI / MIB | Hardened PCI / MIB | Mean Notches | Median Spur Suppression |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `clean_awgn_10db` | `AWGN` | `+10 dB` | `100.0%` / `100.0%` | **`100.0%` / `100.0%`** | `0.00` | — |
| `epa_multipath_10db` | `EPA` | `+10 dB` | `100.0%` / `95.0%` | **`100.0%` / `100.0%`** | `0.00` | — |
| `eva_multipath_10db` | `EVA` | `+10 dB` | `100.0%` / `95.0%` | **`100.0%` / `100.0%`** | `0.00` | — |
| `eva_multipath_3db` | `EVA` | `+3 dB` | `90.0%` / `75.0%` | **`90.0%` / `90.0%`** | `0.00` | — |
| `dc_20_55lsb_10db` | `AWGN` | `+10 dB` | `15.0%` / `15.0%` | **`100.0%` / `100.0%`** | `0.00` | — |
| `inband_spur_20db_10db` | `AWGN` | `+10 dB` | `0.0%` / `0.0%` | **`100.0%` / `100.0%`** | `2.00` | `63.6 dB` |
| `combined_eva_dc_spur_10db` | `EVA` | `+10 dB` | `0.0%` / `0.0%` | **`95.0%` / `95.0%`** | `2.00` | `63.5 dB` |

### 4.2 5G NR Paired A/B Ablation (3GPP DMRS SSB)

| Scenario | Channel | SNR | Unmitigated PCI / MIB | Hardened PCI / MIB | Mean Notches | Median Spur Suppression |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `clean_awgn_10db` | `AWGN` | `+10 dB` | `100.0%` / `100.0%` | **`100.0%` / `100.0%`** | `0.00` | — |
| `epa_multipath_10db` | `EPA` | `+10 dB` | `100.0%` / `100.0%` | **`100.0%` / `100.0%`** | `0.00` | — |
| `eva_multipath_10db` | `EVA` | `+10 dB` | `100.0%` / `100.0%` | **`100.0%` / `100.0%`** | `0.00` | — |
| `eva_multipath_3db` | `EVA` | `+3 dB` | `100.0%` / `90.0%` | **`100.0%` / `100.0%`** | `0.00` | — |
| `dc_20_55lsb_10db` | `AWGN` | `+10 dB` | `0.0%` / `0.0%` | **`100.0%` / `100.0%`** | `0.00` | — |
| `inband_spur_20db_10db` | `AWGN` | `+10 dB` | `0.0%` / `0.0%` | **`100.0%` / `100.0%`** | `2.00` | `73.3 dB` |
| `combined_eva_dc_spur_10db` | `EVA` | `+10 dB` | `0.0%` / `0.0%` | **`100.0%` / `100.0%`** | `2.00` | `71.9 dB` |

**Clean-signal notch safety:** On `clean_awgn_10db` bursts with no injected spurs, the narrowband width-guarded FFT detector triggered **`0`** false notches on LTE and **`0`** false notches on 5G NR, leaving wideband OFDM spectra untouched when spurs are absent.

---

## 5. Multi-Burst Cross-Observation Combining (Discontinuous Bursts & XTAL ppm)

Each session captures `K` independent discontinuous `16,380`-sample random-phase bursts under multipath fading (`EPA`/`EVA`), `20–50` LSB DC offset, periodic `+18 dB` in-band spurs, `8 dB` in-band SNR, and `±35 Hz` per-burst drift. Every burst is decoded strictly within its own boundaries; cross-burst aggregation uses PCI majority vote, `15%`-trimmed-median CFO / XTAL `ppm = cfo_hz / f_c_mhz`, and static-field MIB consensus.

| Session Case | `f_c` (MHz) | True XTAL ppm (`CFO`) | Bursts `K` | Mean Det / MIB | Session PCI Lock | MIB Consensus | Single-Burst Median CFO Err | Combined Median CFO Err | Combined Median ppm Err |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `lte_b1_2tx_epa_18p5ppm` | `2140.00` | `+18.5 ppm` (`+39590 Hz`) | `20` | `3.3` / `0.8` | **`90.0%`** | **`40.0%`** | `51.47 Hz` | **`35.15 Hz`** | **`0.0164 ppm`** |
| `lte_b7_1tx_eva_m20p5ppm` | `2655.00` | `-20.5 ppm` (`-54428 Hz`) | `20` | `3.1` / `1.2` | **`90.0%`** | **`60.0%`** | `44.81 Hz` | **`36.86 Hz`** | **`0.0139 ppm`** |
| `nr_b1_epa_14p2ppm` | `2141.05` | `+14.2 ppm` (`+30403 Hz`) | `30` | `1.2` / `1.1` | **`60.0%`** | **`60.0%`** | `44.34 Hz` | **`52.86 Hz`** | **`0.0247 ppm`** |

---

## 6. Statistically Valid Negative Controls (`N = 300` per Class, `900` Total)

To bound false-alarm probability strictly below `1.0%` at `95%` confidence requires at least `N >= 299` independent negative-control bursts at `k = 0` false positives (`p_upper,95 = 1 - 0.05^(1/N)`, yielding `0.9936%` at `N = 300` and `0.3323%` pooled at `N = 900`). Every burst passes through full pre-decimation DC removal, FFT spur notching, Kaiser FIR decimation, `±60 kHz` CFO search, SSS, and blind multi-port/Polar PBCH decoding.

| Negative Control Class | Bursts `N` | Mean Notches | LTE PSS FA (`95% CI Upper`) | LTE PCI FA (`95% CI Upper`) | LTE MIB FP (`95% CI Upper`) | NR PSS FA (`95% CI Upper`) | NR PCI FA (`95% CI Upper`) | NR MIB FP (`95% CI Upper`) | Gate (`<1%` CI95) |
| --- | ---: | ---: | --- | --- | --- | --- | --- | --- | :---: |
| Pure wideband AWGN | `300` | `0.00` | `0` (`0.9936%`) | `0` (`0.9936%`) | `0` (`0.9936%`) | `0` (`0.9936%`) | `0` (`0.9936%`) | `0` (`0.9936%`) | **PASS** |
| CW / harmonic spurs + AWGN | `300` | `1.33` | `0` (`0.9936%`) | `0` (`0.9936%`) | `0` (`0.9936%`) | `0` (`0.9936%`) | `0` (`0.9936%`) | `0` (`0.9936%`) | **PASS** |
| Static DC (`20–55` LSB) + spurs + AWGN | `300` | `1.33` | `0` (`0.9936%`) | `0` (`0.9936%`) | `0` (`0.9936%`) | `0` (`0.9936%`) | `0` (`0.9936%`) | `0` (`0.9936%`) | **PASS** |
| **Pooled total (all 3 classes)** | **`900`** | — | **`0` (`0.3323%`)** | **`0` (`0.3323%`)** | **`0` (`0.3323%`)** | **`0` (`0.3323%`)** | **`0` (`0.3323%`)** | **`0` (`0.3323%`)** | **PASS** |

---

## 7. Honest Limits & Remaining Field Work

- **Synthetic offline evidence only:** All measurements above come from deterministic synthetic baseband models (`16 MS/s` IQ8). Live outdoor EU Band 1 / Band 7 captures with an external band-matched antenna remain necessary to measure actual over-the-air sensitivity, adjacent-channel blocking, and physical ESP32-S3 crystal offset.
- **Low-SNR EVA multipath ceiling:** Under `3 dB` in-band SNR with deep Rayleigh EVA fades (`tau_rms = 357 ns`), single-burst `1-TX` LTE and `1-SSB` NR MIB decode degrades sharply whenever deep notches strike the PSS/SSS/PBCH band simultaneously; 2-TX SFBC diversity and multi-burst repetition mitigate single-burst fade loss, while cross-frame coherent LLR chase-combining across 40 ms PBCH TTIs remains future work.
- **Narrowband spur model scope:** The FFT notcher targets stationary CW and clock-harmonic tones (`<= 4` Welch bins = `<= 62.5 kHz` wide at `16 MS/s`). Wideband swept interference or severe ADC hard-clipping intermodulation still requires RF front-end filtering and AGC backoff.
- **Single-beam NR periodicity assumption:** The `20 ms` NR blind-phase curve models `1 SSB / 20 ms` (`3.66%` geometric MIB hit rate per `1.024 ms` burst). Commercial FR1 cells transmitting `4` or `8` SSB beams within a `5 ms` half-frame increase blind hit probability, whereas discontinuous `1.024 ms` single bursts still require `K >= 30–50` captures for high-confidence MIB lock.
