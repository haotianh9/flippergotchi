# Unified ESP32-S3 Radio OS (`firmware/esp32_firmware/unified/`)

Single-image **ESP-IDF 6.1.1** runtime combining passive Wi-Fi/CSI, raw-IQ RX SDR, BLE 5.0 observer, clean-room LTE/5G NR sync & MIB decoders, shared DSP/observation ring, and Flipper Zero compatibility over UART0 (`115200` baud) with automatic resource arbitration and **no routine reboot or firmware switching**.

- **Current deployed baseline (`fw=unified-r9-4` Lab, `auto_tx=1`):** `C:\fg\b_unified_s3_r9_lab` — **`866,272 B`**, SHA-256 `a675c2732926273680d0ccda5ec496b30f3f194f6191ff6ae2290a6f7e3e9d25`, `_bss_end` margin `56,032 B`, `_iram_end` margin `99,072 B`, `no_tx: PASS [LAB+SDR_TX]`. **Live M22:** zero-touch `230400` flash (`manifest.json` `unified-r9-4` w/ FAP `CE5FD66D...`, `141,816 B`, `R9Sched` + `SDRTx`), fresh-boot 10-min soak (`608.57 s`, `15` cycles, `0 B` delta, **`heap_int_min=59,960 B`**, `+33,716 B` vs `r9-2` `26,244 B`, `40 B` shy of `60,000 B`), **`AUTO_ARM_PRESERVED: True`**, concurrent `2472 MHz gain=4` S3→S2 CW (`+21/+51/+47` SPEC codes), honest *2.4 GHz ISM bench two-board RF loopback* (`8/8` CRC32; `lte_cell` `2/4` PSS, `0/4` `PCI=149`; `nr_ssb` `0/4`), **`N=5` R9 A/B (`15/15` OK, `EDF` `1.0` vs `RR` `6.0` misses `p=0.0625`, `UCB` `92.8%` med duty)**, **`r9` 14/14**, **`r7` 14/14**, **6/6 native actions (`session_590..595`)** ([M22 report](../../../experiments/sdr_integration/r9_4_p0_ram_ota_and_ab_stats_2026-12-26.md), [M21 report](../../../experiments/sdr_integration/r9_3_sdr_tx_trials_2026-12-26.md)). Follow-ups: set `CONFIG_BT_CTRL_BLE_ADV_REPORT_FLOW_CTRL_NUM=50` (IDF 6.1.1 min; current `=20` fell back to `=100`), `boot_id` coercer in legacy graders, `test_sdr_tx_trial.py` `7/11` assumptions, ±200 kHz loopback CFO sweep.
- **Field explicit-arm sibling (`BLE:1`, `auto_tx=0`, boots `DISARMED`):** `C:\fg\b_unified_s3_r9_ble` — **`862,608 B`**, SHA-256 `604f22cc34e3adcba1aa02d122b8bb56a445ccf2e520d1f76da231164d7570de`, `_bss_end` margin `56,032 B`, `_iram_end` margin `99,072 B`, `no_tx: PASS [LAB+SDR_TX]`.
- **Campaign closeout:** [R0–R9 campaign summary](../../../experiments/sdr_integration/unified_radio_os_campaign_summary_2026-12-25.md).

The [nine optional upstream developer references](../../../vendor/README.md) include newmodem/nrwave as an equal peer; no reference checkout is intended to be required to build the public S3 candidate. No nrwave Rust library is linked in the current runtime. See [code provenance and license review](../../../THIRD_PARTY_NOTICES.md) for actual use and remaining obligations.

## Components (12)

