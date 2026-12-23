# FlipperGotchi — Autonomous Agent Scope (v1.0)

> **Document scope.** This page records current autonomous behavior and the next milestone.
> Service ownership lives in [`docs/flippergotchi_architecture.md`](docs/flippergotchi_architecture.md);
> the authoritative per-action permission table is
> [`docs/agent_action_contract.md`](docs/agent_action_contract.md).

This is the decision record for what ships as the **autonomous agent**. There are two layers, and
both are frozen for **v1.0**.

- **Layer A — on-device autonomous agent**: the FlipperGotchi `Auto Agent` action and its policy
  engine (`auto_policy.c`). Runs on the Flipper with no PC attached.
- **Layer B — host-side agent workflow**: the AI-agent-native workflow (`AGENTS.md` + skills) that
  can drive the device, pull evidence, and analyse it autonomously.

---

## Layer A — On-device Auto Agent (what is IN)

The agent is a **readiness-gated, interval-scheduled policy engine** over a subset of the unified
action catalog. There are no separate compile-time enable/disable flags, but auto-eligibility is
**not universal**: `action_registry.c` marks eight descriptors `auto_eligible = true`, and
`auto_policy.c` then applies runtime gates. A descriptor with `auto_eligible = false`, `runnable =
false`, an unmet capability/profile/session/allowlist requirement, an unsatisfied mission gate, or
an unelapsed scheduling interval cannot be selected. Manual UI availability is independent of auto
eligibility.

### Decision inputs
- registry metadata: `auto_eligible`, `runnable`, `transport_kind`, capability and allowlist flags
- capability state (`fgcap`: CSI, Wi-Fi session, link RSSI, raw CSI)
- whether a Wi-Fi profile is selected
- whether a router session is available
- mission context: `passive_only`, benchmark mode, targeted-beacon and owned-deauth readiness
- per-action scheduling interval, fault backoff, and channel candidates

### Selection order (code truth: `flippergotchi_auto_policy_select()`)

1. **Bootstrap**: no channel candidates yet → `AP Scan`.
2. **Readiness ladder** (each step needs its capability/profile/session gate *and* its per-action
   interval to be due; skipped entirely in `benchmark_mode` where noted):
   `Router Link Check` (skip in bench) → `Passive CSI Summary` → `Router CSI Summary` (skip in
   bench) → `Targeted Beacon Sniffer` (skip in bench) → `Active Deauth Trial` (skip in bench,
   allowlisted) → `Packet Sniffer`.
3. **Belief survey** (the fallback, not "do nothing"): the passive instruments the ladder already
   permits are scored by *value per second of real time* — EWMA reward plus an exploration bonus,
   minus dwell cost, with the dwell ladder chosen jointly with the instrument. In `benchmark_mode`
   (or with `belief == NULL`) this arm reproduces the v0.8 scheduler-beacon baseline, which is the
   control the A/B experiment compares against.

The full rule — scoring arithmetic, caps, attribution — is canonical in
`AUTONOMOUS_AGENT_OPTIMIZATION.md` §5.3; this section only records the scope decision.
The authoritative permission table (UI category vs RF vs allowlist vs `auto_eligible`) is
`docs/agent_action_contract.md`.

`benchmark_mode` (Scheduler Benchmark) skips the router/CSI-target/deauth ladder steps and lands on
the survey fallback, which is the v0.8 baseline arm.

Rows in the ladder are **passive except `Active Deauth Trial`**: they receive only and never inject
frames, so none of them carries an allowlist gate. The deauth trial is the only transmitting action
in the auto loop, and the allowlist is what makes it auto-eligible — it is not an extra opt-in.

### Included subsystems
- unified action catalog (`action_registry.c`) — 28 actions with transport/risk/prereq/`auto_eligible` metadata
- channel scheduler (`channel_scheduler.c`) — candidate scoring and next-window selection
- telemetry parser (`telemetry_parser.c`) — UART → structured events
- router session (`router_session.c`) — staged Wi-Fi profile command builder
- Wi-Fi profiles (`wifi_profiles.c`) — SD-backed profile persistence
- belief state (`agent_belief.c/.h`) — per (instrument, channel) rate/reward model, dwell ladder,
  value-per-second scoring
- mission state (`mission_state.c/.h`) — Survey / Owned Link / Protocol Lab kind + resource budget
  and autonomous stop rules
- capability state (`capability_state.c/.h`) — `fgcap` feature tracking
- outcome model (`action_outcome.c/.h`) — execution / observation levels + fault predicate
- compile-time config (`app_config.h`) — action, UART, auto-policy and owned-target parameters
- logging (`storage_log.c/.h`) — raw log + telemetry JSONL + window JSONL + module JSONL on the
  Flipper SD
- host stream (`host_stream.c`) — bounded 63-byte NDJSON mirroring over the dedicated USB CDC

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

### Current Wi-Fi evidence milestone — reviewable Walk Survey

Walk Survey is implemented; its reliability and confirmatory scientific acceptance remain open. It reuses the Survey Auto action set, but the
outer mode sets `passive_only = true`; before any readiness or interval check, the policy rejects
every non-passive descriptor. A router session or an owned-deauth target becoming available during
a walk cannot widen that action set.

The milestone is complete when an operator can point one offline command at a selected bundle and
get an honest review:

- [x] run identity, manifest verification, and missing-artifact status;
- [x] discoveries per minute, channel coverage, UART drops, incomplete records, and radio cleanup evidence;
- [x] explicit `unavailable` status for scheduler branch usage when the scheduler-window file is empty;
- [ ] end-to-end evidence from a UART stress run and a 30-minute passive walk with manual MARK events —
      the 30-minute run completed with scripted MARKs but failed the reliability gate;
      synthetic UART stress was attempted and produced no valid source frames;
- [x] fresh `choice_reason` traces collected before any scheduler-policy tuning.

Runbook and acceptance criteria: [`docs/walk_survey.md`](docs/walk_survey.md).

### Next system milestone — Radio OS feasibility

ESP-SDR Phase 1 and Phase 2 passed on hardware (see
[`docs/sdr_lte_integration_plan.md`](docs/sdr_lte_integration_plan.md)). The next milestone is
the §8 **Unified Radio OS** feasibility work: ESP32-S3 bring-up, common SDK, static memory
layout, and raw-ADC/Wi-Fi coexistence. This does not change the current auto policy: SDR actions
remain manual-only until their own reliability evidence exists, and the autonomous scheduler is
frozen until the Radio Resource Kernel can enforce RF, memory, CPU, and timing constraints. The future passive cross-protocol agent is R9; R8 is multi-service validation, and neither changes the current v1.0 Wi-Fi policy.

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

## Definition of Done for v1.0

- [x] `firmware/` builds clean and passes APPCHK (Target 7, API 87.1)
- [x] no compile-time auto-allow gating flags; no dead `auto_allowed` field
- [x] app verified running on real hardware (all three missions, ESP32 API v2, all caps)
- [x] CLI key injection documented and fixed (press → short → release)
- [x] repo separated into `firmware/` · `tools/` · `analysis/`
- [x] belief-driven selection + joint dwell implemented and hardware-verified
- [ ] randomised multi-location A/B run (harness ready; see
      `AUTONOMOUS_AGENT_OPTIMIZATION.md` §9.3 for the honest status)
- [x] git remote configured and pushed (`origin` → `haotianh9/flippergotchi`)
