# SDR integration and Radio OS evidence

This is an evidence index, **not a second roadmap**. The
[Radio OS roadmap](../../docs/sdr_lte_integration_plan.md) owns R0–R10 and the
[RF characterization campaign](../../docs/rf_characterization_campaign.md) owns E01–E25.

## Phase 0–2 — S2 baseline and Flipper bridge

| Record | Evidence tier / scope |
| --- | --- |
| [Initial baseline](baseline.md), [build notes](build_notes.md) | Restore provenance, standalone toolchain |
| [Phase 1 S2 validation](phase1_validation_2026-12-19.md) | Local direct-USB RX hardware evidence |
| [Phase 2 bridge validation](phase2_validation_2026-12-19_141506/report.md) | Bridge and protocol checks |
| [Phase 2 short-run UART acceptance](phase2_uart_acceptance_final_20261219_234724/report.md) | Local Flipper-path hardware pass: 30 repeated actions; not a 30-minute continuous soak |
| [Phase 2 tool-mechanics dry run](phase2_soak_dryrun_2026-12-19_153347/soak.json) | Tool validation only, not the acceptance gate |

## R0 — offline feasibility and reference builds

| Record | Evidence tier / scope |
| --- | --- |
| [S3 reference build](build_s3_2026-12-20.md) | Build-only, no S3 measurement |
| [S2/S3 RF benchmark builds](build_rf_benchmark_2026-12-20.md) | Build-only, synthetic tool checks; no RF measurement |
| [Common SDK feasibility](r0_common_sdk_feasibility_2026-12-20.md) | Offline version-constraint evidence; no merged image |
| [S3 memory baseline](r0_s3_memory_baseline_2026-12-20.md) | Standalone linker/size results; no merged memory proof |

## RF characterization — S2/S3 runs and figure reports

