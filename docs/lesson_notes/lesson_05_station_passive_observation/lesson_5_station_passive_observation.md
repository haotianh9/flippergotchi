# Lesson 5 Note - Passive Station Or Client Observation

## Theory Focus

- Clients are not always visible passively, even when the AP is obvious.
- `probe requests` can reveal client discovery behavior before association.
- `data frame` activity can hint at client presence without exposing payload content.
- `EAPOL` can appear around join or reconnect events.
- A passive observer often sees **hints** of client behavior, not a perfect client inventory.

## Core Action

- `Packet Sniffer`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_05_station_passive_observation/data/`

Primary retained run:

- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/`
  - `flippergotchi/windows/windows_29.jsonl`
  - `flippergotchi/logs/session_115.log`
  - `flippergotchi/modules/module_109.jsonl`

Supporting retained run:

- `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/`
  - `flippergotchi/logs/session_77.log`

## Actual Retained Observations

- The retained packet window proves that clients can become visible indirectly:
  - `probes = 2`
  - `data_frames = 1`
  - `eapol = 1`
- The retained `Packet Sniffer` raw log contains two explicit `sta -> ap` relationship lines during the bootstrap scan:
  - `sta: <redacted-mac> -> ap: <redacted-mac>`
  - `sta: <redacted-mac> -> ap: <redacted-mac>`
- The supporting `TrackAP` run contains four relationship lines:
  - three `ap -> sta` lines tied to `<redacted-mac>`
  - one `sta -> ap` line tied to `<redacted-mac>`
- Three of those `TrackAP` `sta` addresses use the `01:00:5e:*` multicast pattern, which is a good reminder that not every observed `sta` line represents a unique human-operated client device.
- So the retained data already supports the key lesson:
  - passive client evidence is real
  - passive client evidence is sparse
  - passive client evidence is not the same as a stable full client census

## Data Figures

### Passive Client Evidence Counts

```mermaid
xychart-beta
    title "Passive Client Evidence Counts"
    x-axis ["probes", "data_frames", "eapol", "packet sta->ap", "trackAP relationships"]
    y-axis "count" 0 --> 5
    bar [2, 1, 1, 2, 4]
```

### Relationship Hint Structure

```mermaid
flowchart LR
    A[Packet Sniffer] --> B[2 sta->ap hints]
    C[TrackAP] --> D[3 ap->sta multicast-style hints]
    C --> E[1 sta->ap hint]
```

### Packet-Window Evidence

| Channel | Dwell s | Probes | Data Frames | EAPOL | Direct `sta -> ap` Lines In Raw Log |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 5 | 2 | 1 | 1 | 2 |

### Supporting Relationship Hints

| Run | Relationship Lines | Example | Why It Matters |
| --- | ---: | --- | --- |
| `Packet Sniffer` | 2 | `sta: <redacted-mac> -> ap: <redacted-mac>` | proves direct passive station hints can appear |
| `TrackAP` | 4 | `sta: <redacted-mac> -> ap: <redacted-mac>` | shows relationship hints can persist in a tracking-oriented run |
| `TrackAP` | 3 multicast-style `ap -> sta` lines | `ap: <redacted-mac> -> sta: <redacted-mac>` | reminds us that some observed station-side addresses are group-like rather than unique devices |

### What The Numbers Mean

- `probes` suggests clients are actively discovering or checking for networks.
- `data_frames` suggests useful traffic activity exists, even if payload meaning is hidden.
- `eapol` suggests security setup or reconnect behavior may have happened during the dwell.
- `sta -> ap` lines are the clearest retained evidence of client/AP relationships in raw logs.
- Sparse counts are normal here. Passive client visibility depends on timing, channel, and what nearby devices happen to do during the short dwell.

## Suggested Reading Order

1. `docs/lesson_notes/lesson_05_station_passive_observation/data/README.md`
2. `windows_29.jsonl`
3. `session_115.log`
4. `session_77.log`
5. `module_109.jsonl`
6. `docs/lesson_notes/lesson_05_station_passive_observation/lesson_5_station_passive_observation_worked_sheet.md`

## What This Lesson Can Answer

- When might a client become visible passively?
- Why are probes and EAPOL useful learning signals?
- Why is client visibility intermittent rather than guaranteed?

## What This Lesson Cannot Answer Yet

- complete client identity mapping
- precise reconnect timing for every device
- higher-layer encrypted traffic meaning
- a stable one-run client census

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_05_station_passive_observation/lesson_5_station_passive_observation_worked_sheet.md`

## Planned Experimental Follow-On

If you want to turn this lesson into a repeatability experiment with repeated `Packet Sniffer`
runs, manual own-device Wi-Fi toggling, and `TrackAP` comparison, open:

- `docs/lesson_notes/lesson_19_client_evidence_repeatability/lesson_19_client_evidence_repeatability.md`
