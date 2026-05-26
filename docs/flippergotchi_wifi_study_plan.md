# FlipperGotchi Wi-Fi Study Plan

这套学习路径只基于当前已经验证过的硬件/软件栈：

- `Flipper Zero`
- `当前 ESP32 Wi-Fi board`
- `当前 v0.6 FlipperGotchi app`
- `当前 owned Marauder-compatible firmware`
- `Flipper SD`
- `Windows PC 上的 Python / Wireshark 工具`

它不是“无线技术大全”，而是：

`用你现有的 FlipperGotchi 硬件，一步一步理解和验证 Wi-Fi：AP scan -> beacon -> packet sniff -> RSSI/CSI -> scheduler -> router link -> active validation -> controlled deauth lab`

Use this guide together with:

- `experiments/flipper_sd/validation_snapshot_2026-05-23.md`
- `docs/lesson_notes/README.md`
- `docs/flippergotchi_v0_6_architecture.md`
- `docs/flippergotchi_v0_6_experiments.md`
- `docs/flippergotchi_wifi_study_template.md`
- `docs/current_hardware_project_priorities.md`
- `docs/future_extensions.md`

## Current Course Boundary

当前课程只覆盖现有 action catalog 和现有 retained validation data。

当前课程中会使用的现有 action：

- `AP Scan`
- `Beacon Sniffer`
- `Packet Sniffer`
- `Tracked AP`
- `Passive CSI Summary`
- `Passive CSI Raw`
- `Router Link Check`
- `Router CSI Summary`
- `Router CSI Raw`
- `Active Validation`
- `Active Deauth Trial`
- `Scheduler Benchmark`
- `Auto Agent`

当前课程中不纳入主线的内容：

- `GPS`
- `ESP32-C5`
- `LoRa`
- `HaLow`
- `openwifi`
- `多节点同步`
- `外接 GPS/SD 板`
- `dual-C5`

这些内容只作为未来扩展方向，不作为当前课程。

## How To Use The Retained Data

Your main data interfaces are:

- `telemetry/session_N.jsonl`
  Focus on `record_type`, `kind`, `channel`, `rssi`, `bssid`, `ssid`, `csi_*`, `status`, `detail`
- `windows/windows_N.jsonl`
  Focus on `beacons`, `aps_seen`, `new_in_window`, `new_in_session`, `known_repeat`, `score_*`
- `modules/module_N.jsonl`
  Focus on `action`, `strategy`, `policy_reason`, `phase`, and active-trial metadata
- `logs/session_N.log`
  Use to compare against raw UART lines such as `scanall`, `sniffbeacon`, `sniffraw`,
  `RSSI_LINK`, `WIFI_STATUS`, `CSI_SUM`, and `CSI_DATA`

Recommended study workflow for every lesson:

1. Write 5-10 theory keywords in your own words.
2. Open the lesson note first.
3. Read `telemetry`, `windows`, `modules`, and `logs` in the order suggested by that note.
4. Write one page of observations without copying the repo docs verbatim.
5. Answer two questions:
   - What did this action actually observe?
   - What could this action still not observe?
6. End with one bridge sentence explaining why the next lesson is needed.

## 第 0 课：现有系统结构和日志流

Goal: understand what the current system writes and why, before studying Wi-Fi concepts.

Separate lesson note:

- `docs/lesson_notes/lesson_00_system_structure_and_logs/lesson_0_system_structure_and_logs.md`

Core tools:

- `raw log`
- `telemetry JSONL`
- `window JSONL`
- `module JSONL`
- `offline analyzer`
- `Wireshark pseudo-PCAP`

Expected output:

- one short pipeline diagram:
  `Flipper app -> UART -> raw log / telemetry / windows / modules -> analyzer -> pseudo-PCAP`
- one note explaining what each file family is for

## 第 1 课：AP / SSID / BSSID / Channel / RSSI

Goal: build the basic Wi-Fi observation model.

Separate lesson note:

- `docs/lesson_notes/lesson_01_ap_inventory/lesson_1_ap_inventory.md`

Core action:

- `AP Scan`

Expected output:

- one AP inventory table:
  `SSID / BSSID / channel / RSSI / first seen / repeated?`
- one short comparison:
  `AP Scan` vs `Tracked AP`

## 第 2 课：Beacon 和 AP presence

Goal: understand why APs can be seen passively.

Separate lesson note:

- `docs/lesson_notes/lesson_02_beacon_and_ap_presence/lesson_2_beacon_and_ap_presence.md`

Core action:

- `Beacon Sniffer`

Expected output:

- one table comparing channel `1 / 6 / 11`
- one short conclusion about beacon presence and channel dominance

## 第 3 课：AP Scan vs Beacon Sniffer

Goal: understand `coarse map` versus `window yield`.

Separate lesson note:

- `docs/lesson_notes/lesson_03_ap_scan_vs_beacon/lesson_3_ap_scan_vs_beacon.md`

Core actions:

- `AP Scan`
- `Beacon Sniffer`

Expected output:

- one comparison note:
  `scanall gives the map; sniff window gives dynamic yield`

## 第 4 课：Management / Control / Data frame 基础

Goal: understand what packet activity means at a high level.

Separate lesson note:

- `docs/lesson_notes/lesson_04_frame_basics/lesson_4_frame_basics.md`

Core action:

- `Packet Sniffer`

Expected output:

