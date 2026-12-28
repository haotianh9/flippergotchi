# AGENTS.md — FlipperGotchi Agent Workflow

> This file is the primary instruction set for any AI agent working on this project.
> It replaces the old `Agent.md` (which is now deleted — this is the canonical version).

## Documentation and writing

Apply this style to all Chinese and English documents, README files, reports, plans, tutorials, release notes, and user-facing messages.

- Put the main result or action first. Use natural Chinese subject–verb–object sentences and plain, idiomatic English. Prefer active voice and short, connected sentences. Keep the project's terminology, equations, numerical results, and necessary context.
- Describe implemented features directly. List supported capabilities in product introductions; place relevant limits, test failures, safety requirements and distribution conditions in their dedicated technical sections. Avoid repeating disclaimers or listing unrelated capabilities that the project does not offer.
- Remove stock transitions, rhetorical contrasts, promotional adjectives, forced conclusions, and self-evaluation. Report evidence and uncertainty in concrete terms. Use tables or lists only when they help the reader.
- Write a self-contained final report for the intended reader. Use stable file and section references, and avoid internal worker names, scratchpad shorthand, status chatter, or references that require reading prior messages.
- Preserve scientific evidence, measured values, units, source citations, test outcomes, and actual operational constraints. Edit prose without changing experimental verdicts or the license. Keep both languages aligned in the single bilingual README.

## Quick Navigation

