# Publication Privacy, Metadata, and Git-History Audit (RC6)

**Status (2026-12-31): RC6 LIVE MULTI-BRANCH HISTORY REWRITE & REMOTE PURGE COMPLETED (account-level credential rotation confirmation and GitHub Support unreachable-object purge remain outside Git).** On `2026-12-31`, following explicit owner approval, the live multi-branch `git-filter-repo` history cleanup, force-push of `master`, `develop`, and `v1.0.0-alpha.1`, remote purge of pre-rewrite GitHub Actions runs/artifacts/caches, local workspace object purge, and `v1.0.0-alpha.1` GitHub Release resynchronization all completed with **`0` effective sensitive leaks** across live remote history, exact bit-for-bit `^{tree}` parity, preserved `master -> develop` merge lineage, and **6/6 GREEN CI** on all three rewritten canonical refs (§1.3).

> **RC6 LIVE EXECUTION SUMMARY & REMAINING OUTSIDE-GIT OWNER ACTIONS (2026-12-31)**
>
> - **COMPLETED — Live multi-branch Git history rewrite & remote purge (`2026-12-31`):**
>   1. **Pre-rewrite offline backups verified:** Created and verified `C:\fg\backups\flippergotchi_pre_live_rewrite_2026-12-31.bundle` (`7,776,957 B`, `8` refs, SHA-256 `622781d1a96e5f96419c350e594809efbbd783fc8e5dd039fb10d5268553080f`, `git bundle verify` okay), verified `C:\fg\backups\flippergotchi_local_originals_ede834f_2026-12-28.zip` (`152,682,477 B`, SHA-256 `5d26f079...`) and `C:\fg\backups\fix_conenctor_raw_2026-12-29\` (`29` files, `4,338,091 B`), and snapshotted `private/` (`590` files, `4,810,289 B`) to `C:\fg\backups\private_snapshot_2026-12-31\` (§1.3).
>   2. **Live multi-branch rewrite & push (`master`, `develop`, `v1.0.0-alpha.1`):** Rewrote `319` commits into **`291`** non-empty commits (`3,021` reachable blobs; first changed commit `4fa3e70b1931f5fd4b69efd391a6f3a025f8631d`) in `C:\fg\rc6_live_rewrite_mirror\mirror.git` and force-pushed all three canonical refs (`master` `b23763d` → **`016a1a4f05b7`**, `develop` `dfa5870` → **`58e9bcd10b7c`**, annotated tag `v1.0.0-alpha.1` `d7bd3c5`/`f4cd524` → **`43624470a937`** / **`635c5d658b3b`**). Verified `git fsck --full --no-reflogs` exit `0`, exact bit-for-bit `^{tree}` parity and merge lineage on all three refs, `0` cross-seed hits vs. original private seeds, **`0` effective true-sensitive leaks**, and **6/6 GREEN CI** on all three rewritten refs (`53022986078`, `53022985272`, `53023001575`).
>   3. **Remote GitHub Actions, caches, release resync & local object purge:** Purged **`171`** pre-rewrite workflow runs (`0` pre-rewrite runs remaining), **`460`** pre-rewrite Actions artifacts (`0` pre-rewrite artifacts remaining), and **`1`** pre-rewrite cache (`10747649602`, `303,679,102 B`; `0` caches remaining). Deleted stale pre-release `500097090` (`f4cd524`) and republished **`v1.0.0-alpha.1`** (ID **`505750016`**, target **`635c5d658b3b`**, CI `53023001575`, `0` drafts, `8/8` assets, live `gh release download` `7/7` `SHA256SUMS.txt` + verbatim example repro PASS). Re-synced local workspace and ran `git reflog expire --expire=now --all && git gc --prune=now --aggressive` (`0` gitignored `private/` files modified: `590` files / `4,810,289 B` unchanged; `c53df16ab5` purged from `.git/objects`).
> - **REMAINING OUTSIDE-GIT OWNER ACTIONS:**
>   1. **Account/network-level Wi-Fi credential rotation (§4):** Rewriting Git history limits future exposure but cannot undo prior public exposure before `2026-12-31`. Owner confirmation of Wi-Fi passphrase rotation, password-reuse audit, and offline SD config reprovisioning remains outside Git and must be recorded in §4.
>   2. **GitHub Web UI & Support follow-up (§5):** Verify Issue `#1` / `#2` comment edit histories in the GitHub Web UI and submit the GitHub Support unreachable-object cache purge request citing first changed commit `4fa3e70b1931f5fd4b69efd391a6f3a025f8631d`. See [docs/first_public_release.md](first_public_release.md).

Preserve this repository, its non-sensitive engineering history, and its scientific summaries. Do **not** create a replacement repository by default, and do **not** run destructive Git history rewrites without first verifying both the offline multi-branch Git bundle and the local ignored/untracked originals archive. Keep all original raw research data locally in gitignored paths (`private/`, `experiments/`, `learning/`, `pentest/`, `tmp/`, `out/`) and protected offline storage — never in a public Git branch.

---

## 1. Current RC6 Verification Snapshot (2026-12-30)

### 1.1 Verified Local Ignored/Untracked Originals Backup & Clean-Temp Restore Proof

