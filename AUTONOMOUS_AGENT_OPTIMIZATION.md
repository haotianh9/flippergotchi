# Autonomous Agent — Parameter Optimization Design

**Objective: maximize the rate of information gain about the local Wi-Fi environment.**

Not "more packets". Packet count is a proxy that rewards sitting on the busiest channel. The real
target is reducing uncertainty about the environment: which APs exist, who is associated to whom,
what the traffic and physical-layer behaviour looks like over time, and what security-relevant
events occur.

This document (a) states the objective formally, (b) identifies every parameter that should become
adaptive, (c) defines the time scales, and (d) gives a phased plan. It is grounded in the retained
`windows/*.jsonl` data.

---

## 1. Where we are today: everything is a compile-time constant

| Parameter | Current | File |
|---|---|---|
| per-action dwell | 3 000 – 25 000 ms (fixed per action) | `app_config.h` |
| auto intervals | CSI 4, packet 5, router-link 6, router-CSI 8, validation 12, deauth 20 (cycles) | `app_config.h` |
| channel dwell | fixed `5 000 ms` | `channel_scheduler.c` |
| score weights | yield `100/100/60/40/100/150/20`, novelty `225/100/25`, rssi `×0.5` | `channel_scheduler.c` |
| exploration bonus | `150 − 10·spent_s`, capped at 15 s | `channel_scheduler.c` |
| penalties | recent `100`, repeat `10/s`, fcs `5/s` | `channel_scheduler.c` |
| channel set | discovered at runtime | `channel_scheduler.c` |

Nothing adapts at runtime, and nothing persists across sessions. Every boot re-learns from zero.

## 2. What the retained data says (45 windows)

| ch | n | mean dwell | mgmt/s | data/s | uniq/s | **yield/s** | novelty/s |
|---|---|---|---|---|---|---|---|
| 1 | 7 | 6 s | 189.8 | 105.3 | 15.7 | 224 | 0.0 |
| **11** | 7 | 8 s | **369.0** | **131.9** | 14.6 | **366** | 1.1 |
| 6 | 27 | 20 s | 138.8 | 15.9 | 2.9 | 101 | 0.2 |
| 3 | 1 | 5 s | 0.0 | 0.0 | 0.0 | 10 | 0.5 |
| 0 | 3 | 8 s | 0.9 | 0.9 | 0.0 | 0 | 0.0 |

Findings that drive the design:

1. **Information rate is highly channel-dependent.** ch 11 yields 3.6× ch 6 and 366× ch 0 *per second*.
   A fixed 5 s dwell spends the same budget on a dead channel as on a rich one.
2. **The reward is high-variance** — mean 153, stdev 166 per window. High variance is exactly where
   adaptive allocation beats a static schedule.
3. **Novelty saturates almost immediately** — only **3/45** windows had any novelty. The novelty term
   (weights 225/100/25, the largest in the score) is effectively dead after the first pass.
4. **Events are rare and valuable** — EAPOL appears in only **4/45** windows, yet carries the highest
   yield weight (150). Rare ⇒ high surprise ⇒ high information.
5. **New-in-session is almost never positive** (2/45) — discovery of *new* entities is a small,
   front-loaded part of the budget.
6. ch 6 has the longest dwell (20 s) and the lowest data rate — the schedule is currently inverted
   relative to information.

**Conclusion: the current fixed schedule is measurably suboptimal.** Most of the budget goes to
channels and actions that are no longer producing information.

---

## 3. The objective, formally

Maximize expected information gain per unit time:

```
maximize   E[ Σ_t  ΔI(t) ] / Σ_t Δt      subject to: dwell ≤ caps, allowlist, SD budget
```

Decompose `ΔI` into four independently measurable terms:

| Term | Meaning | Computable proxy |
|---|---|---|
| `ΔI_discovery` | entropy reduction over the *set* of entities | `log2(N_new_entities + 1)` |
| `ΔI_estimation` | precision gained on continuous estimates (RSSI, CSI baseline, activity rate) | `Σ_e (1/σ²_after − 1/σ²_before)` |
| `ΔI_coverage` | uncertainty about *known but unobserved* entities | `−log2(1 − covered_fraction)` |
| `ΔI_event` | surprise of rare events (EAPOL, PMKID, deauth, association) | `−log2 p(event)` |

Cost is the dwell time (plus SD writes and thermal load).

**Why this is tractable:** the marginal value of extra dwell on a channel is **submodular** —
the first seconds on a channel reveal the most; later seconds reveal progressively less. Submodular
maximization under a time budget is well approximated by a **greedy / index policy**, which is what
we already have the shape of. The fix is to make the *reward estimate* and the *budget allocation*
adaptive instead of constant.

### Chosen default objective
A weighted mix, with the weights configurable per deployment:

```
U = 1.0·ΔI_discovery + 0.6·ΔI_estimation + 0.5·ΔI_coverage + 1.5·ΔI_event − λ·Δt
```

The `ΔI_event` weight is deliberately the highest (rare ⇒ informative). The current code already
reflects this instinct (EAPOL weight 150 vs data 100) but does not exploit it — it never *seeks*
events.

---

## 4. Time scales — the core of the question

Four nested loops, deliberately separated because the underlying processes have different
correlation times.

| Scale | Horizon | What adapts | Mechanism | Rate |
|---|---|---|---|---|
| **T0** | one dwell window (1–15 s) | channel + dwell length | greedy on current estimate | per window |
| **T1** | one auto cycle (~30–60 s) | which action runs next | index / priority policy | per cycle |
| **T2** | one session (10 min – hours) | interval schedule, score weights, dwell bounds | EMA of marginal gain | per session |
| **T3** | across sessions (days) | priors, baselines, per-channel/hour models | persisted table, slow learning | per boot |

