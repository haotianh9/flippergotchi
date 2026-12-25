# FlipperGotchi Radio OS — R6 LTE SSS (504 PCI) + R7 5G NR PSS/SSS (1008 PCI) Offline Build (2026-12-25)

Companion: [`r6_cleanroom_pss_2026-12-25.md`](r6_cleanroom_pss_2026-12-25.md),
[`cell_nr_vectors_2026-12-25.md`](cell_nr_vectors_2026-12-25.md),
[`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md) §8.5, §8.7, §8.8.
Status: **Offline build (`C:\fg\b_unified_s3_r7`, `fw=unified-r7-0`), superseded on silicon by `fw=unified-r7-3` (`9787dbdb...`, `677,840 B`, 12/12 live PASS incl. `0x6001cd0c` CSI ramp fix — see [`r7_s3_hw_validation_2026-12-25.md`](r7_s3_hw_validation_2026-12-25.md)).**
*Clean-room `LicenseRef-MITNC-1.0` implementation; zero `vendor/` edits, zero serial ports touched. `C:\fg\b_unified_s3` (`33f190eb...`), `C:\fg\b_unified_s3_r6` (`44bd4f04...`), and `release/esp_flasher/` were left completely untouched.*

## Components added / wired (`firmware/esp32_firmware/unified/`)

| Component | Details |
| --- | --- |
| **R6 LTE SSS** (`components/cell_pss/fg_lte_sss.c`) | Clean-room 3GPP TS 36.211 §6.11.2 length-31 m-sequences (`s_tilde`, `c_tilde`, `z_tilde`), coherent channel estimate from 62 PSS subcarriers, search over `N_ID^(1) ∈ 0..167` × subframe `{0, 5}`, full **504 PCI** (`3*N_ID^(1) + N_ID^(2)`), caller-owned scratch (zero static working arrays), `fg_lte_cell_selftest()`. Updated `fg_lte_rx_scan()` to decode full PCI via SSS when `peak_index >= 137`. |
| **R7 5G NR PSS/SSS** (`components/nr_sync/`) | Clean-room 3GPP TS 38.211 §7.4.2.2 + §7.4.2.3 length-127 NR PSS (`{0, 43, 86}` cyclic shifts) and NR SSS (`x_0`/`x_1`, `m_0 = 15*floor(nid1/112) + 5*nid2`, `m_1 = nid1 % 112`), 256-pt FFT @ 3.84 MS/s (normal CP 18, SSB sym 0 PSS / sym 2 SSS), full **1008 PCI**, reusing `fg_dsp_radix2_fft()` & `fg_dsp_unpack_{i,q}()`, caller-owned scratch (`fg_nr_rx_scratch_bytes()`), implementing `fg_nr_rx_scan()` from `fg_phy_abi.h` and `fg_nr_sync_selftest()`. |
| **Kernel & observation** (`radio_kernel`, `observation`) | Added `RK_TASK_LTE_RX` (`"lte_rx"`), `RK_TASK_NR_RX` (`"nr_rx"`), `OBS_SRC_LTE_RX` (`"lte_rx"`), `OBS_SRC_NR_RX` (`"nr_rx"`). |
| **Real `sdr_rx` IQ wiring & CLI** (`main/app_main.c`) | Bumped banner to `fw=unified-r7-0`; implemented `sdr_rx_capture_cb()`-backed `fg_phy_host_ops_t` with in-callback boxcar-averaged decimation (`16 MS/s → 1.92 MS/s` LTE: `8,542 → 1,024` words; `16 MS/s → 3.84 MS/s` NR: `4,271 → 1,024` words; zero 64 KiB heap copy); wired `RK_TASK_LTE_RX`/`RK_TASK_NR_RX` in `rk_backend_exec()`; added `ULTE_CELL_SELFTEST`, `ULTE_SCAN freq=<1842-2700> [gain=auto]`, `UNR_SYNC_SELFTEST`, `UNR_SCAN freq=<1842-2700> [gain=auto]` (preserving all existing commands including `ULTE_PSS_SELFTEST`). |

## Build provenance, memory margins, and checksums (`C:\fg\b_unified_s3_r7`)

| Item | Value | Delta vs `r6` (`44bd4f04...`) |
| --- | --- | --- |
| SDK / Toolchain | ESP-IDF **v6.1.1** (`C:\fg\esp-idf`), `xtensa-esp-elf` `esp-15.2.0_20251204`, `HEAD` `afb93ca` | — |
| App binary | `C:\fg\b_unified_s3_r7\unified_r2.bin` (**675,104 B**, 84% of `0x3f0000` app partition free) | **+8,576 B** flash |
| App SHA-256 | `6924e78be583190e89fde92b38b9afd991ec3f5f16b8d3bf7b46f9c2b7e8083a` | *(isolated dir)* |
| Bootloader (`0x0`) | `18,832 B`, `ea4d36b7d9c4ebcdbec1e00922439fb0d2150c9ffe6a167013947cf5cad407d2` | +0 B |
| Partition table (`0x8000`) | `3,072 B`, `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd` | +0 B |
| DIRAM | **82,813 / 341,760 B** (`24.23%`, **258,947 B** remain; `.text=42,131`, `.data=21,786`, `.bss=18,896`) | **+0 B** |
| `_iram_end` | `0x40382500` (limit `0x403a0000`, margin **121,600 B** `[OK]`) | **+0 B** |
| `_data_end` | `0x3fc97a1a` (limit `0x3fcb0000`, margin **99,814 B** `[OK]`) | **+0 B** |
| `_bss_end` | `0x3fc9c3f0` (limit `0x3fcb0000`, margin **80,912 B** `[OK]`) | **+0 B** |
| `no_tx.cmake` | **PASS** — zero forbidden TX/connect symbols; `reserved_region_s3_rf_dump` present; `rom_pbus_xpd_tx_on` appears only as `A` ROM table entry. | — |

## Offline tests & next steps

- `python -m unittest tests.test_unified_r2_host tests.test_unified_r3_r4 tests.test_unified_r5 tests.test_unified_r6_pss tests.test_unified_r7_cell_nr -v` → **38/38 OK**.
- Strictly receive-only offline build receipt: no live S3 `r7` flash or over-the-air LTE/NR cell decode is claimed here. When S3 `COM9` is next attached, flash `C:\fg\b_unified_s3_r7` and run `ULTE_CELL_SELFTEST`, `UNR_SYNC_SELFTEST`, `ULTE_SCAN`, and `UNR_SCAN` to measure on-device `elapsed_us` and verify live decimated `sdr_rx` plumbing.
