# Publication Privacy, Metadata, and Git-History Audit (RC6)

**Owner decision (2026-12-28):** formal Git-history sanitation of this same repository is approved. Execute the live owner-only procedure after RC1-2/rights-cleared source freeze, refresh and verify all local originals and Git backups and the disposable rewrite at the exact final refs. M25's successful backup/dry-run is prior evidence. Rotate exposed credentials now. Do not infer publication approval or authorization for agents to force-push; retain private visibility, preserve attribution, reconcile draft provenance and rebuild/revalidate after rewrite. See [current release work order](first_public_release.md).

> **RC6 GO/NO-GO STATUS (2026-12-28, audited at `78dced9`): NO-GO — Repository MUST remain Private.**
>
> All **non-destructive RC6 readiness proofs** are now complete and verified at `78dced9`:
> 1. Current working tree (`885` tracked files, `27` binary/media assets) passes `tools/audit_release_privacy.py --fail-on-current-sensitive` with **`0` true-sensitive leaks** and **`0` metadata leaks**.
> 2. **Local ignored/untracked originals backup + clean-temp restore proof** completed via [`tools/backup_local_originals.py`](../tools/backup_local_originals.py): **`13,679 / 13,679`** files (`1,163,853,223 B` uncompressed → `152,671,405 B` ZIP) archived outside Git with SHA-256 manifest & sidecar, extracted into a clean temporary directory, verified for **100% file-count and SHA-256 parity against live source files (`0` mismatches)**, and cleanly removed (§1.1).
> 3. **Refreshed `78dced9` offline Git mirror + complete bundle + disposable `git-filter-repo 2.47.0` dry-run** confirmed `git fsck --full` clean, `git bundle verify` okay (`2,939,545 B`), exact `HEAD` tree OID parity (`4d95cee96508c046d8bb673189f2e29ea4650e3a`, `885/885` entries identical), and **`0` effective true-sensitive leaks** across `HEAD`, all `206` rewritten commits, and all `2,485` reachable blobs, including **`0` cross-seed matches** against all original unrewritten private seeds (§1.2).
> 4. **Read-only GitHub cleanup inventory** via `gh api` recorded exact counts (`134` workflow runs, `279` active Actions artifacts, `1` Actions cache, `2` open issues / `5` comments, `0` PRs, `1` draft pre-release, `0` deletions performed) and ready-to-run owner cleanup commands (§5).
>
> **Why RC6 stays NO-GO until owner execution:** Live repository history on `master` / `origin` has **not** been rewritten, exposed Wi-Fi credentials have **not** been confirmed rotated by the owner, pre-rewrite GitHub Actions runs/artifacts/caches have **not** been deleted, the staged draft pre-release (`v1.0.0-alpha.1-rc1.1-draft`) still targets pre-rewrite commit `283c3b9`, and no post-rewrite fresh-clone audit has run yet. Automated agents MUST NOT execute destructive history rewrites, force-pushes, GitHub deletions, or visibility changes.

Preserve this repository, its non-sensitive engineering history, and its scientific summaries. Do **not** create a replacement repository by default, and do **not** run destructive Git history rewrites without first verifying both the offline Git backup and the local ignored/untracked originals archive. Keep all original raw research data locally in gitignored paths (`private/`, `experiments/`, `learning/`, `pentest/`, `tmp/`, `out/`) and protected offline storage — never in a public Git branch.

---

## 1. Current RC6 Verification Snapshot at `78dced9` (2026-12-28)

### 1.1 Verified Local Ignored/Untracked Originals Backup & Clean-Temp Restore Proof

Git mirror/bundle verification alone does **not** back up gitignored or untracked research data. To guarantee zero data loss prior to any owner-executed history rewrite, [`tools/backup_local_originals.py`](../tools/backup_local_originals.py) (unit-tested in [`tests/test_backup_local_originals.py`](../tests/test_backup_local_originals.py)) was executed read-only against the live working repository at `78dced9950cb5ba773dc58bc34079aed895cb8be` to archive every gitignored/untracked original research, experiment, learning, private, flasher-stage, and local-config file strictly outside Git:

