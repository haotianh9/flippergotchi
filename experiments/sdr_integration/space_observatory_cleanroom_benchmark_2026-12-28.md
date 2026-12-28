# Stage 3/4 SDR Signal Analysis & Clean-Room Space Observatory Benchmark (2026-12-28)

**Offline synthetic benchmark (`B1–B4`) — NOT live RF measurements.** Upgrading FlipperGotchi's host LTE/5G NR receiver from legacy boxcar decimation (`25/3`, `25/6`) with `0 Hz` CFO search to Kaiser-windowed polyphase FIR decimation with `±60 kHz` CFO search raises `16,380`-sample `16 MS/s` IQ8 LTE PCI recovery from **`22.94%` to `88.31%`** (`100.0%` at `SNR >= -3 dB`), LTE MIB decode from **`6.06%` to `75.32%`** (`100.0%` at `SNR >= +3 dB`), 5G NR PCI recovery from **`30.16%` to `93.65%`**, and 5G NR MIB decode from **`8.73%` to `83.33%`** (`100.0%` at `SNR >= 0 dB`) with **`0/200` (`0.00%`)** false PSS triggers and **`0/200` (`0.00%`)** false MIB CRCs on AWGN and CW-spur negative controls. Cross-format black-box testing (`B4`) against an isolated read-only checkout of `Keven-Crick/esp32-space-observatory` at commit `98ee134872ca3ba3571f590fac893993c30dae36` decodes exact PCIs, bandwidths, SFNs, and CFOs in both directions.

---

## 1. Clean-Room Boundary & Implemented Artifacts

- **Strict clean-room isolation:** `Keven-Crick/esp32-space-observatory` (GPL-3.0-or-later) was cloned solely into external gitignored `C:\fg\space-observatory` at pinned SHA `98ee134872ca3ba3571f590fac893993c30dae36` (`vendor/` and `LICENSE` untouched). Zero GPLv3 source code was copied or imported into this repository. Upstream decoders were built and executed exclusively as black-box subprocesses on sample files, exchanging raw IQ recordings through the binary container format documented in `C:\fg\space-observatory\samples\README.md`.
- **Original `LicenseRef-MITNC-1.0` host modules:**
  - [`analysis/sdr_signal_analysis.py`](../../analysis/sdr_signal_analysis.py): Stage 3 host DSP primitives (Spectrum, Waterfall, Panorama, IQ Explorer, 1D CA-CFAR Signal Detection, Coarse+Fine Frequency Correction, Noise/Spur/Clipping Analysis, and `.iq8` + JSON Capture Replay) plus Stage 4 Kaiser polyphase FIR rational decimators (`16 -> 1.92 MS/s`, `16 -> 3.84 MS/s`) and `±60 kHz` wide-CFO LTE/NR decoders wrapping [`analysis/esp_sdr_iq.py`](../../analysis/esp_sdr_iq.py) and [`analysis/{lte_pss,cell_nr,lte_mib,nr_mib}_vectors.py`](../../analysis/README.md). Runs in stdlib-only Python and accelerates inner kernels with NumPy when installed.
  - [`tools/run_space_obs_benchmark.py`](../../tools/run_space_obs_benchmark.py): Reproducible `B1–B4` clean-room benchmark harness. Skips upstream comparison stages cleanly (`"status": "skipped_upstream_absent"`) when `C:\fg\space-observatory` is absent.
  - [`tests/test_sdr_signal_analysis.py`](../../tests/test_sdr_signal_analysis.py): 15 unit tests verifying Stage 3 primitives, Stage 4 FIR/CFO accuracy, stdlib vs NumPy parity, negative controls, existing vector selftests, and graceful missing-checkout handling.

### Reproduction Commands

```powershell
# Stage 3/4 host suite self-test and unit tests
python -B analysis/sdr_signal_analysis.py --selftest
python -B -m unittest tests/test_sdr_signal_analysis.py -v

# Existing clean-room vector self-tests (unchanged)
python -B analysis/lte_pss_vectors.py --selftest
python -B analysis/cell_nr_vectors.py --selftest
python -B analysis/lte_mib_vectors.py --selftest
python -B analysis/nr_mib_vectors.py --selftest

# Full B1-B4 clean-room benchmark (skips upstream B1/B4 cleanly if C:\fg\space-observatory is absent)
python -B tools/run_space_obs_benchmark.py --trials 3 --nr-trials 2 --neg-trials 100
```

