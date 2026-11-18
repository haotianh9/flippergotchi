# Agent Action Contract (authoritative)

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
`Help`), raw-CSI / external-receiver actions, and `EAPOL Capture Deauth Lab`
(an evidence workflow that must be started deliberately). They remain manually
available where `manual_allowed` is true.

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
