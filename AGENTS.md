# AGENTS.md — FlipperGotchi

This file defines the workflow for agents and contributors. The skills under [.agents/skills/](.agents/skills) provide task-specific procedures. Use the same instructions and evidence regardless of the development tool.

## Documentation and writing

Apply this style to all Chinese and English documents, README files, reports, plans, tutorials, release notes, and user-facing messages.

- Put the main result or action first. Use natural Chinese subject–verb–object sentences and plain, idiomatic English. Prefer active voice and short, connected sentences. Keep the project's terminology, equations, numerical results, and necessary context.
- Describe implemented features directly. List supported capabilities in product introductions; place relevant limits, test failures, safety requirements and distribution conditions in their dedicated technical sections. Avoid repeating disclaimers or listing unrelated capabilities that the project does not offer.
- Remove stock transitions, rhetorical contrasts, promotional adjectives, forced conclusions, and self-evaluation. Report evidence and uncertainty in concrete terms. Use tables or lists only when they help the reader.
- Write a self-contained final report for the intended reader. Use stable file and section references, and avoid internal worker names, scratchpad shorthand, status chatter, or references that require reading prior messages.
- Preserve scientific evidence, measured values, units, source citations, test outcomes, and actual operational constraints. Edit prose without changing experimental verdicts or the license. Keep both languages aligned in the single bilingual README.

## Project state

The current tested system is `unified-rc1-2` on ESP32-S3 with a matching Flipper Zero application. M26 used the exact CI binaries at `68c1bd6` and completed separate 60-minute passive and mixed-service tests, Wi-Fi STA, authenticated BLE server exchange, RX-only verification and rollback. See the [M26 report](experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md) for measurements and failures.

