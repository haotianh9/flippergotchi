# Clean-Room 3GPP LTE PBCH/MIB Golden Vectors (2026-12-25)

> **LicenseRef-MITNC-1.0, offline synthetic reference — NOT live RF measurements.**
> No third-party GPL/AGPL code copied; no radio I/O.

Companion: [`cell_nr_vectors_2026-12-25.md`](cell_nr_vectors_2026-12-25.md),
[`r6_cleanroom_pss_2026-12-25.md`](r6_cleanroom_pss_2026-12-25.md),
[`wp4_lte_nr_feasibility_2026-12-25.md`](wp4_lte_nr_feasibility_2026-12-25.md).

## 1. Files & Scope

- [`analysis/lte_mib_vectors.py`](../../analysis/lte_mib_vectors.py) — stdlib-only Python
  encoder, soft-LLR channel/demapper, and wrap-around soft-decision Viterbi decoder.
- [`tests/test_lte_mib_vectors.py`](../../tests/test_lte_mib_vectors.py) — **8/8 OK** (`0.566 s`).

### Implemented Chain (Normal CP)

| Stage | Standard | Specification |
| --- | --- | --- |
| **MIB pack / unpack** | TS 36.331 §6.2.2 | 24 bits: `dl-Bandwidth` (`{1.4, 3, 5, 10, 15, 20}` MHz), `phich-Duration` (1 b), `phich-Resource` (2 b), `sfn_msb8` (8 b + 40 ms TTI phase → 10-bit SFN), 10 spare bits |
| **CRC-16 + TX-port mask** | TS 36.212 §5.1.1, §5.3.1.1 | `g_CRC16 = 0x11021`; masks `0x0000` (1 TX), `0xFFFF` (2 TX), `0x5555` (4 TX) → 40 bits |
| **Rate-1/3 K=7 TBCC** | TS 36.212 §5.1.3.1 | 64 states, octal polynomials `(133, 171, 165)`, initial state = last 6 bits → 120 coded bits |
| **Sub-block interleaver & rate matching** | TS 36.212 §5.1.4.2 | `32 × 2` matrix (`24` dummy bits/stream), Table 5.1.4.2-1 permutation, circular buffer `120 → 1,920` coded bits (4 × 480) |
| **Gold scrambling** | TS 36.211 §6.6.1, §7.2 | Length-31 Gold sequence, `N_C = 1600`, `c_init = PCI` (`0..503`) |
| **QPSK + soft LLR** | TS 36.211 §6.6.2, §7.1.2 | `960` unit-power symbols (or `240` per 10 ms frame), LLR sign flip on descrambling |
| **WAVA TBCC decoder** | Clean-room soft Viterbi | Up to 3 wrap-around passes, tail-biting check (`s_start == s_end`), blind TX-port CRC-16 check, optional 10 ms frame blind `tti_phase ∈ 0..3` search |

## 2. Verified `--selftest` Output (`fg-lte-mib-vectors-selftest-v1`)

Reproduce:
```bash
python -B analysis/lte_mib_vectors.py --selftest
```

`passed: true` (**10/10 cases**):

| Case | Decoded | TX Ports | DL BW (MHz) | `sfn_msb8` / SFN | Passes | Notes |
| --- | :---: | :---: | :---: | :---: | :---: | --- |
| `clean_bw_1.4mhz_tx1_pci0` | true | 1 | 1.4 | 10 | 1 | Clean 40 ms |
| `clean_bw_3.0mhz_tx2_pci17` | true | 2 | 3.0 | 42 | 1 | Clean 40 ms |
| `clean_bw_5.0mhz_tx4_pci123` | true | 4 | 5.0 | 99 | 1 | Clean 40 ms |
| `clean_bw_10.0mhz_tx2_pci251` | true | 2 | 10.0 | 155 | 1 | Clean 40 ms |
| `clean_bw_15.0mhz_tx1_pci389` | true | 1 | 15.0 | 200 | 1 | Clean 40 ms |
| `clean_bw_20.0mhz_tx4_pci503` | true | 4 | 20.0 | 255 | 1 | Clean 40 ms |
| `awgn_m3db_bw10_tx2_pci314` | true | 2 | 10.0 | 173 | 1 | AWGN `-3 dB`, `metric=1978.1393` |
| `single_10ms_blind_tti_phase_3` | true | 2 | 20.0 | `sfn=311` | — | `tti_phase=3` (expected `311`) |
| `wrong_pci_negative_control` | false | null | — | — | — | PCI `120` encoded, `121` decoded |
| `corrupted_bits_negative_control` | false | null | — | — | — | 50% symbol sign inversions |

## 3. Limitations

- Offline baseband coded-bit/QPSK reference only; does not model PBCH RE mapping around
  cell-specific reference signals (CRS), Alamouti SFBC diversity combining, channel estimation,
  extended CP (`1,728` bits), or live ESP32-S3 RF/PLL artifacts.
- Provides clean-room parity targets for a future on-device C LTE PBCH/MIB decoder.
