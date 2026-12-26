# Evidence: single source, three layers

Raw hardware captures belong in the local working copy at gitignored evidence paths, or in a protected local archive, never in the public Git tree. Publication cleanup must not destroy the maintainer's original local evidence.
A pre-publication audit found previously tracked experiment and teaching logs and private agent notes; ignore rules alone did not remove tracked files. The first cleanup removes those raw log copies from the current tree, but their old Git objects remain until history is cleaned. See [publication privacy review](publication_privacy.md). `run_info.json` files still reference those captures, so a clone can
read the manifest but cannot re-run analysis until the raw data is restored.
This is expected; it is not a broken commit.

## Layer 1 — canonical raw experiments

- Location: `experiments/`, one unique `devrun_*` / `ab_*` run ID per capture,
  including nested validation bundles such as
  `experiments/walk_survey/live_validation_YYYY-MM-DD/devrun_*`.
- The run's `run_info.json` is the manifest: artifact names, port, timing, and
  (where present) SHA-256 checksums.
- Raw `.log`, `.ndjson`, `.jsonl`, `.pcap`, `.pcapng`, `.csv` and partial-transfer
  `.part` files are ignored at **any** depth under `experiments/`. The broader
  `experiments/**/*.log` and `experiments/**/*.ndjson` rules exist specifically so
  nested hardware-validation bundles cannot be staged by accident.
- Keep `run_info.json`, sanitized `reports/*.json` and `reports/*.md`, and the
  validation summary in Git. Lesson material should reference the run ID, not
  copy whole telemetry logs. Synthetic fixtures under `tests/fixtures/` remain
  explicitly unignored.
- Sensitive captures (real SSIDs, client MACs, EAPOL, Wi-Fi profiles), raw `start_debug.txt`, exported `active_targets.txt` and `router_speed_test.txt` stay in a controlled local store outside tracked Git history. They may remain at their original gitignored paths in the local checkout. Ignore rules apply across all data tracks. Manifests may refer to those withheld raw inputs; a retained manifest or summary is not the original capture.

### Physical-layer evidence and firmware provenance

Treat raw SDR IQ captures as sensitive raw evidence, not as redistributable fixtures. Retain raw
data outside Git by default; review any derived spectrum/power summaries for sensitive metadata
before committing. Existing sanitized Phase 1/2 reports remain evidence, not a substitute for raw
capture availability. Record backend, target chip, firmware and dependency commits, SDK version,
build artifact hash, transport, run ID and observed error counters when available. Missing
provenance or unavailable raw data must be reported rather than silently treated as verified.

## Layer 2 — redistributable minimal dataset

- Location: `tests/fixtures/minimal_run/`.
- Synthetic, credential-free, deterministic. Regenerate with
  `python tools/make_test_fixture.py`.
- Includes module/telemetry/window JSONL, a small 802.11 PCAP, a log, and a
  `run_info.json` with checksums. This is what CI and fresh clones use.

## Layer 3 — teaching material

- Location: `learning/notes/`, `learning/study_guides/`.
- Keep narrative, derived charts, and worked sheets. Reference Layer 1 run IDs
  or Layer 2 fixtures instead of duplicating full logs.

## Integrity check

```powershell
python tools/verify_evidence_manifest.py                     # tracked fixture
python tools/verify_evidence_manifest.py <path/to/devrun_*>  # a real run
```

The verifier reports absent-but-gitignored artifacts separately from checksum
failures, so "not on this machine" is never confused with "corrupted evidence".

Historical duplicated raw teaching logs are withheld from the public tree. Retain originals in an access-controlled local archive and preserve derived, reviewed scientific summaries; old path literals refer to private evidence, not downloadable public files. The documented synthetic known-answer fixture is distinct from real captured credentials.

## Local originals and public derivatives

The local checkout keeps full original measurements, device-local configuration exports, and private learning notes. Keep existing ignored raw experiment paths so local analyses and historical manifests continue to work. Put unredacted report variants, personal notes, and recovered historical files under the ignored root `private/` (for example `private/reports/`, `private/notes/`, `private/recovered/`). Do not overwrite the tracked, reviewed public report with the private original. Do not reactivate an obsolete saved credential when recovering evidence; rotate any credential previously committed and keep its historical copy encrypted and restricted. Before pulling cleanup commits or rewriting history, use the [local preservation procedure](publication_privacy.md#local-preservation-before-sync-or-history-rewrite) and verify an independent protected backup. `.gitignore` alone does not protect a previously tracked file from deletion by a pull.
