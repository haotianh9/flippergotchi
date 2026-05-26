# FlipperGotchi Lesson Notes

This folder organizes the current retained May 23 validation evidence into one separate study note
per lesson.

Folder naming rule:

- each lesson now lives in its own folder named `lesson_XX_topic`
- the zero-padded lesson number is part of the folder name on purpose, so lesson order is obvious
- the main note, worked sheet, and any curated teaching data live inside the same numbered folder

Course boundary:

- current hardware only: `Flipper Zero + current ESP32 Wi-Fi board + current v0.6 app + current owned Marauder-compatible firmware + Flipper SD + Windows analysis tools`
- no new hardware is required for the current lessons
- `GPS`, `ESP32-C5`, `LoRa`, `HaLow`, `openwifi`, multi-node sync, and similar topics are future extensions only

Use these notes together with:

- `docs/flippergotchi_wifi_study_plan.md`
- `docs/flippergotchi_wifi_study_template.md`
- `docs/current_hardware_project_priorities.md`
- `docs/future_extensions.md`
- `experiments/flipper_sd/README.md`
- `experiments/flipper_sd/validation_snapshot_2026-05-23.md`

Worked examples currently exist for Lessons `0-14`.

Accepted or rejected post-validation refresh runs, when relevant to a lesson, are kept under:

- `experiments/flipper_sd/supplemental/`

For lessons that already have a curated data bundle, prefer the `data/` subfolder inside that
numbered lesson folder.

## Lesson Map

| Lesson | Topic | Lesson Note |
| --- | --- | --- |
| 0 | System structure and log flow | `docs/lesson_notes/lesson_00_system_structure_and_logs/lesson_0_system_structure_and_logs.md` |
| 1 | AP / SSID / BSSID / Channel / RSSI | `docs/lesson_notes/lesson_01_ap_inventory/lesson_1_ap_inventory.md` |
| 2 | Beacon and AP presence | `docs/lesson_notes/lesson_02_beacon_and_ap_presence/lesson_2_beacon_and_ap_presence.md` |
| 3 | AP Scan vs Beacon Sniffer | `docs/lesson_notes/lesson_03_ap_scan_vs_beacon/lesson_3_ap_scan_vs_beacon.md` |
| 4 | Management / Control / Data frame basics | `docs/lesson_notes/lesson_04_frame_basics/lesson_4_frame_basics.md` |
| 5 | Passive station/client observation | `docs/lesson_notes/lesson_05_station_passive_observation/lesson_5_station_passive_observation.md` |
| 6 | RSSI, channel quality, and observability | `docs/lesson_notes/lesson_06_rssi_observability/lesson_6_rssi_observability.md` |
| 7 | CSI | `docs/lesson_notes/lesson_07_csi/lesson_7_csi.md` |
| 8 | Scheduler / Auto Agent | `docs/lesson_notes/lesson_08_scheduler_policy/lesson_8_scheduler_policy.md` |
| 9 | Router Link Check | `docs/lesson_notes/lesson_09_router_link_check/lesson_9_router_link_check.md` |
| 10 | Router CSI | `docs/lesson_notes/lesson_10_router_csi/lesson_10_router_csi.md` |
| 11 | Active Validation | `docs/lesson_notes/lesson_11_active_validation/lesson_11_active_validation.md` |
| 12 | Controlled Deauth Lab | `docs/lesson_notes/lesson_12_controlled_deauth_lab/lesson_12_controlled_deauth_lab.md` |
| 13 | EAPOL / WPA reconnect observation | `docs/lesson_notes/lesson_13_eapol_reconnect_observation/lesson_13_eapol_reconnect_observation.md` |
| 14 | Wireshark pseudo-PCAP vs real raw PCAP | `docs/lesson_notes/lesson_14_wireshark_pseudopcap/lesson_14_wireshark_pseudopcap.md` |

## Working Rule

For each lesson:

1. Open the lesson note first.
2. Read the listed files in the suggested order.
3. Fill one copy of `docs/flippergotchi_wifi_study_template.md`.
4. Write your own conclusion before reading the wider repo docs again.
