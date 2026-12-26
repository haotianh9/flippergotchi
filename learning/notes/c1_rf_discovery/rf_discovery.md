# RF & Packet Discovery — Learning Cluster

Privacy note: measured network and device identifiers have been replaced with local labels. Numerical observations are retained; labels are not identities or join keys across reports.

This document merges the former RF-side, passive-discovery lessons of FlipperGotchi into one
logical reference:

- **System Structure & Log Flow** (0) — how evidence is produced: logs, telemetry, windows, modules
- **AP Discovery** (1, 2, 3, 11, 15) — inventory, beacon presence, scan vs beacon, active scan, and the
  channel-locked Targeted Beacon Sniffer variant
- **Frame Basics** (4) — management / control / data
- **RSSI & Channel Observability** (6) — the coarse signal layer
- **CSI: Passive vs Router** (7, 10) — the fine signal layer
- **Passive Station / Client Observation** (5) — who is present, without joining
- **Client Evidence Repeatability** (19) — whether that observation is trustworthy
- **Wireshark Pseudo-PCAP** (14) — what the exported artifact actually is
- **Current-Hardware Raw 802.11 / Monitor-Mode Boundary** (17) — what cannot be captured

The order is deliberate: it moves from **how evidence is produced**, to **what is out there**
(inventory), to **what the traffic is** (frames), to **the signal layer** (coarse RSSI, then fine
CSI), to **who is present** and **how far you can trust it**, and finally to **the artifacts and
their hard limits**.

All nine topics share one boundary — they are **passive RF sensing and observation** performed by the
ESP32 sniffer/station over the Flipper UART link. The shared policy is stated **once** in the
*Scope & Authorization Boundary* section and is not repeated in every topic below.

Evidence bundles for this cluster live under `./data/<topic>/<bundle>/`. Bundles several topics reuse
are kept once in `../../evidence/` and linked from there. Canonical experiment-store sources behind
each bundle are under `experiments/flipper_sd/`.

---

## Scope & Authorization Boundary (stated once)

- **Authorized use only.** Every action here applies to Wi-Fi you own or are explicitly authorized to
  test. There is no path in this cluster for arbitrary-target work.
- **Passive by default.** The ESP32 is a sniffer/station on a UART text link, **not** a monitor-mode,
  injection-capable NIC. It can listen; it cannot transmit management frames outside the bounded,
  allowlisted owned-network lab documented in the *Owned Link & Security Audit* cluster.
- **Observation is not decoding.** Seeing a frame (beacon, probe, EAPOL, data) is not the same as
  reading its encrypted payload. Wi-Fi security and HTTPS are different layers; this cluster never
  recovers or reveals a passphrase.
- **Sampled, not full-capture.** The "bounded raw frame-byte `.pcap`" retained on the product path is
  a *sampled subset* of what the sniffer counted, limited by Flipper-side bandwidth and storage (see
  the *Raw 802.11 Boundary* topic and `docs/current_hardware_bandwidth_constraints.md`). It is not a
  full monitor-mode capture.
- **No cracking workflow.** The pseudo-PCAP, the packet-family counters, and the CSI summaries are
  learning/audit views, not password-recovery or traffic-decryption tools.
- **Hardware constraint for WPA3/SAE.** SAE attacks (Dragonblood) are out of scope for this stack and
  are hardware-blocked; the reasons and the hardware that would be required are documented in the
  *Owned Link & Security Audit* cluster's "WPA3 / SAE: Why The Current Hardware Is Constrained"
  section. This cluster's sensing layer is the passive half that feeds those later, owned-network
  topics.

---

## Data Layout (stated once)

Each topic below lists its retained bundles as `./data/<topic>/<bundle>/`. The shared-evidence bundles
below are referenced from `../../evidence/<name>/` rather than copied per topic:

- `structured_teaching_apscan` — fresh structured AP inventory (Lesson 01, 03)
- `validated_apscan_baseline` — validated retained `AP Scan` baseline (Lesson 01, 03, 06)

The host-side analyzers used across topics live in `tools/`:
`analyze_flippergotchi.py`, `export_wireshark.py`, `inspect_wireshark.py`. Pseudo-PCAP files are
rebuilt on demand from retained JSONL; they are never the primary artifact.

---

## 1. System Structure & Log Flow (Lesson 0)

### Theory Focus

- The Flipper app is the orchestration layer; the ESP32 firmware is the command receiver and RF
  sensing side; UART is the live control and raw text transport.
- Four retained artifact families are kept separate on the Flipper SD card:
  - `logs/session_N.log` — raw Marauder UART stream
  - `telemetry/session_N.jsonl` — parsed structured events
  - `windows/windows_N.jsonl` — dwell-window summaries and scheduler scores
  - `modules/module_N.jsonl` — action/session metadata