| Record | Evidence tier / scope |
| --- | --- |
| [S2 ESP-SDR E11–E19/E21 baseline](s2_esp_sdr_baseline_2026-12-24.md) | Read-only S2 measurements: sampling/capture timing, max snapshot, coverage, FFT rate, 10 s stability, 5-repeat fixed-gain channel-6 occupancy, frequency sweep, rate comparison, gain sweep; uncalibrated, no S3/Flipper |
| [S2 E05 common-source Wi-Fi RSSI](s2_e05_2026-12-24.md) | First real `rf_benchmark` run: 5×30 s at channel 6, desk position; firmware flashed with approval and ESP-SDR restored; uncalibrated, one condition |
| [S2 E14 relative noise/SNR](s2_e14_2026-12-24.md) | Read-only 5×2 s per center (2437/2400/2472 MHz), fixed manual gain 40, 80 MS/s; relative stopband noise floor and SNR contrast; uncalibrated, no S3/Flipper |
| [S3 solo + paired S2/S3](s3_solo_paired_2026-12-25.md) | S3 ESP-SDR bring-up via CH343 UART bridge, paired E16/E17 snapshot capability, CAP16 IQ-burst E11/E14, concurrent paired E05/E07 Wi-Fi RSSI; both boards restored to ESP-SDR; no calibrated RF or S3 native-USB ring SPEC |
| [Extended paired sweeps + E10 CSI](s2_s3_extended_2026-12-25.md) | Paired E15 gain, E12 freq, E13 rate (resolves S3 CAP16 detection), >=60 s E21 stability (100% CRC32; S2 `SPEC` 0 drops), and passive E10 CSI (`CSI:1`/`RBCSI`, 22 manifests); both boards restored to ESP-SDR; uncalibrated |
| [R2 unified S3 coexistence proof](r2_unified_2026-12-25.md) | Minimal ESP-IDF 6.1.1 single image (`unified_r2.bin`, `8fe2b59a...`): 43/43 non-overlapping Wi-Fi/RX-SDR leases, 0 resets, 0 B drift after init, guard margins verified; S3 restored to ESP-SDR; §8.13 license gate open |
| [R2 unified S3 Flipper compat](r2_unified_flipper_2026-12-25.md) | `unified_r2.bin` (`337f06f3...`, `components/flipper_compat/`, `no_tx.cmake` PASS) flashed on S3 `COM9`: `test_unified_r2.py` **10/10 PASS**, direct `fgcap`, `fgsdr power`/`spectrum`/`snapshot` (CRC32 `8c2e3b2a`), `sniffbeacon`, `sniffraw -serial`, `scanall`, `stopscan` ALL live (**19/19 leases, 0 resets, 0 B drift, `guard_b0/b1/b2=1`, `boot_id=5b54af97`**) |
| [Flipper + S3 bring-up & live matrix](flipper_s3_bringup_2026-12-25.md) | **23/23 live Flipper `COM5` <-> `GPIO43/44` <-> S3 Unified runs pass** (`session_325..347`, `60,475 B`, `0` drops, `0` parser errors, max queue `325 B`, `SDRSpec` `SEQ:0..19`, `SDRIQ` 4/4 CRC32 OK `134 us`, `Beacon`/`APScan`/`Packet`, 7-step cross-service no-reboot sequence, 30 s `Beacon` soak 76 beacons, E20 parity with `COM9`). Canonical SDR launch short names: `SDRSpec`, `SDRPwr`, `SDRIQ` |
| [Flipper + S3 endurance & R3+R4 staging](flipper_s3_endurance_2026-12-25.md) | **`session_348..369`: 22/22 pass** (`159,191 B`, `0` drops, `0` parser errors, `max qpk=400 B`): 180 s Walk Survey (`37` BSSIDs, framed v2 export + manifest OK), real 30 s continuous `SDRSpec` (`120` frames, `4.00 FPS`, `SEQ:20..139`, rebuilt `.fap` `ED96F371...`), 20-run cross-service loop (`SEQ:140..155`, `4/4` IQ CRC32 OK), R3+R4 bundle staged 4/4 on Flipper SD |
| [R3 Resource Kernel + R4 Shared DSP & `obs_v1`](r3_r4_unified_2026-12-25.md) | Offline build (`unified-r4-1`, `660,400 B`, `f8ef672d...`), `radio_kernel` + `dsp` + `observation`, DIRAM `82,309 B`, `_bss_end` `81,488 B` margin, `no_tx.cmake` PASS, `test_unified_*.py` 20/20 OK (unflashed) |
| [WP4 LTE/NR feasibility & license matrix](wp4_lte_nr_feasibility_2026-12-25.md) | Offline `NoModem` (`c47d28d`) & `nrwave` memory bounds vs `unified-r4-1`, narrow C-ABI design for R6/R7, and §8.13 license decision matrix |
| [R5 passive CSI, BLE probe & `cell_abi`](r5_unified_2026-12-25.md) | Offline build (`unified-r5-1`, `664,704 B`, `33f190eb...`), R5a `CSI_SUM`, R5b NimBLE IDF 6.1.1 `ble_hs.c:1189` finding (+24,784 B `.bss`, gated), clean-room `fg_phy_abi.h`, `_bss_end` `80,912 B` margin, `no_tx.cmake` PASS, 26/26 tests (unflashed) |
| [Flipper + S3 10-min Walk & R5 staging](flipper_s3_r5_endurance_2026-12-25.md) | **`session_370..402`: 33/33 pass** (`620,932 B`, `0` drops, `0` parser errors, `max qpk=744 B`; `SEQ:0..659` across 70 sessions): 10-min Walk (`53` BSSIDs, 21 checksums OK), 2×60 s `SDRSpec` (`480` frames `4.00 FPS`), 30-run loop (`6/6` IQ CRC32 OK), `.fap` `D12FFF29...` + R5 bundle staged 4/4 on SD |
| [R5/R6 live S3 `COM9` validation](r5_s3_hw_validation_2026-12-25.md) | `unified-r5-1` (`33f190eb...`): R3 (`UTASK_SELFTEST` + 4/4 tasks), R4 (`UDSP`/`UOBS_SELFTEST`), R5a live `CSI_SUM` + `obs_id=5`, R5b `UBLE` -> `ENOTSUP`, **152-transition R8 check (`total_leases=158`, `0 B` drift, `guard_b0=b1=b2=1`)**. Plus live `b_unified_s3_r6` (`44bd4f04...`): `ULTE_PSS_SELFTEST ok=1` (`69.1 ms`, `scratch_bytes=18436`) + `UCYCLE count=5` (`0 B` drift) |
| [R6 clean-room LTE PSS prototype](r6_cleanroom_pss_2026-12-25.md) | MITNC-1.0 TS 36.211 §6.11.1.1 detector (`components/cell_pss/`, `b_unified_s3_r6`, `666,528 B`, `44bd4f04...`, `+1,824 B` flash, **`+0 B` DIRAM/IRAM/`.bss`**, `no_tx.cmake` PASS, 6/6 tests; local bundle refreshed, Flipper SD holds `r5` `33f190eb...`) |
| [R9 passive scheduler simulation *(SIMULATED)*](r9_scheduler_sim_2026-12-25.md) | `"simulated": true` — NOT live RF (`analysis/radio_os_scheduler.py`, 6/6 tests): 60 s × 5 seeds (`mixed_dynamic` `+71.42%`, `lte_sparse` `+332.64%`, `uniform_control` `+2.54%` vs `round_robin`) |
| [Flipper + S3 `r6` live validation](flipper_s3_r6_live_2026-12-25.md) | **`session_403..438`: 36/36 pass on `r6` (`44bd4f04...`)** (`473,987 B`, `0` drops, `0` parser errors, `SEQ:0..739`): SD synced 4/4, `CSIPSum` closed (`3/3` + `5/5`), 30-run loop + `5/5` IQ CRC32 OK, 3×60 s `720`-frame `SDRSpec` @ `4.00 FPS` |
| [R7 clean-room LTE SSS & NR PSS/SSS](r7_lte_sss_nr_sync_2026-12-25.md) | Offline build `C:\fg\b_unified_s3_r7` (`unified-r7-0`, `675,104 B`, `6924e78b...`, `+8,576 B` flash, **`+0 B` DIRAM/IRAM/`.bss`**, `no_tx.cmake` PASS, 38/38 tests): 504-PCI LTE SSS + 1008-PCI NR PSS/SSS + real `sdr_rx` decimation (unflashed) |
| [Clean-room LTE SSS & NR golden vectors](cell_nr_vectors_2026-12-25.md) | `LicenseRef-MITNC-1.0` stdlib suite (`analysis/cell_nr_vectors.py`, 7/7 tests, `--selftest` 10/10 `"passed": true`): TS 36.211 504-PCI SSS + sf 0/5 & TS 38.211 1008-PCI NR PSS/SSS |
| [R7 live S3 validation & CSI ramp fix](r7_s3_hw_validation_2026-12-25.md) | `r7-0` A/B repro, `r7-1` 2nd-session isolation, `r7-2` `0x6001cd0c` bit-level root cause (`register_chipv7_phy` vs `phy_wakeup_init`), and **`unified-r7-3` (`9787dbdb...`) 12/12 `tools/test_unified_r7.py` PASS (`ramp_hits: 0`)**, synced 4/4 to local bundle & Flipper SD |
| [R8 BLE 5.0 + multi-service builds](r8_ble_multiservice_2026-12-25.md) | `fw=unified-r8-0` on ESP-IDF 6.1.1 with **zero IDF patches** (`sdkconfig.defaults.ble`, `no_tx.cmake` BLE TX/connect guard): non-BLE `b_unified_s3_r8` (`72529d73...`, `680,496 B`, `+0 B` DIRAM/IRAM/`.bss`) + 4-service `b_unified_s3_r8_ble` (`7e2b837b...`, `813,264 B`, `DIRAM=107,533 B`, `_bss_end` `56,128 B` margin, 52/52 tests) |
| [R8 live 4-service S3 validation & Phase A](r8_s3_hw_validation_2026-12-25.md) | Phase A (`r7-3`): **202 transitions** (`0` faults, `0 B` drift, `cd0c=0x00000007`) + live `UBOOTLOADER confirm=1` (`rc=0`). Phase B (`r8_ble`, `7e2b837b...`): `BLE:1`, `UBLE ms=2000` (`adv=126`, `unique_addr=27`), 5/5 `UTASK submit`, 2× `UCYCLE3 count=5` (`0 B` drift, `ramp_hits=0`), multi-burst `ULTE_SCAN`/`UNR_SCAN` (`status=-5`), **12/12 `test_unified_r7.py` PASS**, synced 4/4 to local bundle & Flipper SD |
| [Clean-room LTE PBCH/MIB golden vectors](lte_mib_vectors_2026-12-25.md) | `LicenseRef-MITNC-1.0` stdlib suite (`analysis/lte_mib_vectors.py`, 8/8 tests, `--selftest` 10/10 `"passed": true`, offline synthetic): TS 36.212 / TS 36.211 24-bit MIB, CRC-16 + TX-port masks, K=7 TBCC, `120 -> 1,920` rate match, Gold scrambling, QPSK, WAVA decoder + 10 ms blind TTI phase |
| [Flipper + S3 `unified-r8-0` (`BLE:1`) live validation](flipper_s3_r8_live_2026-12-25.md) | **`session_439..481`: 43/43 PASS (`COM9` unplugged, `7e2b837b...`)**: `33/33` `fgcap` `BLE:1`, **`115/115` `CSI_SUM` / `0` `4527/2611` ramp hits**, `6/6` IQ CRC32 OK, **`1,320/1,320` `SDRSpec` @ `4.00 FPS`** (5×60 s `1,200`-frame waterfall `SEQ:0..1199`), 3-min Walk (`50` BSSIDs, `54` checksums OK), `0` drops/parse errors/reboots |
| [R8-1 offline LTE PBCH/MIB firmware & `ble -start`](r8_lte_mib_fw_2026-12-25.md) | Offline `fw=unified-r8-1` (`fg_lte_mib.c`, `ULTE_MIB_SELFTEST`, `ble -start [ms]` `BLE_SUM`): `b_unified_s3_r8_mib` (`3e1cded8...`, `683,920 B`) & `_ble` (`ade2b4b0...`, `816,736 B`, `+0 B` DIRAM/IRAM/`.bss`, `0` TX symbols, 57/57 tests, bit-exact Gold/RM parity; **unflashed** — S3/bundle/SD hold `r8-0`) |
| [Clean-room 5G NR Polar PBCH/MIB golden vectors](nr_mib_vectors_2026-12-25.md) | `LicenseRef-MITNC-1.0` stdlib suite (`analysis/nr_mib_vectors.py`, 7/7 tests, `--selftest` 7/7 `"passed": true`, offline synthetic): exact TS 38.212 Table 5.3.1.2-1, `G_bar`, CRC-24C, `N=512`/`K=56` Polar `512 -> 864`, CA-SCL `L=8` down to `-1 dB` |
| [R8-2 NR Polar PBCH/MIB firmware build](r8_nr_mib_fw_2026-12-25.md) | `fw=unified-r8-2` (`fg_nr_mib.c`, `UNR_MIB_SELFTEST`, CA-SCL `L=4`): `b_unified_s3_r8_nrmib` (`535323ee...`, `688,192 B`) & `_ble` (`786bec72...`, `821,072 B`, `+0 B` DIRAM/IRAM/`.bss`, `0` TX symbols, exact table parity, 62/62 tests) |
| [R8-1 / R8-2 live S3 validation & `BLEObs` sync](r8_2_s3_hw_validation_2026-12-25.md) | Phase A `r8-1` (**15/15 PASS**); Phase B **`unified-r8-2` (`786bec72...`) 17/17 `test_unified_r7.py` PASS (`ramp_hits: 0`)**: **8/8 selftests `ok=1`** (`ULTE_MIB` `82.6 ms`, `UNR_MIB` `43.0 ms`), `BLE_SUM ADV:108 UNIQ:21`, 5/5 `UTASK`, 2× `UCYCLE3` `0 B` drift; S3, bundle & SD synced (`r8-2` 4/4 + `BLEObs` `.fap` `80456D1E...`) |
| [Flipper `BLEObs` + 4-radio live on `r8-2`](flipper_s3_r8_2_bleobs_2026-12-25.md) | **`session_482..524`: 43/43 PASS (`COM9` unplugged, `786bec72...`, `BLEObs` FAP `80456D1E...`)**: **`9/9` native `BLEObs`**, `35/35` 7-action loop, `5/5` IQ CRC32 OK, **`57/57` `CSI_SUM` / `0` ramp hits**, **`820/820` `SDRSpec` `SEQ:0..819` @ `4.00 FPS`**, 3-min Walk (`51` BSSIDs, `65` checksums OK), `0` drops/parse errors/reboots |
| [R8-3 offline `fgcell` firmware (`CELL_SUM`/`CELL_SELFTEST`)](r8_3_fgcell_fw_2026-12-25.md) | Offline `fw=unified-r8-3` (superseded live by R8-3 HW report): `b_unified_s3_r8_cell` (`12541cdc...`, `689,120 B`, `+0 B` DIRAM) & `_ble` (`532da4e0...`, `822,016 B`, `+16 B` DIRAM, `56,112 B` `.bss`, `0` TX symbols, 66/66 tests) |
| [R8-3 live `COM9` + Flipper `COM5` bridge/SD sync](r8_3_s3_hw_validation_2026-12-25.md) | **`unified-r8-3` (`532da4e0...`) 19/19 `test_unified_r7.py --cell` PASS (`ramp_hits: 0`)**: `fgcell selftest` `OK:1`, `fgcell lte/nr`, `fgcell bad` -> `FGRADIO ERR ARG`, 8/8 `U*_SELFTEST`, `UCYCLE3` `0 B` drift; **5/5 MD5 Flipper SD sync** w/ bridge FAP `403C63EF...` (`139,936 B`), 3 stale S2 root files removed, live `COM6` dual-CDC bridge verified at `115200`/`230400` |
| [Reports index](reports/README.md) | Entry point for reproducible SVG figure bundles |
| [First-round S2 figures](reports/s2_first_round_2026-12-24/README.md) | 9 dependency-free SVG figures + JSON sidecars from E05/E11–E19/E21/E14 manifests; reproducible via `analysis/make_s2_first_round_report.py` |
| [Paired S2/S3 figures](reports/paired_s2_s3_2026-12-25/README.md) | 9 paired SVG figures + comparison JSONs (E05/E07 CH 1/6/11, E10 CSI, E12/E13/E15, E16, CAP16 E11); reproducible via `analysis/make_paired_s2_s3_report.py` |
| [RF benchmark manifest format](rf_benchmark/README.md) | Manifest schema and index of committed measurement folders |

Current acceptance is summarized by the [validation matrix](../../docs/flippergotchi_validation_matrix.md).
New run results belong alongside these evidence files, with exact firmware/SDK/hash,
board, transport and reference configuration, uncertainty, failed runs and artifact
availability. Raw data and credentials stay outside Git.
