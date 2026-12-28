# Flipper SD Experiment Data

This folder keeps the Flipper-path data artifacts.

## Capture Index

[CAPTURES.md](CAPTURES.md) lists every `raw_frames/*.pcap` with its frame count, EAPOL-Key count and
mode-22000 records. Only **one** of the 25 captures carries a complete handshake — check there first
before hunting for evidence.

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
  - curated copy lives in `learning/notes/c3_scheduler/data/scheduler/v08_2026-10-17/`
- `devrun_2026-10-18_*`, `devrun_2026-10-19_*`
  - the v1.0 hardware smoke-test set (2026-10-18) and the full v1.0 re-validation set (2026-10-19,
    5 runs, all PASS): Survey/Auto regression, Protocol-Lab gate blocked-then-authorized, Owned Link
    router-transport-only, and the post-revert re-arm check. Recorded in
    the private local agent archive (2026-10-19).
- `supplemental/`
  - extra teaching or debugging runs that are useful, but not part of the main retained validation baseline
- `validation_snapshot_2026-05-23.md`
  - the historical baseline map from validated actions to retained sample runs

## Current Cleanup Rule

Keep the top level focused on the validated retained action set.

> **Accumulation note (2026-10-19):** there are now 123 `devrun_*` directories at the top level.
> They are retained hardware evidence, not scratch output — **do not bulk-delete them**. When the
> index grows unwieldy, archive an old date range (tar/zip) rather than removing it.

Use `supplemental/` for:

- lesson-specific fresh teaching captures
- rejected launch attempts
- extra comparison runs that are useful for study but not part of the canonical retained validation set

Curated lesson-oriented study copies are now stored beside the corresponding lesson note under:

- `learning/notes/<cluster>/data/<topic>/`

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