- The offline analyzers and pseudo-PCAP exporter are host-side views over those retained files.

### Core Tools

- `analysis/analyze_flippergotchi.py`, `analysis/export_wireshark.py`, `analysis/inspect_wireshark.py`

### Retained Data

- `./data/system_logs/apscan_support/` — supporting `AP Scan` run (`session_105`)
- Primary run: `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/` (`session_118` log/telemetry,
  `windows_31`, `module_112`)

### Actual Retained Observations

The retained `Auto Agent` run is the best single example of the full on-device data path because it
writes all four artifact families. `session_118.log` is the raw UART stream; `session_118.jsonl` is
the same run parsed into structured records; `windows_31.jsonl` keeps dwell windows separate from
per-event telemetry; `module_112.jsonl` keeps action boundaries and policy metadata. Pseudo-PCAP files
are rebuilt on demand from these sources rather than stored as primary artifacts.

### Data Figures

**Retained Auto Run Artifact Counts**

```mermaid
xychart-beta
    title "Retained Auto Run Artifact Counts"
    x-axis ["raw log", "telemetry", "windows", "modules"]
    y-axis "line / record count" 0 --> 800
    bar [764, 659, 3, 7]
```

**Pipeline View**

```mermaid
flowchart LR
    A[Flipper app] --> B[UART text stream]
    B --> C[raw log session_118.log]
    B --> D[parsed telemetry session_118.jsonl]
    D --> E[dwell windows windows_31.jsonl]
    D --> F[action metadata module_112.jsonl]
    D --> G[host analyzers]
    G --> H[pseudo-PCAP export]
```

---

## 2. AP Discovery (Lessons 1, 2, 3, 15)

### Theory Focus

- `AP` is the radio endpoint advertising a network; `STA` is the client side; `SSID` is the
  human-facing name; `BSSID` is the radio identity of one AP instance (the better unique identifier
  than `SSID`); `channel` is where the AP was observed; `RSSI` is observed signal strength at capture
  time, not link quality or CSI.
- A **beacon** is the periodic AP advertisement that makes passive discovery possible; passive
  sniffing does not require joining the network.
- **`channel dwell`** is the bounded time spent listening on one channel; `new_in_window`,
  `new_in_session`, and `known_repeat` separate novelty from repetition.
- `AP Scan` is a coarse map of what exists; `Beacon Sniffer` is a bounded time-window view of what is
  active on one channel. A channel important in the scan map can still have lower real-time yield than
  another.
- **Active discovery** sends probe traffic to elicit responses (`transport_kind=active`); it is most
  meaningful when tied to a known or allowlisted target, and its results stay separate from passive
  inventory in logs and analysis.

### Core Actions

- `AP Scan` (coarse inventory), `Tracked AP` (discovery-oriented, may preserve `ap -> sta` /
  `sta -> ap` hints), `Beacon Sniffer` (bounded passive dwell), `Active Scan` / `Directed Active Scan`
  (probe-based, current-hardware validated path)

### Retained Data

- `./data/ap_discovery/tracked_compare/`, `beacon_manual/`, `auto_support/`,
  `bench_compare/`, `rejected_beacon/`, `ascan_2026-06-08/`
- Canonical sources: `experiments/flipper_sd/devrun_2026-05-23_200337_APScan/`,
  `.../supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/`,
  `.../devrun_2026-05-23_171036_TrackAP/`, `.../devrun_2026-05-23_201230_Beacon/`,
  `.../devrun_2026-05-23_171419_Bench/`, `.../devrun_2026-05-23_205433_Auto/`,
  `.../run_2026-06-08_220328/`, `.../run_2026-06-08_220419/`
- Shared evidence: `../../evidence/structured_teaching_apscan/`,
  `../../evidence/validated_apscan_baseline/`

### Actual Retained Observations

- The fresh structured AP-inventory run contains **55** unique AP records; the strongest is
  `Network-01` / `[address-01]` / ch 6 / `-25 dBm`. The environment concentrates on
  channels 1, 6, and 11.
- The retained `Tracked AP` run contains **47** unique AP records and explicit `ap -> sta` /
  `sta -> ap` relationship lines in the raw log.
- The retained manual `Beacon Sniffer` run is a real cold-start 5 s dwell on channel 1:
  `dwell_s = 5`, `beacons = 84`, `aps_seen = 23`, `new_in_window = 23`, `new_in_session = 3`,
  `known_repeat = 81`, `score = 24.99`.
- Benchmark and auto windows show why beacon-rich channels get revisited: channels 1 and 11 are both
  strong, while channel 3 is weaker in the auto run.
- The current v1.0 stack proves the active-scan command path is real: `fgscan -type active ...` is
  emitted, `FGSCAN DONE COUNT:<n>` is returned, and module metadata carries `transport_kind=active`.
  The current retained runs returned `COUNT:0`, so active discovery is not automatically richer than
  passive inventory — channel, target, and firmware behavior matter.

