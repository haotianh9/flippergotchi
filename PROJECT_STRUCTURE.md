# FlipperGotchi — Dual-Track Project Structure

FlipperGotchi is organized into two complementary tracks, sharing common firmware and hardware infrastructure.

## Track 1: `pentest/` — Autonomous Penetration Testing Tools

Tools for autonomous WiFi assessment: auto-agent, active scanning, EAPOL capture,
deauth trials, and directed active operations against owned/targeted networks.

Key features:
- Auto-agent policy engine over the unified action catalog
- Active Scan / Directed Active Scan with `fgscan`
- EAPOL Capture (manual + deauth lab)
- Active Deauth trials
- Allowlist/target management for scoped operations

See `pentest/README.md` for details.

## Track 2: `learning/` — Educational and Learning Tools

A theory-first WiFi learning path built around retained current-hardware evidence,
lesson notes, study guides, Wireshark pseudo-PCAP exports, and validation baselines.

Key features:
- 22 lesson notes (Lesson 00 through Lesson 21) with retained data bundles
- WiFi study plan and template
- Wireshark pseudo-PCAP export and inspection tools
- Experiment baselines and validation snapshots

See `learning/README.md` for details.

## Shared Infrastructure (root level)

- `flipper_app/` — Flipper Zero app source (unified action catalog, services)
- `esp32_firmware/` — Owned Marauder-compatible ESP32 firmware
- `vendor/` — Upstream reference repos (read-only)
- `tools/` — Shared host-side build/flash/pull/release scripts
- `docs/` — Shared cross-cutting docs (architecture, validation matrix, hardware guide)
- `experiments/` — Retained experiment data referenced by both tracks
- `shared/` — Shared protocol definitions and schemas
- `release/` — Release artifacts
- `out/` — Build output and logs

## Build

Build the Flipper app:
```
cd flipper_app && ufbt
```

Build the v0.8 release artifacts:
```
powershell -ExecutionPolicy Bypass -File tools/build_v08_release.ps1
```

See the root `README.md` for full build, flash, and analysis instructions.

## Security Posture

This project supports both authorized penetration testing and educational use.
Safety constraints that prevent garbage input, runaway durations, and undefined
behavior are retained. Unnecessarily restrictive defaults that blocked legitimate
authorized use have been streamlined.
