# FlipperGotchi Lesson Notes

This folder organizes the current retained evidence into one separate study note per lesson.

Folder naming rule:

- each lesson now lives in its own folder named `lesson_XX_topic`
- the zero-padded lesson number is part of the folder name on purpose, so lesson order is obvious
- the main note, worked sheet, and any curated teaching data live inside the same numbered folder

Course boundary:

- current hardware only: `Flipper Zero + current ESP32 Wi-Fi board + current v0.8 app + current owned Marauder-compatible firmware + Flipper SD + Windows analysis tools`
- no new hardware is required for the current lessons
- `GPS`, `ESP32-C5`, `LoRa`, `HaLow`, `openwifi`, multi-node sync, and similar topics are future extensions only

Use these notes together with:

- `learning/study_guides/flippergotchi_wifi_study_plan.md`
- `learning/study_guides/flippergotchi_wifi_study_template.md`
- `docs/current_hardware_development_guide.md`
- `docs/current_hardware_bandwidth_constraints.md`
- `learning/study_guides/future_extensions.md`
- `experiments/flipper_sd/README.md`
- `experiments/flipper_sd/validation_snapshot_2026-05-23.md`

Each lesson folder keeps two primary markdown files on purpose:

- `lesson_X_topic.md`
  - the main lesson note with theory, retained observations, and lesson boundary
- `lesson_X_topic_worked_sheet.md`
  - the guided reading sheet for walking through the data and writing conclusions

Worked examples currently exist for Lessons `0-20`, but the tail lessons have different completion
states.

Lesson `15` now has an implemented code surface for `Active AP Scan / Directed Active Scan`, but it
still lacks a fresh canonical retained validation dataset.

Lesson `16` is a boundary note for authorized Wi-Fi decoding with a known password. It explains the
current stack limits honestly and does not add any password-recovery or cracking workflow.

Lesson `17` is now a current-hardware `raw-ish packet` boundary note. It explains what the current
`Packet Sniffer` and `FGPKT_SUM` path really captures, while still separating that from true raw
`802.11 monitor-mode` capture.

Lesson `18` is a concept/boundary note on why Wi-Fi passwords are not directly visible in packet
capture and why the course does not become a password-testing workflow. Lessons `16-18` now also
include copied support bundles from the accepted `2026-06-17` current-hardware evidence refresh.

Lesson `21` narrows that boundary rather than removing it. It adds the course's first offline
passphrase-strength audit, but **only for your own access point**: a capture is audited against a
small bounded dictionary, and `analysis/audit_handshake.py` refuses to run unless the target
BSSID is on your owned-network allowlist and you pass `--i-own-this-network`. Arbitrary-target
password work remains out of scope, and the tool is offline-only (it never captures or transmits).

Lesson `19` is an accepted retained experiment lesson on repeated `Packet Sniffer` runs and
manually triggered own-device client behavior.

Lesson `20` now has accepted retained current-hardware datasets for both:

- `20A` no-PC router/gateway measurement
- `20B` receiver-assisted UDP throughput

The main remaining tail-lesson gap is now `Lesson 15`, which still needs an accepted retained run
with real `FGSCAN RESULT`.

Accepted or rejected post-validation refresh runs, when relevant to a lesson, are kept under:

- `experiments/flipper_sd/supplemental/`

For lessons that already have a curated data bundle, prefer the `data/` subfolder inside that
numbered lesson folder.

## Data Manifest

Every lesson note is backed by retained real-hardware evidence.
[DATA_MANIFEST.md](DATA_MANIFEST.md) is the generated index of all 22 lesson bundles
(253 files): which bundle belongs to which lesson, how many files each holds, and which
experiment-store run it was curated from. It is built by counting the files on disk, so it
cannot drift from the data.

Each `lesson_XX_*/data/` directory holds:

- `README.md` — provenance and what the data proves
- one or more curated bundles copied from the experiment store (`experiments/flipper_sd/`)

## Lesson Map

| Lesson | Topic | Lesson Note |
| --- | --- | --- |
| 0 | System structure and log flow | `learning/lesson_notes/lesson_00_system_structure_and_logs/lesson_0_system_structure_and_logs.md` |
| 1 | AP / SSID / BSSID / Channel / RSSI | `learning/lesson_notes/lesson_01_ap_inventory/lesson_1_ap_inventory.md` |
| 2 | Beacon and AP presence | `learning/lesson_notes/lesson_02_beacon_and_ap_presence/lesson_2_beacon_and_ap_presence.md` |
| 3 | AP Scan vs Beacon Sniffer | `learning/lesson_notes/lesson_03_ap_scan_vs_beacon/lesson_3_ap_scan_vs_beacon.md` |
| 4 | Management / Control / Data frame basics | `learning/lesson_notes/lesson_04_frame_basics/lesson_4_frame_basics.md` |
| 5 | Passive station/client observation | `learning/lesson_notes/lesson_05_station_passive_observation/lesson_5_station_passive_observation.md` |
| 6 | RSSI, channel quality, and observability | `learning/lesson_notes/lesson_06_rssi_observability/lesson_6_rssi_observability.md` |
| 7 | CSI | `learning/lesson_notes/lesson_07_csi/lesson_7_csi.md` |
| 8 | Scheduler / Auto Agent | `learning/lesson_notes/lesson_08_scheduler_policy/lesson_8_scheduler_policy.md` |
| 9 | Router Link Check | `learning/lesson_notes/lesson_09_router_link_check/lesson_9_router_link_check.md` |
| 10 | Router CSI | `learning/lesson_notes/lesson_10_router_csi/lesson_10_router_csi.md` |
| 11 | Active Validation | `learning/lesson_notes/lesson_11_active_validation/lesson_11_active_validation.md` |
| 12 | Controlled Deauth Lab | `learning/lesson_notes/lesson_12_controlled_deauth_lab/lesson_12_controlled_deauth_lab.md` |
| 13 | EAPOL / WPA reconnect observation | `learning/lesson_notes/lesson_13_eapol_reconnect_observation/lesson_13_eapol_reconnect_observation.md` |
| 14 | Wireshark pseudo-PCAP vs real raw PCAP | `learning/lesson_notes/lesson_14_wireshark_pseudopcap/lesson_14_wireshark_pseudopcap.md` |
| 15 | Active AP Scan supplement | `learning/lesson_notes/lesson_15_active_ap_scan_supplement/lesson_15_active_ap_scan_supplement.md` |
| 16 | Authorized Wi-Fi decoding boundary | `learning/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/lesson_16_authorized_wifi_decoding_boundary.md` |
| 17 | What raw 802.11 monitor-mode capture is | `learning/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/lesson_17_raw_80211_monitor_mode_capture.md` |
| 18 | Why passwords are not directly in packets | `learning/lesson_notes/lesson_18_password_inference_boundary/lesson_18_password_inference.md` |
| 19 | Client evidence repeatability and manual triggering | `learning/lesson_notes/lesson_19_client_evidence_repeatability/lesson_19_client_evidence_repeatability.md` |
| 20 | Router link performance | `learning/lesson_notes/lesson_20_router_link_performance/lesson_20_router_link_performance.md` |
| 21 | Authorized own-network handshake audit | `learning/lesson_notes/lesson_21_authorized_handshake_audit/lesson_21_authorized_handshake_audit.md` |

## Working Rule

For each lesson:

1. Open the lesson note first.
2. Read the listed files in the suggested order.
3. Fill one copy of `learning/study_guides/flippergotchi_wifi_study_template.md`.
4. Write your own conclusion before reading the wider repo docs again.