### Data Figures

**Fresh AP Inventory By Channel**

```mermaid
xychart-beta
    title "Fresh AP Inventory By Channel"
    x-axis ["1", "3", "4", "6", "11", "13"]
    y-axis "unique APs" 0 --> 22
    bar [20, 1, 3, 14, 14, 3]
```

**Strongest AP RSSI Examples**

```mermaid
xychart-beta
    title "Strongest AP Examples"
    x-axis ["2745", "81BF", "21EE", "ADA9", "0627"]
    y-axis "RSSI dBm" -60 --> -20
    bar [-25, -35, -44, -47, -56]
```

| Channel | Unique APs |
| --- | ---: |
| 1 | 20 |
| 3 | 1 |
| 4 | 3 |
| 6 | 14 |
| 11 | 14 |
| 13 | 3 |

| SSID | BSSID | Channel | RSSI |
| --- | --- | ---: | ---: |
| `Network-01` | `[address-01]` | 6 | -25 |
| `Network-02` | `[address-02]` | 4 | -35 |
| `Network-03` | `[address-03]` | 11 | -44 |
| `Network-04` | `[address-04]` | 1 | -47 |
| `Network-05` | `[address-05]` | 11 | -56 |

**Beacon Yield Comparison**

```mermaid
xychart-beta
    title "Beacon Yield Across Retained Dwell Windows"
    x-axis ["Manual ch1", "Bench ch11", "Bench ch1", "Auto ch1", "Auto ch11", "Auto ch3"]
    y-axis "beacons" 0 --> 520
    bar [84, 499, 423, 277, 215, 77]
```

| Run | Channel | Dwell s | Beacons | APs Seen | New In Session | Known Repeat | Score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `Bench` | 11 | 5 | 499 | 21 | 1 | 498 | 98.25 |
| `Bench` | 1 | 5 | 423 | 31 | 10 | 413 | 91.27 |
| `Auto` | 1 | 5 | 277 | 30 | 8 | 269 | 63.82 |
| `Auto` | 11 | 5 | 215 | 16 | 0 | 215 | 45.45 |
| `Auto` | 3 | 5 | 77 | 3 | 0 | 77 | 17.50 |
| `Manual` | 1 | 5 | 84 | 23 | 3 | 81 | 24.99 |

**What the numbers mean**

- `beacons` is gross AP advertisement volume in a dwell; `aps_seen` is how many AP identities were
  seen; `new_in_window` can stay high even when `new_in_session` is low; `known_repeat` grows quickly
  on channels that stay informative but repetitive.
- Channel 1 has the largest coarse inventory **and** strong beacon yield. Channel 11 has fewer unique
  APs in the coarse map than channel 1, yet one benchmark dwell on 11 produced more beacons than one
  on 1. So "how many APs exist" and "how much passive yield a short dwell produces" are related but
  not identical. Channel 6 is important in the coarse map, but no matched beacon dwell on 6 is in this
  retained set.

### Targeted Beacon Sniffer (former Lesson 11) — a channel-locked variant of Beacon Sniffer

`Targeted Beacon Sniffer` is **not** a separate family of action from `Beacon Sniffer`. It is the same
passive `sniffbeacon` dwell, parked on the channel of one configured owned/target AP via `channel -s
<n>`, instead of letting the scheduler pick a channel. The only differences from `Beacon Sniffer` are the
**channel lock** and the **auto-mode selection rule** below — there is no extra RF behavior, and it does
**not** inject frames. This is why the old name "Active Validation" was misleading: the action is
passive on the air, exactly like `Beacon Sniffer`.

- **Air behavior:** passive `sniffbeacon` (identical transport to `Beacon Sniffer`).
- **Allowlist:** not required (passive on the air, same as `Beacon Sniffer`).
- **Channel lock:** `channel -s <n>` to the configured target's channel, then `sniffbeacon`. If no
  target is configured, the action degrades to the preview channel — it never fails just because a
  target is missing.
- **Auto-mode coherence:** both actions are discovery-mode, passive `sniffbeacon` actions with the same
  readiness rules. In automatic mode `Beacon Sniffer` is the scheduler-driven baseline dwell (it hops),
  while `Targeted Beacon Sniffer` is due on its own interval and parks on one channel: the configured
  target's channel when one exists, otherwise the preview channel. They are therefore "the same mode
  with different small options," not two different things — and because both are passive, neither is
  gated by the allowlist.

#### Retained Data

- `./data/tgt_beacon/primary/` — session `86` owned-target preflight
  (moved here from the *Owned Link & Security Audit* cluster, where it was previously documented as
  "Active Validation").

#### Actual Retained Observations

- The retained run is a distinct owned-target preflight, passive on the air: it did **not** transmit
  probe, deauth, or other active RF packets.
