# Lesson 20 Note - Router Link Performance

## Status

- `current-hardware evidence lesson`
- `20A no-PC path completed with accepted data`
- `20B receiver-assisted UDP path completed with accepted data`

Lesson 20 is the point where the course moves from passive observation into owned-link
measurement.

## Canonical Data

- `docs/lesson_notes/lesson_20_router_link_performance/data/router_link_primary_2026-06-17/`
- `docs/lesson_notes/lesson_20_router_link_performance/data/router_speed_20a_primary_2026-06-17/`
- `docs/lesson_notes/lesson_20_router_link_performance/data/router_speed_20b_primary_2026-06-17/`
- combined analyzer report:
  - `docs/generated/signal_model_overview_2026-06-17.md`
  - `docs/generated/signal_model_full_current_hardware_2026-06-17.md`

## 20A - No-PC Router/Gateway Core

### Goal

Measure whether the ESP32 can join the owned AP, obtain a usable LAN address, and reach the
gateway without relying on any second host.

### Current-Hardware Evidence

Router-link baseline:

- `router_link_primary_2026-06-17/`
  - `WIFI_EVENT EVENT:GOT_IP DETAIL:"192.0.2.1" CH:11 RSSI:-32`
  - repeated `RSSI_LINK` on channel `11`

No-PC speed-test core:

- `router_speed_20a_primary_2026-06-17/`
  - `WIFI_EVENT EVENT:GOT_IP DETAIL:"192.0.2.1" CH:11 RSSI:-25`
  - `LINK_PING TARGET:192.0.2.1 RTT_MS:8 LOSS_PCT:0 RSSI:-31 CH:11`
  - clean disconnect

### What 20A Now Proves

- known-profile join is working on the normal Flipper path
- `GOT_IP` is retained
- gateway reachability is retained
- `RSSI_LINK` and ping now belong to one real retained lesson path

## 20B - Receiver-Assisted Throughput Extension

### Goal

Measure local-link goodput once a LAN receiver exists.

### Current-Hardware Evidence

- `router_speed_20b_primary_2026-06-17/`
  - `WIFI_EVENT EVENT:GOT_IP DETAIL:"192.0.2.1" CH:11 RSSI:-25`
  - `LINK_PING TARGET:192.0.2.1 RTT_MS:4 LOSS_PCT:0 RSSI:-26 CH:11`
  - `SPEED_TEST TEST:udp_upload TARGET:<redacted-target> PORT:5001 DURATION_MS:5 BYTES:3072 THROUGHPUT_MBPS_X100:491 ... RESULT:ok`
- receiver confirmation:
  - `router_speed_20b_primary_2026-06-17/receiver_summary.json`
  - `bytes_received = 3072`
  - `packets_received = 3`

### What 20B Now Proves

- the receiver-assisted UDP path is real on current hardware
- the sender and receiver agree on nonzero transfer
- `speed_test` telemetry is now retained on the normal Flipper path

### Important Output Note

The retained firmware line currently prints:

- `DURATION_MS:5`

even though the requested command duration was:

- `-duration 5000`

So the canonical lesson should treat:

- `throughput_mbps_x100 = 491`
- `bytes = 3072`

as accepted emitted artifacts, while also noting that the duration field still needs firmware-side
normalization if we want literal millisecond semantics in future versions.

## Why 20A And 20B Must Stay Split

`20A` answers:

- did join succeed?
- was `GOT_IP` reached?
- can the gateway be pinged?
- what are `RSSI_LINK`, RTT, and loss?

`20B` answers:

- once the link is up, can the ESP32 move payload to a LAN receiver?
- what UDP goodput was actually retained?

That is why both versions belong in the finished current-hardware curriculum.

## The Key Difference With And Without Password

Without password or authorized join, the current stack can show:

- passive RSSI
- beacon yield
- packet-family activity
- bounded raw-ish packet samples
- passive CSI

With a known saved profile, the current stack can additionally show:

- `WIFI_EVENT`
- `WIFI_STATUS`
- `GOT_IP`
- gateway identity
- `RSSI_LINK`
- `link_ping`
- receiver-assisted throughput

Lesson 20 exists because the second group becomes possible.

## Suggested Reading Order

1. `docs/lesson_notes/lesson_09_router_link_check/lesson_9_router_link_check.md`
2. `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/lesson_16_authorized_wifi_decoding_boundary.md`
3. `docs/lesson_notes/lesson_20_router_link_performance/data/README.md`
4. `docs/generated/signal_model_overview_2026-06-17.md`
5. `docs/generated/signal_model_full_current_hardware_2026-06-17.md`
6. this note
7. `docs/lesson_notes/lesson_20_router_link_performance/lesson_20_router_link_performance_worked_sheet.md`

## What This Lesson Can Answer

- what changed once the device used a known saved profile
- how `RSSI_LINK`, ping, and throughput differ from passive RSSI
- why `20A` and `20B` are different measurements
- what the current accepted speed-test evidence actually contains

## What This Lesson Cannot Answer Yet

- stable canonical TCP-throughput behavior
- firmware-normalized duration semantics for `SPEED_TEST`
- broader throughput-vs-CSI correlation across many repeated joined runs

## Worked Study Sheet

- `docs/lesson_notes/lesson_20_router_link_performance/lesson_20_router_link_performance_worked_sheet.md`
