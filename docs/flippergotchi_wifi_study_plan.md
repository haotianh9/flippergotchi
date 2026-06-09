# FlipperGotchi Wi-Fi Study Plan

这套学习路径只基于当前已经验证过的硬件/软件栈：

- `Flipper Zero`
- `当前 ESP32 Wi-Fi board`
- `当前 v0.7 FlipperGotchi app`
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

Important boundary:

- `Active Validation` is a bounded passive validation dwell in the current stack.
- Default v0.7 behavior:
  - validation does not require allowlist
  - deauth still requires allowlist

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

## 第 15 课：Active AP Scan 补充

Goal: understand how a future additive active AP discovery path should differ from the current
passive `AP Scan` baseline.

Separate lesson note:

- `docs/lesson_notes/lesson_15_active_ap_scan_supplement/lesson_15_active_ap_scan_supplement.md`

Current status:

- implemented in the `v0.7` code surface
- not yet recaptured as a canonical retained lesson dataset
- not part of the current default auto loop

Minimal implementation direction:

- ESP32 command:
  - `fgscan -type active -ssid <own_ssid> -channel <n> -duration <ms>`
- ESP32 structured lines:
  - `FGSCAN RESULT TYPE:ACTIVE SSID:<...> BSSID:<...> CH:<n> RSSI:<dbm>`
  - `FGSCAN DONE COUNT:<n>`
- Flipper-side metadata:
  - `Active Scan`
  - `Directed Active Scan`
  - `active_rf=true`
  - `requires_allowlist=true`
- analysis boundary:
  - separate passive AP inventory from active AP discovery

## 第 16 课：已知密码条件下的 Wi-Fi 解读边界

Goal: understand what can and cannot be decoded when you already legitimately know the password of
your own Wi-Fi network.

Separate lesson note:

- `docs/lesson_notes/lesson_16_authorized_wifi_decoding_boundary/lesson_16_authorized_wifi_decoding_boundary.md`

Current status:

- current-stack boundary lesson
- safe, authorized interpretation only
- not a password-recovery lesson
- not a cracking workflow

Core lesson idea:

- knowing the password is not enough by itself
- the current FlipperGotchi retained dataset is still not a raw monitor-mode 802.11 capture
- the current pseudo-PCAP path is for structured telemetry inspection, not Wi-Fi payload decryption
- this lesson exists to explain the boundary honestly

Course exclusion:

- no lesson in the current course teaches recovering, guessing, or deriving Wi-Fi passwords from
  captured packets
- if you own the network but do not know the password, safe recovery belongs in router/admin/reset
  workflows, not packet-cracking workflows in this project

## 第 17 课：什么是 raw 802.11 monitor-mode 抓包

Goal: understand what raw monitor-mode Wi-Fi capture actually is, and why it is different from the
current FlipperGotchi telemetry and pseudo-PCAP exports.

Separate lesson note:

- `docs/lesson_notes/lesson_17_raw_80211_monitor_mode_capture/lesson_17_raw_80211_monitor_mode_capture.md`

Current status:

- current-hardware packet-boundary lesson
- backed by the `Packet Sniffer` / `FGPKT_SUM` implementation path in `v0.7`
- still not a true raw monitor-mode retained capture lesson

Core lesson idea:

- monitor mode listens to raw wireless frames in the air
- raw 802.11 capture preserves frame-level evidence that current JSONL and pseudo-PCAP do not
- the current project retains structured results after parsing, not full raw frame bytes
- this lesson exists to make the architectural boundary explicit
- within the current hardware boundary, the ESP32 sniffer path may still support partial `raw-ish`
  packet capture, but not a full monitor-mode capture stack
- this `ESP32 raw-ish` direction belongs to the current hardware roadmap; only the later
  `Linux + monitor-mode USB adapter + Wireshark` comparison branch is outside the current hardware
  course

## 第 18 课：为什么密码不会直接在抓包里，以及“密码推测”问题的边界

Goal: understand, at a high level, why Wi-Fi passwords are not directly visible in packet capture
and why any later password-related question becomes a candidate-verification problem rather than a
packet-reading problem.

Separate lesson note:

- `docs/lesson_notes/lesson_18_password_inference_boundary/lesson_18_password_inference.md`

Current status:

- concept/boundary lesson only
- no operational cracking workflow
- no packet-selection or credential-testing procedure
- included only to explain protocol intuition and study boundaries

