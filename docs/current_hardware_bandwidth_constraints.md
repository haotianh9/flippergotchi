# Current Hardware Bandwidth Constraints

This note documents the practical bandwidth boundary on the current product path:

- `ESP32 -> UART -> Flipper app`
- optional `Flipper -> USB CDC host stream`
- `Flipper -> SD storage logs`

It is not a generic Wi-Fi theory note. It is the concrete runtime boundary for the current
FlipperGotchi stack.

Use it together with:

- `docs/current_hardware_development_guide.md`

## Current evidence update (2026-12-20)

The historical Wi-Fi matrix below remains valid for its measured configurations.
Subsequent evidence separates the two firmware backends:

- November UART diagnostics and the December 30-minute Walk demonstrate real RX queue saturation.
  The long Walk lost 135,889 bytes; zero parser errors and incomplete walk records do not imply
  byte-level completeness.
- Synthetic UART stress was attempted but produced no valid source frames. Controlled
  throughput/burst acceptance remains unresolved.
- December framed archive validation demonstrated recovery and verified resume on a representative
  82-file sweep, not an exhaustive archive pass.
- ESP-SDR Phase 2 completed 30 repeated manual actions on the 115200-baud Flipper UART path
  with zero reported drops/parser errors and 10/10 snapshot CRCs. It was not a continuous
  30-minute stream; raw-IQ throughput and heap endurance are not thereby validated.

See the [validation matrix](flippergotchi_validation_matrix.md),
[Walk Survey report](../experiments/walk_survey/reports/walk_soak_2026-12-10/walk_bundle_report.md),
and [SDR acceptance](../experiments/sdr_integration/phase2_uart_acceptance_final_20261219_234724/report.md).
The UART limit is shared; measured loads and failures are backend-specific.

## Why This Matters

The current project now supports:

- packet-family summaries
- bounded raw frame-byte `.pcap` retention
- structured telemetry, window, and module JSONL
- optional host-stream export over Flipper USB

Those are useful, but they all compete for the same small device-side budget:

- UART receive handling
- Flipper app CPU time
- Flipper heap and thread stack
- USB CDC state
- SD-card write throughput

So the real boundary is no longer just RF capability. It is also product-path bandwidth stability.

## Hardware Path And Theoretical Ceiling

Current app-side transport facts from the repo:

- Flipper UART baud:
  - `115200`
  - defined in `firmware/flipper_app/flippergotchi.c`
- Flipper UART RX worker chunk:
  - `256` bytes
  - defined as `FLIPPERGOTCHI_UART_RX_CHUNK_MAX`
- Flipper UART RX stream buffer:
  - `2048` bytes
  - defined in `firmware/flipper_app/services/uart_link.c`
- Host stream:
  - optional second CDC interface on the Flipper USB side
  - controlled by `FLIPPERGOTCHI_HOST_STREAM_ENABLED`

Practical implication:

- `115200` UART baud gives a theoretical upper bound of about `11.5 KB/s` of payload before
  higher-level framing, raw markers, CLI text, storage writes, and CDC overhead are considered.
- So the product path should not be treated as a full-rate retained monitor-capture channel.

## Observed Failure Mode

Observed during the `2026-06-14` to `2026-06-15` raw-capture push:

- the Flipper app was running
- the ESP32 was exporting raw-ish packet bytes over serial
- the Flipper app was:
  - writing raw UART logs
  - parsing telemetry lines
  - retaining raw frame-byte `.pcap`
  - updating UI state
  - exposing USB CDC control and optional host-stream paths

Observed symptom:

- Windows still saw Flipper USB identities such as `VID_0483:5740`
- but CDC ports became present-yet-unopenable
- recovery required forcing the Flipper into `DFU in FS Mode` and repairing with `qFlipper`

That is the most important product-path bandwidth warning so far:

- the stack can retain bounded raw frame-byte samples
- but sustained raw export plus normal logging/USB duties can push the Flipper runtime into an
  unstable state

## App-Side Bottlenecks That Were Present

Before the latest stability patch, the Flipper app had three especially expensive behaviors on the
raw path:

1. raw frame-byte retention wrote many tiny pieces to storage
2. UART RX filtering used per-callback `malloc/free`
3. raw capture had no explicit retained-byte cap on the Flipper side

That combination is exactly the kind of pattern that can turn a bounded lesson artifact path into a
runtime-stability problem.

## Stability Changes Now Applied

The app now applies these safeguards:

- raw UART filtering uses a fixed stack scratch buffer instead of per-callback `malloc/free`
- raw frame bytes are accumulated and written in UART-chunk-sized batches instead of one byte at a
  time
