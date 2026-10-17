# AGENTS.md — FlipperGotchi Agent Workflow

> This file is the primary instruction set for any AI agent working on this project.
> It replaces the old `Agent.md` (which is now deleted — this is the canonical version).

## Quick Navigation

| Need | Go to |
|------|-------|
| How to build the Flipper app | [Build Commands](#build-commands) |
| How to build/flash ESP32 firmware | [ESP32 Firmware](#esp32-firmware-build) |
| How to connect hardware | [Hardware Connection](#hardware-connection) |
| How to run an action | [Run Actions](#run-actions) |
| How to pull and analyze logs | [Pull & Analyze](#pull--analyze-logs) |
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

## Project State: v0.8

The app uses a unified action catalog with a two-level menu (outer mode → inner action).
Every action goes through the same action browser, logging path, and parameter pane.

```
Flipper UI → UART commands → ESP32 Marauder → raw log + telemetry JSONL + window JSONL
```

### Architecture Split

- **Flipper side**: action catalog, Wi-Fi profiles, logging, telemetry, host USB export
- **ESP32 side**: Marauder-compatible command receiver and radio worker
- **Host side**: Python tools for pull, analyze, report, Wireshark export

### Source Files

| File | Role |
|------|------|
| `firmware/flipper_app/flippergotchi.c` | Main app lifecycle, UI, worker dispatch, JSONL writers |
| `firmware/flipper_app/services/action_registry.c/.h` | Unified action catalog with transport/risk/prereq metadata |
| `firmware/flipper_app/services/auto_policy.c/.h` | Auto-agent selection policy engine |
| `firmware/flipper_app/services/active_trials.c/.h` | Owned-lab action plans (deauth, targeted beacon sniff, EAPOL) |
| `firmware/flipper_app/services/telemetry_parser.c/.h` | UART line → structured telemetry normalization |
| `firmware/flipper_app/services/channel_scheduler.c/.h` | Channel candidate scoring and next-window selection |
| `firmware/flipper_app/services/router_session.c/.h` | Wi-Fi profile staging and router-session command building |
| `firmware/flipper_app/services/wifi_profiles.c/.h` | Flipper SD-backed Wi-Fi profile persistence |
| `firmware/flipper_app/services/host_stream.c/.h` | NDJSON mirroring over Flipper USB CDC |
| `firmware/flipper_app/services/uart_link.c/.h` | UART lifecycle and RX worker |
| `firmware/flipper_app/services/storage_log.c/.h` | SD card log file management |
| `firmware/flipper_app/services/text_util.c/.h` | JSON string escaping + `key=value` line trimming, shared by the telemetry writers and both config readers |
| `firmware/flipper_app/services/app_config.h` | Compile-time action/UART/auto-policy config |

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

### Build v0.8 release artifacts (Flipper app + ESP32 firmware + flasher bundle)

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

### USB-debug path (development only)

```powershell
C:\fg\arduino-cli.exe compile --config-file C:\fg\arduino-cli-local.yaml `
  --libraries C:\fg\arduino-user\libraries `
  --library C:\fg\arduino-user\libraries\EspSoftwareSerial `
  --fqbn esp32:esp32:esp32s2:PartitionScheme=min_spiffs,FlashSize=4M,PSRAM=enabled,CDCOnBoot=cdc,UploadMode=cdc `
  --build-property compiler.cpp.extra_flags=-DMARAUDER_FLIPPER `
  --build-path C:\fg\b_usb_debug `
  firmware\esp32_firmware\ESP32Marauder\esp32_marauder
```

Use only when ESP32 is connected directly to PC. The Flipper app won't see CLI traffic on GPIO UART while console is on USB CDC.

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

```bash
python tools/listen_flippergotchi_stream.py --port COM5 --out experiments/live/flipper_stream.ndjson --tee
```

### Serial Port Discovery

- Flipper typically appears as `COM5` (Windows) or `/dev/ttyACM0` (Linux)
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

### Outer Modes → Actions

| Mode | Actions |
|------|---------|
| Auto | Auto Agent, Scheduler Benchmark |
| Discovery | AP Scan, Beacon Sniffer, Packet Sniffer, Tracked AP, Targeted Beacon Sniffer, EAPOL Capture Manual |
| CSI | Passive CSI Summary, Passive CSI Raw, Router CSI Summary, Router CSI Raw |
| Connect | Router Link Check, Router Speed Test |
| Active | Active Scan, Directed Active Scan, EAPOL Capture Deauth Lab, Active Deauth |
| Utility | WiFi Profiles, Logs/Session, Help |

### On-Device Controls

| Context | Controls |
|---------|----------|
| Outer menu | Up/Down = change mode, OK = open mode, Back = exit |
| Inner action | Left/Right = change action, OK = start, Back = return |
| Parameter pane | Hold OK = open, Up/Down = select, Left/Right = edit, OK = edit text, Back = close |
| Running | OK or Back = stop |

### ESP32 API Commands

The Flipper app sends these to the ESP32:

| Command | Purpose |
|---------|---------|
| `fgcap` | Probe capabilities |
| `scanall` | Passive AP scan |
| `sniffbeacon` | Beacon sniffing |
| `sniffraw -serial` | Raw packet sniffing |
| `sniffpmkid [-serial] [-d] [-l] [-c <ch>]` | EAPOL/PMKID capture |
| `fgscan -type active [-ssid <ssid>] -channel <n> -duration <ms>` | Active scan |
| `channel -s <n>` | Set channel |
| `wifi -connect -n <ssid> -p <password>` | Join router |
| `wifi -status` | Check session state |
| `wifi -disconnect` | Leave router |
| `wifi -maintain -ping <hz> -rssi <hz>` | Maintain link with periodic ping/RSSI |
| `wifi -ping -target <gw|ip> -count <n>` | Gateway/target ping |
| `wifi -throughput -proto <udp|tcp> -target <ip> -port <n> -duration <ms>` | Speed test |
| `csi -start/-status/-stop` | CSI collection with `-src`, `-fmt`, `-sample`, `-filter-mac`, `-ping` |
| `stopscan` | Stop current scan/sniff |
| `attack -t deauth -s <bssid> -d <client>` | Deauth frame injection |
| `clearlist -a` / `clearlist -c` | Clear AP/STA allowlist |
| `add -a -b <bssid> -ch <ch>` / `add -c <mac>` | Add to allowlist |
| `join -s` | Legacy connection diagnostic fallback |

### Structured UART Lines (ESP32 → Flipper)

| Line | Meaning |
|------|---------|
| `FGCAP API:<n> FLAGS:<...>` | Capability response |
| `FGSCAN RESULT ...` / `FGSCAN DONE ...` | Active scan results |
| `FGPKT_SUM ...` | Packet summary |
| `CSI_SUM ...` / `CSI_DATA,...` | CSI data |
| `RSSI_LINK ...` | Link RSSI measurement |
| `LINK_PING ...` | Ping result |
| `SPEED_TEST ...` | Throughput result |
| `WIFI_STATUS STATE:<...> ...` | WiFi session status |
| `WIFI_EVENT EVENT:<...> ...` | WiFi session event |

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

All actions are auto-eligible by default. The auto-policy engine in `auto_policy.c`
selects actions based on runtime readiness (profile, router session, allowlist,
capabilities, scheduling intervals) — no compile-time gating flags remain.

Owned-target defaults for active trials are in `app_config.h`:
`FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID/BSSID/CHANNEL` (primary) and `_2` variants (secondary).

## Safety Measures Retained

These are operational guards, not access restrictions:

- BSSID format validation (prevents garbage UART commands)
- Channel range check 1-14 (valid 802.11 b/g channels)
- Max dwell caps (`ACTIVE_TRIAL_MAX_MS=10000`, `EAPOL_CAPTURE_MAX_MS=30000`)
- JSON escaping in log output (prevents corrupted JSONL)
- Password redaction in TX command logging
