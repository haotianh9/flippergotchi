# FlipperGotchi Autonomous Agent — vNext Target Specification

**Status: implementations complete, build verified, hardware smoke-test complete (COM5, 2026-10-18), shipping as FAP version 1.0.** Phases 0, 1, 2, 3, 4,
5 and 6 are in the tree and **build on hardware (COM5)**: the unified agent core, the belief state,
belief-driven passive selection, joint dwell selection, mission budget + autonomous stop, **Phase-1
outcome/health monitoring** (execution `completed/stopped/timeout/error` + observation
`valid/empty/failed`, UART-overflow and parser-error accounting, fault backoff + session exclusion),
the three-mission
outer-mode menu, the **Owned-Link autonomous mission** (Phase 4), the **Protocol-Lab autonomous mission**
(Phase 5, authorization-gated and passive-only), and the **unified v1.0** clean-state/resource-safety
guarantees (Phase 6). The §9.3 over-spend finding is **fixed** (well-sampled cells cap at `QUICK`); the
randomised multi-location A/B is **still open**: a first single-location pilot ran on 2026-11-08
(3 trials/arm, 60 s, +9.00 BSSID/min, CI [+5.33, +13.00]) and is reported as a *pilot signal only*,
not a win, because the protocol needs at least 3 locations **and** the arms had different UART
reliability (baseline dropped 5,573 bytes, adaptive dropped none). The earlier two-run pilot does
**not** show the adaptive policy beating v0.8 on discovery — that remains an open question, not a
completed win. None of Phases 4/5/6 were wired to transmit frames the operator did not
explicitly authorise. §5.6 (two-layer FSM) and §6.2 (`decisions_N.jsonl`) are **design proposals,
not in the tree**; only sections explicitly marked *implemented* describe shipped code.
This document replaces the earlier "parameter optimization" notes with a target contract and a staged
plan. `AUTONOMOUS_AGENT.md` is the frozen **v1.0** scope decision; §2 below is the historical v0.8
baseline snapshot — do not mix the three.

---

## Post-release research order

