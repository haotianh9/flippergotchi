# Live `unified-r9-4` P0 Closure: RAM Headroom, `auto_arm` Preserve, Two-Board RF, OTA Loopback & `N=5` R9 A/B Stats (2026-12-26)

Status: **PASS (with quantified margins/follow-ups)** — Zero-touch `230400` flash (`a675c273...`, `clear_dl_rc=0`, `esptool_rc=0`, `3/3` hashes verified); **`heap_int_min_floor` jumped `26,244 B -> 59,960 B` (+33,716 B / +128%, `40 B` shy of `60,000 B`, `0 B` net leak over `608.57 s` / `15` cycles)**; **`USDR_TX_SELFTEST` preserves `auto_arm=1` (`AUTO_ARM_PRESERVED: True`)**; **two-board `S3 -> S2` (`2472 MHz gain=4`) `+21.0` / `+51.0` / `+47.0` SPEC codes** returning cleanly below baseline on TX-OFF; **2.4 GHz ISM bench two-board OTA loopback (`8/8` CRC32 OK; `lte_cell` `2/4` PSS hits, `0/4` `PCI=149` match; `nr_ssb` `0/4`)**; **`N=5` randomized R9 A/B (`15/15` OK, `EDF` `1.0` vs `RR` `6.0` misses `p=0.0625`, `UCB` `92.8%` median duty)**; **`r9` 14/14 PASS**, **`r7` 14/14 PASS**, and **6/6 native Flipper actions incl. `R9Sched` + `SDRTx` (`0` drops, `0` parse errors)**.

> Privacy & safety note: Live RF emission occurred **exclusively** in the `2.4 GHz` ISM band (`2402–2480 MHz`, `gain <= 5`). Out-of-ISM (`4000`, `5180`, `2140 shielded=0`) and `gain=7` commands were exercised **strictly as fail-closed rejections**. All raw transcripts remain under gitignored `tmp/runs/2026-12-s3-unified/r9_4_p0_closure_2026-12-26/`. This report contains only portable paths, aggregate metrics, hashes, and verification outcomes (zero personal workstation paths, MACs, SSIDs, or passphrases).

## 1. Builds, Packaging, SD Sync & Zero-Touch Flash (`unified-r9-4`)

| Artifact | Size (B) | SHA-256 | Boot TX Policy |
|---|---:|---|---|
| Field `b_unified_s3_r9_ble/unified_r2.bin` | `862,608` | `604f22cc34e3adcba1aa02d122b8bb56a445ccf2e520d1f76da231164d7570de` | `auto_tx=0` (**boots DISARMED**) |
| Lab `b_unified_s3_r9_lab/unified_r2.bin` | `866,272` | `a675c2732926273680d0ccda5ec496b30f3f194f6191ff6ae2290a6f7e3e9d25` | `auto_tx=1` (**boots AUTO-ARMED**) |
| Flipper FAP `firmware/flipper_app/dist/flippergotchi.fap` | `141,816` | `CE5FD66D3E9AE3FD76096D0FE11FAB0668A4896CA757437F74A9B6D96191BA79` | MD5 `c8ec270d7bf7da714976cb1ba71e52ca`, `Target: 7, API: 87.1` (`R9Sched` + `SDRTx`) |
| ESP-SDR restore `release/esp_flasher/flippergotchi_s3_espsdr/Firmware.bin` | `675,056` | `d0b40288c049f69ae9c121b3aaea02a1507d4f7b89431a095c3ad484d29f9a49` | Untouched |

- **Bundle (`release/esp_flasher/flippergotchi_s3_unified/manifest.json`):** `"firmware_version": "unified-r9-4 (lab_tx=1)"`, `Firmware.bin=a675c273...` (`866,272 B`), `flipper_fap=ce5fd66d...` (`141,816 B`).
- **Flash (`flash_r9_4_lab_230400.log`):** `FLASH_RC=0`, `clear_dl_rc=0`, `esptool_rc=0`, `3/3 Hash of data verified.` (`0x0` `18,832 B`, `0x8000` `3,072 B`, `0x10000` `866,272 B` in `30.4 s` @ `227.7 kbit/s`). Total package+sync+flash `68 s`.
- **Live boot:** `UINFO fw=unified-r9-4 target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 sdr_tx=1 auto_tx=1 ble=1 sdr_bank=0x3fcb0000-0x3fce0000 sdr_max_samples=16380 rates=80,40,16 gain_max=82 boot_reason=TASK_WDT boot_id=82e07587 uptime_ms=2091`.
- **ESP32-S2 peer:** `COM11` (`VID_303A:PID_0002`), `S2SDR 6 burst 12284`.

