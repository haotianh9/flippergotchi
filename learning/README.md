# Learning Track — Educational and Learning Tools

This track contains the WiFi learning path built around retained current-hardware
evidence and the FlipperGotchi toolset.

## What's Here

### Lesson Notes (`learning/notes/`)

Three merged cluster documents — not one folder per lesson. Each cluster states its
authorization boundary once and then walks its topics in a deliberate order.

| Cluster | Note | Topics |
|---|---|---|
| RF & Packet Discovery | `c1_rf_discovery/rf_discovery.md` | system logs, AP discovery (incl. Targeted Beacon Sniffer), frame basics, RSSI, CSI, station observation, repeatability, Wireshark, raw 802.11 boundary |
| Owned Link & Security Audit | `c2_owned_link/owned_link.md` | router link, controlled deauth lab, EAPOL/reconnect, handshake audit, WPA3/SAE boundary |
| Scheduler & Automation | `c3_scheduler/scheduler.md` | scheduler policy, auto agent, selection order |

Retained evidence sits beside each note under `<cluster>/data/<topic>/`; the counted index is
`learning/notes/DATA_MANIFEST.md`. Former lessons 16 and 18 were boundary-only notes and are now
the Scope sections of Clusters 1 and 2.

### Study Guides (`learning/study_guides/`)
- WiFi study plan (keeps the historical lesson numbering as a map onto the clusters)
- WiFi study template
- Future extensions document

Shared cross-cutting docs (architecture, validation matrix, current-hardware
development guide, bandwidth constraints) live at the repo root under `docs/`.

### Learning Documentation (`learning/docs/`)
- Marauder bring-up notes
- Vendor notes

### Learning Experiments (`learning/experiments/`)
`learning/experiments/EXPERIMENT_INDEX.md` classifies every retained devrun baseline
by lesson relevance. The retained data itself lives under root `experiments/`
(Flipper SD pulls, validation snapshots, Wireshark pseudo-PCAP exports, ESP32 USB).

### Analysis Tools (`analysis/`)
The learning track's tooling lives in the shared, hardware-free analysis bucket:

- Log analyzer (`analyze_flippergotchi.py`)
- Wireshark exporter, inspector, and setup verifier
- Raw 802.11 PCAP inspector
- Handshake extractor (`extract_handshake.py`, raw 802.11 pcap -> hashcat mode 22000)
- LaTeX report writer
- Own-network handshake audit (`audit_handshake.py`, allowlist-gated, offline-only)
- PMK benchmark (`bench_pmk.py`, measures real KDF implementations against the 802.11i vector)

Hardware-driving helpers (run an action, live stream, pull logs) live in `tools/`.

## Security Boundary

The learning track maintains a strict, code-enforced boundary:

- It documents how to interpret retained authorized WiFi evidence
- It explains why Wi-Fi passwords are not directly present in retained packet evidence
- It **does not** provide any password-recovery workflow for networks you do not own
- Lesson 21 adds one narrow, opt-in exception: an **offline strength audit of your own AP**.
  `analysis/audit_handshake.py` refuses to run without an explicit authorization flag and an
  owned-BSSID allowlist match, is offline-only (never captures or transmits), and searches only a
  small bounded dictionary. Arbitrary-target password work remains out of scope.

## How to Use

Start with `learning/study_guides/flippergotchi_wifi_study_plan.md`, then read the three cluster
notes in order (Cluster 1 → 2 → 3). Each topic points at retained data under its cluster's `data/`
folder, so you can analyze real runs without needing fresh captures.