- one packet activity table:
  `channel / probes / data_frames / eapol / dwell`

## 第 5 课：Station / Client 的 passive 观察

Goal: understand when clients become visible without joining the network.

Separate lesson note:

- `docs/lesson_notes/lesson_05_station_passive_observation/lesson_5_station_passive_observation.md`

Core action:

- `Packet Sniffer`

Expected output:

- one note describing when `probe / data / eapol` may appear or disappear

## 第 6 课：RSSI、信道质量和可观测性

Goal: understand why RSSI is useful but not sufficient on its own.

Separate lesson note:

- `docs/lesson_notes/lesson_06_rssi_observability/lesson_6_rssi_observability.md`

Core actions:

- `AP Scan`
- `Beacon Sniffer`
- `Packet Sniffer`

Expected output:

- one comparison table:
  `rssi_mean / beacons / data_frames / score`

## 第 7 课：CSI

Goal: understand channel-state information beyond scalar RSSI.

Separate lesson note:

- `docs/lesson_notes/lesson_07_csi/lesson_7_csi.md`

Core actions:

- `Passive CSI Summary`
- `Passive CSI Raw`
- `Router CSI Summary`
- `Router CSI Raw`

Expected output:

- one comparison table:
  `RSSI vs CSI`, `passive vs router`, `summary vs raw`

## 第 8 课：Scheduler / Auto Agent

Goal: understand how the system chooses where to listen and what to do next.

Separate lesson note:

- `docs/lesson_notes/lesson_08_scheduler_policy/lesson_8_scheduler_policy.md`

Core actions:

- `Scheduler Benchmark`
- `Auto Agent`

Expected output:

- one policy trace
- one improvement note on the current beacon-heavy reward

## 第 9 课：Router Link Check

Goal: move from passive observation to a controlled station session.

Separate lesson note:

- `docs/lesson_notes/lesson_09_router_link_check/lesson_9_router_link_check.md`

Core action:

- `Router Link Check`

Expected output:

- one connection-state diagram
- one `RSSI_LINK` timeline or short table

## 第 10 课：Router CSI

Goal: compare passive CSI with CSI captured during a controlled router session.

Separate lesson note:

- `docs/lesson_notes/lesson_10_router_csi/lesson_10_router_csi.md`

Core actions:

- `Router CSI Summary`
- `Router CSI Raw`

Expected output:

- one short conclusion on whether router CSI is a more controlled sensing signal

## 第 11 课：Active Validation

Goal: understand active validation as passive-map ground truth.

Separate lesson note:

- `docs/lesson_notes/lesson_11_active_validation/lesson_11_active_validation.md`

Core action:

- `Active Validation`

Expected output:

- one passive-vs-active calibration table

## 第 12 课：Controlled Deauth Lab

Goal: understand deauth only as a bounded owned-network lab action.

Separate lesson note:

- `docs/lesson_notes/lesson_12_controlled_deauth_lab/lesson_12_controlled_deauth_lab.md`

Core action:

- `Active Deauth Trial`

Expected output:

- one note explaining deauth as a manual controlled management action

## 第 13 课：EAPOL / WPA/WPA2 重连观察

Goal: observe reconnect-related Wi-Fi events without turning the course into a cracking workflow.

Separate lesson note:

- `docs/lesson_notes/lesson_13_eapol_reconnect_observation/lesson_13_eapol_reconnect_observation.md`

Core actions:

- `Packet Sniffer`
- `Router Link Check`
- optional `Controlled Deauth Lab`

Expected output:

- one note on `EAPOL` visibility during reconnect

## 第 14 课：Wireshark pseudo-PCAP 与真实 raw PCAP 的区别

Goal: understand the current export boundary honestly.

Separate lesson note:

- `docs/lesson_notes/lesson_14_wireshark_pseudopcap/lesson_14_wireshark_pseudopcap.md`

Core tools:

- `export_wireshark.py`
- `inspect_wireshark.py`

Expected output:

- one short note explaining why the current `.pcap` is good for telemetry inspection but not a raw monitor-mode 802.11 capture

## Controlled Active Boundary

`Active Validation` and `Active Deauth Trial` can appear in the course, but not as default passive behavior.

`Controlled Deauth Lab` must always remain:

- manual only
- own AP only
- own client only
- allowlist required
- bounded duration
- separate logs
- not part of the default auto loop

## What You Should Be Able To Explain At The End

You should be able to explain, without looking at code:

- what each current action observes
- which output files each action writes
- what each action is useful for in Wi-Fi study or system validation

You should also be able to clearly distinguish:

- `scan_ap` vs `beacon`
- `observed RSSI` vs `link RSSI`
- `passive CSI` vs `router CSI`
- `summary CSI` vs `raw CSI`
- `passive sensing` vs `active validation`
- `pseudo-PCAP telemetry` vs `raw 802.11 capture`

## Current Hardware Project Priorities

The current project roadmap should stay inside the same hardware boundary:

- `P0`: stabilize session / log alignment
- `P1`: let `Packet Sniffer` counters such as `probes / data_frames / eapol` really influence reward
- `P2`: run dedicated `Passive CSI / Router CSI` stability experiments
- `P3`: compare scheduler strategies through `Scheduler Benchmark`
- `P4`: use `Active Validation` as passive-map ground truth
- `P5`: keep `Controlled Deauth Lab` manual, bounded, owned-network only, and separately logged