Run metadata for the results below: Python `3.13.3` with NumPy `2.5.2` (total wall time `283.1 s`; stdlib-only parity verified separately across all 15 unit tests in `46.89 s`).

---

## 2. `B1` — Baseline Parity

### 2.1 FlipperGotchi Offline Vector Self-Tests (`5/5` Suites, `38/38` Cases PASS)

| Suite | Schema | Cases Passed | Result |
| --- | --- | ---: | :---: |
| [`analysis/lte_pss_vectors.py`](../../analysis/lte_pss_vectors.py) | `fg-lte-pss-selftest-v1` | `6 / 6` | PASS |
| [`analysis/cell_nr_vectors.py`](../../analysis/cell_nr_vectors.py) | `fg-cell-nr-vectors-selftest-v1` | `10 / 10` | PASS |
| [`analysis/lte_mib_vectors.py`](../../analysis/lte_mib_vectors.py) | `fg-lte-mib-vectors-selftest-v1` | `10 / 10` | PASS |
| [`analysis/nr_mib_vectors.py`](../../analysis/nr_mib_vectors.py) | `fg-nr-mib-vectors-selftest-v1` | `7 / 7` | PASS |
| [`analysis/sdr_signal_analysis.py`](../../analysis/sdr_signal_analysis.py) | `fg-sdr-signal-analysis-selftest-v1` | `5 / 5` | PASS |

### 2.2 Upstream Space Observatory Sample Fixtures (`6/6` Black-Box CLI Runs PASS)

Executed unmodified inside `C:\fg\space-observatory\decoders` (pinned commit `98ee134872ca3ba3571f590fac893993c30dae36`):

| Fixture & Command | Snapshots | Decoded Identity | BW / SCS / Ports | CFO / Doppler / Clock | SNR / Sigma |
| --- | ---: | --- | --- | --- | --- |
| `d2c_1997.bin` (`./c6_live_det ... 2.5`) | 300 | `PCI=87` (`SFN=122`), `PCI=211` (`SFN=126`), `PCI=340` (`SFN=158`) | `5.0 MHz` (`25 RB`), `1` port | `2.5 ppm`; Doppler `-820 / +640 / +1210 Hz` (drift `+5 / -10 / +15 Hz/s`) | `pss_sigma 93.0 / 115.7 / 72.5`; `mib_sigma 87.0 / 98.6 / 80.4` |
| `lte_2140.bin` (`./c6_band_det lte ... 2140 2.5`) | 110 | `PCI=150`, `SFN=531`, `fc=2142.0 MHz` (`6` looks) | `10 MHz` (`50 RB`), `1` port | `2.5 ppm` (`-5,355 Hz` at `2142 MHz`) | `SNR=8.2 dB`, `pss_sigma=311.9`, `mib_sigma=50.7` |
| `lte_2140.bin` (`./tower_sib1 ... 2140 2.5`) | 110 | `PCI=150`, PLMN `001-01`, `TAC=1`, `eNB=4242` | `10 MHz`, `1` port | `2.5 ppm` | `mib_sigma=50.7` |
| `nr_2140.bin` (`./nr_sync ... 2140 2.5 15`) | 40 | `PCI=123`, `fc=2141.05 MHz` (`20` PSS looks) | `15 kHz` SCS | `2.5 ppm` (`-5,353 Hz` at `2141.05 MHz`) | `SNR=12.4 dB`, `sss_sigma=49.1` |
| `nr_2140.bin` (`nr/nr_decode.py ... 2141.05 15 123 --ppm 2.5`) | 40 | `PCI=123`, `SFN=266`, `i_SSB=0`, `mib_hex=200b24` (`20` MIB blocks) | `15 kHz` SCS, `k_ssb=0`, `dmrs_TypeA_Position=3` | `2.5 ppm` | `SNR=9.5 dB` |
| `ble_2404.bin` (`./c6_band_det ble ... 2404 37`) | 24 | Channel `37` (`2402 MHz`), `24/24` sync, `24/24` CRC-24 OK | BLE ADV | — | — |

---

## 3. `B2` — IQ8 `(I, -Q)` Q-Sign Polarity & PSD Parity

Test waveform: complex `+1.0 MHz` tone at `16 MS/s`, `N = 4096` samples, amplitude `100` codes.

