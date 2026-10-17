# Lesson 19 Data Bundle

## Curated Local Bundles

- `repeatability_2026-06-08_220552_v07_flat/`
  - local curated copy of the canonical same-location repeatability bundle,
    flattened one level (each run holds its own session files) so paths stay
    inside the Windows path-length limit
  - `repeatability_manifest.json`
  - `repeatability_summary.json`
  - `run_01` ... `run_06`, each containing:
    - `logs/session_NN.log`
    - `modules/module_NN.jsonl`
    - `telemetry/session_NN.jsonl`
    - `windows/windows_NN.jsonl`
    - `start_debug.txt`
    - `run_info.json` (kept, with `source_run` recording the original run)
  - five valid packet-window runs used: `run_02` - `run_06`
  - `run_01` has an empty window file and is diagnostic only

- `trackap_support_2026-06-08/`
  - local curated copy of the supporting `TrackAP` comparison run
  - `flippergotchi/logs/session_36.log`
  - `flippergotchi/modules/module_36.jsonl`

## Experiment Store Sources

The canonical bundles also remain in the experiment store:

- `experiments/flipper_sd/supplemental/lesson_19/repeatability_2026-06-08_220552_same_location_v07`
- `experiments/flipper_sd/devrun_2026-06-08_221235_TrackAP`

## Current Lesson Point

The current retained data already proves:

- same-location packet runs vary a lot
- packet-family summary is real and repeatable enough for study
- `TrackAP` provides a different, complementary view
