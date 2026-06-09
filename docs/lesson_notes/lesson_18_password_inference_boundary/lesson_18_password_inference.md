# Lesson 18 Note - Security-Related Evidence In Current-Hardware Packets

## Status

- `current-hardware evidence lesson`
- `built on Lessons 13, 16, and 17`
- `focuses on what current retained artifacts actually show`

Lesson 18 is not about abstract slogans. It is about reading the current artifacts correctly.

## Theory Focus

- security-related packets are not the same thing as passwords
- `EAPOL presence` is a meaningful event, but it is not the same thing as a retained password
- capture format determines what can be interpreted later
- known-profile validation and passive packet evidence answer different questions

## The Most Important Current-Hardware Split

### Passive And Not Joined

Current retained artifacts may show:

- beacon activity
- packet-family summaries
- bounded raw frame-byte packet retention during passive packet capture
- `EAPOL` counters when seen
- passive CSI

These artifacts describe the environment.

### Known Profile And Authorized Join

Current retained artifacts may additionally show:

- real connection validation
- IP address and gateway
- `WIFI_EVENT`
- `WIFI_STATUS`
- `RSSI_LINK`
- gateway ping and throughput command attempts

These artifacts describe your own active link.

## Current Evidence Base

Positive known-profile validation:

- `experiments/flipper_sd/devrun_2026-06-08_205719_RLink`

Current packet-summary evidence:

- `experiments/flipper_sd/devrun_2026-06-08_215129_Packet`
- `experiments/flipper_sd/devrun_2026-06-08_221029_Packet`

Current bounded raw-frame evidence:

- `experiments/flipper_sd/devrun_2026-06-08_224621_Packet`
- retained summary:
  - raw `.pcap` present
  - `14` total packets
  - `0` retained `EAPOL`-like frames
  - `0` retained protected data frames

Current router-speed diagnostics:

- `experiments/flipper_sd/devrun_2026-06-08_221844_RSpeed`

## What The Current Artifacts Really Show

The current lesson set can already demonstrate:

- a known profile can be validated by a real successful join
- passive packet evidence can show packet-family activity
- passive packet evidence can now also retain bounded frame bytes
- `EAPOL` and reconnect-related phenomena are meaningful state changes
- router-side measurements require actual association, not just passive listening

The practical reading rule is simple:

- passive artifacts tell you what the environment exposed
- authorized-link artifacts tell you what your own joined link did

## Why Lesson 18 Matters

Without this lesson, it is easy to confuse three different things:

- passive packet visibility
- authorized link validation
- stronger raw-ish packet retention

Lesson 18 is where those get separated using retained current-hardware evidence instead of
hand-waving.

## Data Status

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_18_password_inference_boundary/data/`

## Suggested Reading Order

1. `docs/lesson_notes/lesson_13_eapol_reconnect_observation/lesson_13_eapol_reconnect_observation.md`
2. `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/lesson_16_authorized_wifi_decoding_boundary.md`
3. `docs/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/lesson_17_raw_80211_monitor_mode_capture.md`
4. `docs/lesson_notes/lesson_18_password_inference_boundary/data/README.md`
5. this note
6. `docs/lesson_notes/lesson_18_password_inference_boundary/lesson_18_password_inference_worked_sheet.md`

## What This Lesson Can Answer

- what security-related evidence the current artifacts already contain
- why passive and authorized-link artifacts should not be mixed together
- why the known-password validation run is a more important lesson artifact than guessing from
  passive packets

## Worked Study Sheet

- `docs/lesson_notes/lesson_18_password_inference_boundary/lesson_18_password_inference_worked_sheet.md`
