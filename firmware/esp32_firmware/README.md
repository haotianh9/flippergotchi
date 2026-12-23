# ESP32 firmware index

Current firmware images are independent baselines. There is **no accepted unified S3
image yet**. The final target is one runtime with automatic resource arbitration,
not a launcher that switches firmware or requires routine reboot.

| Target | Source | Build / evidence |
| --- | --- | --- |
| S2 Marauder-compatible Wi-Fi | ignored owned fork `ESP32Marauder/` | [Dependency pin](DEPENDENCIES.md), [current hardware guide](../../docs/current_hardware_development_guide.md) |
| S2 ESP-SDR reference and Flipper bridge | `vendor/esp-sdr` + [sdr_bridge/](sdr_bridge) | Separate pinned SDK builds; [Phase 1/2 evidence](../../experiments/sdr_integration/README.md) |
| S3 standalone ESP-SDR | same upstream, independent S3 build | [Offline build result](../../experiments/sdr_integration/build_s3_2026-12-20.md); S3 on-device acceptance open |
| S2/S3 passive RF benchmark | [rf_benchmark/](rf_benchmark) | [Build result](../../experiments/sdr_integration/build_rf_benchmark_2026-12-20.md); measurement campaign open |
| UART stress | [uart_stress/](uart_stress) | Transport diagnostic; consult [evidence](../../experiments/README.md) |
| NoModem LTE | pinned `vendor/NoModem` | Standalone reference build measured; no integrated hardware acceptance |
| Unified S3 Radio OS | planned `unified/`, not created yet | [R0–R10 roadmap](../../docs/sdr_lte_integration_plan.md); R2 minimal Wi-Fi/RX-SDR is the stop/go gate |

[DEPENDENCIES.md](DEPENDENCIES.md) owns exact pins and SDK provenance;
[UPSTREAM.md](UPSTREAM.md) owns the Marauder fork workflow. The proposed common
runtime is ESP-IDF 6.1.1 + FreeRTOS with public-IDF Wi-Fi migration, but no common image
has been built or accepted. Do not replace historical SDKs for the standalone baselines.

Use the [hardware guide](../../docs/current_hardware_development_guide.md) and
[AGENTS.md](../../AGENTS.md) for approved deployment and recovery. Building or staging
does not authorize flashing. The field configuration remains cellular receive-only;
future lab capabilities require separate authorization and acceptance.
