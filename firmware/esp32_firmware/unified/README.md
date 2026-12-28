# Unified ESP32-S3 Radio OS (`firmware/esp32_firmware/unified/`)

Single-image **ESP-IDF 6.1.1** runtime combining passive Wi-Fi/CSI, raw-IQ RX SDR, BLE 5.0 observer, clean-room LTE/5G NR sync & MIB decoders, shared DSP/observation ring, and Flipper Zero compatibility over UART0 (`115200` baud) with automatic resource arbitration and **no routine reboot or firmware switching**.

- **M23 historical baseline (`fw=unified-rc1-0`, `public_unified`, boots `DISARMED`):** `C:\fg\b_unified_s3_r9_ble` — **`910,416 B`**, SHA-256 `8c7a2eb7ff69266ac2fe1289adbb790bb50680d65362438378fe83437e6945c0` (`bootloader.bin`: `8ba5b713...`), `_bss_end` margin `57,296 B`, `_iram_end` margin `99,072 B`, `no_tx: PASS [PUBLIC_UNIFIED]` (`sdr_tx_run` absent). **Live M23:** zero-touch `230400` flash w/ FAP `CE5FD66D...` (`141,816 B`), **10-min soak `12/12 PASSED`** (`608.886 s`, `15` cycles, `0 B` delta `126,396 -> 126,396`, **`heap_int_min_floor=61,312 B >= 60,000 B`**), **`10/10` S3 TX checks** (`UTX_POWER` `2.0 dBm`/`-9 dBm`, `sdr_calibrated=0`, `USDR_TX` `build_disabled`, `5/5` disarmed rejects, `UBLE_GATT_SELFTEST`/`SRV`, `UBLE_ADV`, `UWIFI_AP ch=11`, `UESPNOW 5/5`, `UCSI ramp_detected=0`), **`r9` 14/14**, **`r7` 14/14**, **8/8 native Flipper (`session_596..603`, `0` drops/perr)** ([M23 RC1 report](../../../experiments/sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md), [M22 report](../../../experiments/sdr_integration/r9_4_p0_ram_ota_and_ab_stats_2026-12-26.md)). Remaining tests: `sdr_calibrated=0`, `two_board_s2_rf_ok` CH11 `delta=-2.0`, 2nd BLE peer GATT Write/Read, 60-min soak.
- **Sibling explicit profiles (`unified-rc1-0`):**
  - **`rx_only` (`C:\fg\b_unified_s3_rx_only`):** **`804,448 B`**, SHA-256 `d373139f096ee6287b2459eb1fd7ccba8893f1b76b56be4847b92b8e025acc47` (`bootloader.bin`: `e453ddbb...`), `_bss_end` margin `57,840 B`, `no_tx: PASS [RX_ONLY]` (**`0` TX symbols**).
  - **`private_lab` (`C:\fg\b_unified_s3_r9_lab`, bench only, `auto_tx=1`):** **`911,968 B`**, SHA-256 `b69fd14600f2852ed167b91620cf2003ef00c18f4f3eb9ec7c92586f9cda9d69` (`bootloader.bin`: `5ef8fcef...`), `_bss_end` margin `57,296 B`, `no_tx: PASS [PRIVATE_LAB]`.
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

**Milestone 23 (`unified-rc1-0`) defines 3 explicit profiles** (`public_unified`, `rx_only`, `private_lab`) via `tools/build_unified_s3.ps1 -Profile <name>` using ESP-IDF 6.1.1 (`MINIMAL_BUILD ON`, `IDF_COMPONENT_MANAGER=0` offline/deterministic). See [low-power TX contract](../../../docs/low_power_radio_tx.md) and [M23 RC1 report](../../../experiments/sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md).

| Profile | Config overlays | Purpose |
| --- | --- | --- |
| `public_unified` (RC1 candidate) | `sdkconfig.defaults` + `sdkconfig.defaults.public` | Full BLE GATT/SEC + gated standard Wi-Fi/BLE TX (`lab_tx=1`, `sdr_tx=0`, `auto_tx=0`, boots `DISARMED`) |
| `rx_only` (RC1 compile-time RX) | `sdkconfig.defaults` + `sdkconfig.defaults.rx_only` | Compile-time receive-only (`lab_tx=0`, `sdr_tx=0`, zero TX symbols enforced by `no_tx.cmake`) |
| `private_lab` (Lab SDR TX) | `sdkconfig.defaults` + `sdkconfig.defaults.ble.lab` | BLE GATT/SEC + gated Wi-Fi/BLE TX + clean-room SDR DAC TX (`lab_tx=1`, `sdr_tx=1`, `auto_tx=1`) |
| Legacy core / BLE RX overlays | `sdkconfig.defaults`, `sdkconfig.defaults.ble`, `sdkconfig.defaults.lab` | Historical R2–R9 overlays retained for reproducibility |

CI (`esp32s3-unified-build` in [`.github/workflows/build.yml`](../../../.github/workflows/build.yml)) is configured to build `[public_unified, rx_only]` on ESP-IDF `v6.1.1`, packages each with [`tools/package_rc1_release.py`](../../../tools/package_rc1_release.py) (`manifest.json` + `SHA256SUMS.txt` + linker margins, no `esp_sdr` bundle), and upload artifacts. **First execution failed for both S3 profiles** ([run 52108215600](https://github.com/haotianh9/flippergotchi/actions/runs/52108215600)): configured `partitions.csv` missing from the tracked tree. Restore the exact verified local partition table and narrowly correct ignore rules; see [RC1-1 plan](../../../docs/first_public_release.md). Local builds do not substitute for clean-checkout success. Validate live `public_unified` TX-A/B/C/D/F contracts with `tools/test_rc1_tx_suite.py` (`--dry-run` in CI).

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
