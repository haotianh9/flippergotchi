# FlipperGotchi Radio OS — Clean-Room R6 LTE PSS Detector (`components/cell_pss/`, 2026-12-25)

Companion: [`r5_unified_2026-12-25.md`](r5_unified_2026-12-25.md),
[`wp4_lte_nr_feasibility_2026-12-25.md`](wp4_lte_nr_feasibility_2026-12-25.md),
[`r5_s3_hw_validation_2026-12-25.md`](r5_s3_hw_validation_2026-12-25.md),
[`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md) §8.2, §8.5, §8.7, §8.13.
Status: **Offline build (`C:\fg\b_unified_s3_r6`), unit tests, and zero-TX / linker-guard checks PASS.**
*Clean-room `MITNC-1.0` component only — zero `vendor/` edits, zero GPL/AGPL code copied, zero serial port access during this task. `C:\fg\b_unified_s3` (`33f190eb...`) was left untouched.*

## Design & scope (`firmware/esp32_firmware/unified/components/cell_pss/`)

Implements the published **3GPP TS 36.211 §6.11.1.1 / §6.11.1.2** LTE Primary Synchronization Signal (PSS) detector under the narrow RX-only [`fg_phy_abi.h`](../../firmware/esp32_firmware/unified/components/cell_abi/include/fg_phy_abi.h) contract:

| Symbol | Role |
| --- | --- |
| `fg_lte_rx_scratch_bytes()` | Exact caller-owned scratch size (zero static `.bss` working arrays). |
| `fg_lte_pss_gen_symbol()` | Generates 128-pt time-domain PSS OFDM symbol (`u = {25, 29, 34}`, DC bin 0 null, optional CP=9 at 1.92 MS/s) reusing `fg_dsp_radix2_fft()` via conjugate symmetry. |
| `fg_lte_pss_detect()` | Normalized matched-filter correlator across `N_ID^(2) ∈ {0, 1, 2}` with prefix-sum window energy, `PAPR ≥ 12.0 dB` and `corr ≥ 0.35` thresholds (matching `analysis/lte_pss_vectors.py`). |
| `fg_lte_rx_scan()` | Implements `fg_phy_abi.h` PSS-only scan using host-supplied `acquire_rf` / `capture_iq` / `release_rf` callbacks and caller-owned `fg_phy_scratch_t` (reuses `fg_dsp_unpack_{i,q}()`). |
| `fg_lte_pss_selftest()` | Deterministic selftest checking `nid2=0, 1, 2` detection at exact `offset + 9` and a deterministic xorshift32 noise-only negative control (`neg_rejected=1`). |
| `ULTE_PSS_SELFTEST` (`main/app_main.c`) | Reports `ULTE_PSS_SELFTEST ok=%d nid0=%d nid1=%d nid2=%d neg_rejected=%d scratch_bytes=%u elapsed_us=%lld`. |

## Build provenance, memory margins, and checksums (`C:\fg\b_unified_s3_r6`)

| Item | Value | Delta vs `unified-r5-1` (`C:\fg\b_unified_s3`) |
| --- | --- | --- |
| SDK / Toolchain | ESP-IDF **v6.1.1** (`C:\fg\esp-idf`), `xtensa-esp-elf` `esp-15.2.0_20251204`, `HEAD` `34d26fb` | — |
| App binary | `C:\fg\b_unified_s3_r6\unified_r2.bin` (**666,528 B**, 84% of `0x3f0000` app partition free) | **+1,824 B** flash |
| App SHA-256 | `44bd4f0446bb8a7eddcb2a54c60bf481ec6d112f1029d6e5a208d00690bf4c43` | *(distinct build dir)* |
| Bootloader (`0x0`) | `18,832 B`, `ee55d21ae5e99ee89d1e394d4339fd29b9e314f01924c51238c8cea286f0649a` | +0 B |
| Partition table (`0x8000`) | `3,072 B`, `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | +0 B |
| DIRAM | **82,813 / 341,760 B** (`24.23%`, **258,947 B** remain) | **+0 B** |
| `_iram_end` | `0x40382500` (limit `0x403a0000`, margin **121,600 B** `[OK]`) | **+0 B** |
| `_data_end` | `0x3fc97a1a` (limit `0x3fcb0000`, margin **99,814 B** `[OK]`) | **+0 B** |
| `_bss_end` | `0x3fc9c3f0` (limit `0x3fcb0000`, margin **80,912 B** `[OK]`) | **+0 B** |
| `no_tx.cmake` | **PASS** — zero forbidden TX/connect symbols; `reserved_region_s3_rf_dump` present; `rom_pbus_xpd_tx_on` appears only as `A` ROM table entry. | — |

## Offline verification & licensing note (§8.13)

- `python -m unittest discover -s tests -p "test_unified_*.py" -v` → **32/32 OK** (`test_unified_r6_pss.py`: 6/6, including constant parity with `analysis/lte_pss_vectors.py`, zero static working arrays, clean-room/no-TX check, and golden-vector selftest).
- **Clean-room scope:** implements only the published 3GPP TS 36.211 §6.11.1.1 PSS Zadoff-Chu sequence and matched-filter correlator under `MITNC-1.0`. This milestone covers PSS sequence generation and correlation. SSS/PBCH/MIB/SIB1 decoding, live LTE acquisition and cellular transmission were outside its scope. The source report records an independent implementation; distribution provenance remains subject to review. The broader §8.13 licensing gate (for `esp_sdr` / `NoModem` / proprietary Espressif PHY blobs) remains open before redistribution.
- **Next optional step:** flash `C:\fg\b_unified_s3_r6` onto S3 `COM9` and run `ULTE_PSS_SELFTEST` to record on-device `elapsed_us` and verify `ok=1 nid0=1 nid1=1 nid2=1 neg_rejected=1`.
