# Publication Privacy, Metadata, and Git-History Audit (RC6)

**Repository visibility & status update (2026-12-28):** The repository owner changed `haotianh9/flippergotchi` to **`PUBLIC`** and authorized publishing **`v1.0.0-alpha.1`** (GitHub Pre-Release) **before** executing the live `git-filter-repo` history rewrite and remote Actions/artifact cleanup.

> **URGENT POST-PUBLIC ADVISORY — RC6 HISTORY CLEANUP & CREDENTIAL ROTATION STILL OPEN (2026-12-28)**
>
> - **IMMEDIATE OWNER ACTION REQUIRED:** Because `haotianh9/flippergotchi` is now **`PUBLIC`** while pre-rewrite Git history (including `experiments/flipper_sd/devrun_2026-10-17_101533_Auto/flippergotchi/wifi_profiles.txt` and commit `c53df16ab5`) remains reachable on GitHub, **rotate the historically exposed Wi-Fi passphrase immediately** and audit all accounts/routers for password reuse (§4). History rewriting after public exposure reduces future exposure but does **not** undo exposure of credentials that were already public.
> - **Current tree & `v1.0.0-alpha.1` assets are clean:** `HEAD` and all unpacked `v1.0.0-alpha.1` release assets pass `tools/audit_release_privacy.py --fail-on-current-sensitive` with **`0` current true-sensitive leaks** and **`0` metadata leaks**.
> - **All non-destructive RC6 readiness proofs are complete** (verified at `ede834f`, plus refreshed `ccde099` pre-rewrite Git bundle):
>   1. Current working tree (`899` tracked files at `ede834f`, `27` binary/media assets) passes `audit_release_privacy.py --fail-on-current-sensitive` with **`0` true-sensitive leaks** and **`0` metadata leaks**. Local `.workbuddy-ai/` archival is verified (`5` legacy skill files preserved under `private/workbuddy_archive_2026-12-28/`, `20` legacy memory/map records preserved under `private/recovered-history/.workbuddy-ai/`, `.workbuddy-ai/` absent on disk, `git ls-files .workbuddy-ai` = `0`).
>   2. **Local ignored/untracked originals backup + clean-temp restore proof** completed via [`tools/backup_local_originals.py`](../tools/backup_local_originals.py): **`13,684 / 13,684`** files (`1,163,876,714 B` uncompressed → `152,682,477 B` ZIP, including all `5` archived WorkBuddy files) archived outside Git with SHA-256 manifest and sidecar, extracted into a clean temporary directory, verified for **100% file-count and SHA-256 parity against live source files (`0` mismatches)**, and cleanly removed (§1.1).
>   3. **Refreshed `ede834f` offline Git mirror + complete bundle + disposable `git-filter-repo 2.47.0` dry-run** confirmed `git fsck --full --no-reflogs` clean, `git bundle verify` okay (`3,233,853 B`), exact `HEAD` tree OID parity (`446e216836509dbbbe60c9205f41e192d43614ea`, `899/899` entries identical), and **`0` effective true-sensitive leaks** across `HEAD`, all `231` rewritten commits, and all `2,654` reachable blobs, including **`0` cross-seed matches** against all original unrewritten private seeds (§1.2).
>   4. **Read-only GitHub cleanup inventory** via `gh api` recorded pre-rewrite counts at `ede834f` (`144` workflow runs, `327` active Actions artifacts, `1` Actions cache, `2` open issues / `7` comments, `0` PRs, `0` deletions performed) and ready-to-run owner cleanup commands (§5).
>
> **Why RC6 stays OPEN until owner execution:** Live repository history on `master` / `develop` / `origin` has **not** been rewritten, exposed Wi-Fi credentials have **not** been confirmed rotated by the owner, pre-rewrite GitHub Actions runs/artifacts/caches have **not** been deleted, and no post-rewrite fresh-clone audit or GitHub Support unreachable-object cache purge has run yet. Automated agents MUST NOT execute destructive history rewrites, force-pushes, or GitHub deletions (`AGENTS.md` Rule 5). See [current release checklist](first_public_release.md).

