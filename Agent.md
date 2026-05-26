# Agent.md - FlipperGotchi Coding Instructions

## Project Structure

- `flipper_app/`: external Flipper Zero app built with uFBT.
- `flipper_app/services/`: small C modules for UART, SD logging, telemetry parsing, automation, and scheduling.
- `esp32_firmware/`: future custom ESP32-S2 firmware, later built with ESP-IDF.
- `shared/`: future shared UART protocol definitions and schemas.
- `tools/`: future Python tools for log decoding, replay, plotting, and optimizer experiments.
- `experiments/`: future logs, notebooks, and baseline comparisons.
- `vendor/`: upstream reference repos. Treat as read-only unless explicitly asked.

## Current FlipperGotchi v0.4 State

The app now covers the first three learning milestones:

```text
Flipper UI -> UART commands -> ESP32 Marauder output -> raw log + event JSONL + dwell-window JSONL
```

Behavior:

- Open `FlipperGotchi` from the GPIO apps folder.
- Press OK to create raw, telemetry, and dwell-window logs, then start the passive automation loop.
- The loop runs `scanall`, then several `channel -s <n>` / `sniffbeacon` dwell windows before the next scan.
- The app displays current stage, active channel, dwell time, RX bytes, parsed AP lines, unique BSSID count, and cycle count.
- Received UART text is written raw to SD exactly as received.
- Parsed AP/beacon lines are appended as event JSONL telemetry.
- Each `sniffbeacon` dwell writes one compact window JSONL record with channel, dwell, AP/new-AP counts, beacon/probe/data/EAPOL counters, RSSI summary, and scheduler score.
- Press OK or Back to send `stopscan`, stop the worker, sync/close logs, and stop/exit.
- Raw logs are written under `/ext/apps_data/flippergotchi/logs/session_N.log`.
- Telemetry logs are written under `/ext/apps_data/flippergotchi/telemetry/session_N.jsonl`.
- Dwell-window logs are written under `/ext/apps_data/flippergotchi/windows/windows_N.jsonl`.

Current parser coverage:

- `sniffbeacon` serial lines shaped like `<rssi> Ch: <channel> <bssid> ESSID: <ssid> ...`.
- Marauder AP list lines shaped like `[idx][CH:<channel>] <ssid> <rssi>`.

Current scheduler behavior:

- Starts on channels `1, 6, 11`.
- Learns additional observed channels from parsed telemetry.
- Tracks sniff visits separately from AP observations.
- Explores channels seen by `scanall` but not yet sniffed before exploiting the busiest channel.
- Favors channels with higher dwell-window yield after exploration.
- Every third decision advances round-robin to keep 1/6/11-style exploration alive.
- Scores windows from new AP rate, AP count, beacon/probe/data/EAPOL activity, RSSI strength, and a time-spent penalty.
- Uses dwell buckets of 3s, 5s, or 10s based on scan observations and window score.

## Data Analysis Workflow

Pull FlipperGotchi app data from the Flipper SD card:

```powershell
C:\Users\<user>\.ufbt\toolchain\x86_64-windows\python\python.exe `
  C:\Users\<user>\.ufbt\current\scripts\storage.py `
  -p auto receive /ext/apps_data/flippergotchi `
  .\experiments\flipper_sd\pull_<timestamp>\flippergotchi
```

Analyze the pulled raw logs and JSONL telemetry:

```powershell
python .\tools\analyze_flippergotchi.py `
  .\experiments\flipper_sd\pull_<timestamp>\flippergotchi `
  --json-out .\experiments\flipper_sd\pull_<timestamp>\analysis_summary.json `
  --md-out .\experiments\flipper_sd\pull_<timestamp>\analysis_report.md `
  --windows-out .\experiments\flipper_sd\pull_<timestamp>\analysis_windows.jsonl
```

Current local pull:

- Source: `/ext/apps_data/flippergotchi`
- Local copy: `experiments/flipper_sd/pull_2026-05-12_2107/flippergotchi`
- Report: `experiments/flipper_sd/pull_2026-05-12_2107/analysis_report.md`
- Summary JSON: `experiments/flipper_sd/pull_2026-05-12_2107/analysis_summary.json`
- Aggregate JSONL windows: `experiments/flipper_sd/pull_2026-05-12_2107/analysis_windows.jsonl`

Export the analysis into Wireshark-openable pseudo-PCAP files:

```powershell
python .\tools\export_wireshark.py `
  .\experiments\flipper_sd\pull_<timestamp> `
  --out-dir .\experiments\flipper_sd\pull_<timestamp>\wireshark
