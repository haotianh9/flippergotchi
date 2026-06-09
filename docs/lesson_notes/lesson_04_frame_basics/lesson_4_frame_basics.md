# Lesson 4 Note - Management / Control / Data Frame Basics

## Theory Focus

- `management frames` coordinate Wi-Fi discovery and association behavior.
- `control frames` coordinate delivery mechanics such as acknowledgements and channel access.
- `data frames` carry higher-layer traffic, but their payload meaning is usually encrypted.
- `probe requests` are a client-side discovery signal, not AP advertisement.
- `EAPOL` belongs to Wi-Fi security setup and reconnect behavior, not normal application content.

## Core Action

- `Packet Sniffer`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_04_frame_basics/data/`

Primary retained run:

- `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/`
  - `run_info.json`
  - `flippergotchi/logs/session_115.log`
  - `flippergotchi/telemetry/session_115.jsonl`
  - `flippergotchi/windows/windows_29.jsonl`
  - `flippergotchi/modules/module_109.jsonl`

## Latest Live Refresh Status (2026-05-25)

Rejected fresh attempt:

- `experiments/flipper_sd/supplemental/refresh_2026-05-25/rejected/devrun_2026-05-25_174303_Packet/`

Why this refresh is rejected:

- the raw log shows bootstrap `scanall` traffic only
- the action never reached a visible `sniffraw` dwell in the captured raw log
- `flippergotchi/telemetry/session_4.jsonl` is zero bytes
- `flippergotchi/windows/windows_1.jsonl` is zero bytes

So the May 25 Packet launch is kept only as a rejected trace run. The validated retained May 23
`sniffraw` sample remains the correct teaching dataset for this lesson.

## Actual Retained Observations

- The retained `Packet Sniffer` run is the validated `sniffraw` action for this course.
- This action has two useful layers of evidence:
  - `session_115.jsonl` captures the bootstrap AP/beacon context before the dedicated packet dwell begins.
  - `windows_29.jsonl` captures the packet-family counters from the actual `sniffraw` dwell.
- The retained structured packet window on channel `1` recorded:
  - `dwell_s = 5`
  - `probes = 2`
  - `data_frames = 1`
  - `eapol = 1`
  - `beacons = 0`
  - `score = 3.40`
- The retained packet telemetry also shows that the bootstrap scan phase still saw a broad AP context:
  - `58` structured beacon rows
  - `58` unique BSSIDs
  - strongest bootstrap channels by row count: channel `1` with `25`, channel `11` with `11`, and channel `6` with `10`
- The raw log confirms the action sequence:
  - `scanall` bootstrap
  - explicit `channel -s 1`
  - explicit `sniffraw`
  - bounded stop
- This lesson teaches frame-family intuition at the counter level. It does **not** claim that the current pseudo-PCAP path is a full raw 802.11 dissector.

## Data Figures

### Packet Activity Counter Window

```mermaid
xychart-beta
    title "Packet Activity Counter Window"
    x-axis ["probes", "data_frames", "eapol", "beacons"]
    y-axis "count" 0 --> 3
    bar [2, 1, 1, 0]
```

### Bootstrap Scan Context

```mermaid
xychart-beta
    title "Bootstrap Beacon Rows In The Same Retained Run"
    x-axis ["1", "3", "4", "6", "7", "9", "10", "11", "13"]
    y-axis "beacon rows" 0 --> 30
    bar [25, 2, 3, 10, 1, 1, 3, 11, 2]
