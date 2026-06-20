# Auto Agent Data Summary

This note is the compact bridge between the current retained evidence and the next `Auto Agent`
design pass.

Use it with:

- `docs/flippergotchi_validation_matrix.md`
- `docs/current_hardware_development_guide.md`
- `docs/flippergotchi_architecture.md`
- `docs/lesson_notes/`

## Purpose

The question for auto-agent design is no longer "what could we someday observe?" It is:

- what signals are already retained on the normal Flipper path
- which lesson bundles are already strong enough to train design intuition
- which signals are stable enough to score actions
- which important gaps still block a stronger policy

## Current Retained Signal Families

These signal families already exist in retained current-hardware evidence:

- passive AP inventory
  - `SSID`
  - `BSSID`
  - `channel`
  - coarse `RSSI`
- passive dwell/window sensing
  - `beacons`
  - `probes`
  - `mgmt_frames`
  - `ctrl_frames`
  - `data_frames`
  - `eapol`
  - `fcs_fail_reported`
  - `unique_transmitter_count`
  - `unique_receiver_count`
  - `rssi_mean`
  - `rssi_min`
  - `rssi_max`
- scheduler-facing derived yield
  - beacon-heavy channel evidence
  - packet activity yield
  - repeated-window comparisons
- CSI summary
  - passive summary
  - router summary
- router-session link evidence
  - `GOT_IP`
  - `gateway`
  - `RSSI_LINK`
  - `LINK_PING`
  - UDP throughput telemetry
- bounded raw-ish packet retention
  - retained `.pcap` samples on the Flipper path
  - packet-summary and retained-byte comparison evidence

## Canonical Lesson-Backed Evidence

These lesson families are already useful as design input for auto-agent work:

### Passive map and coarse discovery

- `Lesson 01`
  - accepted AP inventory baseline
  - accepted structured teaching AP scan supplement
- `Lesson 02`
  - accepted beacon dwell evidence
- `Lesson 03`
  - accepted AP-scan vs beacon comparison

Why it matters for auto agent:

- channel occupancy and AP novelty are already observable
- passive coarse map and dwell-yield evidence are both available

### Packet yield and client evidence

- `Lesson 04`
  - accepted packet-family window baseline
- `Lesson 05`
  - accepted passive station/client-hint evidence
- `Lesson 19`
  - accepted repeatability bundle with five valid repeated packet runs

Why it matters for auto agent:

- `mgmt_frames` and `data_frames` are already more useful than plain AP count alone
- passive client evidence is real but sparse, so reward terms based on `eapol` or `data_frames`
  must tolerate many zero windows

### RSSI and observability

- `Lesson 06`
  - accepted cross-action RSSI interpretation
- analyzer outputs already summarize:
  - passive RSSI
  - packet yields
  - CSI summary
  - `RSSI_LINK`
  - ping
  - throughput

Why it matters for auto agent:

- strongest single AP RSSI is not enough
- RSSI only becomes meaningful when paired with yield and action type

### CSI

- `Lesson 07`
  - accepted passive/router CSI lesson bundles
- `Lesson 10`
  - accepted router CSI summary path
  - router raw is still smoke/engineering evidence

Why it matters for auto agent:

- CSI is already available as an evidence family
- but summary-first policy features are more realistic than raw CSI policy features

### Scheduler and baseline auto loop

- `Lesson 08`
  - accepted scheduler benchmark baseline
  - accepted bounded auto-policy baseline

Why it matters for auto agent:

- we already have one real passive-first planner loop
- we can compare future policy changes against a retained baseline instead of designing from zero

### Router-session and link-performance evidence

- `Lesson 09`
  - accepted router-link check
- `Lesson 20A`
  - accepted no-PC link path with `GOT_IP + LINK_PING + RSSI_LINK`
- `Lesson 20B`
  - accepted receiver-assisted UDP throughput run

Why it matters for auto agent:

- router escalation can already be evaluated against real retained joined-link outcomes
- the agent can eventually compare passive estimates with owned-link validation results

### Active and semi-active lesson tail

- `Lesson 11`
  - accepted passive `Active Validation` baseline
