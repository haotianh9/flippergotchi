# FlipperGotchi

FlipperGotchi is a Flipper Zero external app that organizes UART command-and-log workflows for an
ESP32 Marauder board. The Flipper side is responsible for:

- sending UART text commands
- receiving UART text output
- parsing the lines it understands
- writing raw and structured session logs
- selecting among passive and active learning modules

It does not implement ESP32 Wi-Fi packet capture or packet parsing internals.

## Where To Configure Things

Edit [app_config.h](flipper_app/services/app_config.h)
to configure Flipper-side UART orchestration:

- stop command
- channel settle delay
- automatic loop scan/sniff commands
- module command strings
- module dwell times
- canonical report basename

Edit [active_trials.h](flipper_app/services/active_trials.h)
only if you want to enable the separate owned-network `Active Deauth Trial` module:

- `FLIPPERGOTCHI_ACTIVE_TRIALS_ENABLED`
- `FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID`
- `FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL`
- `FLIPPERGOTCHI_ACTIVE_TRIAL_MS`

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

## Generate The One Canonical LaTeX Report

```powershell
python tools\write_flippergotchi_latex_report.py `
  experiments\flipper_sd\pull_2026-05-14_0847 `
  --full-summary experiments\flipper_sd\pull_2026-05-14_0847\analysis_summary.json `
  --long-summary experiments\flipper_sd\pull_2026-05-14_0847\long_run_summary.json
```

This writes:

- `experiments/flipper_sd/pull_2026-05-14_0847/flippergotchi_report.tex`

By default, the report tool also removes the older duplicate LaTeX families:

- `flippergotchi_long_run_report.*`
- `flippergotchi_architecture_telemetry_report.*`
