# FlipperGotchi

FlipperGotchi is a Flipper Zero application for Wi-Fi observation, owned-link measurements and
receive-only physical-layer sensing. The Flipper owns the action catalog, operator controls,
logging and USB export. The current ESP32-S2 backends are separate firmware images: the owned
Marauder-compatible image and an independently built ESP-SDR UART bridge. A unified radio
firmware is a future research goal: one S3 runtime with task-based Wi-Fi/BLE, SDR, LTE and 5G NR services, automatic RF resource arbitration and no normal reboot or user-visible firmware-mode switching.

> **Document scope.** This README is the onboarding entry point. Service ownership lives in
> [`docs/flippergotchi_architecture.md`](docs/flippergotchi_architecture.md); current autonomous
> behavior and the next milestone live in [`AUTONOMOUS_AGENT.md`](AUTONOMOUS_AGENT.md).

## Current status (2026-12-23; hardware evidence through 2026-12-20)

| Track | Status |
| --- | --- |
| Marauder v1.0 | Main Wi-Fi functions hardware-validated |
| Walk Survey | Implemented; long-run reliability and confirmatory A/B open |
| ESP-SDR Phase 1 | S2 direct USB receive-only hardware pass |
| ESP-SDR Phase 2 | 30 repeated Flipper UART actions passed |
| Independent S2/S3 RF baselines / R0–R1 | Both boards available; S3 can connect to Flipper per operator; measurement and S3 bring-up open |
| Unified Radio OS R0 | Offline SDK, memory and image-size baseline collected; pure-IDF direction selected; common image not built |
| R1–R10 / unified Wi-Fi, SDR, LTE and NR | Not yet accepted; S3 bring-up and minimal no-reboot Wi-Fi/RX-SDR proof are the next gates |

FAP version remains 1.0; development is on `master`. The [validation matrix](docs/flippergotchi_validation_matrix.md)
owns acceptance status, and the [Radio OS roadmap](docs/sdr_lte_integration_plan.md) owns future gates.

## Dual-Track Structure

This project is organized into two complementary tracks:

- **`pentest/`** — Autonomous penetration testing tools (auto-agent, active scan, EAPOL capture, deauth, directed scan)
- **`learning/`** — Educational tools (three cluster notes, study guides, Wireshark exports, validation baselines)

Shared infrastructure remains at the root: `firmware/flipper_app/`, `firmware/esp32_firmware/`, `tools/`, `vendor/`.
See `PROJECT_STRUCTURE.md` for the full layout.

## FlipperGotchi v1.0

> **Version.** FAP `1.0` (`application.fam` `fap_version` + `FLIPPERGOTCHI_APP_VERSION` in
> `services/app_config.h`). Built and hardware-validated on real hardware via the Flipper control CDC
> port (**COM5**) on 2026-10-18 (smoke test) and 2026-10-19 (full v1.0 re-validation — 5 runs, all
> PASS). Owned-Link, Protocol-Lab, and the unified v1.0 clean-state / resource-safety guarantees are
> the headline Phases 4/5/6 delivery. Phase 1 outcome / health monitoring is now **implemented**
> (timeout + UART-overflow/parser-error accounting + fault backoff; normal paths hardware-verified,
> and the `error`/RX-overflow branch was observed on COM5 on 2026-11-08). See
> `AUTONOMOUS_AGENT_OPTIMIZATION.md` for the honest, itemised phase status: a first single-location
> A/B pilot ran on 2026-11-08 but the multi-location experiment needed for a discovery win is **still
> open** (1/3 locations).

The app uses one unified action catalog instead of separate `Legacy` and `Sensing` families.
Every first-class function is exposed through the same action browser and logging path. The current
UI is a two-level menu: outer modes for navigation, then inner action selection inside each mode.

