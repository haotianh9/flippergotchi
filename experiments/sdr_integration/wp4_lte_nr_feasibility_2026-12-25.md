# WP4 Offline LTE / NR Feasibility, Memory Budget & License Matrix (2026-12-25)

Companion: [`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md) §8.2, §8.5, §8.10, §8.13;
[`r0_s3_memory_baseline_2026-12-20.md`](r0_s3_memory_baseline_2026-12-20.md);
[`r3_r4_unified_2026-12-25.md`](r3_r4_unified_2026-12-25.md).
Status: **Offline architecture & licensing study only.** No LTE/NR code has been linked into
`firmware/esp32_firmware/unified/`, no hardware cellular reception was performed, and no
license redistribution approval is implied.

## 1. Inputs & Verified Pins

| Source | Pin / Version | Role |
| --- | --- | --- |
| `vendor/NoModem` | `c47d28d` (ESP-IDF v6.1.1) | Standalone S3 LTE UE reference (`apps/cell_scan/`, `components/lte_phy/`, `components/sdr_os/`) |
| `vendor/esp-sdr` | `3ab3b65` (ESP-IDF v6.2.0) | Standalone S2/S3 raw-IQ RX reference |
| `newmodem` / `nrwave` | `68d3b533` (§8.13, external ref — not vendored) | Rust `no_std`, heap-free, fixed-point NR UE PHY library |
| `unified-r4-1` (`firmware/esp32_firmware/unified/`) | ESP-IDF v6.1.1, app `f8ef672d...` | Current R2+R3+R4 single-image Wi-Fi/RX-SDR baseline |

## 2. Static Memory & Flash Budget Comparison (ESP32-S3, Fixed Dump Bank Guard)

All S3 raw-IQ images enforce the same 192 KiB `SOC_RESERVE_MEMORY_REGION` at
`0x3fcb0000..0x3fce0000` (`_data_end <= 0x3fcb0000`, `_bss_end <= 0x3fcb0000`,
`_iram_end <= 0x403a0000`).

| Image | App `.bin` | Flash code | Flash data | DIRAM used | `_data_end` margin | `_bss_end` margin | `_iram_end` margin |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `NoModem cell_scan` (RX-only, R0) | 327,104 B | 175,640 B | 80,464 B | 94,166 B (27.55%) | 92,721 B | **69,408 B** | **110,592 B** |
| `NoModem lte_sockets` (TX-capable lab, R0) | 566,304 B | 369,288 B | 119,272 B | 113,510 B (33.21%) | 86,065 B | **50,144 B** | **106,752 B** |
| `unified` R2 base (`8fe2b59a...`) | 636,288 B | — | — | 76,705 B (22.44%) | 101,654 B | 87,056 B | 122,112 B |
| `unified` R2 + `flipper_compat` (`337f06f3...`) | 650,272 B | — | — | 78,293 B (22.91%) | 100,390 B | 85,504 B | 122,112 B |
| **`unified-r4-1` (R2 + compat + R3 + R4, `f8ef672d...`)** | **660,400 B** | **490,696 B** | **89,744 B** | **82,309 B (24.08%)** | **100,374 B** | **81,488 B** | **122,112 B** |

<a name="feasibility-assessment-honest-bounds"></a>

### Feasibility assessment and limits

- **Flash:** `unified-r4-1` (660,400 B) + `cell_scan` (327,104 B) sums to **987,504 B**
  before deduplicating shared ESP-IDF/FreeRTOS/PHY objects — easily fits a 1,920 KiB
  (`1,966,080 B`) or 4,032 KiB (`4,128,768 B`) S3 app partition.
- **Static `.bss` / IRAM (tight constraint):**
  - `unified-r4-1` leaves **81,488 B** `.bss` margin below `0x3fcb0000` and **122,112 B** IRAM
    margin below `0x403a0000`.
  - Standalone `cell_scan` uses `94,166 B` DIRAM (leaving `69,408 B` `.bss` and `110,592 B`
    IRAM margin) **plus** `16 KiB` internal heap (`malloc(sizeof(float) * 4 * 1024)` in
    `apps/cell_scan/main/scan.c:45`) for `g_x0`/`g_x1` 1 MS/s decimation buffers.
  - Because `cell_scan` and `unified-r4-1` both carry ESP-IDF/FreeRTOS/HAL overhead, their
    incremental static deltas **must not be summed directly**; however, the merged `lte_phy`
    static tables + `sdr_os` task stacks + `cell_scan` buffers must fit within **81,488 B**
    `.bss` (or move non-time-critical scratch into PSRAM / mutually exclusive leased heap pool).
  - **NR (`nrwave`):** Upstream documents **~180 KB working memory** (§8.2). That **cannot**
    live unconditionally in static `.bss` below `0x3fcb0000` (more than 2× the 81,488 B margin).
    It **must** use caller-owned scratch allocated from a mutually exclusive kernel pool in
    internal heap / PSRAM (for non-DMA buffers) only while an `NR_RX` lease holds the RF path.

## 3. Code-Level Findings in `vendor/NoModem` (`c47d28d`)

1. **RX/TX coupling inside `components/lte_phy/`:**
   `CMakeLists.txt` compiles both DL decoders and UL/TX encoders (`prach_stage.c`,
   `msg3_real_encode.c`, `ul_precode.c`, `pucch1a.c`) into one component. `apps/cell_scan`
   guarantees receive-only behavior via post-link `no_tx.cmake` (verifying zero
   `esp_sdr_dac_*` and `esp_sdr_tx_*` symbols in the ELF), not by removing UL `.c` files.
   For FlipperGotchi R6, **keep `no_tx.cmake` enforced on every field build** and split out
   RX-only sources (`pss.c`, `sss.c`, `sib1.c`, DL sync/PBCH/PCFICH/PDCCH) before enabling
   any build-time separation.
2. **Duplicate runtime / console / worker assumptions:**
   - `components/sdr_os/` owns cycle counting (`CCOUNT` at 240 MHz), task priorities
     (`SDR_TASK_PRIO_BASE = 22`, `SDR_TASK_PRIO_RADIO = 23` — right below IDF IPC at 24),
     and `sdr_console.c` (direct USB-Serial-JTAG FIFO writes).
   - `scan.c:48` calls `sdr_phy_worker_start_on(0)`, pinning an FFT worker directly to core 0
     without coordinating with `radio_kernel`.
   - **Rule for R6:** Do **not** import `sdr_os`'s `sdr_console.c`, `lab_shell.c`, or a second
     boot/HAL owner. Map `sdr_os` locking/sleep/task primitives onto `radio_kernel` / FreeRTOS
     explicitly, keep UART0 console owned by `main/app_main.c`, and pass RF bursts through
     `radio_hal` + `sdr_rx` leases.
3. **Hard dependencies & external components:**
   - `cell_scan` requires `esp_sdr`, `sdr_os`, `lte_phy`, `board_xtal`, `esp_timer`, and
     `CONFIG_LTE_PHY_ANY_CELL=y` (runtime PDCCH REG tables for 50 PRB / 1–2 port MIB/SIB1).
   - `components/lte_phy/` uses `-O2`/`-O3`, `-fno-strict-aliasing`, `sdr_builtins.h`
     (`-include`), and two `esp-dsp` Xtensa PIE assembly FFT kernels
     (`dsps_fft4r_fc32_aes3_.S`, `dsps_fft2r_sc16_aes3.S`).
   - Receive-only FDD bands covered by the S3 tuner table in `scan.c:30-34`:
     B1, B2, B3, B4, B7, B23, B25, B30, B66, B70 (1840–2780 MHz nominal; unverified locally).
   - **Explicit gap:** `vendor/NoModem` has no NR (5G) code and no base-station functionality.

## 4. Narrow C-ABI Design for R6 (`lte_rx_service`) & R7 (`nr_rx_service` / `nrwave`)

Both services plug into `radio_kernel` (R3) as **receive-only task backends** producing
immutable `obs_v1` records (R4) — zero duplicate HAL, zero direct UART writes, zero own boot
entrypoint, zero RF TX calls.

```c
/* Proposed unified C ABI (header sketch only; not yet implemented). */
typedef enum {
    FG_PHY_OK = 0,
    FG_PHY_ERR_ARG = -1,
    FG_PHY_ERR_MEM = -2,
    FG_PHY_ERR_NO_SYNC = -3,
    FG_PHY_ERR_CANCELED = -4,
} fg_phy_status_t;

typedef struct {
    uint32_t earfcn_or_arfcn_khz;
    int32_t  freq_offset_ppb;     /* crystal correction owned by radio_hal/cal */
    uint32_t max_burst_ms;
    bool     decode_sib1;         /* LTE only; false for fast PSS/SSS sweep */
} fg_cell_scan_cfg_t;

typedef struct {
    uint16_t pci;
    uint8_t  band;
    uint8_t  bw_mhz;              /* 1.4/3/5/10/15/20 (LTE) or 5 (NR stub) */
    uint8_t  ports;
    uint16_t sfn;
    float    cfo_hz;
    float    snr_db;              /* relative estimator; calibration = uncalibrated */
    uint32_t plmn_mcc_mnc;        /* 0 if SIB1 not decoded; NEVER store IMSIs/TMSI */
    uint32_t tac;                 /* 0 if SIB1 not decoded */
    uint32_t cell_id;
    bool     mib_valid;
    bool     sib1_valid;
} fg_cell_obs_t;

/* Host callbacks supplied by radio_hal / radio_kernel (caller owns lifetime). */
typedef struct {
    int  (*acquire_burst)(void *ctx, uint32_t freq_mhz, int32_t fofs_khz,
                          uint32_t samples, uint32_t rate_msps,
                          const uint32_t **out_words, uint64_t *out_ts_us);
    bool (*poll_cancel)(void *ctx);
    void (*log_line)(void *ctx, const char *msg); /* optional diagnostic sink */
    void *ctx;
} fg_phy_host_ops_t;

/* Caller-owned scratch buffer (leased from kernel pool, released on exit). */
typedef struct {
    void  *ptr;
    size_t len;
    size_t align;
} fg_phy_scratch_t;

/* R6: LTE RX-only service (backed by adapted NoModem cell_scan / lte_phy) */
size_t          fg_lte_rx_scratch_bytes(void);
fg_phy_status_t fg_lte_rx_scan(const fg_cell_scan_cfg_t *cfg,
                               const fg_phy_host_ops_t *ops,
                               fg_phy_scratch_t scratch,
                               fg_cell_obs_t *out_cells,
                               size_t max_cells,
                               size_t *out_count);

/* R7: NR RX-only service (backed by Rust nrwave staticlib: no_std, panic=abort) */
size_t          fg_nr_rx_scratch_bytes(void);
fg_phy_status_t fg_nr_rx_scan(const fg_cell_scan_cfg_t *cfg,
                              const fg_phy_host_ops_t *ops,
                              fg_phy_scratch_t scratch,
                              fg_cell_obs_t *out_cells,
                              size_t max_cells,
                              size_t *out_count);
```

Design constraints enforced by this ABI:
1. **`no_std` + `panic = "abort"` (R7 Rust `nrwave`):** compile as Xtensa `staticlib`
   targeting ESP-IDF 6.1.1 without `esp-hal`, `esp-phy`, allocator, or unwind tables.
2. **Caller-owned scratch:** `fg_*_scratch_bytes()` lets `radio_kernel` size and recycle a
   single mutually exclusive scratch arena across `SDR_RX`, `LTE_RX`, and `NR_RX` leases.
3. **Zero hidden HAL/boot/TX:** all RF tuning and IQ bursts go through `ops->acquire_burst`
   (backed by `radio_hal`); `no_tx.cmake` stays mandatory on field images.
4. **Offline testability:** `ops` swaps cleanly for file/synthetic-vector stubs on PC CI
   before any on-device S3 linking.
5. **Privacy guard:** broadcasts only (PCI, SFN, CFO, SNR, cell-level MIB/SIB1); never
   capture subscriber identifiers (IMSI/TMSI/SUCI) or user-plane traffic.

## 5. §8.13 License Compatibility & Distribution Decision Matrix

*Legal review note: engineering summary only — not legal advice. Owner approval is required
before combining or redistributing derived binaries.*

| Component / Upstream | License | Key Terms / Restrictions | Combined w/ Root `MITNC-1.0`? | Combined w/ `GPL-3.0` / `AGPL-3.0`? | Recommended Path |
| --- | --- | --- | --- | --- | --- |
| FlipperGotchi (root repo) | **MITNC-1.0** (`LicenseRef-MITNC-1.0`) | Permissive MIT + **`Excluded Party` restriction** (no-Claude clause) | Native | **Incompatible as-is** (GPL/AGPL §10 forbids adding further restrictions) | Owner decides: dual-license/relicense firmware under GPL-3.0/AGPL-3.0, OR keep GPL/AGPL code out of redistributed unified binaries |
| `vendor/esp-sdr` (S2/S3 raw-IQ HAL) | **GPL-3.0-or-later** | Strong copyleft; full source disclosure for linked binaries | **Conflict** if redistributed combined with MITNC-1.0 | **Compatible** into GPL-3.0+ or AGPL-3.0+ | Keep as isolated submodule during R&D; resolve root license before any binary release |
| `vendor/NoModem` (`cell_scan`, `sdr_os`, `lte_phy` / srsRAN) | **AGPL-3.0-or-later** | Strong copyleft + network-use source offer (§13) | **Conflict** if redistributed combined with MITNC-1.0 | **Compatible** only if combined binary is **AGPL-3.0-or-later** | Do **not** merge into MITNC-1.0-only distribution; keep R6 behind narrow C ABI and separate owner decision on AGPL-3.0 licensing |
| `vendor/NoModem/third_party/esp-dsp` | **Apache-2.0** | Permissive; notice + patent grant | Compatible (note Apache-2.0 + GPLv3 OK; check MITNC-1.0 interaction) | **Compatible** with GPL-3.0 / AGPL-3.0 | Safe to reuse (prefer ESP-IDF / upstream Apache-2.0 directly) |
| `vendor/NoModem/third_party/onomondo-uicc` | **GPL-3.0** (Milenage/AES also BSD-3-Clause) | SoftSIM/auth (lab TX path only; **not** needed for RX-only R6!) | Conflict (and unnecessary for RX-only) | Compatible w/ GPL-3.0+ / AGPL-3.0+ | **Exclude from R6 RX-only** |
| `newmodem` / `nrwave` (external §8.13 ref) | **MIT OR Apache-2.0** | Permissive; no copyleft; documented security/SUC gaps in upstream `ARE_WE_5G_YET.md` | **Compatible** (MIT/Apache-2.0 permit downstream inclusion; keep notices) | **Compatible** with GPL-3.0 / AGPL-3.0 | Lowest-friction library for R7 RX-only host+C-ABI prototype |
| Espressif ESP-IDF / Wi-Fi & PHY blobs | Apache-2.0 (IDF) + proprietary binary libs | Standard Espressif MCU SDK/system-library distribution | Compatible | Subject to GPL/AGPL §1 system-library exception review | Follow Espressif standard SDK redistribution terms |
| `ChipCell` / `BirriaSDR` / `GNSS-SDR` / `OpenRTX` | GPL-3.0 / MIT / GPL-3.0+ / GPL-3.0 | Reference/external equipment only (§8.13); not linked into S3 image | N/A (not linked) | N/A (not linked) | Keep out of firmware build; study interfaces only |

## 6. Recommended Next Steps (Offline, Zero Hardware Risk)

> **2026-12-25 §8.13 update:** Owner confirmed licensing is tracked separately and does not
> block R6/R7 engineering progress. All `vendor/` submodules remain read-only/untouched, and
> new R6/R7 firmware and vector code (`cell_abi`, `cell_pss`, `nr_sync`, `lte_pss_vectors.py`,
> `cell_nr_vectors.py`) is clean-room `LicenseRef-MITNC-1.0`. Combined binary redistribution
> of GPL/AGPL upstream code still requires separate compatibility review prior to release.

1. **Owner license decision (§8.13):** decide whether `firmware/esp32_firmware/unified/` is
   licensed under **AGPL-3.0-or-later** (allows both `esp-sdr` and `NoModem` code),
   **GPL-3.0-or-later** (allows `esp-sdr` + `nrwave`, excludes `NoModem`), or clean-room
   **MITNC-1.0 / Apache-2.0** (allows `nrwave`, requires clean-room raw-IQ + LTE RX).
2. **R6 offline link spike (after license choice):** measure exact incremental `.bss` / IRAM
   delta when compiling `NoModem` RX-only sources (`pss.c`, `sss.c`, `sib1.c` + minimal DL
   tables) against `unified-r4-1` with `no_tx.cmake` and `radio_guard.ld`.
3. **R7 offline host FFI spike:** pin a reviewed `nrwave` commit (if approved), verify
   `cargo test` + `staticlib` C-ABI header (`fg_nr_rx_*`) with synthetic NR vectors on PC
   and measure exact Xtensa working-memory footprint before adding it to S3.
