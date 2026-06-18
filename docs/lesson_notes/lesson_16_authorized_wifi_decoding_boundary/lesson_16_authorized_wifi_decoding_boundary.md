# Lesson 16 Note - Authorized Wi-Fi Observation On Current Hardware

## Status

- `current-hardware evidence lesson`
- `known-profile validation included`
- `explains the artifact difference with and without password/profile access`
- `no real packet decoding result in the current lesson artifact set`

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

## What Lesson 16 Does Not Yet Have

The accepted lesson artifacts do not yet contain:

- decrypted Wi-Fi payload content
- a canonical raw `EAPOL` frame-byte decode example
- a canonical protected/encrypted data-frame decode example
- a retained lesson artifact showing that known credentials were used to decode captured packet
  contents

So Lesson 16 is currently:

- `authorized validation and link-state evidence`
- not `packet decoding`

## Missing Data vs Hardware Requirement

| Needed Lesson Artifact | Current Hardware Status | Hardware Update Needed? | What Is Actually Missing |
| --- | --- | --- | --- |
| successful known-profile join with `GOT_IP` and gateway | already demonstrated | no | nothing; this is already present in `devrun_2026-06-08_205719_RLink` |
| `RSSI_LINK`, router-session state, ping/throughput telemetry | already demonstrated | no | nothing fundamental; this is now present in the accepted `2026-06-17` router-link and router-speed bundles |
| bounded raw 802.11 frame-byte `.pcap` | already demonstrated | no | nothing fundamental; this already exists in Lesson 17 evidence |
| canonical raw `EAPOL` frame-byte sample | theoretically reachable on current hardware | no board upgrade required to try | a retained run that actually catches and preserves raw `EAPOL` bytes on the Flipper lesson path |
| canonical protected/encrypted data-frame sample | theoretically reachable on current hardware | no board upgrade required to try | a retained run that preserves protected frame bytes from the same session |
| same-session bundle linking join success plus raw packet samples | theoretically reachable on current hardware | no board upgrade required to try | one experiment bundle that contains both successful join evidence and the raw packet artifacts |
| lesson-quality decoded packet content artifact | not yet available on the current lesson path | likely needs a stronger capture/export path if we want this to be reliable | not just credentials; we still lack the right retained raw packets plus a reproducible decode workflow |

The practical split is:

- `current hardware already works` for join validation, router-session evidence, and bounded raw packet
  retention
- `current hardware should still be pushed further` for raw `EAPOL` and protected frame exemplars
- `full decode-grade packet lessons` are where the product path may hit a real ceiling even if the board
  itself can expose some raw bytes

## Current-Hardware Evidence

Positive validation run:

- `experiments/flipper_sd/devrun_2026-06-08_205719_RLink`

What that run proves:

- the saved selected profile for `<redacted-target>` can actually associate
- the known password is validated by real network use, not by inference
- raw log includes:
  - `IP address: 192.0.2.1`
  - `Gateway: 192.0.2.1`

Current accepted router-session support:

- `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/data/router_link_primary_2026-06-17/`
- `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/data/router_speed_20a_primary_2026-06-17/`
- `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/data/router_speed_20b_primary_2026-06-17/`

What those runs add:

- a second successful known-profile join on the normal Flipper path
- retained `RSSI_LINK`
- retained gateway `link_ping`
- retained UDP `speed_test` telemetry
- receiver-side confirmation that the current stack really moved payload after association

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

## What This Lesson Cannot Yet Answer

- whether the current stack can already produce a canonical decoded packet-content lesson artifact
- what decrypted payload content looks like after a known-profile join
- how a retained raw `EAPOL` or protected data-frame sample would decode in a lesson-quality way

## Worked Study Sheet

- `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/lesson_16_authorized_wifi_decoding_boundary_worked_sheet.md`
