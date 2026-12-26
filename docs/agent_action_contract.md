# Agent Action Contract (authoritative)

**Release boundary:** this document describes the existing development action catalog, not authorization of those actions in the future public build. The revised public alpha must remain passive by default and may admit qualified normal low-power Wi-Fi/BLE lab tasks through explicit bounded permission only. Public auto/survey cannot initiate TX, and legacy intrusive actions are excluded from public admission. The [low-power TX contract](low_power_radio_tx.md) defines the prospective power, gate and lifecycle requirements; the current source behavior below is not proof of those requirements.

`firmware/flipper_app/services/action_registry.c` is the single source of truth.
Do not infer permission from a menu label or an action's English name. Four
independent questions describe an action:

| Question | Registry field |
|---|---|
| Where does it appear in the UI? | `manual_allowed`, `opens_profiles`, `opens_logs` |
| Does it transmit RF? | `transport_kind` via `flippergotchi_action_transport_transmits_rf()` |
| Does it need an owned allowlisted target? | `requires_allowlist` |
| May Survey Auto select it? | `auto_eligible` |

`risk_level` is a UI/safety band, not a permission. An action can be `Active`
transport yet not require an allowlist when it is an undirected broadcast
(`Active Scan`); a named-target action such as `Directed Active Scan` does
require one. The old phrase "all Active actions require allowlist" was wrong.

## Mission contracts

| Mission | Autonomous scope | Default stop |
|---|---|---|
| **Survey** | Operator picks no mission target or password. Survey Auto may select any of the eight `auto_eligible` actions below, including `RLink`/`CSIRSum` when a router session already exists and `Deauth` only when a validated owned-target trial plan is ready. | 600 s budget or 60 cycles. The marginal-value floor is **off by default** (`MARGINAL_FLOOR_X100 = 0`); it only applies when explicitly configured above zero. |
| **Walk Survey** | Implemented; long-run reliability and confirmatory A/B remain open. Outer mode sets `passive_only = true`; the policy rejects every non-passive transport before registry/profile/session/allowlist checks. Router actions and `Deauth` cannot be selected even if their descriptors are otherwise ready. | Operator-controlled walk duration with MARK events; see [`walk_survey.md`](walk_survey.md). |
| **Owned Link** | Router-transport-only loop launched by `OwnedLinkAgent`; it connects to the owner's selected profile AP and never injects toward third parties. `Deauth` is not auto-eligible here. | Shared budget/cycle limits plus owned-link completion rules. |
| **Protocol Lab** | Passive-only, authorization-gated loop launched by `ProtocolLabAgent`. No transmission, no deauth, and no auto-escalation. | Shared budget/cycle limits plus the specified passive evidence check. |

The mission kind comes from the operator's outer-mode selection; it is never
inferred from what an action observed. Authorization is never inferred from
observation either: seeing a BSSID does not create a valid active target.

### Selection granularity

`channel_scheduler` first proposes `survey_channel`; the belief selector then
compares actions on that channel and chooses `action + dwell` jointly. The
current architecture therefore implements **action–dwell joint selection on a
scheduler-selected channel**, not a global search over all
`(action, channel, dwell)` combinations.

## Survey Auto eligible actions

These are exactly the descriptors with `auto_eligible = true`:

| Action (short name) | RF | Allowlist | Extra gate before selection |
|---|---|---|---|
| `APScan` | passive | no | bootstrap when no channel candidates |
| `Beacon` | passive | no | scheduler value/second |
| `Packet` | passive | no | interval gate |
| `TgtBeacon` | passive | no | configured/fallback target channel |
| `CSIPSum` | passive | no | CSI capability |
| `RLink` | router | no | selected profile **and existing WiFi session** |
| `CSIRSum` | router | no | profile, existing session, CSI capability |
| `Deauth` | active | **yes** | validated owned-target allowlist, bounded dwell, interval gate |

`Active Deauth Trial` (`Deauth`) is deliberately a **standalone Survey Auto
action**, as required by the current product decision. Its allowlist check,
duration cap and separate logging are the boundary; it is never reached from
the Owned-Link or Protocol-Lab mission loops. Benchmark mode skips it.

## Not auto-eligible

All other descriptors have `auto_eligible = false`: mission launchers
(`OwnedLinkAgent`, `ProtocolLabAgent`), utility rows (`Profiles`, `Logs`,
`Help`), raw-CSI / external-receiver actions, the Phase 2 manual SDR actions
(`SDR Spectrum`, `SDR Power`, `SDR IQ Snapshot`), and `EAPOL Capture Deauth Lab`
(an evidence workflow that must be started deliberately). They remain manually
available where `manual_allowed` is true. SDR actions additionally require the
`FGCAP ... SDR:1` bridge probe before their worker sends `fgsdr` commands.

The SDR outer mode maps to Survey context but is manual-only; it does not add policy-eligible
actions or introduce a fourth mission. For implementation versus acceptance status see the
[validation matrix](flippergotchi_validation_matrix.md).

## Runtime feedback contract

Success is never inferred from `!stop_requested`. Each run produces a
`FlipperGotchiActionOutcome` with separate `execution`
(`completed/stopped/timeout/error`) and `observation`
(`valid/empty/unknown/failed`) fields. Only faults increment
`fault_count` and trigger backoff; a clean empty observation does not.

`requires_router_session` means "a session must already exist before this action
starts". The selector checks it through `context.router_session_ready`; the
mission layer owns connect/reconnect. This makes the flag's meaning identical
for manual and auto execution.

## Decision explanation record

Every Survey Auto `type:action` metadata row now carries:

- `decision_value_x100` — value/second of the selected candidate;
- `decision_runner_up_x100` — value/second of the best **other eligible** candidate;
- `decision_candidate_count` — candidates remaining after readiness/allowlist/capability gates;
- `decision_channel` — the channel the scores were computed against;
- `decision_runner_up_action` — short name of that runner-up (same as the winner when only one
  candidate was eligible).

These fields explain *what the policy compared*, not unobserved counterfactuals: a candidate that
was gated out by an interval, capability or allowlist is not scored and is therefore absent.
Verified on COM5 in `experiments/flipper_sd/devrun_2026-11-18_213852_Auto`: Beacon decisions on
ch1/ch11 recorded selected values 0.19/0.20 per second with one eligible candidate and zero UART
drops.
