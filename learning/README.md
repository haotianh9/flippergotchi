# Learning Track — Educational and Learning Tools

This track contains the WiFi learning path built around retained current-hardware
evidence and the FlipperGotchi toolset.

## What's Here

### Lesson Notes (`learning/lesson_notes/`)
21 lessons (Lesson 00 through Lesson 20) covering:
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

Each lesson note includes theory focus and exact retained files.

### Study Guides (`learning/study_guides/`)
- WiFi study plan (21-lesson sequence)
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

### Learning Tools (`learning/tools/`)
- Log analyzer
- Wireshark exporter and inspector
- Wireshark setup verifier
- Raw 802.11 PCAP inspector
- Packet repeatability helper
- LaTeX report writer

## Security Boundary

The learning track maintains a strict security boundary:
- It documents how to interpret retained authorized WiFi evidence
- It does not teach recovering, guessing, or deriving WiFi passwords
- It explains why Wi-Fi passwords are not directly present in retained packet evidence
- It stops at protocol intuition rather than password testing workflows

## How to Use

Start with `learning/study_guides/flippergotchi_wifi_study_plan.md` and follow the
lesson sequence. Each lesson references retained data in `learning/experiments/`
that you can analyze without needing fresh captures.
