# ESP32 firmware index

This repository maintains standalone baseline images alongside the **Unified ESP32-S3
Radio OS** ([`unified/`](unified/README.md)), a single ESP-IDF 6.1.1 runtime with automatic
resource arbitration (no launcher or routine firmware-mode switching). See
[unified/README.md](unified/README.md) for the **Field RX-only** and **Lab TX-enabled**
(fail-closed, boots `DISARMED`) build profiles.

| Target | Source | Build / evidence |
| --- | --- | --- |
| S2 Marauder-compatible Wi-Fi | ignored owned fork `ESP32Marauder/` | [Dependency pin](DEPENDENCIES.md), [current hardware guide](../../docs/current_hardware_development_guide.md) |
| S2 ESP-SDR reference and Flipper bridge | `vendor/esp-sdr` + [sdr_bridge/](sdr_bridge) | Separate pinned SDK builds; [Phase 1/2 evidence](../../experiments/sdr_integration/README.md) |
| S3 standalone ESP-SDR | same upstream, independent S3 build | [Build result](../../experiments/sdr_integration/build_s3_2026-12-20.md), [CH343 UART bring-up](../../experiments/sdr_integration/s3_solo_paired_2026-12-25.md) (`S3SDR 6 burst 16380`); native-USB ring `SPEC` and Flipper acceptance open |
| S2/S3 passive RF benchmark | [rf_benchmark/](rf_benchmark) (`s2`, `s3`, `s3_uart`) | [Build result](../../experiments/sdr_integration/build_rf_benchmark_2026-12-20.md), [S2 E05](../../experiments/sdr_integration/s2_e05_2026-12-24.md), [paired E05/E07](../../experiments/sdr_integration/s3_solo_paired_2026-12-25.md), [paired E10 passive CSI](../../experiments/sdr_integration/s2_s3_extended_2026-12-25.md) (`CSI:1`/`RBCSI`); distance/orientation matrix and Flipper path open |
| UART stress | [uart_stress/](uart_stress) | Transport diagnostic; consult [evidence](../../experiments/README.md) |
| NoModem LTE | pinned `vendor/NoModem` | Standalone reference build measured; no integrated hardware acceptance |
| Unified S3 Radio OS (R2–R9) | [unified/](unified/README.md) | ESP-IDF 6.1.1 runtime (12 components incl. `safety/`): **live** `unified-r8-3` (`532da4e0...`, `822,016 B`, 19/19 `--cell`, zero-touch `bridge` flash `59.10 s` @ `230400`, 27/27 9-action loop; [M15 report](../../experiments/sdr_integration/flipper_s3_self_update_and_cell_2026-12-25.md)); **built & staged** `unified-r9-0` Field RX-only (`93f9aa46...`, `830,384 B`) & Lab TX-gated BLE (`f52412d7...`, `849,712 B`, `no_tx: PASS [LAB]`, `5/5` MD5 on Flipper SD, awaiting `RST` tap) |

[DEPENDENCIES.md](DEPENDENCIES.md) owns exact pins and SDK provenance;
[UPSTREAM.md](UPSTREAM.md) owns the Marauder fork workflow. The common runtime is ESP-IDF 6.1.1 + FreeRTOS with public-IDF Wi-Fi migration; the minimal
R2 Wi-Fi/RX-SDR coexistence proof (`unified/`) passed on S3 hardware, while full R3–R10
integration and license review remain open. Do not replace historical SDKs for the standalone baselines.

Use the [hardware guide](../../docs/current_hardware_development_guide.md) and
[AGENTS.md](../../AGENTS.md) for approved deployment and recovery. Building or staging
does not authorize flashing. The field configuration remains cellular receive-only;
future lab capabilities require separate authorization and acceptance.