```

Important: these are not reconstructed 802.11 frames. Current FlipperGotchi data is text telemetry, so the exporter wraps each telemetry/window/channel/AP record as an Ethernet/IPv4/UDP packet whose payload is JSON. On-device window logs from `/windows/*.jsonl` are included in `analysis_windows.pcap` together with offline analyzer windows when present.

Current Wireshark export:

- Directory: `experiments/flipper_sd/pull_2026-05-12_2107/wireshark`
- Per-event telemetry: `telemetry_events.pcap`
- Aggregate dwell windows: `analysis_windows.pcap`
- Channel summaries: `channel_summary.pcap`
- AP summaries: `top_aps.pcap`
- TSV sidecars: `telemetry_events.tsv`, `analysis_windows.tsv`, `channel_summary.tsv`, `top_aps.tsv`

Useful Wireshark filters:

- Telemetry events: `udp.dstport == 57770`
- Aggregate windows: `udp.dstport == 57771`
- Channel summaries: `udp.dstport == 57772`
- AP summaries: `udp.dstport == 57773`
- Channel 1 pseudo-source: `ip.src == 10.70.1.1`
- Channel 6 pseudo-source: `ip.src == 10.70.6.1`

Inspect Wireshark exports from Python:

```powershell
python .\tools\inspect_wireshark.py `
  .\experiments\flipper_sd\pull_<timestamp>\wireshark `
  --backend auto `
  --display-filter "udp.dstport == 57770 and ip.src == 10.70.6.1" `
  --jsonl-out .\experiments\flipper_sd\pull_<timestamp>\wireshark\decoded_packets.jsonl `
  --csv-out .\experiments\flipper_sd\pull_<timestamp>\wireshark\decoded_packets.csv
```

`tools/inspect_wireshark.py` supports `--backend auto`, `--backend pyshark`, and `--backend stdlib`. `auto` uses pyshark+tshark when both are available, otherwise it falls back to a small built-in parser that supports the common filters used by this project, such as `udp.dstport == 57770`, `ip.src == 10.70.6.1`, and `frame contains "SSID_TEXT"`.

Verify the manual GUI and Python Wireshark setup:

```powershell
python .\tools\verify_wireshark_setup.py `
  .\experiments\flipper_sd\pull_<timestamp>\wireshark
```

If tshark is installed but not on PATH, pass:

```powershell
--tshark-path "C:\Program Files\Wireshark\tshark.exe"
```

For the full Wireshark backend:

```powershell
pip install pyshark
```

Then install Wireshark with `tshark` available on PATH.

Manual GUI note: Wireshark GUI and tshark share dissectors and display-filter semantics, but Python uses tshark through pyshark rather than controlling the GUI process.

Current capture finding:

- `session_2.jsonl` contained 341 telemetry events.
- Channel 1 had strong beacon yield and many repeated observations.
- Scan data also found dense AP activity on channel 6 and channel 11.
- The analyzer recommended channel 6 next because it had high scan value and less sniff dwell than channel 1.
- The on-device scheduler was updated to honor that kind of exploration signal.

Build and upload from `flipper_app/`:

```powershell
ufbt
ufbt launch
```

`ufbt launch` uploads to the connected Flipper and starts:

```text
/ext/apps/GPIO/flippergotchi.fap
```

## Implementation Boundaries

Keep modules small and boring on purpose:

- UI and app lifecycle live in `flippergotchi.c`.
- UART lifecycle and RX worker live in `services/uart_link.*`.
- SD folder/file handling lives in `services/storage_log.*`.
- v0.2 automation stages live in `services/marauder_automation.*`.
- v0.3/v0.4 parser code lives in `services/telemetry_parser.*`.
- v0.3/v0.4 scheduler code lives in `services/channel_scheduler.*`.

## Rules

1. Do not edit `vendor/` unless explicitly requested.
2. Keep the Flipper app compatible with official Flipper firmware APIs first.
3. Disable Expansion before acquiring UART, then restore it on exit.
4. Preserve OTG power state: enable it for the Wi-Fi board, disable it only if this app enabled it.
5. Do not run destructive Git commands.
6. Do not run flashing commands automatically unless explicitly requested. `ufbt launch` is okay when the user asks to upload/run the Flipper app.

## Near-Term Roadmap

- v0.1: done. Single-command UART logging with `scanall`.
- v0.2: done. Automated passive loop using `scanall`, `sniffbeacon`, `stopscan`, and raw logging.
- v0.3: done. Parse AP/channel/RSSI/BSSID/SSID lines, run a rule-based dwell scheduler, and save JSONL telemetry.
- v0.4: done. Write compact on-device dwell-window JSONL records and feed their yield scores back into the scheduler.
- Next: run a 3-5 minute multi-channel capture, compare `/windows/*.jsonl` against the offline analysis windows, then tune the score weights.