- raw frame-byte retention is explicitly capped:
  - `FLIPPERGOTCHI_RAW_FRAME_MAX_BYTES = 32768`
- module metadata now records:
  - `raw_frame_bytes`
  - `raw_frame_truncated`
- host stream is now explicitly compile-time switchable:
  - `FLIPPERGOTCHI_HOST_STREAM_ENABLED`

This does not make the product path a full monitor-mode recorder.

It makes the current lesson artifact path more honest and more survivable.

## First Post-Fix Smoke Result

Retained short validation run:

- `experiments/flipper_sd/devrun_2026-06-15_230559_Packet`
- action:
  - `Packet`
- dwell:
  - `8 s`
- channel:
  - `6`
- host-stream capture:
  - disabled

Observed retained module metadata:

- `raw_frame_bytes = 32768`
- `raw_frame_truncated = true`

Observed debug trail:

- multiple raw frame begin/close cycles were seen
- truncation was logged exactly at the configured cap:
  - `raw-frame: truncated at 32768 bytes`

Most important outcome:

- the run completed
- artifacts were pulled successfully
- `COM5` could still be reopened after the run

So this first post-fix result already shows a useful product improvement:

- bounded raw retention now hits the configured cap in a controlled way
- the same short run no longer immediately implies a Flipper recovery event

## Stability Matrix Results

Generated analyzer outputs for this matrix:

- `docs/generated/bandwidth_stability_2026-06-15.md`
- `docs/generated/bandwidth_stability_2026-06-15.json`

### Packet Sniffer, no host-stream

Retained runs:

- `experiments/flipper_sd/devrun_2026-06-15_231059_Packet`
- `experiments/flipper_sd/devrun_2026-06-15_231110_Packet`
- `experiments/flipper_sd/devrun_2026-06-15_231121_Packet`

Observed:

- all `3` runs completed
- all `3` runs retained readable `.pcap` artifacts
- all `3` runs kept `COM5` reopenable afterward
- retained raw bytes:
  - `19475`
  - `17548`
  - `21966`
- all `3` runs had:
  - `raw_frame_truncated = false`

Interpretation:

- bounded Packet capture at `5 s` is currently a stable default on the Flipper product path

### Packet Sniffer, host-stream enabled

Retained runs:

- `experiments/flipper_sd/devrun_2026-06-15_231254_Packet`
- `experiments/flipper_sd/devrun_2026-06-15_231307_Packet`

Observed:

- both runs completed
- `COM8` enumerated and was used as the host-stream port
- both runs had:
  - `stream_error = null`
  - `raw_frame_bytes = 32768`
  - `raw_frame_truncated = true`
- both runs still kept `COM5` reopenable afterward

Interpretation:

- enabling host-stream increases pressure enough that the retained raw artifact quickly reaches the
  configured cap
- but with the current app-side protections, the product path remained usable

### EAPOL Capture Manual, no host-stream

Retained runs:

- `experiments/flipper_sd/devrun_2026-06-15_231356_EAPMan`
- `experiments/flipper_sd/devrun_2026-06-15_231413_EAPMan`
- `experiments/flipper_sd/devrun_2026-06-15_231441_EAPMan`

Observed:

- `10 s`, `20 s`, and `30 s` long-window runs all completed
- all runs kept `COM5` reopenable afterward
- the raw path hit the cap during these long windows

Interpretation:

- long EAPOL-manual transport windows are now bounded rather than runaway
- the cap is doing real work here

### EAPOL Capture Manual, host-stream enabled

Retained runs:

- `experiments/flipper_sd/devrun_2026-06-15_231642_EAPMan`
- `experiments/flipper_sd/devrun_2026-06-15_231846_EAPMan`

Observed:

- a `10 s` host-stream run completed successfully
- a `30 s` host-stream run also completed successfully
- both had:
  - `stream_error = null`
  - readable module / telemetry / window artifacts
  - readable bounded `.pcap`
  - `raw_frame_bytes = 32768`
  - `raw_frame_truncated = true`
- both kept `COM5` reopenable afterward

Interpretation:

- this is the strongest current evidence that the bounded raw path is now operationally stable
  enough for lesson-grade retained artifacts

### Router Link And Router Speed Test

Retained joined-link runs:

- `experiments/flipper_sd/devrun_2026-06-17_232305_RLink`
- `experiments/flipper_sd/devrun_2026-06-17_232351_RSpeed`
- `experiments/flipper_sd/devrun_2026-06-17_232521_RSpeed`

Observed:

- all three runs completed on the normal `Flipper -> UART -> ESP32` path
- the no-PC `20A` path retained:
  - `GOT_IP`
  - `LINK_PING`
  - repeated `RSSI_LINK`
  - clean disconnect