| Component | Purpose |
| --- | --- |
| `components/radio_hal/` | Exclusive radio lease arbitration, owner state machine, and clean release/recovery |
| `components/radio_kernel/` | R3 task/queue kernel and R9 scheduler policy engine (zero-heap core) |
| `components/wifi_rx/` | Public-IDF Wi-Fi promiscuous RX, beacon/raw capture, passive CSI (`CSI_SUM`, `0x6001cd0c` guard); lab-gated active scan/STA join when `CONFIG_FG_LAB_TX_ENABLE=y` |
| `components/sdr_rx/` | Raw-IQ burst RX, spectrum/power/snapshot, `radio_guard.ld` dump-bank linker assertions, and clean-room fail-closed SDR DAC TX (`sdr_tx.{h,c}`, `1842–2700 MHz`, `FG_TX_SCOPE_SDR_TX`) |
| `components/ble_rx/` | NimBLE passive observer (`BLE_SUM`, `CONFIG_BT_NIMBLE_SECURITY_ENABLE=n` — zero IDF patches); lab-gated non-connectable beacon when `CONFIG_FG_LAB_TX_ENABLE=y` |
| `components/dsp/` | R4 shared FFT/window/power DSP primitives |
| `components/observation/` | R4 structured `obs_v1` observation records and ring buffer |
| `components/cell_abi/` | Clean-room narrow C-ABI (`fg_phy_abi.h`) separating cellular PHY detectors |
| `components/cell_pss/` | Clean-room TS 36.211/36.212 LTE PSS, 504-PCI SSS, and TBCC/WAVA PBCH/MIB (`fg_lte_*.c`) |
| `components/nr_sync/` | Clean-room TS 38.211/38.212 5G NR 1008-PCI PSS/SSS and Polar CA-SCL PBCH/MIB (`fg_nr_*.c`) |
| `components/flipper_compat/` | Drop-in Flipper Zero CLI adapter (`fgcap`, `fgsdr`, `fgradio`, `fgcell`, `csi`, `ble`, `sniffbeacon`, `scanall`, `sniffraw`, `stopscan`, `channel`) |
| [components/safety/](components/safety) | Fail-closed Lab TX arming gate (`fg_tx_gate.{h,c}`, `Kconfig.projbuild` `CONFIG_FG_LAB_TX_ENABLE` default `n`; scopes `wifi_scan\|wifi_sta\|ble_adv\|all`, `1000..60000 ms`, auto-expiry + stop/fault disarm) |

## Build Profiles

**Current r9-3 development profiles are not release profiles.** The field-labeled explicit-arm sibling compiles standard TX and experimental SDR TX; it is not truly RX-only. The private lab overlay enables boot auto-arm, which the revised public candidate must eliminate. The target is one disarmed-by-default unified image with qualified normal Wi-Fi/BLE lab communication, and an optional truly RX-only build. Preserve advanced SDR research under separate containment/qualification. See [low-power TX contract](../../../docs/low_power_radio_tx.md) for the future configuration, power and authorization gates. No profile implementation is changed by this plan.

Built via `tools/build_unified_s3.ps1` using ESP-IDF 6.1.1 (`MINIMAL_BUILD ON`, `IDF_COMPONENT_MANAGER=0` offline/deterministic).

| Profile | Config overlays | Purpose |
| --- | --- | --- |
| Current field core (explicit arm, non-BLE) | `sdkconfig.defaults` | Wi-Fi/CSI + SDR + LTE/NR RX, TX compiled, auto-arm off |
| Current field 4-service (explicit arm, BLE) | `sdkconfig.defaults` + `sdkconfig.defaults.ble` | BLE observer and TX-capable runtime; auto-arm off, not compile-time RX-only |
| Current private lab core | `sdkconfig.defaults` + `sdkconfig.defaults.lab` | TX compiled, historical bench auto-arm on; not public release policy |
| Current private lab 4-service | `sdkconfig.defaults` + `sdkconfig.defaults.ble.lab` | BLE observer/broadcaster, TX compiled, historical bench auto-arm on; connection roles/security not yet qualified |

```powershell
# Current development explicit-arm 4-service image (not a qualified RX-only release)
pwsh tools/build_unified_s3.ps1 -Ble

# Partition table (partitions.csv, 4 MB layout compatible with 4/8/16 MB S3 modules)
# nvs 0x9000 (24 KiB) | phy_init 0xf000 (4 KiB) | factory 0x10000 (3,968 KiB)
```

## Memory & Transmit Guards

1. **Fixed SRAM dump-bank linker guard (`components/sdr_rx/radio_guard.ld`):**
   Reserves the three 64 KiB ESP32-S3 RF dump banks against static placement:
   - `ASSERT(_iram_end <= 0x403a0000, ...)`
   - `ASSERT(_data_end <= 0x3fcb0000, ...)`
   - `ASSERT(_bss_end <= 0x3fcb0000, ...)`
