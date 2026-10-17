# Scheduler & Automation — Learning Cluster

This document merges the scheduler and auto-agent material (former Lesson 8) into one note.
Everything here runs on the current hardware — `Flipper Zero + current ESP32 Wi-Fi board + v0.8 app` —
and everything here is **passive by default**: the scheduler decides *where to listen*, not *what to
attack*. The one transmitting action that the auto loop can reach (`Active Deauth`) is allowlist-gated
and belongs to the *Owned Link & Security Audit* cluster; it is only mentioned here as a scheduling row.

The shared boundary is stated **once** in the first section and is not repeated per topic.

**Covers:** why a scheduler is needed, the two automation actions (`Scheduler Benchmark`, `Auto Agent`),
the exact selection order the policy engine implements, and what the retained bench/auto runs do and do
not prove.

---

## Scope & Authorization Boundary

- Current hardware only. No new radio, no monitor-mode card, no external antenna is required to
  reproduce anything below.
- The scheduler is an **observation** planner: it picks a channel and a passive action. It does not
  decrypt, decode payloads, or recover passwords.
- Automation never widens the authorization boundary. If an action would transmit, it stays behind the
  owned-target allowlist even when the policy engine selects it automatically.
- Numbers in this note come from retained real-hardware runs; where a number is a derived score it is
  labelled as such.

---

## Data Layout

- `./data/scheduler_policy/bench_primary/` — the retained `Scheduler Benchmark` run (session `81`).
- `./data/scheduler_policy/auto_v08_refactor_2026-10-17/` — the first real-hardware `Auto Agent` run of
  the v0.8 refactor (session `103`).
- `../../evidence/auto_primary/` — the shared bounded auto-policy run used by several clusters
  (session `118`); kept once in the shared evidence store rather than copied per lesson.

Each bundle is a raw pull: `run_info.json`, `flippergotchi/logs/`, `telemetry/`, `windows/`, `modules/`.

---

## 1. Why A Scheduler Is Needed

The ESP32 radio listens on **one channel at a time**. Every dwell on channel *n* is a dwell *not* spent
on channel *m*, so the scheduler is fundamentally an **exploration vs exploitation** problem:

- **Exploration** — visit channels that have not been sampled recently, or that look structurally
  interesting (many APs, many clients, high churn).
- **Exploitation** — stay on a channel that is currently producing evidence, because a second dwell
  there yields more than a first dwell somewhere else.

Two properties keep this honest and debuggable:

- **`policy_reason` / `choice_reason`** — every cycle records *why* the action and channel were chosen.
  A decision that cannot be explained in one line is treated as a bug, not as emergent intelligence.
- **Auto behaviour is a planner over first-class actions** — the auto loop is not a hidden mode. It
  selects the same actions you can launch by hand, so anything it does is reproducible manually.

---

## 2. The Two Automation Actions

Both are **passive** (`transport = Passive`, `requires_allowlist = false`), so neither is gated by the
owned-target allowlist.

| Action | Role | Strategy tag | Scheduler |
| --- | --- | --- | --- |
| `Scheduler Benchmark` | passive-only scheduling baseline; no router/active rows | `benchmark-policy` | yes |
| `Auto Agent` | the full policy loop (discovery, CSI, router, allowlisted deauth) | `auto-policy` | yes |

`Scheduler Benchmark` is the control condition: same radio, same dwell machinery, but the policy is
restricted to passive discovery + CSI. It exists so that "the auto agent got smarter" can be separated
from "the radio saw more traffic today".

---

## 3. The Selection Order (code truth)

`flippergotchi_auto_policy_select()` evaluates rows top-down and returns the **first** match. The table
below is the implemented order, not an idealised one.

| # | Action | Gate | Interval (cycles) | Transmits? |
| --- | --- | --- | ---: | --- |
| 0 | `AP Scan` | no channel candidates yet (bootstrap) | — | no |
| 1 | `Router Link Check` | selected profile + router session | 6 | joins your AP |
| 2 | `Passive CSI Summary` | capability `CSI` | 4 | no |
| 3 | `Router CSI Summary` | selected profile + router session | 8 | joins your AP |
| 4 | `Targeted Beacon Sniffer` | always (locks to the configured target channel, else the preview channel) | 12 | no |
| 5 | `Active Deauth` | **allowlisted** owned target — auto-eligible once allowlisted | 20 | **yes** |
| 6 | `Packet Sniffer` | always | 5 | no |
| 7 | `Beacon Sniffer` | always (baseline fallback) | — | no |

Notes that matter for reading the retained runs:

- `benchmark_mode` (`Scheduler Benchmark`) skips rows 1, 3, 4 and 5, so it can only land on rows 0, 2,
  6 and 7. That is exactly what the retained bench trace shows.
- Rows 0–4 and 6–7 are passive: they receive only. Row 5 is the only transmitting row, and the
  allowlist is what makes it *eligible* rather than an extra opt-in.
- The fallback is never "do nothing": if nothing else is due, `Beacon Sniffer` runs. A quiet cycle still
  produces evidence.

---

## 4. Actual Retained Observations

### `Scheduler Benchmark` — session `81`

Action trace:

