# Unified ESP32-S3 Radio OS (`firmware/esp32_firmware/unified/`)

Single-image **ESP-IDF 6.1.1** runtime combining passive Wi-Fi/CSI, raw-IQ RX SDR, BLE 5.0 observer, clean-room LTE/5G NR sync & MIB decoders, shared DSP/observation ring, and Flipper Zero compatibility over UART0 (`115200` baud) with automatic resource arbitration and **no routine reboot or firmware switching**.

- **Current deployed baseline (`fw=unified-r9-0` Lab TX-gated BLE):** `C:\fg\b_unified_s3_r9_lab` — **`849,712 B`**, SHA-256 `f52412d78568b5785bde1c0cac2368700360b5c7a0ade69a60df828333c95b94`, `DIRAM=107,629 B` (`31.49%`), `_bss_end` margin `56,032 B`, `no_tx: PASS [LAB]`. **Live hardware PASS (M17):** zero-touch `45.95 s` @ `230400` flash (`watchdog-reset`), 100% fail-closed Lab TX gate, **12/12 `USCHED` A/B** (`0` ramp hits, `0 B` drift; `6service` `edf` cuts misses `7 -> 1`), **7/7 native Flipper actions** ([M17 report](../../../experiments/sdr_integration/r9_lab_tx_and_ondevice_sched_2026-12-26.md), [sim-vs-silicon](../../../experiments/sdr_integration/r9_sim_vs_silicon_ab_2026-12-26.md)). Open findings: `USCHED_SELFTEST` `edf=0` fixture bug, `ucb` thrashing on SDR bursts (`~13.1 ms` overhead), `r7` Lab regression `12/14`.
- **Field RX-only sibling (`BLE:1`, `lab_tx=0`):** `C:\fg\b_unified_s3_r9_ble` — **`830,384 B`**, SHA-256 `93f9aa46322df29bf249c5e4f75815fe29c0606f7622925bedea0479732eb033`, `DIRAM=107,613 B` (`31.49%`), `_bss_end` margin `56,048 B`, `no_tx: PASS`.
- **Prior baseline:** `unified-r8-3` (`BLE:1`, `532da4e0...`, `822,016 B`, 19/19 `--cell`, 27/27 9-action loop; [M15 report](../../../experiments/sdr_integration/flipper_s3_self_update_and_cell_2026-12-25.md)).
- **Campaign closeout:** [R0–R9 campaign summary](../../../experiments/sdr_integration/unified_radio_os_campaign_summary_2026-12-25.md).

## Components (12)

| Component | Purpose |
| --- | --- |
| `components/radio_hal/` | Exclusive radio lease arbitration, owner state machine, and clean release/recovery |
| `components/radio_kernel/` | R3 task/queue kernel and R9 scheduler policy engine (zero-heap core) |
| `components/wifi_rx/` | Public-IDF Wi-Fi promiscuous RX, beacon/raw capture, passive CSI (`CSI_SUM`, `0x6001cd0c` guard); lab-gated active scan/STA join when `CONFIG_FG_LAB_TX_ENABLE=y` |
| `components/sdr_rx/` | Raw-IQ burst RX, spectrum/power/snapshot, and `radio_guard.ld` dump-bank linker assertions |
| `components/ble_rx/` | NimBLE passive observer (`BLE_SUM`, `CONFIG_BT_NIMBLE_SECURITY_ENABLE=n` — zero IDF patches); lab-gated non-connectable beacon when `CONFIG_FG_LAB_TX_ENABLE=y` |
| `components/dsp/` | R4 shared FFT/window/power DSP primitives |
| `components/observation/` | R4 structured `obs_v1` observation records and ring buffer |
| `components/cell_abi/` | Clean-room narrow C-ABI (`fg_phy_abi.h`) separating cellular PHY detectors |
| `components/cell_pss/` | Clean-room TS 36.211/36.212 LTE PSS, 504-PCI SSS, and TBCC/WAVA PBCH/MIB (`fg_lte_*.c`) |
| `components/nr_sync/` | Clean-room TS 38.211/38.212 5G NR 1008-PCI PSS/SSS and Polar CA-SCL PBCH/MIB (`fg_nr_*.c`) |
| `components/flipper_compat/` | Drop-in Flipper Zero CLI adapter (`fgcap`, `fgsdr`, `fgradio`, `fgcell`, `csi`, `ble`, `sniffbeacon`, `scanall`, `sniffraw`, `stopscan`, `channel`) |
| [components/safety/](components/safety) | Fail-closed Lab TX arming gate (`fg_tx_gate.{h,c}`, `Kconfig.projbuild` `CONFIG_FG_LAB_TX_ENABLE` default `n`; scopes `wifi_scan\|wifi_sta\|ble_adv\|all`, `1000..60000 ms`, auto-expiry + stop/fault disarm) |

