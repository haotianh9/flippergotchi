# Lesson 18 Data Bundle

## Current-Hardware Evidence

Known-profile validation:

- `authorized_profile_validation_2026-06-08/`
  - source:
    - `experiments/flipper_sd/devrun_2026-06-08_205719_RLink`

Manual reconnect EAPOL evidence:

- `manual_reconnect_primary_2026-06-17/`
  - retained bounded raw `.pcap`
  - retained `EAPOL` summary and raw-frame support

Supporting passive packet evidence:

- `experiments/flipper_sd/devrun_2026-06-08_215129_Packet`
- `experiments/flipper_sd/devrun_2026-06-08_221029_Packet`
- `experiments/flipper_sd/devrun_2026-06-08_224621_Packet`
  - bounded retained raw-frame `.pcap`
  - current retained summary:
    - no raw `EAPOL` exemplar yet
    - no protected/encrypted data-frame exemplar yet

Supporting accepted authorized-link measurements:

- `router_link_primary_2026-06-17/`
- `router_speed_20b_primary_2026-06-17/`
  - successful gateway ping
  - successful retained UDP `speed_test`
  - receiver confirmation in the copied bundle

## Lesson 18 Teaching Point

The current artifacts already let you compare:

- passive packet evidence
- reconnect-related `EAPOL` evidence
- known-profile validation
- active link measurements

That is the important current-hardware security lesson.
## Shared Evidence

These bundles are retained once in `learning/evidence/` and referenced by several
lessons, so this lesson does not carry its own copy:

- [`authorized_profile_validation_2026-06-08`](../../../evidence/authorized_profile_validation_2026-06-08/) — used by Lesson 16, Lesson 18
- [`manual_reconnect_primary_2026-06-17`](../../../evidence/manual_reconnect_primary_2026-06-17/) — used by Lesson 13, Lesson 18
- [`router_link_primary_2026-06-17`](../../../evidence/router_link_primary_2026-06-17/) — used by Lesson 16, Lesson 18, Lesson 20
- [`router_speed_20b_primary_2026-06-17`](../../../evidence/router_speed_20b_primary_2026-06-17/) — used by Lesson 16, Lesson 18, Lesson 20
