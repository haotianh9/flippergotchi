# FlipperGotchi — Autonomous Agent Scope (final)

This is the decision record for what ships as the **autonomous agent**. There are two layers, and
both are now frozen for v0.8.

- **Layer A — on-device autonomous agent**: the FlipperGotchi `Auto Agent` action and its policy
  engine (`auto_policy.c`). Runs on the Flipper with no PC attached.
- **Layer B — host-side agent workflow**: the AI-agent-native workflow (`AGENTS.md` + skills) that
  can drive the device, pull evidence, and analyse it autonomously.

---

## Layer A — On-device Auto Agent (what is IN)

The agent is a **readiness-gated, interval-scheduled policy engine** over the unified action
catalog. There are no compile-time enable/disable flags: every action is auto-eligible, and the
engine decides purely from runtime state.

### Decision inputs
- capability state (`fgcap`: CSI, Wi-Fi session, link RSSI, raw CSI)
- whether a Wi-Fi profile is selected
- whether a router session is available
- per-action scheduling interval and channel candidates

### Selection order (first match wins)
| # | Action | Gate | Interval (cycles) |
|---|--------|------|-------------------|
| 0 | `AP Scan` | no channel candidates yet (bootstrap) | — |
| 1 | `Router Link Check` | selected profile + router session | 6 |
| 2 | `Passive CSI Summary` | capability CSI | 4 |
| 3 | `Router CSI Summary` | selected profile + router session | 8 |
| 4 | `Targeted Beacon Sniffer` | always (passive; locks to the configured target channel, else the preview channel) | 12 |
| 5 | `Active Deauth` | **allowlisted** owned target — auto-eligible once allowlisted | 20 |
| 6 | `Packet Sniffer` | always | 5 |
| 7 | `Beacon Sniffer` | always (baseline fallback) | — |

`benchmark_mode` (Scheduler Benchmark) skips rows 1, 3, 4 and 5 and lands on the
`Beacon Sniffer` fallback.

Rows 0–4 and 6–7 are **passive**: they receive only and never inject frames, so none of them
carries an allowlist gate. Row 5 is the only transmitting action in the auto loop, and the
allowlist is what makes it auto-eligible — it is not an extra opt-in.

### Included subsystems
- unified action catalog (`action_registry.c`) — 21 actions with transport/risk/prereq metadata
- channel scheduler (`channel_scheduler.c`) — candidate scoring and next-window selection
- telemetry parser (`telemetry_parser.c`) — UART → structured events
- router session (`router_session.c`) — staged Wi-Fi profile command builder
- Wi-Fi profiles (`wifi_profiles.c`) — SD-backed profile persistence
- logging — raw log + telemetry JSONL + window JSONL + module JSONL on the Flipper SD
- host stream (`host_stream.c`) — NDJSON mirroring over USB CDC

### Retained guardrails (non-negotiable)
- actions that transmit toward a specific BSSID (directed scan, EAPOL deauth lab, deauth) require an
  owned-target allowlist entry; passive actions and broadcast `Active Scan` do not
- all transmitting trials are time-bounded (deauth ≤ 10 s, EAPOL ≤ 30 s); the passive targeted
  beacon sniff is capped at ≤ 20 s
- BSSID/SSID/channel format validation; channel range 1–14
- passwords are redacted from every log path (`redact_command`)
- expansion module disabled before UART acquire, restored on exit; OTG power state preserved

### Explicitly OUT of the on-device agent
- unattended ESP32 reflashing (needs `IO0/BOOT` + `EN/RESET` control lines — manual button press today)
- WPA3/SAE attacks
- password recovery of any kind (that lives in Layer B, own-AP only)

---

## Layer B — Host-side Agent Workflow (what is IN)

| Component | Role |
|---|---|
| `AGENTS.md` | single source of truth for any agent working on the repo |
| `PROJECT_STRUCTURE.md` | `firmware/` · `tools/` · `analysis/` buckets + content tracks |
| skill `hardware-connect` | port detection, wiring, CLI key-injection protocol, troubleshooting |
| skill `run-action` | run any action unattended, capture the live stream |
| skill `analyze-logs` | pull, analyze, Wireshark export/inspect, LaTeX report |
| skill `build-firmware` | Flipper build, ESP32 build, release packaging, flashing |
| skill `audit-own-network` | Lesson 21 own-AP handshake audit (guardrailed) |
| `tools/` | build · flash · push · pull · run · stream · provision (host ↔ hardware) |
| `analysis/` | analyze · wireshark · report · handshake extract + audit (no hardware) |

### The one new capability added in v0.8
**Authorized own-network handshake audit** (Lesson 21):
`analysis/extract_handshake.py` (raw 802.11 → mode 22000) →
`analysis/audit_handshake.py` (offline-only, bounded dictionary, optional
`--use-hashcat`).


### Explicitly OUT of the host workflow
- uploading own-network hashes to online cracking services (wpa-sec / OnlineHashCrack)
- any capture/audit against a network the operator does not own
- committed real handshakes or real passphrases (never committed; kept local only)

---

## Definition of Done for v0.8

- [x] `firmware/` builds clean and passes APPCHK (Target 7, API 87.1)
- [x] no compile-time auto-allow gating flags; no dead `auto_allowed` field
- [x] app verified running on real hardware (full Auto Agent cycle, ESP32 API v2, all caps)
- [x] CLI key injection documented and fixed (press → short → release)
- [x] repo separated into `firmware/` · `tools/` · `analysis/`
- [x] Lesson 21 audit implemented, self-tested, and validated against a real own-network capture
- [x] agent workflow (AGENTS.md + 5 skills) in place
- [ ] git remote configured and pushed (blocked: no remote URL yet)
