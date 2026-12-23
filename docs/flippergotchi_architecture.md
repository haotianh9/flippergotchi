# FlipperGotchi Architecture

This note describes the current `v1.0` architecture of the FlipperGotchi stack. The ten outer modes
resolve to three missions — Survey (default), Owned Link (router-transport only), and Protocol Lab
(passive-only, authorization-gated).

Use it together with:

- `README.md`
- `docs/current_hardware_development_guide.md`
- `docs/flippergotchi_validation_matrix.md`
- `docs/current_hardware_bandwidth_constraints.md`
- `docs/walk_survey.md`
- `docs/radio_state_restore_acceptance.md`

## Product Boundary

The current product boundary is:

- `Flipper Zero`
- `current ESP32 Wi-Fi board`
- two separate ESP32-S2 firmware backends: owned Marauder Wi-Fi and ESP-SDR UART bridge
- `Flipper SD`
- `Windows Python / Wireshark analysis tools`

The Flipper app owns orchestration, logging, structured telemetry, retained lesson artifacts, and
operator-facing action flow. The ESP32 side remains the radio worker and command receiver.

## Implemented architecture versus target

```text
Flipper app (one action catalog; one UI)
          |
          | GPIO UART, backend capability probe
          |
   ESP32-S2 (one installed firmware image)
          |
   Marauder Wi-Fi OR ESP-SDR receive-only bridge
```

The Flipper app is unified; the ESP32 images are not. The SDR bridge is a build-time overlay in
`firmware/esp32_firmware/sdr_bridge/`, not a second concurrent radio. The shared Radio HAL,
resource kernel, common DSP/observation interfaces, LTE and 5G NR services, and no-reboot task lifecycle are future work in [the integration roadmap](sdr_lte_integration_plan.md). The final S3 design has one runtime, task-based Flipper control and automatic RF resource arbitration; independent images remain measurement references. The existing architecture described below is implemented v1.0, not the future R0–R10 design.

## System Layers

### Flipper App

The Flipper side is responsible for:

- unified action catalog
- action execution and stop/start lifecycle
- Wi-Fi profile storage
- UART command emission
- raw log retention
- structured telemetry JSONL
- module metadata JSONL
- window JSONL
- optional host USB NDJSON mirroring

### ESP32 Firmware

The Marauder-compatible Wi-Fi backend is responsible for:

- AP scan execution
- passive sniffing and packet summaries
- CSI collection
- router-session join/status/disconnect operations
- link ping and throughput actions
- bounded raw-ish packet buffering and serial export

The separate ESP-SDR backend performs spectrum, relative power and bounded IQ snapshot sensing.
DSP remains on the ESP32. The SDR session requires its capability probe; none of its actions
is eligible for the autonomous Wi-Fi policy.

### Host Tools

The host-side Python tooling is responsible for:

- pulling logs from Flipper
- framed v2 SD-file export/resume over the host CDC (`tools/fg_file_stream.py`, `tools/fgc_protocol.py`)
- packaging ESP Flasher bundles
- pushing release artifacts to Flipper
- analyzing retained JSONL and packet summaries
- classifying crackable WPA material offline from raw PCAP (`analysis/capture_classifier.py`)
- checking optional analysis dependencies only at point of use (`analysis/dependency_policy.py`)
- generating lesson-facing and report-facing summaries

## Unified Action Catalog

The current app uses a two-level menu:

- outer mode for navigation
- inner action selection inside that mode
- a parameter pane inside the inner action view for per-action tuning

Current outer modes (ten, resolving to the three missions):

- `Auto` — *Survey mission*
  - `Auto Agent`
  - `Scheduler Benchmark`
  - `Walk Survey`
- `Walk` — *Survey mission, one-start passive capture / diagnostic sink*
  - `Walk Survey`
  - `UART Stress Sink`
- `SDR` — *Survey context; manual receive-only; ESP-SDR bridge required*
  - `SDR Spectrum`
  - `SDR Power`
  - `SDR IQ Snapshot`