## Build Profiles

Built via `tools/build_unified_s3.ps1` using ESP-IDF 6.1.1 (`MINIMAL_BUILD ON`, `IDF_COMPONENT_MANAGER=0` offline/deterministic).

| Profile | Config overlays | Purpose |
| --- | --- | --- |
| Field core (RX-only, non-BLE) | `sdkconfig.defaults` | Minimal Wi-Fi/CSI + SDR + LTE/NR RX |
| Field 4-service (RX-only, BLE) | `sdkconfig.defaults` + `sdkconfig.defaults.ble` | Standard deployed Flipper/S3 runtime (`BLE:1`, `rx_only=1`) |
| Lab core | `sdkconfig.defaults` + `sdkconfig.defaults.lab` | Adds fail-closed Lab TX gate (`CONFIG_FG_LAB_TX_ENABLE=y`, boots `DISARMED`) |
| Lab 4-service | `sdkconfig.defaults` + `sdkconfig.defaults.ble.lab` | BLE observer/broadcaster (`ROLE_BROADCASTER=y`, `SECURITY_ENABLE=n`) + Lab TX gate (boots `DISARMED`) |

```powershell
# Field RX-only 4-service image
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
   Runs `nm` on the linked ELF after every build (`-DFG_LAB_TX`). Raw SDR DAC TX (`esp_sdr_dac_*`, `esp_sdr_tx_*`, `force_tx_gain`, `rom_pbus_xpd_tx_on`) and raw 802.11 injection (`esp_wifi_80211_tx`) are **always forbidden in every profile**. Field RX-only builds additionally forbid `esp_wifi_connect`, `ble_gap_adv_start`, `ble_gap_ext_adv_start`, and `ble_gap_connect`. Lab builds (`no_tx: PASS [LAB]`) still forbid `ble_gap_ext_adv_start`/`ble_gap_connect` and assert `fg_tx_gate_arm` and `fg_tx_gate_check` are linked.

## Console Command Reference (`UART0 @ 115200`)

### Native Diagnostic & Benchmark Commands (`main/app_main.c`)

- **Info / state / memory:** `UINFO`, `USTATUS`, `UMEM`, `URESET`, `UBOOTLOADER confirm=1`
- **Wi-Fi / SDR / CSI:** `UWIFI`, `USDR`, `UCSI`, `ULEASE_TEST`, `UCYCLE`, `UCYCLE3`
- **Kernel / DSP / observation:** `UTASK`, `UTASK_SELFTEST`, `UDSP_SELFTEST`, `UOBS`, `UOBS_SELFTEST`
- **BLE observer:** `UBLE`
- **Cellular RX & selftests:** `ULTE_PSS_SELFTEST`, `ULTE_CELL_SELFTEST`, `ULTE_MIB_SELFTEST`, `ULTE_SCAN`, `UNR_SYNC_SELFTEST`, `UNR_MIB_SELFTEST`, `UNR_SCAN`
- **Lab TX & R9 scheduler (`unified-r9-0`):** `UTX_STATUS`, `UTX_ARM`, `UTX_DISARM`, `UTX_SELFTEST`, `UWIFI_ACTIVE`, `UWIFI_JOIN`, `UBLE_ADV`, `USCHED_SELFTEST`, `USCHED` (plus Flipper-compat `fglab arm|disarm` and `fgscan -type active`)

### Flipper Compatibility Commands (`components/flipper_compat/flipper_compat.c`)

- `fgcap`, `stopscan`, `channel -s <ch>`
- `fgradio status | mode sdr | mode wifi | mode lte_rx | stop | reset | selftest`
- `fgsdr config | spectrum | power | snapshot`
- `fgcell lte | nr | selftest`
- `csi -start | -stop`, `ble -start [ms]`
- `sniffbeacon`, `scanall`, `sniffraw [-serial]`

*License note:* New unified components are `LicenseRef-MITNC-1.0` clean-room code; upstream `vendor/` submodules remain read-only. See §8.13 of the [Radio OS roadmap](../../../docs/sdr_lte_integration_plan.md) for distribution/compatibility review.