| Check | Measured Value | Pass Criterion | Status |
| --- | ---: | --- | :---: |
| `iq8_pack(..., negate_q=True)` vs `espsdr_probe.decode_cap16` exact pair parity | `4096 / 4096` exact | `100%` match | PASS |
| Decoded `iq8_qneg` `(I, -Q)` peak frequency | `+1,000,000.0 Hz` | `+1.0 MHz` | PASS |
| Un-negated `Q` polarity check (negative control) | `-1,000,000.0 Hz` | Mirrored `-1.0 MHz` | PASS |
| `FSB1` 4-bit signed `(I_low, -Q_high)` round-trip peak frequency | `+1,000,000.0 Hz` (`SNR=267.91 dB`) | `+1.0 MHz` | PASS |
| PSD max abs difference: stdlib `compute_raw_fft_psd` vs `esp_sdr_iq.fft_radix2` | `0.0 dB` | `< 1e-10` | PASS |
| PSD max abs difference: stdlib `compute_spectrum(window="rect", normalize="raw_fft_power")` vs `esp_sdr_iq` | `0.0 dB` | `< 1e-10` | PASS |
| PSD max relative linear power difference: NumPy FFT vs `esp_sdr_iq.fft_radix2` | `1.295e-14` (`6.79e-9 dB` on `-90 dB` zero-floor bins) | `< 1e-10` | PASS |
| Upstream `d2c_1997.bin` carrier polarity (`-4.5 MHz` vs `+4.5 MHz` band power) | `+1.979 dB` at `-4.5 MHz` | `> 0 dB` | PASS |

The `6.79e-9 dB` zero-floor delta on NumPy arises solely from `O(N * eps)` iterative twiddle drift (`w *= wlen`) in `esp_sdr_iq.fft_radix2` at `N = 4096` on empty bins (`-90 dB` floor); relative to the tone peak, linear power agrees to `1.295e-14`.

---

## 4. `B3` — Controlled `16,380`-Sample `16 MS/s` IQ8 Sweep & Negative Controls

Every trial generates a `16,380`-sample (`1,023.75 us`) `16 MS/s` IQ8 `(I, -Q)` burst with randomized valid timing offset, randomized phase, and wideband complex AWGN spanning the full `16 MHz` Nyquist bandwidth calibrated to the target **in-band SNR** (`1.92 MHz` for LTE, `3.84 MHz` for 5G NR). Out-of-band noise therefore carries `9.21 dB` (LTE) or `6.20 dB` (NR) extra wideband power, directly exposing boxcar aliasing vs Kaiser polyphase FIR anti-aliasing.

### 4.1 LTE 2×2 Ablation (`7 SNRs × 11 CFOs × 3 trials = 231` Identical Bursts)

| Configuration | Decimator | CFO Search | Overall PSS | Overall PCI | Overall MIB | Median CFO Err | P95 CFO Err |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `legacy_boxcar_0cfo` | Boxcar `25/3` | `0 Hz` | `89.18%` | `22.94%` | `6.06%` | `1,500.0 Hz` | `1,500.0 Hz` |
| `fir_0cfo` | Kaiser FIR `3/25` | `0 Hz` | `88.74%` | `23.81%` | `7.36%` | `1,500.0 Hz` | `1,500.0 Hz` |
| `boxcar_wide_cfo` | Boxcar `25/3` | `±60 kHz` | `90.48%` | `86.58%` | `74.03%` | `71.84 Hz` | `460.56 Hz` |
| **`fir_wide_cfo` (Stage 4)** | **Kaiser FIR `3/25`** | **`±60 kHz`** | **`91.77%`** | **`88.31%`** | **`75.32%`** | **`80.33 Hz`** | **`434.80 Hz`** |

*Note on legacy PSS rate (`89.18%`):* At `|CFO| = 15, 30, 60 kHz` (integer multiples of `15 kHz` SCS), Zadoff-Chu range-Doppler coupling produces shifted correlation peaks at wrong sample lags; `legacy_boxcar_0cfo` therefore triggers PSS but achieves **`0.0%` true PCI and `0.0%` MIB** for every `|CFO| >= 5 kHz`.

**LTE PCI / MIB rate by in-band SNR (`33` bursts per SNR across all `11` CFOs):**

| In-Band SNR (dB) | Legacy PCI | Legacy MIB | Boxcar+Wide PCI | Boxcar+Wide MIB | FIR+Wide PCI | FIR+Wide MIB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `-6` | `3.03%` | `0.00%` | `12.12%` | `0.00%` | **`18.18%`** | **`3.03%`** |
| `-3` | `21.21%` | `0.00%` | `93.94%` | `33.33%` | **`100.00%`** | **`36.36%`** |
| `0` | `27.27%` | `6.06%` | `100.00%` | `84.85%` | **`100.00%`** | **`87.88%`** |
| `+3` | `27.27%` | `9.09%` | `100.00%` | `100.00%` | **`100.00%`** | **`100.00%`** |
| `+6` | `27.27%` | `9.09%` | `100.00%` | `100.00%` | **`100.00%`** | **`100.00%`** |
| `+10` | `27.27%` | `9.09%` | `100.00%` | `100.00%` | **`100.00%`** | **`100.00%`** |
| `+20` | `27.27%` | `9.09%` | `100.00%` | `100.00%` | **`100.00%`** | **`100.00%`** |

