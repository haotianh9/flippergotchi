# FlipperGotchi v0.6 Architecture

FlipperGotchi v0.6 is a unified action-driven UART application for Flipper Zero plus an ESP32
Marauder board. The Flipper app does not implement Wi-Fi packet processing itself. It sends
bounded Marauder-compatible text commands, parses the subset of text telemetry it understands,
stores raw and structured logs on the Flipper SD card, and mirrors structured NDJSON to the host
USB side.

The important architectural change in v0.6 is that `AP Scan`, sniffing, CSI, router monitoring,
validation, and deauth are all first-class actions in one catalog. There is no longer a `Legacy`
vs `Sensing` split inside the runtime model.

## Unified Action Catalog

The action registry now defines one shared catalog with per-action metadata:

- `id`, `name`, `short_name`, `strategy`
- `category`
- `transport_kind`
- `output_kind`
- `risk_level`
- `manual_allowed`
- `auto_allowed`
- `requires_profile`
- `requires_allowlist`
- `capability_flags`
- `writes_windows`
- `uses_scheduler`

The shipped categories are:

- `Discovery`: Auto Agent, AP Scan, Beacon Sniffer, Packet Sniffer, Scheduler Benchmark, Tracked AP
- `CSI`: Passive CSI Summary, Passive CSI Raw, Router CSI Summary, Router CSI Raw
- `Router`: Router Link Check
- `Active`: Active Validation, Active Deauth Trial
- `Utility`: WiFi Profiles, Logs/Session

The on-device UI is one action browser:

- left/right: previous or next action inside the current category filter
- up/down: previous or next category filter
- `OK`: start or stop the selected action
- long left/right on passive CSI actions: adjust the fixed passive CSI channel

## Core Services

### Action Registry

`flipper_app/services/action_registry.c/.h` is the catalog authority. It replaces the older split
between the module catalog and the sensing catalog.

### Action Execution

`flipper_app/flippergotchi.c` now dispatches actions through one execution path:

- direct command worker for simple one-shot UART actions such as AP Scan and Beacon Sniffer
- router/CSI worker for passive CSI, router link checks, and router CSI runs
- active-trial worker for bounded owned-network deauth
- integrated auto worker for Auto Agent and Scheduler Benchmark

Every action run writes:

- raw UART log
- telemetry JSONL
- action metadata JSONL
- optional window JSONL when the action produces scheduler windows

### Capability State

`flipper_app/services/capability_state.c/.h` tracks additive firmware features announced by:

- `FGCAP API:2 FLAGS:CSI,WIFI_SESSION,LINK_RSSI,RAW_CSI`

Capability state is used by manual router actions and by the auto-policy engine.

### Router Session API

`flipper_app/services/router_session.c/.h` owns Flipper-side router session command building.
Durable Wi-Fi profiles stay on the Flipper SD card; the selected profile is staged into the ESP32
only for the active router session.

Preferred session commands:

- `wifi -connect -n <ssid> -p <password>`
- `wifi -maintain -ping <hz> -rssi <hz>`
- `wifi -status`
- `wifi -disconnect`

Fallback compatibility:

- `join -s`

### Telemetry API

`flipper_app/services/telemetry_parser.c/.h` normalizes:

- AP scan lines
- beacon sniff lines
- `CSI_SUM`
- `FGCAP`
- `RSSI_LINK`
- `WIFI_STATUS`
- `WIFI_EVENT`

Structured telemetry now records:

- `category`, `transport_kind`, `output_kind`, `risk_level`
- `action`, `strategy`, `stage`, `policy_reason`
- `active_channel`, `reported_channel`, compatibility `channel`, and `channel_mismatch`
- `rssi`, `bssid`, `ssid`, `dwell_ms`
- CSI summary fields
- router/link/session state fields
- capability flags

### Host Stream API

