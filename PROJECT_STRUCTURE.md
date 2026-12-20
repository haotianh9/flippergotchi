# FlipperGotchi — Project Structure

FlipperGotchi separates code by **where it runs**, and keeps study content in two tracks.

## Code Buckets

### 1. `firmware/` — device-side code

Everything that runs on hardware.

- `firmware/flipper_app/` — Flipper Zero app (unified action catalog, three-mission agent core —
  Survey / Owned Link / Protocol Lab, services, two-level UI)
- `firmware/esp32_firmware/ESP32Marauder/` — ignored owned Marauder working clone
- `firmware/esp32_firmware/sdr_bridge/` — owned ESP-SDR build-time UART overlay (separate image)
- `firmware/usb_cdc_probe/`, `firmware/usb_csi_probe/` — ESP32 probe sketches used during bring-up

### 2. `tools/` — host ↔ hardware

Scripts that talk to the Flipper or the ESP32 over USB/serial. They build, flash, push, pull, and
drive actions, but they do not analyse data.

- `build_v08_release.ps1` — one-pass Flipper + ESP32 release build (historical name; emits the
  current v1.0 FAP)
- `push_flippergotchi_fap.py`, `push_v08_release_to_flipper.py`, `blind_flash_v08_via_flipper.py`
- `package_esp_flasher_bundle.py` — build the ESP Flasher bundle
- `pull_flippergotchi_logs.ps1` — pull logs from the Flipper SD
- `clean_flippergotchi_logs.ps1`
- `run_flippergotchi_action.py`, `run_packet_repeatability.py` — drive actions on the Flipper
- `run_ab_trials.py` — randomised multi-location A/B harness (adaptive `Auto` vs baseline `Bench`);
  writes a per-location manifest under `experiments/ab_multilocation/`
- `listen_flippergotchi_stream.py` — read the live USB CDC stream
- `provision_marauder_wifi.py` — provision Wi-Fi on the ESP32 over serial
- `espsdr_probe.py` — PC-direct ESP-SDR probe client (Phase 1 of
  `docs/sdr_lte_integration_plan.md`): SYNC/INFO/CAPS/FREQ/CAP16/CAP20/SPEC with CRC32 checks
- `build_espsdr_s2.ps1` — build ESP-SDR for ESP32-S2 from the read-only `vendor/esp-sdr` submodule
- `build_espsdr_flipper.ps1` — build the Phase 2 Flipper bridge firmware: copies `vendor/esp-sdr`
  to a throwaway work dir, applies `firmware/esp32_firmware/sdr_bridge/` (fgcap/fgradio/fgsdr
  bridge, UART0 115200), builds `build-flipper` without touching the submodule
- `flipper_sdr_bridge.py` — host client for the bridge protocol (cap/config/spectrum/power/snapshot)
- `package_espsdr_flash_bundle.py` — stage the ESP-SDR ESP-IDF flash bundle + esptool command
  (staging only; flashing needs explicit approval and manual BOOT/RESET recovery)
- `write_router_speed_test_config.py`, `router_speed_test_receiver.py` — router speed-test rig

**`fgflipper.py`** is the shared helper for this folder. `detect_flipper_control_port()` and
`open_storage()` live there once instead of being copied into four scripts; `ensure_ufbt_scripts()`
puts the uFBT CLI scripts on `sys.path` idempotently. Every script here adds its own directory to
`sys.path` and then imports it.

### 3. `analysis/` — on-computer analysis (no hardware)

Pure offline processing of captured data.

- `analyze_flippergotchi.py` — parse logs/telemetry/windows into summaries
- `export_wireshark.py`, `inspect_wireshark.py`, `verify_wireshark_setup.py` — pseudo-PCAP tooling
- `inspect_raw_80211_pcap.py` — raw 802.11 PCAP inspector
- `extract_handshake.py` — raw 802.11 pcap → hashcat mode 22000 (FCS + QoS aware)
- `calibrate_scheduler.py` — Phase-1 scheduler calibration from retained windows JSONL
- `replay_scheduler.py` — replay retained windows through the scheduler policy and
  compare candidate policies (carries a line-cited Python port of `channel_scheduler.c`)
- `analyze_ab_trials.py` — aggregate A/B manifests: new BSSIDs/min with a bootstrap 95% CI; refuses
  to claim a win below 3 trials per arm
- `write_flippergotchi_latex_report.py` — LaTeX report writer
- `clean_flippergotchi_report.ps1`
- `audit_handshake.py` — guardrailed own-network handshake audit (Lesson 21)
- `bench_pmk.py` — measures real PMK-derivation implementations (hashlib, `cryptography`,
  `pycryptodome`, `passlib`, node, `openssl` CLI, multiprocessing) and candidate generators.
  Each backend is verified against the 802.11i test vector before it is timed, so the numbers
  quoted in the handshake-audit topic are measured rather than estimated

**`fgutil.py`** is the shared helper for this folder, holding the single implementation of the PCAP
reader (`read_pcap`) and the 802.11 frame helpers (`data_header_length`, `is_qos_data_subtype`,
`executable_exists`). Import it the same way:

```python
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fgutil
```

### 4. `experiments/` — retained run data

