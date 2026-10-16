# Lesson 17 Note - Current-Hardware Raw-ish Packet Boundary

## Status

- `current-hardware boundary lesson`
- `packet-family summary validated on the Flipper product path`
- `bounded raw frame-byte retention now validated on the Flipper product path`
- `product-path bandwidth boundary now documented separately`

Lesson 17 is where the course stops speaking in possibilities and starts speaking in evidence.

## Theory Focus

- `packet summary` is not the same thing as `frame bytes`
- `raw-ish` means closer to the source packet level than beacons or high-level summaries
- `full raw monitor capture` would mean retained frame bytes from the air, not just counters

## What The Current Hardware Definitely Has

Validated on the Flipper product path:

- raw UART logs
- telemetry JSONL
- window JSONL
- module JSONL
- `FGPKT_SUM`
- parsed `packet_summary`
- bounded `raw_frames/*.pcap` retention
- packet-family window counts such as:
  - `mgmt_frames`
  - `data_frames`
  - `eapol`
  - `unique_transmitter_count`
  - `unique_receiver_count`

Strong retained example:

- `experiments/flipper_sd/devrun_2026-06-08_215129_Packet`

Additional retained example:

- `experiments/flipper_sd/devrun_2026-06-08_221029_Packet`

First retained raw frame-byte example:

- `experiments/flipper_sd/devrun_2026-06-08_224621_Packet`
- pulled artifact:
  - `flippergotchi/raw_frames/session_0.pcap`
- retained summary:
  - `14` total packets
  - `10` management
  - `2` data
  - `0` EAPOL-like
  - `0` protected data

Refreshed retained raw frame-byte example with automatic pull metadata:

- `experiments/flipper_sd/devrun_2026-06-08_230522_Packet`
- this confirms the current tooling can now:
  - pull the `.pcap` automatically
  - record `raw_frame_pcap` in `run_info.json`

Latest channel-6 targeted retry:

- `experiments/flipper_sd/devrun_2026-06-09_083135_Packet`
- this run is especially useful because it shows the current product boundary more clearly:
  - telemetry and window summaries reported large activity on channel `6`
  - the retained bounded `.pcap` still contained only a tiny sampled subset
- retained summary contrast from that run:
  - packet summaries:
    - `MGMT:2630`
    - `DATA:1183`
    - `EAPOL:0`
  - retained `.pcap` summary:
    - `10` total packets
    - `10` management
    - `0` data
    - `0` protected data
    - `0` EAPOL-like

That means the current Flipper-side lesson artifact is already stronger than:

- pure beacon counting
- vague packet-activity hints

## What The Firmware Source Also Confirms

The current ESP32 firmware source contains:

- `Buffer::append(...)`
- `pcapOpen(...)`
- `saveSerial()` with:
  - `[BUF/BEGIN]`
  - `[BUF/CLOSE]`

It also appends packet bytes in multiple sniffer paths, including EAPOL-related paths.

So the source code does show a real raw-ish upper-bound path inside the firmware.

## What The Current Lesson Artifacts Actually Retain

The current canonical Flipper-side artifacts now retain:

- packet-family summaries
- packet-window totals
- line-oriented logs
- a bounded raw frame-byte `.pcap` artifact pulled from the Flipper product path

Important product-path note:

- the bounded raw artifact path is also limited by Flipper-side bandwidth and storage pressure
- see:
  - `docs/current_hardware_bandwidth_constraints.md`

What they do **not yet** retain as canonical lesson evidence:

- a raw `EAPOL` frame-byte sample
- a protected/encrypted data-frame sample
- a broader retained packet set that would justify a stronger monitor-mode claim
- a retained `.pcap` that is numerically equivalent to the packet-summary counters from the same
  run

## Practical Boundary Table

| Artifact | Current Lesson Availability |
| --- | --- |
| raw UART text | yes |
| telemetry JSONL | yes |
| window JSONL | yes |
| `FGPKT_SUM` | yes |
| packet-family counts | yes |
| raw frame-byte lesson artifact | yes, bounded Packet-side `.pcap` |
| raw `EAPOL` frame-byte sample | not yet retained in the canonical lesson set |
| protected/encrypted data-frame sample | not yet retained in the canonical lesson set |
| full monitor-mode-grade capture | not demonstrated in the current lesson set |

## Why This Matters

This lesson is the bridge between two truths:

1. the ESP32 firmware is not limited to beacon-only observation
2. the current accepted course artifacts now include bounded frame-byte evidence
3. the remaining boundary is narrower than before: it is about which raw exemplars are still
   missing, not whether raw bytes exist at all
4. the retained raw `.pcap` is still a bounded sample path, not a full preserved copy of every
   packet counted by `FGPKT_SUM`

So the most honest current-hardware statement is:

- the current product path definitely supports packet-family summary
- the current product path now also retains a bounded raw frame-byte `.pcap`
- the remaining boundary is:
  - no retained raw `EAPOL` exemplar yet
  - no retained protected/encrypted data-frame exemplar yet
  - no evidence yet strong enough to call the stack full monitor-mode-grade capture
  - no validated Flipper-side lesson path yet for repeatedly reproducing those missing exemplars on
    demand

## Data Status

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/data/`

## Suggested Reading Order

1. `docs/lesson_notes/lesson_04_frame_basics/lesson_4_frame_basics.md`
2. `docs/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/data/README.md`
3. this note
4. `docs/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/lesson_17_raw_80211_monitor_mode_capture_worked_sheet.md`

## What This Lesson Can Answer

- what current hardware definitely retains today
- what exists in firmware source but is not yet promoted into canonical lesson data
- where the actual boundary sits between packet summary and raw frame bytes

## Worked Study Sheet

- `docs/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/lesson_17_raw_80211_monitor_mode_capture_worked_sheet.md`
