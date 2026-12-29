# SDR integration and Radio OS evidence

This is an evidence index, **not a second roadmap**. The
[Radio OS roadmap](../../docs/sdr_lte_integration_plan.md) owns R0–R10 and the
[RF characterization campaign](../../docs/rf_characterization_campaign.md) owns E01–E25.
All historical records are retained intact; new entries belong under the matching stage below.

## Campaign closeout

| Record | Evidence tier / scope |
| --- | --- |
| [Unified Radio OS R0–R9 campaign summary](unified_radio_os_campaign_summary_2026-12-25.md) | Evidence-backed closeout of R0–R9 (commits, SHA-256s, hardware counts, `0x6001cd0c` CSI fix, NimBLE observer unlock, clean-room LTE/NR PSS/SSS/PBCH/MIB, 4-wire `watchdog-reset` flashing, simulated R9 replay, open items) |

## Phase 0–2 — S2 baseline and Flipper bridge

| Record | Evidence tier / scope |
| --- | --- |
| [Initial baseline](baseline.md), [build notes](build_notes.md) | Restore provenance, standalone toolchain |
| [Phase 1 S2 validation](phase1_validation_2026-12-19.md) | Local direct-USB RX hardware evidence |
| [Phase 2 bridge validation](phase2_validation_2026-12-19_141506/report.md) | Bridge and protocol checks |
| [Phase 2 short-run UART acceptance](phase2_uart_acceptance_final_20261219_234724/report.md) | Local Flipper-path hardware pass: 30 repeated actions; not a 30-minute continuous soak |
| [Phase 2 tool-mechanics dry run](phase2_soak_dryrun_2026-12-19_153347/soak.json) | Tool validation only, not the acceptance gate |

## R0–R1 — offline feasibility, reference builds, and paired S2/S3 characterization

| Record | Evidence tier / scope |
| --- | --- |
| [S3 reference build](build_s3_2026-12-20.md) | Build-only, no S3 measurement |
| [S2/S3 RF benchmark builds](build_rf_benchmark_2026-12-20.md) | Build-only, synthetic tool checks; no RF measurement |
| [Common SDK feasibility](r0_common_sdk_feasibility_2026-12-20.md) | Offline version-constraint evidence; no merged image |
| [S3 memory baseline](r0_s3_memory_baseline_2026-12-20.md) | Standalone linker/size results; no merged memory proof |
| [S2 ESP-SDR E11–E19/E21 baseline](s2_esp_sdr_baseline_2026-12-24.md) | Read-only S2 measurements (timing, snapshot, coverage, FFT rate, stability, occupancy, sweeps); uncalibrated, no S3/Flipper |
| [S2 E05 common-source Wi-Fi RSSI](s2_e05_2026-12-24.md) | First real `rf_benchmark` run (5×30 s at CH 6); uncalibrated, one condition |
| [S2 E14 relative noise/SNR](s2_e14_2026-12-24.md) | Read-only 5×2 s per center (2437/2400/2472 MHz), gain 40, 80 MS/s; relative noise floor & SNR contrast |
| [S3 solo + paired S2/S3](s3_solo_paired_2026-12-25.md) | S3 CH343 UART bring-up, paired E16/E17, CAP16 E11/E14, concurrent E05/E07 Wi-Fi RSSI; both restored |
| [Extended paired sweeps + E10 CSI](s2_s3_extended_2026-12-25.md) | Paired E15 gain, E12 freq, E13 rate, >=60 s E21 stability (100% CRC32; S2 `SPEC` 0 drops), passive E10 CSI (`CSI:1`/`RBCSI`, 22 manifests) |

## R2–R5 — unified S3 coexistence, kernel, DSP, `obs_v1`, and passive CSI