Raw captures are ignored here; a fresh clone keeps manifests and sanitized derived reports. The tracked
synthetic substitute is `tests/fixtures/minimal_run/`. See `docs/evidence_policy.md`.

- `flipper_sd/` — dated `devrun_*` bundles plus `supplemental/`
- `experiments/flipper_sd/CAPTURES.md` — index of every `raw_frames/*.pcap`: frames, EAPOL-Key
  count, mode-22000 records, SSID. Only one of 25 carries a handshake, so check here before
  searching for evidence
- `scheduler_optimization/` — the auto-agent improvement record: progress table, the offline
  reward validation, and the hardware verification. Start at
  `experiments/scheduler_optimization/README.md`
- `ab_multilocation/` — the randomised multi-location A/B runbook plus collected `ab_*` bundles
- `uart_diagnostics_2026-11-20/` — committed derived report for the Experiment 1 UART-counter
  hardware matrix (`uart_diagnostics.md`/`.json`), generated by
  `analysis/audit_uart_diagnostics.py`
- `walk_survey/` — exported one-start passive Walk Survey bundles (raw, git-ignored) and their
  committed analysis; see `docs/walk_survey.md`, `tools/export_walk_survey.py`,
  `tools/verify_walk_manifest.py`, `analysis/analyze_walk_survey.py`,
  `tools/report_walk_bundle.py` (one-command offline review) and
  `analysis/shadow_stop_eval.py`
- `sdr_integration/` — S2 direct USB and Flipper UART SDR build/acceptance evidence
- `uart_stress/` — attempted synthetic UART stress reports and unresolved acceptance

- `experiments/flipper_sd/validation_snapshot_2026-05-23.md` — historical baseline map

## Content Tracks

### Track 1: `pentest/` — Autonomous Penetration Testing

Content for autonomous WiFi assessment: auto-agent, active scanning, EAPOL capture, deauth trials,
and directed active operations against owned/targeted networks.

- `pentest/docs/` — auto-agent policy/data summary, Marauder CSI UART API proposal
- `pentest/experiments/EXPERIMENT_INDEX.md` — classifies devrun baselines by pentest relevance

See `pentest/README.md` for details.

### Track 2: `learning/` — Educational

A theory-first WiFi learning path built around retained current-hardware evidence.

- `learning/notes/` — three merged cluster notes (`c1_rf_discovery`, `c2_owned_link`,
  `c3_scheduler`) plus per-topic data packs under `<cluster>/data/<topic>/`
- `learning/evidence/` — evidence bundles shared by more than one cluster, stored once
- `learning/study_guides/` — WiFi study plan and template, future extensions
- `learning/docs/` — Marauder bring-up notes, vendor notes
- `learning/experiments/EXPERIMENT_INDEX.md` — classifies devrun baselines by lesson relevance

See `learning/README.md` for details.

## Shared (root level)

- `vendor/` — upstream reference repos (read-only submodules)
- `docs/` — shared cross-cutting docs (architecture, validation matrix, hardware guide, report,
  SDR/LTE integration plan in `docs/sdr_lte_integration_plan.md`, and the detailed S2/S3 RF
  benchmark campaign in `docs/rf_characterization_campaign.md`)
- `experiments/` — retained experiment data referenced by both tracks
- `shared/` — empty placeholder from the original development plan; no protocol
  schemas live here. The real command/telemetry surface is defined in
  `firmware/flipper_app/services/*.h` and documented in
  `docs/flippergotchi_architecture.md`
- `release/` — release artifacts
- `out/` — build output and logs

## Build

Build the Flipper app:

```
cd firmware/flipper_app && ufbt
```

Build the Marauder v1.0 release artifacts (Flipper app + ESP32 firmware + flasher bundle):

```
powershell -ExecutionPolicy Bypass -File tools/build_v08_release.ps1
```

The ESP-SDR standalone/bridge builds are separate targets; see
[firmware dependencies](firmware/esp32_firmware/DEPENDENCIES.md).
The unified Radio OS is a roadmap, not a buildable firmware in this tree.

Analyse a pulled capture directory:

```
python analysis/analyze_flippergotchi.py experiments/flipper_sd/<pull_dir>
```

See the root `README.md` for full build, flash, and analysis instructions.

## Security Posture

This project supports both authorized penetration testing and educational use. Safety constraints
that prevent garbage input, runaway durations, and undefined behavior are retained. Unnecessarily
restrictive defaults that blocked legitimate authorized use have been streamlined. Lesson 21 adds a
narrow, code-enforced exception for auditing your **own** access point only.

In v1.0 the three missions are additionally bounded: **Survey** needs no authorization for passive
observation, but its Auto policy may select a ready router-link action or an allowlisted
`Active Deauth Trial`; **Owned Link** is router-transport-only, and **Protocol Lab** is passive-only
and gated by a decisive
`protocol_lab_authorized` flag (set by a deliberate manual EAPOL capture in-session, or by
`protocol_lab_authorized=1` in `active_targets.txt`). Deauth is bounded and owned-network-only; in
the Survey/Auto ladder it is auto-eligible only when a validated owned-target trial plan is ready,
and it is never reached from the Owned-Link or Protocol-Lab mission loops. See
`README.md` §*Authorization & Mission Safety* for the exact gate.
