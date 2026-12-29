# FlipperGotchi — Project Structure

This page owns **where code and data live**. [README](README.md) is the user entry point;
[docs/README.md](docs/README.md) assigns technical document ownership. The
[Radio OS roadmap](docs/sdr_lte_integration_plan.md) alone owns future R0–R10 stage gates.

## Device code — firmware

| Location | Responsibility |
| --- | --- |
| [firmware/flipper_app/](firmware/flipper_app/README.md) | FAP (`flippergotchi.fap`), operator UI, action catalog (incl. `R9Sched`/`SDRTx`/`LabArm`/`LabDisarm`/`ESPBoot`/`ESPPwr`), UART/dual-CDC bridge, storage, telemetry and policy |
| `firmware/esp32_firmware/ESP32Marauder/` | Ignored working clone of the pinned owned fork; existing Wi-Fi image, not the clean vendor reference |
| [firmware/esp32_firmware/sdr_bridge/](firmware/esp32_firmware/sdr_bridge) | Owned overlay for the separate RX-only ESP-SDR image |
| [firmware/esp32_firmware/rf_benchmark/](firmware/esp32_firmware/rf_benchmark) | Independent passive S2/S3 reference measurement firmware |
| [firmware/esp32_firmware/uart_stress/](firmware/esp32_firmware/uart_stress) | Synthetic transport diagnostic firmware |
| [firmware/usb_cdc_probe/](firmware/usb_cdc_probe), [firmware/usb_csi_probe/](firmware/usb_csi_probe) | Historical bring-up probes; not product backends |
| [firmware/esp32_firmware/unified/](firmware/esp32_firmware/unified/README.md) | ESP-IDF 6.1.1 S3 unified runtime, shared-radio arbitration and standard communication profiles; current tested baseline RC1-2 ([M26](experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md)) |

Start with the [firmware index](firmware/README.md), [ESP32 firmware index](firmware/esp32_firmware/README.md), and
[dependency inventory](firmware/esp32_firmware/DEPENDENCIES.md). The implemented FAP
service inventory belongs in [architecture](docs/flippergotchi_architecture.md).

## Host tools — [tools/](tools/README.md)

Hardware-facing orchestration, build/export, and repository verification. Keep filenames
stable for existing scripts, CI and reproducible experiments; new tools should reuse
`fgflipper.py` for Flipper connection/storage and the existing shared protocol modules.

| Purpose | Existing entry points |
| --- | --- |
| Build and package reference images | `build_v08_release.ps1`, `build_espsdr_s2.ps1`, `build_espsdr_s3.ps1`, `build_espsdr_flipper.ps1`, `build_rf_benchmark.ps1`, `build_unified_s3.ps1`, `package_rc1_release.py`, `package_unified_s3_flash_bundle.py`, `push_unified_s3_to_flipper.py`, `flash_s3_via_flipper.py`, packaging helpers |
| Device lifecycle and retrieval | `run_flippergotchi_action.py`, `pull_flippergotchi_logs.ps1`, `listen_flippergotchi_stream.py`, archive/export helpers |
| SDR and RF reference measurements | `espsdr_probe.py`, `flipper_sdr_bridge.py`, `flipper_sdr_uart_soak.py`, `rf_benchmark_runner.py`, `rf_benchmark_manifest.py`, `run_s2_e14_noise_snr.py`, `run_paired_cap16_benchmark.py`, `run_paired_e05.py`, `run_paired_sdr_sweeps.py`, `run_paired_e10_csi.py`, `test_unified_r2.py`, `test_unified_r7.py`, `test_unified_r9.py`, `test_rc1_tx_suite.py` |
| Reproducibility and experiments | `run_ab_trials.py`, `run_packet_repeatability.py`, `export_walk_survey.py`, `report_walk_bundle.py` |
| Integrity | `check_doc_links.py`, `check_reward_parity.py`, `check_no_secrets.py`, `clean_workspace.py`, manifest verification helpers |

Full operation and approval boundaries: [AGENTS.md](AGENTS.md), [hardware guide](docs/current_hardware_development_guide.md).
Shared parsing and analysis belong in `analysis/`.

## Offline analysis — [analysis/](analysis/README.md)

Pure processing of retained or synthetic data; no radio control.

