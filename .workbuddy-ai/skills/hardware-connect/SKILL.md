---
name: hardware-connect
description: Connect to Flipper Zero and ESP32 hardware for FlipperGotchi. Detect serial ports, verify USB CDC, test UART link, and establish the computer→Flipper→ESP32 wiring chain.
triggers:
  - connect to flipper
  - connect to esp32
  - hardware connection
  - serial port
  - COM port
  - detect device
  - uart link
  - usb cdc
---

# Hardware Connect Skill

## Prerequisites

- Flipper Zero connected via USB to the computer
- ESP32-S2 board connected to Flipper via GPIO UART (TX=13, RX=14)
- ufbt installed (`pip install ufbt` or downloaded from Flipper releases)
- Python `pyserial` installed for direct ESP32 serial and host-stream capture. If the default
  Python lacks it, use the ufbt-bundled Python at
  `~/.ufbt/toolchain/x86_64-windows/python/python.exe`.

## Detecting the Flipper

The Flipper appears as two USB CDC interfaces while the app runs. On Windows, `COM5` is typically
the control/RPC port and `COM6` is the host-stream port; on Linux the analogous paths are two
`/dev/ttyACM*` devices. The host-stream CDC may appear or re-enumerate only after app launch.

### Verify Flipper is connected

```bash
# Windows
python -c "import serial.tools.list_ports; [print(p.device, p.description) for p in serial.tools.list_ports.comports()]"

# Or use ufbt storage tool to verify communication
python -c "
import subprocess, os
py = os.path.expanduser('~/.ufbt/toolchain/x86_64-windows/python/python.exe')
script = os.path.expanduser('~/.ufbt/current/scripts/storage.py')
r = subprocess.run([py, script, '-p', 'auto', 'list', '/ext/apps/GPIO'], capture_output=True, text=True)
print(r.stdout or r.stderr)
"
```

## Detecting the ESP32 (direct USB)

When the ESP32 is connected directly to the PC (development mode), it appears as `COM7` (Windows) or `/dev/ttyUSB0` (Linux).

```bash
python -c "import serial.tools.list_ports; [print(p.device, p.description) for p in serial.tools.list_ports.comports() if 'USB' in p.description or 'ACM' in p.device]"
```

## Physical Wiring

```
Computer ──USB──> Flipper Zero
                    │
                    ├── GPIO 13 (TX) ──> ESP32 RX
                    ├── GPIO 14 (RX) <── ESP32 TX
                    ├── 5V (OTG) ──────> ESP32 5V
                    └── GND ───────────> ESP32 GND
```

## Verify UART Link

Once both devices are connected and the FlipperGotchi app is running:

1. The Flipper app sends one `stopscan` on startup to clear an orphaned radio, then `fgcap` to
   probe ESP32 capabilities. The next module log records `radio_state` `event=startup-recovery`.
2. Check for `FGCAP API:2 FLAGS:...` in the raw log. After an unclean shutdown, API v1 can appear
   until that recovery `stopscan` has run.
3. If no response, check:
   - OTG power is enabled (Flipper app does this automatically)
   - UART pins are correctly wired (TX↔RX crossover)
   - ESP32 firmware was flashed with `-DMARAUDER_FLIPPER` flag
   - `CDCOnBoot=default` in the build config (not `cdc`)
   - `start_debug.txt` contains `startup: radio recovery stopscan`

## Start USB CDC Live Stream

Use the host-stream CDC (`COM6` in the usual Windows layout), not the control CDC (`COM5`):

```bash
python tools/listen_flippergotchi_stream.py --port COM6 --out experiments/live/flipper_stream.ndjson --tee
```

`COM6` may be absent until the app is launched and may re-enumerate when the app exits. For
unattended runs, prefer `run_flippergotchi_action.py --capture-stream`, which starts capture after
launch, retries the serial open, and keeps the capture through teardown and `loader close`. The
firmware writes NDJSON in 63-byte chunks and applies a bounded 30 ms mirror wait per line.

## Provision WiFi on ESP32 (direct USB mode)

```bash
python tools/provision_marauder_wifi.py --port COM7 --ssid "YourSSID" --password "YourPassword"
```

## Driving the Flipper UI over the CLI

`input send <key> <type>` injects an event into the input pubsub, but the GUI **discards** a
`short`/`long` event unless that key is already "ongoing" (see `gui_input()`'s non-complementary
input check in the firmware). A bare `input send ok short` is therefore **silently dropped**.

Always frame a synthetic press as press -> short -> release:

```
input send ok press
input send ok short
input send ok release
```

Keys: `up`, `down`, `left`, `right`, `back`, `ok`. Types: `press`, `release`, `short`, `long`.

FlipperGotchi UI flow: the app opens with the outer mode menu visible; `ok` closes it, then `ok`
again starts the selected action. While an action runs, `ok` stops it; `back` returns to the mode
menu; `back` again exits the app.

Notes:
- `loader open <path>` fails with "Loader is locked" while an app is running.
- `loader close` cannot close built-in system apps ("has to be closed manually") — reboot instead.
- Launching/exiting the FlipperGotchi app can re-enumerate the USB CDC; reconnect after a few
  seconds.
- If the GUI is unresponsive but the CLI still answers, the firmware is fine — just reboot
  (`power reboot`) rather than reflashing.

## Troubleshooting

| Symptom | Likely Cause | Fix |
|---------|-------------|-----|
| No `FGCAP` response | UART not connected or wrong wiring | Check TX/RX crossover, verify OTG power |
| `BROWN_OUT_RST` loops | Insufficient power | Use Flipper-path build with `-DMARAUDER_DEBUG_USB_BOOT` |
| Flipper app crashes on UART acquire | Expansion port not disabled | App should handle this; check `uart_link.c` |
| ESP32 not in flash mode | IO0/EN not accessible | Currently requires manual button press; see README "Unattended Flashing Boundary" |
| COM port not found | Driver issue | Install Flipper CDC drivers, check Device Manager |
| No `COM6` after launch | Host CDC re-enumeration or app not in stream mode | Re-check after launch; if still absent, reconnect USB or reboot Flipper |
| `FGCAP API:1` after a crash | Orphaned radio from unclean shutdown | Confirm next launch sent startup recovery `stopscan`; see `docs/radio_state_restore_acceptance.md` |
