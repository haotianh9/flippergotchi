# Targeted Beacon Sniffer — Data Pack

This bundle corresponds to the **Targeted Beacon Sniffer** topic in
`../rf_and_packet_discovery.md` (Topic 2, *AP Discovery*). It was previously
documented as "Active Validation" under the *Owned Link & Security Audit* cluster;
it is the same passive `sniffbeacon` dwell, channel-locked to a configured owned/target AP.

Contents:

- `targeted_beacon_sniffer_primary/`
  - the retained fixed-channel passive run (was `active_validation_primary`)

Key semantic note:

- `Targeted Beacon Sniffer` is the lesson name, but the retained on-air workflow is:
  - `channel -s <n>` (lock to the target's channel)
  - `sniffbeacon` (same passive transport as `Beacon Sniffer`)
- It does **not** inject frames and requires no allowlist — it is a channel-locked
  variant of `Beacon Sniffer`, not a separate active action.

Open these first:

- `targeted_beacon_sniffer_primary/flippergotchi/modules/module_80.jsonl`
- `targeted_beacon_sniffer_primary/flippergotchi/logs/session_86.log`
- `targeted_beacon_sniffer_primary/flippergotchi/telemetry/session_86.jsonl`
