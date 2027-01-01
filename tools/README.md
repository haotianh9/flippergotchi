# Host Tools (`tools/`)

Hardware-facing orchestration, firmware build/packaging, device lifecycle, RF characterization, and repository integrity checks.
Keep existing filenames stable for CI and reproducible experiments (see [PROJECT_STRUCTURE.md](../PROJECT_STRUCTURE.md)).
New host tools should reuse `fgflipper.py` for Flipper connection/storage and the shared protocol helpers (`fgc_protocol.py`, `fg_file_stream.py`).

All commands below run from the repository root unless noted. Flashing and live radio actions require explicit operator approval per [AGENTS.md](../AGENTS.md) and the [hardware guide](../docs/current_hardware_development_guide.md).

## Shared Libraries & Protocol Helpers (4)

| Script | Role |
| --- | --- |
| `fgflipper.py` | Shared Flipper serial discovery, CLI session, and storage helpers reused across host scripts |
| `fgc_protocol.py` | Dependency-free definitions for FlipperGotchi framed file export (`FGC`) |
| `fg_file_stream.py` | Framed SD file export client over the FlipperGotchi host-stream CDC port |
| `archive_safety.py` | Pure verification and deletion guards for `archive_flipper_data.py` |

*(4 library modules total; listed separately from CLI entry points.)*

## Firmware Build & Environment Setup (7)

| Script | Role |
| --- | --- |
| `init_esp32_firmware.ps1` | Reproducible ESP32 working-fork setup (`ESP32Marauder/`) |
| `build_v08_release.ps1` | Build FlipperGotchi v1.0 / legacy v0.8 Marauder-compatible Wi-Fi release (historical filename) |
| `build_espsdr_s2.ps1` | Build standalone receive-only ESP-SDR firmware for ESP32-S2 (Phase 1) |
| `build_espsdr_s3.ps1` | Build standalone receive-only ESP-SDR firmware for ESP32-S3 (E04) |
| `build_espsdr_flipper.ps1` | Build Phase 2 FlipperGotchi ESP-SDR bridge firmware for ESP32-S2 |
| `build_rf_benchmark.ps1` | Build shared passive Wi-Fi RF benchmark firmware (`rf_benchmark/`) for S2 and S3 |
| `build_unified_s3.ps1` | Build ESP-IDF 6.1.1 Unified S3 Radio OS (`firmware/esp32_firmware/unified/`; `-Profile public_unified` / `rx_only` / `private_lab`) |

```powershell
# Build the two release candidate profiles
pwsh tools/build_unified_s3.ps1 -Profile public_unified
pwsh tools/build_unified_s3.ps1 -Profile rx_only
```

## Packaging, Deployment & Flashing (9)

| Script | Role |
| --- | --- |
| `package_esp_flasher_bundle.py` | Create an ESP Flasher bundle for FlipperGotchi v0.8/v1.0 Wi-Fi firmware |
| `package_espsdr_flash_bundle.py` | Stage an ESP-SDR (ESP32-S2) flash bundle from an ESP-IDF build directory |
| `package_unified_s3_flash_bundle.py` | Package Flipper Zero ESP Flasher bundles for ESP32-S3 images (auto-detects `FW_VERSION` & profile) |
| `package_rc1_release.py` | Cross-platform RC1+ release packager (`manifest.json`, `SHA256SUMS.txt`, linker margins, optional `--fap`; no `esp_sdr` bundle) |
| `push_flippergotchi_fap.py` | Push the built `flippergotchi.fap` onto Flipper SD storage over USB |
| `push_v08_release_to_flipper.py` | Copy the v0.8/v1.0 FAP and ESP Flasher bundle onto Flipper storage |
| `push_unified_s3_to_flipper.py` | Push `flippergotchi.fap` and Unified S3 flash bundle to Flipper SD with MD5 verification |
| `flash_s3_via_flipper.py` | Flash Unified ESP32-S3 firmware through Flipper Zero (`--method bridge` dual-CDC or `esp-flasher`) |
| `blind_flash_v08_via_flipper.py` | Best-effort blind ESP32 flashing via Flipper ESP Flasher (legacy recovery) |

