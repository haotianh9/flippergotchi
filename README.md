# FlipperGotchi

Portable wireless communication research with Flipper Zero and ESP32.

The current FAP (v1.0) controls **separate** ESP32-S2 Wi-Fi and receive-only SDR firmware
backends through GPIO UART. It provides one action catalog, on-device controls, measurement
logging and host export. The next system goal is **Radio OS**: one ESP32-S3 application
image and runtime for Wi-Fi/BLE, SDR, LTE and 5G NR services, with automatic RF resource
arbitration and no routine reboot, reflashing or user-visible firmware-mode switching.

A single shared RF path does not imply continuous simultaneous reception or independent
links on arbitrary frequencies. The future kernel must admit, queue or reject tasks
according to measured resource constraints. Cellular field operation is receive-only;
new transmission research requires approved, contained laboratory conditions.

## Current status (2026-12-25; hardware evidence through 2026-12-25)

| Surface | Evidence / status |
| --- | --- |
| Marauder v1.0 / Flipper | Existing S2 Wi-Fi functionality accepted on hardware |
| Walk Survey | Implemented; 30-minute reliability gate and confirmatory multi-site A/B remain open |
| SDR Phase 1 | S2 direct USB receive-only hardware pass |
| SDR Phase 2 | 30 repeated Flipper UART actions passed, no UART drops; continuous soak and calibrated RF checks remain open |
| R0 / R1 | **CH343 + Flipper Zero live pass** — S2 baseline (E05, E11–E19, E21, E14), S3 CH343 UART (`COM9`), paired S2/S3 sweeps (E16/E17, CAP16 E11/E14, E12/E13/E15, E21 >=60 s, E05/E07, E10 CSI, 9 SVGs), and live Flipper `COM5` <-> S3 E03/E20/E22 (`23/23` runs, `0` UART drops, `0` parser errors, max queue `325 B`) done; S3 native USB Serial/JTAG (ring `SPEC`), distance/orientation (E08/E09) and calibrated RF (E25) remain open |
| R2 | **Hardware pass + 10-min Walk & 78-run endurance (`session_325..402`, `840,598 B`, `SEQ:0..659`, 0 drops, 0 parser errors, 0 reboots)** — `unified_r2.bin` (`337f06f3...`): direct `COM9` (`43/43` + `19/19` leases, `0 B` drift; [R2 report](experiments/sdr_integration/r2_unified_2026-12-25.md), [compat report](experiments/sdr_integration/r2_unified_flipper_2026-12-25.md)), live Flipper `COM5` `session_325..347` (`23/23`; [bring-up](experiments/sdr_integration/flipper_s3_bringup_2026-12-25.md)), `session_348..369` (`22/22`; [endurance](experiments/sdr_integration/flipper_s3_endurance_2026-12-25.md)), plus **`session_370..402` (`33/33`: 10-min Walk Survey `53` BSSIDs + 21 checksums OK, 2×60 s `SDRSpec` `480` frames `4.00 FPS`, 30-run loop `6/6` IQ CRC32 OK; [R5 endurance report](experiments/sdr_integration/flipper_s3_r5_endurance_2026-12-25.md))**; §8.13 license gate open |
| R3–R5 | **Hardware pass on S3 `COM9` + `0x6001cd0c` CSI ramp bug FIXED (`unified-r7-3`, `9787dbdb...`)** — `register_chipv7_phy()` clears `0x6001cd0c` bits 10–11 once on boot; Wi-Fi power-down resets it to `0x00000c07` (byte ramp `0,1,2...`, `4527/2611`). Fixed via `REG_CLR_BIT(0x6001cd0cU, 0x00000c00U)` in `wifi_rx_csi_start()` (+ `first_word_invalid` & `sdr_rx` reg save/restore). Verified `cd0c=0x00000007`, `ramp_detected=0`, `ramp_hits=0` across Session 1, Session 2, `csi -start`, post-SDR & post-`UCYCLE` ([R7 HW validation](experiments/sdr_integration/r7_s3_hw_validation_2026-12-25.md)); BLE gated (`ENOTSUP`) |
| R6–R10 / WP4 | **R6+R7 clean-room live on S3 `COM9` (`unified-r7-3`, `9787dbdb...`, `677,840 B`, `+0 B` DIRAM/IRAM/`.bss`)** — `tools/test_unified_r7.py`: **12/12 PASS (`ramp_hits: 0`)**, all 6 selftests `ok=1` (`ULTE_PSS` ~69 ms, `ULTE_CELL` 504-PCI ~87 ms, `UNR_SYNC` 1008-PCI ~73 ms), `ULTE_SCAN`/`UNR_SCAN` 3/3 `status=-5` (short snapshot vs 5 ms PSS period), `UTASK lte_rx/nr_rx` `COMPLETED` (`obs_id=3/4`), `UCYCLE count=10` `heap_int_delta=0`, `UBOOTLOADER` no-confirm -> `EINVAL`, local bundle & Flipper SD synced 4/4 (`flippergotchi_s3_espsdr/` untouched at `d0b40288...`; [R7 HW](experiments/sdr_integration/r7_s3_hw_validation_2026-12-25.md), [R7 build](experiments/sdr_integration/r7_lte_sss_nr_sync_2026-12-25.md)). **R8 partial:** 152 transitions + 720-frame waterfall (60-min soak open). **R9:** offline sim only (`"simulated": true`; [R9 sim](experiments/sdr_integration/r9_scheduler_sim_2026-12-25.md)). Licensing handled separately per §8.13 (`vendor/` untouched, new code clean-room `MITNC-1.0`) |

