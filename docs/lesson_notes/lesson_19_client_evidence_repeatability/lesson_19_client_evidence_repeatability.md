# Lesson 19 Note - Client Evidence Repeatability

## Status

- `current-hardware retained experiment lesson`
- `five valid repeatability packet windows captured`
- `TrackAP comparison captured`

Lesson 19 turns the client-evidence idea from Lesson 5 into a real repeated experiment.

## Theory Focus

- packet evidence is sparse
- repeated short dwells can still produce very different counts
- packet-family activity and relationship hints are related, but not identical

## Current-Hardware Retained Bundle

Repeatability bundle:

- `experiments/flipper_sd/supplemental/lesson_19/repeatability_2026-06-08_220552_same_location_v07`

Valid packet-window runs from that bundle:

- `run_02`
- `run_03`
- `run_04`
- `run_05`
- `run_06`

TrackAP comparison:

- `experiments/flipper_sd/devrun_2026-06-08_221235_TrackAP`

## Repeatability Summary

Current five valid packet windows:

| Run | Channel | Probes | Mgmt | Data | EAPOL | Unique TX | Unique RX | Score x100 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `run_02` | 1 | 10 | 618 | 362 | 0 | 46 | 22 | 15378 |
| `run_03` | 11 | 10 | 947 | 477 | 0 | 70 | 33 | 21766 |
| `run_04` | 1 | 10 | 1228 | 747 | 0 | 76 | 40 | 30590 |
| `run_05` | 11 | 10 | 1474 | 841 | 0 | 77 | 44 | 35442 |
| `run_06` | 11 | 10 | 2077 | 1139 | 0 | 82 | 48 | 48674 |

## What The Data Already Shows

- counts are not stable from run to run
- channels 1 and 11 both appear, but later windows on 11 became much denser
- no `EAPOL` was observed in these five valid windows
- packet-family counts and diversity can grow sharply between repeated runs in the same place

This is exactly the lesson point:

- one short passive packet run is not a complete client census

## TrackAP Comparison

The comparison run:

- `experiments/flipper_sd/devrun_2026-06-08_221235_TrackAP`

adds:

- passive AP presence
- relationship-hint lines such as `ap -> sta`

So Lesson 19 now has both:

- repeated packet-family windows
- a same-session comparison artifact from `TrackAP`

## Data Status

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_19_client_evidence_repeatability/data/`

## Suggested Reading Order

1. `docs/lesson_notes/lesson_05_station_passive_observation/lesson_5_station_passive_observation.md`
2. `docs/lesson_notes/lesson_19_client_evidence_repeatability/data/README.md`
3. this note
4. `docs/lesson_notes/lesson_19_client_evidence_repeatability/lesson_19_client_evidence_repeatability_worked_sheet.md`

## What This Lesson Can Answer

- how much packet-summary variability appears across repeated runs
- how `TrackAP` complements repeated packet windows

## Worked Study Sheet

- `docs/lesson_notes/lesson_19_client_evidence_repeatability/lesson_19_client_evidence_repeatability_worked_sheet.md`