```powershell
# Sync Unified S3 bundle + FAP to Flipper SD (MD5-verified)
python -B tools/push_unified_s3_to_flipper.py --port COM5

# Zero-touch 4-wire Flipper bridge full flash at 230400 baud (with watchdog-reset)
python -B tools/flash_s3_via_flipper.py --port COM5 --method bridge --mode full --baud 230400
```

## Device Lifecycle, Capture & Retrieval (11)

| Script | Role |
| --- | --- |
| `run_flippergotchi_action.py` | Launch one FlipperGotchi action over Flipper USB, optionally capture NDJSON, and pull fresh artifacts |
| `listen_flippergotchi_stream.py` | Listen to the FlipperGotchi host USB NDJSON stream |
| `pull_flippergotchi_logs.ps1` | Pull session logs/telemetry from Flipper SD (with optional analyze/report switches) |
| `archive_flipper_data.py` | Archive generated FlipperGotchi SD data to the PC and optionally prune verified files |
| `clean_flippergotchi_logs.ps1` | List or clean FlipperGotchi logs on Flipper SD |
| `export_walk_survey.py` | Export a completed Walk Survey session from Flipper SD |
| `report_walk_bundle.py` | Build one offline review report for an operator-selected Walk bundle |
| `provision_marauder_wifi.py` | Provision saved Wi-Fi credentials on ESP32 Marauder over serial (local only, never logged) |
| `write_router_speed_test_config.py` | Write FlipperGotchi Router Speed Test config onto Flipper SD |
| `router_speed_test_receiver.py` | Simple LAN receiver for FlipperGotchi Router Speed Test |
| `run_packet_repeatability.py` | Run repeated Packet Sniffer experiments and collect a grouped repeatability bundle |

```powershell
python tools/run_flippergotchi_action.py --port COM5 --action APScan
python tools/export_walk_survey.py --port COM5 --session 524
```

## SDR, RF Benchmark & Unified S3 Test Drivers (19)

| Script | Role |
| --- | --- |
| `espsdr_probe.py` | Direct PC-side probe client for ESP-SDR firmware (Phase 1) |
| `flipper_sdr_bridge.py` | Host-side client for the FlipperGotchi ESP-SDR bridge (Phase 2) |
| `flipper_sdr_uart_soak.py` | Repeated 115200-baud `fg*` bridge soak harness (Phase 2) |
| `rf_benchmark_manifest.py` | Shared `rf-bench-v1` manifest schema for S2/S3 RF characterization |
| `rf_benchmark_runner.py` | Host runner for the shared passive Wi-Fi RF benchmark firmware |
| `run_s2_e14_noise_snr.py` | Run S2 E14 (relative noise floor and SNR) on a live ESP-SDR board |
| `run_paired_cap16_benchmark.py` | Run paired CAP16 IQ-burst benchmarks on S2 and S3 ESP-SDR boards |
| `run_paired_e05.py` | Run paired common-source Wi-Fi RSSI E05 on S2 and S3 concurrently |
| `run_paired_e10_csi.py` | Run concurrent paired S2/S3 E10 passive CSI + E05/E07 RSSI measurements |
| `run_paired_sdr_sweeps.py` | Run paired S2/S3 CAP16 sweeps (E15, E12, E13, E21) plus S2 native-USB 60 s `SPEC` |
| `run_ab_trials.py` | Randomized multi-location A/B harness for the FlipperGotchi survey policy |
| `test_unified_r2.py` | Host driver and response parser for the Radio OS R2 coexistence proof |
| `test_unified_r7.py` | Host driver and offline transcript grader for Unified S3 Radio OS (`--cell` for R8-3+) |
| `test_unified_r9.py` | Host driver and offline transcript grader for R9 Lab TX safety gate, `USCHED`, and R9-2 cell E2E/sweep/`join -s` (redacts SSID/BSSID) |
| `run_r8_soak.py` | Reusable R8 multi-service endurance soak runner & offline grader (`--port`, `--direct-port`, `--minutes`, `--log`, `--dry-run`; aggregate `U*` only) |
| `test_sdr_tx_trial.py` | Host runner, two-board S2 RF verifier, and 11-check grader for fail-closed S3 SDR DAC TX (`2437 MHz gain=0` open-bench safe) |
| `test_ota_cell_loopback.py` | Two-board 2.4 GHz ISM bench RF loopback decoder for S3 `lte_cell`/`nr_ssb` TX → S2 `CAP16` RX (CFO sweep + clean-room detectors) |
| `run_r9_ab_stats.py` | Statistical multi-block R9 scheduler A/B runner (bootstrap 95% CI + exact paired permutation tests, sanitized aggregates) |
| `test_rc1_tx_suite.py` | Host runner, optional S2 `SPEC` RF verifier, and offline grader for Unified S3 RC1 `public_unified` TX-A/B/C/D/F contracts (redacts secrets/MACs) |

