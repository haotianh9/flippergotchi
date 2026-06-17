# Current Hardware Project Priorities

This note keeps the next project steps inside the current validated hardware boundary:

- `Flipper Zero`
- `current ESP32 Wi-Fi board`
- `current v0.7 FlipperGotchi app`
- `current owned Marauder-compatible firmware`
- `Flipper SD`
- `Windows Python / Wireshark analysis tools`

Related boundary note:

- `docs/current_hardware_bandwidth_constraints.md`

## Current Evidence Snapshot

Already captured on current hardware:

- known-profile validation:
  - `experiments/flipper_sd/devrun_2026-06-08_205719_RLink`
  - this is the important `with password` baseline
  - it proves that the saved profile for `<redacted-target>` can really associate and reach
    `GOT_IP`
- packet-family summary on the Flipper product path:
  - `experiments/flipper_sd/devrun_2026-06-08_215129_Packet`
  - `experiments/flipper_sd/devrun_2026-06-08_221029_Packet`
  - these prove `FGPKT_SUM`, `packet_summary`, and populated packet windows
- bounded raw frame-byte retention on the Flipper product path:
  - `experiments/flipper_sd/devrun_2026-06-08_224621_Packet`
  - this proves the current Packet path now retains:
    - a pulled `raw_frames/session_0.pcap`
    - real frame bytes, not only summaries
  - current retained summary of that artifact:
    - `14` total packets
    - `10` management
    - `2` data
    - `0` EAPOL-like
    - `0` protected data
  - latest channel-6 targeted retry:
    - `experiments/flipper_sd/devrun_2026-06-09_083135_Packet`
  - this latest retry proves a subtler but very important boundary:
    - retained `FGPKT_SUM` and packet window counts can report large passive activity on channel `6`
    - the bounded retained `.pcap` is still only a sample, not a full retained copy of every
      packet counted in the summaries
    - in that run:
      - packet summaries reported `MGMT:2630 DATA:1183 EAPOL:0`
      - the retained raw `.pcap` still summarized to only `10` management frames and `0` data /
        protected / EAPOL-like frames
  - first post-fix bandwidth smoke run:
    - `experiments/flipper_sd/devrun_2026-06-15_230559_Packet`
  - this run is important for product-path stability, not packet semantics:
    - `raw_frame_bytes = 32768`
    - `raw_frame_truncated = true`
    - the run completed and `COM5` was still reopenable afterward
- active-scan command-path diagnostics:
  - `experiments/flipper_sd/devrun_2026-06-08_220328_ActScan`
  - `experiments/flipper_sd/devrun_2026-06-08_220419_DirScan`
  - these prove `fgscan` execution plus `FGSCAN DONE COUNT:0`
- repeatability bundle:
  - `experiments/flipper_sd/supplemental/lesson_19/repeatability_2026-06-08_220552_same_location_v07`
- TrackAP comparison run:
  - `experiments/flipper_sd/devrun_2026-06-08_221235_TrackAP`
- router-speed diagnostics:
  - `experiments/flipper_sd/devrun_2026-06-08_220054_RSpeed`
  - `experiments/flipper_sd/devrun_2026-06-08_221844_RSpeed`
  - these prove `link_ping` parsing and the configured throughput command path
  - refreshed paired diagnostics:
    - `experiments/flipper_sd/devrun_2026-06-09_002042_RSpeed`
    - `experiments/flipper_sd/devrun_2026-06-09_002141_RSpeed`
    - `experiments/flipper_sd/receiver_2026-06-09_0020_RSpeed20B.json`
  - latest rerun after the renewed blind-flash attempt:
    - `experiments/flipper_sd/devrun_2026-06-09_082745_RSpeed`
    - `experiments/flipper_sd/devrun_2026-06-09_082956_RSpeed`
    - `experiments/flipper_sd/receiver_2026-06-09_0828_RSpeed20B.json`
  - these are the clean same-session `20A` and `20B` diagnostics for the current runtime:
    - `20A` still fails before `GOT_IP`
    - `20B` confirms the receiver side is reachable and waiting, but receives `0` UDP bytes and
      `0` TCP bytes because join never completes first

## Most Important Data Difference: Without Password Versus With Known Password