| Record | Evidence tier / scope |
| --- | --- |
| [R2 unified S3 coexistence proof](r2_unified_2026-12-25.md) | Minimal ESP-IDF 6.1.1 single image (`unified_r2.bin`, `8fe2b59a...`): 43/43 leases, 0 resets, 0 B drift |
| [R2 unified S3 Flipper compat](r2_unified_flipper_2026-12-25.md) | `unified_r2.bin` (`337f06f3...`, `components/flipper_compat/`): `test_unified_r2.py` **10/10 PASS**, 19/19 leases, 0 B drift |
| [Flipper + S3 bring-up & live matrix](flipper_s3_bringup_2026-12-25.md) | **23/23 live Flipper `COM5` <-> S3 Unified runs** (`session_325..347`, `60,475 B`, `0` drops/errors, `SDRSpec` `SEQ:0..19`, `SDRIQ` 4/4 CRC32 OK) |
| [Flipper + S3 endurance & R3+R4 staging](flipper_s3_endurance_2026-12-25.md) | **`session_348..369`: 22/22 pass** (180 s Walk `37` BSSIDs, 30 s `SDRSpec` `120` frames `4.00 FPS`, 20-run loop) |
| [R3 Resource Kernel + R4 Shared DSP & `obs_v1`](r3_r4_unified_2026-12-25.md) | Offline build (`unified-r4-1`, `660,400 B`, `f8ef672d...`), `radio_kernel` + `dsp` + `observation`, 20/20 tests |
| [WP4 LTE/NR feasibility & license matrix](wp4_lte_nr_feasibility_2026-12-25.md) | Offline `NoModem` (`c47d28d`) & `nrwave` memory bounds vs `unified-r4-1`, narrow C-ABI design, §8.13 license matrix |
| [R5 passive CSI, BLE probe & `cell_abi`](r5_unified_2026-12-25.md) | Offline build (`unified-r5-1`, `664,704 B`, `33f190eb...`), R5a `CSI_SUM`, R5b NimBLE `ble_hs.c:1189` finding, clean-room `fg_phy_abi.h` |
| [Flipper + S3 10-min Walk & R5 staging](flipper_s3_r5_endurance_2026-12-25.md) | **`session_370..402`: 33/33 pass** (10-min Walk `53` BSSIDs, 2×60 s `SDRSpec` `480` frames, 30-run loop) |
| [R5/R6 live S3 `COM9` validation](r5_s3_hw_validation_2026-12-25.md) | `unified-r5-1`: R3/R4/R5a live, 152 transitions `0 B` drift; plus live `b_unified_s3_r6` (`44bd4f04...`) `ULTE_PSS_SELFTEST ok=1` |

## R6–R7 — clean-room LTE/5G NR sync, MIB vectors, and CSI ramp fix

| Record | Evidence tier / scope |
| --- | --- |
| [R6 clean-room LTE PSS prototype](r6_cleanroom_pss_2026-12-25.md) | MITNC-1.0 TS 36.211 §6.11.1.1 detector (`components/cell_pss/`, `b_unified_s3_r6`, `44bd4f04...`, `+0 B` DIRAM/IRAM/`.bss`) |
| [Flipper + S3 `r6` live validation](flipper_s3_r6_live_2026-12-25.md) | **`session_403..438`: 36/36 pass on `r6`** (`CSIPSum` closed, 30-run loop, 3×60 s `720`-frame `SDRSpec`) |
| [R7 clean-room LTE SSS & NR PSS/SSS](r7_lte_sss_nr_sync_2026-12-25.md) | Offline build (`unified-r7-0`, `675,104 B`, `6924e78b...`): 504-PCI LTE SSS + 1008-PCI NR PSS/SSS + real `sdr_rx` decimation |
| [Clean-room LTE SSS & NR golden vectors](cell_nr_vectors_2026-12-25.md) | `LicenseRef-MITNC-1.0` stdlib suite (`analysis/cell_nr_vectors.py`, 7/7 tests, `--selftest` 10/10) |
| [R7 live S3 validation & CSI ramp fix](r7_s3_hw_validation_2026-12-25.md) | `0x6001cd0c` bit-level root cause & fix; **`unified-r7-3` (`9787dbdb...`) 12/12 `test_unified_r7.py` PASS (`ramp_hits: 0`)** |
| [Clean-room LTE PBCH/MIB golden vectors](lte_mib_vectors_2026-12-25.md) | `LicenseRef-MITNC-1.0` stdlib suite (`analysis/lte_mib_vectors.py`, 8/8 tests, `--selftest` 10/10, offline synthetic) |
| [Clean-room 5G NR Polar PBCH/MIB golden vectors](nr_mib_vectors_2026-12-25.md) | `LicenseRef-MITNC-1.0` stdlib suite (`analysis/nr_mib_vectors.py`, 7/7 tests, `--selftest` 7/7, exact TS 38.212 Table 5.3.1.2-1) |

