# FlipperGotchi v0.5 Modular Learning Runs

These runs exercise Flipper-side UART orchestration and logging. The ESP32/Marauder firmware is
treated as the command receiver and text-output source.

Before running modules, set UART command strings and dwell timings in
`flipper_app/services/app_config.h`. Owned-network active trial gating stays in
`flipper_app/services/active_trials.h`.

## 1. AP Scan Baseline

Module: `AP Scan`

Goal: build an AP inventory and seed dynamic scheduler channel candidates.

Check:

- raw UART log contains `scanall` output
- telemetry JSONL contains `module="AP Scan"`
- discovered channels appear in the analyzer channel table

## 2. Beacon Sniffer Baseline

Module: `Beacon Sniffer`

Goal: dwell on a scheduler-selected discovered channel and produce a scored window.

Run `AP Scan` first if the scheduler has no candidates.

Check:

- window JSONL contains `new_in_window`, `new_in_session`, and `known_repeat`
- window JSONL contains score component fields
- scheduler choice reason is logged

## 3. Auto Agent

Module: `Auto Agent`

Goal: run the generic automatic UART loop with dynamic channel discovery.

Check:

- app does not rely on built-in channel seeds
- scan stages can discover channel candidates
- sniff stages skip gracefully until candidates exist
- telemetry events include `active_channel`, `reported_channel`, and `channel_mismatch`

## 4. Scheduler Benchmark

Module: `Scheduler Benchmark`

Goal: compare scheduler behavior across repeated scans and sniffs using configurable/dynamic
candidates instead of hard-coded channel lists.

Check:

- module log records `strategy="benchmark-dynamic"`
- analyzer reports dwell distribution and channel mismatch count
- repeated windows show score breakdown trends

## 5. Tracked AP

Module: `Tracked AP`

Goal: watch known AP stability and investigate cases where a BSSID appears on multiple channels.

Check:

- scan output refreshes AP observations
- analyzer top-AP table shows channels and age
- mismatch count helps identify channel settle/parser issues

## 6. Active Validation

Module: `Active Validation`

Goal: validate an owned/whitelisted AP by comparing active scan results with passive estimates.

Check:

- allowlist configuration is present
- module metadata records allowlist status
- telemetry can be compared against previous passive observations

## 7. Active Deauth Trial

Module: `Active Deauth Trial`

Goal: separate manual owned-network learning trial through UART command orchestration only.

Requirements:

- compile-time active modules enabled
- owned AP BSSID configured
- owned AP channel configured
- duration remains capped
- operator starts the module manually from idle UI

Check:

- module log records arm/start/complete or stopped phases
- the module is not reachable from `Auto Agent`
- no scheduler strategy calls this module automatically