```
AP Scan -> Beacon Sniffer -> Beacon Sniffer -> Passive CSI Summary
```

Cycle reasons recorded:

- `bootstrap: no channel candidates`
- `benchmark: scheduler beacon dwell`
- `csi: periodic passive CSI summary on discovered channels`

### `Auto Agent` — session `118` (shared evidence)

Action trace:

```
AP Scan -> Beacon Sniffer -> Beacon Sniffer -> Passive CSI Summary -> Beacon Sniffer
```

Cycle reasons recorded:

- `bootstrap: no channel candidates`
- `baseline: scheduler-driven passive observation`
- `csi: periodic passive CSI summary on discovered channels`

### `Auto Agent` v0.8 refactor — session `103` (2026-10-17)

First real-hardware run of the v0.8 app, recorded to confirm the refactor did not change policy
behaviour.

- 22.4 s bounded run: `AP Scan -> Beacon Sniffer -> Beacon Sniffer`
- ESP32 API v2, all four capabilities present (`CSI`, `WIFI_SESSION`, `LINK_RSSI`, `RAW_CSI`)
- the module-metadata JSON no longer carries an `auto_allowed` key — that always-true field and the
  compile-time gating flags were removed, so auto-eligibility is decided by runtime readiness only
  (`requires_profile`, `requires_router_session`, `requires_allowlist`, `runnable`)
- apart from that one dropped key, the emitted schema is unchanged from `auto_primary`

This is the useful kind of negative result: a refactor that was supposed to be behaviour-neutral
produced the same policy trace, and the only observable difference is the removed redundant field.

---

## 5. Data Figures

### Channel Yield In Retained Bench And Auto Runs

```mermaid
xychart-beta
    title "Retained Beacon Yield By Run And Channel"
    x-axis ["Bench ch1", "Bench ch11", "Auto ch1", "Auto ch11", "Auto ch3"]
    y-axis "beacons" 0 --> 520
    bar [423, 499, 277, 215, 77]
```

### Action Trace Pattern

```mermaid
flowchart LR
    A1[Bench: AP Scan] --> A2[Beacon Sniffer]
    A2 --> A3[Beacon Sniffer]
    A3 --> A4[Passive CSI Summary]

    B1[Auto: AP Scan] --> B2[Beacon Sniffer]
    B2 --> B3[Beacon Sniffer]
    B3 --> B4[Passive CSI Summary]
    B4 --> B5[Beacon Sniffer]
```

### Window Distribution Comparison

| Run | Channel | Windows | Beacon Sum | Last Window Score |
| --- | ---: | ---: | ---: | ---: |
| `Bench` | 1 | 1 | 423 | 91.27 |
| `Bench` | 11 | 1 | 499 | 98.25 |
| `Auto` | 1 | 1 | 277 | 63.82 |
| `Auto` | 11 | 1 | 215 | 45.45 |
| `Auto` | 3 | 1 | 77 | 17.50 |

The **score** is a per-window usefulness figure produced by the scheduler (beacon volume weighted by
novelty and repetition); it is a derived ranking, not a physical measurement. Compare it only between
windows of the same dwell length — every window above is a 5 s dwell.

### Action Trace Comparison

| Run | Cycle Trace |
| --- | --- |
| `Bench` | `AP Scan -> Beacon Sniffer -> Beacon Sniffer -> Passive CSI Summary` |
| `Auto` | `AP Scan -> Beacon Sniffer -> Beacon Sniffer -> Passive CSI Summary -> Beacon Sniffer` |

---

## 6. What The Retained Evidence Proves — And What It Does Not

**Proves:**

- the system is not a fixed round-robin script — the trace differs between bench and auto
- policy reasons are recorded per cycle, so every selection is auditable after the fact
- passive CSI can be inserted as a periodic action in the middle of a passive discovery loop
- a behaviour-neutral refactor can be verified against a retained trace (session `103`)

**Does not prove:**

- that every bounded auto run will escalate to router sensing or to an allowlisted deauth
- a universally optimal scheduler — the retained samples are far too small for that claim
- that the reward function is final: the retained evidence is still beacon-heavy, so packet counters
  remain a tuning priority rather than a settled input

---

## 7. Key Limits

- **One channel at a time.** Multi-channel simultaneity needs a second radio, which the current
  hardware does not have.
- **Dwell caps stay.** Caps exist for SD wear, thermal limits, and USB stream bandwidth — they are
  operational protections, not authorization controls.
- **Adaptation must stay bounded.** A policy that changes dwell by more than roughly 2× per cycle
  oscillates; a static environment must converge, not thrash.
- **Explainability is a hard requirement.** Any new reward term has to land in `choice_reason`, or the
  scheduler becomes unfalsifiable.

---

## 8. What This Cluster Can Answer

- Why does the system need a scheduler at all?
- What does the current reward function emphasise, and where is it blind?
- How does the system move from discovery into CSI-capable behaviour?
- Why does a benchmark run look different from an auto run on the same hardware?

## 9. What This Cluster Cannot Answer Yet

- a universally optimal channel-selection policy
- full future signal integration after a reward redesign
- guaranteed router escalation inside every short auto run
