# FlipperGotchi

FlipperGotchi is a Flipper Zero external app that orchestrates UART workflows for an ESP32 Marauder
board. The Flipper side owns the action catalog, Wi-Fi profiles, logging, structured telemetry, and
host USB export. The ESP32 side remains a Marauder-compatible command receiver and sensor.

## FlipperGotchi v0.6

The app now uses one unified action catalog instead of separate `Legacy` and `Sensing` families.
Every first-class function is exposed through the same action browser and logging path:

- `Discovery`: Auto Agent, AP Scan, Beacon Sniffer, Packet Sniffer, Scheduler Benchmark, Tracked AP
- `CSI`: Passive CSI Summary, Passive CSI Raw, Router CSI Summary, Router CSI Raw
- `Router`: Router Link Check
- `Active`: Active Validation, Active Deauth Trial
- `Utility`: WiFi Profiles, Logs/Session

The integrated auto agent is now a policy engine over that same catalog. It probes capabilities
with `fgcap`, bootstraps channel discovery with `AP Scan`, runs scheduler-based passive observation,
injects passive CSI summary periodically, and can add router or active actions only when they are
configured and explicitly auto-eligible.

## Repo Layout

- `flipper_app`: Flipper Zero app source and services
- `esp32_firmware/ESP32Marauder`: local Marauder clone based on your fork, with the additive CSI and
  Wi-Fi session API changes
- `vendor/ESP32Marauder`: clean upstream reference submodule
- `tools`: log pull/analyze/report/build helpers
- `docs`: architecture, experiments, API notes, the main LaTeX report template, and generated
  report fragments under `docs/generated`

## Flipper-Side Services

The v0.6 app is organized around explicit subsystems:

- `action_registry.c/.h`: unified action catalog, category metadata, transport/output kind, risk,
  auto/manual eligibility, profile/allowlist requirements
- `auto_policy.c/.h`: integrated auto-agent selection policy
- `capability_state.c/.h`: `fgcap` feature tracking
- `router_session.c/.h`: staged Wi-Fi session command builder for router actions
- `wifi_profiles.c/.h`: Flipper SD-backed Wi-Fi profiles
- `host_stream.c/.h`: structured NDJSON mirroring over Flipper USB CDC
- `telemetry_parser.c/.h`: AP/beacon/CSI/router capability and status parsing
- `channel_scheduler.c/.h`: passive channel candidate scoring and next-channel selection
- `active_trials.c/.h`: owned-network active-action allowlist validation

## ESP32 API

The preferred additive Flipper-to-ESP32 API is:

- `fgcap`
- `wifi -connect -n <ssid> -p <password>`
- `wifi -status`
- `wifi -disconnect`
- `wifi -maintain -ping <hz> -rssi <hz>`
- `csi -start/-status/-stop` with `-duration <sec>` and `-filter-mac <mac>`

The firmware still keeps older Marauder commands available, including `join -s` as a fallback
compatibility path.

ESP32-to-Flipper structured lines include:

- `FGCAP API:2 FLAGS:CSI,WIFI_SESSION,LINK_RSSI,RAW_CSI`
- `CSI_SUM ...`
- `CSI_DATA,...`
- `RSSI_LINK RSSI:<dbm> ...`
- `WIFI_STATUS STATE:<...> ...`
- `WIFI_EVENT EVENT:<...> ...`

## Flipper Wi-Fi Ownership

Durable Wi-Fi profiles live on the Flipper SD card in
`/ext/apps_data/flippergotchi/wifi_profiles.txt`. The selected profile is staged into the ESP32 only
for the active router session. Passwords must not be mirrored into raw logs, host NDJSON, UI text,
or reports.

The owned-network active trial defaults now target:

- SSID: `<redacted-target>`
- BSSID: `<redacted-bssid>`
- channel: `1`

Automatic active use remains opt-in through the compile-time `FLIPPERGOTCHI_AUTO_ALLOW_ACTIVE_*`
flags.