**LTE PCI / MIB rate by `|CFO|` (across all `7` SNRs including `-6` and `-3 dB`):**

| `|CFO|` (kHz) | Bursts | Legacy PCI | Legacy MIB | FIR+0-CFO MIB | FIR+Wide PCI | FIR+Wide MIB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `0.0` | 21 | `90.48%` | `66.67%` | `80.95%` | `90.48%` | **`80.95%`** |
| `1.5` | 42 | `80.95%` | `0.00%` | `0.00%` | `85.71%` | **`71.43%`** |
| `5.0` | 42 | `0.00%` | `0.00%` | `0.00%` | `90.48%` | **`78.57%`** |
| `15.0` | 42 | `0.00%` | `0.00%` | `0.00%` | `88.10%` | **`76.19%`** |
| `30.0` | 42 | `0.00%` | `0.00%` | `0.00%` | `88.10%` | **`73.81%`** |
| `60.0` | 42 | `0.00%` | `0.00%` | `0.00%` | `88.10%` | **`73.81%`** |

Two mechanisms explain the gain: (1) at `0 Hz` CFO, Kaiser FIR anti-aliasing lifts MIB decode from `66.67%` to `80.95%` (`+14.3 pp`) and raises `-6 dB` PCI by `1.5×` over boxcar; (2) for `|CFO| >= 1.5 kHz`, legacy MIB collapses immediately to `0.00%` (even at `1.5 kHz`, phase drift over 4 PBCH symbols breaks 1-tap QPSK equalization) and PCI collapses to `0.00%` at `|CFO| >= 5 kHz`, whereas Stage 4 maintains uniform `85.7–90.5%` PCI (`100%` for `SNR >= -3 dB`) and `71.4–81.0%` MIB (`100%` for `SNR >= +3 dB`) across the full `±60 kHz` span.

### 4.2 5G NR SSB Sweep (`7 SNRs × 9 CFOs × 2 trials = 126` Identical Bursts)

| Configuration | Overall PSS | Overall PCI | Overall MIB | `SNR = -3 dB` PCI / MIB | `SNR >= 0 dB` PCI / MIB | `|CFO| = 60 kHz` PCI / MIB | Median CFO Err |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `legacy_boxcar_0cfo` | `30.95%` | `30.16%` | `8.73%` | `33.3% / 5.6%` | `33.3% / 11.1%` | `0.0% / 0.0%` | `5,000.0 Hz` |
| **`fir_wide_cfo` (Stage 4)** | **`100.00%`** | **`93.65%`** | **`83.33%`** | **`100.0% / 72.2%`** | **`100.0% / 100.0%`** | **`89.3% / 78.6%`** | **`33.22 Hz`** |

### 4.3 Negative Controls (`100` AWGN + `100` CW-Spur `16,380`-Sample IQ8 Bursts)

CW-spur controls inject single tones across `{-3.5, -1.2, -0.3, +0.25, +0.8, +2.7} MHz` at `{+6, +15, +25} dB` above in-band AWGN.

| Negative Control (`fir_wide_cfo`, `±60 kHz`) | Bursts | LTE PSS FA | LTE MIB CRC FP | NR PSS FA | NR MIB CRC FP | Gate (`<1%` FA, `0%` MIB) |
| --- | ---: | ---: | ---: | ---: | ---: | :---: |
| Pure wideband AWGN | 100 | `0` (`0.00%`) | `0` (`0.00%`) | `0` (`0.00%`) | `0` (`0.00%`) | PASS |
| CW spur + wideband AWGN | 100 | `0` (`0.00%`) | `0` (`0.00%`) | `0` (`0.00%`) | `0` (`0.00%`) | PASS |

---

## 5. `B4` — Cross-Format Black-Box Interoperability

### 5.1 Upstream Space Observatory Fixtures -> FlipperGotchi Stage 4 Decoder

