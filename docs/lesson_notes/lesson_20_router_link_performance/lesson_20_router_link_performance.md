# Lesson 20 Note - Router Link Performance

## Status

- `current-hardware evidence lesson`
- `20A no-PC path attempted and retained`
- `20B receiver-assisted path attempted and retained`

Lesson 20 is now split into two explicit versions because they answer different questions.

## 20A - No-PC Router/Gateway Core

### Goal

Measure the owned Wi-Fi link without requiring any second host.

### Target Data

- `GOT_IP`
- gateway ping
- `RSSI_LINK`
- optional router-session CSI

### Current-Hardware Evidence

Known-profile positive validation baseline:

- `experiments/flipper_sd/devrun_2026-06-08_205719_RLink`
  - proves that the saved known profile can associate and reach `GOT_IP`

Current v0.7 speed-test no-PC diagnostic:

- `experiments/flipper_sd/devrun_2026-06-08_220054_RSpeed`
- `experiments/flipper_sd/devrun_2026-06-08_231202_RSpeed`
- refreshed clean no-PC diagnostic:
  - `experiments/flipper_sd/devrun_2026-06-09_002042_RSpeed`
- latest no-PC rerun after the refreshed blind-flash attempt:
  - `experiments/flipper_sd/devrun_2026-06-09_082745_RSpeed`

What the current v0.7 diagnostic proves:

- `FGCAP` is visible on the Flipper product path
- `Router Speed Test` now tries both:
  - `wifi -connect`
  - legacy `join` fallback
- the Flipper app no longer advances into ping or throughput before the join result is known

What the current diagnostic result was:

- `wifi -connect` emitted:
  - `WIFI_EVENT CONNECTING`
  - `WIFI_EVENT CONNECT_FAILED`
  - `WIFI_STATUS DISCONNECTED`
- after that, the app fell back to legacy `join`
- legacy `join` also failed to reach `IP address` / `Gateway`

The refreshed `2026-06-09` run is the cleanest current no-PC diagnostic because it was captured
after the app-side sequencing was already fixed:

- `wifi -connect` is attempted first
- no ping is attempted before link readiness
- fallback `join` is attempted only after the v2 path fails

So `20A` is now beyond pure planning. It has a retained current-hardware diagnostic dataset.

The newest `2026-06-09_082745_RSpeed` rerun did not improve the link result:

- `wifi -connect` still failed
- legacy `join` still failed
- no `IP address` or `Gateway` was retained

That is useful because it shows the lesson blocker is still actual router-session bring-up on the
currently running board runtime, not missing lesson structure.

## 20B - Receiver-Assisted Throughput Extension

### Goal

Measure local-link goodput once a LAN receiver is available.

### Receiver Used In The Current Attempt

- receiver host IP:
  - `<redacted-target>`
- UDP target port:
  - `5001`

### Current-Hardware Evidence

Receiver-assisted speed-test diagnostic:

- `experiments/flipper_sd/devrun_2026-06-08_221844_RSpeed`
- refreshed clean receiver-assisted diagnostic:
  - `experiments/flipper_sd/devrun_2026-06-09_002141_RSpeed`
  - receiver summary:
    - `experiments/flipper_sd/receiver_2026-06-09_0020_RSpeed20B.json`
- latest receiver-assisted rerun:
  - `experiments/flipper_sd/devrun_2026-06-09_082956_RSpeed`
  - receiver summary:
    - `experiments/flipper_sd/receiver_2026-06-09_0828_RSpeed20B.json`

What that retained run proves:

- the Flipper app loads the SD-backed receiver config
- the ESP32 receives:
  - `wifi -ping -target gw -count 10`
  - `wifi -throughput -proto udp -target <redacted-target> -port 5001 -duration 5000`

What the current diagnostic result was:

- no `SPEED_TEST` telemetry event was retained
- the throughput command was emitted
- the prerequisite join was still not up, so the test never became a successful transfer
  measurement
- the receiver summary recorded:
  - `0` UDP bytes
  - `0` TCP bytes
  - `0` connections
- the newest `2026-06-09_0828` receiver summary shows the same outcome:
  - receiver ready
  - `0` UDP bytes
  - `0` TCP bytes
  - `0` TCP connections

That makes the current blocker very explicit: the LAN receiver path is ready, but the radio session
never became usable enough to send data.

So `20B` is also now beyond pure planning. It has a retained current-hardware diagnostic dataset.

## Why 20A And 20B Are Different

`20A` answers:

- did the link come up?
- can the gateway be reached?
- what are latency and loss?

`20B` answers:

- if a receiver exists, how much data can the local link actually move?

That is why both belong in the finished course.

## The Key Difference With And Without Password

Without password or authorized join:

- passive RSSI
- beacon yield
- packet-family activity
- passive CSI

With a known saved profile:

- connection validation
- IP and gateway
- `RSSI_LINK`
- `link_ping`
- throughput command path

Lesson 20 only exists because the second group of artifacts becomes possible.

## Data Status

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_20_router_link_performance/data/`

## Suggested Reading Order

1. `docs/lesson_notes/lesson_09_router_link_check/lesson_9_router_link_check.md`
2. `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/lesson_16_authorized_wifi_decoding_boundary.md`
3. `docs/lesson_notes/lesson_20_router_link_performance/data/README.md`
4. this note
5. `docs/lesson_notes/lesson_20_router_link_performance/lesson_20_router_link_performance_worked_sheet.md`

## What This Lesson Can Answer

- why no-PC and receiver-assisted link tests are different
- what the current hardware already proves on each path
- where the current blocker now really sits in the runtime path
- why known-profile validation is the prerequisite for link-performance lessons
- why a configured receiver is not the blocker in the current `20B` dataset

## Worked Study Sheet

- `docs/lesson_notes/lesson_20_router_link_performance/lesson_20_router_link_performance_worked_sheet.md`
