# Flipper SD Experiment Data

This folder keeps the Flipper-path data artifacts.

## Top-Level Layout

- `devrun_2026-05-23_*`
  - the historical retained Flipper-path sample set used by the May 23 validation snapshot
- `devrun_2026-06-08_*`
  - the retained current-hardware validation set (router link/speed, active scan, packet,
    deauth lab, TrackAP, raw capture)
- `devrun_2026-10-17_101533_Auto`
  - first real-hardware run of the v0.8 app after the refactor that removed the
    `auto_allowed` field and the compile-time gating flags
  - 22.4 s Auto Agent cycle: `AP Scan` -> `Beacon Sniffer` -> `Beacon Sniffer`
  - ESP32 API v2, all four capabilities
  - retained as `module_103.jsonl` / `session_103.jsonl` / `windows_58.jsonl`
  - curated copy lives in `learning/lesson_notes/lesson_08_scheduler_policy/data/auto_v08_refactor_2026-10-17/`
- `supplemental/`
  - extra teaching or debugging runs that are useful, but not part of the main retained validation baseline
- `validation_snapshot_2026-05-23.md`
  - the historical baseline map from validated actions to retained sample runs

## Current Cleanup Rule

Keep the top level focused on the validated retained action set.

Use `supplemental/` for:

- lesson-specific fresh teaching captures
- rejected launch attempts
- extra comparison runs that are useful for study but not part of the canonical retained validation set

Curated lesson-oriented study copies are now stored beside the corresponding lesson note under:

- `learning/lesson_notes/lesson_XX_topic/data/`

That is now the preferred place for accepted teaching bundles such as:

- manual reconnect EAPOL evidence
- lesson-tail router-link datasets
- lesson-specific copied support bundles

## Current Supplemental Content

- lesson-specific supplemental teaching data now uses the same numbering rule as the lesson docs:
  - `lesson_XX_topic`

- `supplemental/lesson_01_ap_inventory/accepted/`
  - fresh structured AP inventory capture used by Lesson 1
- `supplemental/lesson_01_ap_inventory/rejected/`
  - unsuccessful or superseded `TrackAP`/`APScan` lesson attempts kept only for traceability
- `supplemental/refresh_2026-05-25/accepted/`
  - fresh passive-CSI refresh that produced valid structured teaching evidence
- `supplemental/refresh_2026-05-25/rejected/`
  - fresh Beacon / Packet / Router-Link attempts that launched but did not produce valid
    structured outputs
