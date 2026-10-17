# Shared Evidence Store

Bundles that several lessons reference are retained **once** here instead of being
copied into every lesson. A lesson that needs one points at it from its
`data/README.md` under *Shared Evidence*; anything used by a single lesson stays
local to that lesson under `learning/lesson_notes/<lesson>/data/`.

| Bundle | Files | Referenced by |
|---|---:|---|
| [`authorized_profile_validation_2026-06-08`](authorized_profile_validation_2026-06-08/) | 5 | Lesson 16, Lesson 18 |
| [`auto_primary`](auto_primary/) | 6 | Lesson 00, Lesson 08 |
| [`bench_support`](bench_support/) | 1 |  |
| [`manual_reconnect_primary_2026-06-17`](manual_reconnect_primary_2026-06-17/) | 8 | Lesson 13, Lesson 18 |
| [`packet_primary`](packet_primary/) | 5 | Lesson 04, Lesson 05, Lesson 13 |
| [`router_link_primary`](router_link_primary/) | 4 | Lesson 09, Lesson 13 |
| [`router_link_primary_2026-06-17`](router_link_primary_2026-06-17/) | 5 | Lesson 16, Lesson 18, Lesson 20 |
| [`router_speed_20a_primary_2026-06-17`](router_speed_20a_primary_2026-06-17/) | 5 | Lesson 16, Lesson 20 |
| [`router_speed_20b_primary_2026-06-17`](router_speed_20b_primary_2026-06-17/) | 6 | Lesson 16, Lesson 18, Lesson 20 |
| [`structured_teaching_apscan`](structured_teaching_apscan/) | 5 | Lesson 01, Lesson 03 |
| [`validated_apscan_baseline`](validated_apscan_baseline/) | 5 | Lesson 01, Lesson 03, Lesson 06 |

Provenance: every bundle is a copy of a real Flipper run from the experiment store
(`experiments/flipper_sd/`). Check each lesson's `data/README.md` for the original
run it was curated from.