# Lesson 13 Note - EAPOL And WPA Reconnect Observation

## Theory Focus

- `EAPOL` belongs to Wi-Fi security setup and reconnect behavior.
- channel identity matters: if the capture is pinned to the wrong channel, reconnect can happen and still be missed
- Having a Wi-Fi password is not the same thing as decoding arbitrary encrypted data frames.
- This project can observe reconnect-related counters and session state, but it is not a cracking workflow.
- Wi-Fi security and HTTPS are different layers.

## Core Actions

- `EAPOL Capture Manual`
- `Packet Sniffer`
- `Router Link Check`
- optional controlled comparison with `Active Deauth`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data/`

Primary retained runs:

- `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data/manual_reconnect_primary_2026-06-17/`
  - `flippergotchi/modules/module_87.jsonl`
  - `flippergotchi/windows/windows_47.jsonl`
  - `flippergotchi/logs/session_87.log`
  - `flippergotchi/raw_frames/session_25.pcap`
  - `raw_pcap_summary.json`
- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/`
  - `flippergotchi/windows/windows_29.jsonl`
  - `flippergotchi/logs/session_115.log`
- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/`
  - `flippergotchi/telemetry/session_106.jsonl`
  - `flippergotchi/logs/session_106.log`

Supporting retained run:

- `experiments/flipper_sd/devrun_2026-05-23_171120_Deauth/`
  - `flippergotchi/logs/session_79.log`
  - `flippergotchi/modules/module_73.jsonl`

## Actual Retained Observations

- The strongest current retained example is the manual reconnect run from `2026-06-17`.
- That run succeeded only after correcting the target from stale `channel 6` to actual `channel 11`.
- The retained `module_87.jsonl` confirms a successful passive manual reconnect observation:
  - `observed_eapol = 8`
  - `transport_kind = passive`
  - `dwell_ms = 15000`
- The retained `windows_47.jsonl` shows the same window at packet-summary level:
  - `mgmt_frames = 9829`
  - `data_frames = 1936`
  - `eapol = 8`
  - `ch = 11`
- The raw session log shows explicit handshake evidence:
  - repeated `Received EAPOL: ...`
  - `Complete EAPOL: 1`
- The retained bounded raw `.pcap` adds packet-level confirmation:
  - `total_packets = 114`
  - `data_frames = 8`
  - `eapol_like_frames = 8`
  - `protected_data_frames = 0`
- The retained router-link run shows the connection lifecycle from the station side:
  - `CONNECTING`
  - `GOT_IP`
  - `CONNECTED`
  - `MAINTAIN_ON`
- The retained deauth run is optional supporting context because it is a bounded owned-network way to trigger a reconnect scenario, but it is not required to understand the layering boundary.
- The current retained evidence supports the exact lesson boundary we want:
  - yes, reconnect-related Wi-Fi events can be observed
  - yes, `EAPOL` can appear as an observed signal
  - no, this does not mean the project is decoding arbitrary encrypted application payloads

## Data Figures

### Reconnect-Related Packet Counters

```mermaid
xychart-beta
    title "Manual Reconnect EAPOL Evidence"
    x-axis ["window_eapol", "raw_eapol_like", "complete_eapol"]
    y-axis "count" 0 --> 8
    bar [8, 8, 1]
```

### Reconnect Observation Layers

| Layer | Retained Evidence | What It Means |
| --- | --- | --- |
| packet counter | `windows_47.jsonl -> eapol = 8` | the passive reconnect window captured multiple handshake-related frames |
| raw bounded packet sample | `session_25.pcap -> eapol_like_frames = 8` | the current Flipper-side path retained packet bytes consistent with EAPOL |
| handshake completion hint | `Complete EAPOL: 1` | the firmware-level handshake tracker saw one complete 4-way set |
| router lifecycle | `CONNECTING -> GOT_IP -> CONNECTED -> MAINTAIN_ON` | the station-side session progressed normally |
| controlled trigger | bounded deauth lab exists | reconnect scenarios can be induced only in the controlled owned-network boundary |

### What This Lesson Is Not

- It is not a raw handshake-cracking workflow.
- It is not a password-recovery workflow.
- It is not proof that payload decryption is happening.
- It is not a reason to collapse Wi-Fi security and HTTPS into one concept.

## Suggested Reading Order

1. `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data/README.md`
2. `manual_reconnect_primary_2026-06-17/flippergotchi/modules/module_87.jsonl`
3. `manual_reconnect_primary_2026-06-17/flippergotchi/windows/windows_47.jsonl`
4. `manual_reconnect_primary_2026-06-17/flippergotchi/logs/session_87.log`
5. `manual_reconnect_primary_2026-06-17/raw_pcap_summary.json`
6. `session_106.jsonl`
7. `session_106.log`
8. optional `session_79.log`
9. `docs/lesson_notes/lesson_13_eapol_reconnect_observation/lesson_13_eapol_reconnect_observation_worked_sheet.md`

## What This Lesson Can Answer

- What does the current project mean by `EAPOL` visibility?
- What is the difference between a window-level `eapol` count and retained raw `EAPOL-like` packet bytes?
- Why can a stale channel assumption make a reconnect experiment fail even when the client really reconnects?
- Why is reconnect observation different from payload inspection?
- Why does Wi-Fi security live at a different layer from HTTPS?

## What This Lesson Cannot Answer Yet

- raw handshake cracking workflows
- recovering or guessing Wi-Fi passwords from captured packets
- full higher-layer traffic decoding
- complete security protocol analysis from the current retained dataset

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_13_eapol_reconnect_observation/lesson_13_eapol_reconnect_observation_worked_sheet.md`
