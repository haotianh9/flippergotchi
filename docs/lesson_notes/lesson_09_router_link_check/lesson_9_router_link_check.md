# Lesson 9 Note - Router Link Check

## Theory Focus

- In a router session, the ESP32 acts as a station rather than only a passive observer.
- Association, IP assignment, maintain, and reconnect are part of session lifecycle.
- `WIFI_EVENT` and `WIFI_STATUS` are lifecycle signals.
- `RSSI_LINK` is connected-link RSSI, not the same as passive observed RSSI.

## Core Action

- `Router Link Check`

## Retained Data

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_09_router_link_check/data/`

Primary retained run:

- `experiments/flipper_sd/devrun_2026-05-23_200406_RLink/`
  - `run_info.json`
  - `flippergotchi/logs/session_106.log`
  - `flippergotchi/telemetry/session_106.jsonl`
  - `flippergotchi/modules/module_100.jsonl`

## Latest Live Refresh Status (2026-05-25)

Rejected fresh attempt:

- `experiments/flipper_sd/supplemental/refresh_2026-05-25/rejected/devrun_2026-05-25_174358_RLink/`

Why this refresh is rejected:

- the raw log shows a successful `join -n "<redacted-target>"` text path and IP assignment
- but the run did not emit usable structured router telemetry
- `flippergotchi/telemetry/session_6.jsonl` is zero bytes
- the captured raw log does not include the expected `WIFI_STATUS` / `RSSI_LINK` stream used by
  this lesson

So the May 25 Router-Link attempt is kept as a rejected trace run only. Lesson 9 continues to use
the validated retained May 23 router-session sample as its actual teaching dataset.

## Actual Retained Observations

- The retained router-link run validates end-to-end `wifi -connect`, `wifi -status`, and `wifi -maintain` behavior on the Flipper path.
- The raw log shows the actual command and lifecycle sequence:
  - `fgcap`
  - `wifi -connect -n "<redacted-target>" -p <redacted>`
  - `wifi -maintain -ping 10 -rssi 2`
  - `wifi -status`
  - repeated `RSSI_LINK`
  - bounded stop and `wifi -disconnect`
- `session_106.jsonl` contains structured router state transitions:
  - `CONNECTING`
  - `GOT_IP`
  - `CONNECTED`
  - `MAINTAIN_ON`
- The retained run reached:
  - SSID `<redacted-target>`
  - IP `192.0.2.1`
  - channel `6`
- The retained structured `link_rssi` records show a stable connected-link signal range:
  - `16` `link_rssi` samples
  - minimum `-43 dBm`
  - maximum `-28 dBm`
  - average about `-33.6 dBm`
- This is the lesson where Wi-Fi shifts from passive observation to active participation in the network.

## Data Figures

### Connected-Link RSSI Sequence

```mermaid
xychart-beta
    title "Router Link RSSI Sequence"
    x-axis [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
    y-axis "RSSI dBm" -45 --> -25
    line [-43, -29, -43, -28, -30, -29, -30, -31, -30, -28, -30, -43, -43, -42, -30, -29]
```

### Lifecycle Sequence

| Step | Structured Signal | Example |
| --- | --- | --- |
| connect start | `wifi_event` | `CONNECTING` |
| IP obtained | `wifi_event` | `GOT_IP` with `192.0.2.1` |
| session stable | `wifi_status` | `CONNECTED` on channel `6` |
| maintain enabled | `wifi_event` | `MAINTAIN_ON` |
| link quality stream | `link_rssi` | repeated values from `-43` to `-28 dBm` |

### Connected-Link RSSI Summary

| Metric | Value |
| --- | ---: |
| samples | 16 |
| minimum | -43 |
| maximum | -28 |
| average | -33.6 |

### Why This Differs From Passive RSSI

- Passive observed RSSI belongs to whatever frames the sniffer happens to hear.
- `RSSI_LINK` belongs to the active station session itself.
- Router-link telemetry also carries lifecycle state and IP context, not only signal strength.

## Suggested Reading Order

1. `docs/lesson_notes/lesson_09_router_link_check/data/README.md`
2. `session_106.jsonl`
3. `session_106.log`
4. `module_100.jsonl`
5. `docs/lesson_notes/lesson_09_router_link_check/lesson_9_router_link_check_worked_sheet.md`

## What This Lesson Can Answer

- What router-session states appear during connect and maintain?
- How do `WIFI_EVENT`, `WIFI_STATUS`, and `RSSI_LINK` differ?
- What does connected-link RSSI look like in the retained run?

## What This Lesson Cannot Answer Yet

- CSI structure inside the connected session
- broad passive multi-channel environment behavior
- scheduler tradeoffs across many passive channels

## Worked Study Sheet

If you want a pre-filled example using the project template, open:

- `docs/lesson_notes/lesson_09_router_link_check/lesson_9_router_link_check_worked_sheet.md`

## Planned Follow-On

If you want to extend this lesson from `can connect` to `how well the local Wi-Fi link performs`,
open:

- `docs/lesson_notes/lesson_20_router_link_performance/lesson_20_router_link_performance.md`
