# Evidence: single source, three layers

A fresh clone of this repository contains **no hardware JSONL/PCAP/CSV captures**:
`.gitignore` excludes them because they can contain real BSSIDs/SSIDs and large
raw frames. `run_info.json` files still reference those captures, so a clone can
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
- Sensitive captures (real SSIDs, client MACs, EAPOL, Wi-Fi profiles) stay in a
  controlled store outside the repo. `experiments/**/flippergotchi/wifi_profiles*.txt`
  is always ignored.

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

Known historical duplication between `experiments/` and `learning/` is
intentional teaching evidence and is referenced by exact path in the lesson
notes; do not bulk-delete it. Consolidate future lessons by reference.
