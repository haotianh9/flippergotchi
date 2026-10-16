---
name: analyze-logs
description: Pull, analyze, and report on FlipperGotchi session logs. Includes Wireshark pseudo-PCAP export, LaTeX report generation, and Wireshark inspection.
triggers:
  - analyze logs
  - pull logs
  - pull flipper sd
  - export wireshark
  - inspect wireshark
  - generate report
  - latex report
  - analyze flippergotchi
  - log analysis
---

# Analyze Logs Skill

## Pull Logs from Flipper

### Automated pull + analyze + report

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\pull_flippergotchi_logs.ps1 -Analyze -Report
```

### Manual pull

```bash
python -c "
import subprocess, os
py = os.path.expanduser('~/.ufbt/toolchain/x86_64-windows/python/python.exe')
script = os.path.expanduser('~/.ufbt/current/scripts/storage.py')
subprocess.run([py, script, '-p', 'auto', 'receive',
    '/ext/apps_data/flippergotchi', 'experiments/flipper_sd/pull_latest/flippergotchi'])
"
```

### Clean old logs from Flipper

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\clean_flippergotchi_logs.ps1 -Port auto
```

## Analyze Pulled Data

```bash
python learning/tools/analyze_flippergotchi.py experiments/flipper_sd/<pull_dir> \
  --json-out experiments/flipper_sd/<pull_dir>/analysis_summary.json \
  --md-out experiments/flipper_sd/<pull_dir>/analysis_report.md \
  --windows-out experiments/flipper_sd/<pull_dir>/analysis_windows.jsonl
```

Outputs:
- `analysis_summary.json` — structured analysis
- `analysis_report.md` — human-readable report
- `analysis_windows.jsonl` — aggregated dwell windows

## Wireshark Pseudo-PCAP Export

```bash
python learning/tools/export_wireshark.py experiments/flipper_sd/<pull_dir> \
  --out-dir experiments/flipper_sd/<pull_dir>/wireshark
```

**Important**: These are NOT reconstructed 802.11 frames. The exporter wraps each
telemetry/window/channel/AP record as an Ethernet/IPv4/UDP packet whose payload is JSON.

Output files:
- `telemetry_events.pcap` + `.tsv`
- `analysis_windows.pcap` + `.tsv`
- `channel_summary.pcap` + `.tsv`
- `top_aps.pcap` + `.tsv`

### Useful Wireshark filters

| Filter | Shows |
|--------|-------|
| `udp.dstport == 57770` | Telemetry events |
| `udp.dstport == 57771` | Aggregate windows |
| `udp.dstport == 57772` | Channel summaries |
| `udp.dstport == 57773` | AP summaries |
| `ip.src == 10.70.1.1` | Channel 1 pseudo-source |
| `ip.src == 10.70.6.1` | Channel 6 pseudo-source |

### Inspect from Python

```bash
python learning/tools/inspect_wireshark.py experiments/flipper_sd/<pull_dir>/wireshark \
  --backend auto \
  --display-filter "udp.dstport == 57770 and ip.src == 10.70.6.1" \
  --jsonl-out .../decoded_packets.jsonl \
  --csv-out .../decoded_packets.csv
```

Backends: `auto` (pyshark+tshark if available, else stdlib), `pyshark`, `stdlib`.

### Verify Wireshark setup

```bash
python learning/tools/verify_wireshark_setup.py experiments/flipper_sd/<pull_dir>/wireshark
```

If tshark is not on PATH: `--tshark-path "C:\Program Files\Wireshark\tshark.exe"`

## Inspect Raw 802.11 PCAP (from external captures)

```bash
python learning/tools/inspect_raw_80211_pcap.py <file.pcap> [--jsonl-out <out.jsonl>]
```

This is for real 802.11 monitor-mode captures from Linux USB adapters, not FlipperGotchi pseudo-PCAP.

## Generate LaTeX Report

```bash
python learning/tools/write_flippergotchi_latex_report.py experiments/flipper_sd/<pull_dir> \
  --full-summary .../analysis_summary.json \
  --long-summary .../long_run_summary.json
```

Then compile:

```bash
pdflatex -interaction=nonstopmode -halt-on-error -output-directory ./docs ./docs/flippergotchi_report.tex
pdflatex -interaction=nonstopmode -halt-on-error -output-directory ./docs ./docs/flippergotchi_report.tex
```

Output: `docs/flippergotchi_report.pdf`