- `module_80.jsonl` records the phases explicitly: `armed` → `start` → `observed`.
- Target was SSID `Network-04` / BSSID `[address-04]` / channel `1`, observed at
  `observed_rssi = -47`.
- Practical meaning: tune to one channel, run a passive beacon dwell, confirm the expected AP was
  actually present. This is the current-hardware ground-truth check for verifying a passive assumption
  against a chosen AP target without transmitting RF traffic — the same purpose as `Beacon Sniffer`, just
  pointed at one AP.

#### Data Figures

| Phase | Meaning | Retained Value |
| --- | --- | --- |
| `armed` | target staged (channel lock) | owned-target preflight |
| `start` | bounded passive dwell started | `sniffbeacon` on locked channel |
| `observed` | target actually seen | `observed_rssi = -47` |

#### Key Limits

- It does not inject packets; it is auditability and ground truth, exactly like `Beacon Sniffer`.
- The stricter allowlist boundary belongs to `Active Deauth` and the EAPOL/handshake topics in the
  *Owned Link & Security Audit* cluster.

---

## 3. Frame Basics (Lesson 4)

### Theory Focus

- `management frames` coordinate discovery and association; `control frames` coordinate delivery
  mechanics (ACK, RTS/CTS, channel access); `data frames` carry higher-layer traffic, usually
  encrypted; `probe requests` are a client-side discovery signal; `EAPOL` belongs to Wi-Fi security
  setup / reconnect, not normal application content.
- For this course, the most useful packet families by learning value on the current stack are:
  beacon (AP identity/presence) > probe (client discovery) > assoc/auth/deauth/disassoc (lifecycle) >
  EAPOL (security-state hint) > data (activity proof) > control (deeper airtime mechanics).

### Core Action

- `Packet Sniffer` (`sniffraw`)

### Retained Data

- `./data/frame_basics/rejected_packet/` — the May 25 rejected fresh attempt (bootstrap
  `scanall` only; never reached a `sniffraw` dwell; telemetry/windows zero bytes), kept for
  traceability.
- Primary run: `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/` (`session_115` log/telemetry,
  `windows_29`, `module_109`).

### Actual Retained Observations

The retained `Packet Sniffer` run is the validated `sniffraw` action. It has two evidence layers:
`session_115.jsonl` captures the bootstrap AP/beacon context before the dedicated packet dwell;
`windows_29.jsonl` captures the packet-family counters from the actual `sniffraw` dwell. The retained
packet window on channel 1 recorded: `dwell_s = 5`, `probes = 2`, `data_frames = 1`, `eapol = 1`,
`beacons = 0`, `score = 3.40`. The bootstrap scan phase saw a broad AP context: `58` beacon rows,
`58` unique BSSIDs, strongest channels by row count channel 1 (`25`), 11 (`11`), 6 (`10`). The raw log
confirms `scanall` → `channel -s 1` → `sniffraw` → bounded stop. This teaches frame-family intuition
at the counter level; it does **not** claim the pseudo-PCAP path is a full raw 802.11 dissector (see
topics 8 and 9).

### Data Figures

**Packet Activity Counter Window**

```mermaid
xychart-beta
    title "Packet Activity Counter Window"
    x-axis ["probes", "data_frames", "eapol", "beacons"]
    y-axis "count" 0 --> 3
    bar [2, 1, 1, 0]
```

| Channel | Dwell s | Probes | Data Frames | EAPOL | Beacons | Score | Choice Reason |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 5 | 2 | 1 | 1 | 0 | 3.40 | `unvisited-observed` |

**Bootstrap Beacon Rows In The Same Run**

```mermaid
xychart-beta
    title "Bootstrap Beacon Rows In The Same Retained Run"
    x-axis ["1", "3", "4", "6", "7", "9", "10", "11", "13"]
    y-axis "beacon rows" 0 --> 30
    bar [25, 2, 3, 10, 1, 1, 3, 11, 2]
```

- `probes` is the clearest retained sign of client discovery behavior; `data_frames` means traffic
  existed (payload meaning not exposed); `eapol` hints at join/reconnect security activity;
  `beacons = 0` in the packet window is normal because this action is not scored as a beacon harvest.

### Current Packet Window Schema And Next-Step Expansion

The validated packet window is intentionally compact:

```json
{
  "ch": 1, "dwell_s": 5, "beacons": 0, "probes": 2,
  "data_frames": 1, "eapol": 1, "control_frames": 0, "rssi_mean": -65
}
```

Within the current hardware boundary, the useful next expansion adds `mgmt_frames`, `ctrl_frames`,
`fcs_fail_reported`, `unique_transmitter_count`, `unique_receiver_count` — to make the packet window a
better structured summary of what the ESP32 sniffer path observed, **not** a full raw-frame dissector.

### Raw-ish ESP32 Sniffer Boundary

