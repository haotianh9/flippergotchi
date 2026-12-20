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
python tools/run_flippergotchi_action.py --action <TOKEN> [--wait-seconds <n>] [--capture-stream]
```

This launches one FlipperGotchi action from the PC, waits for it to finish, captures the host
NDJSON stream if requested, and pulls fresh session artifacts into a timestamped folder.

`pyserial` is required. If the default Python lacks it, use the ufbt-bundled Python at
`~/.ufbt/toolchain/x86_64-windows/python/python.exe`.

Capture uses the host-stream CDC (`COM6` in the usual Windows layout), not the control CDC (`COM5`).
It starts after app launch because the stream port may re-enumerate, retries serial open, and stays
open through worker teardown and `loader close`. A late read error after lines were captured is not
reported as `stream_error`; an empty capture still is.

## Action Tokens

| Token | Action | Outer Mode(s) |
|-------|--------|---------------|
| `Auto` | Auto Agent | Auto |
| `Bench` | Scheduler Benchmark | Auto |
| `Walk` | Walk Survey | Auto, Walk |
| `StressSink` | UART Stress Sink | Walk |
| `SDRSpec` | SDR Spectrum | SDR |
| `SDRPwr` | SDR Power | SDR |
| `SDRIQ` | SDR IQ Snapshot | SDR |
| `APScan` | AP Scan | Discovery |
| `Beacon` | Beacon Sniffer | Discovery |
| `Packet` | Packet Sniffer | Discovery |
| `TrackAP` | Tracked AP | Discovery |
| `TgtBeacon` | Targeted Beacon Sniffer | Discovery |
| `EAPMan` | EAPOL Capture Manual | Discovery, Protocol Lab |
| `CSIPSum` | Passive CSI Summary | CSI |
| `CSIPRaw` | Passive CSI Raw | CSI |
| `CSIRSum` | Router CSI Summary | CSI, Owned Link |
| `CSIRRaw` | Router CSI Raw | CSI |
| `RLink` | Router Link Check | Connect, Owned Link |
| `RSpeed` | Router Speed Test | Connect, Owned Link |
| `ActScan` | Active Scan | Active |
| `DirScan` | Directed Active Scan | Active |
| `EAPLab` | EAPOL Capture Deauth Lab | Active |
| `Deauth` | Active Deauth | Active |
| `OLink` | Owned Link Agent | Owned Link |
| `PLab` | Protocol Lab Agent | Protocol Lab |
| `Profiles` | WiFi Profiles | Utility |
| `Logs` | Logs/Session | Utility |
| `Help` | Help | Utility |

The `SDR*` tokens are receive-only Phase 2 actions. They require the ESP-SDR
bridge on the Flipper UART (`FGCAP ... SDR:1`); all DSP stays on the ESP32.
Use them for the on-device 115200-baud acceptance run, since the PC-side
`tools/flipper_sdr_uart_soak.py` writes `fg*` directly to a serial port and
cannot drive the Flipper UART path by itself.

## Examples

### Run a 20-second CSI summary capture

```bash
python tools/run_flippergotchi_action.py --action CSIPSum --wait-seconds 20 --capture-stream
```

### Run a beacon sniff for 30 seconds

```bash
python tools/run_flippergotchi_action.py --action Beacon --wait-seconds 30
```

### Run an EAPOL manual capture

```bash
python tools/run_flippergotchi_action.py --action EAPMan --wait-seconds 20 --capture-stream
```

### Run a Walk Survey with scripted MARKs

```bash
python tools/run_flippergotchi_action.py --action Walk --wait-seconds 220 \
  --mark-ms 20000 --mark-ms 80000 --mark-ms 150000 --capture-stream
```

### Run active deauth trial

```bash
python tools/run_flippergotchi_action.py --action Deauth --wait-seconds 15
```

## Output

Each run creates `experiments/flipper_sd/devrun_<timestamp>_<action>/` containing:

| File | Content |
|------|---------|
| `session_*.log` | Newest raw UART log |
| `session_*.jsonl` | Newest telemetry JSONL |
| `module_*.jsonl` | Newest module metadata |
| `windows_*.jsonl` | Newest scheduler windows (if action writes them) |
| `raw_frames/` | Bounded raw packet artifacts when the action writes them |
| `start_debug.txt` | Startup debug info, including `startup: radio recovery stopscan` |
| `run_info.json` | Run metadata |
| `host_stream.ndjson` | Live host USB stream (if `--capture-stream`), including teardown records |

## Launch Arguments

The launcher always starts the action through `loader open ... action=<token>,start=1,delay=<ms>`;
there is no separate `--autostart` or `--duration` CLI flag. Use the on-device parameter pane to
change an action's duration.

- `--action <TOKEN>` — required action short name from the table above
- `--control-port <port|auto>` — control/RPC CDC, default `auto`
- `--stream-port <port|auto>` — host-stream CDC, default `auto`
- `--delay-ms <n>` — autostart delay passed to `loader open` (default 300)
- `--channel <n>` — optional fixed-channel override in the launch config
- `--mark-ms <n>` — Walk Survey MARK offset; repeat up to 16 times
- `--wait-seconds <n>` — how long to let the action run before pulling (default 20)
- `--destination-root <path>` — destination root for `devrun_*` folders
- `--capture-stream` — capture host-stream NDJSON after launch and through teardown
- `--keep-start-debug` — do not clear `start_debug.txt` before the run
- `--no-pull-start-debug` — skip pulling `start_debug.txt` after the run

## Hardware Requirements

- Flipper connected via USB to PC
- FlipperGotchi app installed at `/ext/apps/GPIO/flippergotchi.fap`
- ESP32 connected to Flipper via GPIO UART
- ESP32 firmware flashed with Flipper-path build
- `pyserial` available in the Python used to run the tool
- `COM6` host-stream CDC available after app launch when using `--capture-stream`
