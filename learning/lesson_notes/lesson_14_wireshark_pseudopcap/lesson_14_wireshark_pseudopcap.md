# Lesson 14 Note - Wireshark Pseudo-PCAP Versus Real Raw PCAP

## Theory Focus

- The current Wireshark export is a pseudo-PCAP view over retained JSON records.
- It is useful for filtering, plotting, and inspecting structured telemetry.
- It is not a raw monitor-mode 802.11 capture.

## Core Tools

- `tools/export_wireshark.py`
- `tools/inspect_wireshark.py`

## Retained Data And Tool Boundary

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_14_wireshark_pseudopcap/data/`

Retained source runs:

- `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/`
  - `flippergotchi/telemetry/session_118.jsonl`
  - `flippergotchi/windows/windows_31.jsonl`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/`
  - `flippergotchi/windows/windows_29.jsonl`

Supporting code and report boundary:

- `tools/export_wireshark.py`
- `tools/inspect_wireshark.py`
- `docs/flippergotchi_report.tex`

## Actual Retained Observations

- The retained course data keeps JSONL and raw logs as the canonical source artifacts.
- Pseudo-PCAP files are intentionally generated on demand from those retained JSON records.
- `tools/export_wireshark.py` states the boundary explicitly:
  - it does **not** reconstruct real Wi-Fi packets
  - it wraps each telemetry or analysis record as a small Ethernet/IPv4/UDP packet whose payload is JSON
- The current exporter reserves these UDP ports:
  - `57770` for telemetry events
  - `57771` for analysis windows
  - `57772` for channel summaries
  - `57773` for AP summaries
- The generated README path documented by the exporter tells you to use filters such as:
  - `udp.dstport == 57770`
  - `udp.dstport == 57771`
  - `frame contains "NUMERICABLE"`
- `tools/inspect_wireshark.py` reinforces the same boundary:
  - preferred backend: `pyshark + tshark`
  - fallback backend: a stdlib PCAP reader for these pseudo-packets
  - focus: decode JSON payloads and summarize channels/BSSIDs/ports
- So the exporter is useful precisely because it is honest:
  - source of truth remains JSONL
  - Wireshark becomes a visualization/filtering layer
  - the project does not pretend this is raw 802.11 monitor capture

## Data Figures

### Pseudo-PCAP Export Boundary

```mermaid
flowchart LR
    A[telemetry JSONL] --> E[export_wireshark.py]
    B[window JSONL] --> E
    C[channel summary JSON] --> E
    D[top AP summary JSON] --> E
    E --> F[UDP pseudo-packets]
    F --> G[Wireshark filters]
    F --> H[inspect_wireshark.py]
```

### What The Pseudo-PCAP Actually Carries

| PCAP View | UDP Port | Payload Meaning |
| --- | ---: | --- |
| `telemetry_events.pcap` | 57770 | structured event JSON |
| `analysis_windows.pcap` | 57771 | dwell/window JSON |
| `channel_summary.pcap` | 57772 | channel aggregate JSON |
| `top_aps.pcap` | 57773 | AP summary JSON |

### What It Is Good For

- Wireshark filtering
- timing-preserving inspection
- following UDP streams to read JSON payloads
- graphing channel/window activity

### What It Is Not

- raw 802.11 monitor frames
- full Wi-Fi dissector input
- a replacement for canonical JSONL source files

## Suggested Reading Order

1. `docs/lesson_notes/lesson_14_wireshark_pseudopcap/data/README.md`
2. `tools/export_wireshark.py`
3. `tools/inspect_wireshark.py`
4. `session_118.jsonl`
5. `windows_31.jsonl`
6. `windows_29.jsonl`
7. `docs/lesson_notes/lesson_14_wireshark_pseudopcap/lesson_14_wireshark_pseudopcap_worked_sheet.md`

## What This Lesson Can Answer

- What is the current pseudo-PCAP export actually showing?
- Why is it still useful even though it is not raw 802.11?
- Why does the project keep source JSONL instead of only keeping prebuilt PCAP files?

## What This Lesson Cannot Answer Yet

- full raw 802.11 packet dissection in Wireshark
- monitor-mode frame analysis outside the current hardware workflow
- claims that the pseudo-PCAP is a substitute for real raw capture
- Wi-Fi password recovery or packet-based password guessing

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_14_wireshark_pseudopcap/lesson_14_wireshark_pseudopcap_worked_sheet.md`

## Planned Follow-On Boundary Lesson

If you want the explicit authorized-decode boundary with a known password, open:

- `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/lesson_16_authorized_wifi_decoding_boundary.md`

If you want the underlying concept of what real raw Wi-Fi source evidence would look like, open:

- `docs/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/lesson_17_raw_80211_monitor_mode_capture.md`
