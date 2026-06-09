# Lesson 13 Note - EAPOL And WPA Reconnect Observation

## Theory Focus

- `EAPOL` belongs to Wi-Fi security setup and reconnect behavior.
- Having a Wi-Fi password is not the same thing as decoding arbitrary encrypted data frames.
- This project can observe reconnect-related counters and session state, but it is not a cracking workflow.
- Wi-Fi security and HTTPS are different layers.

## Core Actions

- `Packet Sniffer`
- `Router Link Check`
- optional controlled comparison with `Active Deauth Trial`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data/`

Primary retained runs:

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

- The retained packet window includes `eapol = 1` as a counted passive signal.
- The same packet window also includes:
  - `probes = 2`
  - `data_frames = 1`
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
    title "Reconnect-Related Packet Counters"
    x-axis ["probes", "data_frames", "eapol"]
    y-axis "count" 0 --> 3
    bar [2, 1, 1]
```

### Reconnect Observation Layers

| Layer | Retained Evidence | What It Means |
| --- | --- | --- |
| packet counter | `eapol = 1` | some security-related exchange was observed in the packet dwell |
| router lifecycle | `CONNECTING -> GOT_IP -> CONNECTED -> MAINTAIN_ON` | the station-side session progressed normally |
| controlled trigger | bounded deauth lab exists | reconnect scenarios can be induced only in the controlled owned-network boundary |

### What This Lesson Is Not

- It is not a raw handshake-cracking workflow.
- It is not a password-recovery workflow.
- It is not proof that payload decryption is happening.
- It is not a reason to collapse Wi-Fi security and HTTPS into one concept.

## Suggested Reading Order

1. `docs/lesson_notes/lesson_13_eapol_reconnect_observation/data/README.md`
2. `windows_29.jsonl`
3. `session_115.log`
4. `session_106.jsonl`
5. `session_106.log`
6. optional `session_79.log`
7. `docs/lesson_notes/lesson_13_eapol_reconnect_observation/lesson_13_eapol_reconnect_observation_worked_sheet.md`

## What This Lesson Can Answer

- What does the current project mean by `EAPOL` visibility?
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