- `Auto`: Auto Agent, Scheduler Benchmark, Walk Survey — *Survey mission*
- `Walk`: Walk Survey, UART Stress Sink — *Survey mission, one-start passive capture / diagnostic sink*
- `SDR`: SDR Spectrum, SDR Power, SDR IQ Snapshot — *manual receive-only, Survey context; ESP-SDR bridge required*
- `Discovery`: AP Scan, Beacon Sniffer, Packet Sniffer, Tracked AP, Targeted Beacon Sniffer, EAPOL Capture Manual — *Survey*
- `CSI`: Passive CSI Summary, Passive CSI Raw, Router CSI Summary, Router CSI Raw — *Survey*
- `Connect`: Router Link Check, Router Speed Test — *Survey*
- `Active`: Active Scan, Directed Active Scan, EAPOL Capture Deauth Lab, Active Deauth — *Survey*
- `Utility`: WiFi Profiles, Logs/Session, Help — *Survey*
- `Owned Link`: Owned Link Agent (autonomous), Router Link Check, Router Speed Test, Router CSI Summary — *Owned Link mission, router-transport only*
- `Protocol Lab`: Protocol Lab Agent (autonomous, authorization-gated, passive-only), EAPOL Capture Manual — *Protocol Lab mission*

**Missions.** The ten outer modes resolve to three missions; manual actions do not thereby become autonomous. The mission is selected by
the operator — never inferred from what an action observed:

- **Survey** (default for `Auto`/`Walk`/`SDR`/`Discovery`/`CSI`/`Connect`/`Active`/`Utility`): environment
  observation with no password and no operator-supplied mission target. Survey Auto may additionally
  select a ready router-link action or an authorization-gated `Active Deauth Trial`; see the contract
  below.
- **Owned Link**: a router-transport-only loop that connects to the owner's profile AP, maintains the
  link, and measures it. It never injects toward third parties.
- **Protocol Lab**: a passive-only, authorization-gated loop for observing one stated protocol
  behaviour. It cannot transmit anything the operator did not explicitly authorize (see below).

The mission *kind* follows the user's selected outer mode. A mission can therefore never silently
promote itself into a different, broader one.

Current on-device controls:

- outer menu: `Up/Down` change mode, `OK` opens mode
- inner action view: `Left/Right` change action, `OK` starts, `Back` returns to outer menu
- parameter pane: hold `OK` to open, `Up/Down` select parameter, `Left/Right` edit numeric/toggle values, `OK` edits text fields, `Back` closes
- `Utility -> Help`: on-device button/function reminder for the two-level menu

The current parameter pane exposes real per-action controls where they make sense, including:

- fixed channel for channel-sensitive sensing actions such as `Beacon Sniffer`, `Packet Sniffer`,
  `Passive CSI`, `Targeted Beacon Sniffer`, `EAPOL Capture Manual`, and `Active Scan`
- duration / dwell / trial time for most runnable actions
- `Router Speed Test` duration and `TCP on/off`, persisted through the SD-backed speed-test config
- `Router Speed Test` `target IP / UDP port / TCP port`, edited on-device through the text-input view
- owned-target fields for `Directed Active Scan`, `Targeted Beacon Sniffer`, `EAPOL Capture Manual`,
  `EAPOL Capture Deauth Lab`, and `Active Deauth`, including `SSID / BSSID / client MAC / channel`

Runtime and analyzer semantics still come from `transport_kind`. RF transmission status is derived
from `transport_kind` instead of being stored as a separate `active_rf` field.

The integrated auto agent is now a policy engine over that same catalog. It probes capabilities
with `fgcap`, bootstraps channel discovery with `AP Scan`, runs scheduler-based passive observation,
injects passive CSI summary periodically, and can add router or active actions only when they are
configured and explicitly auto-eligible.

## Repo Layout

Code is separated by **where it runs**:

- `firmware/` — device-side code
  - `firmware/flipper_app`: Flipper Zero app source and services
  - `firmware/esp32_firmware/ESP32Marauder`: local Marauder clone based on your fork, with the
    additive CSI and Wi-Fi session API changes
  - `firmware/esp32_firmware/sdr_bridge`: owned build-time overlay for the pinned ESP-SDR upstream
  - `firmware/usb_cdc_probe`, `firmware/usb_csi_probe`: ESP32 bring-up probe sketches
- `tools/` — host ↔ hardware: build, flash, push, pull, run actions, live stream, provisioning
- `analysis/` — on-computer analysis: log analyzer, Wireshark export/inspect, raw 802.11 handshake
  extractor, guardrailed own-network handshake audit, LaTeX report, and the scheduler
  calibration/replay tools (`calibrate_scheduler.py`, `replay_scheduler.py`)
- `experiments/` — retained run data: dated `flipper_sd/devrun_*` bundles, the lesson data
  manifest, the randomised A/B harness (`ab_multilocation/`), and
  `experiments/scheduler_optimization/` (the auto-agent improvement record)