```powershell
# Grade Unified S3 Radio OS live over CH343 or Flipper dual-CDC bridge
python -B tools/test_unified_r7.py --port COM6 --cell
```

## Space Observatory & Automated Campaigns

| Script | Role |
| --- | --- |
| `space_observatory_cli.py` | Unified Space Observatory & field CLI (`desk`, `field`, `satellite`, `portable`, `report`) |
| `run_desktop_campaign.ps1` | Turnkey automated Part 1 desktop campaign (`D01`–`D07`, `-Full12h`, `-SkipLive`, fail-closed teardown) |
| `run_weak_signal_injection_bench.py` | `D05` offline weak-signal Doppler injection benchmark on real S3 `.iq8` background noise |
| `run_receiver_diagnostics.py` | `R01–R09` / `SO-02` BLE / `SO-03` UTC / `WP2` diagnostics plus `--long-term-duration-s` (`D02`) and `--crosscheck-cellular-iq8` (`D03`) |
| `auto_satellite_observatory.py` | `D01`-hardened satellite pass planner & multi-receiver RX-only observatory runner |

```powershell
# Run full automated Part 1 desktop campaign (add -Full12h for overnight 12-hour D02)
pwsh tools/run_desktop_campaign.ps1 -Port COM12 -FlipperPort COM5 -OutDir C:\fg\so_desktop_campaign
```

## Private local preservation

`preserve_private_evidence.py` backs up local evidence and all reachable Git refs to protected local storage, verifies an independent recovery mirror, and restores only absent ignored raw files, bulk historical private evidence into `private/recovered-history/`, or explicitly selected historical files into `private/recovered/`. It does not push, rewrite history, delete or overwrite files. Follow [the preservation procedure](../docs/publication_privacy.md#local-preservation-before-sync-or-history-rewrite) before syncing cleanup commits. Do not add the backup to Git.

## Verification, Integrity & Fixtures (8)

| Script | Role |
| --- | --- |
| `audit_public_release.py` | Read-only privacy triage scanner for tracked files and optional history (prints no matched values) |
| `check_doc_links.py` | Check tracked Markdown inline links and known stale path literals |
| `check_no_secrets.py` | Scan tracked or staged text files for likely Wi-Fi credentials |
| `check_reward_parity.py` | Verify `analysis/reward_config.py` matches the shipped C scheduler constants |
| `clean_workspace.py` | Safe workspace hygiene reporter/cleaner (`--dry-run` default; `--apply` removes `__pycache__/` & empty untracked dirs; protects `vendor/`, `tmp/esp_flasher/`, `release/esp_flasher/`, `experiments/device_archive/`, `private/`, tracked files) |
| `verify_evidence_manifest.py` | Verify a `run_info.json` manifest and its artifact checksums |
| `verify_walk_manifest.py` | Verify a portable Walk Survey export bundle |
| `make_test_fixture.py` | Regenerate the synthetic, credential-free fixture under `tests/fixtures/minimal_run/` |

*(8 integrity/fixture scripts total; 4 + 7 + 9 + 11 + 19 + 8 + 1 preservation = 59 scripts.)*

```powershell
python tools/check_doc_links.py
python tools/check_reward_parity.py
python tools/check_no_secrets.py
python tools/verify_evidence_manifest.py tests/fixtures/minimal_run/run_info.json
```

See also [analysis/README.md](../analysis/README.md), [tests/README.md](../tests/README.md), and [firmware/esp32_firmware/unified/README.md](../firmware/esp32_firmware/unified/README.md).