Core lesson idea:

- the password is not transmitted in clear form in normal Wi-Fi traffic
- observed security exchanges prove or negotiate key material rather than revealing the password
- this is why “finding the password in packets” is the wrong mental model
- the safe course boundary is to learn the protocol intuition without turning it into a trial
  workflow

## 第 19 课：Client 证据的重复性与手动触发实验

Goal: validate how sparse and intermittent passive client evidence really is by repeating
`Packet Sniffer` runs and manually triggering your own client behavior.

Separate lesson note:

- `docs/lesson_notes/lesson_19_client_evidence_repeatability/lesson_19_client_evidence_repeatability.md`

Current status:

- experiment-oriented supplement
- safe own-device workflow
- no deauth or active attack required

Core lesson idea:

- passive client evidence is real but sparse
- repeated short packet dwells can vary a lot at the same physical location
- manual client actions such as Wi-Fi off/on, disconnect, and reconnect can help reveal when
  `probe`, `EAPOL`, and `data frame` evidence appears
- `TrackAP` and `Packet Sniffer` show different client-side hints and should be compared together

## 第 20 课：Router Link 性能测量

Goal: extend router-session learning from `can connect` to `how well the local Wi-Fi link actually
performs`.

Separate lesson note:

- `docs/lesson_notes/lesson_20_router_link_performance/lesson_20_router_link_performance.md`

Current status:

- implemented in the `v0.7` code surface
- intended for after the first 14 lessons are completed
- not yet recaptured as a canonical retained lesson dataset

Core lesson idea:

- `Passive RSSI`: how strong nearby APs look while observing
- `RSSI_LINK`: how strong the connected link itself is
- `ping RTT`: how stable and low-latency the link is
- `UDP/TCP throughput`: how fast the local link really carries traffic
- `CSI`: whether channel structure stability explains throughput changes

Important split:

- `no-PC core`: `GOT_IP`, `RSSI_LINK`, gateway `ping RTT/loss`, and optional router-session CSI
- `receiver-assisted extension`: UDP/TCP throughput using a real LAN receiver endpoint

These are not competing alternatives. The intended completion order is:

1. finish the `no-PC core`
2. then finish the `receiver-assisted throughput extension`

Planned implementation order:

1. `GOT_IP` success
2. gateway ping RTT/loss
3. local UDP throughput when a receiver exists
4. local TCP throughput when a receiver exists
5. `RSSI_LINK / CSI / throughput` joint analysis

Planned action-catalog addition:

- `Router Speed Test`

Planned action properties:

- `requires_profile = true`
- `active_rf = true`
- `requires_router_session = true`
- `risk_level = low`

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
- `P0.5`: unify `RSSI`, `beacon yield`, `packet counters`, and `CSI summary` inside one clear
  `action / window / module` logging system before optimization work
- `P1`: let `Packet Sniffer` counters such as `probes / data_frames / eapol` really influence reward
- `P1.2`: extend `Packet Sniffer` windows and evaluate richer ESP32-side packet-level sniffer summaries
- `P1.5`: plan additive `Active Scan / Directed Active Scan` on the current hardware stack
- `P2`: run dedicated `Passive CSI / Router CSI` stability experiments
- `P3`: compare scheduler strategies through `Scheduler Benchmark`
- `P4`: use `Active Validation` as passive-map ground truth
- `P5`: keep `Controlled Deauth Lab` manual, bounded, owned-network only, and separately logged

## Separate Future Study Branch

Outside the current hardware course, one useful later branch would be:

- `Linux + monitor-mode USB adapter + Wireshark`

That branch would let you compare:

- FlipperGotchi packet summaries such as `data_frames = 10`
- against a true raw monitor capture on the same channel and in the same environment

Typical future question:

- if FlipperGotchi says `channel 1` had `data_frames = 10`, does the raw PCAP also show clear
  data-frame activity on `channel 1`?

This is intentionally **not** part of the current lesson sequence because it requires different
hardware and tooling than the present:

- `Flipper Zero`
- `current ESP32 Wi-Fi board`
- `Flipper SD`
- `Windows Python / Wireshark analysis tools`

Important distinction:

- `ESP32/Marauder raw-ish sniffer enhancement` = current hardware roadmap
- `Linux monitor-mode cross-check branch` = separate external comparison branch