Without password or active association, the current artifacts can show:

- `AP Scan`
- `Beacon Sniffer`
- `Packet Sniffer`
- observed `RSSI`
- `FGPKT_SUM`
- packet-family counts
- bounded raw frame-byte PCAP during passive packet sniffing
- passive CSI

With a known saved profile, the current artifacts can additionally show:

- connection attempt state
- `WIFI_EVENT`
- `WIFI_STATUS`
- `GOT_IP` when association succeeds
- router IP / gateway context
- `RSSI_LINK`
- gateway `link_ping`
- router-session CSI
- throughput commands when a receiver is configured

So the practical curriculum split is:

- `without password`: passive environment observation
- `with known password`: owned-link validation and active link measurement

## Priorities

- `P0`: stabilize session and log alignment
  - keep `raw/telemetry/windows/modules` consistent for every action
  - keep accepted, diagnostic, and rejected runs clearly separated
- `P0.5`: keep one shared signal model before more optimization work
  - unify:
    - `observed RSSI`
    - `beacon yield`
    - `packet counters`
    - `CSI summary`
    - `RSSI_LINK`
    - `link_ping`
    - `speed_test`
  - the analyzer now has retained report outputs proving that one summary can already combine:
    - passive RSSI
    - packet yields
    - CSI summary
    - `RSSI_LINK`
    - ping
    - throughput fields when present in retained telemetry
  - current generated references:
    - `docs/generated/signal_model_overview_2026-06-15.md`
    - `docs/generated/bandwidth_stability_2026-06-15.md`
  - keep `CSI` distinctions explicit:
    - `passive` vs `router`
    - `summary` vs `raw`
- `P1`: keep `Packet Sniffer` as a first-class scheduler signal
  - validated fields now include:
    - `mgmt_frames`
    - `ctrl_frames`
    - `data_frames`
    - `eapol`
    - `fcs_fail_reported`
    - `unique_transmitter_count`
    - `unique_receiver_count`
  - next step is not more API sketching, but better retained packet bundles and analysis
- `P1.2`: push raw-ish capture to the actual current-hardware upper bound
  - already validated on the Flipper product path:
    - `FGPKT_SUM`
    - packet-family windows
    - bounded `raw_frames/*.pcap` retention
  - already confirmed both in retained artifacts and source:
    - `Buffer::append(...)`
    - `pcapOpen(...)`
    - `saveSerial()` with `[BUF/BEGIN]...[BUF/CLOSE]`
  - next validation tasks:
    - capture a canonical raw `EAPOL` frame-byte sample
    - capture a canonical protected/encrypted data-frame byte sample
    - keep documenting the difference between:
      - high-count packet summaries
      - bounded retained `.pcap` samples
    - determine whether a bounded Flipper-side raw lesson path is enough, or whether the real
      product boundary still stops short of a fuller retained packet workflow
- `P1.3`: quantify and respect the product-path bandwidth boundary
  - treat the Flipper raw path as:
    - `ESP32 UART ingest`
    - optional `USB host stream`
    - SD-card retention
  - use the documented bandwidth test matrix in:
    - `docs/current_hardware_bandwidth_constraints.md`
  - accepted settings must keep:
    - app responsiveness
    - readable retained artifacts
    - USB CDC reopenability after the run
- `P1.5`: finish `Lesson 15` active AP discovery validation
  - current product path now proves:
    - `fgscan` command emission
    - `FGSCAN DONE`
  - remaining step:
    - capture at least one retained run with real `FGSCAN RESULT`
- `P2`: keep CSI inside the same shared evidence model
  - `Passive CSI Summary`
  - `Router CSI Summary`
  - `Passive` and `router` CSI should be compared against both passive and active link states
- `P2.5`: finish `Lesson 20A` and `20B`
  - `20A` no-PC core:
    - known profile
    - `GOT_IP`
    - gateway `link_ping`
    - `RSSI_LINK`
    - optional router CSI
  - `20B` receiver-assisted extension:
    - configured LAN target
    - UDP throughput
    - optional TCP throughput
  - current diagnostic evidence already shows:
    - `20A` no-PC and `20B` receiver-assisted flows are both represented by retained diagnostic
      runs
    - the receiver-side tooling for `20B` is now in-repo and validated
    - the remaining problem is still stable router-session bring-up on the currently running ESP32
      runtime