- `vendor/` — upstream reference trees kept read-only: `ESP32Marauder`, `FZEasyMarauderFlash`,
  `blackmagic-esp32-s2`, `flipperzero-firmware`, `flipperzero-wifi-marauder`,
  `unleashed-firmware`, `esp-sdr`, `NoModem`
- `docs`: shared cross-cutting docs (architecture, validation matrix, hardware guide), the main
  LaTeX report template, and generated report fragments under `docs/generated`
- current source-of-truth entry points:
  - `docs/flippergotchi_architecture.md` — system layers, service inventory, outer modes,
    ESP32 command/telemetry surface
  - `docs/flippergotchi_validation_matrix.md`
  - `docs/current_hardware_development_guide.md` — hardware roadmap, deployment workflow, next
    implementation order
  - `docs/current_hardware_bandwidth_constraints.md`
  - `docs/next_experiments_2026-11-20.md` — current progress and the Experiment 1–4 validation
    roadmap (Q1/Q2/Q3), with the 2026-11-20 UART diagnostic hardware result
  - `docs/walk_survey.md` — one-start, strictly passive Walk Survey (Issue #1): schema v2/v2.1,
    pseudonymous export, AB/BA crossover, framed v2 archive, offline capture classification,
    co-primary metric, UART stress tooling, one-command offline bundle review, analysis gates and limits
  - `docs/sdr_lte_integration_plan.md` — ESP-SDR Phase 1/2 completed on ESP32-S2; next milestone
    is the §8 Unified Radio OS feasibility work (S3 bring-up, common SDK, static memory layout,
    raw-ADC/Wi-Fi coexistence). Revised R0–R10 incorporates newmodem/NR, shared DSP and task kernel, independent lab/reference equipment and measured acceptance. Authorized cellular TX remains lab-gated.
  - `docs/rf_characterization_campaign.md` — canonical 7-stage / 25-experiment S2/S3 RF benchmark
    (E01–E25): hardware/transport baselines, common-source Wi-Fi and SDR tests, IQ/FFT performance,
    Flipper overhead, unified-firmware regression, and the first-round E01–E05/E11 checklist.
  - `docs/radio_state_restore_acceptance.md` — hardware evidence for stop / disconnect / router
    fallback / crash recovery, including startup `stopscan` and `radio_state` events
  - `pentest/docs/auto_agent_data_summary.md`
  - `AUTONOMOUS_AGENT.md` — current autonomous behavior and the Walk Survey milestone
  - `AUTONOMOUS_AGENT_OPTIMIZATION.md` — objective, time scales, and the improvement plan
  - `AGENTS.md` — instruction set for any AI agent working on this repo

## Flipper-Side Services

The v1.0 app is organized around explicit subsystems — the canonical per-file inventory with roles
lives in [`docs/flippergotchi_architecture.md`](docs/flippergotchi_architecture.md). Highlights:

- `action_registry.c/.h`: unified action catalog — 28 actions with category, transport/output kind,
  risk, manual eligibility, profile/allowlist requirements
- `auto_policy.c/.h`: integrated auto-agent selection policy (readiness ladder + belief survey)
- `agent_belief.c/.h`: per (instrument, channel) belief state and value-per-second scoring
- `mission_state.c/.h`: three-mission model (Survey / Owned Link / Protocol Lab); the mission kind
  follows the operator's selected outer mode and is never inferred from observations. The `Walk`
  outer mode uses Survey with `passive_only = true`
- `channel_scheduler.c/.h`: information-gain channel scoring, next-channel selection, dwell choice
- `telemetry_parser.c/.h`: AP/beacon/CSI/router capability and status parsing
- `capability_state.c/.h`: `fgcap` feature tracking
- `sdr_session.c/.h`: manual SDR session formatting and response parsing
- `walk_session.c/.h`: passive long-duration survey state

## ESP32 API

The preferred additive Flipper-to-ESP32 API and the ESP32→Flipper structured lines are listed in
[`docs/flippergotchi_architecture.md`](docs/flippergotchi_architecture.md). The firmware still
keeps older Marauder commands available, including `join -s` as a fallback compatibility path.

## Flipper Wi-Fi Ownership

Durable Wi-Fi profiles live on the Flipper SD card in
`/ext/apps_data/flippergotchi/wifi_profiles.txt`. The selected profile is staged into the ESP32 only
for the active router session. Passwords must not be mirrored into raw logs, host NDJSON, UI text,
or reports.

Owned-target runtime config now also lives on Flipper SD in:

- `/ext/apps_data/flippergotchi/active_targets.txt`
- `/ext/apps_data/flippergotchi/router_speed_test.txt`

The owned-network active trial defaults live in `app_config.h`
(`FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID/BSSID/CHANNEL` primary, `_2` variants secondary) and are
overridable at runtime through `/ext/apps_data/flippergotchi/active_targets.txt`. Edit the header
to change the stored defaults.

Active use in the auto-agent is governed by the registry's per-action `auto_eligible` flag plus
runtime readiness (selected profile, router session, allowlist, capabilities, scheduling interval,
fault backoff) and mission-specific gates. There are no compile-time enable/disable flags, but most
manual actions are deliberately not auto-eligible; the authoritative table is
[`docs/agent_action_contract.md`](docs/agent_action_contract.md).

### Authorization & Mission Safety

The three missions are deliberately narrow and code-enforced. Authorization is **never** inferred
from observation — seeing a BSSID never makes it a valid active target.

- **Survey** needs no authorization for passive/router observation. In the Auto ladder it may also
  choose `RLink`/`CSIRSum` when a router session already exists, and `Active Deauth Trial` only when a
  validated owned-target trial plan is ready. These gates are listed in the authoritative
  [`docs/agent_action_contract.md`](docs/agent_action_contract.md).
- **Owned Link** is router-transport-only. Its loop connects only to the owner's selected profile AP
  and never injects toward third parties.
- **Protocol Lab** is *passive-only* and *double-gated*:
  1. `requires_allowlist` is inherited from the active-trials action family and resolves against the
     default lab targets, so it is permissive by design — **not** the blocking control.
  2. `protocol_lab_authorized` is the decisive gate. It is set only by a deliberate **manual EAPOL
     capture** in the current session, or by a persisted `protocol_lab_authorized=1` line in
     `active_targets.txt`. Without it the Protocol Lab loop refuses to run and stops.
- **Active Deauth** and **EAPOL Capture Deauth Lab** are bounded, owned-network-only trials with
  separate logs. In the **Survey / Auto** policy ladder, `Active Deauth Trial` is one step: it is
  auto-eligible only when a validated owned-target trial plan is ready (`active_deauth_ready`, seeded
  from the `app_config.h` lab defaults or `active_targets.txt`), and it is capped at ≤ 10 s. It is
  never reached from the **Owned-Link** or **Protocol-Lab** mission loops, and `EAPOL Capture Deauth
  Lab` is not in the ladder at all. A high reward signal can never widen the permission set or bypass
  the allowlist. The authoritative per-action permission table is
  [`docs/agent_action_contract.md`](docs/agent_action_contract.md).

The config file is `active_targets.txt` (not `.cfg`) at `/ext/apps_data/flippergotchi/`, loaded by
`flippergotchi_active_targets_config_load`.

## Main Config

Edit [app_config.h](firmware/flipper_app/services/app_config.h) for:

- action command strings
- dwell times
- passive CSI channel default
- auto-agent scheduling intervals
- owned-network active trial BSSID/channel/duration
- canonical report basename

## Build

Build the Flipper app:

```powershell
cd firmware/flipper_app
ufbt
```

Or build the Marauder v1.0 release artifacts in one pass (the helper script keeps its historical
`v08` name):

```powershell
powershell -ExecutionPolicy Bypass -File tools\build_v08_release.ps1
```

The full ESP32 build profiles (validated Flipper runtime + USB-debug), the release packaging and
the field update path are documented in
[`docs/current_hardware_development_guide.md`](docs/current_hardware_development_guide.md).

One hardware caution kept here because it cost real debugging time: on the current board the
Flipper-path image built with `-DMARAUDER_DEBUG_USB_BOOT` is the validated end-to-end runtime
image; the flagless experimental build still hits `BROWN_OUT_RST` loops during Flipper-path smoke
tests, so it is not the default deployment profile.

The separate SDR build targets are documented in the [hardware guide](docs/current_hardware_development_guide.md)
and [firmware dependencies](firmware/esp32_firmware/DEPENDENCIES.md). The Marauder release bundle
is not an SDR or unified firmware image.

## Default Update Path

The validated **Marauder** field update path is:

- `computer USB -> Flipper`
- `Flipper UART/GPIO -> ESP32`
- Flipper app installed as `/ext/apps/GPIO/flippergotchi.fap`
- ESP32 flashed from Flipper `ESP Flasher`

The helper flow:

```powershell
python tools\package_esp_flasher_bundle.py --build-dir C:\fg\b_flipper_uart_dbg
python tools\push_v08_release_to_flipper.py
```

That stages (the flasher bundle folder keeps its historical `flippergotchi_v0_8` name; the FAP
inside is the current v1.0 build):

- `/ext/apps/GPIO/flippergotchi.fap`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/esp32_marauder.ino.bootloader.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/esp32_marauder.ino.partitions.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/Firmware.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/README.txt`

Direct USB is a Marauder development fallback and was also used for ESP-SDR bring-up. Each
backend has distinct build and recovery procedures; see the hardware guide.

## Host USB Stream

While the app is running, the Flipper exposes two USB CDC interfaces on Windows:

- **COM5 — control/RPC**: CLI keys, artifact pull, `loader open` / `loader close`.
- **COM6 — host stream**: structured NDJSON mirror and framed SD-file export.

Port numbers are examples; auto-detection or Device Manager should decide, and the host-stream CDC
may re-enumerate after the app launches. NDJSON is split into 63-byte writes because the USB
endpoint is 64 bytes; the firmware also applies a bounded 30 ms wait when mirroring each line.

For a live stream, use the host-stream port, not the control port:

```powershell
python tools/listen_flippergotchi_stream.py --port COM6 --out experiments\live\flipper_stream.ndjson --tee
```

The preferred PC-driven path is `run_flippergotchi_action.py --capture-stream`: it launches the app
first, then verifies/retries the stream port, and keeps capture through worker teardown and
`loader close`. Raw CSI is still not mirrored live; it remains in the Flipper SD raw session log.

Framed file export uses the same stream CDC with the `fgc-file-v2` contract: `HELLO` with a protocol
version, `BEGIN` with `offset` and `prefix_crc32`, absolute `DATA` offsets, and CRC32/MD5 checks
before any device deletion. See [`docs/walk_survey.md`](docs/walk_survey.md) for archive commands
and resume semantics.

Radio state is restored explicitly after stop, disconnect, app exit, or crash. Normal stops log
`stop-command` / `worker-idle`; the next boot after an unclean exit logs `startup-recovery` and
sends one `stopscan`. Router teardown stays worker-owned and records the actual
`disconnect_command` (`wifi -disconnect` for API v2, `stopscan` for legacy/fallback). The hardware
checklist is [`docs/radio_state_restore_acceptance.md`](docs/radio_state_restore_acceptance.md).

## Developer Loop

For day-to-day app and UART-side validation, you can keep this wiring in place:

- `computer --USB--> Flipper`
- `Flipper --UART--> ESP32`

Use the helper below to launch one FlipperGotchi action from the PC, wait for it to run, capture
the host NDJSON stream if desired, and then pull just the fresh session artifacts:

```powershell
python tools/run_flippergotchi_action.py `
  --action CSIPSum `
  --wait-seconds 20 `
  --capture-stream
```

This writes a timestamped run folder under `experiments/flipper_sd/devrun_*` containing:

- the newest pulled `session_*.log`
- the newest pulled `session_*.jsonl`
- the newest pulled `module_*.jsonl`
- the newest pulled `windows_*.jsonl` when the action writes scheduler windows
- `start_debug.txt`
- optional live `host_stream.ndjson`
- `run_info.json`

This is the recommended path for unattended `computer -> Flipper -> ESP32` validation.

These host tools require `pyserial`. If the default Python does not have it, use the ufbt-bundled
Python, for example:

```powershell
& "$env:USERPROFILE\.ufbt\toolchain\x86_64-windows\python\python.exe" `
  tools\run_flippergotchi_action.py --action CSIPSum --wait-seconds 20 --capture-stream
```

The historical action-by-action baseline snapshot is tracked in
`experiments/flipper_sd/validation_snapshot_2026-05-23.md`. Newer accepted lesson-tail captures now
also live beside the corresponding lesson notes under `learning/notes/<cluster>/data/<topic>/`,
including the accepted manual reconnect EAPOL path and accepted `Lesson 20A/20B` router-link
performance bundles from `2026-06-17`.

## Evidence and Data Policy

Raw JSONL/PCAP/CSV captures are gitignored, so a fresh clone has manifests but no hardware
captures. See [`docs/evidence_policy.md`](docs/evidence_policy.md) for the three-layer model
(canonical raw runs, tracked synthetic test fixtures, teaching references) and
`python tools/verify_evidence_manifest.py` for integrity checks.

## Wi-Fi Study Guide

If you want to use the retained current-hardware evidence as a theory-first Wi-Fi learning path,
start with:

- `learning/study_guides/flippergotchi_wifi_study_plan.md`
- `learning/study_guides/flippergotchi_wifi_study_template.md`
- `docs/current_hardware_development_guide.md`
- `docs/current_hardware_bandwidth_constraints.md`
- `learning/study_guides/future_extensions.md`
- `learning/notes/README.md`
- `experiments/flipper_sd/README.md`
- `experiments/flipper_sd/validation_snapshot_2026-05-23.md`

The study guide is designed around the retained `devrun_*` folders, copied lesson data bundles, and
historical validation baselines, so you can learn from the already-validated data before deciding
whether any fresh capture is necessary. The
`learning/notes/` folder further organizes that retained evidence into three cluster
documents — *RF & Packet Discovery*, *Owned Link & Security Audit*, and *Scheduler & Automation* —
each merging the relevant lessons into one narrative with theory focus and exact retained files.

The current course boundary is intentionally narrow: it uses only the current `Flipper Zero`,
current ESP32 Wi-Fi board, current v1.0 app, current owned Marauder-compatible firmware, Flipper
SD, and the Windows analysis tools. Topics such as `GPS`, `ESP32-C5`, `LoRa`, `HaLow`, and
`openwifi` are future extensions, not part of the current lesson sequence.

The course also keeps a strict security boundary: it can document how to interpret retained
authorized Wi-Fi evidence when you already know your own network credentials, but it does not teach
recovering, guessing, or deriving Wi-Fi passwords from packet capture.

It also now includes a boundary lesson on what raw `802.11 monitor-mode` capture actually is, so
the difference between source RF evidence and the current `JSONL / pseudo-PCAP` analysis artifacts
is explicit.

The later lesson notes also explain, at a high level, why Wi-Fi passwords are not directly present
in retained packet evidence and why the study path stops at protocol intuition rather than password
testing workflows.

There is also now an experiment-oriented follow-on lesson for passive client evidence, built around
repeating `Packet Sniffer` at the same location and manually toggling your own devices' Wi-Fi state
to study when `probe`, `EAPOL`, and `data frame` evidence actually appears.

The current-hardware lesson tail now already includes accepted local router-link performance
measurement: `Lesson 20A` covers `GOT_IP`, gateway ping, and `RSSI_LINK`, while `Lesson 20B`
extends that into receiver-assisted UDP throughput.

The current codebase now also includes:

- SD-backed router speed-test config via `tools/write_router_speed_test_config.py`
- grouped packet-repeatability experiment helper via `tools/run_packet_repeatability.py`
- additive `Active Scan / Directed Active Scan` action slots on the Flipper side

Those landed in v0.8 and remain current in v1.0. Their lesson status is now:

- `Lesson 15`: command path implemented, but still missing an accepted retained run with real
  `FGSCAN RESULT`
- `Lesson 19`: retained experiment bundle already captured
- `Lesson 20`: accepted retained `20A` and `20B` datasets already captured

A separate future study branch is also documented for:

- `Linux + monitor-mode USB adapter + Wireshark`

That branch is meant for later cross-validation against true raw wireless capture and is explicitly
kept outside the current Flipper/ESP32 hardware course.

One in-boundary supplement now exists as an implemented-but-not-yet-recaptured feature:

- `learning/notes/c1_rf_discovery/data/ap_discovery/`

The `fgscan` ESP32 command surface, the Flipper `Active Scan / Directed Active Scan` actions, and
the parser/analyzer plumbing now exist in `v1.0`. What is still missing is the fresh canonical
retained dataset that turns Lesson `15` into a fully recaptured current-hardware lesson.

`Targeted Beacon Sniffer` is part of the current course as an owned-target ground-truth step. `Active
Deauth` is treated as a controlled lab lesson with allowlist and duration bounds; in the Survey/Auto
policy ladder it is nevertheless auto-eligible once the owned-target plan is ready (see
*Authorization & Mission Safety* above).

## Current Hardware Priorities

The next system milestone is single-image Radio OS feasibility, not another user-facing firmware
switching workflow. S3 is the primary integration platform and S2 is the independent reference.
First establish [independent RF baselines](docs/rf_characterization_campaign.md)
and verify both Flipper transport paths. R0 common-SDK and static-memory work can run in parallel
with R1 S3 bring-up; accept integration only against retained standalone baselines. R2 minimal same-image Wi-Fi/RX-SDR resource lifecycle is the stop/go gate. Offline NR library and C/Rust ABI research may proceed in parallel; the complete R0–R10 roadmap and reference-project decisions are in the canonical integration plan (§8).

The separate Wi-Fi scientific workstream still requires reliable Walk Survey data, replay parity
and confirmatory multi-site comparisons before policy conclusions. The outstanding Wi-Fi
curriculum tasks remain open, but are not the Radio OS roadmap.

See the [Radio OS roadmap](docs/sdr_lte_integration_plan.md), [hardware guide](docs/current_hardware_development_guide.md),
[validation matrix](docs/flippergotchi_validation_matrix.md), and
[agent specification](AUTONOMOUS_AGENT_OPTIMIZATION.md).

Licensing: the root [LICENSE](LICENSE) is MITNC-1.0; upstreams retain their own licenses.
A combined distribution requires separate compatibility review before release.

## Unattended Flashing Boundary

The current hardware/software stack can automate action runs and telemetry collection over:

- `computer -> Flipper USB -> Flipper app -> ESP32 UART`

But it cannot make ESP32 reflashing fully unattended yet. Reliable unattended ESP32 flashing would
require additional hardware control of the ESP32:

- `IO0 / BOOT`
- `EN / RESET`

Once those two control lines are wired from Flipper GPIO to the ESP32 and exposed through a small
bridge/loader tool, the same PC-driven workflow could also force download mode and recover the ESP32
without manual button presses.

## Analyze Logs

Use a fresh export directory created by `pull_flippergotchi_logs.ps1`, for example:

```powershell
python analysis/analyze_flippergotchi.py experiments\flipper_sd\<pull_dir>
```

Other offline tools, same input shape:

| Need | Tool |
|---|---|
| Wireshark pseudo-PCAP export | `python analysis/export_wireshark.py <pull_dir> --out-dir <out>` |
| Inspect a retained raw 802.11 PCAP | `python analysis/inspect_raw_80211_pcap.py <pcap>` |
| Extract a WPA handshake to mode 22000 | `python analysis/extract_handshake.py <pcap> -o <out>` |
| Audit your own network's handshake | `python analysis/audit_handshake.py --capture <hc22000> --owned-bssid <mac> --i-own-this-network` |
| Calibrate the channel scheduler | `python analysis/calibrate_scheduler.py <pull_dir>` |
| Replay / compare scheduler policies | `python analysis/replay_scheduler.py <pull_dir>` |
| Compare reward compositions | `python analysis/replay_scheduler.py --validate-reward <pull_dir>` |

## Pull Device Logs

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\pull_flippergotchi_logs.ps1 -Analyze -Report
```

## Canonical Report

```powershell
python analysis/write_flippergotchi_latex_report.py `
  experiments\flipper_sd\<pull_dir> `
  --full-summary experiments\flipper_sd\<pull_dir>\analysis_summary.json `
  --long-summary experiments\flipper_sd\<pull_dir>\long_run_summary.json
```

This regenerates the data-driven LaTeX fragments:

- `docs/generated/flippergotchi_report_selected_dataset.tex`
- `docs/generated/flippergotchi_report_analysis.tex`

The stable report prose now lives directly in:

- `docs/flippergotchi_report.tex`

Then compile the final PDF from that template:

```powershell
pdflatex -interaction=nonstopmode -halt-on-error -output-directory .\docs .\docs\flippergotchi_report.tex
pdflatex -interaction=nonstopmode -halt-on-error -output-directory .\docs .\docs\flippergotchi_report.tex
```

That produces:

- `docs/flippergotchi_report.pdf`
