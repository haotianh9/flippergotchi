# Lesson 16 Note - Authorized Wi-Fi Observation On Current Hardware

## Status

- `current-hardware evidence lesson`
- `known-profile validation included`
- `explains the artifact difference with and without password/profile access`

Lesson 16 is the first place where the curriculum should clearly split two kinds of data:

- passive observation without joining the network
- authorized observation after using a known saved Wi-Fi profile

## Theory Focus

- knowing the network credentials changes what the hardware can legitimately measure
- passive observation tells you about the environment
- authorized joining tells you about your own link
- the current stack still teaches through retained artifacts, not through abstract theory alone

## The Practical Difference In Data

### Without Password Or Active Association

The current stack can retain:

- AP inventory
- beacon records
- packet-family summaries
- bounded raw frame-byte PCAP during passive packet capture
- passive CSI
- observed RSSI

Typical artifact families:

- raw UART log
- telemetry JSONL
- window JSONL
- module JSONL

What you do **not** get from passive-only runs:

- `GOT_IP`
- gateway IP
- `RSSI_LINK`
- router-session status
- `link_ping`
- throughput events

Strong passive raw-ish example:

- `experiments/flipper_sd/devrun_2026-06-08_224621_Packet`
- this retained:
  - `raw_frames/session_0.pcap`
  - plus the usual packet-summary JSONL and raw UART log

### With A Known Saved Profile

The current stack can additionally retain:

- connection attempts
- router-session state
- `WIFI_EVENT`
- `WIFI_STATUS`
- `GOT_IP` when join succeeds
- IP address and gateway
- `RSSI_LINK`
- router-side active measurements such as ping and throughput commands

This is the single most important data-model difference in the second half of the course.

## Current-Hardware Evidence

Positive validation run:

- `experiments/flipper_sd/devrun_2026-06-08_205719_RLink`

What that run proves:

- the saved selected profile for `<redacted-target>` can actually associate
- the known password is validated by real network use, not by inference
- raw log includes:
  - `IP address: 192.0.2.1`
  - `Gateway: 192.0.2.1`

Current v0.7 router-session diagnostics:

- `experiments/flipper_sd/devrun_2026-06-08_215425_RSpeed`
- `experiments/flipper_sd/devrun_2026-06-08_220054_RSpeed`
- `experiments/flipper_sd/devrun_2026-06-08_221844_RSpeed`

What those runs add:

- `FGCAP` is now visible on the Flipper product path
- `link_ping` parsing is live
- throughput command emission is live
- the remaining runtime issue is stable router-session bring-up on the updated firmware path

## Current Lesson Reading

Lesson 16 should now be read as:

- passive-only lessons tell you what is on the air
- known-profile lessons tell you what your own link does once you try to join it
- passive packet lessons can now also retain bounded raw frame bytes
- a successful known-profile join is the right way to validate that the password is usable on
  current hardware

## Data Status

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/data/`

## Suggested Reading Order

1. `docs/lesson_notes/lesson_09_router_link_check/lesson_9_router_link_check.md`
2. `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/data/README.md`
3. this note
4. `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/lesson_16_authorized_wifi_decoding_boundary_worked_sheet.md`

## What This Lesson Can Answer

- what extra artifact families appear once you use a known profile
- how current hardware validates a known password in practice
- how passive data and authorized-link data differ

## Worked Study Sheet

- `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/lesson_16_authorized_wifi_decoding_boundary_worked_sheet.md`