- `P3`: compare scheduler strategies only after the shared evidence model is stable
- `P4`: keep `Active Validation` and `Active Deauth Trial` clearly separated
  - `Active Validation`
    - bounded passive validation
    - default no allowlist in v0.7
    - no RF transmission required
  - `Active Deauth Trial`
    - packet-injection action
    - allowlist still required by default
- `P5`: keep `Controlled Deauth Lab` bounded and separate

## Practical Closeout Targets

For the current-hardware curriculum tail, the clean target is:

- `Lesson 15`
  - at least one run with `FGSCAN RESULT`
- `Lesson 16`
  - current-hardware `with password` versus `without password` comparison
- `Lesson 17`
  - prove exactly where the raw-ish boundary currently lands using retained `.pcap` evidence
- `Lesson 18`
  - compare passive packet evidence, raw-ish packet evidence, and known-profile join evidence
- `Lesson 19`
  - five valid repeatability packet runs plus one `TrackAP` comparison
- `Lesson 20A`
  - gateway ping retained dataset
- `Lesson 20B`
  - receiver-assisted throughput retained dataset

## Default Update Path

The default v0.7 field path remains:

- `computer USB -> Flipper`
- `Flipper UART/GPIO -> ESP32`

But direct engineering debugging remains acceptable when needed:

- `computer USB -> ESP32`

Important deployment note learned from this closeout pass:

- replacing `flippergotchi.fap` on Flipper is more reliable when the old app is closed and removed
  first

The updated helper now does exactly that:

1. `loader close`
2. remove old `/ext/apps/GPIO/flippergotchi.fap`
3. send fresh `.fap`

## Current Deployment Boundary

The repo now has:

- a proven direct `PC -> ESP32-S2` flashing path
- a proven `computer -> Flipper` app/bundle push path
- a best-effort blind `ESP Flasher` automation helper:
  - `tools/blind_flash_v07_via_flipper.py`

What is not yet proven by retained post-flash runtime evidence:

- that the currently attached ESP32 has actually switched to the newest rebuilt firmware via the
  blind `ESP Flasher` route

Why that conclusion is honest:

- the current board still reports `FGCAP API:2`
- but its runtime log still emits the older connect-failure text:
  - `Could not connect to WiFi network`
- it does **not** yet emit the newer rebuilt diagnostics such as:
  - timeout text with `after 30000 ms`
  - disconnect `reason/status` detail
  - `GW:` in `WIFI_STATUS`
- latest verification run:
  - `experiments/flipper_sd/devrun_2026-06-09_082103_RLink`
  - this rerun happened after the refreshed blind-flash sequence and still shows the older runtime
    signature

So the current deployment boundary is:

- `Flipper app update path`: verified
- `ESP32 direct USB flash path`: verified
- `ESP32 remote blind flash via Flipper ESP Flasher`: attempted and tooled, but not yet proven by
  retained runtime signature on the board

## Product-Path Bandwidth Boundary

The current raw-ish packet path must now be treated as a bounded product path, not as an unlimited
capture path.

What has now been documented explicitly:

- raw serial packet export can stress:
  - Flipper UART ingest
  - SD-card retention
  - USB CDC stability
- the Flipper app now mitigates this with:
  - chunked raw-frame writes
  - fixed-buffer UART filtering
  - explicit raw-frame byte cap
- the detailed note and test matrix live in:
  - `docs/current_hardware_bandwidth_constraints.md`
- current accepted post-fix settings now include:
  - `Packet Sniffer 5 s`
  - `Packet Sniffer 5 s + host-stream`
  - `EAPOL Capture Manual 10-30 s`
  - `EAPOL Capture Manual 10-30 s + host-stream`
- the raw frame cap should be treated as expected behavior on longer or heavier runs, not as a
  parser bug:
  - `raw_frame_bytes = 32768`
  - `raw_frame_truncated = true`

## Explicitly Not Current Priorities

- `GPS`
- `ESP32-C5`
- `LoRa`
- `HaLow`
- `openwifi`
- Linux-only raw monitor-mode comparison hardware