| Artifact (stored strictly outside Git under `C:\fg\backups\`) | Size (B) | SHA-256 | Notes |
| --- | ---: | --- | --- |
| `C:\fg\backups\flippergotchi_local_originals_2026-12-28.zip` | `152,671,405` (`145.60 MiB`) | `9f61c3957da2a0a2a76aeb3b9047cdad6dd30c12754a35df6e913f27096bbd0d` | `ZIP_DEFLATED` (`13,679` files; `1,163,853,223 B` / `1.08 GiB` uncompressed) |
| `C:\fg\backups\flippergotchi_local_originals_2026-12-28.manifest.json` | `4,291,718` | `a7cb2f1fd5e0463a5cf96f65acca89c3d5eb68505bf5fec78f3d5c3cf0dcbcfc` | Per-file path, byte size, SHA-256, category, and explicit exclusion audit (`verified=true`) |
| `C:\fg\backups\flippergotchi_local_originals_2026-12-28.sha256` | `234` | *(sidecar)* | Standard `sha256sum` lines covering both `.zip` and `.manifest.json` |
| `C:\fg\backups\flippergotchi_local_originals_2026-12-28.restore_receipt.json` | `792` | *(receipt)* | Machine-readable proof of clean-temp extraction + 100% source SHA-256 parity |

**Archived original data breakdown (`13,679` files, `1,163,853,223 B` uncompressed):**

| Category | Files | Uncompressed Size (B) | Scope |
| --- | ---: | ---: | --- |
| `experiments` | 4,843 | 470,967,335 | `ab_multilocation/`, `device_archive/`, `esp32_usb/`, `flipper_sd/`, `scheduler_optimization/`, `sdr_integration/`, `uart_stress/`, `walk_survey/` |
| `tmp/archive` | 6,052 | 428,389,001 | Historical archived debug probes, legacy `out`, `s3_backup_2026-12-25`, `rf_sim_demo`, `espsdr_flipper_*` |
| `tmp/runs` | 2,010 | 249,234,493 | Raw `2026-12-s2/` and `2026-12-s3-unified/` hardware transcripts & JSONLs |
| `learning` | 263 | 5,089,589 | `learning/evidence/`, `learning/lesson_notes/`, `learning/notes/` raw files |
| `private` | 463 | 4,167,347 | `private/recovered-history/` (plus `config/`, `notes/`, `recovered/`, `reports/` if populated) |
| `release` | 17 | 3,673,881 | Local `release/esp_flasher/` staging bundles |
| `tmp/esp_flasher` | 16 | 2,168,202 | Protected restore/flash staging (`marauder_restore_stage/`, `espsdr_s2/`, `uart_stress*`) |
| `docs` | 1 | 153,135 | Local compiled `docs/flippergotchi_report.pdf` |
| `out` | 12 | 9,253 | Legacy `out/` `.log` / `.err.log` captures |
| `tmp` | 1 | 834 | `tmp/README.txt` |
| `local_config` | 1 | 153 | `.vscode/settings.json` |
| **Total Archived** | **13,679** | **1,163,853,223** | `pentest/` currently has `0` ignored/untracked files (auto-included if present) |

**Explicitly excluded pure regenerable caches/builds (zero silent omissions):**
- **Pure regenerable caches & build artifacts (`17,549` files, `4,075,235,890 B`):** `.tooling/` local Arduino/ESP toolchain downloads (`17,507` files, `3,987,561,814 B`), `firmware/**/build/` outputs (`25` files, `86,253,598 B`), `firmware/flipper_app/dist/` (`2` files, `898,776 B`), `__pycache__/*.pyc` (`14` files, `419,519 B`), and `firmware/flipper_app/.vscode/compile_commands.json` (`1` file, `102,183 B`).
- **Clean nested Git repositories (`17` repos, `0` dirty entries):** `16` clean upstream library/SDK clones under `.tooling/` (`15` Arduino libraries + `.tooling/esp-csi`) and `1` clean fork clone at `firmware/esp32_firmware/ESP32Marauder` (`HEAD=c9052f2f723c...`, `dirty_entries=0`).
- **Excluded symlinks:** `0`.

**Actual Clean-Temp Restoration Demonstration (2026-12-27T23:41:40Z):**
- Command executed:
  ```powershell
  python tools/backup_local_originals.py restore-verify `
    --archive C:\fg\backups\flippergotchi_local_originals_2026-12-28.zip `
    --restore-dir C:\fg\backups\restore_test_2026-12-28 `
    --compare-source <parent-repo> `
    --cleanup `
    --receipt-out C:\fg\backups\flippergotchi_local_originals_2026-12-28.restore_receipt.json
  ```
- **Verified result:** `verified=true`, `expected_file_count = extracted_file_count = restored_disk_file_count = source_files_verified = 13,679`, `total_bytes_verified = 1,163,853,223 B`, **`mismatch_count = 0`**, `cleanup_completed = true` (`C:\fg\backups\restore_test_2026-12-28` confirmed removed on disk).

### 1.2 Refreshed `78dced9` Offline Git Mirror, Bundle, and Disposable `git-filter-repo 2.47.0` Dry-Run

Prior M24 dry-run evidence ([M24 report §9.4](../experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md#94-rc6-verified-offline-backup--disposable-git-filter-repo-dry-run)) tested an earlier snapshot (`173` rewritten commits). On `2026-12-28`, the offline Git backup and disposable `git-filter-repo 2.47.0` dry-run were refreshed directly against **`78dced9950cb5ba773dc58bc34079aed895cb8be`** (live repository and `origin` left 100% untouched; `0` force-pushes):

- **Offline bare mirror (`C:\fg\backups\flippergotchi_backup_2026-12-28.git`):** `HEAD=78dced9950cb5ba773dc58bc34079aed895cb8be`, `10/10` refs identical to the parent repository, `git fsck --full --no-reflogs` exit `0`.
- **Complete Git bundle (`C:\fg\backups\flippergotchi_backup_2026-12-28.bundle`):** `2,939,545 B` (`2.80 MiB`), `14` refs (`10` repository refs + `HEAD` + `3` linked worktree `HEAD`s), `git bundle verify` okay (`The bundle records a complete history.`), SHA-256 `9a4c6f50f4838327837cdf3bb14bacb89be62cd010819c7df5e8ba47276e3bbd` (sidecar `flippergotchi_backup_2026-12-28.bundle.sha256`).
- **Disposable `git-filter-repo 2.47.0` dry-run (`C:\fg\backups\flippergotchi_sanitized_dryrun_78dced9.git` → checkout `C:\fg\backups\flippergotchi_sanitized_checkout_78dced9`):**
  - Pruned `9` non-`master` refs (leaving `refs/heads/master` only), applied offline private rules from `C:\fg\backups\filter_rules_private\` (`526` purge-path rules, `610` replace-text/replace-message rules, `1` mailmap rule — kept strictly offline, never committed or printed).
  - Rewrote `234` parsed commits into `206` non-empty commits (`28` empty commits dropped; first changed commit `4fa3e70b1931f5fd4b69efd391a6f3a025f8631d`; rewritten `HEAD=ba6524e8321c8720260304b847797eb72d4cd75d`); `git fsck --full --no-reflogs` exit `0`.
  - **Exact `HEAD` tree OID parity vs `78dced9`:** Parent `78dced9` and rewritten `ba6524e8321c` share identical `HEAD^{tree}` OID **`4d95cee96508c046d8bb673189f2e29ea4650e3a`** (**`885/885`** tracked entries identical, `0` added, `0` removed, `0` content diffs).
  - **Integrity checks on sanitized checkout:** `check_doc_links.py` OK (`173` md), `check_no_secrets.py` OK (`810` text files), `check_reward_parity.py` OK, `audit_release_privacy.py --fail-on-current-sensitive` exit `0`.

| Audit Metric (`tools/audit_release_privacy.py --history`) | Current Unrewritten `78dced9` | Disposable Sanitized Dry-Run (`ba6524e8321c`) | Status |
| --- | ---: | ---: | --- |
| Current tracked files (`HEAD`) | `885` | `885` | Exact `HEAD^{tree}` OID parity (`4d95cee9...`) |
| Current-tree path candidates | `0` | `0` | Clean |
| Current-tree true-sensitive findings | `0` | `0` | Clean (`349` benign false positives) |
| Current-tree binary/media metadata assets / sensitive | `27` / `0` | `27` / `0` | Clean (`8` PNGs, `18` SVGs, `1` synthetic PCAP) |
| Reachable commits (all local refs / `master`) | `236` (`234` on `master`) | `206` | `28` empty history-purge commits dropped |
| Reachable Git blobs | `2,808` | `2,485` | `323` sensitive/obsolete blobs removed |
| Nonstandard refs (`refs/codex/...`, etc.) | `1` (`10` refs total) | `0` | All `9` non-`master` refs pruned |
| Historical sensitive path candidates | `465` | `0` | All `526` purge-path rules cleared |
| Historical binary true-sensitive blobs (raw `.log`/`.un~`) | `110` (`119` total) | `0` | `9` benign blobs remain (`8` PNGs + `1` synthetic PCAP) |
| Historical text true-sensitive blobs (fast scanner) | `366` | `27` *(all benign)* | **`0` effective leaks** (see audit note below) |
| Historical commit-message sensitive hits | `5` | `0` | All `5` scrubbed via `--replace-message` |
| Personal-domain author commits (`gmail.com`) | `44` | `0` | `206/206` placeholder/noreply via `--mailmap` |
| Cross-seed matches vs original unrewritten private seeds (`121` MACs, `5` targets, `2` values, `1` cred, `1` user) across all `2,485` blobs & `206` commit messages | *(source of seeds)* | **`0`** | **Zero original private seeds survive anywhere** |
| Effective true-sensitive leaks in rewritten history | — | **`0`** | All `27` fast-scanner blob hits audited benign (see note below) |

> **Audit note on the `27` fast-scanner historical blob hits in `ba6524e8321c`:** Independent line-level re-verification confirmed **`0` effective true-sensitive leaks**: `9` M24 `.c`/`.py` blobs (`flippergotchi.c`, `run_rc1_endurance.py`, `test_rc1_tx_suite.py`, `wifi_softap_peer_test.py`) reference only the standard ESP-IDF SoftAP default `192.168.4.1` (`0` hits in full `scan_text_content()`); `16` historical lesson-note markdown blobs contain prose only (`0` hits in `scan_text_content()`); `1` historical `Agent.md` cites only synthetic Wireshark pseudo-PCAP `10.70.1.x`/`10.70.6.x` examples; and `1` pre-rename `learning/tools/audit_handshake.py` triggers on a 7-character Python identifier.

---

## 2. Historical Baseline Audit at `98fb62a` (Preserved for Traceability)

Audited read-only via `python tools/audit_release_privacy.py --history` (and cross-checked against `tools/audit_public_release.py` and `tools/check_no_secrets.py`). Raw secret/identifier values are **never** printed or written into reports. *(The two current-tree ESP32-S3 MAC findings below were resolved in M24 before `78dced9`; they are preserved here as historical audit context.)*

### 2.1 Historical Working Tree Snapshot (`98fb62a`, `854` tracked files)

| Check Surface | Count | True Sensitive | Benign False Positive | Disposition |
| --- | ---: | ---: | ---: | --- |
| Tracked file paths | 854 | 0 | 0 | Clean — zero tracked raw logs, config exports, memory files, or `.un~` files at HEAD |
| Text content (UTF-8 + UTF-16LE) | 852 | **2** *(fixed in M24)* | 219 | Historical: 2 real ESP32-S3 hardware MAC occurrences (resolved prior to `78dced9`) |
| Correlated historical private seeds | 852 | 0 | 0 | Clean — zero historical SSIDs, BSSIDs, target configs, or plaintext credentials survive in HEAD |
| Binary / image / SVG / PCAP / PDF metadata | 20 | 0 | 20 | Clean (`27` clean assets at `78dced9` including 7 sanitized Flipper screenshots) |

### 2.2 Resolved Historical Current-Tree Findings (`98fb62a` → Fixed in M24)

| File & Line (at `98fb62a`) | Category | Classification | Resolution |
| --- | --- | --- | --- |
| `docs/rf_characterization_campaign.md:226` | `real_hardware_mac` | True sensitive (real Espressif-OUI S3 hardware MAC) | **Fixed in M24** (replaced with redacted placeholder; `0` findings at `78dced9`) |
| `docs/sdr_lte_integration_plan.md:571` | `real_hardware_mac` | True sensitive (same real Espressif-OUI S3 hardware MAC) | **Fixed in M24** (replaced with redacted placeholder; `0` findings at `78dced9`) |

**Benign false positives explicitly classified in the current tree (`349` at `78dced9`; `219` at `98fb62a`):**
- **Dev-bench directory convention (`C:\fg\...`):** Non-personal root bench path used by maintainer build docs; contains no Windows username, though RC2/RC5 clean builds and public quickstart must never require it.
- **RFC 7042 / documentation / broadcast / null MACs:** `02:00:00:00:00:01`, `02:00:00:00:00:aa`, `02:11:22:33:44:55`, `aa:bb:cc:dd:ee:ff`, `aa:bb:cc:dd:ee:01/02`, `00:00:00:00:00:00`, `ff:ff:ff:ff:ff:ff`.
- **Synthetic pseudo-PCAP & standard SoftAP IPs (`10.70.1.1`, `10.70.6.1`, `10.70.255.1`, `192.168.4.1`):** Hardcoded synthetic IPv4 headers in `analysis/export_wireshark.py` / `.workbuddy-ai/skills/analyze-logs/SKILL.md` and standard ESP-IDF SoftAP default gateway `192.168.4.1`.
- **Code format templates & scanner fixtures:** Format strings (`primary_ssid=%s`, `target_ip=%s`) in Flipper services, placeholder email `test@example.invalid`, and intentional scanner unit tests in `tests/`.
- **Legal copyright & repository URL attribution:** Maintainer name in `LICENSE` (`Copyright (c) 2026 Haotian Hang`) and public repository owner slug `haotianh9`.
- **Two UTF-16LE JSON summaries previously skipped as binary:** `learning/evidence/manual_reconnect_primary_2026-06-17/raw_pcap_summary.json` and `learning/notes/c1_rf_discovery/data/raw_80211/raw_2026-06-08/pcap_summary.json` were decoded as UTF-16LE and verified to contain only aggregate packet-type counters and a legacy repo-relative filename — zero sensitive identifiers.

### 2.3 Current-Tree Binary, Image, SVG, PCAP, and PDF Metadata Audit (`27` assets at `78dced9`)

| Asset(s) | Format | Metadata Inspected | Classification | Notes |
| --- | --- | --- | --- | --- |
| `firmware/flipper_app/flippergotchi.png` (220 B) | PNG (10x10 1-bit) | Chunks: `IHDR`, `gAMA`, `eXIf` (56 B), `IDAT`, `IEND`. Parsed TIFF/ExifIFD tags: `PixelXDimension=10` (`0xA002`), `PixelYDimension=10` (`0xA003`) only. | **Benign clean** | Zero camera/software/author/GPS/timestamp tags. Stripping `eXIf` is optional hygiene. |
| `docs/assets/screenshots/*.png` (7 files) | PNG (128x64 Flipper RPC UI) | Chunks: `IHDR`, `IDAT`, `IEND` only (`0` EXIF/`tEXt`/`zTXt`/`iTXt`/`tIME` chunks). | **Benign clean** | Added in M24; visually verified zero private SSIDs/MACs. |
| `tests/fixtures/minimal_run/raw_frames/session_901.pcap` (71 B) | PCAP (802.11) | Single synthetic beacon frame: MAC `02:00:00:00:00:01`, SSID `FG-TEST`. | **Benign clean** | Deterministic synthetic fixture. |
| `experiments/sdr_integration/reports/**/*.svg` (18 files) | SVG | Scanned for `<metadata>`, `<desc>`, comments, Inkscape/Sodipodi export paths, workstation paths. | **Benign clean** | Zero metadata elements or paths across all 18 figures. |
| Tracked `.pdf` / `.jpg` / `.jpeg` files (0 files) | PDF / JPEG | `docs/flippergotchi_report.pdf` is gitignored; `tools/audit_release_privacy.py` inspects PDF `/Info` + XMP and JPEG EXIF/COM/XMP automatically if any are added later. | **None tracked** | Keep generated PDFs untracked or scrub `/Author`/`/Creator` before publishing. |

---

## 3. Reachable Unrewritten Git-History Surface (Why Live Rewrite Is Required)

The expanded single-pass history audit (`201` commits at `98fb62a`, growing to `234` commits on `master` / `236` across all `10` local refs at `78dced9` without altering the historical sensitive root commits) identified `465` standard historical path candidates (expanded to `526` rules including `61` legacy pre-migration lesson-notes path aliases uncovered during the dry-run), `110` true-sensitive binary blobs, `5` commit messages carrying exposed values, and `44` personal-domain author commits (`43` at `98fb62a`):

### 3.1 Historical Path Candidates (`465` standard + `61` legacy aliases = `526` purge rules)

| Category | Count | Scope / Examples | History-Rewrite Action |
| --- | ---: | --- | --- |
| `raw_evidence` | 254 | Raw `.log`, `.ndjson`, `.jsonl`, `.pcap`, `.hc22000` under `experiments/`, `learning/`, `pentest/` (excluding exempt synthetic fixture `selfcheck.hc22000`) | **PURGE** via `git-filter-repo --invert-paths` |
| `private_debug_or_config` | 175 | `start_debug.txt` (136+), `active_targets.txt` (real primary/secondary SSID/BSSID), `router_speed_test.txt` (real local IP) | **PURGE** via `git-filter-repo --invert-paths` |
| `private_agent_record` | 20 | `.workbuddy-ai/memory/*` (19 files) + `.workbuddy-ai/tmp_*` (1 temporary map) | **PURGE** via `git-filter-repo --invert-paths` |
| `private_scratch_or_build` | 13 | Legacy `out/*` scratch capture logs | **PURGE** via `git-filter-repo --invert-paths` |
| `secret_file_candidate` | 1 | `experiments/flipper_sd/devrun_2026-10-17_101533_Auto/flippergotchi/wifi_profiles.txt` (confirmed plaintext Wi-Fi passphrase!) | **PURGE** + **ROTATE CREDENTIAL** |
| `editor_undo_artifact` | 2 | `..gitignore.un~`, `.README.md.un~` (binary Vim persistent undo files in early history) | **PURGE** via `git-filter-repo --invert-paths` |
| Legacy pre-migration path aliases | 61 | Pre-reorganization lesson-note capture path aliases uncovered in dry-run verification | **PURGE** via `git-filter-repo --invert-paths` |

### 3.2 Complete Breakdown of the `114` Historical Binary / Non-UTF8 Objects (Pre-Rewrite)

| Object Type | Count | Classification | Action |
| --- | ---: | --- | --- |
| Raw serial `.log` blobs (non-UTF8 bytes) | 82 | **True sensitive** (raw capture logs) | **PURGE** (covered by `raw_evidence` path purge) |
| Raw serial `.log` blobs (embedded NUL bytes) | 26 | **True sensitive** (raw capture logs) | **PURGE** (covered by `raw_evidence` path purge) |
| Binary Vim undo files (`..gitignore.un~`, `.README.md.un~`) | 2 | **True sensitive** (editor history artifact) | **PURGE** (covered by `purge-paths.txt`) |
| UTF-16LE JSON summaries (`raw_pcap_summary.json`, `pcap_summary.json`) | 2 | **Benign** (decoded as UTF-16LE; aggregate counts only) | Retain |
| `firmware/flipper_app/flippergotchi.png` | 1 | **Benign** (10x10 icon; EXIF has dimensions only) | Retain |
| `tests/fixtures/minimal_run/raw_frames/session_901.pcap` | 1 | **Benign** (synthetic fixture: `02:00:00:00:00:01`, `FG-TEST`) | Retain |
| **Total reconciled** | **114** | **110 purge / 4 benign** *(+7 clean M24 PNGs in sanitized dry-run)* | — |

### 3.3 Historical Text Blobs, Commit Messages, Author Metadata, and Refs

- **Historical text blobs (pre-rewrite):** True-sensitive classes across history include plaintext Wi-Fi profile credential hits, historical configured-target hits (early `app_config.h` compile-time defaults and target exports), private SSID value hits, captured MAC hits, workstation user-path hits, `FLIP_*` device-name hits, and real WPA handshake records.
- **CRITICAL — 5 Historical Commit Messages Contain Exposed Values:**
  Commit-message correlation identified **5 commits** whose commit messages themselves contain exposed target/MAC/credential values:
  - `c53df16ab5` (2026-10-17) — **`historical_plaintext_profile_credential_match`**
  - `f86a47a254` (2026-10-17) — `historical_configured_target_match`, `historical_private_value_match`
  - `116b5fd452` (2026-10-18) — `historical_configured_target_match`, `historical_private_value_match`
  - `6c71f1b770` (2026-10-18) — `historical_capture_mac_match`, `historical_configured_target_match`, `historical_private_value_match`, `mac_like`
  - `751caa9979` (2026-10-18) — `historical_capture_mac_match`, `historical_configured_target_match`, `historical_private_value_match`, `mac_like`
  > Because these values appear in commit messages, `--invert-paths` alone is **insufficient** — the rewrite MUST include `--replace-message` (and `--replace-text` for historical `app_config.h` defaults and surviving docs/reports). Both were verified clean (`0` hits) in §1.2.
- **Commit Author Email Metadata:** `44` commits on `master` at `78dced9` (`43` at `98fb62a`) carry a personal `gmail.com` email address; all `44` mapped cleanly to `0` personal-domain commits via `--mailmap` in §1.2.
- **Non-Standard Local Ref:** `refs/codex/turn-diffs/checkpoints/...` and local `swarm-*` branch refs exist in the local repository only (`git ls-remote origin` confirmed only `HEAD` and `refs/heads/master`). Prune all non-`master` refs in the disposable rewrite mirror before force-pushing.

### 3.4 Historical Cleanup Milestones Preserved

- **First cleanup (2026-12-26, [CI run 51990160511](https://github.com/haotianh9/flippergotchi/actions/runs/51990160511)):** Removed 165 tracked `.log`/`.ndjson` files (~3.04 MB), 19 `.workbuddy-ai/memory/` files, and 1 temporary evidence map from HEAD; replaced real AP identifier in `selfcheck.hc22000` with a fictional known-answer fixture; cleared compile-time target SSID/BSSID defaults in `app_config.h`.
- **Second cleanup (2026-12-26):** Removed 136 `start_debug.txt` files, 2 `active_targets.txt` files, and 1 `router_speed_test.txt` file (139 files total) from HEAD; anonymized AP tables across 9 JSON/Markdown/LaTeX analysis reports to report-local ordinal labels while preserving numerical measurements.

---

## 4. Credential-Rotation Checklist (Owner Action Required)

Complete every applicable item before flipping repository visibility:

- [ ] **Rotate the historically exposed Wi-Fi passphrase** committed in `experiments/flipper_sd/devrun_2026-10-17_101533_Auto/flippergotchi/wifi_profiles.txt` (and referenced in commit `c53df16ab5`). Treat it as permanently compromised even after history rewriting.
- [ ] **Audit password reuse:** Verify the exposed Wi-Fi passphrase is not reused on any router admin portal, SSH key, email, GitHub, or cloud account; rotate anywhere reused.
- [ ] **Update local device configs:** Re-provision Flipper SD `wifi_profiles.txt` and `active_targets.txt` with rotated credentials (kept strictly outside Git and gitignored).
- [ ] **Review GitHub tokens / SSH keys / Actions secrets:** Confirm zero PATs (`ghp_`, `github_pat_`), AWS keys (`AKIA`), or private keys ever appeared in commits, `.env` files, or Actions logs (current scanner confirmed `0` in HEAD and history).
- [ ] **Record completion date privately** (never copy rotated or legacy secret values into repository files or commit messages).

---

## 5. GitHub-Side Cleanup Inventory & Checklist (Read-Only Audit at `78dced9`)

Changing a private GitHub repository to public immediately exposes its historical GitHub Actions workflow runs, logs, retained artifacts, caches, issues, comments, and PRs. Read-only inspection of `haotianh9/flippergotchi` via authenticated `gh api` on `2026-12-28` (`0` items modified or deleted) established the exact cleanup inventory:

| GitHub Surface (`haotianh9/flippergotchi`) | Verified Count (2026-12-28) | Details / Privacy Check | Required Owner Action Before Public Flip |
| --- | ---: | --- | --- |
| Repository visibility & features | **Private** | `default_branch=master`, `has_wiki=false`, `has_discussions=false`, `deployments=0`, `environments=0` | Keep **Private** until every RC6/RC7/RC9 gate is signed off |
| Remote Git refs (`git ls-remote origin`) | **2** (`1` branch, `0` tags) | `HEAD` & `refs/heads/master` at `78dced9950cb...`; zero stale `swarm-*` / `codex` remote refs | Confirm only clean rewritten `master` (+ approved tag) after rewrite |
| Actions workflow runs | **134** | `127` `CI: FAP build and repository integrity`, `6` `CI: FAP build, S3 unified build, and repository integrity`, `1` `.github/workflows/build.yml`; `2026-11-18T20:04:55Z` (`44387206895`, `67b9281`) → `2026-12-27T23:14:09Z` (`52186559618`, `78dced9`) | **DELETE all pre-rewrite runs** (deleting a run deletes its logs; re-run CI fresh on rewritten `master`) |
| Actions artifacts | **279** (`279` active, `0` expired) | `31,789,454 B` (`30.32 MiB`) total across pre-rewrite runs | **DELETE all pre-rewrite artifacts** (verify `0` remaining after run deletion) |
| Actions caches | **1** | ID `10747649602`, ref `refs/heads/master`, key `Linux-fbt-toolchain-39`, `303,679,102 B` (`289.61 MiB`) | **DELETE** pre-rewrite cache so post-rewrite CI populates cleanly |
| Issues & issue comments | **2** open / `0` closed (**5** comments) | `#1` (`3` comments, `2026-11-19`), `#2` (`2` comments, `2026-12-26`); read-only scan of all titles/bodies/comments vs full historical private seeds returned **`0` true-sensitive findings** | Owner verifies **comment edit histories** in GitHub UI (API returns current body only) |
| Pull requests | **0** | `0` open, `0` closed, `0` PR comments | None |
| Releases / draft releases | **1** draft / `0` published | ID `500097090`, tag `v1.0.0-alpha.1-rc1.1-draft`, `draft=true`, `prerelease=true`, `target_commitish=283c3b947510...`, `8` assets; title/body scan returned **`0` true-sensitive findings** | **DELETE or recreate** after live history rewrite & fresh post-rewrite CI build so release assets/provenance point to rewritten `master` |

### Owner-Executed GitHub Cleanup Checklist & Ready-to-Run `gh` Commands

> **STRICT RULE:** Execute these deletion commands **only after** completing Phase 5 live history rewrite on `origin`, and **never** from an automated agent without explicit owner execution.

- [ ] **1. Delete all pre-rewrite Actions artifacts (`279` active) and workflow runs (`134` total):**
  ```powershell
  # Preview counts first (read-only)
  gh api --paginate repos/haotianh9/flippergotchi/actions/artifacts --jq '.artifacts[] | [.id, .name, .created_at]'
  gh api --paginate repos/haotianh9/flippergotchi/actions/runs --jq '.workflow_runs[] | [.id, .head_sha, .created_at, .name]'

  # Delete all pre-rewrite Actions artifacts
  gh api --paginate repos/haotianh9/flippergotchi/actions/artifacts --jq '.artifacts[].id' |
    ForEach-Object { gh api -X DELETE "repos/haotianh9/flippergotchi/actions/artifacts/$_" }

  # Delete all pre-rewrite workflow runs (also removes associated job logs)
  gh api --paginate repos/haotianh9/flippergotchi/actions/runs --jq '.workflow_runs[].id' |
    ForEach-Object { gh api -X DELETE "repos/haotianh9/flippergotchi/actions/runs/$_" }
  ```
- [ ] **2. Delete pre-rewrite Actions cache (`1` cache, ID `10747649602`):**
  ```powershell
  gh api --paginate repos/haotianh9/flippergotchi/actions/caches --jq '.actions_caches[].id' |
    ForEach-Object { gh api -X DELETE "repos/haotianh9/flippergotchi/actions/caches/$_" }
  ```
- [ ] **3. Reconcile staged draft pre-release (`ID 500097090`, targeting pre-rewrite `283c3b9`):**
  ```powershell
  # Delete pre-rewrite staging draft before cutting a post-rewrite release from fresh CI artifacts
  gh api -X DELETE repos/haotianh9/flippergotchi/releases/500097090
  ```
- [ ] **4. Verify Issue `#1` & `#2` edit histories in GitHub web UI:** Confirm no deleted/edited comment revision ever contained raw SSIDs, MACs, credentials, or workstation paths; delete any sensitive edit revision if present.
- [ ] **5. Request GitHub Support Cache Purge:** After force-pushing rewritten history, old unreachable commit SHAs can remain accessible via direct URL or cached views until garbage-collected. Contact GitHub Support per [GitHub sensitive-data removal docs](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository) citing first changed commit `4fa3e70b1931f5fd4b69efd391a6f3a025f8631d` (and pre-rewrite sensitive commits such as `c53df16ab5`).
- [ ] **6. Re-verify zero residual pre-rewrite objects & run fresh CI:** Confirm `gh api repos/haotianh9/flippergotchi/actions/runs` shows only post-rewrite runs, `git ls-remote origin` lists only intended branches/tags, and review [GitHub visibility settings](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility) before the final RC9 flip.

---

## 6. Owner-Executed Offline Backup & `git-filter-repo` Runbook

> **STRICT RULE:** Automated agents MUST NOT execute live history rewrites, force pushes, GitHub deletions, or visibility changes. The repository owner executes this runbook on an authenticated local workstation after verifying every input file.

### Phase 1 — Verify Independent Offline Backups (Zero Data Loss)

Confirm **both** independent offline backups exist outside the checkout on protected/encrypted storage and match the final pre-rewrite `HEAD` commit:

```powershell
# 1A. Archive + SHA-256 manifest + clean-temp restore proof of all gitignored/untracked local originals
python tools/backup_local_originals.py backup --repo . --out "D:/private-backups/flippergotchi_local_originals.zip"
python tools/backup_local_originals.py restore-verify `
  --archive "D:/private-backups/flippergotchi_local_originals.zip" `
  --restore-dir "D:/private-backups/restore_verify_tmp" `
  --compare-source . --cleanup `
  --receipt-out "D:/private-backups/restore_receipt.json"

# 1B. Verified full Git mirror + complete bundle (also supported via tools/preserve_private_evidence.py)
python tools/preserve_private_evidence.py --repo . backup --destination "D:/private-backups/flippergotchi-pre-public"
```

Confirm `"verified": true` in both `backup-manifest.json` and `restore_receipt.json` (and `mismatch_count == 0`) before touching any Git refs. Never push `.bundle`, `.git` mirrors, or local-originals `.zip` files to GitHub.

### Phase 2 — Verify Final Pre-Rewrite Tree Cleanliness

```powershell
python tools/audit_release_privacy.py --fail-on-current-sensitive
python tools/check_no_secrets.py
python tools/check_doc_links.py
```

### Phase 3 — Disposable Mirror Rewrite with `git-filter-repo` (`>= 2.47`)

Use the three offline private rule files stored strictly outside the repository (e.g., `C:\fg\backups\filter_rules_private\` or `D:/private-backups/filter-rules/`, never committed):

1. `purge-paths.txt` (`526` active rules: `465` standard historical path candidates + `61` legacy pre-migration lesson-note aliases; synthetic fixtures `tests/fixtures/**` and `learning/notes/c2_owned_link/data/handshake_audit/selfcheck.hc22000` explicitly preserved).
2. `replace-strings.txt` (`610` active literal replacement rules for `--replace-text` and `--replace-message`, scrubbing the exposed Wi-Fi passphrase, real SSIDs/BSSIDs/MACs, `FLIP_*` device names, and workstation user paths).
3. `mailmap.txt` (`1` rule mapping personal `gmail.com` author/committer emails on all `44` commits to GitHub's noreply address).

Execute on a **fresh disposable bare mirror** first (never on your only working copy):

```powershell
# Clone fresh bare mirror from the verified offline bundle or bare mirror
git clone --mirror "D:/private-backups/flippergotchi-pre-public/history.bundle" "D:/tmp/fg-rewrite.git"
cd "D:/tmp/fg-rewrite.git"

# Prune all non-master local/tool/swarm refs before rewriting
git for-each-ref --format="%(refname)" | Where-Object { $_ -ne "refs/heads/master" } |
  ForEach-Object { git update-ref -d $_ }
git symbolic-ref HEAD refs/heads/master

# Run git-filter-repo 2.47.0
python -m git_filter_repo --force --sensitive-data-removal `
  --invert-paths --paths-from-file "D:/private-backups/filter-rules/purge-paths.txt" `
  --replace-text "D:/private-backups/filter-rules/replace-strings.txt" `
  --replace-message "D:/private-backups/filter-rules/replace-strings.txt" `
  --mailmap "D:/private-backups/filter-rules/mailmap.txt"

git fsck --full --no-reflogs
```

### Phase 4 — Verify Rewritten Mirror Locally Before Pushing

```powershell
git clone "D:/tmp/fg-rewrite.git" "D:/tmp/fg-verify"
cd "D:/tmp/fg-verify"

# 1. Confirm exact HEAD^{tree} OID parity against pre-rewrite HEAD
git rev-parse "HEAD^{tree}"

# 2. Full privacy, metadata & history audit (0 current leaks, 0 path/binary/commit-msg/email leaks)
python tools/audit_release_privacy.py --history --fail-on-current-sensitive

# 3. Repository integrity, link, secret, and unit-test checks MUST pass
python tools/check_no_secrets.py
python tools/check_doc_links.py
python tools/check_reward_parity.py
python -B -m unittest discover -s tests -p "test_*.py" -v

# 4. Verify commit author hygiene & clean refs
git log --all --format="%an <%ae>" | Sort-Object -Unique
git for-each-ref
```

### Phase 5 — Controlled Remote Update & Post-Rewrite Verification

1. Freeze all concurrent pushes/branches on `origin`.
2. Push rewritten `master` from `D:/tmp/fg-rewrite.git` with controlled force-push; verify `git ls-remote origin` lists only `HEAD` and `refs/heads/master`.
3. Complete §5 (delete all `279` pre-rewrite artifacts, `134` pre-rewrite workflow runs, `1` Actions cache, and pre-rewrite draft release `500097090`; verify issue `#1`/`#2` edit histories; request GitHub Support unreachable-object cache purge).
4. Re-clone fresh from `origin` into a brand-new directory (never merge old local history into rewritten history!) and re-run `python tools/audit_release_privacy.py --history --fail-on-current-sensitive`.
5. Restore local ignored original research data into your local working checkout from the verified offline archive (`C:\fg\backups\flippergotchi_local_originals_2026-12-28.zip` via [`tools/backup_local_originals.py`](../tools/backup_local_originals.py) or [`tools/preserve_private_evidence.py`](../tools/preserve_private_evidence.py)), keeping all restored raw data strictly gitignored.
6. Complete [RC7 licensing sign-off](../THIRD_PARTY_NOTICES.md), run fresh post-rewrite CI & release packaging, and record RC9 approval in [docs/first_public_release.md](first_public_release.md) before changing repository visibility to Public.

---

## 7. Ongoing Prevention Controls

- Keep raw captures, device configs (`wifi_profiles*.txt`, `active_targets.txt`, `router_speed_test.txt`), editor undo files (`*.un~`), generated PDFs, `tmp/`, `out/`, and `private/` strictly gitignored.
- Run `python tools/audit_release_privacy.py --fail-on-current-sensitive` alongside `python tools/check_no_secrets.py` before every release candidate freeze.
- Never print raw matched candidate values or private filter rules in CI logs, reports, or commits; review detailed JSON inventories strictly on a private workstation.