- `Discovery` — *Survey mission*
  - `AP Scan`
  - `Beacon Sniffer`
  - `Packet Sniffer`
  - `Tracked AP`
  - `Targeted Beacon Sniffer`
  - `EAPOL Capture Manual`
- `CSI` — *Survey mission*
  - `Passive CSI Summary`
  - `Passive CSI Raw`
  - `Router CSI Summary`
  - `Router CSI Raw`
- `Connect` — *Survey mission*
  - `Router Link Check`
  - `Router Speed Test`
- `Active` — *Survey mission*
  - `Active Scan`
  - `Directed Active Scan`
  - `EAPOL Capture Deauth Lab`
  - `Active Deauth`
- `Utility` — *Survey mission*
  - `WiFi Profiles`
  - `Logs/Session`
  - `Help`
- `Owned Link` — *Owned Link mission: router-transport only*
  - `Owned Link Agent`
  - `Router Link Check`
  - `Router Speed Test`
  - `Router CSI Summary`
- `Protocol Lab` — *Protocol Lab mission: passive-only, authorization-gated*
  - `Protocol Lab Agent`
  - `EAPOL Capture Manual`

The mission *kind* follows the operator's selected outer mode and is never inferred from what an
action observed, so a mission can never silently promote itself into a broader one.

The important architectural split is:

- outer mode is UI/operator grouping
- `transport_kind` is runtime/log/analyzer semantics

Current operator controls are:

- outer menu: `Up/Down` switch mode, `OK` open
- inner action view: `Left/Right` switch action, `OK` start, `Back` return to outer menu
- parameter pane: hold `OK` to open, `Up/Down` choose parameter, `Left/Right` edit numeric/toggle values, `OK` edits text fields, `Back` close
- `Utility -> Help`: on-device reminder page for button behavior and Utility functions

The parameter pane is intentionally narrow and action-specific. It currently covers the settings
that the Flipper-side execution path can honestly apply at runtime:

- fixed channel for channel-sensitive sensing actions
- duration / dwell / trial time for most runnable actions
- `Router Speed Test` duration and `TCP` enable state
- `Router Speed Test` `target IP / UDP port / TCP port` through the standard text-input view
- owned-target `SSID / BSSID / client MAC / channel` for the current primary and lab targets

Passive observation, router-session actions, and lab actions are still described through one
registry instead of separate legacy subsystems.

## Core Flipper Services

This is the canonical service inventory. `firmware/flipper_app/flippergotchi.c` is the app shell
(main lifecycle, UI, worker dispatch, JSONL writers); everything else is one service file:

- `services/action_registry.c/.h`
  - unified action catalog: 28 actions with transport/output kind, risk level, and prerequisite
    metadata (including `auto_eligible`); runtime labels
- `services/action_outcome_derive.c/.h`
  - pure outcome classification, extracted from the app shell so it can be tested without hardware
- `services/auto_policy.c/.h`
  - auto-agent selection: readiness ladder, belief-survey fallback, Phase-1 fault backoff
- `services/agent_belief.c/.h`
  - per (instrument, channel) belief state: EWMA rate and reward, dwell ladder, value-per-second
    scoring; mirrored by `analysis/belief_model.py`
- `services/mission_state.c/.h`
  - three-mission model (Survey / Owned Link / Protocol Lab) with resource budget and autonomous
    stop rules
- `services/action_outcome.c/.h`
  - execution / observation outcome levels and the fault predicate
- `services/channel_scheduler.c/.h`
  - channel candidate scoring and next-window selection
- `services/telemetry_parser.c/.h`
  - normalization of UART lines into structured telemetry
- `services/sdr_session.c/.h`
  - Phase 2 SDR command formatting and response parsing (`fgsdr config/spectrum/power/snapshot`,
    `FGRADIO` completion, `FGCAP` capability fields); used by the SDR outer-mode worker in
    `flippergotchi.c`, with manual-only actions registered in `action_registry.c`