The [validation matrix](docs/flippergotchi_validation_matrix.md) owns acceptance status;
the [Radio OS roadmap](docs/sdr_lte_integration_plan.md) owns forward milestones. Do not
interpret standalone builds, upstream prototype results or proposed capabilities as
local unified-firmware measurements.

## Start here

| I want to… | Read |
| --- | --- |
| Understand the repository and where code belongs | [Project structure](PROJECT_STRUCTURE.md) |
| Find the authoritative technical documents | [Documentation index](docs/README.md) |
| Build or operate the current device | [Hardware guide](docs/current_hardware_development_guide.md), [agent workflow](AGENTS.md) |
| Identify a firmware target or dependency | [ESP32 firmware index](firmware/esp32_firmware/README.md) |
| Develop the truly unified firmware | [Radio OS roadmap (§8)](docs/sdr_lte_integration_plan.md#8-unified-radio-os-direction-2026-12-20-decision-revised-2026-12-23) |
| Design independent RF measurements | [RF characterization campaign (E01–E25)](docs/rf_characterization_campaign.md) |
| Find measured results | [Experiment index](experiments/README.md), [SDR/R0 evidence](experiments/sdr_integration/README.md) |
| Study the current Wi-Fi system | [Learning track](learning/README.md) |
| Review the existing autonomous agent | [Scope](AUTONOMOUS_AGENT.md), [policy specification](AUTONOMOUS_AGENT_OPTIMIZATION.md), [Walk Survey](docs/walk_survey.md) |

## Dual-Track Structure

[Learning](learning/README.md) owns the current-hardware curriculum and teaching references.
[Pentest](pentest/README.md) indexes authorized Wi-Fi assessment research. Both use the same
firmware, host tools, analyzers and experiment evidence. The system-wide Radio OS roadmap
belongs to `docs/`, not to either content track.

## FlipperGotchi v1.0

One Flipper action catalog and two-level UI serve Survey, Owned Link and Protocol Lab.
Walk Survey is strictly passive; the current SDR bridge offers manual Spectrum, Power and
IQ Snapshot. The installed ESP32 backend determines which actions are available.
See the [implemented architecture and action catalog](docs/flippergotchi_architecture.md)
for all ten outer menus, parameter controls and service ownership.

## Repo Layout

```text
firmware/    Device code, independent reference builds
tools/       Host build, device control, export and verification
analysis/    Offline analysis and reports
tests/       Reproducible tests and synthetic fixtures
experiments/ Measured evidence, manifests and derived reports
docs/        Canonical architecture, roadmap, contracts and validation
learning/    Current Wi-Fi curriculum
pentest/     Authorized assessment research references
vendor/      Pinned, read-only upstream references
```

See [PROJECT_STRUCTURE.md](PROJECT_STRUCTURE.md) for directory responsibilities and
the boundary between implemented, reference and planned code.

## Flipper-Side Services

The [architecture inventory](docs/flippergotchi_architecture.md) describes the action
registry, capability and telemetry parsers, UART transport, storage, policy and
SDR/Walk sessions. Do not maintain a second service inventory here.

## ESP32 API

The [command and telemetry contract](docs/flippergotchi_architecture.md) describes the
current separate backends. Future task/session APIs are specified in the
[Radio OS roadmap](docs/sdr_lte_integration_plan.md), not implemented by the current FAP.

## Flipper Wi-Fi Ownership

The current app keeps Wi-Fi profiles and action-related configuration on the Flipper SD.
Credentials must not enter logs, host mirrors, screenshots or committed data. See the
[router-session architecture](docs/flippergotchi_architecture.md#router-sessions-and-known-profiles)
and [hardware guide](docs/current_hardware_development_guide.md) for configuration.

### Authorization & Mission Safety

The [agent action contract](docs/agent_action_contract.md) is authoritative for
per-action permissions and the [autonomous-agent scope](AUTONOMOUS_AGENT.md) defines
current behavior. Observation never grants authorization; Walk Survey remains passive,
Owned Link is limited to the owner's selected profile, and Protocol Lab remains
authorization-gated and passive-only. Existing authorized experimental features do not
extend permissions to third-party devices or public cellular networks.
Future RF laboratory sessions follow the separate fail-closed requirements in the
[Radio OS roadmap](docs/sdr_lte_integration_plan.md).

## Main Config

Current FAP defaults live in [app_config.h](firmware/flipper_app/services/app_config.h).
See [AGENTS.md](AGENTS.md) for SD-backed configuration locations and runtime workflows.

## Build

Build the current Flipper app from the repository root:

```sh
cd firmware/flipper_app
ufbt
```

The existing Marauder release helper is `tools/build_v08_release.ps1` (historical filename,
current FAP v1.0). It is **not** a unified firmware builder. Select the matching
[ESP32 build profile](firmware/esp32_firmware/README.md); see the
[hardware guide](docs/current_hardware_development_guide.md) for full build and packaging.
Building alone does not authorize flashing.

## Default Update Path

The validated Marauder field update path and separate SDR deployment procedure live in the
[hardware guide](docs/current_hardware_development_guide.md). Preserve backend identity,
image checksum and a verified restore path; installing the FAP alone does not change the
ESP32 image.

## Host USB Stream

Control CDC and host-stream CDC are distinct. See [AGENTS.md](AGENTS.md#usb-cdc-stream)
for the PC connection workflow, [Walk Survey](docs/walk_survey.md) for framed export/resume,
and [bandwidth limits](docs/current_hardware_bandwidth_constraints.md) for measured transport
constraints. The Flipper receives bounded measurement results, not full-rate I/Q streams.

## Developer Loop

Use the [agent workflow](AGENTS.md#run-actions) and existing host helpers for approved
device measurements; preserve the run's manifest, logs and cleanup evidence. Read the
[radio-state acceptance contract](docs/radio_state_restore_acceptance.md) before changing
any lifecycle behavior.

## Evidence and Data Policy

See [evidence policy](docs/evidence_policy.md) for raw captures, tracked fixtures and teaching
references. Raw captures are excluded from Git; sanitized manifests and derived results are
retained under [experiments](experiments/README.md). Missing local raw data after a fresh
clone is expected, not evidence that the hardware never ran.

## Wi-Fi Study Guide

Start with the [study plan](learning/study_guides/flippergotchi_wifi_study_plan.md) and
[three merged lesson notes](learning/notes/README.md). The current curriculum uses
validated Wi-Fi hardware and retained data. Lesson 15 and the remaining evidence-quality
gaps are tracked by the [validation matrix](docs/flippergotchi_validation_matrix.md).
Additional radio platforms are [future learning extensions](learning/study_guides/future_extensions.md),
not claims about the existing course or firmware.

## Current Hardware Priorities

R0/R1: S3 direct CH343 UART bring-up, paired S2/S3 sweeps (E05/E07, E10 CSI, E12/E13/E15,
E16/E17, CAP16 E11/E14, and >=60 s E21 stability) are complete. R2: minimal single-image S3
Wi-Fi/RX-SDR coexistence **passed on hardware** (43/43 leases, 0 unplanned resets, 0 B heap
drift after init; see [R2 report](experiments/sdr_integration/r2_unified_2026-12-25.md)).
Next physical step: unplug S3 PC USB (`COM9`) and re-run the Flipper `COM5` `CSIPSum` +
multi-service regression against `unified-r7-3` (`9787dbdb...`) to confirm real varying
`CSI_SUM` end-to-end over Flipper UART; add multi-burst (>=5 ms) capture for OTA LTE/NR
sync detection; and complete S3 native USB Serial/JTAG (ring `SPEC`), 60-min multi-service
R8 soak, distance/orientation (E08/E09), and calibrated RF (E25). Follow
[the canonical R0–R10 roadmap](docs/sdr_lte_integration_plan.md#87-radio-os-roadmap-r0r10)
rather than maintaining a second implementation order.

Walk Survey reliability and confirmatory Wi-Fi A/B remain a separate scientific
workstream. The [current agent scope](AUTONOMOUS_AGENT.md) governs existing autonomy;
the future cross-protocol passive scheduler is R9.

## Unattended Flashing Boundary

No unattended hardware-flashing claim is made. Read the
[hardware deployment and recovery guide](docs/current_hardware_development_guide.md)
and [agent workflow](AGENTS.md) before operating hardware. Explicit operator approval
is required for flashing.

## Analyze Logs

For retained data only:

```sh
python analysis/analyze_flippergotchi.py experiments/flipper_sd/<pull_dir>
```

See [offline analysis responsibilities](PROJECT_STRUCTURE.md#offline-analysis-analysis)
and [evidence index](experiments/README.md) for comparison, measurement and report tools.

## Pull Device Logs

Use the existing host export and pull workflows documented in [AGENTS.md](AGENTS.md#pull--analyze-logs)
and [Walk Survey](docs/walk_survey.md). Verify integrity before deleting local or device-side evidence.

## Canonical Report

The LaTeX source is [docs/flippergotchi_report.tex](docs/flippergotchi_report.tex);
`analysis/write_flippergotchi_latex_report.py` regenerates its data-driven fragments under
`docs/generated/`. See [report workflow](docs/README.md#reports).

## License

The root [LICENSE](LICENSE) is MITNC-1.0; upstreams retain their own licenses. A combined
firmware requires compatibility review before integration/distribution. No dependency or
license change is implied by the Radio OS design.
