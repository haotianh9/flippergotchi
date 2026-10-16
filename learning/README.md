# Learning Track — Educational and Learning Tools

This track contains the WiFi learning path built around retained current-hardware
evidence and the FlipperGotchi toolset.

## What's Here

### Lesson Notes (`learning/lesson_notes/`)
22 lessons (Lesson 00 through Lesson 21) covering:
- System structure and logs
- AP inventory, beacon/AP presence, AP scan vs beacon
- Frame basics, station passive observation, RSSI observability
- CSI (passive and router)
- Scheduler policy
- Router link check and CSI
- Active validation
- Controlled deauth lab
- EAPOL reconnect observation
- Wireshark pseudo-PCAP
- Active AP scan supplement
- Authorized WiFi decoding boundary
- Raw 802.11 monitor mode capture
- Password inference boundary
- Client evidence repeatability
- Router link performance
- Authorized own-network handshake audit (Lesson 21)

Each lesson note includes theory focus and exact retained files.

### Study Guides (`learning/study_guides/`)
- WiFi study plan (22-lesson sequence)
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

Start with `learning/study_guides/flippergotchi_wifi_study_plan.md` and follow the
lesson sequence. Each lesson references retained data in `learning/experiments/`
that you can analyze without needing fresh captures.