- the receiver-assisted `20B` path retained:
  - `GOT_IP`
  - `LINK_PING`
  - `SPEED_TEST`
  - matching nonzero receiver bytes in:
    - `experiments/flipper_sd/receiver_2026-06-17_2325_RSpeed20B.json`
- none of these joined-link runs required host-stream capture to produce lesson-grade artifacts

Interpretation:

- link-performance lessons are much lighter than bounded raw-frame export on the product path
- the main difficulty in `RLink` and `RSpeed` is join-state correctness and output semantics, not
  raw-bandwidth saturation
- the sharp bandwidth boundary is therefore on raw-ish packet retention, not on structured
  joined-link telemetry

## Accepted Current Settings

Current accepted product-path settings:

- `Packet Sniffer`
  - `5 s`
  - acceptable as a default bounded raw lesson action
- `Packet Sniffer + host-stream`
  - acceptable for diagnostics
  - expect the raw frame cap to be reached more often
- `EAPOL Capture Manual`
  - bounded and usable as a transport-stability path
  - expect long windows to hit the raw frame cap
- `EAPOL Capture Manual + host-stream`
  - acceptable for bounded diagnostics
  - do not treat it as an unlimited raw recorder

## Historical Host-Side Edge Case

A small but repeatable host-side artifact remains:

- after some runs, artifact pull logs show a first-attempt control-port error such as:
  - `WriteFile failed ... The device does not recognize the command`
- in the current matrix, that recovered automatically and did not require Flipper recovery

So this is still worth cleaning up later, but it is no longer the same class of failure as the
earlier Flipper runtime collapse.

December archive testing subsequently found and addressed additional serial handle lifecycle
failures; see the [representative verification](../experiments/walk_survey/live_validation_2026-12-10/validation_summary.md).
This is not a guarantee of loss-free transfer for every future session.

## What The Current Product Path Should Be Used For

Good fit:

- bounded raw frame-byte exemplars
- packet-family summary plus a small retained `.pcap`
- canonical lesson artifacts
- EAPOL/protected-frame attempts where the goal is a sample, not exhaustive retention

Bad fit:

- assuming packet-summary counts and retained `.pcap` counts should match
- assuming the Flipper path can preserve every frame seen during a high-activity dwell
- long unconstrained raw serial capture as if it were a Linux monitor adapter

## Recommended Bandwidth Test Matrix

The right way to test this boundary is to treat it as a product-path throughput study.

Minimum matrix:

1. `Packet Sniffer`, `5 s`, no host-stream capture
2. `Packet Sniffer`, `5 s`, host-stream capture enabled
3. `EAPOL Capture Manual`, `10 s`, channel-targeted
4. `EAPOL Capture Manual`, `20 s`, channel-targeted
5. `EAPOL Capture Manual`, `30 s`, channel-targeted
6. `Router Link Check`, joined no-PC path
7. `Router Speed Test 20A`, joined ping path
8. `Router Speed Test 20B`, joined UDP path with receiver confirmation

For each run, record:

- action name
- dwell time
- whether host-stream capture was enabled
- `raw_frame_bytes`
- `raw_frame_truncated`
- final `FGPKT_SUM` counters
- whether the `.pcap` remained readable
- whether Flipper USB CDC stayed recoverable without reboot

Pass condition for a stable product-path setting:

- raw artifact retained
- structured logs retained
- Flipper app remains responsive
- USB CDC can still be reopened after the run

Fail condition:

- app freeze
- USB CDC present but unopenable
- forced DFU recovery needed
- raw artifact unreadable or missing despite capture start

## Current Honest Boundary

As of this note:

- the current hardware can retain bounded raw-ish packet artifacts on the Flipper path
- the current hardware can also retain stable joined-link telemetry for:
  - `GOT_IP`
  - `RSSI_LINK`
  - gateway ping
  - receiver-assisted UDP speed-test results
- the current hardware cannot yet be treated as a stable, sustained, full-copy raw packet logger on
  the Flipper path
- the real lesson/product boundary is therefore:
  - `summary + bounded exemplar + joined-link telemetry`, not
  - `full retained packet history`

## Related Files

- `firmware/flipper_app/flippergotchi.c`
- `firmware/flipper_app/services/uart_link.c`
- `firmware/flipper_app/services/uart_link.h`
- `firmware/flipper_app/services/app_config.h`
- `docs/generated/bandwidth_stability_2026-06-15.md`
- `docs/generated/signal_model_overview_2026-06-17.md`
- `docs/current_hardware_development_guide.md`
- `learning/notes/c1_rf_discovery/rf_discovery.md`
