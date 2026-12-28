# Unified ESP32-S3 Radio OS

The ESP-IDF 6.1.1 runtime combines Wi-Fi/CSI, BLE, SDR observations, DSP, cellular synchronization research and a Flipper UART interface. A shared kernel manages the RF resources.

The current tested baseline is `unified-rc1-2` (M26, `68c1bd6`, [CI 52259810259](https://github.com/haotianh9/flippergotchi/actions/runs/52259810259)). The two 60-minute tests passed with 80,380 B passive and 75,584 B mixed minimum internal heap, zero net drift and zero unintended resets. Wi-Fi STA passed 10/10; the BLE server completed 158/160 actual peer exchanges. RX-only verification and rollback passed. See the [M26 report](../../../experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md) for exact identities and measurements.

[First-release scope](../../../docs/first_public_release.md) covers supported functions, remaining checks and distribution. [Pinned references](../../../vendor/README.md) records the nine optional development checkouts. [Third-party notices](../../../THIRD_PARTY_NOTICES.md) records code provenance.

## Components (12)

| Component | Purpose |
| --- | --- |
| `components/radio_hal/` | Exclusive radio lease arbitration, owner state machine, and clean release/recovery |
| `components/radio_kernel/` | R3 task/queue kernel and R9 scheduler policy engine (zero-heap core) |
| `components/wifi_rx/` | Public-IDF Wi-Fi promiscuous RX, beacon/raw capture, passive CSI (`CSI_SUM`, `0x6001cd0c` guard); lab-gated active scan/STA join when `CONFIG_FG_LAB_TX_ENABLE=y` |
| `components/sdr_rx/` | Raw-IQ burst RX, spectrum/power/snapshot, `radio_guard.ld` dump-bank linker assertions, and gated private-lab SDR DAC TX (`sdr_tx.{h,c}`, `1842–2700 MHz`, `FG_TX_SCOPE_SDR_TX`) |
| `components/ble_rx/` | NimBLE observer (`BLE_SUM`) and authorized standard BLE advertising/GATT services in the unified profile |
| `components/dsp/` | R4 shared FFT/window/power DSP primitives |
| `components/observation/` | R4 structured `obs_v1` observation records and ring buffer |
| `components/cell_abi/` | Clean-room narrow C-ABI (`fg_phy_abi.h`) separating cellular PHY detectors |
| `components/cell_pss/` | Clean-room TS 36.211/36.212 LTE PSS, 504-PCI SSS, and TBCC/WAVA PBCH/MIB (`fg_lte_*.c`) |
| `components/nr_sync/` | Clean-room TS 38.211/38.212 5G NR 1008-PCI PSS/SSS and Polar CA-SCL PBCH/MIB (`fg_nr_*.c`) |
| `components/flipper_compat/` | Drop-in Flipper Zero CLI adapter (`fgcap`, `fgsdr`, `fgradio`, `fgcell`, `csi`, `ble`, `sniffbeacon`, `scanall`, `sniffraw`, `stopscan`, `channel`) |
| [components/safety/](components/safety) | Scoped authorization, nominal power policy, fault recovery and teardown verification; see the [TX contract](../../../docs/low_power_radio_tx.md) |

## Build Profiles

The build defines three profiles (`public_unified`, `rx_only`, `private_lab`) via `tools/build_unified_s3.ps1 -Profile <name>` using ESP-IDF 6.1.1 (`MINIMAL_BUILD ON`, `IDF_COMPONENT_MANAGER=0` offline/deterministic). See [low-power TX contract](../../../docs/low_power_radio_tx.md) and [M26 report](../../../experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md).

| Profile | Config overlays | Purpose |
| --- | --- | --- |
| `public_unified` (RC1 candidate) | `sdkconfig.defaults` + `sdkconfig.defaults.public` | Full BLE GATT/SEC + gated standard Wi-Fi/BLE TX (`lab_tx=1`, `sdr_tx=0`, `auto_tx=0`, boots `DISARMED`) |
| `rx_only` (RC1 compile-time RX) | `sdkconfig.defaults` + `sdkconfig.defaults.rx_only` | Compile-time receive-only (`lab_tx=0`, `sdr_tx=0`, zero TX symbols enforced by `no_tx.cmake`) |
| `private_lab` (Lab SDR TX) | `sdkconfig.defaults` + `sdkconfig.defaults.ble.lab` | BLE GATT/SEC + gated Wi-Fi/BLE TX + private-lab SDR DAC TX (`lab_tx=1`, `sdr_tx=1`, `auto_tx=1`) |
| Legacy core / BLE RX overlays | `sdkconfig.defaults`, `sdkconfig.defaults.ble`, `sdkconfig.defaults.lab` | Historical R2–R9 overlays retained for reproducibility |

The [CI workflow](../../../.github/workflows/build.yml) builds `public_unified` and `rx_only` with pinned ESP-IDF 6.1.1, packages them with [package_rc1_release.py](../../../tools/package_rc1_release.py), and records manifests, linker margins and checksums. The M26 clean build includes the tracked partition table and leaves the reference submodules uninitialized. Use the existing TX test suite and release checklist for actual hardware evidence.

```powershell
# Build RC1 public candidate (disarmed-by-default, sdr_tx_run absent)
pwsh tools/build_unified_s3.ps1 -Profile public_unified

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
   Runs `nm` on the linked ELF after every build. Raw 802.11 injection (`esp_wifi_80211_tx`), `ble_gap_ext_adv_start`, and ungated upstream `esp_sdr_dac_*`/`esp_sdr_tx_*` are **always forbidden in every profile**. Profile gates: `rx_only` (`PASS [RX_ONLY]`, `0` TX symbols), `public_unified` (`PASS [PUBLIC_UNIFIED]`, `sdr_tx_run`/`force_tx_gain` absent, `fg_tx_power_apply_*` + `fg_tx_gate_*` linked, boots `DISARMED`), and `private_lab` (`PASS [PRIVATE_LAB]`, bench-only SDR DAC TX + `auto_tx=1`).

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