On the current ESP32/Marauder path, treat `Packet Sniffer` as a packet-level sniffer built on ESP32
promiscuous/sniffer capability — **not** a full monitor-mode Linux Wi-Fi card. Some raw-ish packet
metadata is theoretically available at the ESP32 side, but not every frame class, error report, or PHY
detail should be assumed complete, and UART transport plus lack of ESP32-side SD storage make long raw
capture difficult. This is expanded in the *Raw 802.11 Boundary* topic.

---

## 4. RSSI & Channel Observability (Lesson 6)

### Theory Focus

- Observed (passive) `RSSI` is a sensing value tied to what the observer hears; `link RSSI` from an
  active router session is a different signal family (covered in the *Owned Link & Security Audit*
  cluster).
- A channel can look strong in one metric and only moderate in another. Scheduler score is
  multi-factor, not a direct RSSI sort.

### Core Actions

- `AP Scan`, `Beacon Sniffer`, `Packet Sniffer`

### Retained Data

This topic carries no separate local bundle; its evidence is the shared AP-inventory supplement and
the beacon/packet windows already listed under topics 2 and 3:
`experiments/flipper_sd/supplemental/lesson_01_ap_inventory/accepted/devrun_2026-05-24_235827_APScan/`,
`.../devrun_2026-05-23_201230_Beacon/`, `.../devrun_2026-05-23_171419_Bench/`,
`.../devrun_2026-05-23_201302_Packet/`. Cluster-level placeholder: `./data/rssi/`.

### Actual Retained Observations

The fresh AP inventory shows strongest per-channel observed AP RSSI: channel 6 `-25 dBm`
(`Network-01`), channel 11 `-44 dBm` (`Network-03`), channel 1 `-47 dBm`
(`Network-04`). That might tempt a pure-RSSI ranking with channel 6 on top. But the retained
beacon windows show a more complicated picture: manual ch1 dwell `84` beacons / `rssi_mean = -69` /
score `24.99`; bench ch1 `423` beacons / score `91.27`; bench ch11 `499` beacons / score `98.25`. So
channel 11 won one benchmark dwell on beacon yield and score even though its strongest observed AP
RSSI was weaker than channel 6. The retained packet window on channel 1 adds another boundary:
`probes = 2`, `data_frames = 1`, `eapol = 1`, `rssi_mean = 0` — packet-activity windows are not a
substitute for passive RSSI summaries. Conclusion: strong RSSI helps, beacon yield helps, packet
activity helps — none alone is a complete channel-quality metric.

### Data Figures

**Strongest Observed AP RSSI By Channel**

```mermaid
xychart-beta
    title "Strongest Observed AP RSSI By Channel"
    x-axis ["ch1", "ch6", "ch11"]
    y-axis "RSSI dBm" -50 --> -20
    bar [-47, -25, -44]
```

| Channel | Fresh AP Inventory Unique APs | Strongest AP RSSI | Beacon Dwell Evidence | Packet Dwell Evidence |
| --- | ---: | ---: | --- | --- |
| 1 | 20 | -47 | manual `84`, bench `423` | `probes=2`, `data_frames=1`, `eapol=1` |
| 6 | 14 | -25 | no matched retained beacon dwell | no retained packet dwell |
| 11 | 14 | -44 | bench `499` | no retained packet dwell |

**Why RSSI Alone Is Not Enough**

| Signal | Example | Tells You | Does Not Tell You |
| --- | --- | --- | --- |
| strongest observed AP RSSI | ch6 `-25 dBm` | at least one AP is very strong | not whether that channel wins dwell yield |
| beacon `rssi_mean` | ch1 & ch11 ≈ `-69` | average beacon strength in that dwell | not packet activity or connected-link quality |
| packet counters | ch1 `2/1/1` probes/data/EAPOL | active traffic hints existed | not a passive RSSI summary |
| scheduler score | ch11 bench `98.25` > ch1 bench `91.27` | multi-factor usefulness in that dwell | not a pure physical-layer quality value |

---

## 5. CSI: Passive vs Router (Lessons 7, 10)

### Theory Focus

- CSI is richer than scalar RSSI: it captures channel-state structure (subcarrier response, amplitude
  statistics, noise floor, validity flags) rather than one signal-strength value.
- `OFDM`, multipath, `noise_floor`, and `first_word_invalid` matter for interpretation. Passive CSI
  and router CSI are collected in different contexts. `CSI_SUM` is the compact structured form;
  `CSI_DATA` is the raw retained form.

### Core Actions

`Passive CSI Summary`, `Passive CSI Raw`, `Router CSI Summary`, `Router CSI Raw`

### Retained Data

- `./data/csi/summary_retained/`, `raw_retained/`, `router_summary/`,
  `router_raw/`, `live_2026-05-25/`