The first alpha uses the existing hardware and conservative nominal Wi-Fi/BLE driver power settings. The [release checklist](docs/first_public_release.md) owns release scope, remaining tests and distribution decisions. The S2/Marauder and standalone ESP-SDR builds are reference backends; their historical procedures remain in the [firmware index](firmware/esp32_firmware/README.md). The [Radio OS roadmap](docs/sdr_lte_integration_plan.md) covers longer-term research, with the [post-release plan](docs/sdr_lte_integration_plan.md#9-post-release-development-plan) as the current next-work order after alpha.

After the first release, create `develop` from the cleaned `master`. Integrate changes through `develop` and short-lived feature branches, then merge validated releases into `master`. All remote branches follow the same privacy, licensing and CI rules; keep local originals and uncleared material in protected ignored archives.

## Documents and skills

| Task | Shared skill | Technical source |
| --- | --- | --- |
| Connect hardware and diagnose serial/power | [hardware-connect](.agents/skills/hardware-connect/SKILL.md) | [Quickstart](docs/quickstart.md), [hardware guide](docs/current_hardware_development_guide.md) |
| Build, package and verify firmware | [build-firmware](.agents/skills/build-firmware/SKILL.md) | [Unified S3](firmware/esp32_firmware/unified/README.md), [CI](.github/workflows/build.yml) |
| Run a supported action and retain evidence | [run-action](.agents/skills/run-action/SKILL.md) | [action contract](docs/agent_action_contract.md), [architecture](docs/flippergotchi_architecture.md) |
| Pull, analyze and report | [analyze-logs](.agents/skills/analyze-logs/SKILL.md) | [analysis](analysis/README.md), [evidence policy](docs/evidence_policy.md) |
| Review owned-network teaching data offline | [audit-own-network](.agents/skills/audit-own-network/SKILL.md) | [owned-link lesson](learning/notes/c2_owned_link/owned_link.md) |

Use the [documentation index](docs/README.md) to find the authoritative technical description. Keep implementation details in the architecture and tool documentation, measurements in experiment reports, and future work in the roadmap and release checklist. The skills link to these documents instead of maintaining separate copies.

## Implementation and approval rules

1. Treat `vendor/` as read-only unless the maintainer explicitly authorizes a change. Ordinary builds leave reference submodules uninitialized.
2. Keep the Flipper application compatible with the supported SDK/API. Disable Expansion before acquiring UART and restore it on exit. Restore the original OTG power state.
3. Preserve the shared-radio arbiter, explicit bounded authorization, driver power readback, failure handling and passive default. Check actual backend capabilities and release admission at all entry points. Keep unqualified and legacy intrusive actions outside public admission.
4. Obtain explicit operator approval before flashing, erasing, rebooting or performing a new live RF test that requires it. A build or staging task authorizes building or staging only.
5. Keep Git updates non-destructive. The owner executes approved live history rewriting and visibility changes under the [privacy runbook](docs/publication_privacy.md). Agents may prepare and verify isolated backups and disposable mirrors.
6. Retain original local research data, raw captures and private state under ignored paths, preferably `private/`. Keep credentials and identifying records out of commits, screenshots, command logs and published reports. Preserve verified backup/restoration and attribution before any history cleanup.
7. Keep the MITNC license on rights-cleared original material. Follow [third-party notices](THIRD_PARTY_NOTICES.md) and the [distribution checklist](docs/mitnc_permissions_and_clearance_pack.md). Obtain owner scope approval if a core component needs to be withheld. The current plan uses existing rights evidence and excludes permission emails and GPL conversion.
8. Keep modules focused and reuse common parsing, transport and evidence helpers. Report failed and blocked tests with exact evidence.

## Build Commands

Use the [build-firmware skill](.agents/skills/build-firmware/SKILL.md) and the pinned CI workflow.

```powershell
pwsh tools/build_unified_s3.ps1 -Profile public_unified
pwsh tools/build_unified_s3.ps1 -Profile rx_only
```

For the Flipper application, use the public-release configuration in the pinned [CI workflow](.github/workflows/build.yml). The standard local uFBT entry point is in [firmware/flipper_app](firmware/flipper_app/README.md). A matching release package records source commit, SDK/API, board/profile, manifest and checksums.

## ESP32 Firmware Build

[Unified S3](firmware/esp32_firmware/unified/README.md) describes the three explicit profiles and their component dependencies. Use `public_unified` for standard supported communication tests and `rx_only` for receive-only verification. The private laboratory profile remains separate from public release artifacts. Historical S2 reference builds use the [firmware index](firmware/esp32_firmware/README.md) and [dependency inventory](firmware/esp32_firmware/DEPENDENCIES.md).

## Hardware Connection

Follow [Quickstart](docs/quickstart.md) for the actual board, verified power input, GPIO wiring and recovery path. Discover current ports rather than assuming old COM numbers. The [hardware-connect skill](.agents/skills/hardware-connect/SKILL.md) covers serial identity checks and startup recovery.

### USB CDC Stream

The Flipper control/RPC and host-stream CDC ports serve different roles. Discover them after app launch. Keep capture through teardown and `loader close`; verify framed export sequence, size, checksums and completion. See [transport limits](docs/current_hardware_bandwidth_constraints.md) and [run-action](.agents/skills/run-action/SKILL.md).

## Action Catalog

The current [architecture](docs/flippergotchi_architecture.md) and [action contract](docs/agent_action_contract.md) describe the implementation. Release admission follows the current profile and [first-release scope](docs/first_public_release.md). Keep automatic observation passive.

## Run Actions

Use [run-action](.agents/skills/run-action/SKILL.md) for a supported measurement with explicit operator authorization. Record the runtime identity and capability check before the action, the complete result and radio restoration afterward. Keep raw logs private.

## Pull & Analyze Logs

Use [analyze-logs](.agents/skills/analyze-logs/SKILL.md) and the [analysis index](analysis/README.md). Keep real measurements, synthetic fixtures and simulation results separate. Exported telemetry pseudo-PCAP represents structured records, while actual raw captures have their own format and privacy requirements.

## Validation & Experiments

Run the following offline checks from the repository root:

```bash
python tools/check_doc_links.py
python tools/check_reward_parity.py
python tools/check_no_secrets.py
python tools/audit_release_privacy.py --fail-on-current-sensitive
python tools/check_source_provenance.py --fail-on-g5-advisory
python -m unittest discover -s tests -p "test_*.py" -v
```

Use [validation matrix](docs/flippergotchi_validation_matrix.md) and [experiment index](experiments/README.md) for measured results. Record exact binary and source identities, distinct boots, uptime, unanswered commands, actual peer exchanges, heap minima, errors, cleanup and evidence hashes. RC1-2 endurance uses the existing 3,600 s and 60,000 B floors. Requalify affected gates when executables or configuration change.

For scheduler research use the [optimization specification](AUTONOMOUS_AGENT_OPTIMIZATION.md), [experiment design](experiments/ab_multilocation/README.md) and [Walk Survey contract](docs/walk_survey.md). The existing paired-trial scientific acceptance criteria remain in those documents; short engineering regressions and host-side tests do not establish comparative field performance.

## Local agent state

Shared skills live under `.agents/skills/` and use the same terminology as this file. Keep private notes, execution plans, scratch output and tool-specific caches outside the shared documentation tree. Legacy local agent records remain ignored and are included in backup and history-audit rules.
