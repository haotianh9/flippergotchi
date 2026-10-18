# Shared Evidence Store

Bundles that several topics reference are retained **once** here instead of being copied into every
topic. A topic that needs one points at it from its `data/README.md` under *Shared Evidence*; anything
used by a single topic stays local under `learning/notes/<cluster>/data/<topic>/`.

| Bundle | Files | Referenced by |
|---|---:|---|
| [`authorized_profile_validation_2026-06-08`](authorized_profile_validation_2026-06-08/) | 5 | — (see note below) |
| [`auto_primary`](auto_primary/) | 6 | C1 system logs; C3 scheduler |
| [`manual_reconnect_primary_2026-06-17`](manual_reconnect_primary_2026-06-17/) | 8 | C2 EAPOL; **also holds the real 4-way handshake** (`raw_frames/session_25.pcap`, AP `<redacted-target>`) |
| [`packet_primary`](packet_primary/) | 5 | C1 frame basics; C1 station observation; C2 EAPOL |
| [`router_link_primary`](router_link_primary/) | 4 | C2 EAPOL |
| [`router_link_primary_2026-06-17`](router_link_primary_2026-06-17/) | 5 | C2 router link |
| [`router_speed_20a_primary_2026-06-17`](router_speed_20a_primary_2026-06-17/) | 5 | C2 router link |
| [`router_speed_20b_primary_2026-06-17`](router_speed_20b_primary_2026-06-17/) | 6 | C2 router link |
| [`structured_teaching_apscan`](structured_teaching_apscan/) | 5 | C1 AP discovery |
| [`validated_apscan_baseline`](validated_apscan_baseline/) | 5 | C1 AP discovery; C1 RSSI |

`C1` = `c1_rf_discovery`, `C2` = `c2_owned_link`, `C3` = `c3_scheduler`. Former lesson numbers were
retired when the notes were merged into those three clusters, so this table names the cluster topic
instead.

**File counts include untracked captures.** `*.pcap`, `*.jsonl` and `*.csv` are gitignored, so a bundle
can hold more files on disk than git knows about. The counts above are filesystem counts, which is why
a clone may show fewer files than this table.

**Note on `authorized_profile_validation_2026-06-08`:** it backed the two boundary notes that no longer
exist as separate documents (formerly Lessons 16 and 18). It is kept as provenance rather than deleted,
but no current topic cites it — the boundary argument it supported now lives in the Scope sections of
Clusters 1 and 2.

Provenance: every bundle is a copy of a real Flipper run from the experiment store
(`experiments/flipper_sd/`). Check each topic's `data/README.md` for the original run it was curated
from.