| Upstream Fixture | Snapshots | Legacy (`boxcar + 0-CFO`) | Upgraded Stage 4 (`FIR + ±60 kHz`) | Comparison vs Upstream Ground Truth |
| --- | ---: | --- | --- | --- |
| `lte_2140.bin` (`+2.0 MHz`, `2.5 ppm`) | 110 | `22` PSS, `0` `PCI=150`, `0` MIB | **`18` `PCI=150`, `6/6` MIBs** (`BW=10.0 MHz`, `1` port, `SFN=[531, 560, 589, 618, 647, 897]`), mean CFO `-5,366.46 Hz` | Exact match to upstream `PCI=150`, `BW=10 MHz`, `1` port, `6` PBCH looks, first `SFN=531`, and `-5,355 Hz` (`2.5 ppm`) clock offset (`11.5 Hz` delta) |
| `nr_2140.bin` (`+1.05 MHz`, `2.5 ppm`) | 40 | `0` PSS, `0` `PCI=123`, `0` MIB | **`20/20` `PCI=123`, `20/20` MIBs** (`SFN=266..342`, `mib_hex=200b24..2a0b24`, `dmrs_type_a_pos=3`), mean CFO `-5,325.67 Hz` | Exact match to upstream `PCI=123`, `20/20` MIB blocks, first `SFN=266`, `mib_hex=200b24`, `dmrs_TypeA_Position=3`, and `-5,353 Hz` (`2.5 ppm`) offset (`27 Hz` delta) |
| `d2c_1997.bin` (`-4.5 MHz`, 3 satellite cells) | 300 | — | **`PCI=87`** (`51` PCI / `12` MIB, `-5,790.8 Hz`), **`PCI=211`** (`52` PCI / `16` MIB, `-4,379.1 Hz`), **`PCI=340`** (`46` PCI / `9` MIB, `-3,719.1 Hz`); all `BW=5.0 MHz`; `0` false PCIs | All 3 satellite PCIs and `5.0 MHz` bandwidths recovered; mean CFOs match `-4,981 Hz + Doppler` (`-5,801 / -4,341 / -3,771 Hz`) within `10–52 Hz` |

*Technical note on `nr_2140.bin`:* Per 3GPP TS 38.211 Table 7.4.3.1-1, NR PSS occupies SSB subcarriers `k = 56..182` (`-64..+62` around SSB center `120`), one subcarrier below `cell_nr_vectors.py`'s symmetric `-63..+63` center. The wide-CFO detector shifts by `-15 kHz` to lock PSS, then PBCH DMRS correlation (`0.9787` normalized score at `i_SSB = 0`, `k_center = 119`) aligns the 240 SSB subcarriers and feeds 3GPP TS 38.212 Table 5.3.1.1-1 (`I_IL = 1`) Polar CA-SCL decoding.

### 5.2 FlipperGotchi Synthetic `16 MS/s` IQ8 Bursts -> Upstream Space Observatory Decoders

Generated via `analysis/sdr_signal_analysis.py` at `16 MS/s`, passed through FlipperGotchi's signed int8 `(I, -Q)` IQ8 wire format (`iq8_pack` / `iq8_unpack`), quantized to 4-bit `(I_low, -Q_high)` `FSB1` frames, and fed unmodified into upstream CLI binaries:

| Synthetic FlipperGotchi Input | Upstream Black-Box CLI | Upstream Decoded Output | Status |
| --- | --- | --- | :---: |
| LTE `PCI=150`, `BW=10 MHz`, `1` port, `SFN=348..387`, Port-0 CRS, `+2.0 MHz`, `2.5 ppm`, `40` snaps | `./c6_band_det lte ... 2140 2.5` | `tier="MIB"`, `fc=2142.0 MHz`, `pci=150`, `bw_mhz=10`, `ports=1`, `frame_number=348`, `looks=40`, `pss_sigma=161.8`, `sss_sigma=46.2`, `crs_z=[105.2, ...]`, `mib_sigma=111.6`, `clock_ppm=2.0` | PASS |
| 5G NR `PCI=123`, `15 kHz`, `SFN=266..342`, `k_ssb=0`, `dmrs=3`, TS 38.211 §5.4 phase, `+1.05 MHz`, `2.5 ppm`, `40` snaps (`20` SSB + `20` noise) | `./nr_sync ... 2140 2.5 15` | `tier="SSS"`, `fc=2141.05 MHz`, `pci=123`, `pss_looks=20`, `pss_share=0.981`, `snr_db=17.1`, `sss_sigma=49.9` (`sss_next=6.6`) | PASS |
| Same synthetic 5G NR stream (`PCI=123`, `SFN=266..342`) | `python3 nr/nr_decode.py ... 2141.05 15 123 --ppm 2.5` | `pci=123`, `mib_blocks=20`, `snr_db=9.5`, `sfn=266`, `i_SSB=0`, `subCarrierSpacingCommon_khz=15`, `k_ssb=0`, `dmrs_TypeA_Position=3`, `controlResourceSetZero=6`, `searchSpaceZero=4`, `cellBarred=false`, `mib_hex="200b24"` | PASS |