## R8–R9 — BLE 5.0 4-radio OS, self-update, Lab TX, and scheduler

| Record | Evidence tier / scope |
| --- | --- |
| [R8 BLE 5.0 + multi-service builds](r8_ble_multiservice_2026-12-25.md) | `unified-r8-0` zero-patch NimBLE (`sdkconfig.defaults.ble`): non-BLE `72529d73...` + 4-service `7e2b837b...` (`813,264 B`) |
| [R8 live 4-service S3 validation & Phase A](r8_s3_hw_validation_2026-12-25.md) | Phase A (`r7-3`): 202 transitions + `UBOOTLOADER confirm=1`. Phase B (`r8_ble`): `BLE:1`, 2× `UCYCLE3`, 12/12 PASS |
| [Flipper + S3 `unified-r8-0` (`BLE:1`) live validation](flipper_s3_r8_live_2026-12-25.md) | **`session_439..481`: 43/43 PASS** (`115/115` `CSI_SUM` / `0` ramp hits, `1,320/1,320` `SDRSpec` incl. `1,200`-frame waterfall, 3-min Walk) |
| [R8-1 offline LTE PBCH/MIB firmware & `ble -start`](r8_lte_mib_fw_2026-12-25.md) | Offline `unified-r8-1` (`fg_lte_mib.c`, `BLE_SUM`): `3e1cded8...` & `_ble` `ade2b4b0...` (`+0 B` DIRAM/IRAM/`.bss`) |
| [R8-2 NR Polar PBCH/MIB firmware build](r8_nr_mib_fw_2026-12-25.md) | `unified-r8-2` (`fg_nr_mib.c`, CA-SCL `L=4`): `535323ee...` & `_ble` `786bec72...` (`821,072 B`, exact table parity) |
| [R8-1 / R8-2 live S3 validation & `BLEObs` sync](r8_2_s3_hw_validation_2026-12-25.md) | Phase A `r8-1` (15/15); Phase B **`r8-2` (`786bec72...`) 17/17 PASS**, **8/8 selftests `ok=1`**, `BLEObs` FAP `80456D1E...` |
| [Flipper `BLEObs` + 4-radio live on `r8-2`](flipper_s3_r8_2_bleobs_2026-12-25.md) | **`session_482..524`: 43/43 PASS** (`9/9` `BLEObs`, 35/35 7-action loop, `57/57` `CSI_SUM` / `0` ramp hits, `820/820` `SDRSpec`) |
| [R8-3 offline `fgcell` firmware (`CELL_SUM`/`CELL_SELFTEST`)](r8_3_fgcell_fw_2026-12-25.md) | Offline `unified-r8-3`: `12541cdc...` & `_ble` `532da4e0...` (`822,016 B`, 66/66 tests) |
| [R8-3 live `COM9` + Flipper `COM5` bridge/SD sync](r8_3_s3_hw_validation_2026-12-25.md) | **`unified-r8-3` (`532da4e0...`) 19/19 `--cell` PASS**; 5/5 MD5 SD sync w/ bridge FAP `403C63EF...`; live `COM6` bridge verified |
| [M15 Flipper→S3 self-update & 9-action 4-radio loop](flipper_s3_self_update_and_cell_2026-12-25.md) | **PROVEN zero-touch 4-wire `bridge` flash:** `app-only` `115200` `72.98 s` + **`full` `230400` `59.10 s`** (`watchdog-reset`, zero `RST` tap); **`6/6` `LTEScan`/`NRScan` + 27/27 9-action loop**; Proof 3 (`esp-flasher`) partial |
| [R9 passive scheduler simulation *(SIMULATED)*](r9_scheduler_sim_2026-12-25.md) | `"simulated": true` — NOT live RF (`analysis/radio_os_scheduler.py`, 6/6 tests): 60 s × 5 seeds (`mixed_dynamic` `+71.42%`, `lte_sparse` `+332.64%`, `uniform_control` `+2.54%`) |
| [R9 Lab TX gate & on-device `USCHED` A/B](r9_lab_tx_and_ondevice_sched_2026-12-26.md) | **Live `unified-r9-0` (`f52412d7...`) PASS:** zero-touch `45.95 s` @ `230400` flash, **100% fail-closed Lab TX gate**, **12/12 `USCHED` A/B** (`0` ramp hits, `0 B` drift), **7/7 native Flipper actions** (`session_563..569`); `USCHED_SELFTEST` `edf=0` fixture bug & `r7` Lab `12/14` documented |
| [R9 sim-vs-silicon A/B analysis](r9_sim_vs_silicon_ab_2026-12-26.md) | `r9-0` `rr`/`edf` match replay within `1.3–2.7%` dwell & caught `ucb` thrashing; **`§4 r9-1 addendum`**: `4service` `ucb` **`18.13% -> 94.33%`** (`Δ vs sim -0.07%`), `6service` `ucb` **`96.00%`**, `USCHED_SELFTEST ok=1` |
| [R9-1 consistent FW & native Lab TX proof](r9_1_consistent_fw_validation_2026-12-26.md) | **100% GREEN `unified-r9-1` (`1a4dbcfb...`) + matched FAP (`EC3654F5...`, `manifest.json` 6/6 MD5):** zero-touch `47.68 s` @ `230400` flash, **`test_unified_r9.py` 11/11**, **`test_unified_r7.py --cell --lab-tx` 14/14**, **5/5 native Lab TX (`LabArm`→`ActScan` `22` APs→`LabDisarm`)**, **5/5 native RX** |
| [R9-2 E2E OFDM MIB & 10-min R8 soak](r9_2_e2e_mib_and_r8_soak_2026-12-26.md) | **`unified-r9-2` (`b56e06f6...`, `858,800 B`):** live **`ULTE_E2E_SELFTEST ok=1` (`80.9 ms`)** & **`UNR_E2E_SELFTEST ok=1` (`72.8 ms`)**, 9-ch LTE/NR `UCELL_SWEEP`, disarmed `join` `TX_DISARMED`, **`r9` 14/14**, **`r7` 14/14**, **10-min soak (`605.87 s`, `15` cycles, `0 B` delta, `0` ramp/guard/cmd fails; 11/12 — `heap_int_min=26,244 B` transient watermark)** |
| [R9-3 clean-room SDR DAC TX & two-board proof](r9_3_sdr_tx_trials_2026-12-26.md) | **`unified-r9-3` Lab (`6d681bca...`, `auto_tx=1`) & Field (`a2051638...`, `auto_tx=0`) + `SDRTx` FAP (`493659A4...`):** `1842–2700 MHz` (`4G/5G` HW-rejected), 5/5 rejects, 5/5 `2437 MHz gain=0` waveforms, **two-board S3→S2 `COM11`** (`11/11` `SPEC`, `186/186` `CAP16`), **`r9` 14/14**, **`r7` 14/14**, **5/5 native `SDRTx`**; minor follow-ups: `sdr_tx_selftest()` restore & `_s2_spec_peak()` (`10/11`) |
| [R9-4 P0 RAM headroom, `auto_arm`, OTA loopback & `N=5` A/B](r9_4_p0_ram_ota_and_ab_stats_2026-12-26.md) | **`unified-r9-4` Lab (`a675c273...`, `auto_tx=1`) & Field (`604f22cc...`, `auto_tx=0`) + `R9Sched`/`SDRTx` FAP (`CE5FD66D...`):** 10-min soak (`608.57 s`, `15` cycles, `0 B` delta, **`heap_int_min=59,960 B`**, `+33,716 B` vs `r9-2`, `40 B` shy of `60,000 B`), **`AUTO_ARM_PRESERVED: True`**, concurrent `2472 MHz` S3→S2 CW (`+21/+51/+47` codes), *2.4 GHz ISM bench two-board RF loopback* (`8/8` CRC32; `lte_cell` `2/4` PSS, `0/4` `PCI=149`; `nr_ssb` `0/4`), **`N=5` R9 A/B (`15/15`, `EDF` `1.0` vs `RR` `6.0` misses `p=0.0625`, `UCB` `92.8%` med duty)**, **`r9` 14/14**, **`r7` 14/14**, **6/6 native actions (`session_590..595`)** |
| [M23 `unified-rc1-0` 3 profiles, low-power TX, BLE GATT & `12/12` soak](rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md) | **`public_unified` (`910,416 B`, `8c7a2eb7...`, boots `DISARMED`), `rx_only` (`804,448 B`, `d373139f...`, `0` TX symbols), `private_lab` (`911,968 B`, `b69fd146...`):** **10-min soak `12/12 PASSED`** (`608.886 s`, `15` cycles, `0 B` delta `126,396 -> 126,396`, **`heap_int_min=61,312 B >= 60,000 B`**), **`10/10` S3 TX checks** (`UTX_POWER` `2.0 dBm`/`-9 dBm`, `sdr_calibrated=0`, `UBLE_GATT_SELFTEST`/`SRV`, `UBLE_ADV`, `UWIFI_AP ch=11`, `UESPNOW 5/5`, `USDR_TX` `build_disabled`), **`r9` 14/14**, **`r7` 14/14**, **8/8 native Flipper (`session_596..603`, `0` drops/perr)** |
| [M24 `unified-rc1-1` exact-CI live hardware & CI `52178448469` qualification](rc1_1_live_qualification_2026-12-27.md) | **`283c3b9`, CI `52178448469` 6/6 GREEN (`362` tests, `vendor/` uninitialized):** exact CI `public_unified` (`995,024 B`, `482bf3c6...`) + `rx_only` (`806,688 B`, `b0a043c3...`) + `public_release` FAP (`157,856 B`, `5da073b9...`) hardware-qualified on **unbroken `29.0 min` boot `091f2e20`** (`0` reboots/panics): single-invocation **`12/12` TX + OTA BLE GATT `3/3` CRC32 (`22.88 s`)**, **`r7` 14/14**, **`r9` 14/14**, CI-FAP **`39,128 B` idle heap + `6/6`** (+ `18/18` v2 & 7 sanitized UI screenshots), **10-min passive `18/18` + 10-min mixed `22/22`** (`60,088 B` floor, `0 B` delta, `PASS_SMOKE_ONLY`); RC6 offline backup + 0-leak dry-run, RC7 SBOM refreshed to `283c3b9`, private draft staged; 60-min soaks, RF cal, Wi-Fi/ESP-NOW peers, blank install, live history rewrite & RC7 G1/G2 sign-off open |
| [RC5 / RC8 clean-environment onboarding rehearsal](rc5_onboarding_rehearsal_2026-12-28.md) | **Host-side PASS (`bd571e8`, CI `52186559618` `6/6` GREEN on `78dced9`):** isolated clean-host rehearsal of exact 8 CI `52178448469` assets + `git archive` (`0` `vendor/`, `0` private files), verbatim PowerShell `Get-FileHash` (`7/7`, `3/3`, `3/3`), `esptool image-info` / `gen_esp32part.py` / FAP `.fapmeta` (`f7`, API `87.1`, `0` intrusive strings), verbatim example ZIP repro (`3,733 B` LF), `0` privacy leaks; physical blank-second-board USB flash/recovery pending |
| [M25 `unified-rc1-1` final qualification, 53.6-min hang RCA & RC5/RC6/RC7 closeout](rc1_1_final_qualification_2026-12-28.md) | **Frozen CI `52178448469` (`283c3b9`, zero FW/FAP edits):** Phase 1 Wi-Fi STA `9/10` (`5/5` UDP, `4/5` TCP, `27/27` CRC32, `0` err, Trial 10 transient TCP timeout fail-closed), Phase 2A BLE Server **`10/10`** (`10/10` unauth `ATT 0x05`, `30` W/`60` R/`30` N, `0` CRC err, RTT `56.5–241.0 ms`), Phase 2B BLE Client `BLOCKED_NO_BLE_PERIPHERAL_PEER` (WinRT RPA), Phase 3 Flipper `12/12` + interactive `LabArm→BLEAdv→STOP(201.9 ms)→LabDisarm` + `12/12` adverse recovery (`0` drops/errors/reboots); **Phase 4A 60-min passive `FAIL`** (`53.51 min` / `3,210.604 s` S3 uptime, `2,720/2,720` cmds OK, `80,428 B` floor, `0 B` drift, then silent hang at `seq=2721` `USCHED`, `129` unanswered; TWDT/NimBLE VHCI RCA documented; fail-closed grader fixed `265380b`); Phase 4B & 5 `BLOCKED_S3_HUNG_NEEDS_PHYSICAL_RST`; RC6 `13,679`-file backup/restore + `78dced9` dry-run (`8d07cc3`) & RC7 forensic dossier (`NoModem/components/esp_sdr` verified `GPL-3.0-or-later`, `ed7890e`) merged — RC6/RC7 `NO-GO`, repo `PRIVATE` |
| [M26 `unified-rc1-2` live hardware qualification (60-min passive & mixed, Wi-Fi STA 10/10, `rx_only` + rollback)](rc1_2_live_qualification_2026-12-28.md) | **Exact CI `52259810259` (`68c1bd6`, 6/6 GREEN, `406/406` tests, `Gate G5: CLEAR`, `17/17` CI `SHA256SUMS.txt`):** `public_unified` (`1,007,440 B`, `f0b3f9f6...`), `rx_only` (`813,840 B`, `dac6954a...`), `public_release` FAP (`157,860 B`, `3e175ff9...`). **Phase 3A strict 60-min PASSIVE `PASSIVE_60MIN_QUALIFIED` (`24/24`):** `3,613.356 s` S3 uptime, `1,231` transitions, `3,091/3,091` cmds, `80,380 B` floor, `0 B` delta; **Phase 3B strict 60-min MIXED `--ble-peer` `MIXED_60MIN_QUALIFIED` (`28/28`):** `3,609.633 s` S3 uptime, `1,049` transitions, `149/150` real BLE peer passes, `2,711/2,711` cmds, `75,584 B` floor, `0 B` delta. Phase 2A `14/15` (`UFAULT_SELFTEST ok=1`; host WinRT race fixed post-run), Phase 2B Wi-Fi STA **`10/10`** (`5/5` UDP + `5/5` TCP, `30/30` CRC32, `75,468 B` floor), Phase 2C BLE Server `9/10` (`27` W/`27` R/`27` N, `75,176 B` floor), Phase 2D BLE Client `0/1` (`discovered=1, connected=1`, Win11 WinRT `auth_reject`), Phase 2E R7/R9 `14/14` + `11/11` CI-FAP (`idle_before=142,632 B`, `running_csipsum=39,432 B`, `idle_after=25,816 B`), Phase 4 live `rx_only` **`6/6`** + Flipper `LabStat` `PROFILE:rx_only` + verified `3/3` rollback (`boot_id=802dfb84`). Calibrated RF instrument, non-Win32 BLE Client peer, SoftAP/ESP-NOW peers, S2 `COM11` replug, physical blank-board install & RC6/RC7/RC9 owner sign-offs open; repo `PRIVATE` |
| [`develop` (`v1.0.0-alpha.2` candidate) live Walk/IQ/LTE/BLE qualification](develop_alpha2_walk_iq_qual_2026-12-28.md) | **CI `52365150436` (`7c08738`) + CI `52373586097` (`2d1312a`, `6/6` GREEN):** S3 `public_unified` (`1,014,080 B`, `a8fde76b...`) + `public_release` FAP (`156,528 B`, `aa80a5d8...`). **Stage 2:** `8/8` paired `USTRESS`->`StressSink` `complete` (`2/5/8/10 kB/s`, off/on `COM6` stream, `0` drops, `0` gaps, `0` CRC err, peak `138/4096 B`) + live Walk HUD (`1/11`, `Last:#701 SD:59746MB`, `MK:0/1/2 DRP:0 [Up:MK]`, `2` button MARKs, manifest verified, `0` drops). **Stage 3:** `USDR_CAP` `2048/4096/16380` (`32,760 B`, `100%` CRC32, `pll_in_window=1`, `0 B` steady-state leak, `heap_int_min=124,756 B`). **Stage 4:** `9/9` RX-only EU Band 1/7 + `2437 MHz` control (`100%` CRC32, DC-offset removal added, honest `no_indoor_decode`). **Stage 1:** canonical `10/10` BLE GATT Server PASS (`-9 dBm`, `30/30/30` W/R/N, `0` CRC err, `heap_int_min=79,904 B`), `10/10` admitted Flipper actions (`0` drops), `5/5` excluded actions fail-closed (`0` logs), `app_open_idle=37,648 B`, `UFAULT_SELFTEST ok=1` |
| [Sprint 3 ESP32-S3 Native USB (`COM12`, `303A:1001`) live qualification](sprint3_native_usb_s3_qual_2026-12-29.md) | **CI `52609916952` (`576a926`, `6/6` GREEN, `9/9` `SHA256SUMS.txt`):** exact CI S3 `public_unified` (`1,020,848 B`, `f984be91...`) flashed `3/3` via `COM12` (`9.5 s`), unbroken `1,193.5 s` boot (`boot_id=2937d1cb`, `65/65` leases/cleanups, `0` faults/reboots, `UFAULT_SELFTEST ok=1`, `heap_int_min=76,872 B`). **H3/H6:** `100/100` bursts (`3,276,000 B`) CRC32 PASS in `9.118 s` (`359.31 KB/s`, `10.97` bursts/s, `eta_capture=0.011252`, `gap_us` med `91,054 us`, `0` gaps, `0 B` steady-state heap delta, `DiscontinuousBurstError` guard verified; host `usbser.sys` RX stall fixed in `tools/s3_iq_capture.py`). **H4/H5:** mid-burst `STOP` abort + abrupt `COM12` close self-recovery to `IDLE` (`rf_uncertain=0`, same `boot_id`, follow-up CRC32 PASS). **Observatory/UI/WP6:** live `eu_band1`/`eu_band7`/`ism_24` sweeps (`0` fail, `40 MHz` spurs filtered, exact `--source replay` parity), `4×100` Band 1/7 WP3 decodes (`0/465` LTE & `0/465` NR false alarms, honest `no_indoor_decode`), 6-tab live UI `200 OK` + `403` traversal, and measured S3 Wi-Fi/BLE/SDR timing calibration in WP6 replay; CH343 `1 Mbaud` H1/H2, Flipper reconnect, outdoor LTE, walks & 60-min soak open |

