# Clean-Room 3GPP 5G NR PBCH/MIB Polar Golden Vectors (2026-12-25)

> **LicenseRef-MITNC-1.0, offline synthetic reference — NOT live RF measurements.**
> No third-party GPL/AGPL code copied; no radio I/O.

Companion: [`lte_mib_vectors_2026-12-25.md`](lte_mib_vectors_2026-12-25.md),
[`cell_nr_vectors_2026-12-25.md`](cell_nr_vectors_2026-12-25.md),
[`wp4_lte_nr_feasibility_2026-12-25.md`](wp4_lte_nr_feasibility_2026-12-25.md).

## 1. Files & Scope

- [`analysis/nr_mib_vectors.py`](../../analysis/nr_mib_vectors.py) — stdlib-only Python
  encoder, soft-LLR channel/demapper, and min-sum CA-SCL (`L = 8`) Polar decoder.
- [`tests/test_nr_mib_vectors.py`](../../tests/test_nr_mib_vectors.py) — **7/7 OK**.

### Implemented Chain (3GPP TS 38.212 §7.1 / TS 38.211 §7.3.3)

| Stage | Standard | Specification |
| --- | --- | --- |
| **32-bit PBCH payload** | TS 38.331 §6.2.2, TS 38.212 §7.1.1 | 24-bit NR MIB + 8-bit timing: 10-bit SFN (6 MSB + 4 LSB), `scs_common` (`15`/`30` kHz), `ssb_subcarrier_offset` (4 b), `dmrs_type_a_pos` (`2`/`3`), `pdcch_cfg_sib1` (8 b), `cell_barred`, `intra_freq_reselection`, `half_frame`, `ssb_idx` (`0..7`), 2 spare bits |
| **Payload interleaver `G_bar`** | TS 38.212 Table 7.1.1-1 | Bijective 32-element permutation |
| **1st Gold scrambling** | TS 38.212 §7.1.2, TS 38.211 §5.2.1 | Length-31 Gold sequence, `N_C = 1600`, `c_init = PCI` (`0..1007`) |
| **CRC-24C** | TS 38.212 §5.1, §7.1.3 | `g_CRC24C = 0x1B2B117` → `K = 32 + 24 = 56` bits |
| **Polar code** | TS 38.212 §5.3.1 | `N = 512`, `K = 56`, exact **Table 5.3.1.2-1** reliability sequence filtered to `< 512` (cross-checked against Apache-2.0 `NVlabs/sionna` `polar_5G.csv`) |
| **Sub-block interleaver & rate matching** | TS 38.212 §5.4.1.1–5.4.1.2 | `J(n) = P(⌊n/16⌋)·16 + (n mod 16)` (Table 5.4.1.1-1), circular repetition `512 → 864` bits |
| **2nd Gold scrambling + QPSK** | TS 38.211 §7.3.3.1–7.3.3.2 | `c_init = PCI`, `432` unit-power QPSK symbols, soft LLR demapping + sign flip descrambling |
| **CA-SCL Polar decoder** | Clean-room min-sum SC-List | List size `L = 8`, LLR-based path metric, CRC-24C selection recovering full NR MIB + 10-bit SFN + `ssb_idx` |

## 2. Verified `--selftest` Output (`fg-nr-mib-vectors-selftest-v1`)

Reproduce:
```bash
python -B analysis/nr_mib_vectors.py --selftest
```

`passed: true` (**7/7 cases**):

| Case | Decoded | SFN | `ssb_idx` | SCS (kHz) | `path_rank` | `pm` |
| --- | :---: | ---: | ---: | ---: | :---: | ---: |
| `clean_scs15_pci0_sfn0_ssb0` | true | 0 | 0 | 15 | 0 | 0.0000 |
| `clean_scs30_pci502_sfn513_ssb5` | true | 513 | 5 | 30 | 0 | 0.0000 |
| `clean_scs30_pci1007_sfn1023_ssb7` | true | 1023 | 7 | 30 | 0 | 0.0000 |
| `awgn_0db_scs30_pci742_sfn345_ssb3` | true | 345 | 3 | 30 | 0 | 77.7553 |
| `awgn_m1db_scs15_pci211_sfn812_ssb2` | true | 812 | 2 | 15 | 0 | 70.9759 |
| `wrong_pci_negative_control` | false | — | — | — | null | — |
| `corrupted_bits_negative_control` | false | — | — | — | null | — |

## 3. Limitations

- Offline coded-bit / QPSK baseband reference only: omits TS 38.212 input interleaver `Pi_IL`
  (`I_IL = 1`), TS 38.212 §7.1.2 `nu`-offset timing-bit skipping on 1st scrambling, PBCH DMRS
  channel estimation, RE demapping around SSB/DMRS, and live ESP32-S3 RF/PLL artifacts.
- Provides clean-room parity targets for a future on-device C NR PBCH/MIB Polar decoder.