## Main Config

Edit [app_config.h](flipper_app/services/app_config.h) for:

- action command strings
- dwell times
- passive CSI channel default
- auto-agent action toggles and intervals
- owned-network active trial BSSID/channel/duration
- canonical report basename

## Build

Build the Flipper app:

```powershell
cd flipper_app
ufbt
```

Build the owned Marauder clone for Flipper runtime:

```powershell
C:\fg\arduino-cli.exe compile --config-file C:\fg\arduino-cli.yaml `
  --fqbn esp32:esp32:esp32s2:PartitionScheme=min_spiffs,FlashSize=4M,PSRAM=enabled,CDCOnBoot=default,UploadMode=cdc `
  --build-property "compiler.cpp.extra_flags=-DMARAUDER_FLIPPER -DMARAUDER_DEBUG_USB_BOOT" `
  --build-path C:\fg\b_flipper_uart_dbg `
  esp32_firmware\ESP32Marauder\esp32_marauder
```

This is the validated Flipper runtime profile for FlipperGotchi. `CDCOnBoot=default` keeps
the Marauder console on the ESP32 UART pins so the Flipper app can talk to it, while
`UploadMode=cdc` still lets you flash over the ESP32-S2 native USB port.

On the current May 23, 2026 hardware path, the Flipper-UART image built with
`-DMARAUDER_DEBUG_USB_BOOT` is the validated end-to-end runtime image. The flagless
experimental build at `C:\fg\b_flipper_uart\esp32_marauder.ino.bin` still hits
`BROWN_OUT_RST` loops during Flipper-path smoke tests, so it is not the default deployment
profile at this time.

Build the owned Marauder clone for direct USB debugging:

```powershell
C:\fg\arduino-cli.exe compile --config-file C:\fg\arduino-cli.yaml `
  --fqbn esp32:esp32:esp32s2:PartitionScheme=min_spiffs,FlashSize=4M,PSRAM=enabled,CDCOnBoot=cdc,UploadMode=cdc `
  --build-property compiler.cpp.extra_flags=-DMARAUDER_FLIPPER `
  --build-path C:\fg\b_usb_debug `
  esp32_firmware\ESP32Marauder\esp32_marauder
```

Use the USB-debug profile only when the ESP32 is connected directly to a PC. It is useful for
low-level CSI bring-up, but the Flipper app will not see Marauder CLI traffic on GPIO UART while
the firmware console is bound to USB CDC.

## Host USB Stream

The Flipper app mirrors structured NDJSON over the host USB CDC side:

```powershell
python tools\listen_flippergotchi_stream.py --port COM5 --out experiments\live\flipper_stream.ndjson --tee
```

Raw CSI is not mirrored live. It remains in the Flipper SD raw session log.

## Developer Loop

For day-to-day app and UART-side validation, you can keep this wiring in place:

- `computer --USB--> Flipper`
- `Flipper --UART--> ESP32`

Use the helper below to launch one FlipperGotchi action from the PC, wait for it to run, capture
the host NDJSON stream if desired, and then pull just the fresh session artifacts:

```powershell
python tools\run_flippergotchi_action.py `
  --action CSIPSum `
  --wait-seconds 20 `
  --capture-stream
