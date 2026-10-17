# FlipperGotchi Wi-Fi Study Plan

This study path uses only the current validated stack:

- `Flipper Zero`
- `current ESP32 Wi-Fi board`
- `current v0.8 FlipperGotchi app`
- `current owned Marauder-compatible firmware`
- `Flipper SD`
- `Windows Python / Wireshark tools`

It is not a general wireless survey. It is a current-hardware learning path:

`AP scan -> beacon -> packet sniff -> RSSI/CSI -> scheduler -> router link -> targeted beacon sniffer -> controlled deauth lab -> EAPOL -> raw-ish boundary -> repeatability -> router link performance`

Use it together with:

- `README.md`
- `docs/flippergotchi_architecture.md`
- `docs/flippergotchi_validation_matrix.md`
- `docs/current_hardware_development_guide.md`
- `docs/current_hardware_bandwidth_constraints.md`
- `learning/study_guides/flippergotchi_wifi_study_template.md`
- `learning/lesson_notes/README.md`
- `experiments/flipper_sd/validation_snapshot_2026-05-23.md`

## Current Course Boundary

In-boundary actions:

- `AP Scan`
- `Active Scan`
- `Directed Active Scan`
- `Beacon Sniffer`
- `Packet Sniffer`
- `Tracked AP`
- `Passive CSI Summary`
- `Passive CSI Raw`
- `Router Link Check`
- `Router Speed Test`
- `Router CSI Summary`
- `Router CSI Raw`
- `Targeted Beacon Sniffer`
- `Active Deauth`
- `Scheduler Benchmark`
- `Auto Agent`

Out-of-boundary future directions:

- `GPS`
- `ESP32-C5`
- `LoRa`
- `HaLow`
- `openwifi`
- multi-node synchronization
- Linux monitor-mode adapter comparisons as required hardware

## How To Read The Retained Data

Primary retained evidence families:

- `logs/session_N.log`
  - raw UART text and command/response context
- `telemetry/session_N.jsonl`
  - structured events such as AP observations, CSI, Wi-Fi status, ping, and throughput
- `windows/windows_N.jsonl`
  - dwell-window summaries and scheduler-facing packet/beacon yields
- `modules/module_N.jsonl`
  - per-run metadata, action phases, prerequisites, and lab/allowlist context
- `data/raw_frames/*.pcap`
  - bounded raw-ish packet samples when the path retained them

Recommended workflow for every lesson:

1. open the numbered lesson folder
2. read the main lesson note first
3. use the worked sheet while reading the listed logs and data files
4. write what the action can answer
5. write what the action still cannot answer

## Lesson Map

Lesson notes now live inside the three cluster documents under `learning/lesson_notes/`. The `Lesson`
column below keeps the historical numbering so older references still resolve to a known topic; the
lesson-to-cluster mapping is in [`../lesson_notes/README.md`](../lesson_notes/README.md). Lessons
`16` and `18` no longer exist as separate notes — they were boundary-only material and are now the
Scope sections of Clusters 1 and 2.

| Lesson | Focus | Core actions/tools | Current data state |
| --- | --- | --- | --- |
| `00` | system structure and logs | raw log, telemetry, windows, modules, analyzer, pseudo-PCAP | accepted |
| `01` | AP / SSID / BSSID / channel / RSSI | `AP Scan` | accepted |
| `02` | beacon and AP presence | `Beacon Sniffer` | accepted |
| `03` | `AP Scan` vs `Beacon Sniffer` | `AP Scan`, `Beacon Sniffer` | accepted |
| `04` | management / control / data frame basics | `Packet Sniffer` | accepted |
| `05` | passive station/client observation | `Packet Sniffer` | accepted |
| `06` | RSSI and observability | `AP Scan`, `Beacon Sniffer`, `Packet Sniffer` | accepted |
| `07` | CSI | passive/router CSI summary and raw | accepted |
| `08` | scheduler and auto agent | `Scheduler Benchmark`, `Auto Agent` | accepted baseline |
| `09` | router link check | `Router Link Check` | accepted |
| `10` | router CSI | `Router CSI Summary`, `Router CSI Raw` | accepted summary, raw smoke |
| `11` | targeted beacon sniffer | `Targeted Beacon Sniffer` | accepted |
| `12` | controlled deauth lab | `Active Deauth` | accepted controlled-lab baseline |
| `13` | EAPOL / reconnect observation | `Packet Sniffer`, `Router Link Check`, optional deauth support | accepted manual reconnect bundle |
| `14` | pseudo-PCAP vs raw capture | `export_wireshark.py`, `inspect_wireshark.py` | accepted boundary lesson |
| `15` | active AP scan supplement | `Active Scan`, `Directed Active Scan` | implementation present, accepted dataset still missing |
| `16` | authorized Wi-Fi decoding boundary | known-profile join evidence, router-session evidence | evidence-backed boundary lesson |
| `17` | raw-ish packet observation boundary | `Packet Sniffer`, `FGPKT_SUM`, bounded `.pcap` | evidence-backed boundary lesson |
| `18` | password-inference boundary | EAPOL, reconnect, join evidence | evidence-backed boundary lesson |
| `19` | client evidence repeatability | repeated `Packet Sniffer`, manual reconnect, `TrackAP` | accepted |
| `20` | router link performance | `Router Speed Test`, `Router Link Check`, optional receiver | accepted `20A` and `20B` |

## Important Tail-Lesson Interpretation

### Lesson 15

The code surface is implemented, but the lesson is not fully closed until the repo has one accepted
retained run with real `FGSCAN RESULT`.

### Lessons 16-18

These are evidence-first boundary lessons built from current hardware. They should be read as:

- what current hardware can really retain
- what known-profile join state adds
- where packet summaries stop
- where bounded raw-ish retention stops

### Lesson 19

This lesson exists to show that passive client evidence is sparse and intermittent. Repetition is
the point, not a bug in the lesson.

### Lesson 20

This lesson is intentionally split into two required versions:

- `20A`
  - no-PC core
  - `GOT_IP`, gateway ping, `RSSI_LINK`, optional router CSI
- `20B`
  - receiver-assisted LAN throughput
  - UDP first, optional TCP later

## Controlled Active Boundary

Keep these separate:

- `Targeted Beacon Sniffer`
  - passive on the air
  - no deauth
  - no packet injection
- `Active Deauth`
  - manual owned-lab action
  - allowlist required
  - bounded duration
  - separate logs

## What You Should Be Able To Explain At The End

You should be able to explain:

- what each current action observes
- what files each action writes
- what changes when you move from passive observation to known-profile link validation
- the difference between:
  - observed RSSI vs `RSSI_LINK`
  - passive CSI vs router CSI
  - packet summaries vs bounded raw-ish packet samples
  - passive validation vs deauth-assisted lab work

## Primary Engineering Follow-Through

If you finish the lesson sequence and want to keep building the product, continue in this order:

1. `docs/current_hardware_development_guide.md`
2. `docs/current_hardware_bandwidth_constraints.md`
3. `docs/flippergotchi_validation_matrix.md`
4. the lesson folder you are actively strengthening