Rationale: the **channel is volatile** (traffic bursts, clients roaming) so T0 must react in seconds.
The **environment structure is stable** (which APs exist, which channels are busy) so T3 should learn
slowly and persist. Mixing them — e.g. a single long-term average driving the channel choice — is the
main design error to avoid.

**Do not optimize at one scale only.** A fast-only policy thrashes; a slow-only policy ignores bursts.

---

## 5. Parameters to make adaptive (concrete)

| Parameter | Today | Proposed | Driver |
|---|---|---|---|
| per-channel dwell | fixed 5 s | 1.5 – 15 s, `∝ sqrt(estimated variance)` | T0 |
| channel selection | greedy on fixed weights | **UCB1**: `mean_info_rate + c·sqrt(ln N / n_c)` | T0 |
| novelty weights (225/100/25) | fixed, dominant | decay after first pass; renormalize per session | T2 |
| yield weights | hand-tuned | renormalize so `Σw = 1`; keep EAPOL highest | T2 |
| rssi weight (×0.5) | fixed | raise only while RSSI σ is large | T1/T2 |
| auto intervals (4/5/6/8/12/20) | fixed | `interval_a ∝ 1/marginal_gain_a` (EMA) | T2 |
| exploration bonus | `150−10·spent_s` | UCB bonus on *normalized* reward | T0 |
| recent / repeat penalties | fixed 100 / 10·s⁻¹ | keep (anti-thrash), make dwell-relative | T0 |
| active-action gating | allowlist + interval | **+ marginal-value gate** (skip if no new info) | T1 |
| channel set | discovered | unchanged — discovery is the point | — |
| event hunting | none | add a rare-event mode: revisit channels with historical EAPOL | T2/T3 |

### New: event-hunting allocation
Because EAPOL/PMKID occurred on specific channels in the retained data, the agent should keep a
per-channel **event prior** and periodically revisit high-prior channels even when their raw traffic
rate is low. This is the single highest-value addition: it converts a passive counter into a
searcher.

---

## 6. Algorithms

**T0 — channel + dwell.** UCB1 over channels with reward = information per second:
```
reward_c = ΔI_c / dwell_c          (normalized to [0,1] over observed range)
select  c* = argmax_c [ mean(reward_c) + c0·sqrt(ln N / n_c) ]
dwell_c*  = clamp( base · sqrt(var_c) / mean(reward_c), 1500, 15000 )
```
`c0 ≈ 0.5` initially; tune from data. This alone should recover most of the gap, since it stops
spending 5 s on ch 0/3 and spends longer where the reward is high.

**T1 — action index.** Each action has (expected info per run, cost). Use an index policy
(Whittle-style) with priority aging so no action starves. Simpler fallback: EMA of marginal gain per
action, `priority_a = gain_a / cost_a`, with a starvation timer.

**T2 — interval adaptation.** After each session:
```
gain_a ← (1−β)·gain_a + β·(info_a / cost_a)        β ≈ 0.2
interval_a ← clamp( round( k / max(gain_a, ε) ), 2, 64 )   cycles
```
Renormalize score weights so the terms are comparable across sessions.

**T3 — persistence.** Persist a table keyed by `(BSSID, channel, hour-of-day)`:
`{seen_count, mean_rssi, activity_rate, event_rate, last_seen}`. Warm-start T0/T1/T2 priors from it.
Update with β ≈ 0.05 (slow).

---

## 7. Guardrails (must not regress)

- dwell caps stay (SD wear, thermal, USB stream bandwidth)
- active actions still require the owned-target allowlist
- passwords still redacted on every path
- **bound the adaptation rate** (e.g. dwell may change at most 2× per cycle) to prevent oscillation
- every decision must stay explainable — `choice_reason` is already logged; extend it with the
  estimate and the exploration term
- if the environment is static, the policy must converge (not thrash) — verify by re-running a
  captured dataset

---

## 8. Measurement changes needed

The `windows` JSONL already carries the score breakdown, which is most of what is needed. Add:

| Field | Why |
|---|---|
| `info_rate_x100` | the normalized reward actually used by the policy |
| `exploration_x100` already exists | keep, but log the UCB term separately |
| `new_entities` (APs + clients) | direct `ΔI_discovery` |
| `dwell_target_ms` vs `dwell_actual_ms` | detect the scheduler not meeting its own plan |
| session summary: new BSSIDs, new clients, coverage %, event count | `ΔI` per session for T2/T3 |

---

## 9. Phased plan

**Phase 1 — offline calibration (no firmware change).** ← *started*
Fit the reward model from retained `windows/*.jsonl`: per-channel info-rate distributions, marginal
gain vs dwell length, event priors. Produces the initial `c0`, dwell bounds and weight
renormalization. Tooling: `analysis/` (new `calibrate_scheduler.py`).

**Phase 2 — runtime-adaptive T0.** Make dwell and channel selection adaptive behind a
`FLIPPERGOTCHI_SCHEDULER_ADAPTIVE` flag; keep compile-time values as the fallback defaults. Log the
new fields. Validate by replaying a captured dataset and comparing cumulative `ΔI`.

**Phase 3 — T2 interval adaptation.** EMA-driven intervals, weight renormalization per session.

**Phase 4 — T3 persistence + event hunting.** SD-backed prior table; revisit high-event-prior
channels; warm start.

---

## 10. Why this ordering

Phase 1 is pure offline analysis on data we already have, so it de-risks the reward model before any
firmware change. Phase 2 is the highest-leverage change (it fixes the inverted channel allocation seen
in §2). Phases 3–4 add the slow timescales, which only pay off over many sessions. Event hunting
(Phase 4) is last because it depends on the priors accumulated in Phase 3.