- Canonical sources: `experiments/flipper_sd/devrun_2026-05-23_200435_CSIPSum/`,
  `.../devrun_2026-05-23_200535_CSIPRaw/`, `.../devrun_2026-05-23_200502_CSIRSum/`,
  `.../devrun_2026-05-23_205324_CSIRRaw/`,
  `.../supplemental/refresh_2026-05-25/accepted/devrun_2026-05-25_174330_CSIPSum/`

### Latest Live Refresh (2026-05-25)

Accepted fresh comparison run produced `14` structured `csi_summary` records, all `SRC: passive`, all
on channel 6, seeing `5` distinct BSSIDs, RSSI `-82` to `-33 dBm`, `13` rows `csi_len = 128` and `1`
row `csi_len = 256`. This more than doubled the retained passive-summary count and confirmed passive
CSI summary still emits structured data on the current path.

### Actual Retained Observations

- `session_107.jsonl` proves passive `CSI_SUM`: `5` structured passive records, `SRC: passive`,
  lengths `128`/`256`, RSSI `-32` to `-79 dBm`.
- `session_108.jsonl` proves router-linked `CSI_SUM`: `4` structured router records, `SRC: router`,
  all from `BSSID [address-01]`, stable `csi_len = 384`, repeated `RSSI = -34 dBm`, plus `27`
  auxiliary router lifecycle records.
- `session_109.log` / `session_117.log` preserve passive / router raw `CSI_DATA,...` records in raw
  logs only (not promoted into the compact schema).
- Practical intuition: passive CSI sees whatever nearby frames satisfy the passive capture path;
  router CSI is tied to a controlled station session and is far more stable in source identity;
  summary and raw are different products, not two views of one file.

### Data Figures

**CSI Summary Record Counts**

```mermaid
xychart-beta
    title "CSI Summary Record Counts"
    x-axis ["Passive retained", "Router retained", "Passive live refresh"]
    y-axis "records" 0 --> 16
    bar [5, 4, 14]
```

| Mode | Summary Records | Example RSSI | Example LEN | AMP_MEAN x100 | AMP_STD x100 | Noise Floor | SRC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Passive CSI Summary | 5 | -32 | 128 | 1021 | 610 | -93 | `passive` |
| Passive CSI Summary | 5 | -68 | 256 | 1615 | 1593 | -93 | `passive` |
| Passive CSI Summary (live) | 14 | -33 | 128 | 964 | 757 | -96 | `passive` |
| Router CSI Summary | 4 | -34 | 384 | 1578 | 1602 | -93 | `router` |

**What Changes Between Passive And Router CSI**

| Dimension | Passive CSI | Router CSI |
| --- | --- | --- |
| source identity | multiple observed MACs | one controlled AP BSSID |
| RSSI stability | varies frame to frame | much more stable |
| context | passive listening on a chosen channel | active station session on your AP |
| structured telemetry | `CSI_SUM` rows only | `CSI_SUM` plus router lifecycle records |
| raw log behavior | `CSI_DATA,...` retained in log only | `CSI_DATA,...` retained in log only |

Raw boundary: a passive raw line begins `[private raw record withheld]`; a router raw line
begins `[private raw record withheld]`. The raw form is intentionally not parsed into the same
compact UI-facing schema as `CSI_SUM`.

---

## 6. Passive Station / Client Observation (Lesson 5)

### Theory Focus

- Clients are not always visible passively, even when the AP is obvious. `probe requests` reveal
  client discovery; `data frame` activity hints at presence without exposing payload; `EAPOL` can
  appear around join/reconnect. A passive observer usually sees **hints** of client behavior, not a
  full client census.

### Core Action

- `Packet Sniffer` (same retained run as topic 3)

### Retained Data

- Primary: `experiments/flipper_sd/devrun_2026-05-23_201302_Packet/` (`windows_29`, `session_115`,
  `module_109`)
- Supporting: `experiments/flipper_sd/devrun_2026-05-23_171036_TrackAP/` (`session_77.log`)

### Actual Retained Observations

The retained packet window proves clients can become visible indirectly: `probes = 2`,
`data_frames = 1`, `eapol = 1`. The `Packet Sniffer` raw log contains two explicit `sta -> ap` lines:
`sta: [address-07] -> ap: [address-08]` and
`sta: [address-09] -> ap: [address-10]`. The supporting `TrackAP` run contains four
relationship lines — three `ap -> sta` tied to `[address-11]` and one `sta -> ap` tied to
`[address-12]`. Three of those `TrackAP` `sta` addresses use the `01:00:5e:*` multicast pattern,
a reminder that not every observed `sta` line is a unique human-operated device. The retained data
supports the key lesson: passive client evidence is real, sparse, and not a stable full census.

### Data Figures

**Passive Client Evidence Counts**