```

### Packet Activity Window

| Channel | Dwell s | Probes | Data Frames | EAPOL | Beacons | Score | Choice Reason |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 5 | 2 | 1 | 1 | 0 | 3.40 | `unvisited-observed` |

### Bootstrap Scan Context Inside The Same Run

| Channel | Structured Beacon Rows |
| --- | ---: |
| 1 | 25 |
| 3 | 2 |
| 4 | 3 |
| 6 | 10 |
| 7 | 1 |
| 9 | 1 |
| 10 | 3 |
| 11 | 11 |
| 13 | 2 |

### What The Numbers Mean

- `probes` is the clearest retained sign of client discovery behavior.
- `data_frames` means packet traffic existed on that dwell, even though payload meaning is not exposed here.
- `eapol` is valuable because it hints at join or reconnect security activity.
- `beacons = 0` in the packet window is normal here because this action is not scored as a beacon-harvest dwell.
- The bootstrap scan context matters because packet counters alone do not tell you what AP environment surrounded the activity.

## Current Packet Window Schema And Next-Step Expansion

The current validated packet window is intentionally compact, for example:

```json
{
  "ch": 1,
  "dwell_s": 5,
  "beacons": 0,
  "probes": 2,
  "data_frames": 1,
  "eapol": 1,
  "control_frames": 0,
  "rssi_mean": -65
}
```

Within the current hardware boundary, the next useful expansion would be to add fields such as:

- `mgmt_frames`
- `ctrl_frames`
- `data_frames`
- `eapol`
- `fcs_fail_reported`
- `unique_transmitter_count`
- `unique_receiver_count`

The goal is not to pretend this is a full raw-frame dissector. The goal is to make the packet
window a better structured summary of what the ESP32 sniffer path actually observed during a short
dwell.

## Raw-ish ESP32 Sniffer Boundary

On the current ESP32/Marauder hardware path, it is reasonable to treat `Packet Sniffer` as a
packet-level sniffer built on ESP32 promiscuous/sniffer capability, but not as a full monitor-mode
Linux Wi-Fi card equivalent.

That means:

- some raw-ish packet metadata and frame evidence is theoretically available at the ESP32 side
- but not every frame class, error report, or PHY detail should be assumed complete
- UART transport and lack of ESP32-side SD storage make long raw capture difficult on the current
  stack

## Which Packet Families Usually Carry The Most Useful Information

For this course, the most useful packet families are not ranked by protocol importance in the
abstract. They are ranked by how much learning value they usually provide on the current
FlipperGotchi stack.

### Practical Information Ranking

| Rank | Packet Family | Why It Is Useful In This Course | Best Related Lessons |
| --- | --- | --- | --- |
| 1 | `beacon` | best source for AP identity, channel, RSSI, and passive AP presence | `Lesson 1`, `Lesson 2`, `Lesson 3` |
| 2 | `probe request / response` | strongest clue for active client discovery behavior and active scanning concepts | `Lesson 4`, `Lesson 5`, `Lesson 15` |
| 3 | `association / reassociation / auth / deauth / disassoc` | best family for understanding session entry, exit, and reconnect transitions | `Lesson 9`, `Lesson 11`, `Lesson 12`, `Lesson 13` |
| 4 | `EAPOL` | strongest compact clue that Wi-Fi security setup or reconnect activity occurred | `Lesson 13`, `Lesson 16`, `Lesson 18` |
| 5 | `data frames` | prove real traffic activity exists on a channel, even if payload meaning is not exposed here | `Lesson 4`, `Lesson 5`, `Lesson 6` |
| 6 | `control frames` | useful for deeper airtime/link behavior, but less intuitive than the families above in the current course | future deeper RF study |

### Why This Order Makes Sense

- `Beacon` is first because it is the cleanest passive AP-information source on the current stack.
- `Probe` is next because it says much more about client-side discovery than beacon traffic does.
- `Association` and `deauth` style frames matter because they explain lifecycle changes, not just
  presence.
- `EAPOL` matters because it is a compact security-state hint, but it still does not reveal the
  password itself.
- `Data frames` matter because they prove activity, but in this course they do not automatically
  tell us meaning.
- `Control frames` are real and important, but they are usually not the best first teaching handle
  for this project.

## Suggested Reading Order

1. `docs/lesson_notes/lesson_04_frame_basics/data/README.md`
2. `windows_29.jsonl`
3. `session_115.log`
4. `session_115.jsonl`
5. `module_109.jsonl`
6. `docs/lesson_notes/lesson_04_frame_basics/lesson_4_frame_basics_worked_sheet.md`

## What This Lesson Can Answer

- What kinds of Wi-Fi activity are visible beyond AP presence?
- Why are `probes`, `data_frames`, and `eapol` useful counters?
- Why can packet activity tell a different story than beacon counts?

## What This Lesson Cannot Answer Yet

- higher-layer application content
- full raw-frame protocol dissection
- exact control-frame-by-control-frame decoding
- CSI or router-session state

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_04_frame_basics/lesson_4_frame_basics_worked_sheet.md`