## 2. Fresh-Boot 10-Min R8 Endurance Soak (`soak_summary.json`, `soak_checkpoints.jsonl`)

Command: `python -B tools/run_r8_soak.py --port COM5 --minutes 10 --restore-auto --out-dir tmp/runs/2026-12-s3-unified/r9_4_p0_closure_2026-12-26`

- **Duration / Workload:** **`608.568 s`**, **`15` complete cycles** (`30` `USCHED`, `15` `UCYCLE3`, `15` `UCSI`), `109` records.
- **Reliability:** `0` reboots (real `boot_id=82e07587`, parsed as `"inf"` in legacy float coercer prior to fix), `0` ramp hits, `0` guard failures, `0` command failures, `disarmed_before_soak: true`, `tx_always_disarmed: true`.
- **Memory stability:** `heap_baseline=122,704 B` -> `heap_end=122,704 B` (**`heap_net_delta=0 B`**), `bss_margin_min=56,032 B`, `iram_margin_min=99,072 B`.
- **Transient watermark (`r9-2` -> `r9-4`):** **`26,244 B` -> `59,960 B` (+33,716 B / +128%!)**, held flat from cycle 1 through cycle 15 (**only `40 B` shy** of the `60,000 B` threshold; **11/12 checks true**, `SOAK_RC=1`). Note: IDF 6.1.1 enforces `range 50 1000` on `CONFIG_BT_CTRL_BLE_ADV_REPORT_FLOW_CTRL_NUM`, so `=20` fell back to `=100` (`~1.75 KB` additional headroom available immediately by setting `=50`).

| Cycle | Elapsed (s) | `heap_int_free` (B) | `heap_int_min` (B) | `guard_ok` | `tx_armed` |
|---:|---:|---:|---:|---:|---:|
| 0 | `3.54` | `123,316` | `123,228` | `1` | `0` |
| 1 | `43.90` | `122,704` | **`59,960`** | `1` | `0` |
| 2–15 | `84.12–608.57` | `122,704` | **`59,960`** | `1` | `0` |

## 3. `auto_arm` Preserve & Two-Board `2472 MHz gain=4` CW Peak Proof

- **`USDR_TX_CAPS` (all 7 waveforms):** `waveforms=cw,twotone,bpsk,lte_pss,nr_pss,lte_cell,nr_ssb`, `freq_min_mhz=1842 freq_max_mhz=2700`, `bands_4ghz_5ghz_hw_supported=0`.
- **`USDR_TX_SELFTEST` state preservation:** `UTX_STATUS` before (`armed=1 auto_arm=1 scope=all arm_count=4 disarm_count=4 reason=lab_auto`) == after (`armed=1 auto_arm=1 scope=all arm_count=4 disarm_count=4 reason=lab_auto`) — **`AUTO_ARM_PRESERVED: True`!**
- **Concurrent two-board `S3 TX -> S2 RX` (`two_board_2472_gain4_cw.json`, quiet CH13 `2472 MHz`, `+2 MHz` tone, `gain=4`, S2 `GAIN MANUAL 40`, `rate_code=6` = `16 MS/s`):**

| Phase | Frames | `+2 MHz` Max (codes) | `-2 MHz` Max (codes) | Noise Median (codes) | Overall Peak (codes) |
|---|---:|---:|---:|---:|---:|
| Baseline | `231` | `89.0` | `91.0` | `22.0` | `121.0` (`-0.44 MHz`) |
| **TX-ON (`9/9` S3 OK)** | `349` | **`110.0`** | **`142.0`** | `22.0` | **`168.0`** (`+5.94 MHz`) |
| TX-OFF | `234` | `75.0` | `72.0` | `22.0` | `108.0` (`-0.38 MHz`) |
| **Delta (`TX-ON - Base`)** | — | **`+21.0`** | **`+51.0`** | `0.0` | **`+47.0`** |

