# Lesson 16 Data Bundle

## Accepted Known-Profile Validation Evidence

- `authorized_profile_validation_2026-06-08/`
  - source:
    - `experiments/flipper_sd/devrun_2026-06-08_205719_RLink`
  - key files:
    - `session_7.log`
    - `module_7.jsonl`
    - `start_debug.txt`
    - `run_info.json`
  - key result:
    - the saved selected profile for `<redacted-target>` really associates
    - the raw log includes a real IP address and gateway

## Additional Accepted Router-Session Evidence

- `router_link_primary_2026-06-17/`
- `router_speed_20a_primary_2026-06-17/`
- `router_speed_20b_primary_2026-06-17/`

These retained bundles are useful because they now show the richer v0.8 router-session path as
successful current-hardware evidence:

- `FGCAP`
- `GOT_IP`
- `RSSI_LINK`
- `link_ping`
- retained UDP `speed_test`
- matching receiver confirmation in the `20B` support bundle

## Lesson 16 Teaching Point

Known-profile data is different from passive-only data because it can produce:

- router-session state
- IP/gateway evidence
- `RSSI_LINK`
- `link_ping`
- retained throughput evidence

Passive-only data cannot produce those artifacts.

## Important Boundary

This Lesson 16 bundle is an `authorized validation` bundle, not a `packet decoding` bundle.

Missing lesson artifacts:

- decrypted Wi-Fi payload results
- canonical raw `EAPOL` decode results
- canonical protected/encrypted data-frame decode results

## Hardware Readiness Of The Missing Pieces

| Missing Piece | Current Hardware? | Note |
| --- | --- | --- |
| successful join validation | yes | already captured in the accepted bundle |
| raw bounded packet `.pcap` | yes | already captured in Lesson 17 evidence |
| raw `EAPOL` exemplar | should still be attempted on current hardware | not yet present in the accepted lesson set |
| raw protected/encrypted frame exemplar | should still be attempted on current hardware | not yet present in the accepted lesson set |
| stable decode-grade lesson artifact | not yet demonstrated on the Flipper lesson path | may require a stronger capture/export path if current retries still fail |
## Shared Evidence

These bundles are retained once in `learning/evidence/` and referenced by several
lessons, so this lesson does not carry its own copy:

- [`authorized_profile_validation_2026-06-08`](../../../evidence/authorized_profile_validation_2026-06-08/) — used by Lesson 16, Lesson 18
- [`router_link_primary_2026-06-17`](../../../evidence/router_link_primary_2026-06-17/) — used by Lesson 16, Lesson 18, Lesson 20
- [`router_speed_20a_primary_2026-06-17`](../../../evidence/router_speed_20a_primary_2026-06-17/) — used by Lesson 16, Lesson 20
- [`router_speed_20b_primary_2026-06-17`](../../../evidence/router_speed_20b_primary_2026-06-17/) — used by Lesson 16, Lesson 18, Lesson 20
