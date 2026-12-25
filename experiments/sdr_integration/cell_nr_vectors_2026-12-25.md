# Clean-Room 3GPP LTE SSS & 5G NR PSS/SSS Golden Vectors (2026-12-25)

> **LicenseRef-MITNC-1.0, offline synthetic reference — NOT live RF measurements.**
> No third-party GPL/AGPL code copied; no radio I/O.

Companion: [`r6_cleanroom_pss_2026-12-25.md`](r6_cleanroom_pss_2026-12-25.md),
[`wp4_lte_nr_feasibility_2026-12-25.md`](wp4_lte_nr_feasibility_2026-12-25.md),
[`analysis/lte_pss_vectors.py`](../../analysis/lte_pss_vectors.py).

## 1. Files & Scope

- [`analysis/cell_nr_vectors.py`](../../analysis/cell_nr_vectors.py) — stdlib-only Python
  (reuses `analysis/esp_sdr_iq.fft_radix2` and `analysis/lte_pss_vectors`).
- [`tests/test_cell_nr_vectors.py`](../../tests/test_cell_nr_vectors.py) — **7/7 OK** (`1.332 s`).

### Implemented Specifications

| Standard | Signal | Grid / CP | Coverage |
| --- | --- | --- | --- |
| **3GPP TS 36.211 §6.11.2.1** | LTE SSS (`s_tilde`, `c_tilde`, `z_tilde`, Table 6.11.2.1-1 `(m0, m1)`) | 128-pt FFT @ 1.92 MS/s, CP 9 (`sym_len = 137`), SSS 1 sym before PSS | Full **504 PCI** (`N_ID^(1) ∈ 0..167`, `N_ID^(2) ∈ 0..2`), subframe **`0` vs `5`** |
| **3GPP TS 38.211 §7.4.2.2** | 5G NR PSS (length-127 m-seq, shifts `{0, 43, 86}`) | 256-pt FFT @ 3.84 MS/s, CP 18 (`sym_len = 274`), SSB sym 0 | `N_ID^(2) ∈ {0, 1, 2}` |
| **3GPP TS 38.211 §7.4.2.3** | 5G NR SSS (length-127 Gold-like `x0·x1`, `m0`/`m1`) | 256-pt FFT @ 3.84 MS/s, CP 18 (`sym_len = 274`), SSB sym 2 | Full **1008 PCI** (`N_ID^(1) ∈ 0..335`, `N_ID^(2) ∈ 0..2`) |

Both detectors use **coherent PSS-aided channel equalization** on the active subcarriers
(62 for LTE, 127 for NR) so arbitrary constant channel phase/gain cancels cleanly before
real correlation over all `(nid1, sf)` / `nid1` hypotheses.

## 2. Verified `--selftest` Output (`fg-cell-nr-vectors-selftest-v1`)

Reproduce:
```bash
python analysis/cell_nr_vectors.py --selftest
```

`passed: true` (**10/10 cases**):

| Case | Detected | PCI | Expected PCI | Subframe | `sss_score` |
| --- | :---: | ---: | ---: | ---: | ---: |
| `lte_clean_pci0_sf0` | true | 0 | 0 | 0 | 1.000000 |
| `lte_clean_pci217_sf5` | true | 217 | 217 | 5 | 1.000000 |
| `lte_clean_pci503_sf5` | true | 503 | 503 | 5 | 1.000000 |
| `lte_awgn3db_pci351_sf0` | true | 351 | 351 | 0 | 0.813536 |
| `lte_noise_negative_control` | false | null | — | — | — |
| `nr_clean_pci0` | true | 0 | 0 | — | 1.000000 |
| `nr_clean_pci502` | true | 502 | 502 | — | 1.000000 |
| `nr_clean_pci1007` | true | 1007 | 1007 | — | 1.000000 |
| `nr_awgn3db_pci742` | true | 742 | 742 | — | 0.815655 |
| `nr_noise_negative_control` | false | null | — | — | — |

## 3. Limitations

- Ideal single-symbol/SSB baseband vectors with constant phase and AWGN only; does not
  model multipath delay spread, fractional CFO across SSS/PSS spacing, PBCH/MIB/SIB1 decoding,
  or real S3 ADC/PLL artifacts.
- Provides clean-room parity targets for `firmware/esp32_firmware/unified/components/cell_pss/fg_lte_sss.c`
  and `components/nr_sync/fg_nr_sync.c`.