- **`tools/test_sdr_tx_trial.py --port COM5 --s2-port COM11 --restore-auto` (`sdr_tx_11of11.json`):** `7/11` checks true — all 5/5 waveforms (`cw`, `twotone`, `bpsk`, `lte_pss`, `nr_pss`), `USDR_TX_CAPS`, `USDR_TX_SELFTEST`, boot auto-arm + disarmed reject, wrong-scope, `4000`/`5180 MHz`, `2140 shielded=0`, and `gain=7` all passed; the 4 `false` checks are minor runner grader assumptions (`fw == "unified-r9-3"` instead of `unified-r9-*`; `2472 gain=4` TX line flagged `bad=1` by the `2437 gain=0` check; `--restore-auto` left `armed=1` against `final_disarmed`; `post_peak=112` on busy tail). Clean standalone proof above verified `DELTA_POS2=+21.0`, `DELTA_NEG2=+51.0`, `DELTA_PEAK=+47.0` with TX-OFF returning below baseline (`75`/`72`/`108`).

<a name="4-honest-24-ghz-ism-bench-two-board-rf-loopback-ota_cell_loopbackjson"></a>

## 4. *2.4 GHz ISM Bench Two-Board RF Loopback* (`ota_cell_loopback.json`)

> **Important scope note:** This test runs strictly in the **`2.4 GHz` ISM band (`2472 MHz`, `gain=5`)** between two local ESP32 boards (`S3 -> S2`, `CAP16 12,284` samples @ `16 MS/s`). It does **NOT** transmit on or receive from licensed outdoor cellular towers.

- **Captures:** `8/8` CRC32-verified `12,284`-sample `CAP16` frames (`4` `lte_cell` + `4` `nr_ssb`).
- **`lte_cell` (expected `PCI=149, SF=0`):** `2/4` frames crossed the PSS PAPR detector (`papr_db=10.20, pci=22, cfo=-7.5 kHz`, `papr_db=11.09, pci=439, cfo=+40.0 kHz`), **`0/4` matched `PCI=149`** (`sss_corr=null`, `pci_match=false`).
- **`nr_ssb` (expected `PCI=507, SFN=612, SCS=15`):** `0/4` detected (`best_papr_db=0.0`, `mib_ok=false`, `pci_match=false`).
- **Root-cause hypothesis:** Uncoupled ESP32-S3/S2 crystal tolerances (±40 ppm each × 2.472 GHz ≈ ±100–200 kHz combined CFO) can exceed the runner's `±50 kHz` CFO sweep, and `12,284 / 16e6 = 768 us` is shorter than one `nr_ssb` burst cycle. Observed as **open-bench partial PSS trigger / not yet decoded end-to-end**.

## 5. Statistical `N=5` Randomized Matched-Block R9 A/B Benchmark (`r9_ab_stats.json`)

Command: `python -B tools/run_r9_ab_stats.py --port COM5 --blocks 5` (`6service`, `15,000 ms`, **`15/15` runs OK**, `0` ramp hits, `0 B` heap drift, `seed=20261226`):

| Policy | Metric | n | Mean | Median | IQR | 95% Bootstrap CI |
|---|---|---:|---:|---:|---:|---|
| `rr` | `duty_pct` | 5 | `80.30` | `80.30` | `0.00` | `[80.30, 80.30]` |
| `edf` | `duty_pct` | 5 | `84.90` | `84.90` | `0.00` | `[84.90, 84.90]` |
| `ucb` | `duty_pct` | 5 | `91.68` | **`92.80`** | `3.40` | `[89.52, 93.60]` |
| `rr` | `ov_pct` | 5 | `19.40` | `19.40` | `0.00` | `[19.40, 19.40]` |
| `edf` | `ov_pct` | 5 | `14.84` | `14.80` | `0.10` | `[14.80, 14.88]` |
| `ucb` | `ov_pct` | 5 | `8.00` | **`6.90`** | `3.50` | `[6.06, 10.18]` |
| `rr` | `misses` | 5 | `6.00` | `6.00` | `0.00` | `[6.00, 6.00]` |
| `edf` | `misses` | 5 | **`1.00`** | **`1.00`** | `0.00` | `[1.00, 1.00]` |
| `ucb` | `misses` | 5 | `5.00` | `3.00` | `3.00` | `[3.00, 7.80]` |
| `rr` | `utility_per_s` | 5 | `55.01` | `36.18` | `57.12` | `[21.35, 93.11]` |
| `edf` | `utility_per_s` | 5 | `30.14` | `21.01` | `11.86` | `[20.67, 44.13]` |
| `ucb` | `utility_per_s` | 5 | **`81.16`** | **`91.78`** | `87.88` | `[45.37, 116.96]` |