2. **Post-build symbol gate (`no_tx.cmake`):**
   Runs `nm` on the linked ELF after every build (`-DFG_LAB_TX`, `-DFG_LAB_SDR_TX`). Raw 802.11 injection (`esp_wifi_80211_tx`), `ble_gap_ext_adv_start`, `ble_gap_connect`, and ungated upstream `esp_sdr_dac_*`/`esp_sdr_tx_*` are **always forbidden in every profile**. `unified-r9-4` builds compile fail-closed TX + clean-room `sdr_tx_run` (`no_tx: PASS [LAB+SDR_TX]`, asserting `fg_tx_gate_arm`/`fg_tx_gate_check`/`sdr_tx_run` linked); Field builds (`CONFIG_FG_LAB_TX_AUTO_ARM=n`) boot `DISARMED` (`auto_tx=0`), while Lab builds (`CONFIG_FG_LAB_TX_AUTO_ARM=y`) boot `AUTO-ARMED` (`auto_tx=1`, preserved across routine `stopscan` and `USDR_TX_SELFTEST`).

## Console Command Reference (`UART0 @ 115200`)

### Native Diagnostic & Benchmark Commands (`main/app_main.c`)

- **Info / state / memory:** `UINFO`, `USTATUS`, `UMEM`, `URESET`, `UBOOTLOADER confirm=1`
- **Wi-Fi / SDR / CSI:** `UWIFI`, `USDR`, `UCSI`, `ULEASE_TEST`, `UCYCLE`, `UCYCLE3`
- **Kernel / DSP / observation:** `UTASK`, `UTASK_SELFTEST`, `UDSP_SELFTEST`, `UOBS`, `UOBS_SELFTEST`
- **BLE observer:** `UBLE`
- **Cellular RX & selftests:** `ULTE_PSS_SELFTEST`, `ULTE_CELL_SELFTEST`, `ULTE_MIB_SELFTEST`, `ULTE_SCAN`, `UNR_SYNC_SELFTEST`, `UNR_MIB_SELFTEST`, `UNR_SCAN`
- **Lab TX & R9 scheduler (`unified-r9-1..4`):** `UTX_STATUS`, `UTX_ARM`, `UTX_DISARM`, `UTX_SELFTEST`, `UWIFI_ACTIVE`, `UWIFI_JOIN`, `UBLE_ADV`, `USCHED_SELFTEST`, `USCHED` (plus R9-2 `ULTE_E2E_SELFTEST`, `UNR_E2E_SELFTEST`, `UCELL_SWEEP`; R9-3 `USDR_TX_CAPS`, `USDR_TX_SELFTEST`, `USDR_TX` incl. R9-4 `lte_cell`/`nr_ssb`) and Flipper-compat `fglab status|arm|disarm|auto`, `fgscan -type active`, `fgcell sweep lte|nr [bursts]`, `fgsdr tx [freq] [wf] [gain] [bursts]`, `fgradio sched <rr|edf|ucb> <budget_ms> <4service|6service>`, `join -s <ssid> [-p <pass>]`
- **`FGCAP LTE_RX:0` clarification:** `LTE_RX:0` indicates **no full cellular modem/attach stack** (kept exact for backward parser compatibility); clean-room passive LTE/5G NR sync and PBCH/MIB decoding are supported via `fgcell` / `ULTE_*` / `UNR_*`.

### Flipper Compatibility Commands (`components/flipper_compat/flipper_compat.c`)

- `fgcap`, `stopscan`, `channel -s <ch>`
- `fgradio status | mode sdr | mode wifi | mode lte_rx | stop | reset | selftest`
- `fgsdr config | spectrum | power | snapshot`
- `fgcell lte | nr | selftest`
- `csi -start | -stop`, `ble -start [ms]`
- `sniffbeacon`, `scanall`, `sniffraw [-serial]`

*License note:* Original rights-cleared unified code uses `LicenseRef-MITNC-1.0`; upstream `vendor/` references remain read-only. Independent authorship and combined distribution must be established through file-level review, not assumed from the label. See §8.13 of the [Radio OS roadmap](../../../docs/sdr_lte_integration_plan.md) for distribution/compatibility review.