The [post-release roadmap](docs/sdr_lte_integration_plan.md#97-stage-6--autonomous-cross-protocol-observation-and-scientific-comparison) schedules scientific cross-protocol policy evaluation after portable data integrity and individual measurement services pass. Retain the existing matched multi-location and reliability criteria. M26 provides an engineering stability baseline; policy superiority remains a separate experiment.

## Current evidence and scope update (2026-12-20)

The original v1.0 specification below is retained for context. The
[December scheduler trace](experiments/scheduler_optimization/fresh_trace_2026-12-10.md)
supersedes the early branch-reachability observation: the 30-minute Walk reached
`score-coverage` in 95/107 windows, whereas the old six-window sample reached it in none.
Python replay agreed on only 5/106 comparable next-channel decisions. The long-run
UART reliability gate failed. Neither result establishes a policy advantage.

The policy, eligibility and stopping thresholds remain unchanged pending matched evidence.
Confirmatory multi-site A/B and synthetic UART stress acceptance remain open. Manual SDR
actions are outside the current auto policy; the future resource-aware radio agent is R9 in
[the Radio OS roadmap](docs/sdr_lte_integration_plan.md), not a completed v1.0 feature.

## 1. What This Agent Is

> An autonomous, uncertainty-aware wireless reconnaissance and authorized-assessment agent: it selects
> *what to observe, on which channel, for how long*, maintains an explicit estimate of what it knows and
> does not know, and decides when further measurement is no longer worth its cost.

The load-bearing word is **uncertainty-aware**, not *autonomous*. An agent that loops over commands is
automation. An agent that reports "I saw no EAPOL" without distinguishing *"none occurred"* from *"I was
not looking in a way that could have seen it"* is not assessing anything.

The second load-bearing property is **authorization is not inferred from observation**. Seeing a BSSID
never makes it a valid active target. Mission scope and the owned-target allowlist are inputs from the
user, not conclusions the agent may draw.

### 1.1 Relationship to the host-side workflow

| Layer | What it is | What it is not |
| --- | --- | --- |
| On-device operational agent | decides in the radio environment, unattended, no PC, no cloud | not an LLM host, not a planner that needs a network |
| Host-side development agent (`AGENTS.md`, `analysis/`) | builds, calibrates, evaluates, reports | not part of the product's runtime behaviour |

These must not be conflated in product language. The device agent must remain fully functional with the
PC switched off.

---

## 2. Where v0.8 Actually Stands

> **Historical baseline.** This section is the v0.8 snapshot that motivated the vNext work — the
> action count and the first-match-wins policy below describe v0.8, not the current v1.0 tree.
> The gaps it names are closed in the phases marked *implemented* in §4.4, §5.3, §5.3.1 and §6.1;
> read those for what the code does now.

Measured against the definition above, the v0.8 implementation was a **periodic rule engine with a
channel-level feedback loop**. That is a legitimate foundation, not a failure — but the gaps are
specific and worth naming precisely.

| Component | Present capability | Gap to the target |
| --- | --- | --- |
| `action_registry.c` | 21 actions, transport/risk/prereq metadata | no distinction between *runnable*, *auto-selectable*, *requires per-run approval*, or *changes link state* |
| `auto_policy.c` | first-match-wins over fixed intervals | no joint comparison of `(action, channel, dwell)`; ordering is hand-written, not scored |
| `channel_scheduler.c` | per-channel score, novelty, repeat penalty, exploration | scores channels only; cannot compare "beacon on ch1 for 5 s" against "packet sniffer on ch11 for 3 s" |
| `telemetry_parser.c` | AP / packet / CSI / router signals | no record of *measurement validity*: unmeasured, zero, and failed are not distinguished |
| `auto_policy_note_result()` | `success = !stop_requested` | success means "did not crash", not "learned something" |
| JSONL evidence | telemetry, windows, modules, per-cycle reason | no decision record: chosen action, rejected candidates, predicted vs realised value |

Two consequences follow directly:

1. **The agent cannot learn.** With `success = !stop_requested`, almost every action is "successful", so
   the feedback signal carries no information about whether the action was worth running.
2. **The agent cannot compare.** Because action selection (upper layer) and channel selection (lower
   layer) are separate, no single objective ever evaluates `Beacon Sniffer @ ch1, 5 s` against
   `Packet Sniffer @ ch11, 3 s`.

---

## 3. Missions

Replace "one loop over all actions" with three missions that share one kernel but differ in objective,
permitted actions, and stop condition.

| Mission | Question it answers | Default behaviour | Completion |
| --- | --- | --- | --- |
| **Survey** | What is the local RF environment, and which conclusions are reliable? | passive scan / beacon / packet, conditional CSI, ready router-link actions, and authorization-gated `Active Deauth Trial` | 600 s budget or 60 cycles by default; marginal-value floor only when configured above zero |
| **Owned Link** | Is *my* AP reachable, stable, and how good is the link? | router link, `RSSI_LINK`, ping, router CSI | enough repeated link measurements |
| **Protocol Lab** | How does one specified protocol behaviour occur? | user-specified steps inside a stated scope | specified test done, evidence retained |

`Survey` is the default: no password and no operator-supplied mission target. It is passive/router
observation by default, but Survey **Auto** may additionally select the router-session-gated
`RLink`/`CSIRSum` actions and the standalone `Deauth` action when a validated owned-target trial plan
is ready. The full per-action gates are in
[`docs/agent_action_contract.md`](docs/agent_action_contract.md).

`Protocol Lab` is **never** auto-escalated. Actions that can interrupt a connection (deauth, forced
reconnect) stay out of the Protocol-Lab loop. In Survey Auto, `Active Deauth Trial` is a separate,
bounded action with its own allowlist and duration cap; a high reward signal must never widen that
permission set.

### 3.1 Architecture principle: one core, three definitions

**One Agent Core + three Mission Definitions + one Action Registry** — not three agents.

```
Agent Core
├── shared belief / memory
├── shared planner
├── shared executor
├── shared outcome evaluation + logging
└── Mission Definition
    ├── Survey        (objective, permitted actions, stop condition)
    ├── Owned Link    (objective, permitted actions, stop condition)
    └── Protocol Lab  (objective, permitted actions, approval boundaries)
```

The rejected alternative is three parallel agents (`survey_agent.c`, `link_agent.c`, `pentest_agent.c`)
each with its own state, scheduler, reward and log format. It is faster to start and far more expensive
to integrate. Each Mission may have its own objective function, extra state and experiment rules, but
all share one lifecycle, one belief and one log schema.

Consequence: the Mission enum exists in the code from the start, even while only Survey is
intelligent:

```c
typedef enum {
    MissionSurvey,
    MissionOwnedLink,
    MissionProtocolLab
} FlipperGotchiMissionKind;
```

### 3.2 UI: all three missions visible from the start

Even before `Owned Link` and `Protocol Lab` had autonomous loops, both appeared in the outer-mode menu
so every mode was testable throughout development. Now each has an autonomous launcher as its first
action, with the manual building blocks still selectable alongside it.

Missions are **user-selected, never auto-switched**. Internal action planning is automatic; automatic
transitions between missions are deferred until the single-mission loop is stable, because cross-mission
state handoff is the single largest source of subtle bugs here.

**UI status (implemented, builds on hardware):** the three missions appear in the outer-mode menu —
`Auto` (Survey), `Owned Link`, `Protocol Lab`. Each mission mode's first action is its autonomous
launcher (`AutoAgent`, `OwnedLinkAgent`, `ProtocolLabAgent`); the remaining entries are the manual
building blocks that mission is allowed to use (e.g. Owned Link also lists `Router Link Check` /
`Router Speed Test` / `Router CSI Summary`; Protocol Lab also lists `EAPOL Capture Manual`). The
autonomous loops are reached through those launchers. `ProtocolLabAgent` is gated by an explicit
authorization flag and is passive-only, so it cannot auto-escalate into transmission; `OwnedLinkAgent`
is router-transport-only and never injects frames at third parties. `app->mission.kind` follows the
user's selected mode (never inferred from observation) and is logged in the module metadata.

### 3.3 Action eligibility, not action existence

Every action needs four independent properties. v0.8 collapses several of them into one `transport_kind`
field, which is why passive actions keep being mistaken for active ones.

| Property | Values | Why it is separate |
| --- | --- | --- |
| `transport` | passive / router / active | what it does on the air |
| `transmits_rf` | bool | whether it injects frames at all |
| `changes_link_state` | bool | joining an AP blinds the radio to other channels |
| `authorization` | none / owned-target / per-run approval | what the user must grant |

The registry already encodes `requires_allowlist` and `transport_kind`; the missing pieces are
`changes_link_state` and an explicit approval tier.

---

## 4. Belief State

This is the first genuinely new subsystem. It extends `channel_scheduler`'s existing per-channel counters
rather than replacing them.

### 4.1 Three tiers

| Tier | Horizon | Contents | Storage |
| --- | --- | --- | --- |
| Window | seconds | current action/channel, dwell requested vs actual, counters, validity flags | RAM |
| Session | minutes | per `(action, channel)` rate estimates, uncertainty, last visit, visit count | RAM |
| Prior | across sessions | stable APs, per-channel priors, calibration constants | SD snapshot |

### 4.2 Per-channel, per-action — not per-channel alone

The critical modelling rule: **statistics are keyed by `(action, channel)`, not by channel.**

`Beacon Sniffer` reporting `data_frames = 0` and `Packet Sniffer` reporting `data_frames = 0` are not the
same observation. The first may simply not be an instrument that counts data frames. Collapsing them
teaches the agent a falsehood.

Each cell carries:

| Field | Meaning |
| --- | --- |
| `total_exposure_ms` | effective observation time |
| `visit_count` | confidence and exploration bonus |
| `rate_estimate` / `rate_variance` | activity estimate and its uncertainty |
| `new_entity_rate` | recent discovery rate |
| `rssi_mean` / `rssi_variance` | signal level and spread |
| `capture_health` | complete / partial / truncated / dropped |
| `observation_state` | last outcome: valid / empty / unknown / failed |

### 4.3 Absence of evidence is not evidence of absence

Three states must be represented, never merged into a numeric zero:

- **unmeasured** — this instrument has not looked here;
- **measured empty** — it looked, for this long, and saw nothing;
- **measurement failed** — the observation is not trustworthy (UART drop, parse error, truncated raw).

A `detection_confidence` per cell expresses "if the target were present at typical strength, how likely
would this dwell have seen it?" — the quantity that stops the agent from concluding an AP does not exist
because a 3 s dwell missed it.

### 4.4 Implemented and verified on hardware

`services/agent_belief.{h,c}` exists and runs on the device. Verified against real Flipper
runs (`experiments/flipper_sd/devrun_2026-10-18_*`), not only in simulation:

- **Cells are keyed by (instrument class, channel)**, 7 × 14 = 98 cells. `Beacon Sniffer`,
  `Tracked AP` and `Targeted Beacon Sniffer` share one cell, so their evidence does not
  fragment across three under-sampled keys.
- **Exposure always advances**, even for an `Unknown` or `Failed` run — the radio really did
  spend the time, and hiding that would understate what the agent paid.
- **Three states stay distinct** and are printed in the digest: `measured`, `empty`, `fault`,
  `unmeasured`. A device run with no visible target produced
  `empty: 1, fault: 0, exposure_ms: 15000`, which is the semantic fix working.
- **The rate is not fabricated.** While no per-action event counter is wired, the firmware
  passes `FLIPPERGOTCHI_BELIEF_EVENTS_UNKNOWN` and the rate is deliberately left alone rather
  than driven toward zero.
- **Seeding is on the first event-bearing sample**, not on `visit_count == 1`. Found by the
  Python agreement test: earlier count-only observations made the first real sample fold into
  an EWMA from zero instead of becoming the estimate.

`analysis/belief_model.py` is the reference implementation. It mirrors the C arithmetic
including truncating integer division, which matters because the EWMA takes negative deltas
and Python's `//` floors. `--selftest` pins the semantics; `--replay` re-derives the digest
from a module log and diffs it against what the firmware wrote. Both currently agree on the
retained hardware runs.

**Belief is now used (Phase 3 landed).** `auto_policy_select()` scores passive instruments by
value-per-second using the dwell the agent would actually pick (see §5.3); the survey dwell is
jointly chosen from the three-step ladder (see §5.5) and applied to execution and logged truthfully.
The Python reference agrees with the firmware on real COM5 runs (8/8 cycles including exposure).

### 4.5 Memory budget

Provisional engineering budget, to be confirmed by `sizeof()` and heap measurement, not assumed:

- 14 channel slots, filtered by regulatory configuration;
- per cell: cumulative sums + EWMA only, fixed-point integers;
- AP identity table: fixed capacity (64–128 hashed BSSIDs + timestamps), never a growing string table;
- total new agent state target: **8–12 KB**;
- no raw frames, no CSI matrices, no JSONL history in RAM.

---

## 5. The Decision Problem

### 5.1 Action space

An action is not a name; it is a tuple:

```
a = (mode, channel, dwell, target?)
```

`target` is present only when the mission and the allowlist both permit it.

### 5.2 Objective

Candidates are scored by value per unit time, minus cost:

```
J(a) = ( Ĝ(a) + β·U(a) ) / T̂(a)  −  λ·C(a)
```

- `Ĝ(a)` — expected improvement to the *current mission's* objective (not generic "information");
- `U(a)` — exploration bonus for high-uncertainty, under-sampled cells;
- `T̂(a)` — realistic duration, including the 300 ms channel settle and command setup;
- `C(a)` — storage, energy, UART and log pressure.

Because durations differ per action, this is a **semi-Markov** decision problem; treating it as a
fixed-step MDP is a modelling error worth avoiding from the start.

Only candidates satisfying mission scope, hardware capability, and resource budget enter the comparison.

### 5.3 Implemented: the belief now drives the selection

`auto_policy_select()` no longer falls through to a hardcoded beacon dwell. Its passive
fallback is now `flippergotchi_auto_policy_belief_survey()`, which scores the passive
discovery instruments by **value per unit of real time**:

```
J(a) = value_x100 * 1000 / cost_ms      cost_ms = dwell + 300 ms settle if switching
value_x100 = EWMA reward + 200/(visits+1)
```

Reward, in one documented rule: **discovery dominates and is capped** (a new BSSID is worth
up to 50, and repeats earn nothing), **activity is capped** at 15/s so a frame flood cannot
buy an unbounded lead, and **dwell is charged as real cost** at 2 points per second.
`Failed` and `Unknown` earn nothing.

Verified arithmetic, from a real device run (AP Scan, ch1, 37 events, 37 new BSSIDs, 15 s):
`+50 discovery, +2 activity, −30 dwell = 22`, which is exactly the `best_score_x100` the
firmware reported and the Python model reproduced.

Three deliberate constraints:

- **The candidate set cannot widen.** Only instruments the periodic policy already treated
  as auto-eligible can appear, so this cannot give the agent new permissions — it only
  reorders what it looks at.
- **Intervals stay as a ceiling.** Packet Sniffer still needs its interval to be due, so
  belief selection cannot make it run every cycle.
- **`belief == NULL` is the v0.8 baseline.** That is the control arm for the benchmark, and
  it is what `benchmark_mode` uses.

Attribution rule worth stating: the belief cell is keyed on **the channel the decision was
scored against** (`survey_channel_used`), not on whatever channel turns out to be active
afterwards. The scheduler rotates channels, and attributing to the post-hoc channel would
file evidence under the wrong cell.

#### 5.3.1 Dwell is chosen jointly with the action (implemented, hardware-verified)

Scope: `channel_scheduler` first proposes `survey_channel`; this selector compares candidate actions
on that channel. The implemented search is therefore **action–dwell joint selection on a
scheduler-selected channel**, not a global joint search over every `(action, channel, dwell)`
combination. This layering is deliberate; describing it as full global optimisation would be
inaccurate.

The dwell is part of the candidate, not a fixed property of the action. For each passive
candidate the selector computes

```
dwell_ms   = flippergotchi_belief_dwell_ms(belief, candidate, channel)   # QUICK/STANDARD/DEEP
cost_ms    = dwell_ms + (channel != current_channel ? 300 ms settle : 0)
per_second = value_x100 * 1000 / cost_ms
```

and picks the candidate with the highest value-per-second. `flippergotchi_belief_dwell_ms()`
returns `DEEP` for a never-measured cell or one whose rate is still moving (`spread_x100 >
500`), `STANDARD` for a widening cell (`spread_x100 > 50`), and `QUICK` for a settled cell.
AP Scan and the CSI family keep their hardware-validated durations and are scored on those.

The chosen `dwell_ms` is applied through `dwell_override_ms[]` and reaches both the ESP32
command and the outcome record. On hardware the survey reason reads e.g.
`survey: value 0.20/s ch11 dwell 10000 ms (cost 10000 ms)` and the outcome `dwell_ms` field
matches it exactly (verified `devrun_2026-10-18_154115_Auto`, `devrun_2026-10-18_154922_Auto`).
The belief exposure now uses the true executed dwell too, so the Python replay agrees with the
firmware on every cycle (8/8) including `exposure_ms`.

Each Survey Auto metadata row now also carries `decision_value_x100`,
`decision_runner_up_x100`, `decision_candidate_count`, `decision_channel` and
`decision_runner_up_action`. These explain the comparison among candidates that actually passed the
readiness/allowlist/capability gates; gated-out actions are not scored and are therefore not listed.
Verified on COM5 in `devrun_2026-11-18_213852_Auto` (Beacon on ch1/ch11, selected 0.19/0.20 per
second, single eligible candidate, zero UART drops). A dedicated `decisions_N.jsonl` stream remains
a future design, not shipped.

### 5.4 Mission, budget and autonomous stop

`services/mission_state.{h,c}` carries the `MissionKind` enum from Phase 0 plus the
resource budget, because "is this run over?" is one question asked of one struct.

Stop conditions, evaluated in this order so a hard limit reports itself before a soft one:

| Reason | Trigger |
| --- | --- |
| `operator-stop` | the operator asked to stop |
| `budget-exhausted` | elapsed ≥ wall-clock budget |
| `cycle-limit` | cycles ≥ cycle budget |
| `low-marginal-value` | best cell value below the floor for a sustained streak |

One good observation resets the low-value streak, so the agent is not killed by a
single quiet cycle. Progress is reported as a fraction only when a budget exists:
with no budget it returns 0, meaning "unknown", never "all done".

Defaults: **600 s wall-clock budget, 60 cycles**, value floor off. `0` disables any rule.
They live in `app_config.h` as `#ifndef` overrides, so a shorter run can be built without
editing the source. With the shipped defaults, a Survey run stops on the **budget or cycle
limit**; it does **not** stop merely because marginal information value fell, because
`FLIPPERGOTCHI_AUTO_MARGINAL_FLOOR_X100` is `0` and the low-value rule is skipped.

Verified on hardware with a temporary 45 s override (`devrun_2026-10-18_144354_Auto`):
the agent stopped itself after 4 cycles and recorded
`"mission budget-exhausted stopped after 4 cycle(s), 47135 ms"`, and the Python model
reproduced all four digests. The shipped default was restored afterwards.

Worth noticing in that same log: `best_score_x100` went **22 → 45** when a beacon dwell on
ch11 found 4 new BSSIDs. The reward responds to discovery exactly as the rule says, which
is the first evidence the belief is actually steering anything.

The optional floor has now been calibrated offline on the six retained pilot trials
(`analysis/calibrate_marginal_floor.py`). This is a simulation of the existing stop rule, not a
new hardware result. It found no candidate that passes the conservative screening gate of
≥90% retained discoveries in *every* stopped trial and ≥10% median time saved. A floor of
60 with streak 4 retained at least 98.2% of discoveries but saved only 9.2% median time;
streak 2 saved ~76% but dropped as low as 71.4% coverage. The default therefore stays
off. Report: `experiments/ab_multilocation/ab_2026-11-08_174420_home-desk/marginal_floor_calibration.md`.

The UART health record now also carries `rx_consumed`, `rx_callbacks`, `rx_queue_peak` and
`rx_max_chunk`. They are **build-verified only**; no hardware run has produced them yet, so the
existing audit still lists RX-buffer occupancy as missing evidence until a new capture exists.

### 5.5 Dwell is discrete first

Start with three dwells — **3 s / 5 s / 10 s** for beacon and packet modes — rather than optimising a
continuous 1.5–15 s range. At 300 ms settle, a 3 s dwell already spends ~10 % of its budget on switching;
fine-grained dwell control is unlikely to pay before the coarse choice is validated.

`AP Scan` and CSI keep their hardware-validated durations.

**Implemented and verified on hardware.** `flippergotchi_belief_dwell_ms()` returns `QUICK` /
`STANDARD` / `DEEP` from cell state; the selector folds the chosen dwell into the value-per-second
score (§5.3.1) and the executed dwell is recorded truthfully in the outcome `dwell_ms` field.

A well-sampled cell (`visit_count >= FLIPPERGOTCHI_BELIEF_VISIT_WELL_SAMPLED`, currently 8) is
capped at `QUICK` even when its `spread_x100` is still high. Intrinsic fluctuation after a cell is
understood does not buy more dwell — this is the dwell-ladder fix for the §9.3 over-spend finding.
The Python reference model mirrors it and a unit test pins the transition (DEEP/STANDARD before the
threshold, QUICK at and after it, with spread climbing past 500 the whole time).

### 5.6 Two-layer control (design proposal — not implemented)

The FSM below is a target, not shipped code: `services/mission_state.c` implements the three mission
kinds, resource budget and stop rules, but not the `BOOTSTRAP → … → DONE` planner states.

```
Mission Planner      →  "what is most worth knowing now?"     (slow, explainable FSM)
Selector             →  "with which mode, channel, dwell?"     (fast, scored)
Execute → Evaluate → Update
```

Mission states: `BOOTSTRAP → SURVEY → REFINE → VALIDATE → REPORT → DONE`, with `DEGRADED`, `RECOVER`,
`STOPPED` for faults.

---

## 6. Outcome Model

`success = !stop_requested` must be replaced by three independent outcomes.

| Level | Question | Values |
| --- | --- | --- |
| Execution | did the command run to completion? | `completed`, `stopped`, `timeout`, `error` |
| Observation | is the resulting data usable? | `valid`, `empty`, `unknown`, `failed` |
| Mission | did it advance the current sub-goal? | realised value, prediction error |

Rules:

- **`empty` is not a failure.** A clean dwell that saw nothing is a legitimate result and often the most
  informative one.
- **`unknown` is not success.** If no observation signal is wired for an action, the policy must not
  treat the run as evidence of value.
- **`failed` must not retry forever.** Repeated failure raises the action's interval and eventually
  excludes it for the session.

### 6.1 Implemented in this phase

Concretely, and in the tree now:

- `services/action_outcome.h/.c` — `FlipperGotchiExecutionOutcome` (completed / stopped / timeout /
  error) and `FlipperGotchiObservationOutcome` (unknown / valid / empty / failed), plus
  `flippergotchi_outcome_is_fault()`.
- `auto_policy_note_result()` no longer takes a bool. It raises `fault_count` only for a real fault;
  a clean run — including one that observed nothing — resets the streak, because "saw nothing" is a
  result, not a malfunction. The old boolean `failure_count` is gone.
- The auto loop derives the outcome from per-action state that `start_run()` already resets, and writes
  a `{"type":"outcome"}` record to the module log. Existing `action` records are unchanged.
- `analysis/analyze_flippergotchi.py` parses outcome records and reports valid / empty / fault per
  action, so the distinction is visible in a normal offline report.

**Phase-1 sensors now wired (2026-10-19).** Execution is classified from real transport evidence, not
just `!stop_requested`. A run that received **no UART byte** while not operator-stopped is `timeout`;
a run that **overflowed the RX stream buffer** is `error` (data lost); otherwise it is `completed` (or
`stopped`). Both fault classes set observation `failed`. The UART link counts `rx_bytes` and
`rx_dropped`, the line parser counts malformed structured records (`parser_errors`), and every outcome
record carries a `health` object with those three values. Observation is now derived for the whole
passive/router/EAPOL instrument set (nonzero telemetry events = `valid`, zero = `empty`); only the pure
utility actions remain `unknown`.

**Fault backoff.** `fault_count` is a streak. Each consecutive fault multiplies the action's effective
interval by `fault_streak + 1` (capped at `FLIPPERGOTCHI_AUTO_FAULT_BACKOFF_MAX`), and
`FLIPPERGOTCHI_AUTO_FAULT_EXCLUDE_AFTER` consecutive faults exclude the action for the session — so a
faulting action is never retried forever.

**Hardware status.** On COM5 the `completed`, `stopped`, `valid` and `empty` paths and the `health`
counters are verified on real runs. The **`error` (RX-overflow) branch is now hardware-observed**:
three outcome records in the 2026-11-08 A/B pilot reported `execution:error`,
`observation:failed` with `uart_dropped` of 1374–2182 bytes, all from saturated `Packet Sniffer`
windows on the baseline arm. The `timeout` branch (no UART byte at all) is still only
verified-by-construction — forcing it needs an unresponsive radio.

The old boolean signal is gone entirely: no caller passes `!stop_requested` any more.

### 6.2 Decision record (design proposal — not implemented)

No `decisions_N.jsonl` writer exists in the tree yet. The sketch below is the proposed additive
stream; the existing outcome/module/window/telemetry logs are unchanged.

A new `decisions_N.jsonl`, additive to the existing streams (which stay unchanged for compatibility):

```json
{
  "schema_version": 1,
  "mission": "survey",
  "cycle": 18,
  "belief_version": 3,
  "chosen": { "action": "Packet Sniffer", "channel": 11, "dwell_ms": 5000 },
  "candidates": [
    { "action": "Packet Sniffer", "channel": 11, "dwell_ms": 5000, "score_x100": 61 },
    { "action": "Beacon Sniffer", "channel": 1,  "dwell_ms": 3000, "score_x100": 21 }
  ],
  "predicted_value_x100": 61,
  "execution": "completed",
  "observation": "valid",
  "realized_value_x100": 46,
  "prediction_error_x100": -15,
  "choice_reason": "high activity uncertainty"
}
```

Fixed-point integers throughout. Rejected candidates are recorded too, otherwise the log explains what
the agent chose but never why it rejected the alternative.

---

## 7. Learning Ladder

Do not begin with deep reinforcement learning. The order is deliberate; each rung must be validated before
the next is considered.

| Rung | Method | Why it is here |
| --- | --- | --- |
| 1 | EWMA + greedy | trivially debuggable; establishes that the signal is sane |
| 2 | Discounted UCB | handles non-stationarity; cheap enough for 64 MHz |
| 3 | Thompson sampling | expresses uncertainty over value; still cheap |
| 4 | Bayesian planning / POMDP approximation | only if 2–3 demonstrably plateau |

Discounted UCB is the intended first choice because Wi-Fi environments are non-stationary: an undiscounted
average lets stale data dominate.

**Do not share one UCB mean across action types.** Beacon, packet, CSI and router measurements must be
projected onto the mission's common objective before their values are comparable.

### 7.1 Time scales

| Scale | Updated | Persisted |
| --- | --- | --- |
| T0 — per window | observation stats, cell estimates | RAM |
| T1 — per few windows | action mix, map refresh, refinement trigger | RAM |
| T2 — per session | discount factor, calibration, exploration strength | saved at session end |
| T3 — across sessions | robust priors, model version | SD snapshot, versioned + checksummed |

Snapshots must be versioned with a checksum and a fallback copy; never rewrite the whole table per window.

---

## 8. Valuation Per Mission

Separate the **proxy** the agent optimises from the **truth** used to evaluate it. Conflating them is how
reward hacking starts.

### 8.1 Survey

| Value source | Engineering proxy |
| --- | --- |
| Discovery | new, repeat-confirmed BSSIDs per minute |
| Estimation | reduction in activity-rate error / uncertainty |
| Freshness | re-confirmation of stale cells |
| Coverage | reduction in long-unobserved channels |
| Cost | actual elapsed time, switching, log pressure |

Explicit non-rewards:

- 500 repeated beacons must not keep scoring like a discovery;
- a large count of data frames indicates activity, not automatically new information;
- EAPOL is sparse and valuable **only** when the mission is about connection state and the observation
  could actually change the conclusion;
- CSI variance is not value; it earns weight only if it demonstrably improves a prediction.

### 8.2 Owned Link

Different objective entirely: join success, `GOT_IP`, `RSSI_LINK` distribution, ping RTT/loss,
repeatability across time. `GOT_IP` is *state evidence*, not a performance score. The agent must never
generate traffic merely to raise its own reward.

---

## 9. Benchmark Protocol

Offline replay of old logs **cannot** prove a new policy is better: actions the old policy never chose have
no observed counterfactual. This is the central methodological trap in this project.

### 9.1 Experiments

| ID | Design | Question |
| --- | --- | --- |
| A | Same location, fixed budget (start with 10 min), randomised run order across policies | does the new policy beat v0.8 / round-robin / greedy? |
| B | Move location, or change traffic state | how fast does it re-converge after environmental change? |
| C | Long unattended run | crashes, RAM growth, UART/SD faults, AP-table overflow, battery behaviour |

Policies compared: v0.8 periodic, round-robin, greedy information-rate, discounted UCB.

Randomising run order matters: time-of-day traffic drift will otherwise masquerade as policy improvement.

### 9.2 Metrics

| Metric | What it actually measures |
| --- | --- |
| new repeat-confirmed BSSID / min | discovery efficiency |
| activity-rate prediction error on later windows | environmental modelling |
| calibration error of AP-visibility judgements | whether confidence is trustworthy |
| coverage at equal budget | exploration quality |
| switching + setup share of wall time | scheduling efficiency |
| UART drop rate, truncation, invalid-window share | system robustness |
| unauthorised or over-budget executions | constraint compliance |

Ground truth for "the complete map" does not exist from a single radio. Reference sets must be built from
independent repeated observation, and their own misses acknowledged.

<a name="93-first-controlled-ab-pilot-honest-result-not-yet-a-win"></a>

### 9.3 First controlled A/B pilot results

Two same-location runs at the same ~110 s budget, launched back-to-back on COM5:

| Arm | Cycles | Events | New BSSIDs | dwell ladder used |
| --- | ---: | ---: | ---: | --- |
| Policy (adaptive dwell) | 8 | 816 | 42 | 5 k / 10 k / 15 k |
| Baseline (`Bench`, v0.8 scheduler) | 12 | 683 | 48 | 5 k / 10 k / 15 k |

The adaptive arm found **fewer** new BSSIDs (42 vs 48) and ran **fewer** cycles (8 vs 12). The deeper
dwell (10 s) it chose on fresh cells costs more wall-time per cycle, so in an already-mapped, low-novelty
environment it trades cycles for dwell it does not need. This is the expected failure mode of a
discovery-reward that does not yet discount dwell cost against a saturated map, and it is exactly why
offline replay is insufficient: the policy is *working as specified* yet does not yet beat the
baseline on the discovery metric.

**Two concrete consequences:**
- The dwell ladder over-spends on already-known cells. A well-sampled cell whose beacon count merely
  fluctuates keeps `spread_x100 > 500` and was re-scored `DEEP`; a high `visit_count` should pull it back
  to `QUICK`. **Fixed in `flippergotchi_belief_dwell_ms()`** (`FLIPPERGOTCHI_BELIEF_VISIT_WELL_SAMPLED = 8`):
  any cell at/above that visit count caps at `QUICK` regardless of spread. Verified by the Python
  reference model and a unit test; the C mirror is unchanged in logic. A live 120 s COM5 run still
  explores (one visit per channel), so it correctly stays `DEEP` on fresh cells — the QUICK path only
  triggers on a saturated belief, which a short run does not build.
- The comparison is a single pilot at one location/time. The spec demands randomised run order across
  locations before any "beats baseline" claim. A **first single-location pilot ran on 2026-11-08**
  (3 trials per arm, 60 s, +9.00 BSSID/min, 95% CI [+5.33, +13.00]); the analyzer reports it as a
  *pilot signal only, 1/3 locations*, so the discovery-win question remains open.
- The arms are **not reliability-matched**: all 3 baseline trials had UART drops (1,374–2,182 bytes
  each; 5,573 total) while all 3 adaptive trials had zero. The analyzer now records this as
  `reliability.confounded = true` and appends *UART reliability confounded* to the verdict. The
  positive CI therefore cannot separate better information selection from avoiding RX overflow;
  both may be real improvements, but they are different mechanisms and need a matched transport
  rerun.
- `analysis/audit_uart_health.py` reconstructs per-cycle deltas from the retained logs. It attributes
  every first drop in the three baseline trials to the **Packet Sniffer** cycle (9.7–10.3 kB/s,
  1,374–2,182 bytes), with no drops in adaptive trials. The committed report
  `experiments/ab_multilocation/uart_health_audit.md` also lists what the logs cannot prove:
  burst timing, sequence gaps, RX-buffer occupancy, SD rate and host-stream state.
- The analyzer now also reports a paired within-location cluster bootstrap. On this pilot the paired
  difference is also +9.00 BSSID/min (3 pairs, cluster CI [+6.00, +12.00]) — still one location and
  still reliability-confounded, so the verdict is unchanged.

Reporting rule applied: the dwell fix is implemented and verified to *execute* correctly; it is **not**
claimed to improve discovery, because the randomised multi-location A/B that would prove it has not been
run with reliability-matched arms.

**Harness now in place (2026-10-19):** `tools/run_ab_trials.py` runs a balanced, seeded-randomised arm
order (`Auto` = adaptive, `Bench` = v0.8 baseline) at a fixed wall-clock budget; it writes a manifest
per location. `analysis/analyze_ab_trials.py` pools the outcome records, reports new BSSIDs/min with a
bootstrap 95% CI, and **refuses to claim a win below 3 trials per arm or fewer than 3 locations**
(n=1 is "insufficient data"; a positive CI at one location is "pilot signal only"). Manifests store
`run_dir` relative to the bundle (`run_dir_style: bundle-relative`), and the analyzer accepts
`--data-root` when captures are moved. Runbook: `experiments/ab_multilocation/README.md`.
**First bundle: `ab_2026-11-08_174420_home-desk`**
(6/6 trials succeeded, verdict *pilot signal only — not a discovery win (UART reliability
confounded)*). Two more locations with matched UART reliability are still needed before any win
claim. `tests/test_analysis.py` pins the location gate, confound wording and replay behaviour in CI.

---

## 10. Roadmap

| Phase | Deliverable | Gate (must all hold, not "feels done") | Status |
| --- | --- | --- | --- |
| **0** | Unified Agent Core: one Mission API, shared belief/planner/outcome/budget, executor constraints | three missions share the interface; action authorization is independent of the algorithm; every run is correctly classified as valid / empty / fault | **done** — `MissionKind` enum, shared outcome/belief/mission state, the three-mission outer-mode menu (each with an autonomous launcher plus its manual building blocks), and the JSONL `mission` field are all in code and build on hardware |
| **1** | Reliable outcomes + health monitoring | can distinguish clean-empty, failed, timed-out, dropped and operator-stopped; no infinite retry on a faulting action | **done (implementation)** — execution (`completed/stopped/timeout/error`) + observation (`valid/empty/unknown/failed`); `timeout` = no UART response, `error` = RX overflow; `health{rx_bytes,uart_dropped,rx_consumed,rx_callbacks,rx_queue_peak,rx_max_chunk,parser_errors}` in every outcome record; fault backoff stretches the interval and excludes after 5 consecutive faults. Hardware (COM5): completed/stopped/valid/empty + health counters verified; `error`/RX-overflow branch hardware-observed 2026-11-08 (3 outcome records, uart_dropped 1374–2182); `timeout` branch still verified-by-construction |
| **2** | Compact belief state + offline calibration | Python reference model reconstructs state from JSONL; C and Python agree on headline statistics | **done** — agreement verified on retained device logs, including novelty and score |
| **3** | Autonomous Survey (v0.9) | runs with no PC, updates its policy from real feedback, stops on its own, and has completed a controlled comparison against v0.8 | **done (pilot)** — belief-driven selection, action–dwell joint selection on a scheduler-selected channel, budget + autonomous stop all run on hardware and are verified; controlled A/B pilot done (see §9.3). The pilot does **not yet** show the adaptive policy beating v0.8 on discovery in a saturated environment, and the arms were not UART-reliability-matched, so policy tuning and a matched rerun remain open |
| **4** | Owned-Link mission | runs standalone; handles connect failure, channel occupation and radio recovery | **done** — `OwnedLinkAgent` launches `flippergotchi_owned_link_worker`: a router-transport-only loop that connects, maintains the owner's link, and pulls router CSI on a cadence. Connect failures back off and stop after `FLIPPERGOTCHI_OWNED_LINK_MAX_CONNECT_FAILS` attempts; capability re-probe and reconnect happen every cycle, giving radio recovery. Cannot widen permissions (router transport only). **Hardware smoke-test done (COM5, 2026-10-18):** connected to the owner profile router `[withheld SSID]` (got IP, maintained via `RSSI_LINK`), exercised a disconnect→re-probe→reconnect cycle, and never transmitted toward third parties (`raw_frame_bytes=0`, no `scanall`/deauth) |
| **5** | Protocol-Lab mission | precondition checks, authorization, execution record and evidence verification form a closed loop | **done** — `ProtocolLabAgent` launches `flippergotchi_protocol_lab_worker`: a *passive-only* closed loop (no transmission). Gated by `requires_allowlist` AND an explicit `protocol_lab_authorized` flag (set only by a deliberate manual EAPOL capture in-session, or `protocol_lab_authorized=1` in config). Each cycle records an execution/evidence audit row and verifies the handshake (`observed_eapol >= 2`). Deauth stays a separate manual action and is never reached from this loop, so it cannot auto-escalate. **Hardware smoke-test done (COM5, 2026-10-18):** (1) with no authorization the loop refused and stopped (`start→protocol-lab-blocked→stop`, `raw_frame_bytes=0`, no `scanall`/deauth); (2) with `protocol_lab_authorized=1` written to `active_targets.txt` it ran the passive sniffer (`sniffpmkid -serial -l -c 6`), captured 24 raw bytes and wrote the `"Protocol Lab (Auto)"` audit row (`eapol-missed`, `handshake=no authorized=yes`); the test config was then deleted and PLab re-blocked, confirming the gate re-arms |
| **6** | Unified v1.0 | switching missions leaves no stale state; long unattended runs show no serious resource fault | **done** — every `start_run` resets belief/policy/mission/capabilities/router-link/raw-frame/window state, so switching missions cannot leak stale state. The shared budget + cycle + low-value stop (`mission_should_stop`) is applied to all three missions, including the new loops. No new long-lived allocations; logs are opened in `start_run` and closed on stop. **Hardware smoke-test done (COM5, 2026-10-18):** Survey/Auto regression ran clean (ESP32 handshake `CSI,WIFI_SESSION,LINK_RSSI,RAW_CSI`, survey `scanall` then `stopscan`); the three missions share the same launch/config path (`action=OLink`/`PLab`/`Auto` resolved case-insensitively) with no stale-state or crash observed across sequential runs |

Phase 2 need not wait for Survey to be statistically optimal. The gate is *stable shared interfaces and a
reliable closed loop*; policy performance keeps iterating afterwards.

### 10.1 Version definitions

- **v0.9 — Adaptive Survey Agent**: offline, belief-carrying, jointly selects action/dwell for the
  scheduler-selected channel, updates from realised value, respects budget, stops on its own, and is
  comparable against v0.8. It does **not** perform a global `(action, channel, dwell)` search.
- **v1.0 — Mission-Driven Autonomous Agent**: adds Owned-Link, long-term memory, mission completion
  judgement, fault recovery, confidence reporting, and stable long unattended runs.

### 10.2 Non-goals for this stage

Continuous full raw PCAP, 5 GHz, multi-node sync, GPS mapping, cloud services, on-device LLM, on-device
neural training, unattended ESP32 reflashing. None of these is the current bottleneck.

---

## 11. Open Questions

Three hypotheses, all testable on the current hardware:

- **H1** — Adaptive allocation beats fixed-period scanning at equal time budget, measured by map accuracy,
  not by packet count.
- **H2** — Jointly choosing the *observation mode* and the channel is worth more than tuning dwell on a
  fixed mode.
- **H3** — Expensive observations (CSI, router join, raw capture) are only worth their cost when they
  demonstrably improve a mission judgement.

Configuration rule: Python-side copies of shipped scheduler constants live only in
`analysis/reward_config.py`; `analysis/replay_scheduler.py` and
`analysis/calibrate_scheduler.py` import from there. `tools/check_reward_parity.py`
fails the build if those numbers drift from `app_config.h` / `channel_scheduler.c`.
The superseded v1 yield/novelty table stays in the same module under an explicit
`LEGACY_V1_` prefix and is never used to tune current firmware.

Reporting rule: never write a planned feature as implemented, and never write a reward increase as an
information-gain increase.

---

## Appendix A — v0.8 Baseline Values

Retained for comparison; these are the values the v0.9 policy must beat, not targets.

**Fixed auto intervals (cycles)**

| Action | Interval |
| --- | ---: |
| Passive CSI Summary | 4 |
| Packet Sniffer | 5 |
| Router Link Check | 6 |
| Router CSI Summary | 8 |
| Targeted Beacon Sniffer | 12 |
| Active Deauth | 20 |

**Per-action dwell (ms)**

| Action | Dwell | Cap |
| --- | ---: | ---: |
| AP Scan | 15 000 | — |
| Beacon Sniffer / Packet Sniffer | 5 000 | — |
| Tracked AP | 15 000 | — |
| Targeted Beacon Sniffer | 15 000 | 20 000 |
| EAPOL Capture Manual | 15 000 | 30 000 |
| EAPOL Capture Deauth Lab | 8 000 | 30 000 |
| Active Deauth | 1 000 | 10 000 |
| Router Link Check | 15 000 | — |
| Router Speed Test | 25 000 | — |
| Passive CSI Summary | 15 000 | — |
| Passive CSI Raw | 10 000 | — |
| Router CSI Summary | 15 000 | — |

Channel settle: 300 ms. UART: 115200 baud, 2048-byte RX buffer, 256-byte worker chunks.