| Need | Go to |
|------|-------|
| Canonical documentation ownership | [docs/README.md](docs/README.md) |
| Radio OS R0–R10 (future) | [sdr_lte_integration_plan.md](docs/sdr_lte_integration_plan.md) |
| ESP32 targets and pins | [firmware index](firmware/esp32_firmware/README.md) |
| Experiment evidence | [experiments/README.md](experiments/README.md) |
| How to build the Flipper app | [Build Commands](#build-commands) |
| How to build/flash ESP32 firmware | [ESP32 Firmware](#esp32-firmware-build) |
| How to connect hardware | [Hardware Connection](#hardware-connection) |
| How to run an action | [Run Actions](#run-actions) |
| Walk Survey / framed archive | [walk_survey.md](docs/walk_survey.md) |
| S2/S3 RF benchmark campaign | [rf_characterization_campaign.md](docs/rf_characterization_campaign.md) |
| Host stream / framed export | [USB CDC Stream](#usb-cdc-stream) |
| How to pull and analyze logs | [Pull & Analyze](#pull--analyze-logs) |
| Radio cleanup acceptance | [radio_state_restore_acceptance.md](docs/radio_state_restore_acceptance.md) |
| What actions exist | [Action Catalog](#action-catalog) |
| Autonomous agent scope | [AUTONOMOUS_AGENT.md](AUTONOMOUS_AGENT.md) |
| Project structure | [PROJECT_STRUCTURE.md](PROJECT_STRUCTURE.md) |
| Architecture details | `docs/flippergotchi_architecture.md` |
| Lesson curriculum | `learning/notes/README.md` |

## Skills (`.workbuddy-ai/skills/`)

| Skill | Use when |
|---|---|
| `hardware-connect` | port detection, wiring, CLI key injection, troubleshooting |
| `run-action` | run any action unattended and capture the live stream |
| `analyze-logs` | pull, analyze, Wireshark export/inspect, LaTeX report |
| `build-firmware` | Flipper build, ESP32 build, release packaging, flashing |
| `audit-own-network` | Lesson 21 own-AP handshake audit (guardrailed) |

## Project State: v1.0

The app uses a unified action catalog with a two-level menu (outer mode → inner action). Every action
goes through the same action browser, logging path, and parameter pane. The ten outer modes resolve
to **three missions** — Survey (default), Owned Link (router-transport only), and Protocol Lab
(passive-only, authorization-gated). The `Walk` mode adds the one-start passive Walk Survey and its
UART stress sink while remaining a Survey mission. The manual receive-only SDR mode requires
the ESP-SDR bridge and is not an autonomous policy instrument. The mission kind follows the selected mode and is
never inferred from observations.

```
Flipper UI → UART → one installed ESP32 backend (Marauder OR ESP-SDR bridge) → evidence
```

Development is on `master`. Follow the [validation matrix](docs/flippergotchi_validation_matrix.md)
for current evidence and the [Radio OS roadmap](docs/sdr_lte_integration_plan.md) for integration work.
The canonical forward roadmap is R0–R10. R0 has offline build/SDK/memory evidence; S3 bring-up and the minimal no-reboot Wi-Fi/RX-SDR common image are unaccepted. Preserve historical evidence and distinguish CI, hardware and
scientific acceptance. Do not infer a scheduler improvement from unreliable or unmatched data.

### Architecture Split

- **Flipper side**: action catalog, Wi-Fi profiles, logging, telemetry, bounded host NDJSON mirror,
  framed v2 file export, and explicit radio state restore
- **ESP32 side**: separate Marauder-compatible Wi-Fi and ESP-SDR receive-only firmware images
- **Host side**: Python tools for action runs, stream capture, framed archive resume, pull,
  analyze, report, Wireshark export and offline capture classification

### Source Files

The per-file service inventory is canonical in
[`docs/flippergotchi_architecture.md`](docs/flippergotchi_architecture.md) — it lists every
service under `firmware/flipper_app/services/` with its role, plus the outer-mode → action mapping
and the ESP32 command/telemetry surface. Do not re-list them here; update the architecture doc
when a service changes.

## Implementation Rules

1. **`vendor/` is read-only** — never edit unless explicitly asked
2. **Keep Flipper app compatible with official firmware APIs** — don't use private APIs
3. **Disable Expansion before acquiring UART**, restore on exit
4. **Preserve OTG power state** — enable for Wi-Fi board, disable only if this app enabled it
5. **No destructive Git commands** — no force push, no reset --hard
6. **No automatic flashing** unless the user explicitly asks. `ufbt launch` is OK when asked
7. **Keep modules small** — one concern per service file
8. **Passwords must not appear in logs** — the `redact_command` function handles this for `-p` args

## Build Commands

### Build the Flipper app

```bash
cd firmware/flipper_app
ufbt
```

### Build Marauder v1.0 release artifacts (Flipper app + ESP32 firmware + flasher bundle; script keeps its historical `v08` name)

```powershell
powershell -ExecutionPolicy Bypass -File tools/build_v08_release.ps1
```

### Upload Flipper app to device

```bash
cd firmware/flipper_app
ufbt launch
```

This installs to `/ext/apps/GPIO/flippergotchi.fap`

## ESP32 Firmware Build

### Flipper-path runtime (validated)

```powershell
C:\fg\arduino-cli.exe compile --config-file C:\fg\arduino-cli-local.yaml `
  --libraries C:\fg\arduino-user\libraries `
  --library C:\fg\arduino-user\libraries\EspSoftwareSerial `
  --fqbn esp32:esp32:esp32s2:PartitionScheme=min_spiffs,FlashSize=4M,PSRAM=enabled,CDCOnBoot=default,UploadMode=cdc `
  --build-property "compiler.cpp.extra_flags=-DMARAUDER_FLIPPER -DMARAUDER_DEBUG_USB_BOOT" `
  --build-path C:\fg\b_flipper_uart_dbg `
  firmware\esp32_firmware\ESP32Marauder\esp32_marauder
```

`CDCOnBoot=default` keeps the Marauder console on ESP32 UART pins so the Flipper can talk to it.
`UploadMode=cdc` still allows flashing over ESP32-S2 native USB.

The USB-debug profile (console on USB CDC, Flipper-path radio blind) and the full field update
procedure are in
[`docs/current_hardware_development_guide.md`](docs/current_hardware_development_guide.md).

### Separate SDR backend builds

See the [firmware index](firmware/esp32_firmware/README.md), [firmware dependencies](firmware/esp32_firmware/DEPENDENCIES.md) and
[SDR build notes](experiments/sdr_integration/build_notes.md). The profiles are distinct;
no combined image exists, and a build-only task does not authorize flashing.

## Hardware Connection

### Physical Wiring

```
computer ──USB──> Flipper Zero ──UART/GPIO──> ESP32-S2
```

- Flipper UART pins (TX=13, RX=14) connect to ESP32 UART pins
- Flipper provides OTG power to the ESP32 board
- Baud rate: 115200
- Flipper app path: `/ext/apps/GPIO/flippergotchi.fap`
- ESP32 flasher data: `/ext/apps_data/esp_flasher/flippergotchi_v0_8/`

### Default Update Path

1. `computer USB → Flipper` (app install + ESP32 firmware staging)
2. `Flipper UART/GPIO → ESP32` (ESP32 flash via Flipper ESP Flasher)

```powershell
# Package ESP flasher bundle from build output
python tools/package_esp_flasher_bundle.py --build-dir C:\fg\b_flipper_uart_dbg

# Push everything to Flipper
python tools/push_v08_release_to_flipper.py
```

This stages:
- `/ext/apps/GPIO/flippergotchi.fap`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/esp32_marauder.ino.bootloader.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/esp32_marauder.ino.partitions.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/Firmware.bin`
- `/ext/apps_data/esp_flasher/flippergotchi_v0_8/README.txt`

### USB CDC Stream (host-side live monitoring)

While the app runs, the Flipper exposes two CDC interfaces. `COM5` is the control/RPC port used for
CLI keys and artifact pulls; `COM6` is the host-stream port carrying NDJSON and framed file export.
Port numbers are examples and the host-stream CDC may re-enumerate after launch. Use `COM6` for live
NDJSON, not `COM5`:

```bash
python tools/listen_flippergotchi_stream.py --port COM6 --out experiments/live/flipper_stream.ndjson --tee
```

For unattended runs, `run_flippergotchi_action.py --capture-stream` launches the app first, verifies
the stream port, retries serial open, and keeps capture through teardown and `loader close`. Framed
archives use the `fgc-file-v2` contract with offset resume and CRC32/MD5 verification. If default
Python lacks `pyserial`, use the ufbt-bundled Python at
`~/.ufbt/toolchain/x86_64-windows/python/python.exe`.

### Serial Port Discovery

- Flipper control/RPC typically appears as `COM5` (Windows) or `/dev/ttyACM0` (Linux)
- Flipper host stream typically appears as `COM6` (Windows) or a second `/dev/ttyACM*` (Linux)
- ESP32 direct USB appears as `COM7` (Windows) or `/dev/ttyUSB0` (Linux)
- Use `provision_marauder_wifi.py --port COM7` for direct ESP32 serial interaction

### SD Card Paths on Flipper

| Path | Content |
|------|---------|
| `/ext/apps_data/flippergotchi/logs/session_N.log` | Raw UART log |
| `/ext/apps_data/flippergotchi/telemetry/session_N.jsonl` | Telemetry events |
| `/ext/apps_data/flippergotchi/windows/windows_N.jsonl` | Dwell window records |
| `/ext/apps_data/flippergotchi/modules/module_N.jsonl` | Module metadata |
| `/ext/apps_data/flippergotchi/wifi_profiles.txt` | Wi-Fi profiles |
| `/ext/apps_data/flippergotchi/active_targets.txt` | Owned target config |
| `/ext/apps_data/flippergotchi/router_speed_test.txt` | Speed test config |

## Action Catalog

The outer-mode → action mapping, the ESP32 command surface, and the structured UART telemetry
lines are canonical in
[`docs/flippergotchi_architecture.md`](docs/flippergotchi_architecture.md).

### On-Device Controls

| Context | Controls |
|---------|----------|
| Outer menu | Up/Down = change mode, OK = open mode, Back = exit |
| Inner action | Left/Right = change action, OK = start, Back = return |
| Parameter pane | Hold OK = open, Up/Down = select, Left/Right = edit, OK = edit text, Back = close |
| Running | OK or Back = stop |

## Run Actions

### Unattended action run from PC

```bash
python tools/run_flippergotchi_action.py --action CSIPSum --wait-seconds 20 --capture-stream
```

Creates `experiments/flipper_sd/devrun_<timestamp>_<action>/` with:
- `session_*.log`, `session_*.jsonl`, `module_*.jsonl`, `windows_*.jsonl`
- `start_debug.txt`, `run_info.json`
- Optional `host_stream.ndjson`

### Provision WiFi on ESP32 (direct USB)

```bash
python tools/provision_marauder_wifi.py --port COM7 --ssid "MyNetwork" --password "MyPassword"
```

## Pull & Analyze Logs

### Pull from Flipper SD

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\pull_flippergotchi_logs.ps1 -Analyze -Report
```

Or manually:

```bash
python -c "
import subprocess, os
ufbt_python = os.path.expanduser('~/.ufbt/toolchain/x86_64-windows/python/python.exe')
storage = os.path.expanduser('~/.ufbt/current/scripts/storage.py')
subprocess.run([ufbt_python, storage, '-p', 'auto', 'receive',
    '/ext/apps_data/flippergotchi', 'experiments/flipper_sd/pull_latest/flippergotchi'])
"
```

### Analyze

```bash
python analysis/analyze_flippergotchi.py experiments/flipper_sd/<pull_dir>
```

### Calibrate the channel scheduler (offline)

```bash
python analysis/calibrate_scheduler.py experiments/flipper_sd/<pull_dir>
```

### Replay / compare scheduler policies (offline)

```bash
# what the device actually chose, and what a candidate policy would choose
python analysis/replay_scheduler.py experiments/flipper_sd/<pull_dir>

# compare candidate reward compositions against information proxies
python analysis/replay_scheduler.py --validate-reward experiments/flipper_sd/<pull_dir>
```

`replay_scheduler.py` carries a line-cited Python port of `channel_scheduler.c` (there is no host C
compiler or ARM emulator on the dev machine). Progress and the open blocker are recorded in
`experiments/scheduler_optimization/README.md`.

### Export to Wireshark pseudo-PCAP

```bash
python analysis/export_wireshark.py experiments/flipper_sd/<pull_dir> --out-dir experiments/flipper_sd/<pull_dir>/wireshark
```

### Generate LaTeX report

```bash
python analysis/write_flippergotchi_latex_report.py experiments/flipper_sd/<pull_dir> \
  --full-summary .../analysis_summary.json \
  --long-summary .../long_run_summary.json
```

## Auto-Agent Configuration

The auto-policy engine in `auto_policy.c` selects only descriptors marked `auto_eligible` in
`action_registry.c`, then applies runtime readiness (profile, router session, allowlist,
capabilities, scheduling intervals, fault backoff) — no separate compile-time enable flags remain.
Mission safety is separate from the policy: **Protocol Lab** is gated by `protocol_lab_authorized`, **Owned
Link** is router-transport-only. Deauth is not in the ladder for either mission loop, but in the
Survey/Auto ladder it is auto-eligible once a validated owned-target trial plan is ready
(`active_deauth_ready`); see `README.md` §*Authorization & Mission Safety*. Phase-1 fault backoff stretches a
faulting action's interval and excludes it after `FLIPPERGOTCHI_AUTO_FAULT_EXCLUDE_AFTER` (5)
consecutive faults.

Owned-target defaults for active trials are in `app_config.h`:
`FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID/BSSID/CHANNEL` (primary) and `_2` variants (secondary).

## Validation & Experiments

- Repository integrity checks (no hardware needed): `python tools/check_doc_links.py`,
  `python tools/check_reward_parity.py`, and `python tools/check_no_secrets.py`. All run in root
  `.github/workflows/build.yml` on every push/PR.
  The credential scan is a hygiene net; treat any real passphrase ever committed as exposed.
- Radio cleanup is hardware-accepted through `docs/radio_state_restore_acceptance.md`: normal stops
  log `stop-command` / `worker-idle` plus `disconnect_command`; unclean exits are cleared by the
  next boot's `startup-recovery` `stopscan`; router fallback teardown stays worker-owned.
- Outcome records (`modules/module_N.jsonl`, `"type":"outcome"`) carry `execution`
  (`completed/stopped/timeout/error`), `observation` (`valid/empty/unknown/failed`), and a per-run
  `health{rx_bytes,uart_dropped,rx_consumed,rx_callbacks,rx_queue_peak,rx_max_chunk,parser_errors}` object.
- Randomised multi-location A/B (adaptive `Auto` vs baseline `Bench`):
  `python tools/run_ab_trials.py --location <name> --trials-per-arm 5 --budget-seconds 120`
  then `python analysis/analyze_ab_trials.py experiments/ab_multilocation`. Runbook:
  `experiments/ab_multilocation/README.md`. **Status (2026-11-08):** first bundle
  `ab_2026-11-08_174420_home-desk` ran 3 trials/arm at 60 s with 6/6 successes; verdict is
  *pilot signal only — not a discovery win* (+9.00 BSSID/min, CI [+5.33, +13.00]). No discovery win
  is claimed until the pooled 95% CI excludes zero **and** trials cover ≥3 distinct locations with
  ≥3 trials per arm.

## Safety Measures Retained

These are operational guards, not access restrictions:

- BSSID format validation (prevents garbage UART commands)
- Channel range check 1-14 (valid 802.11 b/g channels)
- Max dwell caps (`ACTIVE_TRIAL_MAX_MS=10000`, `EAPOL_CAPTURE_MAX_MS=30000`)
- JSON escaping in log output (prevents corrupted JSONL)
- Password redaction in TX command logging