- `services/capability_state.c/.h`
  - `fgcap` feature tracking
- `services/router_session.c/.h`
  - Wi-Fi profile staging and router-session command building
- `services/router_speed_test_config.c/.h`
  - SD-backed router speed-test parameters
- `services/wifi_profiles.c/.h`
  - Flipper SD-backed Wi-Fi profile persistence
- `services/active_targets_config.c/.h`
  - owned-lab AP/SSID/client target allowlist on SD
- `services/active_trials.c/.h`
  - owned-lab plans: deauth trial, targeted beacon sniff, EAPOL capture
- `services/host_stream.c/.h`
  - NDJSON mirroring over the dedicated host USB CDC (COM6 in the usual Windows layout), with
    63-byte chunking for the 64-byte endpoint and bounded 30 ms mirror sends
- `services/file_stream.c/.h`
  - framed v2 SD-file export with HELLO, version, absolute `DATA` offsets, `BEGIN` offset and
    prefix CRC32 over the same host CDC
- `services/uart_link.c/.h`
  - Flipper ↔ ESP32 UART transport, RX worker and health stats
- `services/walk_session.c/.h`
  - passive long-duration survey session bookkeeping

- `services/storage_log.c/.h`
  - unique-per-run log file allocation and writing
- `services/text_util.c/.h`
  - JSON string escaping and `key=value` trimming, shared by the telemetry writers and both
    config readers
- `services/app_config.h`
  - compile-time action, UART, auto-policy and owned-target parameters

`flippergotchi.c` remains the largest file (app lifecycle, UI, worker dispatch, JSONL writers).
The intended refactor is incremental: extract only stable, side-effect-free decisions into a
service (as `action_outcome_derive.c` was), rebuild and replay after each step, and never move
UI/worker ownership in the same change as a policy or log-format edit.

## Structured Evidence Model

Every meaningful run should retain some combination of:

- raw UART log
- telemetry JSONL
- module JSONL
- window JSONL
- `radio_state` events for every normal stop (`stop-command`, `worker-idle`) and for the next boot
  after an unclean exit (`startup-recovery`), each carrying the actual `disconnect_command`
- bounded raw packet artifact when the action supports it

The current shared signal model is centered on:

- passive RSSI
- packet-family yields
- CSI summary
- `RSSI_LINK`
- ping
- throughput

This lets the analyzer compare passive observation and joined-link behavior inside one retained
evidence model.

The canonical behavior tag is now `transport_kind`. Whether an action transmits RF is derived from
that field instead of being stored separately as `active_rf`.

## Host USB and File Export

The Flipper presents two CDC interfaces while the app runs:

- the control/RPC CDC (`COM5` in the usual Windows layout) carries CLI keys and artifact pulls;
- the host-stream CDC (`COM6` in the usual Windows layout) carries structured NDJSON and framed
  file export.

The stream CDC may appear or re-enumerate only after the app launches, so `run_flippergotchi_action.py`
starts capture after launch, verifies port enumeration, retries serial open, and keeps capture
through worker teardown and `loader close`. Firmware writes are chunked to 63 bytes because the
USB endpoint is 64 bytes, and each mirror line has a bounded 30 ms send window so a stalled host
cannot block the worker indefinitely.

Framed export follows the `fgc-file-v2` contract: `HELLO` carries the protocol version, `BEGIN`
carries `offset` and `prefix_crc32`, every `DATA` frame carries an absolute byte offset, and the
host verifies prefix CRC, transfer CRC32 and file MD5 before device deletion. Repeating a `DATA`
offset is idempotent when the bytes match, which makes `--resume` safe after CDC retries.

## Radio State Restore

A stop is only clean when the radio path returns to a known idle/disconnected state and that
transition is visible in the evidence:

- Marauder passive/active stops send `stopscan` and log `stop-command` then `worker-idle`;
- the SDR worker requests `fgradio stop`; normal SDR stop/cleanup was validated in Phase 2.
  Backend-specific fault and restart recovery remains a separate future integration gate;
- router stops keep teardown in the worker: API v2 uses `wifi -disconnect`, while a v2 connect
  failure retries once and then falls back to legacy `join`, whose teardown is worker-owned
  `stopscan`;
- `radio_state.disconnect_command` records the command actually used, including the legacy
  fallback path;
- after an unclean exit, the next boot sends one `stopscan` and logs `event=startup-recovery`
  before new telemetry is written.

The authoritative hardware-evidence checklist is
[`docs/radio_state_restore_acceptance.md`](radio_state_restore_acceptance.md).

## ESP32 Command and Telemetry Surface

Important additive Marauder command families:

- `fgcap`
- `fgscan -type active [-ssid <ssid>] -channel <n> -duration <ms>`
- `wifi -connect -n <ssid> -p <password>`
- `wifi -status`
- `wifi -disconnect`
- `wifi -maintain -ping <hz> -rssi <hz>`
- `wifi -ping -target <gw|ip> -count <n>`
- `wifi -throughput -proto <udp|tcp> -target <ip> -port <n> -duration <ms>`
- `csi -start/-status/-stop`

Important structured UART lines:

- `FGCAP ...`
- `FGSCAN RESULT ...`
- `FGSCAN DONE ...`
- `FGPKT_SUM ...`
- `CSI_SUM ...`
- `RSSI_LINK ...`
- `LINK_PING ...`
- `SPEED_TEST ...`
- `WIFI_STATUS ...`
- `WIFI_EVENT ...`

The separate SDR bridge advertises `FGCAP ... SDR:1` and uses `FGSDR`/`FGRADIO` responses.
See [the integration roadmap](sdr_lte_integration_plan.md) for its protocol and acceptance.
This is not yet a shared ESP32 radio protocol.

## Router Sessions and Known Profiles

Durable Wi-Fi profiles live on the Flipper SD card. The selected profile is staged into the ESP32
only for the active router session.

The current app also persists action-adjacent runtime config on SD:

- `wifi_profiles.txt`
- `router_speed_test.txt`
- `active_targets.txt`

That design keeps the main product split clear:

- passive actions do not require join state
- router actions require an owned known profile
- lab actions remain explicit and separate

For API v2 router sessions, the app waits for `CONNECT_FAILED`, retries `wifi -connect` once, and
then tries one legacy `join` fallback. The worker keeps disconnect ownership whichever path is
used, and `radio_state.disconnect_command` reports `wifi -disconnect` or `stopscan` accordingly.

## Targeted Beacon Sniffer vs Deauth

These must stay distinct in both code and UI:

- `Targeted Beacon Sniffer`
  - passive on the air — same `sniffbeacon` transport as `Beacon Sniffer`
  - the only difference is a `channel -s <n>` lock onto one configured AP
  - **never** allowlist-gated (`requires_allowlist = false`)
  - falls back to the preview channel when no target is configured
- `Active Deauth`
  - packet-injection lab action
  - allowlist still required
  - bounded duration
  - separate logs

## Raw-Ish Packet Boundary

The current stack does support:

- packet-family summaries
- bounded raw-ish packet export
- retained `.pcap` samples on the Flipper path

It does not yet claim:

- unlimited raw frame retention
- Linux-class monitor-mode completeness
- lesson-grade raw `EAPOL` and protected-frame samples for every run

The exact operational boundary is documented in:

- `docs/current_hardware_bandwidth_constraints.md`
- `docs/flippergotchi_validation_matrix.md`

## Architecture Rule For Future Work

New work should reuse the same structure:

- one action entry in the registry
- one clear transport/risk/prerequisite story
- one retained evidence path
- analyzer support when the action produces lesson-facing data

That rule keeps the repo focused on current product behavior instead of accumulating separate one-off
subsystems.
