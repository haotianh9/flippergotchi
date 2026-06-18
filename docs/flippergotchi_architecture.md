# FlipperGotchi Architecture

This note describes the current `v0.7` architecture of the FlipperGotchi stack.

Use it together with:

- `README.md`
- `docs/current_hardware_development_guide.md`
- `docs/flippergotchi_validation_matrix.md`
- `docs/current_hardware_bandwidth_constraints.md`

## Product Boundary

The current product boundary is:

- `Flipper Zero`
- `current ESP32 Wi-Fi board`
- `current owned Marauder-compatible firmware`
- `Flipper SD`
- `Windows Python / Wireshark analysis tools`

The Flipper app owns orchestration, logging, structured telemetry, retained lesson artifacts, and
operator-facing action flow. The ESP32 side remains the radio worker and command receiver.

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

The owned Marauder-compatible firmware is responsible for:

- AP scan execution
- passive sniffing and packet summaries
- CSI collection
- router-session join/status/disconnect operations
- link ping and throughput actions
- bounded raw-ish packet buffering and serial export

### Host Tools

The host-side Python tooling is responsible for:

- pulling logs from Flipper
- packaging ESP Flasher bundles
- pushing release artifacts to Flipper
- analyzing retained JSONL and packet summaries
- generating lesson-facing and report-facing summaries

## Unified Action Catalog

The current action browser exposes one shared catalog:

- `Discovery`
  - `Auto Agent`
  - `AP Scan`
  - `Active Scan`
  - `Directed Active Scan`
  - `Beacon Sniffer`
  - `Packet Sniffer`
  - `Scheduler Benchmark`
  - `Tracked AP`
- `CSI`
  - `Passive CSI Summary`
  - `Passive CSI Raw`
  - `Router CSI Summary`
  - `Router CSI Raw`
- `Router`
  - `Router Link Check`
  - `Router Speed Test`
- `Active`
  - `Active Validation`
  - `Active Deauth Trial`
- `Utility`
  - `WiFi Profiles`
  - `Logs/Session`

The important architectural point is that passive observation, router-session actions, and lab
actions are all described through one registry instead of separate legacy subsystems.

## Core Flipper Services

Important source files:

- `flipper_app/flippergotchi.c`
  - main app lifecycle, action start/stop flow, JSONL writers, and worker dispatch
- `flipper_app/services/action_registry.c/.h`
  - action catalog, categories, risk/prerequisite metadata, and runtime labels
- `flipper_app/services/telemetry_parser.c/.h`
  - normalization of UART lines into structured telemetry
- `flipper_app/services/channel_scheduler.c/.h`
  - channel candidate scoring and next-window selection
- `flipper_app/services/router_session.c/.h`
  - Wi-Fi profile staging and router-session command building
- `flipper_app/services/active_trials.c/.h`
  - owned-lab guardrails for active actions
- `flipper_app/services/host_stream.c/.h`
  - NDJSON mirroring over Flipper USB CDC
- `flipper_app/services/wifi_profiles.c/.h`
  - Flipper SD-backed Wi-Fi profile persistence

## Structured Evidence Model

Every meaningful run should retain some combination of:

- raw UART log
- telemetry JSONL
- module JSONL
- window JSONL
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

## ESP32 Command and Telemetry Surface

Important additive command families:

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

## Router Sessions and Known Profiles

Durable Wi-Fi profiles live on the Flipper SD card. The selected profile is staged into the ESP32
only for the active router session.

That design keeps the main product split clear:

- passive actions do not require join state
- router actions require an owned known profile
- lab actions remain explicit and separate

## Active Validation vs Deauth

These must stay distinct in both code and UI:

- `Active Validation`
  - passive on the air
  - used as bounded ground-truth checking
  - default no allowlist in the current product behavior
- `Active Deauth Trial`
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