## Post-alpha.1 offline benchmarks and replays (`develop`, Stages 3–6)

| Record | Evidence tier / scope |
| --- | --- |
| [Stage 3/4 Space Observatory clean-room benchmark *(OFFLINE SYNTHETIC)*](space_observatory_cleanroom_benchmark_2026-12-28.md) | Offline synthetic host DSP and wide-CFO LTE/NR benchmark comparing clean-room `analysis/sdr_signal_analysis.py` against pinned Space Observatory reference vectors (`LicenseRef-MITNC-1.0`, zero GPL copy); NOT live RF evidence |
| [Cellular decoder blind-phase, multipath & 900-burst negative-control benchmark *(OFFLINE SYNTHETIC)*](cellular_blind_phase_multipath_benchmark_2026-12-29.md) | Offline synthetic (`analysis/cellular_decoder_stress.py`, `tools/run_cellular_stress_suite.py`, seed `20261229`): **`0/900`** pooled LTE/NR PSS/PCI/MIB false alarms (`95%` Clopper-Pearson upper `0.3323%`; `0/300` per class `0.9936% < 1.0%`), `100.0%` conditional in-window vs `22.0%/7.6%/4.4%/4.0%` single-burst blind-phase rates, 1/2/4-TX CRS+SFBC PBCH `100.0%` at `10 dB` EVA, `95.0%` LTE / `100.0%` NR MIB under EVA + `20–55` LSB DC + spurs; NOT live RF evidence |
| [Sky ephemeris Kepler+J2 vs clean-room SGP4 validation *(OFFLINE ASTRODYNAMICS)*](sky_ephemeris_sgp4_validation_2026-12-29.md) | Offline astrodynamics validation (`analysis/sky_ephemeris.py --validate-sgp4`, Marseille `43.2965 N, 5.3698 E`, TLE ages `0/24/72 h`, 4 LEO orbits): clean-room MITNC near-Earth SGP4 (`Hoots & Roehrich 1980` / `Vallado 2006`) passes 4/4 physics invariants (`4.163e-9 km` two-body, `0.0187 m/s` `dr/dt`, `1.44e-5` energy / `3.74e-6` `h_z`, `+15.575 km` `72 h` `B*` drag); quantifies baseline `kepler_j2` Kozai `n_0` double-counting (`179.38 s` TCA / `1,424.27 Hz` RMS @ `137 MHz` on NOAA-19, `16.52 s` / `2,679.01 Hz` RMS @ `1997 MHz` on `540 km` LEO D2C) and pure `B*` drag (`3.26 s` / `512.02 Hz` RMS @ `1997 MHz`); NOT live satellite reception |
| [Multi-protocol autonomous scheduler offline replay *(SIMULATED / OFFLINE)*](multiprotocol_scheduler_offline_replay_2026-12-29.md) | Offline simulated replay (`analysis/multiprotocol_scheduler.py`, `tools/run_multiprotocol_replay.py`, `N=20` paired `120 s` traces × 5 regimes + `examples/rc1_sample_session` Walk adapter, `--calibration-json` provenance hook): `UCB` gains `+0.191 / +0.287 / +0.308` info/s over `FixedScan`; deadline- and fairness-constrained `ucb_fair` cuts misses to `0.26% / 1.49% / 6.86%` (Jain `0.712–0.859`); root-cause audit of `uniform_control` and matched-overhead symmetric negative control (`uniform_matched_overhead`: `UCB` `-0.0062`, `ucb_fair` `-0.0055`, 95% CIs crossing `0`, `0.00%` misses) separate switching-overhead batching from signal-density gain; `invalid_data` isolated from `no_signal`; NOT live RF field superiority |

## Figure reports & manifest schema

| Record | Evidence tier / scope |
| --- | --- |
| [Reports index](reports/README.md) | Entry point for reproducible SVG figure bundles |
| [First-round S2 figures](reports/s2_first_round_2026-12-24/README.md) | 9 dependency-free SVG figures + JSON sidecars; reproducible via `analysis/make_s2_first_round_report.py` |
| [Paired S2/S3 figures](reports/paired_s2_s3_2026-12-25/README.md) | 9 paired SVG figures + comparison JSONs; reproducible via `analysis/make_paired_s2_s3_report.py` |
| [RF benchmark manifest format](rf_benchmark/README.md) | Manifest schema and index of committed measurement folders |

Current acceptance is summarized by the [validation matrix](../../docs/flippergotchi_validation_matrix.md).
New run results belong alongside these evidence files, with exact firmware/SDK/hash,
board, transport and reference configuration, uncertainty, failed runs and artifact
availability. Raw data and credentials stay outside Git.