Preserve this repository, its non-sensitive engineering history, and its scientific summaries. Do **not** create a replacement repository by default, and do **not** run destructive Git history rewrites without first verifying both the offline Git backup and the local ignored/untracked originals archive. Keep all original raw research data locally in gitignored paths (`private/`, `experiments/`, `learning/`, `pentest/`, `tmp/`, `out/`) and protected offline storage — never in a public Git branch.

---

## 1. Current RC6 Verification Snapshot at `ede834f` (2026-12-28)

### 1.1 Verified Local Ignored/Untracked Originals Backup & Clean-Temp Restore Proof

Git mirror/bundle verification alone does **not** back up gitignored or untracked research data. To guarantee zero data loss prior to any owner-executed history rewrite, [`tools/backup_local_originals.py`](../tools/backup_local_originals.py) (unit-tested in [`tests/test_backup_local_originals.py`](../tests/test_backup_local_originals.py)) was executed read-only against the live working repository at `ede834f4f51430953ff357a5c57075cc1289053a` to archive every gitignored/untracked original research, experiment, learning, private, flasher-stage, and local-config file strictly outside Git (superseding the earlier `78dced9` `13,679`-file archive by `+5` archived WorkBuddy skill files / `+23,491 B`):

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

**Actual Clean-Temp Restoration Demonstration (2026-12-28T15:48:32Z):**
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

### 1.2 Refreshed `ede834f` Offline Git Mirror, Bundle, and Disposable `git-filter-repo 2.47.0` Dry-Run