| Purpose | Existing entry points |
| --- | --- |
| Common logs, evidence and reports | `analyze_flippergotchi.py`, `write_flippergotchi_latex_report.py`, `fgutil.py` |
| Wi-Fi measurement and authorized offline evidence review | Wireshark/export/inspection and bounded own-network analysis tools |
| Scheduler and statistics | `belief_model.py`, `calibrate_scheduler.py`, `replay_scheduler.py`, `analyze_ab_trials.py`, `shadow_stop_eval.py`, `radio_os_scheduler.py` (simulated R9), `r9_hardware_replay.py` (simulated R9 replay from measured S3 timings) |
| Walk / UART health | `analyze_walk_survey.py`, UART audit and verification helpers |
| RF reference comparison | `analyze_rf_benchmark.py`, `compare_rf_boards.py`, `plot_rf_benchmark.py`, `esp_sdr_noise.py`, `esp_sdr_iq.py`, `lte_pss_vectors.py`, `cell_nr_vectors.py`, `lte_mib_vectors.py`, `nr_mib_vectors.py`, `make_s2_first_round_report.py`, `make_paired_s2_s3_report.py` |

Prefer shared utilities for parsing/metadata over duplicate implementations. Tool-specific
procedures and metric definitions belong with their [experiment designs](experiments/README.md).

## Tests and evidence

- [tests/](tests/README.md) owns offline tests, including SDR bridge, UART soak, RF benchmark and
  analysis regressions; [tests/fixtures/](tests/fixtures) contains tracked synthetic fixtures.
- [experiments/](experiments/README.md) owns measurement manifests and sanitized reports.
  It is not a second source of implementation plans. The [evidence policy](docs/evidence_policy.md)
  governs raw data and teaching references; raw captures stay outside Git.
- [CI workflow](.github/workflows/build.yml) builds the FAP and runs repository/analysis checks.
  CI checks builds and repository integrity; the experiment reports record hardware acceptance.

## Content tracks

[learning/](learning/README.md) contains the Wi-Fi curriculum, three merged lesson notes,
teaching data references and future extensions. [pentest/](pentest/README.md) indexes
authorized assessment research and the existing Wi-Fi agent. Both use common code
and evidence, not duplicated firmware trees. Keep curated education on the same default branch under `learning/`; do not maintain a parallel long-lived learning branch. Ordinary users follow the short root README and quickstart. Private progress records and raw identifying captures are excluded from publication.

## Shared (root level)

- [hardware/s3_backpack/](hardware/s3_backpack/README.md): optional 3D-printed mechanical enclosure prototype (`57 × 28 mm` ESP32-S3 N16R8 + silicone-sleeved Flipper Zero), including Bambu Studio `.3mf` plates, `.stl` exports, OpenSCAD CAD sources (`cad/openscad/`), BOM (`BOM.csv`), rebuild/clearance helper scripts (`build/`), and third-party CAD attribution ([ATTRIBUTION.md](hardware/s3_backpack/ATTRIBUTION.md)).
- [docs/](docs/README.md): canonical documentation, report source, generated fragments, and retired historical notes in [docs/archive/](docs/archive/README.md).
- [vendor/](vendor/README.md): nine peer, optional, pinned read-only development references, including `vendor/newmodem` (nrwave). Ordinary clones and the intended public unified build do not initialize them. The separate standalone ESP-SDR tools and legacy Marauder working fork retain their own dependencies. Other roadmap references remain link-only unless explicitly promoted.
- [AGENTS.md](AGENTS.md) and [.agents/skills/](.agents/skills): shared contributor instructions and task-specific skills. Keep private agent notes and scratch state under ignored local paths.
- `tmp/` and `release/`: local ignored working/build artifacts (not tracked source directories). `tmp/` is organized as `tmp/esp_flasher/` (restore/staging — protected), `tmp/runs/` (`2026-12-s2/`, `2026-12-s3-unified/`), and `tmp/archive/` (incl. archived legacy `out/` scratch files, `legacy_out_2026-06/`). Use `python tools/clean_workspace.py` (default `--dry-run`) for safe hygiene checks.

Do not create a `shared/` placeholder or a second command-schema owner. Current command
definitions live with the firmware; future shared interfaces belong to the implemented
unified components when those exist.

## Build

See [README](README.md#build), [firmware index](firmware/esp32_firmware/README.md) and
[hardware guide](docs/current_hardware_development_guide.md). Do not build a planned
path or treat the independent reference builds as an accepted unified image.

## Security Posture

Use the [action contract](docs/agent_action_contract.md) and [current agent scope](AUTONOMOUS_AGENT.md)
for existing permissions. The [Radio OS roadmap](docs/sdr_lte_integration_plan.md) owns
the future contained-lab and field boundaries. Do not duplicate or expand authorization
rules in folder indexes.
