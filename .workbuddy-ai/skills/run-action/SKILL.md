---
name: run-action
description: Run a FlipperGotchi action unattended from the PC. Supports all action tokens, live stream capture, and automatic log pulling.
triggers:
  - run action
  - run scan
  - run beacon
  - run packet sniffer
  - run csi
  - run eapol
  - run deauth
  - run active scan
  - run auto agent
  - run validation
  - run speed test
  - devrun
  - capture stream
---

# Run Action Skill

## Quick Start

```bash
python pentest/tools/run_flippergotchi_action.py --action <TOKEN> [--wait-seconds <n>] [--capture-stream]
```

This launches one FlipperGotchi action from the PC, waits for it to finish, captures the host
NDJSON stream if requested, and pulls fresh session artifacts into a timestamped folder.

## Action Tokens

| Token | Action | Outer Mode |
|-------|--------|------------|
| `Auto` | Auto Agent | Auto |
| `Bench` | Scheduler Benchmark | Auto |
| `APScan` | AP Scan | Discovery |
| `Beacon` | Beacon Sniffer | Discovery |
| `Packet` | Packet Sniffer | Discovery |
| `TrackAP` | Tracked AP | Discovery |
| `Validate` | Active Validation | Discovery |
| `EAPMan` | EAPOL Capture Manual | Discovery |
| `CSIPSum` | Passive CSI Summary | CSI |
| `CSIPRaw` | Passive CSI Raw | CSI |
| `CSIRSum` | Router CSI Summary | CSI |
| `CSIRRaw` | Router CSI Raw | CSI |
| `RLink` | Router Link Check | Connect |
| `RSpeed` | Router Speed Test | Connect |
| `ActScan` | Active Scan | Active |
| `DirScan` | Directed Active Scan | Active |
| `EAPDeauth` | EAPOL Capture Deauth Lab | Active |
| `Deauth` | Active Deauth | Active |

## Examples

### Run a 20-second CSI summary capture

```bash
python pentest/tools/run_flippergotchi_action.py --action CSIPSum --wait-seconds 20 --capture-stream
```

### Run a beacon sniff for 30 seconds

```bash
python pentest/tools/run_flippergotchi_action.py --action Beacon --wait-seconds 30
```

### Run an EAPOL manual capture

```bash
python pentest/tools/run_flippergotchi_action.py --action EAPMan --wait-seconds 20 --capture-stream
```

### Run active deauth trial

```bash
python pentest/tools/run_flippergotchi_action.py --action Deauth --wait-seconds 15
```

## Output

Each run creates `experiments/flipper_sd/devrun_<timestamp>_<action>/` containing:

| File | Content |
|------|---------|
| `session_*.log` | Newest raw UART log |
| `session_*.jsonl` | Newest telemetry JSONL |
| `module_*.jsonl` | Newest module metadata |
| `windows_*.jsonl` | Newest scheduler windows (if action writes them) |
| `start_debug.txt` | Startup debug info |
| `run_info.json` | Run metadata |
| `host_stream.ndjson` | Live host USB stream (if `--capture-stream`) |

## Launch Arguments

The `run_flippergotchi_action.py` script also supports launch arguments that can be passed
through to the Flipper app:

- `--action <TOKEN>` — which action to run (required)
- `--wait-seconds <n>` — how long to wait before pulling (default: 20)
- `--capture-stream` — also capture the live USB CDC NDJSON stream
- `--channel <n>` — override the channel for channel-sensitive actions
- `--duration <ms>` — override the dwell time
- `--autostart` — automatically start the action without manual OK press

## Hardware Requirements

- Flipper connected via USB to PC
- FlipperGotchi app installed at `/ext/apps/GPIO/flippergotchi.fap`
- ESP32 connected to Flipper via GPIO UART
- ESP32 firmware flashed with Flipper-path build
