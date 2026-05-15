# FlipperGotchi v0.5 Architecture

FlipperGotchi v0.5 is organized as a modular UART learning app. The Flipper app does not
implement Wi-Fi packet handling itself; it sends bounded text commands to ESP32 Marauder over
UART, receives Marauder text output, parses the lines it understands, and writes raw plus
structured logs for offline learning.

Compile-time UART command, timing, and owned-network allowlist configuration lives in
`flipper_app/services/app_config.h`.

## Runtime Structure

Startup allocates the GUI, storage logs, UART link, module catalog state, scheduler, and receive
buffers. The app view shows one selected module at a time. Left and right cycle modules while idle,
and OK starts or stops the selected module.

The automation worker dispatches by `FlipperGotchiModuleKind`:

- `Auto Agent`: repeated scan/sniff UART loop using the dynamic scheduler.
- `AP Scan`: one-shot `scanall` run for AP inventory and channel-candidate discovery.
- `Beacon Sniffer`: one scheduled-channel `sniffbeacon` dwell window.
- `Packet Sniffer`: first-class module slot for activity counters when a Marauder command is chosen.
- `Scheduler Benchmark`: automatic loop with benchmark strategy metadata and dynamic candidates.
- `Tracked AP`: scan-based watch module for known AP stability and mismatch investigation.
- `Active Validation`: whitelisted owned-AP discovery/validation using active scan output.
- `Connection Diagnostic`: first-class module slot for future station diagnostics.
- `Active Deauth Trial`: separate manual owned-network UART trial, never called by `Auto Agent`.
- `Logs/Session`: non-running UI entry for session/log inspection.

## Services And Data Structures

- `module_catalog.c/.h` defines module names, short names, strategy labels, default UART commands,
  active/passive classification, scheduler usage, window logging, and allowlist requirements.
- `marauder_automation.c/.h` defines reusable command-stage timing for automatic loops.
- `channel_scheduler.c/.h` stores dynamic channel candidates learned from scan/sniff telemetry and
  chooses the next channel from observations, dwell coverage, score, and recent revisit pressure.
- `telemetry_parser.c/.h` normalizes Marauder AP/beacon text lines into `FlipperGotchiTelemetry`.
- `storage_log.c/.h` owns SD-card folders and unique log files.
- `uart_link.c/.h` owns USART setup, RX worker buffering, and TX line helpers.
- `active_trials.c/.h` validates owned-AP active trial configuration and formats the bounded
  deauth-trial UART command for the separate manual module.

The app-level state keeps the selected module, running module, module config, scheduler,
window accumulator, raw UART line buffer, hashed BSSID session memory, and JSONL output buffers.

## Scheduler Design

Channels are no longer seeded in app logic. The scheduler starts with no candidates and learns
candidate channels from parsed Marauder telemetry. Modules may also provide configured candidate
channels later through `FlipperGotchiModuleConfig`.

Each completed dwell window records:

- activity yield: beacon, probe, data-frame, and EAPOL hints
- novelty: `new_in_window`, `new_in_session`, and `known_repeat`
- RSSI score
- exploration and coverage score
- recent revisit and repeat penalties
- total score and choice reason

If no channel candidates exist, scheduler-based modules ask the user to run `AP Scan` first or wait
for the automatic loop's scan stage to discover candidates.

## Log Schema

Raw UART logs are unchanged and preserve every received byte.

Telemetry JSONL event records include:

- `module`
- `strategy`
- `stage`
- `active_channel`
- `reported_channel`
- compatibility `channel`
- `channel_mismatch`
- `rssi`, `bssid`, `ssid`, and `dwell_ms`

Window JSONL records include module metadata, novelty split, score breakdown, total score, and the
scheduler choice reason.

Module JSONL records are written for every module run and include module name, strategy, active RF
classification, allowlist status, and the raw/telemetry/window log paths for that session.

## Active Module Boundaries

Active modules are first-class modules, not hidden under a single active-lab mode. They are still
separate from `Auto Agent` so learning experiments do not accidentally become scheduler actions.

`Active Validation` and `Active Deauth Trial` require explicit owned-AP configuration. The deauth
trial is a manual UART module with a configured BSSID, configured channel, capped duration, and
operator start. It is not used by automatic scheduling or passive optimization.
