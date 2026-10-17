# Lesson Data Manifest

Every cluster note in `learning/notes/` and the retained evidence packs that back it.
This file is counted from the files actually on disk, so it cannot drift from the data.

Structure per cluster:

```
cN_<short_name>/
  <note>.md                    the merged cluster note
  data/
    <topic>/README.md          provenance + what the data proves
    <topic>/<bundle>/          curated copy of a real run
```

Data bundles are curated copies of real Flipper runs. The unedited originals stay in the experiment
store (`experiments/flipper_sd/`); each `data/<topic>/README.md` records which store run a bundle came
from. Packs several clusters use are kept once in `learning/evidence/` and referenced, not copied.

Names are deliberately short: the deepest retained path is 215 characters absolute (125 relative), so
the tree stays inside the Windows path limit without needing `core.longpaths`.

## Cluster Index

| Cluster | Note | Topic packs | Bundles | Files |
|---|---|---|---:|---:|
| 1 — RF & Packet Discovery | `c1_rf_discovery/rf_discovery.md` | 10 | 20 | 121 |
| 2 — Owned Link & Security Audit | `c2_owned_link/owned_link.md` | 4 | 4 | 16 |
| 3 — Scheduler & Automation | `c3_scheduler/scheduler.md` | 1 | 2 | 13 |
| **Total** | | **15** | **26** | **150** |

## Cluster 1 — RF & Packet Discovery

Topic order inside the note is the reading order: evidence source → inventory → frames → signal
(coarse, then fine) → clients → trust → artifacts → limits.

| # | Topic pack | Former lessons | Bundles | Files |
|---:|---|---|---:|---:|
| 1 | `system_logs` | 0 | 1 | 5 |
| 2 | `ap_discovery` | 1, 2, 3, 11, 15 | 6 | 24 |
| 3 | `frame_basics` | 4 | 1 | 6 |
| 4 | `rssi` | 6 | 0 | 1 |
| 5 | `csi` | 7, 10 | 5 | 19 |
| 6 | `station_obs` | 5 | 1 | 3 |
| 7 | `repeatability` | 19 | 2 | 42 |
| 8 | `wireshark` | 14 | 2 | 4 |
| 9 | `raw_80211` | 17 | 1 | 12 |

`rssi` carries no bundle of its own: its evidence is the shared validated AP-scan baseline under
`learning/evidence/validated_apscan_baseline/`, so the pack holds only its README.

`tgt_beacon` is documented inside `ap_discovery` (Topic 2) rather than as its own topic, because
`Targeted Beacon Sniffer` is a channel-locked variant of `Beacon Sniffer`, not a separate family.

## Cluster 2 — Owned Link & Security Audit

| # | Topic pack | Former lessons | Bundles | Files |
|---:|---|---|---:|---:|
| 1 | `router_link` | 9, 20 | 2 | 5 |
| 2 | `deauth_lab` | 12 | 1 | 5 |
| 3 | `eapol` | 13 | 1 | 3 |
| 4 | `handshake_audit` | 21 | 0 | 3 |

`handshake_audit` carries no real capture by design: the only committed artifact is a synthetic
known-answer fixture (`selfcheck.hc22000`), so the tool is verifiable without exposing a real network
secret.

## Cluster 3 — Scheduler & Automation

| # | Topic pack | Former lessons | Bundles | Files |
|---:|---|---|---:|---:|
| 1 | `scheduler` | 8 | 2 | 13 |

The bounded auto-policy run this cluster reasons about lives in the shared evidence store as
`learning/evidence/auto_primary/` and is referenced rather than copied.

## Shared Evidence

`learning/evidence/` holds bundles referenced by more than one cluster. They are not counted above,
because they are stored once:

| Bundle | Used by |
|---|---|
| `validated_apscan_baseline` | Cluster 1 (AP discovery, RSSI) |
| `structured_teaching_apscan` | Cluster 1 (AP discovery) |
| `packet_primary` | Cluster 1 (frame basics, raw 802.11 boundary) |
| `auto_primary` | Cluster 3 (scheduler) |
| `router_link_primary`, `router_link_primary_2026-06-17` | Cluster 2 (router link) |
| `router_speed_20a_primary_2026-06-17`, `router_speed_20b_primary_2026-06-17` | Cluster 2 (router link performance) |
| `authorized_profile_validation_2026-06-08`, `manual_reconnect_primary_2026-06-17` | Cluster 2 (EAPOL reconnect) |
