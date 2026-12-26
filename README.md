# FlipperGotchi

A portable radio research platform for Flipper Zero and ESP32-S3.

**Private development — first public alpha planned, not yet released.**
The proposed `v1.0.0-alpha.1` targets one passive S3 field firmware and a matched Flipper app for Wi-Fi/CSI, BLE and bounded SDR measurements, with on-device control, recording and offline analysis. The deployed lab image below is development evidence, not a public download. Shared RF resources are arbitrated inside one image; this is not a complete cellular modem or independent simultaneous multi-radio receiver.

| First public release | Purpose |
| --- | --- |
| [Quickstart (draft)](docs/quickstart.md) | Hardware, installation and first measurement |
| [S3 Unified RC1 / first release](docs/first_public_release.md) | Scope, technical blockers, release and publication gates |
| [Changelog](CHANGELOG.md) | Proposed release highlights and known limits |
| [Contributing](CONTRIBUTING.md) / [Security](SECURITY.md) | Contribution and reporting guidelines |
| [License](LICENSE) / [Third-party notices and provenance](THIRD_PARTY_NOTICES.md) | Custom source-available license, verified upstream pins and pending distribution review |

No release assets are available yet. The public field build must pass the candidate gates before distribution. The long-term research roadmap is unchanged.

FlipperGotchi v1.0 controls both standalone **ESP32-S2** Wi-Fi/SDR baselines and the
single-image **Unified ESP32-S3 Radio OS** (**`unified-r9-2` deployed** w/ matched FAP `EC3654F5...`)
over Flipper Zero GPIO UART — one action catalog, on-device controls, measurement logging,
host export, and zero-touch 4-wire Flipper→S3 flashing via dual-CDC `bridge` mode.
A single shared RF path requires automatic resource arbitration rather than routine reboots
or firmware-mode switching. Cellular field operation is strictly receive-only; standard
Wi-Fi/BLE lab transmission uses a fail-closed arming gate (never raw SDR DAC TX or raw
802.11 injection).

## Development evidence (2026-12-26)

Full evidence-backed closeout: [`unified_radio_os_campaign_summary_2026-12-25.md`](experiments/sdr_integration/unified_radio_os_campaign_summary_2026-12-25.md).

| Surface | Status / key evidence |
| --- | --- |
| Marauder v1.0 / Flipper | Existing S2 Wi-Fi functionality accepted on hardware |
| Walk Survey | Implemented; 30-min reliability gate & confirmatory multi-site A/B open |
| SDR Phase 1 / Phase 2 | S2 direct USB RX pass; 30-action Flipper UART pass (`0` drops); continuous soak & calibrated RF open |
| R0 / R1 | **Pass** — S2 baseline, S3 CH343 bring-up, paired S2/S3 sweeps (9 SVGs), Flipper↔S3 `23/23`; native USB `SPEC`, E08/E09, E25 open |
| R2–R5 | **Pass** — Single-image `unified/` coexistence (`session_325..402`, 10-min Walk, `0` drops/reboots), live `radio_kernel`/`dsp`/`obs_v1`/`CSI_SUM`, `0x6001cd0c` ramp fix ([R5 HW](experiments/sdr_integration/r5_s3_hw_validation_2026-12-25.md), [R7 HW](experiments/sdr_integration/r7_s3_hw_validation_2026-12-25.md)) |
| R6–R8 | **Live (`unified-r9-2`, `b56e06f6...`, `BLE:1`)** — 19/19 `--cell` (`r8-3`), 202 transitions, `1,200`- & `820`-frame waterfalls, 27/27 9-action loop, zero-touch `bridge` flash; **10-min continuous R8 soak (`605.87 s`, `15` cycles):** `0` ramp hits, `0` guard/cmd failures, **`0 B` net heap delta**, `tx_always_disarmed=true` (11/12 — honest transient `heap_int_min=26,244 B` vs `60,000 B` floor; [M20 report](experiments/sdr_integration/r9_2_e2e_mib_and_r8_soak_2026-12-26.md)). 60-min soak & OTA cell antenna open |
| R9 | **Engineering regression PASS on `unified-r9-2` Lab TX+BLE (`b56e06f6...`, `858,800 B`) + matched FAP (`EC3654F5...`)** — live **`ULTE_E2E_SELFTEST ok=1` (`80.9 ms`, `pci=149, sfn=348`)** & **`UNR_E2E_SELFTEST ok=1` (`72.8 ms`, `pci=507, sfn=612`)**, 9-ch LTE/NR `UCELL_SWEEP`, disarmed `join` `TX_DISARMED`, **`test_unified_r9.py --require-cell-e2e` 14/14 PASS**, **`test_unified_r7.py --cell --lab-tx` 14/14 PASS** ([M20 report](experiments/sdr_integration/r9_2_e2e_mib_and_r8_soak_2026-12-26.md), [M19 report](experiments/sdr_integration/r9_1_consistent_fw_validation_2026-12-26.md), [sim-vs-silicon](experiments/sdr_integration/r9_sim_vs_silicon_ab_2026-12-26.md)) |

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
| Identify a firmware target or dependency | [firmware/](firmware/README.md), [Flipper app](firmware/flipper_app/README.md), [ESP32 firmware](firmware/esp32_firmware/README.md), [Unified S3](firmware/esp32_firmware/unified/README.md) |
| Browse host tools, analyzers, or test suites | [tools/](tools/README.md), [analysis/](analysis/README.md), [tests/](tests/README.md) |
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
references. Raw captures are excluded from the intended public tree; historical tracked logs require privacy cleanup. Sanitized manifests and derived results are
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
Next physical step: investigate/trim the transient `heap_int_min=26,244 B` scratch dip under
combined E2E+multi-service soak before extending to the 60-min R8 soak; perform outdoor/high-gain
OTA LTE/NR capture with a Band 1/3/7/40 antenna (live OFDM MIB decode is now wired on-device);
plus S3 native USB Serial/JTAG (ring `SPEC`), distance/orientation (E08/E09), and calibrated RF
(E25). Follow
[the canonical R0–R10 roadmap](docs/sdr_lte_integration_plan.md#87-radio-os-roadmap-r0r10)
rather than maintaining a second implementation order. For the next public alpha, prioritize the [release gates](docs/first_public_release.md); full OTA cellular and scientific multi-site comparison are not alpha prerequisites.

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

Original rights-cleared material uses the custom [MITNC-1.0 source-available license](LICENSE), not standard MIT or OSI open source. Third-party materials retain their own licenses. See [code provenance and third-party notices](THIRD_PARTY_NOTICES.md) for what is based on the Flipper SDK, ESP-IDF, ESP-SDR, NoModem, Marauder and 3GPP specifications. The S3 SDR adapter and FAP provenance/combined distribution remain open gates; no public binary is cleared yet. See [publication privacy](docs/publication_privacy.md) for same-repository cleanup.