*Honest interoperability requirement observed in `B4`:* Upstream `./c6_band_det lte` requires multi-snapshot cadence and Port-0 CRS pilots to pass its `crs_z` and `mib_sigma` statistical gates, and upstream `./nr_sync` requires both non-SSB background snapshots for noise-median estimation and the 3GPP TS 38.211 §5.4 per-symbol carrier phase term (`exp(-j 2 pi f_0 t_l)`) on off-raster carriers (`2141.05 MHz`); without the §5.4 phase term, `./nr_sync` locked PSS (`pss_share=0.981`, `snr_db=17.0 dB`) but stopped at `tier="PSS"` while `nr/nr_decode.py` still decoded `10/10` MIB blocks via DMRS.

---

## 6. Root Cause of M20 `0/9` Indoor Sweeps & Stage 4 Live EU Capture Specification

In M20 ([`r9_2_e2e_mib_and_r8_soak_2026-12-26.md`](r9_2_e2e_mib_and_r8_soak_2026-12-26.md)), on-device `UCELL_SWEEP` returned `0/9` indoor detections using S3 `app_main.c` boxcar decimation (`25/3`, `25/6`) and zero CFO search. `B3` quantifies why: an uncalibrated ESP32-S3 crystal (`±15–30 ppm`) produces `±32–64 kHz` offset at EU Band 1 (`2140 MHz`) and `±40–80 kHz` at EU Band 7 (`2655 MHz`), where a `0 Hz` CFO detector achieves **`0.0%` PCI and `0.0%` MIB** even at `+20 dB` SNR.

Stage 4 host capture parameters before live EU outdoor/window testing:

| Parameter | EU Band 1 (LTE / NR n1) | EU Band 7 (LTE / NR n7) | Notes |
| --- | --- | --- | --- |
| Downlink span | `2110–2170 MHz` | `2620–2690 MHz` | Tune `16 MS/s` steps every `10–12 MHz` (`usable_bw_fraction=0.75` panorama) |
| Burst geometry | `16,380` samples @ `16 MS/s` (`1,023.75 us`) | `16,380` samples @ `16 MS/s` (`1,023.75 us`) | Covers `> 1` LTE subframe (`~20.5%` blind PSS/SSS hit rate per burst vs `5.1%` at `4,096` samples) |
| Host decimation | Kaiser FIR `3/25` (LTE) / `6/25` (NR) | Kaiser FIR `3/25` (LTE) / `6/25` (NR) | Rejects out-of-band noise and adjacent channels by `> 50 dB` |
| Initial CFO search | `±60 kHz` (`±28 ppm` at `2140 MHz`) | `±80 kHz` (`±30 ppm` at `2655 MHz`) | Measure our own S3 crystal ppm on the first locked carrier; do NOT copy upstream's `2.5` or `30 ppm` |
| Transport | `USDR_CAP` IQ8 `(I, -Q)` CRC-32 over CH343 `1,000,000` baud | Same (`~328 ms`/burst, zero large S3 heap alloc) | Disconnect Flipper UART0 during CH343 capture; raw `.iq8` files stay outside Git under `private/` |

## 7. Honest Limits & Deferred Items

- **Offline synthetic benchmark only:** No live RF reception or hardware UART capture was performed for this report; live EU Band 1 / Band 7 performance remains subject to physical S3 front-end noise figure, antenna gain, and actual board crystal ppm.
- **Single-burst 1-TX LTE PBCH:** `detect_lte_wide_cfo` equalizes 1-TX single-frame (240-symbol) PBCH via PSS channel estimates. Multi-antenna 2-TX SFBC (Alamouti) PBCH equalization, multi-burst soft LLR combining across 40 ms TTIs, and SIB1/RRC decoding remain follow-on Stage 4 host work.
- **No on-device S3 FIR/CFO port yet:** Stage 4 FIR decimation and `±60 kHz` CFO search run on the host against `USDR_CAP` IQ8 bursts; on-device S3 firmware decimation remains untouched in this stage.