```mermaid
xychart-beta
    title "Passive Client Evidence Counts"
    x-axis ["probes", "data_frames", "eapol", "packet sta->ap", "trackAP relationships"]
    y-axis "count" 0 --> 5
    bar [2, 1, 1, 2, 4]
```

| Run | Relationship Lines | Example | Why It Matters |
| --- | ---: | --- | --- |
| `Packet Sniffer` | 2 | `sta: [address-07] -> ap: [address-08]` | proves direct passive station hints can appear |
| `TrackAP` | 4 | `sta: [address-13] -> ap: [address-12]` | relationship hints persist in a tracking run |
| `TrackAP` | 3 multicast-style `ap -> sta` | `ap: [address-11] -> sta: [address-14]` | some station-side addresses are group-like, not unique devices |

The repeatability experiment (topic 6) extends this into repeated runs.

---

## 7. Client Evidence Repeatability (Lesson 19)

### Status

A current-hardware retained experiment: five valid repeatability packet windows captured, plus a
`TrackAP` comparison.

### Theory Focus

- Packet evidence is sparse; repeated short dwells can produce very different counts. Packet-family
  activity and relationship hints are related but not identical.

### Retained Data

- Repeatability bundle:
  `experiments/flipper_sd/supplemental/lesson_19/repeatability_2026-06-08_220552_same_location_v07`
  (`run_02`–`run_06`)
- `TrackAP` comparison: `experiments/flipper_sd/devrun_2026-06-08_221235_TrackAP/`
- Cluster-level: `./data/repeatability/rep_2026-06-08_220552/`,
  `trackap_2026-06-08/`

### Repeatability Summary

| Run | Channel | Probes | Mgmt | Data | EAPOL | Unique TX | Unique RX | Score x100 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `run_02` | 1 | 10 | 618 | 362 | 0 | 46 | 22 | 15378 |
| `run_03` | 11 | 10 | 947 | 477 | 0 | 70 | 33 | 21766 |
| `run_04` | 1 | 10 | 1228 | 747 | 0 | 76 | 40 | 30590 |
| `run_05` | 11 | 10 | 1474 | 841 | 0 | 77 | 44 | 35442 |
| `run_06` | 11 | 10 | 2077 | 1139 | 0 | 82 | 48 | 48674 |

### What The Data Shows

Counts are not stable run to run; channels 1 and 11 both appear, but later windows on 11 became much
denser. No `EAPOL` was observed in these five valid windows. Packet-family counts and diversity can
grow sharply between repeated runs in the same place — exactly why one short passive packet run is not
a complete client census. The `TrackAP` comparison run adds passive AP presence and `ap -> sta`
relationship hints, so this topic has both repeated packet-family windows and a same-session
comparison artifact.

---

## 8. Wireshark Pseudo-PCAP (Lesson 14)

### Theory Focus

- The Wireshark export is a **pseudo-PCAP** view over retained JSON records: useful for filtering,
  plotting, and inspecting structured telemetry, but **not** a raw monitor-mode 802.11 capture. This is
  the single most-misread boundary in the project, so it is stated here once and not repeated per
  topic.

### Core Tools

- `analysis/export_wireshark.py`, `analysis/inspect_wireshark.py`

### Retained Data And Tool Boundary

- Source runs: `experiments/flipper_sd/devrun_2026-05-23_205433_Auto/` (`session_118`,
  `windows_31`), `.../devrun_2026-05-23_201302_Packet/` (`windows_29`)
- Cluster-level: `./data/wireshark/auto_source/`, `packet_source/`

### Actual Retained Observations

The course keeps JSONL and raw logs as canonical source artifacts; pseudo-PCAP files are generated on
demand from those JSON records. `analysis/export_wireshark.py` states the boundary explicitly: it does
**not** reconstruct real Wi-Fi packets; it wraps each telemetry or analysis record as a small
Ethernet/IPv4/UDP packet whose payload is JSON. Reserved UDP ports: `57770` telemetry events, `57771`
analysis windows, `57772` channel summaries, `57773` AP summaries. Suggested filters:
`udp.dstport == 57770`, `udp.dstport == 57771`, `frame contains "NUMERICABLE"`.
`analysis/inspect_wireshark.py` uses `pyshark + tshark` when available and a stdlib PCAP reader fallback,
focusing on decoding JSON payloads and summarizing channels/BSSIDs/ports. The exporter is useful
precisely because it is honest: source of truth remains JSONL; Wireshark becomes a visualization /
filtering layer; the project does not pretend this is raw 802.11 monitor capture.

### Data Figures

**Pseudo-PCAP Export Boundary**

```mermaid
flowchart LR
    A[telemetry JSONL] --> E[export_wireshark.py]
    B[window JSONL] --> E
    C[channel summary JSON] --> E
    D[top AP summary JSON] --> E
    E --> F[UDP pseudo-packets]
    F --> G[Wireshark filters]
    F --> H[inspect_wireshark.py]
```

