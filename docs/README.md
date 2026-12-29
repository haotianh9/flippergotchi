# Documentation index

Read the same-page bilingual repository README first: [English](../README.md#readme-english) / [简体中文](../README.md#readme-zh-cn). Each technical document below has a
single responsibility; links, not copied status tables or competing roadmaps, connect them.

## Public release preparation

- [Publication privacy and same-repository cleanup](publication_privacy.md): historical raw evidence, private working notes, all-ref cleanup and release gate.

- [S3 Unified RC1 / first public release](first_public_release.md): sole owner of alpha scope, acceptance and publication gates; does not replace the R0–R10 roadmap.
- [Unified low-power TX contract](low_power_radio_tx.md): hardware-supported standard communication, nominal power policy and qualification limits; linked to RC1–RC4.
- [Quickstart (draft)](quickstart.md): user-facing installation and first measurement; candidate-specific steps remain to be verified.
- [Changelog](../CHANGELOG.md), [contributing](../CONTRIBUTING.md), [security](../SECURITY.md) and [third-party notices](../THIRD_PARTY_NOTICES.md).

## System design and execution

This is the developer/maintainer entrance, not the end-user installation path. The [quickstart](quickstart.md) is the user entrance. Optional [learning materials](../learning/README.md) remain on the same default branch, without duplicating firmware or requiring users to follow lessons.

| Question | Authoritative source |
| --- | --- |
| What is the next system milestone and eventual unified architecture? | [Radio OS roadmap](sdr_lte_integration_plan.md), [post-release plan](sdr_lte_integration_plan.md#9-post-release-development-plan) and historical R0–R10 in §8 |
| What does the current FAP / ESP32 actually implement? | [Implemented architecture](flippergotchi_architecture.md) |
| Which functions are hardware-accepted, partial, or open? | [Validation matrix](flippergotchi_validation_matrix.md) |
| How are current hardware images built, deployed and recovered? | [Hardware development guide](current_hardware_development_guide.md) |
| Where are the 3D-printed S3 enclosure CAD, STL/3MF plates, and BOM? | [ESP32-S3 backpack enclosure](../hardware/s3_backpack/README.md), [CAD attribution](../hardware/s3_backpack/ATTRIBUTION.md) |
| Which dependencies and firmware images exist? | [firmware/](../firmware/README.md), [Flipper app](../firmware/flipper_app/README.md), [ESP32 index](../firmware/esp32_firmware/README.md), [Unified S3](../firmware/esp32_firmware/unified/README.md), [pins](../firmware/esp32_firmware/DEPENDENCIES.md) |
| Which upstream source checkouts are available for optional study and independent reference experiments? | [Nine peer vendor references](../vendor/README.md), [code provenance and licenses](../THIRD_PARTY_NOTICES.md) |
| Where should new code live? | [Project structure](../PROJECT_STRUCTURE.md), [tools/](../tools/README.md), [analysis/](../analysis/README.md), [tests/](../tests/README.md) |
| How should an agent run approved work? | [AGENTS.md](../AGENTS.md), [shared skills](../.agents/skills) |

## Experiments and contracts

| Subject | Authoritative source |
| --- | --- |
| Independent S2/S3 RF benchmark design (E01–E25) | [RF characterization campaign](rf_characterization_campaign.md) |
| Actual experimental evidence | [Experiment index](../experiments/README.md), [SDR/R0 evidence](../experiments/sdr_integration/README.md) |
| Current autonomous behavior | [Agent scope](../AUTONOMOUS_AGENT.md), [action contract](agent_action_contract.md) |
| Wi-Fi scheduler objective and research | [Optimization specification](../AUTONOMOUS_AGENT_OPTIMIZATION.md) |
| Long-run passive data collection and comparison | [Walk Survey](walk_survey.md) |
| Transport throughput and retention limits | [Hardware bandwidth constraints](current_hardware_bandwidth_constraints.md) |
| Stop, disconnect and fault recovery | [Radio-state acceptance](radio_state_restore_acceptance.md) |
| Data ownership, raw captures and fixtures | [Evidence policy](evidence_policy.md) |

The Radio OS roadmap is a forward **plan**, not an implementation inventory. The RF
campaign is the detailed experimental design, not an alternative roadmap. The existing
Wi-Fi agent research and lesson completion remain separate workstreams.

## Reports

[flippergotchi_report.tex](flippergotchi_report.tex) is the stable LaTeX report template.
The existing offline writer regenerates analysis fragments using an actual retained run:

```sh
python analysis/write_flippergotchi_latex_report.py <pull_dir> --full-summary <summary.json> --long-summary <long_summary.json>
```

Compile the template with the existing LaTeX workflow after generating the fragments.
[generated/](generated) contains derived report fragments and historical measurement
summaries, not editable sources of current implementation truth.

## Historical and learning references (optional)

Published lessons should be curated, version-linked and usable with reviewed summaries or synthetic examples. Personal progress logs, private agent records and raw identifying evidence belong outside the public repository. No learning branch is required; release downloads are selected artifacts, not the complete curriculum.

- [November 20 experiment design](next_experiments_2026-11-20.md): dated Wi-Fi/UART campaign; use current evidence and Walk Survey for status.
- [Historical simulation note](archive/flipper_test_simulation.md): superseded pre-hardware planning artifact; see [docs/archive/](archive/README.md) (not an operating guide).
- [Learning track](../learning/README.md): current curriculum, distinct from future radio research.
- [Authorized assessment research index](../pentest/README.md).

Keep original measurements and dated reports unchanged; update their interpretation in
the validation matrix, not by retroactively editing experimental results.
