# ESP32 firmware index

Current firmware images are independent baselines. There is **no accepted unified S3
image yet**. The final target is one runtime with automatic resource arbitration,
not a launcher that switches firmware or requires routine reboot.

| Target | Source | Build / evidence |
| --- | --- | --- |
| S2 Marauder-compatible Wi-Fi | ignored owned fork `ESP32Marauder/` | [Dependency pin](DEPENDENCIES.md), [current hardware guide](../../docs/current_hardware_development_guide.md) |
| S2 ESP-SDR reference and Flipper bridge | `vendor/esp-sdr` + [sdr_bridge/](sdr_bridge) | Separate pinned SDK builds; [Phase 1/2 evidence](../../experiments/sdr_integration/README.md) |
| S3 standalone ESP-SDR | same upstream, independent S3 build | [Build result](../../experiments/sdr_integration/build_s3_2026-12-20.md), [CH343 UART bring-up](../../experiments/sdr_integration/s3_solo_paired_2026-12-25.md) (`S3SDR 6 burst 16380`); native-USB ring `SPEC` and Flipper acceptance open |
| S2/S3 passive RF benchmark | [rf_benchmark/](rf_benchmark) (`s2`, `s3`, `s3_uart`) | [Build result](../../experiments/sdr_integration/build_rf_benchmark_2026-12-20.md), [S2 E05](../../experiments/sdr_integration/s2_e05_2026-12-24.md), [paired E05/E07](../../experiments/sdr_integration/s3_solo_paired_2026-12-25.md), [paired E10 passive CSI](../../experiments/sdr_integration/s2_s3_extended_2026-12-25.md) (`CSI:1`/`RBCSI`); distance/orientation matrix and Flipper path open |
| UART stress | [uart_stress/](uart_stress) | Transport diagnostic; consult [evidence](../../experiments/README.md) |
| NoModem LTE | pinned `vendor/NoModem` | Standalone reference build measured; no integrated hardware acceptance |
| Unified S3 Radio OS (R2–R8) | [unified/](unified) | ESP-IDF 6.1.1 runtime (`radio_hal`, `wifi_rx`, `sdr_rx`, `flipper_compat`, `radio_kernel`, `dsp`, `observation`, `ble_rx`, `cell_abi`, `cell_pss`, `nr_sync`, `sdkconfig.defaults.ble`); **`unified-r8-2` (`786bec72...`, held on S3/bundle/SD) live on `COM9` + Flipper `COM5` (`43/43` w/ `9/9` `BLEObs`, `820/820` `SDRSpec`; [Flipper `BLEObs` live](../../experiments/sdr_integration/flipper_s3_r8_2_bleobs_2026-12-25.md))**; **offline `unified-r8-3`** (`fgcell lte\|nr\|selftest` -> `CELL_SUM`/`CELL_SELFTEST`, `b_unified_s3_r8_cell` `12541cdc...` / `_ble` `532da4e0...`, `0` TX symbols, 66/66 tests; [R8-3 `fgcell` FW](../../experiments/sdr_integration/r8_3_fgcell_fw_2026-12-25.md)) |

[DEPENDENCIES.md](DEPENDENCIES.md) owns exact pins and SDK provenance;
[UPSTREAM.md](UPSTREAM.md) owns the Marauder fork workflow. The common runtime is ESP-IDF 6.1.1 + FreeRTOS with public-IDF Wi-Fi migration; the minimal
R2 Wi-Fi/RX-SDR coexistence proof (`unified/`) passed on S3 hardware, while full R3–R10
integration and license review remain open. Do not replace historical SDKs for the standalone baselines.

Use the [hardware guide](../../docs/current_hardware_development_guide.md) and
[AGENTS.md](../../AGENTS.md) for approved deployment and recovery. Building or staging
does not authorize flashing. The field configuration remains cellular receive-only;
future lab capabilities require separate authorization and acceptance.