`flipper_app/services/host_stream.c/.h` mirrors structured NDJSON over the Flipper host USB CDC
interface. It does not mirror full raw CSI.

### Auto Policy API

`flipper_app/services/auto_policy.c/.h` replaces the old hard-coded automation sequence with an
action-selection policy.

The integrated auto agent:

1. probes firmware capabilities with `fgcap`
2. bootstraps with `AP Scan` when no channel candidates exist
3. defaults to scheduler-driven passive observation
4. periodically injects passive CSI summary
5. adds router link checks and router CSI summary when a Wi-Fi profile is selected and the
   firmware supports `WIFI_SESSION`
6. may add active validation or deauth only when those actions are configured and explicitly
   marked auto-eligible

Every auto decision carries an explicit `policy_reason`, which is written into action metadata,
telemetry, and window records.

`Scheduler Benchmark` uses the same policy engine but with router and active escalation disabled.

## Scheduler

`flipper_app/services/channel_scheduler.c/.h` remains the passive discovery backbone. It learns
channel candidates from parsed scan and beacon telemetry, scores windows, tracks novelty and
coverage, and chooses the next passive sniff target.

Actions that set `uses_scheduler=true` consume scheduler state directly instead of maintaining a
separate channel list.

## Current Action-State Notes

Two action-state details are important for honest v0.6 validation:

- manual scheduler-backed actions such as `Beacon Sniffer` and `Packet Sniffer` now bootstrap
  themselves with a bounded `AP Scan` when they are launched cold and no channel candidates exist
  yet. That keeps the unified action surface usable from the host helper and from one-shot manual
  runs without forcing the operator to prime scheduler state first.
- `Packet Sniffer` is now configured as a real `sniffraw` action. Its main structured output is the
  on-device window record, which tracks `probes`, `data_frames`, and `eapol` line-hint counters on
  the selected channel.
- `Active Validation` is now a distinct fixed-channel validation workflow rather than a `scanall`
  placeholder. It stages a chosen channel, runs bounded `sniffbeacon`, and records explicit
  validation phases plus whether the expected target was actually observed.

## Active Boundaries

Active actions remain first-class actions, but they stay bounded and explicit:

- `Active Validation` defaults to no allowlist in v0.7 and remains passive on the air
- compile-time allowlist still applies to `Active Deauth Trial`
- deauth duration is capped
- auto use is separately gated by `FLIPPERGOTCHI_AUTO_ALLOW_ACTIVE_VALIDATION` and
  `FLIPPERGOTCHI_AUTO_ALLOW_ACTIVE_DEAUTH`

The default owned-network deauth target now points at:

- SSID: `<redacted-target>`
- BSSID: `<redacted-bssid>`
- channel: `1`

## ESP32 API Surface

The preferred additive Flipper-to-ESP32 API is:

- `fgcap`
- `wifi -connect -n <ssid> -p <password>`
- `wifi -status`
- `wifi -disconnect`
- `wifi -maintain -ping <hz> -rssi <hz>`
- `csi -start/-status/-stop` with `-duration` and `-filter-mac`

The firmware still preserves older Marauder commands as compatibility fallbacks.

## Log Outputs

### Raw UART log

Unmodified received UART bytes, including manual status lines and sampled raw CSI.

### Telemetry JSONL

Per-event structured records for:

- AP observations
- beacon observations
- CSI summary
- firmware capabilities
- router link RSSI
- router session status and lifecycle

### Action JSONL

Per-run and per-auto-cycle action metadata including:

- selected action
- category, transport, output, risk
- manual/auto eligibility
- allowlist/profile status
- `policy_reason`
- raw/telemetry/window log paths

### Window JSONL

Scheduler dwell-window records plus score breakdowns and `policy_reason`.

## Verification Model

v0.6 should be verified action-by-action, not mode-by-mode. The matching validation plan is in
`docs/flippergotchi_v0_6_experiments.md`, which now acts as the v0.6 action verification matrix.