```

This writes a timestamped run folder under `experiments/flipper_sd/devrun_*` containing:

- the newest pulled `session_*.log`
- the newest pulled `session_*.jsonl`
- the newest pulled `module_*.jsonl`
- the newest pulled `windows_*.jsonl` when the action writes scheduler windows
- `start_debug.txt`
- optional live `host_stream.ndjson`
- `run_info.json`

This is the recommended path for unattended `computer -> Flipper -> ESP32` validation.

The current validation snapshot is tracked in `experiments/flipper_sd/validation_snapshot_2026-05-23.md`.
That sample set now includes real end-to-end evidence for `AP Scan`, `Beacon Sniffer`, `Packet Sniffer`
(`sniffraw`), `Tracked AP`, passive/router CSI summary and raw, `Router Link Check`,
`Active Validation` (owned-target preflight), `Scheduler Benchmark`, `Active Deauth Trial`, and
`Auto Agent`.

## Wi-Fi Study Guide

If you want to use the retained May 23 validation set as a theory-first Wi-Fi learning path, start
with:

- `docs/flippergotchi_wifi_study_plan.md`
- `docs/flippergotchi_wifi_study_template.md`
- `docs/current_hardware_project_priorities.md`
- `docs/future_extensions.md`
- `docs/lesson_notes/README.md`
- `experiments/flipper_sd/README.md`
- `experiments/flipper_sd/validation_snapshot_2026-05-23.md`

The study guide is designed around the current retained `devrun_*` folders, so you can learn from
the already-validated data before deciding whether any fresh capture is necessary. The
`docs/lesson_notes/` folder further organizes that retained evidence into one separate lesson note
per lesson, with both theory focus and exact retained files.

The current course boundary is intentionally narrow: it uses only the current `Flipper Zero`,
current ESP32 Wi-Fi board, current v0.6 app, current owned Marauder-compatible firmware, Flipper
SD, and the Windows analysis tools. Topics such as `GPS`, `ESP32-C5`, `LoRa`, `HaLow`, and
`openwifi` are future extensions, not part of the current lesson sequence.

`Active Validation` is part of the current course as an owned-target ground-truth step. `Active
Deauth Trial` is also documented, but only as a manual controlled lab with allowlist and duration
bounds; it is not part of the default auto loop.

## Current Hardware Priorities

The current roadmap also stays inside the same hardware boundary:

- `P0`: stabilize session and log alignment
- `P1`: make `Packet Sniffer` counters such as `probes / data_frames / eapol` influence reward
- `P2`: run dedicated `Passive CSI / Router CSI` stability work
- `P3`: compare scheduler strategies through `Scheduler Benchmark`
- `P4`: use `Active Validation` as passive-map ground truth
- `P5`: keep `Controlled Deauth Lab` manual, bounded, owned-network only, and separately logged

The longer explanation for those priorities lives in `docs/current_hardware_project_priorities.md`.

## Unattended Flashing Boundary

The current hardware/software stack can automate action runs and telemetry collection over:

- `computer -> Flipper USB -> Flipper app -> ESP32 UART`

But it cannot make ESP32 reflashing fully unattended yet. Reliable unattended ESP32 flashing would
require additional hardware control of the ESP32:

- `IO0 / BOOT`
- `EN / RESET`

Once those two control lines are wired from Flipper GPIO to the ESP32 and exposed through a small
bridge/loader tool, the same PC-driven workflow could also force download mode and recover the ESP32
without manual button presses.

## Analyze Logs

Use a fresh export directory created by `pull_flippergotchi_logs.ps1`, for example:

```powershell
python tools\analyze_flippergotchi.py experiments\flipper_sd\<pull_dir>
```

## Pull Device Logs

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\pull_flippergotchi_logs.ps1 -Analyze -Report
```

## Canonical Report

```powershell
python tools\write_flippergotchi_latex_report.py `
  experiments\flipper_sd\<pull_dir> `
  --full-summary experiments\flipper_sd\<pull_dir>\analysis_summary.json `
  --long-summary experiments\flipper_sd\<pull_dir>\long_run_summary.json
```

This regenerates the data-driven LaTeX fragments:

- `docs/generated/flippergotchi_report_selected_dataset.tex`
- `docs/generated/flippergotchi_report_analysis.tex`

The stable report prose now lives directly in:

- `docs/flippergotchi_report.tex`

Then compile the final PDF from that template:

```powershell
pdflatex -interaction=nonstopmode -halt-on-error -output-directory .\docs .\docs\flippergotchi_report.tex
pdflatex -interaction=nonstopmode -halt-on-error -output-directory .\docs .\docs\flippergotchi_report.tex
```

That produces:

- `docs/flippergotchi_report.pdf`