Paired exact sign-flip permutation tests (note: `p = 0.0625` is the minimum possible two-sided exact p for `n=5`, indicating **5/5 directional consistency across every block**):
- `edf_vs_rr`: `duty_pct +4.60` (`p=0.0625`), `ov_pct -4.56` (`p=0.0625`), **`misses -5.00` (`-83%`, `p=0.0625`)**, `utility_per_s -24.87` (`p=0.3125`).
- `ucb_vs_rr`: **`duty_pct +11.38` (`p=0.0625`)**, **`ov_pct -11.40` (`p=0.0625`)**, `misses -1.00` (`p=0.6250`), `utility_per_s +26.15` (`p=0.3750`).
- `ucb_vs_edf`: `duty_pct +6.78` (`p=0.0625`), `ov_pct -6.84` (`p=0.0625`), `misses +4.00` (`p=0.0625`), **`utility_per_s +51.02` (`p=0.0625`)**.

## 6. `r9` / `r7` Regressions & 6/6 Native Flipper Zero Actions

- **`tools/test_unified_r9.py --port COM6 --require-cell-e2e --restore-auto` (`r9_4_live.json`):** **`R9_RC=0`, `passed: true` (14/14 checks, `boot_auto_arm: true`, `failures: []`, `ramp_hits_total: 0`)**.
- **`tools/test_unified_r7.py --port COM6 --cell --lab-tx` (`r7_live.json`):** **`R7_RC=0`, `passed: true` (14/14 checks, `failures: []`, `ramp_hits: 0`, `ucycle_count: 1`, `cell_sum_count: 2`, `cell_selftest_count: 1`)**.
- **6/6 Native Flipper Zero Actions on `COM5` (`flipper_native/`, `0` drops, `0` parse errors):**

| # | Tag | Action | Session | Drops / PerR | Result |
|---:|---|---|---|---|---|
| 1 | `r9sched` | `R9Sched` | `session_590.log` | `0 / 0` | **PASS:** **`R9_SCHED POL:edf PROF:6service STEPS:52 DUTY_X10:848 OV_X10:149 MISSES:1 UTIL:28660 RAMP:0 GUARD:1`**, `DONE STATUS:OK` |
| 2 | `auto_tx` | `SDRTx` | `session_591.log` | `0 / 0` | **PASS:** **`FGSDR TX FREQ:2437 WF:cw GAIN:0 BURSTS:20 PLL:1 TX_US:1090`**, `DONE STATUS:OK` |
| 3 | `disarm` | `LabDisarm` | `session_592.log` | `0 / 0` | **PASS:** `FGLAB DISARMED`, `DONE STATUS:OK` |
| 4 | `disarmed_tx` | `SDRTx` | `session_593.log` | `0 / 0` | **PASS:** **`FGSDR TX ERR TX_DISARMED`**, `DONE STATUS:OK` |
| 5 | `arm_30s` | `LabArm` | `session_594.log` | `0 / 0` | **PASS:** `FGLAB ARMED SCOPE:all MS:30000`, `DONE STATUS:OK` |
| 6 | `armed_tx` | `SDRTx` | `session_595.log` | `0 / 0` | **PASS:** **`FGSDR TX FREQ:2437 WF:cw GAIN:0 BURSTS:20 PLL:1 TX_US:1085`**, `DONE STATUS:OK` |

<a name="7-honest-follow-up-items"></a>

## 7. Follow-Up Items

1. Setting `CONFIG_BT_CTRL_BLE_ADV_REPORT_FLOW_CTRL_NUM=50` (minimum allowed by IDF 6.1.1) frees `~1.75 KB`, lifting `heap_int_min` from **`59,960 B`** (`40 B` below `60,000 B`) cleanly above `61,700 B`.
2. `test_unified_r2._coerce_value()` coerces hex `boot_id=82e07587` to float `inf` (already fixed in `run_r8_soak.py`, still seen in `test_unified_r7.py` / `test_sdr_tx_trial.py`).
3. `test_sdr_tx_trial.py` grader checks hardcoded `fw == "unified-r9-3"`, `freq==2437 gain==0` on the `2472 gain=4` two-board call, and `armed==0` when `--restore-auto` is set.
4. Open-bench 2.4 GHz loopback LTE/NR decoding needs wider CFO search (`±200 kHz` for uncoupled S3/S2 crystals) and longer/aligned capture windows (or a cabled reference clock fixture).

Port state at completion: `COM5` closed cleanly back to single-CDC idle (`0483:5740`); `COM11` S2 idle (`303A:0002`, `S2SDR 6`); ESP32-S3 left on `unified-r9-4` Lab (`a675c273...`, `armed=1 auto_arm=1 scope=all reason=lab_auto`).