Git mirror/bundle verification does **not** back up gitignored or untracked research data. To guarantee zero data loss prior to any owner-executed history rewrite, [`tools/backup_local_originals.py`](../tools/backup_local_originals.py) (unit-tested in [`tests/test_backup_local_originals.py`](../tests/test_backup_local_originals.py)) ran read-only against the live working repository at `ede834f4f51430953ff357a5c57075cc1289053a` to archive every gitignored/untracked original research, experiment, learning, private, flasher-stage, and local-config file strictly outside Git (superseding the earlier `78dced9` `13,679`-file archive by `+5` archived WorkBuddy skill files / `+23,491 B`). Re-run `tools/backup_local_originals.py backup` right before live execution if additional raw captures were created inside the working checkout afterward (Sprint 3 hardware captures live separately under `C:\fg\sprint3_hw_runs\` outside the checkout).

- **Local `.workbuddy-ai/` archival verification:** All `5` legacy skill files (`23,491 B`: `analyze-logs`, `audit-own-network`, `build-firmware`, `hardware-connect`, `run-action`) are archived under `private/workbuddy_archive_2026-12-28/skills/` (LF-normalized SHA-256 parity with `eb3fd3c:.workbuddy-ai/skills/*`), all `20` legacy memory and evidence-map files (`19` `.workbuddy-ai/memory/*` + `tmp_evidence_map.json`) remain under `private/recovered-history/.workbuddy-ai/`, `.workbuddy-ai/` is absent on disk in the parent working tree (`0` remaining files or directories), and `git ls-files .workbuddy-ai` returns `0` tracked files.

| Artifact (stored strictly outside Git under `C:\fg\backups\`) | Size (B) | SHA-256 | Notes |
| --- | ---: | --- | --- |
| `C:\fg\backups\flippergotchi_local_originals_ede834f_2026-12-28.zip` | `152,682,477` (`145.61 MiB`) | `5d26f0795fff039cd7e014588272e592e066105a9cd22a0bb747b050db06ded8` | `ZIP_DEFLATED` (`13,684` files; `1,163,876,714 B` / `1.08 GiB` uncompressed) |
| `C:\fg\backups\flippergotchi_local_originals_ede834f_2026-12-28.manifest.json` | `4,293,070` | `f7afcee6bdf05f306787d744c1c06e4cad6fe09de9e69f1e7aa57dfc869244a9` | Per-file path, byte size, SHA-256, category, and explicit exclusion audit (`verified=true`) |
| `C:\fg\backups\flippergotchi_local_originals_ede834f_2026-12-28.sha256` | `250` | *(sidecar)* | Standard `sha256sum` lines covering both `.zip` and `.manifest.json` |
| `C:\fg\backups\flippergotchi_local_originals_ede834f_2026-12-28.restore_receipt.json` | `800` | *(receipt)* | Machine-readable proof of clean-temp extraction + 100% source SHA-256 parity |

**Archived original data breakdown (`13,684` files, `1,163,876,714 B` uncompressed):**

| Category | Files | Uncompressed Size (B) | Scope |
| --- | ---: | ---: | --- |
| `experiments` | 4,843 | 470,967,335 | `ab_multilocation/`, `device_archive/`, `esp32_usb/`, `flipper_sd/`, `scheduler_optimization/`, `sdr_integration/`, `uart_stress/`, `walk_survey/` |
| `tmp/archive` | 6,052 | 428,389,001 | Historical archived debug probes, legacy `out`, `s3_backup_2026-12-25`, `rf_sim_demo`, `espsdr_flipper_*` |
| `tmp/runs` | 2,010 | 249,234,493 | Raw `2026-12-s2/` and `2026-12-s3-unified/` hardware transcripts & JSONLs |
| `learning` | 263 | 5,089,589 | `learning/evidence/`, `learning/lesson_notes/`, `learning/notes/` raw files |
| `private` | 468 | 4,190,838 | `private/recovered-history/` (`463` files, `4,167,347 B`) + `private/workbuddy_archive_2026-12-28/` (`5` files, `23,491 B`) |
| `release` | 17 | 3,673,881 | Local `release/esp_flasher/` staging bundles |
| `tmp/esp_flasher` | 16 | 2,168,202 | Protected restore/flash staging (`marauder_restore_stage/`, `espsdr_s2/`, `uart_stress*`) |
| `docs` | 1 | 153,135 | Local compiled `docs/flippergotchi_report.pdf` |
| `out` | 12 | 9,253 | Legacy `out/` `.log` / `.err.log` captures |
| `tmp` | 1 | 834 | `tmp/README.txt` |
| `local_config` | 1 | 153 | `.vscode/settings.json` |
| **Total Archived** | **13,684** | **1,163,876,714** | `pentest/` currently has `0` ignored/untracked files (auto-included if present) |

**Explicitly excluded pure regenerable caches/builds (zero silent omissions):**
- **Pure regenerable caches & build artifacts (`17,552` files, `4,075,359,211 B`):** `.tooling/` local Arduino/ESP toolchain downloads (`17,507` files, `3,987,561,814 B`), `firmware/**/build/` outputs (`25` files, `86,253,598 B`), `firmware/flipper_app/dist/` (`2` files, `898,776 B`), `__pycache__/*.pyc` (`17` files, `542,840 B`), and `firmware/flipper_app/.vscode/compile_commands.json` (`1` file, `102,183 B`).
- **Clean nested Git repositories (`17` repos, `0` dirty entries):** `16` clean upstream library/SDK clones under `.tooling/` (`15` Arduino libraries + `.tooling/esp-csi`) and `1` clean fork clone at `firmware/esp32_firmware/ESP32Marauder` (`HEAD=c9052f2f723c...`, `dirty_entries=0`).
- **Excluded symlinks:** `0`.

**Clean-Temp Restoration Demonstration (`2026-12-28T15:48:32Z`):**
- Command executed:
  ```powershell
  python tools/backup_local_originals.py restore-verify `
    --archive C:\fg\backups\flippergotchi_local_originals_ede834f_2026-12-28.zip `
    --manifest C:\fg\backups\flippergotchi_local_originals_ede834f_2026-12-28.manifest.json `
    --restore-dir C:\fg\backups\restore_test_ede834f `
    --compare-source <parent-repo> `
    --cleanup `
    --receipt-out C:\fg\backups\flippergotchi_local_originals_ede834f_2026-12-28.restore_receipt.json
  ```
- **Verified result:** `verified=true`, `expected_file_count = extracted_file_count = restored_disk_file_count = source_files_verified = 13,684`, `total_bytes_verified = 1,163,876,714 B`, **`mismatch_count = 0`**, `cleanup_completed = true` (`C:\fg\backups\restore_test_ede834f` confirmed removed on disk).

### 1.2 Verified Multi-Branch (`master` + `develop` + `v1.0.0-alpha.1`) Offline Bundle & Disposable `git-filter-repo` Dry-Run (2026-12-30)

Prior single-branch dry-runs verified `master`-only history at M24 (`173` rewritten commits, [M24 report §9.4](../experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md#94-rc6-verified-offline-backup--disposable-git-filter-repo-dry-run)), M25 (`78dced9`, `206` rewritten commits), and `ede834f` (`231` rewritten commits, `3,233,853 B` bundle). Because the repository now carries `refs/heads/master` (`b23763d`), `refs/heads/develop` (`8592376`), and annotated tag `refs/tags/v1.0.0-alpha.1` (`d7bd3c5` → `f4cd524`), a full multi-branch offline backup bundle and disposable `git-filter-repo` dry-run ran on `2026-12-30` with the live repository and `origin` untouched (`0` force-pushes):

- **Full-mirror offline Git bundle (`C:\fg\backups\flippergotchi_multibranch_backup_2026-12-30.bundle`):**
  - Created via `git bundle create C:\fg\backups\flippergotchi_multibranch_backup_2026-12-30.bundle HEAD --all`.
  - Size: **`7,574,887 B`** (`7.22 MiB`), **`22` refs** (including `HEAD`, `refs/heads/master` `b23763d89d47`, `refs/heads/develop` `8592376eeeca`, and annotated tag `refs/tags/v1.0.0-alpha.1` `d7bd3c527516` → `f4cd52474f0f`).
  - `git bundle verify`: okay (`The bundle records a complete history.`).
  - SHA-256: `f3b5bc9bd3175d26c7743d4ab5cdc14ef75e6d81a602368b16266bd2e8e72998` (sidecar `C:\fg\backups\flippergotchi_multibranch_backup_2026-12-30.bundle.sha256`).
- **Disposable multi-branch `git-filter-repo` dry-run (`C:\fg\sprint4_multibranch_filter_dryrun\mirror.git`):**
  - Cloned `--mirror` from the verified bundle strictly outside the repository, pruned `14` non-canonical refs (swarm/codex/remote/worktree refs), kept **only** `refs/heads/master`, `refs/heads/develop`, and `refs/tags/v1.0.0-alpha.1`, and set `HEAD -> refs/heads/master`.
  - Executed `python -m git_filter_repo` (`a40bce548d2c` / `2.47.0`, `--force --sensitive-data-removal`) with the offline private rules under `C:\fg\backups\filter_rules_private\` (`526` purge-path rules, `610` replace-text/replace-message rules, `1` mailmap rule — kept strictly offline, never committed or printed).
  - Rewrote `304` parsed commits into **`276`** non-empty commits (`28` empty history-purge commits dropped; `241` on `v1.0.0-alpha.1`, `242` on `master`, `276` on `develop`; first changed commit `4fa3e70b1931f5fd4b69efd391a6f3a025f8631d`). `git fsck --full --no-reflogs` exited `0`.
  - **Exact merge lineage preserved:**
    - `git merge-base --is-ancestor refs/heads/master refs/heads/develop` exited **`0`** (rewritten `develop` `a95b81e2b53e` stays a 2-parent merge commit whose second parent is rewritten `master` `016a1a4f05b7`).
    - `git merge-base --is-ancestor "refs/tags/v1.0.0-alpha.1^{commit}" refs/heads/master` exited **`0`**.
    - `git merge-base --is-ancestor "refs/tags/v1.0.0-alpha.1^{commit}" refs/heads/develop` exited **`0`**.
    - `refs/tags/v1.0.0-alpha.1` stays an annotated `tag` object (`43624470a937` → commit `635c5d658b3b`).

#### Multi-Branch Ref Parity Verification (Unrewritten vs. Disposable Rewritten Mirror)

| Canonical Ref | Unrewritten Commit / Tag | Rewritten Commit / Tag | Exact `^{tree}` OID (Identical Bit-for-Bit) | Tracked Entries (`Blobs + 9 vendor`) | `hardware/s3_backpack/` | Tree True-Sensitive / Metadata Leaks |
| --- | --- | --- | --- | ---: | ---: | :---: |
| `refs/heads/master` | `b23763d89d47` | `016a1a4f05b7` | `9879e7bf86594001c201116d7f870ad2e3b96910` | `926` (`917 + 9`) | `27 / 27` | `0` / `0` (`29` assets) |
| `refs/heads/develop` | `8592376eeeca` | `a95b81e2b53e` | `c8b512b68af2564881311d5032e8e9effc6b7277` | `961` (`952 + 9`) | `27 / 27` | `0` / `0` (`29` assets) |
| `refs/tags/v1.0.0-alpha.1` | `d7bd3c527516` → `f4cd52474f0f` | `43624470a937` → `635c5d658b3b` | `d0141c1d929e35b9932b3ad157a4cba50027d002` | `899` (`890 + 9`) | `0 / 0` | `0` / `0` (`27` assets) |

#### Multi-Branch History Audit (`audit_release_privacy.py --refs refs/heads/master refs/heads/develop refs/tags/v1.0.0-alpha.1 --history`)

| Audit Metric (Scoped Across `master` + `develop` + `v1.0.0-alpha.1`) | Unrewritten Repo (`8592376` / `b23763d` / `f4cd524`) | Disposable Rewritten Mirror (`mirror.git`) | Status |
| --- | ---: | ---: | --- |
| Tree true-sensitive findings across all 3 refs (`master` / `develop` / `v1.0.0-alpha.1`) | `0` / `0` / `0` | `0` / `0` / `0` | Exact `^{tree}` OID parity on all 3 refs |
| Tree binary/media metadata leaks across all 3 refs | `0` / `0` / `0` | `0` / `0` / `0` | Clean (`29` / `29` / `27` assets inspected) |
| Reachable commits across all 3 refs | `304` | `276` | `28` empty history-purge commits dropped |
| Reachable Git blobs across all 3 refs | `3,268` | `2,964` | `304` sensitive/obsolete blobs removed |
| Repository refs / nonstandard refs (`refs/codex/...`, etc.) | `17` / `1` | `3` / `0` | Only `master`, `develop`, `v1.0.0-alpha.1` remain |
| Historical sensitive path candidates | `465` | `0` | All `526` purge-path rules cleared |
| Historical binary true-sensitive blobs (raw `.log`/`.un~`) | `110` (`131` total) | `0` (`21` benign remain) | Only benign assets remain (`10` PNGs, `5` STLs, `5` 3MFs, `1` synthetic PCAP) |
| Historical text true-sensitive blobs (fast scanner) | `369` | `37` *(all audited benign)* | **`0` effective leaks** (see audit note below) |
| Historical commit-message sensitive hits | `5` | `0` | All `5` scrubbed via `--replace-message` |
| Personal-domain author commits (`gmail.com`) | `51` | `0` | `276/276` placeholder/noreply via `--mailmap` |
| Cross-seed matches vs. original unrewritten private seeds (`80` MACs, `5` targets, `2` values, `1` credential, `1` username) across all `2,964` blobs & `276` commit messages | *(source of seeds)* | **`0`** | **Zero original private seeds survive anywhere** |
| Effective true-sensitive leaks in rewritten multi-branch history | — | **`0`** | Verified across all 3 canonical refs |

- **Sanitized checkout integrity (`C:\fg\sprint4_multibranch_filter_dryrun\verify_checkout`):** Checking out each rewritten ref independently passed `check_doc_links.py`, `check_no_secrets.py`, and `check_reward_parity.py` on `master` (`185` md / `840` text files), `develop` (`191` md / `871` text files), and `v1.0.0-alpha.1` (`183` md / `829` text files). Unique authors across all `276` commits contain only placeholder/noreply addresses (`dev@flippergotchi.local`, `flippergotchi@example.com`, `haotianh9@users.noreply.github.com`).

> **Line-level audit note on the `37` fast-scanner historical blob hits in `mirror.git`:** Independent line-level re-verification via full `scan_text_content()` confirmed **`0` effective true-sensitive leaks**: `18` M24–Sprint 3 `.c`/`.py` blobs (`6× flippergotchi.c`, `5× run_rc1_endurance.py`, `5× test_rc1_tx_suite.py`, `2× wifi_softap_peer_test.py`) reference only the standard ESP-IDF SoftAP default `192.168.4.1` (`0` hits in `scan_text_content()`); `17` historical lesson-note markdown blobs contain prose only (`0` hits in `scan_text_content()`); `1` historical `Agent.md` cites only synthetic Wireshark pseudo-PCAP `10.70.1.x`/`10.70.6.x` examples; and `1` pre-rename `learning/tools/audit_handshake.py` triggers on a 7-character Python identifier on line 296.

### 1.3 Completed Live Multi-Branch History Rewrite, Remote Purge & Release Resync (2026-12-31)

With explicit owner approval on `2026-12-31`, the multi-branch history rewrite, live remote force-push, GitHub Actions/artifact/cache purge, local workspace resync, and `v1.0.0-alpha.1` release resynchronization executed end-to-end:

- **Pre-rewrite offline backups verified prior to rewrite:**
  - Full-mirror Git bundle: `C:\fg\backups\flippergotchi_pre_live_rewrite_2026-12-31.bundle` (`7,776,957 B`, `8` refs, SHA-256 `622781d1a96e5f96419c350e594809efbbd783fc8e5dd039fb10d5268553080f`, `git bundle verify` okay).
  - Intact local originals archive (`C:\fg\backups\flippergotchi_local_originals_ede834f_2026-12-28.zip`, `152,682,477 B`, SHA-256 `5d26f0795fff039cd7e014588272e592e066105a9cd22a0bb747b050db06ded8`), `C:\fg\backups\fix_conenctor_raw_2026-12-29\` (`29` files, `4,338,091 B`), and fresh `C:\fg\backups\private_snapshot_2026-12-31\` (`590` files, `4,810,289 B`, exact match with `private/`).
- **Isolated mirror rewrite & pre-push verification (`C:\fg\rc6_live_rewrite_mirror\mirror.git`):**
  - Rewrote `319` commits into **`291`** non-empty commits (`28` empty purge commits dropped; `3,021` reachable blobs; first changed commit `4fa3e70b1931f5fd4b69efd391a6f3a025f8631d`) with `git fsck --full --no-reflogs` exit `0`.
  - Exact merge lineage preserved (`git merge-base --is-ancestor` exit `0` for `master -> develop`, `v1.0.0-alpha.1 -> master`, and `v1.0.0-alpha.1 -> develop`).
  - Privacy + cross-seed audit against original pre-rewrite seeds (`80` MACs, `5` configured targets, `2` private values, `1` credential, `1` username): `0` path candidates, `0` binary true-sensitive blobs (`21` benign retained), `0` commit-message hits, `0` personal-domain authors (`291/291` placeholder/noreply), `0` cross-seed hits across all `3,021` blobs and `291` commit messages, and **`0` effective true-sensitive leaks** (`39` fast-scanner hits audited: `37` return `0` hits in full `scan_text_content()`, plus the `2` benign historical false positives `learning/tools/audit_handshake.py:296` and `Agent.md:105,106,114,119`).

| Canonical Ref | Pre-Rewrite Commit / Tag | Live Rewritten Commit / Tag | Exact `^{tree}` OID (Bit-for-Bit Match) | Commits | Post-Rewrite 6/6 CI Run |
| --- | --- | --- | --- | ---: | --- |
| `refs/heads/master` | `b23763d89d47` | **`016a1a4f05b72fda7a4ad2dc4773568b870694d6`** | `9879e7bf86594001c201116d7f870ad2e3b96910` | `242` | [CI 53022986078](https://github.com/haotianh9/flippergotchi/actions/runs/53022986078) (**6/6 `success`**) |
| `refs/heads/develop` | `dfa587092059` | **`58e9bcd10b7c72dc508fc50c0dc35b9e2f8cbbb1`** *(base before RC6 closure docs)* | `1599cab00f08303efd2beb4c6fd3f259e5e28425` | `291` | [CI 53022985272](https://github.com/haotianh9/flippergotchi/actions/runs/53022985272) (**6/6 `success`**) |
| `refs/tags/v1.0.0-alpha.1` | `d7bd3c527516` → `f4cd52474f0f` | **`43624470a9370718c2ca411bfca3d3838b17f037`** → **`635c5d658b3b990e2f2d9d2424f008f58cbcd06d`** | `d0141c1d929e35b9932b3ad157a4cba50027d002` | `241` | [CI 53023001575](https://github.com/haotianh9/flippergotchi/actions/runs/53023001575) (**6/6 `success`**) |

- **Remote GitHub purge & release resynchronization:**
  - Purged **`171`** pre-rewrite GitHub Actions workflow runs (`0` pre-rewrite runs remaining; `3` rewritten runs retained).
  - Purged **`460`** pre-rewrite Actions artifacts (`400` cascaded via run deletion + `60` explicitly deleted; `0` pre-rewrite artifacts remaining; `15` rewritten artifacts retained).
  - Purged **`1`** pre-rewrite Actions cache (`ID 10747649602`, `303,679,102 B`; `0` caches remaining).
  - Deleted stale pre-rewrite GitHub Release `500097090` (`f4cd524`) and published refreshed **`v1.0.0-alpha.1`** Pre-Release (ID **`505750016`**, target **`635c5d658b3b990e2f2d9d2424f008f58cbcd06d`**, `0` drafts, `8/8` assets from CI `53023001575`). Fresh `gh release download v1.0.0-alpha.1` passed **`7/7` `SHA256SUMS.txt`**, verbatim `examples/rc1_sample_session` reproduction, and `0` privacy leaks across all `26` unpacked files.
- **Local workspace resync & zero data loss:**
  - Re-synced local `master`, `develop`, and `v1.0.0-alpha.1` to `origin`, removed stale non-canonical local refs (`refs/codex/...` and legacy `swarm-*`/`hw-enclosure-master` branches), ran `git reflog expire --expire=now --all && git gc --prune=now --aggressive` (`git cat-file -t c53df16ab5` and `dfa587092059` exit `128`), and verified `private/` untouched (`590` files, `4,810,289 B`, `376` gitignored entries before and after).

---

## 2. Historical Baseline Audit at `98fb62a` (Preserved for Traceability)

Audited read-only via `python tools/audit_release_privacy.py --history` (and cross-checked against `tools/audit_public_release.py` and `tools/check_no_secrets.py`). Raw secret/identifier values are **never** printed or written into reports. *(The two current-tree ESP32-S3 MAC findings below were resolved in M24 before `78dced9`; they are preserved here as historical audit context.)*

### 2.1 Historical Working Tree Snapshot (`98fb62a`, `854` tracked files)

| Check Surface | Count | True Sensitive | Benign False Positive | Disposition |
| --- | ---: | ---: | ---: | --- |
| Tracked file paths | 854 | 0 | 0 | Clean — zero tracked raw logs, config exports, memory files, or `.un~` files at HEAD |
| Text content (UTF-8 + UTF-16LE) | 852 | **2** *(fixed in M24)* | 219 | Historical: 2 real ESP32-S3 hardware MAC occurrences (resolved prior to `78dced9`) |
| Correlated historical private seeds | 852 | 0 | 0 | Clean — zero historical SSIDs, BSSIDs, target configs, or plaintext credentials survive in HEAD |
| Binary / image / SVG / PCAP / PDF metadata | 20 | 0 | 20 | Clean (`29` clean assets on `master`/`develop` at `b23763d`/`8592376`) |

### 2.2 Resolved Historical Current-Tree Findings (`98fb62a` → Fixed in M24)

| File & Line (at `98fb62a`) | Category | Classification | Resolution |
| --- | --- | --- | --- |
| `docs/rf_characterization_campaign.md:226` | `real_hardware_mac` | True sensitive (real Espressif-OUI S3 hardware MAC) | **Fixed in M24** (replaced with redacted placeholder; `0` findings at `78dced9`) |
| `docs/sdr_lte_integration_plan.md:571` | `real_hardware_mac` | True sensitive (same real Espressif-OUI S3 hardware MAC) | **Fixed in M24** (replaced with redacted placeholder; `0` findings at `78dced9`) |

**Benign false positives explicitly classified in current trees (`393` on `develop` `8592376`; `380` on `master` `b23763d`; `374` at `ede834f`):**
- **Dev-bench directory convention (`C:\fg\...`):** Non-personal root bench path used by maintainer build docs; contains no Windows username, though clean CI builds and public quickstart must never require it.
- **RFC 7042 / documentation / broadcast / null MACs:** `02:00:00:00:00:01`, `02:00:00:00:00:aa`, `02:11:22:33:44:55`, `aa:bb:cc:dd:ee:ff`, `aa:bb:cc:dd:ee:01/02`, `00:00:00:00:00:00`, `ff:ff:ff:ff:ff:ff`.
- **Synthetic pseudo-PCAP & standard SoftAP IPs (`10.70.1.1`, `10.70.6.1`, `10.70.255.1`, `192.168.4.1`):** Synthetic IPv4 headers in `analysis/export_wireshark.py` and the historical analysis skill, plus the standard ESP-IDF SoftAP gateway `192.168.4.1`.
- **Code format templates & scanner fixtures:** Format strings (`primary_ssid=%s`, `target_ip=%s`) in Flipper services, placeholder email `test@example.invalid`, and intentional scanner unit tests in `tests/`.
- **Legal copyright & repository URL attribution:** Maintainer name in `LICENSE` (`Copyright (c) 2026 Haotian Hang`) and public repository owner slug `haotianh9`.
- **Two UTF-16LE JSON summaries previously skipped as binary:** `learning/evidence/manual_reconnect_primary_2026-06-17/raw_pcap_summary.json` and `learning/notes/c1_rf_discovery/data/raw_80211/raw_2026-06-08/pcap_summary.json` were decoded as UTF-16LE and verified to contain only aggregate packet-type counters and a legacy repo-relative filename — zero sensitive identifiers.

### 2.3 Current-Tree Binary, Image, SVG, PCAP, and PDF Metadata Audit (`29` assets on `master`/`develop`)

| Asset(s) | Format | Metadata Inspected | Classification | Notes |
| --- | --- | --- | --- | --- |
| `firmware/flipper_app/flippergotchi.png` (220 B) | PNG (10x10 1-bit) | Chunks: `IHDR`, `gAMA`, `eXIf` (56 B), `IDAT`, `IEND`. Parsed TIFF/ExifIFD tags: `PixelXDimension=10` (`0xA002`), `PixelYDimension=10` (`0xA003`) only. | **Benign clean** | Zero camera/software/author/GPS/timestamp tags. Stripping `eXIf` is optional hygiene. |
| `docs/assets/screenshots/*.png` (7 files) | PNG (128x64 Flipper RPC UI) | Chunks: `IHDR`, `IDAT`, `IEND` only (`0` EXIF/`tEXt`/`zTXt`/`iTXt`/`tIME` chunks). | **Benign clean** | Added in M24; visually verified zero private SSIDs/MACs. |
| `hardware/s3_backpack/images/{assembly,print_guide}.png` (2 files) | PNG (enclosure assembly & print diagrams) | Chunks: `IHDR`, `IDAT`, `IEND` only (`0` EXIF/`tEXt`/`zTXt`/`iTXt`/`tIME` chunks). | **Benign clean** | Added in `b23763d` (`master`) and merged into `develop` (`8592376`). |
| `tests/fixtures/minimal_run/raw_frames/session_901.pcap` (71 B) | PCAP (802.11) | Single synthetic beacon frame: MAC `02:00:00:00:00:01`, SSID `FG-TEST`. | **Benign clean** | Deterministic synthetic fixture. |
| `experiments/sdr_integration/reports/**/*.svg` (18 files) | SVG | Scanned for `<metadata>`, `<desc>`, comments, Inkscape/Sodipodi export paths, workstation paths. | **Benign clean** | Zero metadata elements or paths across all 18 figures. |
| Tracked `.pdf` / `.jpg` / `.jpeg` files (0 files) | PDF / JPEG | `docs/flippergotchi_report.pdf` is gitignored; `tools/audit_release_privacy.py` inspects PDF `/Info` + XMP and JPEG EXIF/COM/XMP automatically if any are added later. | **None tracked** | Keep generated PDFs untracked or scrub `/Author`/`/Creator` before publishing. |

---

## 3. Reachable Unrewritten Git-History Surface (Why Multi-Branch Rewrite Is Required)

The unrewritten history reachable across `refs/heads/master`, `refs/heads/develop`, and `refs/tags/v1.0.0-alpha.1` (`304` commits total, sharing the same early sensitive root commits) contains `465` standard historical path candidates (expanded to `526` purge rules including `61` legacy pre-migration lesson-note path aliases), `110` true-sensitive binary blobs, `5` commit messages carrying exposed values, and `51` personal-domain (`gmail.com`) author commits:

### 3.1 Historical Path Candidates (`465` standard + `61` legacy aliases = `526` purge rules)

| Category | Count | Scope / Examples | History-Rewrite Action |
| --- | ---: | --- | --- |
| `raw_evidence` | 254 | Raw `.log`, `.ndjson`, `.jsonl`, `.pcap`, `.hc22000` under `experiments/`, `learning/`, `pentest/` (excluding exempt synthetic fixture `selfcheck.hc22000`) | **PURGE** via `git-filter-repo --invert-paths` |
| `private_debug_or_config` | 175 | `start_debug.txt` (136+), `active_targets.txt` (real primary/secondary SSID/BSSID), `router_speed_test.txt` (real local IP) | **PURGE** via `git-filter-repo --invert-paths` |
| `private_agent_record` | 20 | `.workbuddy-ai/memory/*` (19 files) + `.workbuddy-ai/tmp_*` (1 temporary map) | **PURGE** via `git-filter-repo --invert-paths` |
| `private_scratch_or_build` | 13 | Legacy `out/*` scratch capture logs | **PURGE** via `git-filter-repo --invert-paths` |
| `secret_file_candidate` | 1 | `experiments/flipper_sd/devrun_2026-10-17_101533_Auto/flippergotchi/wifi_profiles.txt` (confirmed plaintext Wi-Fi passphrase) | **PURGE** + **ROTATE CREDENTIAL** |
| `editor_undo_artifact` | 2 | `..gitignore.un~`, `.README.md.un~` (binary Vim persistent undo files in early history) | **PURGE** via `git-filter-repo --invert-paths` |
| Legacy pre-migration path aliases | 61 | Pre-reorganization lesson-note capture path aliases uncovered in dry-run verification | **PURGE** via `git-filter-repo --invert-paths` |

### 3.2 Breakdown of Historical Binary / Non-UTF8 Objects Across All Three Refs (`131` Pre-Rewrite → `21` Post-Rewrite)

| Object Type | Count | Classification | Action |
| --- | ---: | --- | --- |
| Raw serial `.log` blobs (non-UTF8 bytes) | 82 | **True sensitive** (raw capture logs) | **PURGE** (covered by `raw_evidence` path purge) |
| Raw serial `.log` blobs (embedded NUL bytes) | 26 | **True sensitive** (raw capture logs) | **PURGE** (covered by `raw_evidence` path purge) |
| Binary Vim undo files (`..gitignore.un~`, `.README.md.un~`) | 2 | **True sensitive** (editor history artifact) | **PURGE** (covered by `purge-paths.txt`) |
| UTF-16LE JSON summaries (`raw_pcap_summary.json`, `pcap_summary.json`) | 2 | **Benign** (decoded as UTF-16LE text; aggregate counts only) | Retain |
| PNG assets (`flippergotchi.png`, 7 RPC screenshots, 2 `s3_backpack` diagrams) | 10 | **Benign** (0 sensitive metadata chunks) | Retain |
| 3D enclosure assets (`hardware/s3_backpack/`: 5 `.stl`, 5 `.3mf`) | 10 | **Benign** (CAD/slicer meshes) | Retain |
| `tests/fixtures/minimal_run/raw_frames/session_901.pcap` | 1 | **Benign** (synthetic fixture: `02:00:00:00:00:01`, `FG-TEST`) | Retain |
| **Total binary/non-UTF8 blobs reconciled** | **131** *(excl. 2 UTF-16 text)* | **110 purge / 21 benign retained** | Verified `0` binary true-sensitive in §1.2 |

### 3.3 Historical Text Blobs, Commit Messages, Author Metadata, and Refs

- **Historical text blobs (pre-rewrite):** True-sensitive classes across history include plaintext Wi-Fi profile credential hits, historical configured-target hits (early `app_config.h` compile-time defaults and target exports), private SSID value hits, captured MAC hits, workstation user-path hits, `FLIP_*` device-name hits, and real WPA handshake records.
- **CRITICAL — 5 Historical Commit Messages Contain Exposed Values:**
  Commit-message correlation identified **5 commits** whose commit messages themselves contain exposed target/MAC/credential values:
  - `c53df16ab5` (2026-10-17) — **`historical_plaintext_profile_credential_match`**
  - `f86a47a254` (2026-10-17) — `historical_configured_target_match`, `historical_private_value_match`
  - `116b5fd452` (2026-10-18) — `historical_configured_target_match`, `historical_private_value_match`
  - `6c71f1b770` (2026-10-18) — `historical_capture_mac_match`, `historical_configured_target_match`, `historical_private_value_match`, `mac_like`
  - `751caa9979` (2026-10-18) — `historical_capture_mac_match`, `historical_configured_target_match`, `historical_private_value_match`, `mac_like`
  > Because these values appear in commit messages, `--invert-paths` alone is **insufficient** — the rewrite MUST include `--replace-message` (and `--replace-text` for historical `app_config.h` defaults and surviving docs/reports). Both were verified clean (`0` hits) across `master`, `develop`, and `v1.0.0-alpha.1` in §1.2.
- **Commit Author Email Metadata:** `51` commits reachable from `master` + `develop` + `v1.0.0-alpha.1` carry a personal `gmail.com` author email; all `51` mapped cleanly to `0` personal-domain commits (`276/276` placeholder/noreply) via `--mailmap` in §1.2.
- **Non-Standard Local Refs:** Local `refs/codex/turn-diffs/checkpoints/...`, `hw-enclosure-master`, and local `swarm-*` branch refs exist only locally (`git ls-remote origin` lists only `HEAD`, `refs/heads/master`, `refs/heads/develop`, and `refs/tags/v1.0.0-alpha.1`). Prune all non-canonical refs in the disposable rewrite mirror while preserving all three canonical refs (`refs/heads/master`, `refs/heads/develop`, `refs/tags/v1.0.0-alpha.1`).

### 3.4 Historical Cleanup Milestones Preserved

- **First cleanup (2026-12-26, [CI run 51990160511](https://github.com/haotianh9/flippergotchi/actions/runs/51990160511)):** Removed 165 tracked `.log`/`.ndjson` files (~3.04 MB), 19 `.workbuddy-ai/memory/` files, and 1 temporary evidence map from HEAD; replaced real AP identifier in `selfcheck.hc22000` with a fictional known-answer fixture; cleared compile-time target SSID/BSSID defaults in `app_config.h`.
- **Second cleanup (2026-12-26):** Removed 136 `start_debug.txt` files, 2 `active_targets.txt` files, and 1 `router_speed_test.txt` file (139 files total) from HEAD; anonymized AP tables across 9 JSON/Markdown/LaTeX analysis reports to report-local ordinal labels while preserving numerical measurements.

---

## 4. Credential-Rotation Checklist (Immediate Owner Action Required)

Because `haotianh9/flippergotchi` was **`PUBLIC`** prior to the `2026-12-31` live history rewrite, rewriting Git history does not undo prior exposure of already-public credentials. Account- and network-level credential rotation remains strictly outside Git and must be confirmed by the repository owner (status: **UNCONFIRMED / OPEN OUTSIDE GIT as of `2026-12-31`**):

- [ ] **1. Rotate exposed Wi-Fi passphrase (URGENT):** Replace the Wi-Fi passphrase historically committed in `experiments/flipper_sd/devrun_2026-10-17_101533_Auto/flippergotchi/wifi_profiles.txt` (and referenced in commit `c53df16ab5`). Treat it as permanently compromised regardless of future history rewrites.
- [ ] **2. Audit password reuse across routers and accounts:** Confirm the exposed passphrase is not reused on any router admin portal, SSH key, email, GitHub, or cloud account; rotate anywhere reused.
- [ ] **3. Re-provision local device SD configs offline:** Update Flipper SD `wifi_profiles.txt` and `active_targets.txt` with rotated credentials (strictly outside Git and gitignored).
- [ ] **4. Confirm zero token/key exposure:** Verify no GitHub PATs (`ghp_`, `github_pat_`), AWS keys (`AKIA`), SSH keys, or Actions secrets appeared in commits, `.env` files, or Actions logs (current scanner confirmed `0` in HEAD and reachable history).
- [ ] **5. Record owner confirmation:** Once items 1–4 are complete, record the completion date and owner sign-off in this section and in [docs/first_public_release.md](first_public_release.md) (never copy legacy or rotated secret values into commits, issues, or reports).

---

## 5. GitHub-Side Cleanup Inventory & Multi-Branch Actions/Release Resync

Because `haotianh9/flippergotchi` is **`PUBLIC`**, pre-rewrite GitHub Actions workflow runs, job logs, retained artifacts, caches, and release tag metadata remain publicly visible until cleaned by the owner. Read-only `gh api` inspection on `2026-12-28` (`0` deletions performed) recorded the pre-rewrite baseline at `ede834f`, with `v1.0.0-alpha.1` (`500097090`), `develop`, `hardware/s3_backpack/` (`b23763d`), and Sprint 3 CI runs added afterward:

| GitHub Surface (`haotianh9/flippergotchi`) | Verified Baseline (`ede834f` → `2026-12-30`) | Details / Privacy Check | Required Owner Action During Multi-Branch Cleanup |
| --- | --- | --- | --- |
| Repository visibility & About metadata | **Public** *(owner-flipped 2026-12-28)* | `default_branch=master`, description/homepage/`8` topics applied; `has_wiki=false`, `has_discussions=false` | Confirm credential rotation (§4) and execute multi-branch rewrite + cleanup below |
| Remote Git refs (`git ls-remote origin`) | `HEAD`, `refs/heads/master`, `refs/heads/develop`, `refs/tags/v1.0.0-alpha.1` | Rewritten `2026-12-31`: `master` `016a1a4f05b7`, `develop` `58e9bcd10b7c`, `v1.0.0-alpha.1` `43624470a937` → `635c5d658b3b` | **COMPLETED (`2026-12-31`)** — `0` stale refs; exact `^{tree}` parity & lineage verified |
| Actions workflow runs | **171** pre-rewrite runs purged (`0` pre-rewrite remaining) | Retained only rewritten 6/6 GREEN CI runs (`53022986078`, `53022985272`, `53023001575`) | **COMPLETED (`2026-12-31`)** — `171` deleted, `0` pre-rewrite remaining |
| Actions artifacts | **460** pre-rewrite artifacts purged (`0` pre-rewrite remaining) | `400` cascaded via run delete + `60` explicitly deleted; `15` rewritten artifacts retained | **COMPLETED (`2026-12-31`)** — `0` pre-rewrite artifacts remaining |
| Actions caches | **1** pre-rewrite cache purged (`ID 10747649602`, `303.68 MB`) | `0` pre-rewrite caches remaining | **COMPLETED (`2026-12-31`)** — `1` deleted, `0` remaining |
| Issues & issue comments | **2** open / `0` closed (**7+** comments) | `#1`, `#2`; read-only scan vs. full private seeds returned **`0` true-sensitive findings** | Owner verifies **comment edit histories** in GitHub Web UI (API exposes current body only) |
| Pull requests | **0** | `0` open, `0` closed | None |
| Published Pre-Release (`v1.0.0-alpha.1`) | **1** pre-release (ID **`505750016`**, replacing deleted `500097090`) / `0` drafts | Targets rewritten `635c5d658b3b` (CI `53023001575`, `8/8` assets, `7/7` `SHA256SUMS.txt` + example repro PASS, `0` unpacked leaks) | **COMPLETED (`2026-12-31`)** — fresh download verified |

### Owner-Executed GitHub Cleanup & Release-Asset Resync Commands

> **Status (`2026-12-31`):** Items 1, 2, 3, and 6 below completed on `2026-12-31` (`171` runs, `460` artifacts, `1` cache, stale release `500097090` purged; rewritten `v1.0.0-alpha.1` `505750016` published and download-verified; 6/6 CI green on `master`, `develop`, and `v1.0.0-alpha.1`). Items 4 and 5 require GitHub Web UI / Support portal actions by the owner.

- [x] **1. Export/archive any CI artifacts you want to keep offline**, then delete all pre-rewrite Actions artifacts and workflow runs (`171` runs and `460` artifacts purged on `2026-12-31`; `0` pre-rewrite remaining):
  ```powershell
  # Preview counts first (read-only)
  gh api --paginate repos/haotianh9/flippergotchi/actions/artifacts --jq '.artifacts[] | [.id, .name, .created_at]'
  gh api --paginate repos/haotianh9/flippergotchi/actions/runs --jq '.workflow_runs[] | [.id, .head_branch, .head_sha, .created_at, .name]'

  # Delete all pre-rewrite Actions artifacts
  gh api --paginate repos/haotianh9/flippergotchi/actions/artifacts --jq '.artifacts[].id' |
    ForEach-Object { gh api -X DELETE "repos/haotianh9/flippergotchi/actions/artifacts/$_" }

  # Delete all pre-rewrite workflow runs (also removes associated job logs)
  gh api --paginate repos/haotianh9/flippergotchi/actions/runs --jq '.workflow_runs[].id' |
    ForEach-Object { gh api -X DELETE "repos/haotianh9/flippergotchi/actions/runs/$_" }
  ```
- [x] **2. Delete all pre-rewrite Actions caches** (`1` cache `10747649602` purged on `2026-12-31`; `0` remaining):
  ```powershell
  gh api --paginate repos/haotianh9/flippergotchi/actions/caches --jq '.actions_caches[].id' |
    ForEach-Object { gh api -X DELETE "repos/haotianh9/flippergotchi/actions/caches/$_" }
  ```
- [x] **3. Resync GitHub Actions CI & `v1.0.0-alpha.1` release assets against rewritten SHAs** (completed `2026-12-31`: deleted `500097090`, 6/6 CI green on `53022986078`/`53022985272`/`53023001575`, published `505750016` targeting `635c5d658b3b` with verified `7/7` `SHA256SUMS.txt` + example repro):
  ```powershell
  # Delete pre-rewrite pre-release object referencing pre-rewrite f4cd524
  gh api -X DELETE repos/haotianh9/flippergotchi/releases/500097090

  # Trigger fresh 6-job CI on rewritten master and develop (or verify auto-triggered runs after push)
  gh workflow run build.yml --ref master
  gh workflow run build.yml --ref develop
  ```
  Wait for clean 6-job CI runs on both rewritten branches, verify downloaded CI `SHA256SUMS.txt` and refreshed `docs/sbom_rc1.spdx.json` / `candidate_manifest.json` reference the post-rewrite commit SHA, and republish `v1.0.0-alpha.1` (from the rewritten `v1.0.0-alpha.1` tag commit) with freshly verified assets and `SHA256SUMS.txt`.
- [ ] **4. Inspect Issue `#1` & `#2` edit histories in GitHub Web UI:** Confirm no historical edit revision contained raw SSIDs, MACs, credentials, or workstation paths; delete any sensitive edit revision if present.
- [ ] **5. Request GitHub Support Unreachable-Object Cache Purge:** Contact GitHub Support per [GitHub sensitive-data removal docs](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository) citing first changed commit `4fa3e70b1931f5fd4b69efd391a6f3a025f8631d` and pre-rewrite sensitive commits (e.g., `c53df16ab5`) so cached views and direct-SHA URLs are purged.
- [x] **6. Confirm zero residual pre-rewrite remote objects** (verified `2026-12-31`: `gh api repos/haotianh9/flippergotchi/actions/runs` shows only post-rewrite SHAs and `git ls-remote origin` lists only `HEAD`, `refs/heads/master`, `refs/heads/develop`, and `refs/tags/v1.0.0-alpha.1`).

---

## 6. Owner-Executed Multi-Branch (`master`, `develop`, `v1.0.0-alpha.1`) Offline Backup & `git-filter-repo` Runbook

> **STRICT RULE:** Automated agents MUST NOT execute live history rewrites, force-pushes, GitHub deletions, or visibility changes (`AGENTS.md` Rule 5). The repository owner executes this multi-branch runbook on an authenticated local workstation after freezing pushes to `master` and `develop`.

### Phase 1 — Verify Independent Offline Backups (Zero Data Loss)

Freeze pushes on `master` and `develop`, then confirm **both** independent offline backups exist strictly outside the repository on protected storage and cover the final frozen refs:

```powershell
# 1A. Archive + SHA-256 manifest + clean-temp restore proof of all gitignored/untracked local originals
python tools/backup_local_originals.py backup --repo . --out "D:/private-backups/flippergotchi_local_originals.zip"
python tools/backup_local_originals.py restore-verify `
  --archive "D:/private-backups/flippergotchi_local_originals.zip" `
  --restore-dir "D:/private-backups/restore_verify_tmp" `
  --compare-source . --cleanup `
  --receipt-out "D:/private-backups/restore_receipt.json"

# 1B. Full multi-branch offline Git bundle covering master, develop, v1.0.0-alpha.1, and all refs
git bundle create "C:\fg\backups\flippergotchi_multibranch_backup_2026-12-30.bundle" HEAD --all
git bundle verify "C:\fg\backups\flippergotchi_multibranch_backup_2026-12-30.bundle"
git bundle list-heads "C:\fg\backups\flippergotchi_multibranch_backup_2026-12-30.bundle"
```

Confirm `"verified": true` (`mismatch_count == 0`) in `restore_receipt.json`, `git bundle verify` reports `The bundle records a complete history`, and `git bundle list-heads` includes `refs/heads/master`, `refs/heads/develop`, and `refs/tags/v1.0.0-alpha.1`. Record pre-rewrite `^{tree}` OIDs for all three refs before touching any mirror:

```powershell
git rev-parse "refs/heads/master^{tree}" "refs/heads/develop^{tree}" "refs/tags/v1.0.0-alpha.1^{tree}"
```

### Phase 2 — Verify Final Pre-Rewrite Tree Cleanliness Across All Canonical Refs

```powershell
python tools/audit_release_privacy.py `
  --refs refs/heads/master refs/heads/develop refs/tags/v1.0.0-alpha.1 `
  --fail-on-current-sensitive
python tools/check_no_secrets.py
python tools/check_doc_links.py
```

Confirm exit `0` (`0` path candidates, `0` true-sensitive content leaks, and `0` metadata leaks on `master`, `develop`, and `v1.0.0-alpha.1`).

### Phase 3 — Disposable Multi-Branch Mirror Rewrite with `git-filter-repo` (`>= 2.47`)

Use the three offline private rule files stored strictly outside the repository (e.g., `C:\fg\backups\filter_rules_private\`, never committed):

1. `purge-paths.txt` (`526` active rules: `465` standard historical path candidates + `61` legacy pre-migration lesson-note aliases; synthetic fixtures `tests/fixtures/**` and `learning/notes/c2_owned_link/data/handshake_audit/selfcheck.hc22000` explicitly preserved).
2. `replace-strings.txt` (`610` active literal replacement rules for `--replace-text` and `--replace-message`, scrubbing the exposed Wi-Fi passphrase, real SSIDs/BSSIDs/MACs, `FLIP_*` device names, and workstation user paths).
3. `mailmap.txt` (`1` rule mapping personal `gmail.com` author/committer emails on all `51` commits to GitHub's noreply address).

Execute on a **fresh disposable bare mirror** outside the repository (never directly inside a live working copy):

```powershell
# Clone fresh bare mirror from the verified multi-branch bundle
git clone --mirror "C:\fg\backups\flippergotchi_multibranch_backup_2026-12-30.bundle" "C:\fg\sprint4_multibranch_filter_dryrun\mirror.git"
cd "C:\fg\sprint4_multibranch_filter_dryrun\mirror.git"

# Preserve ONLY the three canonical remote refs (master, develop, v1.0.0-alpha.1); prune local/swarm/codex/origin refs
$keep = @("refs/heads/master", "refs/heads/develop", "refs/tags/v1.0.0-alpha.1")
git for-each-ref --format="%(refname)" | Where-Object { $keep -notcontains $_ } |
  ForEach-Object { git update-ref -d $_ }
git symbolic-ref HEAD refs/heads/master

# Verify exact pre-filter refs (3 refs only)
git for-each-ref --format="%(refname) %(objecttype) %(objectname)"

# Run git-filter-repo 2.47.0 across all 3 preserved refs in one unified pass
python -m git_filter_repo --force --sensitive-data-removal `
  --invert-paths --paths-from-file "C:\fg\backups\filter_rules_private\purge-paths.txt" `
  --replace-text "C:\fg\backups\filter_rules_private\replace-strings.txt" `
  --replace-message "C:\fg\backups\filter_rules_private\replace-strings.txt" `
  --mailmap "C:\fg\backups\filter_rules_private\mailmap.txt"

# Verify object-graph integrity and multi-branch merge lineage
git fsck --full --no-reflogs
git for-each-ref --format="%(refname) %(objecttype) %(objectname)"
git merge-base --is-ancestor refs/heads/master refs/heads/develop
git merge-base --is-ancestor "refs/tags/v1.0.0-alpha.1^{commit}" refs/heads/master
git merge-base --is-ancestor "refs/tags/v1.0.0-alpha.1^{commit}" refs/heads/develop
git rev-parse "refs/heads/master^{tree}" "refs/heads/develop^{tree}" "refs/tags/v1.0.0-alpha.1^{tree}"
```

Confirm all three `git merge-base --is-ancestor` checks exit `0`, `refs/tags/v1.0.0-alpha.1` remains an annotated `tag`, and all three `^{tree}` OIDs match the pre-rewrite `^{tree}` OIDs from Phase 1 bit-for-bit.

### Phase 4 — Verify Rewritten Multi-Branch Mirror Locally Before Pushing

```powershell
# 1. Multi-ref + history audit directly against the bare rewritten mirror (from your tools repo)
python tools/audit_release_privacy.py `
  --root "C:\fg\sprint4_multibranch_filter_dryrun\mirror.git" `
  --refs refs/heads/master refs/heads/develop refs/tags/v1.0.0-alpha.1 `
  --history --fail-on-current-sensitive

# 2. Clone a disposable verification checkout and validate every canonical ref
git clone "C:\fg\sprint4_multibranch_filter_dryrun\mirror.git" "C:\fg\sprint4_multibranch_filter_dryrun\verify_checkout"
cd "C:\fg\sprint4_multibranch_filter_dryrun\verify_checkout"

foreach ($ref in @("master", "develop", "v1.0.0-alpha.1")) {
  git checkout $ref
  git rev-parse HEAD "HEAD^{tree}"
  python tools/check_no_secrets.py
  python tools/check_doc_links.py
  python tools/check_reward_parity.py
}

git checkout develop
python -B -m unittest discover -s tests -p "test_*.py" -v

# 3. Verify commit author hygiene & clean refs across all rewritten history
git log --all --format="%an <%ae>" | Sort-Object -Unique
git for-each-ref
```

Confirm `0` path candidates, `0` binary true-sensitive blobs, `0` commit-message hits, `0` personal-domain author commits, `0` cross-seed matches against original private seeds, and `0` effective leaks before pushing.

### Phase 5 — Controlled Multi-Branch Remote Push, GitHub Resync, and Local Worktree/Backup Restoration

1. **Freeze concurrent work** on `origin` and remove/pause all open local feature worktrees tied to pre-rewrite commits.
2. **Push all three rewritten canonical refs** from the verified mirror (using `git remote add origin https://github.com/haotianh9/flippergotchi.git` inside the mirror if `git-filter-repo` removed `origin` for safety):
   ```powershell
   cd "C:\fg\sprint4_multibranch_filter_dryrun\mirror.git"
   git remote add origin https://github.com/haotianh9/flippergotchi.git
   git push --force origin refs/heads/master:refs/heads/master refs/heads/develop:refs/heads/develop
   git push --force origin refs/tags/v1.0.0-alpha.1:refs/tags/v1.0.0-alpha.1
   git ls-remote origin
   ```
   Confirm `git ls-remote origin` lists **only** `HEAD`, `refs/heads/master`, `refs/heads/develop`, and `refs/tags/v1.0.0-alpha.1` (all matching the rewritten SHAs).
3. **Execute GitHub cleanup and CI/release resync (§5):** Delete all pre-rewrite Actions artifacts, workflow runs, and caches; delete stale pre-release `500097090`; trigger fresh 6-job CI on rewritten `master` and `develop`; inspect Issue `#1`/`#2` edit histories in GitHub Web UI; submit the GitHub Support unreachable-object purge citing `4fa3e70b1931f5fd4b69efd391a6f3a025f8631d`; and republish verified release assets matching the rewritten SHA.
4. **Fresh clone & post-push verification (NEVER merge old local history into rewritten history):**
   ```powershell
   # Move the old pre-rewrite local checkout & any old worktrees to an offline archive folder — do NOT git pull/merge into them
   git clone https://github.com/haotianh9/flippergotchi.git flippergotchi-clean
   cd flippergotchi-clean
   git fetch origin --tags
   git checkout -B develop origin/develop
   git merge-base --is-ancestor origin/master origin/develop
   python tools/audit_release_privacy.py `
     --refs origin/master origin/develop refs/tags/v1.0.0-alpha.1 `
     --history --fail-on-current-sensitive
   ```
5. **Recreate local worktrees & restore local ignored research originals:**
   - Remove stale pre-rewrite worktree directories (`git worktree prune` on any archived repo or delete obsolete scratch worktrees) and create new worktrees strictly from the fresh post-rewrite clone (e.g., `git worktree add ../fg-work-develop develop`). Never cherry-pick or merge pre-rewrite commits without re-auditing.
   - Restore local gitignored research archives (`experiments/`, `learning/`, `private/`, `tmp/`, `out/`, etc.) into the fresh local checkout from the verified offline archive (`C:\fg\backups\flippergotchi_local_originals_ede834f_2026-12-28.zip` or its refreshed pre-rewrite successor) using `tools/backup_local_originals.py restore-verify --archive ... --manifest ... --restore-dir .` (without `--cleanup`), then confirm `git status` shows **zero untracked leaks** (all restored originals stay strictly gitignored) and re-run `python tools/audit_release_privacy.py --fail-on-current-sensitive`.
6. **Close governance gates:** Record credential-rotation confirmation (§4), post-rewrite fresh-clone verification, and [RC7 licensing sign-off](../THIRD_PARTY_NOTICES.md) in [docs/first_public_release.md](first_public_release.md).

---

## 7. Ongoing Prevention Controls

- Keep raw captures, device configs (`wifi_profiles*.txt`, `active_targets.txt`, `router_speed_test.txt`), editor undo files (`*.un~`), generated PDFs, `tmp/`, `out/`, and `private/` strictly gitignored.
- Run `python tools/audit_release_privacy.py --refs refs/heads/master refs/heads/develop --fail-on-current-sensitive` alongside `python tools/check_no_secrets.py` before every release candidate freeze.
- Never print raw matched candidate values or private filter rules in CI logs, reports, or commits; review detailed JSON inventories strictly on a private workstation.