- `Lesson 12`
  - accepted bounded owned-lab `Active Deauth` baseline
- `Lesson 13`
  - accepted manual reconnect EAPOL evidence

Why it matters for auto agent:

- passive validation and active lab actions are already separated cleanly
- the future policy can keep them in different safety/risk bands

## Current Action Status For Policy Design

Actions with accepted retained evidence today:

- `AP Scan`
- `Beacon Sniffer`
- `Packet Sniffer`
- `Tracked AP`
- `Scheduler Benchmark`
- `Auto Agent`
- `Passive CSI Summary`
- `Router Link Check`
- `Router Speed Test 20A`
- `Router Speed Test 20B`
- `Router CSI Summary`
- `Active Validation`
- `Active Deauth`
- `EAPOL Capture Manual`

Actions implemented but still weaker as policy-training evidence:

- `Active Scan`
- `Directed Active Scan`
- `Passive CSI Raw`
- `Router CSI Raw`
- `EAPOL Capture Deauth Lab`

## What The Auto Agent Can Already Score

These are the strongest current-hardware candidate inputs for the next scoring pass:

- channel-level passive value
  - AP count
  - beacon yield
  - packet yield
  - unique transmitter count
  - recent novelty
- action-specific observability
  - passive RSSI spread
  - whether packet evidence is sparse or dense
  - whether CSI summary exists for that context
- joined-link value
  - `RSSI_LINK`
  - ping RTT
  - ping loss
  - UDP throughput
- action cost / risk
  - `transport_kind`
  - `risk_level`
  - `requires_profile`
  - `requires_router_session`
  - `requires_allowlist`

## What Is Still Missing Before A Stronger Auto Agent

These are the most important gaps:

1. `Lesson 15` still lacks an accepted retained run with real `FGSCAN RESULT`.
2. Packet reward is still underused compared with beacon-heavy behavior.
3. `EAPOL Capture Deauth Lab` still lacks a clean accepted standalone retained bundle.
4. Raw-ish retained exemplars are still missing:
   - canonical raw `EAPOL` frame-byte sample
   - canonical protected/encrypted data-frame sample
5. `Lesson 20` needs more repeated joined-link runs if we want policy to learn robust passive-to-link
   escalation heuristics.

## Best Immediate Auto-Agent Design Direction

The most realistic next design pass is:

1. keep the current passive-first policy skeleton
2. strengthen reward/input use of:
   - `beacons`
   - `mgmt_frames`
   - `data_frames`
   - `eapol`
   - `unique_transmitter_count`
   - passive `rssi_mean/range`
3. treat CSI as a summary-side supporting feature, not a raw primary feature
4. treat router-session actions as escalation actions with explicit prerequisites
5. keep active lab actions out of default auto loops unless there is a very explicit opt-in policy

## Minimum Useful Policy State Vector

If we want a simple first serious auto-agent revision, a practical state vector is:

- current action kind
- current channel
- recent beacon yield
- recent packet yield
- recent `data_frames`
- recent `eapol`
- recent unique transmitter count
- recent passive `rssi_mean`
- recent passive `rssi_spread`
- whether passive CSI summary is available
- whether a known profile is selected
- whether router session is available
- latest `RSSI_LINK`
- latest ping RTT/loss
- latest throughput result

## Recommended First Policy Questions

These are the best design questions to answer next:

- when should the agent prefer `Packet Sniffer` over `Beacon Sniffer`?
- when should passive RSSI be trusted, and when should yield dominate?
- when should the agent escalate from passive sensing to `Router Link Check`?
- when should the agent run `Router Speed Test 20A` instead of `20B`?
- how often should passive CSI summary be sampled relative to packet/beacon windows?
- how should zero-`EAPOL` windows be handled without making EAPOL-based reward useless?

## Honest Boundary

The auto agent can already be redesigned around retained passive yield, CSI summary, and joined-link
measurements.

It should not yet be redesigned around:

- raw CSI modeling
- raw packet-byte content interpretation
- active-scan discovery reward
- deauth-assisted closed-loop evidence

Those paths exist in code or partial evidence, but they are not yet the strongest retained design
foundation.