Prior M24 (`173` rewritten commits, [M24 report §9.4](../experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md#94-rc6-verified-offline-backup--disposable-git-filter-repo-dry-run)) and M25 (`78dced9`, `206` rewritten commits) dry-runs tested earlier snapshots. On `2026-12-28`, the offline Git backup and disposable `git-filter-repo 2.47.0` dry-run were refreshed directly against **`ede834f4f51430953ff357a5c57075cc1289053a`** (live repository and `origin` left 100% untouched; `0` force-pushes):

- **Offline bare mirror (`C:\fg\backups\flippergotchi_backup_ede834f_2026-12-28.git`):** `HEAD=ede834f4f51430953ff357a5c57075cc1289053a`, `11/11` mirror refs identical to the parent repository, `git fsck --full --no-reflogs` exit `0`.
- **Complete Git bundle (`C:\fg\backups\flippergotchi_backup_ede834f_2026-12-28.bundle`):** `3,233,853 B` (`3.08 MiB`), `12` refs (`11` repository refs + `HEAD`), `git bundle verify` okay (`The bundle records a complete history.`), SHA-256 `e4b980596ce96eefe8d667fb3158bdfb8e73334ea65ed592f6bb1d84071eabb2` (sidecar `flippergotchi_backup_ede834f_2026-12-28.bundle.sha256`, `114 B`).
- **Disposable `git-filter-repo 2.47.0` dry-run (`C:\fg\backups\flippergotchi_sanitized_dryrun_ede834f.git` → checkout `C:\fg\backups\flippergotchi_sanitized_checkout_ede834f`):**
  - Pruned `10` non-`master` refs (leaving `refs/heads/master` only), applied offline private rules from `C:\fg\backups\filter_rules_private\` (`526` purge-path rules including all `20` `.workbuddy-ai/memory/*` & `.workbuddy-ai/tmp_evidence_map.json` paths, `610` replace-text/replace-message rules, `1` mailmap rule — kept strictly offline, never committed or printed).
  - Rewrote `259` parsed commits into `231` non-empty commits (`28` empty commits dropped; first changed commit `4fa3e70b1931f5fd4b69efd391a6f3a025f8631d`; rewritten `HEAD=ba66c1fadaf0b037f68c9434dfba83d516fa5357`); `git fsck --full --no-reflogs` exit `0`.
  - **Exact `HEAD` tree OID parity vs `ede834f`:** Parent `ede834f` and rewritten `ba66c1fadaf0` share identical `HEAD^{tree}` OID **`446e216836509dbbbe60c9205f41e192d43614ea`** (**`899/899`** tracked entries identical, `0` added, `0` removed, `0` content diffs).
  - **Integrity checks on sanitized checkout:** `check_doc_links.py` OK (`183` md), `check_no_secrets.py` OK (`829` text files), `check_reward_parity.py` OK, `audit_release_privacy.py --fail-on-current-sensitive` exit `0`.

| Audit Metric (`tools/audit_release_privacy.py --history`) | Current Unrewritten `ede834f` | Disposable Sanitized Dry-Run (`ba66c1fadaf0`) | Status |
| --- | ---: | ---: | --- |
| Current tracked files (`HEAD`) | `899` | `899` | Exact `HEAD^{tree}` OID parity (`446e2168...`) |
| Current-tree path candidates | `0` | `0` | Clean |
| Current-tree true-sensitive findings | `0` | `0` | Clean (`374` benign false positives) |
| Current-tree binary/media metadata assets / sensitive | `27` / `0` | `27` / `0` | Clean (`8` PNGs, `18` SVGs, `1` synthetic PCAP) |
| Reachable commits (all local refs / `master`) | `259` (`259` on `master`) | `231` | `28` empty history-purge commits dropped |
| Reachable Git blobs | `2,970` | `2,654` | `316` sensitive/obsolete blobs removed |
| Nonstandard refs (`refs/codex/...`, etc.) | `1` (`11` refs total) | `0` | All `10` non-`master` refs pruned (`1` bare ref; `3` with `origin` tracking refs in clone) |
| Historical sensitive path candidates | `465` | `0` | All `526` purge-path rules cleared (incl. all `20` `.workbuddy-ai/memory/*` & `tmp_*`; `15` clean historical `.workbuddy-ai/skills/*` doc blobs verified `0` true-sensitive) |
| Historical binary true-sensitive blobs (raw `.log`/`.un~`) | `110` (`119` total) | `0` | `9` benign blobs remain (`8` PNGs + `1` synthetic PCAP) |
| Historical text true-sensitive blobs (fast scanner) | `370` | `31` *(all benign)* | **`0` effective leaks** (see audit note below) |
| Historical commit-message sensitive hits | `5` | `0` | All `5` scrubbed via `--replace-message` |
| Personal-domain author commits (`gmail.com`) | `50` | `0` | `231/231` placeholder/noreply via `--mailmap` |
| Cross-seed matches vs original unrewritten private seeds (`121` MACs, `5` targets, `2` values, `1` cred, `1` user) across all `2,654` blobs & `231` commit messages | *(source of seeds)* | **`0`** | **Zero original private seeds survive anywhere** |
| Effective true-sensitive leaks in rewritten history | — | **`0`** | All `31` fast-scanner blob hits audited benign (see note below) |

> **Audit note on the `31` fast-scanner historical blob hits in `ba66c1fadaf0`:** Independent line-level re-verification confirmed **`0` effective true-sensitive leaks**: `12` M24–M26 `.c`/`.py` blobs (`3× flippergotchi.c`, `4× run_rc1_endurance.py`, `4× test_rc1_tx_suite.py`, `1× wifi_softap_peer_test.py`) reference only the standard ESP-IDF SoftAP default `192.168.4.1` (`0` hits in full `scan_text_content()`); `17` historical lesson-note markdown blobs contain prose only (`0` hits in `scan_text_content()`); `1` historical `Agent.md` cites only synthetic Wireshark pseudo-PCAP `10.70.1.x`/`10.70.6.x` examples; and `1` pre-rename `learning/tools/audit_handshake.py` triggers on a 7-character Python identifier on line 296.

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

**Benign false positives explicitly classified in the current tree (`374` at `ede834f`; `349` at `78dced9`; `219` at `98fb62a`):**
- **Dev-bench directory convention (`C:\fg\...`):** Non-personal root bench path used by maintainer build docs; contains no Windows username, though RC2/RC5 clean builds and public quickstart must never require it.
- **RFC 7042 / documentation / broadcast / null MACs:** `02:00:00:00:00:01`, `02:00:00:00:00:aa`, `02:11:22:33:44:55`, `aa:bb:cc:dd:ee:ff`, `aa:bb:cc:dd:ee:01/02`, `00:00:00:00:00:00`, `ff:ff:ff:ff:ff:ff`.
- **Synthetic pseudo-PCAP & standard SoftAP IPs (`10.70.1.1`, `10.70.6.1`, `10.70.255.1`, `192.168.4.1`):** Synthetic IPv4 headers in `analysis/export_wireshark.py` and the historical analysis skill, plus the standard ESP-IDF SoftAP gateway `192.168.4.1`.
- **Code format templates & scanner fixtures:** Format strings (`primary_ssid=%s`, `target_ip=%s`) in Flipper services, placeholder email `test@example.invalid`, and intentional scanner unit tests in `tests/`.
- **Legal copyright & repository URL attribution:** Maintainer name in `LICENSE` (`Copyright (c) 2026 Haotian Hang`) and public repository owner slug `haotianh9`.
- **Two UTF-16LE JSON summaries previously skipped as binary:** `learning/evidence/manual_reconnect_primary_2026-06-17/raw_pcap_summary.json` and `learning/notes/c1_rf_discovery/data/raw_80211/raw_2026-06-08/pcap_summary.json` were decoded as UTF-16LE and verified to contain only aggregate packet-type counters and a legacy repo-relative filename — zero sensitive identifiers.

### 2.3 Current-Tree Binary, Image, SVG, PCAP, and PDF Metadata Audit (`27` assets at `ede834f`)

| Asset(s) | Format | Metadata Inspected | Classification | Notes |
| --- | --- | --- | --- | --- |
| `firmware/flipper_app/flippergotchi.png` (220 B) | PNG (10x10 1-bit) | Chunks: `IHDR`, `gAMA`, `eXIf` (56 B), `IDAT`, `IEND`. Parsed TIFF/ExifIFD tags: `PixelXDimension=10` (`0xA002`), `PixelYDimension=10` (`0xA003`) only. | **Benign clean** | Zero camera/software/author/GPS/timestamp tags. Stripping `eXIf` is optional hygiene. |
| `docs/assets/screenshots/*.png` (7 files) | PNG (128x64 Flipper RPC UI) | Chunks: `IHDR`, `IDAT`, `IEND` only (`0` EXIF/`tEXt`/`zTXt`/`iTXt`/`tIME` chunks). | **Benign clean** | Added in M24; visually verified zero private SSIDs/MACs. |
| `tests/fixtures/minimal_run/raw_frames/session_901.pcap` (71 B) | PCAP (802.11) | Single synthetic beacon frame: MAC `02:00:00:00:00:01`, SSID `FG-TEST`. | **Benign clean** | Deterministic synthetic fixture. |
| `experiments/sdr_integration/reports/**/*.svg` (18 files) | SVG | Scanned for `<metadata>`, `<desc>`, comments, Inkscape/Sodipodi export paths, workstation paths. | **Benign clean** | Zero metadata elements or paths across all 18 figures. |
| Tracked `.pdf` / `.jpg` / `.jpeg` files (0 files) | PDF / JPEG | `docs/flippergotchi_report.pdf` is gitignored; `tools/audit_release_privacy.py` inspects PDF `/Info` + XMP and JPEG EXIF/COM/XMP automatically if any are added later. | **None tracked** | Keep generated PDFs untracked or scrub `/Author`/`/Creator` before publishing. |

---

## 3. Reachable Unrewritten Git-History Surface (Why Live Rewrite Is Required)

The expanded single-pass history audit (`201` commits at `98fb62a`, `234` on `master` at `78dced9`, growing to `259` commits across all `11` local refs at `ede834f` without altering the historical sensitive root commits) identified `465` standard historical path candidates (expanded to `526` rules including `61` legacy pre-migration lesson-notes path aliases uncovered during the dry-run), `110` true-sensitive binary blobs, `5` commit messages carrying exposed values, and `50` personal-domain author commits (`44` at `78dced9`, `43` at `98fb62a`):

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
- **Commit Author Email Metadata:** `50` commits on `master` at `ede834f` (`44` at `78dced9`, `43` at `98fb62a`) carry a personal `gmail.com` email address; all `50` mapped cleanly to `0` personal-domain commits via `--mailmap` in §1.2.
- **Non-Standard Local Ref:** `refs/codex/turn-diffs/checkpoints/...` and local `swarm-*` branch refs exist in the local repository only (`git ls-remote origin` confirmed only `HEAD` and `refs/heads/master`). Prune all non-`master` refs in the disposable rewrite mirror before force-pushing.

### 3.4 Historical Cleanup Milestones Preserved

- **First cleanup (2026-12-26, [CI run 51990160511](https://github.com/haotianh9/flippergotchi/actions/runs/51990160511)):** Removed 165 tracked `.log`/`.ndjson` files (~3.04 MB), 19 `.workbuddy-ai/memory/` files, and 1 temporary evidence map from HEAD; replaced real AP identifier in `selfcheck.hc22000` with a fictional known-answer fixture; cleared compile-time target SSID/BSSID defaults in `app_config.h`.
- **Second cleanup (2026-12-26):** Removed 136 `start_debug.txt` files, 2 `active_targets.txt` files, and 1 `router_speed_test.txt` file (139 files total) from HEAD; anonymized AP tables across 9 JSON/Markdown/LaTeX analysis reports to report-local ordinal labels while preserving numerical measurements.

---

## 4. Credential-Rotation Checklist (Immediate Owner Action Required)

Because `haotianh9/flippergotchi` is now **`PUBLIC`** before live history rewriting, complete every applicable item **immediately**:

- [ ] **URGENT — Rotate the historically exposed Wi-Fi passphrase** committed in `experiments/flipper_sd/devrun_2026-10-17_101533_Auto/flippergotchi/wifi_profiles.txt` (and referenced in commit `c53df16ab5`). Treat it as actively compromised immediately, even after any future history rewrite.
- [ ] **Audit password reuse:** Verify the exposed Wi-Fi passphrase is not reused on any router admin portal, SSH key, email, GitHub, or cloud account; rotate anywhere reused.
- [ ] **Update local device configs:** Re-provision Flipper SD `wifi_profiles.txt` and `active_targets.txt` with rotated credentials (kept strictly outside Git and gitignored).
- [ ] **Review GitHub tokens / SSH keys / Actions secrets:** Confirm zero PATs (`ghp_`, `github_pat_`), AWS keys (`AKIA`), or private keys ever appeared in commits, `.env` files, or Actions logs (current scanner confirmed `0` in HEAD and history).
- [ ] **Record completion date privately** (never copy rotated or legacy secret values into repository files or commit messages).

---

## 5. GitHub-Side Cleanup Inventory & Checklist (Pre-Rewrite Baseline at `ede834f` + Public Status)

Because `haotianh9/flippergotchi` is now **`PUBLIC`**, its historical GitHub Actions workflow runs, logs, retained artifacts, caches, issues, and comments are publicly visible until cleaned by the owner. Read-only inspection of `haotianh9/flippergotchi` via authenticated `gh api` on `2026-12-28` (`0` items deleted) established the baseline pre-rewrite cleanup inventory (with the `v1.0.0-alpha.1` release and `develop` branch added afterward):

| GitHub Surface (`haotianh9/flippergotchi`) | Verified Baseline (`ede834f` / `2026-12-28`) | Details / Privacy Check | Required Owner Action During History Cleanup |
| --- | ---: | --- | --- |
| Repository visibility & About metadata | **Public** *(owner-flipped 2026-12-28)* | `default_branch=master`, description/homepage/`8` topics applied; `has_wiki=false`, `has_discussions=false`, `deployments=0`, `environments=0` | Rotate exposed credentials immediately; complete owner-only history/remote cleanup below; toggle About Packages/Deployments in Web UI if desired |
| Remote Git refs (`git ls-remote origin`) | `master`, `develop`, tag `v1.0.0-alpha.1` | Pre-rewrite history still reachable on `master`/`develop`/`v1.0.0-alpha.1` | Rewrite frozen refs cleanly and confirm only intended cleaned branches/tags remain after rewrite |
| Actions workflow runs | **144+** *(144 at `ede834f` + release runs)* | Pre-rewrite runs spanning `2026-11-18T20:04:55Z` (`44387206895`) onward | **DELETE all pre-rewrite runs** (deleting a run deletes its logs; re-run CI fresh on rewritten `master` and `develop`) |
| Actions artifacts | **327+** *(327 active at `ede834f`)* | `57,507,698 B` (`54.84 MiB`) across pre-rewrite runs at `ede834f` | **DELETE all pre-rewrite artifacts** (verify `0` pre-rewrite artifacts remain after run deletion) |
| Actions caches | **1** | ID `10747649602`, ref `refs/heads/master`, key `Linux-fbt-toolchain-39`, `303,679,102 B` (`289.61 MiB`) | **DELETE** pre-rewrite cache so post-rewrite CI populates cleanly |
| Issues & issue comments | **2** open / `0` closed (**7+** comments) | `#1`, `#2`; read-only scan of all titles/bodies/comments vs full historical private seeds returned **`0` true-sensitive findings** | Owner verifies **comment edit histories** in GitHub UI (API returns current body only) |
| Pull requests | **0** | `0` open, `0` closed, `0` PR comments | None |
| Releases / pre-releases | **1** published pre-release / `0` drafts | `v1.0.0-alpha.1` (ID `500097090`, converted from pre-rewrite staging draft; `draft=false`, `prerelease=true`, `8` assets; `0` true-sensitive leaks in body or unpacked assets) | **Rebuild and reconcile release/tag** after owner live history rewrite so release provenance targets the cleaned commit |

### Owner-Executed GitHub Cleanup Checklist & Ready-to-Run `gh` Commands

> **STRICT RULE:** Execute these deletion commands **only after** completing Phase 5 live history rewrite on `origin`, and **never** from an automated agent without explicit owner execution.

- [ ] **1. Delete all pre-rewrite Actions artifacts (`327` active) and workflow runs (`144` total):**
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
- [ ] **3. Reconcile published pre-release `v1.0.0-alpha.1` (`ID 500097090`, targeting pre-rewrite `f4cd524`):**
  ```powershell
  # Delete pre-rewrite published v1.0.0-alpha.1 pre-release (and reconcile tag) before cutting a post-rewrite release from fresh CI artifacts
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
3. `mailmap.txt` (`1` rule mapping personal `gmail.com` author/committer emails on all `50` commits to GitHub's noreply address).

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
3. Complete §5 (delete all `327` pre-rewrite artifacts, `144` pre-rewrite workflow runs, `1` Actions cache, and pre-rewrite published pre-release `v1.0.0-alpha.1` (`500097090`); verify issue `#1`/`#2` edit histories; request GitHub Support unreachable-object cache purge).
4. Re-clone fresh from `origin` into a brand-new directory (never merge old local history into rewritten history!) and re-run `python tools/audit_release_privacy.py --history --fail-on-current-sensitive`.
5. Restore local ignored original research data into your local working checkout from the verified offline archive (`C:\fg\backups\flippergotchi_local_originals_ede834f_2026-12-28.zip` via [`tools/backup_local_originals.py`](../tools/backup_local_originals.py) or [`tools/preserve_private_evidence.py`](../tools/preserve_private_evidence.py)), keeping all restored raw data strictly gitignored.
6. Complete [RC7 licensing sign-off](../THIRD_PARTY_NOTICES.md), run fresh post-rewrite CI & release packaging, and record RC9 approval in [docs/first_public_release.md](first_public_release.md) before changing repository visibility to Public.

---

## 7. Ongoing Prevention Controls

- Keep raw captures, device configs (`wifi_profiles*.txt`, `active_targets.txt`, `router_speed_test.txt`), editor undo files (`*.un~`), generated PDFs, `tmp/`, `out/`, and `private/` strictly gitignored.
- Run `python tools/audit_release_privacy.py --fail-on-current-sensitive` alongside `python tools/check_no_secrets.py` before every release candidate freeze.
- Never print raw matched candidate values or private filter rules in CI logs, reports, or commits; review detailed JSON inventories strictly on a private workstation.
