# Lesson 20 Data Bundle

This bundle corresponds to:

- `docs/lesson_notes/lesson_20_router_link_performance/lesson_20_router_link_performance.md`

Contents:

- `router_link_primary_2026-06-17/`
- `router_speed_20a_primary_2026-06-17/`
- `router_speed_20b_primary_2026-06-17/`

Open these first:

- `router_link_primary_2026-06-17/flippergotchi/telemetry/session_89.jsonl`
- `router_speed_20a_primary_2026-06-17/flippergotchi/logs/session_90.log`
- `router_speed_20a_primary_2026-06-17/flippergotchi/telemetry/session_90.jsonl`
- `router_speed_20b_primary_2026-06-17/flippergotchi/logs/session_91.log`
- `router_speed_20b_primary_2026-06-17/flippergotchi/telemetry/session_91.jsonl`
- `router_speed_20b_primary_2026-06-17/receiver_summary.json`

## 20A - No-PC Core

Accepted retained run:

- `router_speed_20a_primary_2026-06-17/`

Key retained evidence:

- `WIFI_EVENT EVENT:GOT_IP DETAIL:"192.0.2.1" CH:11 RSSI:-25`
- `LINK_PING TARGET:192.0.2.1 RTT_MS:8 LOSS_PCT:0 RSSI:-31 CH:11`

This is the canonical no-PC router/gateway lesson path.

## 20B - Receiver-Assisted UDP

Accepted retained run:

- `router_speed_20b_primary_2026-06-17/`

Key retained evidence:

- `WIFI_EVENT EVENT:GOT_IP DETAIL:"192.0.2.1" CH:11 RSSI:-25`
- `LINK_PING TARGET:192.0.2.1 RTT_MS:4 LOSS_PCT:0 RSSI:-26 CH:11`
- `SPEED_TEST TEST:udp_upload TARGET:<redacted-target> PORT:5001 DURATION_MS:5 BYTES:3072 THROUGHPUT_MBPS_X100:491 ... RESULT:ok`
- `receiver_summary.json` confirms:
  - `bytes_received = 3072`
  - `packets_received = 3`

This is the canonical receiver-assisted Lesson 20B path.

## Important Output Note

The current emitted `SPEED_TEST` line reports:

- `DURATION_MS:5`

while the requested command used:

- `-duration 5000`

So the retained sender and receiver agreement is accepted as real success evidence, while the
duration field remains a current firmware-format detail to normalize later.
## Shared Evidence

These bundles are retained once in `learning/evidence/` and referenced by several
lessons, so this lesson does not carry its own copy:

- [`router_link_primary_2026-06-17`](../../../evidence/router_link_primary_2026-06-17/) — used by Lesson 16, Lesson 18, Lesson 20
- [`router_speed_20a_primary_2026-06-17`](../../../evidence/router_speed_20a_primary_2026-06-17/) — used by Lesson 16, Lesson 20
- [`router_speed_20b_primary_2026-06-17`](../../../evidence/router_speed_20b_primary_2026-06-17/) — used by Lesson 16, Lesson 18, Lesson 20
