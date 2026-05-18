# FlipperGotchi

FlipperGotchi is a Flipper Zero external app that organizes UART command-and-log workflows for an
ESP32 Marauder board. The Flipper side is responsible for:

- sending UART text commands
- receiving UART text output
- parsing the lines it understands
- writing raw and structured session logs
- selecting among passive and active learning modules

It does not implement ESP32 Wi-Fi packet capture or packet parsing internals.

The Flipper parser currently understands:

- AP/beacon lines such as `-54 Ch: 1 aa:bb:cc:dd:ee:ff ESSID: Example`
- future compact CSI summary lines such as
  `CSI_SUM CH:6 RSSI:-54 MAC:aa:bb:cc:dd:ee:ff LEN:128 AMP_MEAN_X100:1280 AMP_STD_X100:410 NF:-96 FWI:1`

That CSI format is a Flipper-side UART contract for future ESP32 firmware work. The current app can
parse and log it, but the vendored ESP32 Marauder firmware does not emit it yet.

## Where To Configure Things

Edit [app_config.h](flipper_app/services/app_config.h)
to configure Flipper-side UART orchestration:

- stop command
- channel settle delay
- automatic loop scan/sniff commands
- module command strings
- module dwell times
- canonical report basename
- `FLIPPERGOTCHI_ACTIVE_TRIALS_ENABLED`
- `FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID`
- `FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL`
- `FLIPPERGOTCHI_ACTIVE_TRIAL_MS`

That means yes: the whitelist-style owned-network settings are entered on the computer in
`app_config.h`, then compiled into the Flipper app.

If `FLIPPERGOTCHI_PACKET_SNIFFER_COMMAND` or
`FLIPPERGOTCHI_CONNECTION_DIAGNOSTIC_COMMAND` is left as `""`, those modules stay in the UI as
organization placeholders and are not runnable.

## Build

From [flipper_app](flipper_app):

```powershell
ufbt
```

The built app is written to
[dist/flippergotchi.fap](flipper_app/dist/flippergotchi.fap).

## Analyze Logs

```powershell
python tools\analyze_flippergotchi.py experiments\flipper_sd\pull_2026-05-14_0847
```

The analyzer only treats `flippergotchi/logs/*.log` as raw UART logs, so LaTeX build logs no
longer pollute the analysis.

## Pull And Clean Device Logs

Pull logs from the Flipper into a new timestamped experiment folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\pull_flippergotchi_logs.ps1
```

Pull logs and immediately run analyzer output generation:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\pull_flippergotchi_logs.ps1 -Analyze
```

Pull logs, analyze, and generate the canonical LaTeX report:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\pull_flippergotchi_logs.ps1 -Analyze -Report
```

If `pdflatex` is available, the pull script also compiles `docs/flippergotchi_report.pdf`.

Add `-CleanReportIntermediates` if you want the `.aux`, `.bbl`, `.synctex.gz`, and similar LaTeX
intermediate files removed after report generation.

Clean logs from the Flipper after copying them:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\clean_flippergotchi_logs.ps1 -ListFirst
```

Recommended workflow:

1. Run the app on Flipper and collect a session.
2. Pull logs with `pull_flippergotchi_logs.ps1`.
3. Inspect the copied files and analysis output on the computer.
4. Clean `/ext/apps_data/flippergotchi` on the device with `clean_flippergotchi_logs.ps1`.

## Generate The One Canonical LaTeX Report

```powershell
python tools\write_flippergotchi_latex_report.py `
  experiments\flipper_sd\pull_2026-05-14_0847 `
  --full-summary experiments\flipper_sd\pull_2026-05-14_0847\analysis_summary.json `
  --long-summary experiments\flipper_sd\pull_2026-05-14_0847\long_run_summary.json
```

This writes:

- `docs/flippergotchi_report.tex`
- `docs/flippergotchi_report.pdf` when `pdflatex` is available

Remove report intermediates on demand:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\clean_flippergotchi_report.ps1
```

Preview which intermediate files would be removed:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\clean_flippergotchi_report.ps1 -ListOnly
```

By default, the report tool also removes the older duplicate LaTeX families:

- `flippergotchi_long_run_report.*`
- `flippergotchi_architecture_telemetry_report.*`