| PCAP View | UDP Port | Payload Meaning |
| --- | ---: | --- |
| `telemetry_events.pcap` | 57770 | structured event JSON |
| `analysis_windows.pcap` | 57771 | dwell/window JSON |
| `channel_summary.pcap` | 57772 | channel aggregate JSON |
| `top_aps.pcap` | 57773 | AP summary JSON |

- **Good for:** Wireshark filtering, timing-preserving inspection, following UDP streams to read JSON,
  graphing channel/window activity.
- **Not:** raw 802.11 monitor frames, a full Wi-Fi dissector input, or a replacement for canonical
  JSONL source files.

---

## 9. Current-Hardware Raw 802.11 / Monitor-Mode Boundary (Lesson 17)

### Status

`current-hardware boundary lesson` — packet-family summary validated on the Flipper product path;
bounded raw frame-byte retention now validated; product-path bandwidth boundary documented separately
(see `docs/current_hardware_bandwidth_constraints.md`).

### Theory Focus

- `packet summary` is not the same as `frame bytes`. `raw-ish` means closer to the source packet level
  than beacons or high-level summaries. `full raw monitor capture` would mean retained frame bytes
  from the air, not just counters.

### What The Current Hardware Definitely Has

Validated on the Flipper product path: raw UART logs, telemetry JSONL, window JSONL, module JSONL,
`FGPKT_SUM`, parsed `packet_summary`, and a bounded `raw_frames/*.pcap` retention. Packet-family
window counts include `mgmt_frames`, `data_frames`, `eapol`, `unique_transmitter_count`,
`unique_receiver_count`.

Strong retained examples: `experiments/flipper_sd/devrun_2026-06-08_215129_Packet`,
`.../devrun_2026-06-08_221029_Packet`, `.../devrun_2026-06-08_224621_Packet` (first retained raw
frame-byte `.pcap`: `14` total / `10` mgmt / `2` data / `0` EAPOL-like / `0` protected),
`.../devrun_2026-06-08_230522_Packet` (automatic pull + `raw_frame_pcap` in `run_info.json`),
`.../devrun_2026-06-09_083135_Packet` (channel-6 retry showing large telemetry activity but only a
tiny sampled `.pcap`). The firmware source confirms a real raw-ish upper bound: `Buffer::append(...)`,
`pcapOpen(...)`, `saveSerial()` with `[BUF/BEGIN]`/`[BUF/CLOSE]`, appending packet bytes in multiple
sniffer paths including EAPOL-related ones.

### What The Current Lesson Artifacts Actually Retain

Canonical Flipper-side artifacts now retain packet-family summaries, packet-window totals,
line-oriented logs, and a bounded raw frame-byte `.pcap`. The bounded raw artifact is also limited by
Flipper-side bandwidth and storage pressure. What is **not yet** retained as canonical lesson evidence:

- a raw `EAPOL` frame-byte sample
- a protected / encrypted data-frame sample
- a broader retained packet set justifying a stronger monitor-mode claim
- a retained `.pcap` numerically equivalent to the packet-summary counters from the same run

### Practical Boundary Table

| Artifact | Current Lesson Availability |
| --- | --- |
| raw UART text | yes |
| telemetry JSONL | yes |
| window JSONL | yes |
| `FGPKT_SUM` | yes |
| packet-family counts | yes |
| raw frame-byte lesson artifact | yes, bounded Packet-side `.pcap` |
| raw `EAPOL` frame-byte sample | not yet retained in the canonical lesson set |
| protected / encrypted data-frame sample | not yet retained in the canonical lesson set |
| full monitor-mode-grade capture | not demonstrated in the current lesson set |

### Why This Matters

The ESP32 firmware is not limited to beacon-only observation, and the accepted course artifacts now
include bounded frame-byte evidence. The remaining boundary is narrower than before: it is about which
raw exemplars are still missing (EAPOL, protected data, a numerically equivalent `.pcap`), not whether
raw bytes exist at all. The retained raw `.pcap` is still a bounded sample, not a full preserved copy
of every packet counted by `FGPKT_SUM`.

---

## What This Cluster Covers / Does Not Cover

**Covers:** the on-device data path and artifact model; passive AP discovery (inventory, beacon dwell,
scan-vs-beacon, active scan); frame-family basics; RSSI / multi-factor channel observability; passive
client/station hints and their repeatability; CSI (passive vs router); the pseudo-PCAP export boundary;
and the current-hardware raw-ish packet / monitor-mode boundary.

**Does not cover:** arbitrary-target work, cracking/password recovery, payload decryption, connected-link
`RSSI_LINK` and router-session semantics (see *Owned Link & Security Audit*), and WPA3/SAE Dragonblood
attacks (hardware-constrained, documented in that same cluster).
