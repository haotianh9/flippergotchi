# Publication Privacy, Metadata, and Git-History Audit (RC6)

> **RC6 GO/NO-GO STATUS (2026-12-28, reviewed at `db62c2c`): NO-GO — Repository MUST remain Private.**
>
> M24 reports current-tree/draft privacy checks with zero true-sensitive findings, a verified offline Git mirror and bundle, and a disposable history rewrite with zero effective sensitive findings at its tested snapshot. See the [M24 report, section 9.4](../experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md#94-rc6-verified-offline-backup--disposable-git-filter-repo-dry-run). The prior two MAC findings and 854-path snapshot below are historical. The dry-run included 526 paths (61 legacy aliases); latest master includes further files. Reverify the exact final refs/tree and rules, all local ignored/untracked original-data backup/restore coverage, credential rotation and owner-only live history/remote cleanup before publication. Git mirror verification alone is not proof of backup of ignored raw data. Reconcile the staged draft's source pointer and package provenance after rewriting; re-audit a fresh clone before visibility changes.

Preserve this repository, its non-sensitive engineering history, and its scientific summaries. Do **not** create a replacement repository by default, and do **not** run destructive Git history rewrites without first completing and verifying an encrypted/protected offline backup. Keep all original raw research data locally in gitignored paths (`private/`, `experiments/`, `learning/`, `pentest/`) and protected offline storage — never in a public Git branch.

---

## 1. Reproducible RC6 Audit Summary (Read-Only Scan at `98fb62a`)

Audited read-only via `python tools/audit_release_privacy.py --history` (and cross-checked against `tools/audit_public_release.py` and `tools/check_no_secrets.py`). Raw secret/identifier values are **never** printed or written into reports.

### 1.1 Current Working Tree (`854` tracked files)

| Check Surface | Count | True Sensitive | Benign False Positive | Disposition |
| --- | ---: | ---: | ---: | --- |
| Tracked file paths | 854 | 0 | 0 | Clean — zero tracked raw logs, config exports, memory files, or `.un~` files at HEAD |
| Text content (UTF-8 + UTF-16LE) | 852 | **2** | 219 | **ACTION REQUIRED:** 2 real ESP32-S3 hardware MAC occurrences (see §1.2) |
| Correlated historical private seeds | 852 | 0 | 0 | Clean — zero historical SSIDs, BSSIDs, target configs, or plaintext credentials survive in HEAD |
| Binary / image / SVG / PCAP / PDF metadata | 20 | 0 | 20 | Clean (see §1.3) |

### 1.2 Current-Tree Findings Requiring Cleanup Before Public Release

| File & Line | Category | Classification | Recommended Fix |
| --- | --- | --- | --- |
| `docs/rf_characterization_campaign.md:226` | `real_hardware_mac` | **True sensitive** (real Espressif-OUI S3 hardware MAC) | Replace with `[board-mac-redacted]` or RFC 7042 placeholder `02:00:00:00:00:xx` |
| `docs/sdr_lte_integration_plan.md:571` | `real_hardware_mac` | **True sensitive** (same real Espressif-OUI S3 hardware MAC) | Replace with `[board-mac-redacted]` or RFC 7042 placeholder `02:00:00:00:00:xx` |

**Benign false positives explicitly classified in the current tree (`219` total):**
- **Dev-bench directory convention (`C:\fg\...`, 204 hits across 42 files):** Non-personal root bench path used by maintainer build docs; contains no Windows username (`C:\Users\...`), though RC2/RC5 clean builds and public quickstart must never require it.
- **RFC 7042 / documentation / broadcast / null MACs:** `02:00:00:00:00:01`, `02:00:00:00:00:aa`, `02:11:22:33:44:55`, `aa:bb:cc:dd:ee:ff`, `aa:bb:cc:dd:ee:01/02`, `00:00:00:00:00:00`, `ff:ff:ff:ff:ff:ff`.
- **Synthetic pseudo-PCAP IPs (`10.70.1.1`, `10.70.6.1`, `10.70.255.1`):** Hardcoded synthetic IPv4 headers in `analysis/export_wireshark.py` and `.workbuddy-ai/skills/analyze-logs/SKILL.md`.
- **Code format templates & scanner fixtures:** Format strings (`primary_ssid=%s`, `target_ip=%s`) in Flipper services, placeholder email `test@example.invalid`, and intentional scanner unit tests in `tests/`.
- **Legal copyright & repository URL attribution:** Maintainer name in `LICENSE` (`Copyright (c) 2026 Haotian Hang`) and public repository owner slug `haotianh9`.
- **Two UTF-16LE JSON summaries previously skipped as binary:** `learning/evidence/manual_reconnect_primary_2026-06-17/raw_pcap_summary.json` and `learning/notes/c1_rf_discovery/data/raw_80211/raw_2026-06-08/pcap_summary.json` were decoded as UTF-16LE and verified to contain only aggregate packet-type counters and a legacy repo-relative filename — zero sensitive identifiers.

### 1.3 Current-Tree Binary, Image, SVG, PCAP, and PDF Metadata Audit (`20` assets)

| Asset(s) | Format | Metadata Inspected | Classification | Notes |
| --- | --- | --- | --- | --- |
| `firmware/flipper_app/flippergotchi.png` (220 B) | PNG (10x10 1-bit) | Chunks: `IHDR`, `gAMA`, `eXIf` (56 B), `IDAT`, `IEND`. Parsed TIFF/ExifIFD tags: `PixelXDimension=10` (`0xA002`), `PixelYDimension=10` (`0xA003`) only. | **Benign clean** | Zero camera/software/author/GPS/timestamp tags. Stripping `eXIf` is optional hygiene. |
| `tests/fixtures/minimal_run/raw_frames/session_901.pcap` (71 B) | PCAP (802.11) | Single synthetic beacon frame: MAC `02:00:00:00:00:01`, SSID `FG-TEST`. | **Benign clean** | Deterministic synthetic fixture. |
| `experiments/sdr_integration/reports/**/*.svg` (18 files) | SVG | Scanned for `<metadata>`, `<desc>`, comments, Inkscape/Sodipodi export paths, workstation paths. | **Benign clean** | Zero metadata elements or paths across all 18 figures. |
| Tracked `.pdf` / `.jpg` / `.jpeg` files (0 files) | PDF / JPEG | `docs/flippergotchi_report.pdf` is gitignored; `tools/audit_release_privacy.py` inspects PDF `/Info` + XMP and JPEG EXIF/COM/XMP automatically if any are added later. | **None tracked** | Keep generated PDFs untracked or scrub `/Author`/`/Creator` before publishing. |

---

## 2. Reachable Git-History Audit (`201` commits, `2,640` blobs, `1,766` unique paths)

Earlier audits reported **463** historical path candidates, **518–550** historical text candidates, and **114** historical binary/undecodable objects. The expanded single-pass audit at `98fb62a` reconciles every single category and uncovers **two additional critical history surfaces** (Vim `.un~` binary undo files and **5 commit messages** carrying exposed values):

### 2.1 Historical Path Candidates (`465` total = `463` prior + `2` newly found `.un~` files)

| Category | Count | Scope / Examples | History-Rewrite Action |
| --- | ---: | --- | --- |
| `raw_evidence` | 254 | Raw `.log`, `.ndjson`, `.jsonl`, `.pcap`, `.hc22000` under `experiments/`, `learning/`, `pentest/` (excluding exempt synthetic fixture `selfcheck.hc22000`) | **PURGE** via `git-filter-repo --invert-paths` |
| `private_debug_or_config` | 175 | `start_debug.txt` (136+), `active_targets.txt` (real primary/secondary SSID/BSSID), `router_speed_test.txt` (real local IP) | **PURGE** via `git-filter-repo --invert-paths` |
| `private_agent_record` | 20 | `.workbuddy-ai/memory/*` (19 files) + `.workbuddy-ai/tmp_*` (1 temporary map) | **PURGE** via `git-filter-repo --invert-paths` |
| `private_scratch_or_build` | 13 | Legacy `out/*` scratch capture logs | **PURGE** via `git-filter-repo --invert-paths` |
| `secret_file_candidate` | 1 | `experiments/flipper_sd/devrun_2026-10-17_101533_Auto/flippergotchi/wifi_profiles.txt` (confirmed plaintext Wi-Fi passphrase!) | **PURGE** + **ROTATE CREDENTIAL** |
| `editor_undo_artifact` *(new)* | 2 | `..gitignore.un~`, `.README.md.un~` (binary Vim persistent undo files in early history) | **PURGE** via `git-filter-repo --invert-paths` |

### 2.2 Complete Breakdown of the `114` Historical Binary / Non-UTF8 Objects

| Object Type | Count | Classification | Action |
| --- | ---: | --- | --- |
| Raw serial `.log` blobs (non-UTF8 bytes) | 82 | **True sensitive** (raw capture logs) | **PURGE** (covered by `raw_evidence` path purge) |
| Raw serial `.log` blobs (embedded NUL bytes) | 26 | **True sensitive** (raw capture logs) | **PURGE** (covered by `raw_evidence` path purge) |
| Binary Vim undo files (`..gitignore.un~`, `.README.md.un~`) | 2 | **True sensitive** (editor history artifact) | **PURGE** (add to `git-filter-repo` path purge list) |
| UTF-16LE JSON summaries (`raw_pcap_summary.json`, `pcap_summary.json`) | 2 | **Benign** (decoded as UTF-16LE; aggregate counts only) | Retain (optionally re-encode as UTF-8) |
| `firmware/flipper_app/flippergotchi.png` | 1 | **Benign** (10x10 icon; EXIF has dimensions only) | Retain |
| `tests/fixtures/minimal_run/raw_frames/session_901.pcap` | 1 | **Benign** (synthetic fixture: `02:00:00:00:00:01`, `FG-TEST`) | Retain |
| **Total reconciled** | **114** | **110 purge / 4 benign** | — |

### 2.3 Historical Text Blobs, Commit Messages, Author Metadata, and Refs

- **Historical text blobs (`2,526` UTF-8 + `2` UTF-16LE):** `356` blobs contain **true-sensitive** matches (`297` additional blobs match only benign false positives such as doc MACs or `C:\fg\`). True-sensitive classes across history include `7` plaintext Wi-Fi profile credential hits, `219` historical configured-target hits (early `app_config.h` compile-time defaults and target exports), `189` private SSID value hits, `144` captured MAC hits, `55` workstation user-path hits, `14` `FLIP_*` device-name hits, and `2` real WPA handshake records.
- **CRITICAL — 5 Historical Commit Messages Contain Exposed Values:**
  Commit-message correlation identified **5 commits** whose commit messages themselves contain exposed target/MAC/credential values:
  - `c53df16ab5` (2026-10-17) — **`historical_plaintext_profile_credential_match`**
  - `f86a47a254` (2026-10-17) — `historical_configured_target_match`, `historical_private_value_match`
  - `116b5fd452` (2026-10-18) — `historical_configured_target_match`, `historical_private_value_match`
  - `6c71f1b770` (2026-10-18) — `historical_capture_mac_match`, `historical_configured_target_match`, `historical_private_value_match`, `mac_like`
  - `751caa9979` (2026-10-18) — `historical_capture_mac_match`, `historical_configured_target_match`, `historical_private_value_match`, `mac_like`
  > Because these values appear in commit messages, `--invert-paths` alone is **insufficient** — the rewrite MUST include `--replace-message` (and `--replace-text` for historical `app_config.h` defaults and surviving docs/reports)!
- **Commit Author Email Metadata (`201` commits):** `158` commits use placeholder/local addresses (`FlipperGotchi Developer <flippergotchi@example.com>`, `FlipperGotchi <dev@flippergotchi.local>`), while **`43` commits** carry a personal `gmail.com` email address (`36` under `Hang Haotian`, `7` under `Haotian Hang`). Decide before rewriting whether to map personal email addresses to GitHub's noreply address via `git-filter-repo --mailmap`.
- **Non-Standard Local Ref:** `refs/codex/turn-diffs/checkpoints/...` was observed in the local repository's refs. Confirm `git ls-remote origin` contains **only** intended public refs (`refs/heads/master` and intended release tags) and never push local tool checkpoint refs.

---

## 3. Historical Cleanup Milestones Preserved

- **First cleanup (2026-12-26, [CI run 51990160511](https://github.com/haotianh9/flippergotchi/actions/runs/51990160511)):** Removed 165 tracked `.log`/`.ndjson` files (~3.04 MB), 19 `.workbuddy-ai/memory/` files, and 1 temporary evidence map from HEAD; replaced real AP identifier in `selfcheck.hc22000` with a fictional known-answer fixture; cleared compile-time target SSID/BSSID defaults in `app_config.h`.
- **Second cleanup (2026-12-26):** Removed 136 `start_debug.txt` files, 2 `active_targets.txt` files, and 1 `router_speed_test.txt` file (139 files total) from HEAD; anonymized AP tables across 9 JSON/Markdown/LaTeX analysis reports to report-local ordinal labels while preserving numerical measurements.
- **Why RC6 remains NO-GO:** Normal `git rm` and `.gitignore` updates leave all deleted bytes, historical `app_config.h` defaults, `wifi_profiles.txt`, `.un~` files, and the 5 commit messages fully reachable in Git history and GitHub Actions artifacts.

---

## 4. Credential-Rotation Checklist

Complete every applicable item before flipping repository visibility:

- [ ] **Rotate the historically exposed Wi-Fi passphrase** committed in `experiments/flipper_sd/devrun_2026-10-17_101533_Auto/flippergotchi/wifi_profiles.txt` (and referenced in commit `c53df16ab5`). Treat it as permanently compromised even after history rewriting.
- [ ] **Audit password reuse:** Verify the exposed Wi-Fi passphrase is not reused on any router admin portal, SSH key, email, GitHub, or cloud account; rotate anywhere reused.
- [ ] **Update local device configs:** Re-provision Flipper SD `wifi_profiles.txt` and `active_targets.txt` with rotated credentials (kept strictly outside Git and gitignored).
- [ ] **Review GitHub tokens / SSH keys / Actions secrets:** Confirm zero PATs (`ghp_`, `github_pat_`), AWS keys (`AKIA`), or private keys ever appeared in commits, `.env` files, or Actions logs (current scanner confirmed `0` in HEAD and history).
- [ ] **Record completion date privately** (never copy rotated or legacy secret values into repository files or commit messages).

---

## 5. GitHub-Side Cleanup Checklist (Actions, Artifacts, Issues, Caches)

Changing a private GitHub repository to public immediately exposes its historical GitHub Actions workflow runs, logs, retained artifacts, issues, comments, and PRs. Complete all checks below **before** changing visibility:

- [ ] **Audit and delete historical GitHub Actions runs & logs:** Prior inspection observed **216 retained Actions artifacts** and historical CI runs (some pre-dating privacy cleanup). List and delete all pre-rewrite runs/artifacts:
  ```powershell
  # Inspect retained artifacts and runs (requires authenticated `gh` CLI)
  gh api --paginate repos/haotianh9/flippergotchi/actions/artifacts --jq '.artifacts[] | [.id, .name, .created_at]'
  gh api --paginate repos/haotianh9/flippergotchi/actions/runs --jq '.workflow_runs[] | [.id, .head_sha, .created_at, .name]'
  # Delete pre-rewrite runs (deleting a run also removes its logs; delete any remaining artifacts separately):
  # gh api -X DELETE repos/haotianh9/flippergotchi/actions/runs/<RUN_ID>
  # gh api -X DELETE repos/haotianh9/flippergotchi/actions/artifacts/<ARTIFACT_ID>
  ```
- [ ] **Audit Issues, Pull Requests, and Edit Histories:** Review all open and closed issues (2 issues were visible at initial review), PRs, discussions, and comment edit histories for real SSIDs, BSSIDs/MACs, workstation paths, or pasted raw logs. Edit or delete sensitive comments (note: GitHub retains comment edit history unless deleted by repo admin via comment edit-history deletion!).
- [ ] **Audit Releases, Tags, Branches, Wiki, Deployments, Packages, and LFS:** Confirm `git ls-remote origin` lists only intended clean branches/tags (`refs/heads/master`), zero stale `swarm-*` / `codex` / backup refs, and zero pre-rewrite draft releases or LFS objects.
- [ ] **Request GitHub Support Cache Purge:** After force-pushing rewritten history, old unreachable commit SHAs can remain accessible via direct URL or cached views until garbage-collected. Contact GitHub Support per [GitHub sensitive-data removal docs](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository) to purge cached views/objects referencing pre-rewrite commits (especially `c53df16ab5` and commits touching `wifi_profiles.txt` / `app_config.h`).
- [ ] **Verify Repository Visibility Consequences:** Review [GitHub visibility settings](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility) before the final RC9 flip.

---

## 6. Owner-Executed Offline Backup & `git-filter-repo` Runbook

> **STRICT RULE:** Automated agents MUST NOT execute history rewrites, force pushes, or visibility changes. The repository owner executes this runbook on an authenticated local workstation after reviewing every input file.

### Phase 1 — Verified Independent Offline Backup (Zero Data Loss)

[Local preservation tool](../tools/preserve_private_evidence.py) is read-only with respect to the repository. Run it from a full checkout to a **new directory outside the checkout on encrypted / access-controlled storage**:

```powershell
# 1. Create verified Git bundle + mirror + SHA-256 worktree archive outside checkout
python tools/preserve_private_evidence.py --repo . backup --destination "D:/private-backups/flippergotchi-pre-public"

# 2. (Optional) Recover all historical private files into ignored private/recovered-history/
python tools/preserve_private_evidence.py --repo . recover-history --backup "D:/private-backups/flippergotchi-pre-public" --restore-original-raw
```

Verify the backup directory contains `history.bundle`, `recovery.git`, `worktree/`, and `backup-manifest.json` (`"verified": true`) before touching any Git refs. Never push `history.bundle` or `recovery.git` to GitHub.

### Phase 2 — Clean Remaining Current-Tree Findings

1. The two hardware MAC findings at the earlier audit snapshot were reported fixed in M24. Recheck the latest candidate and all subsequent changes; redact only actual residual findings.
2. Verify current tree is 100% clean:
   ```powershell
   python tools/audit_release_privacy.py --fail-on-current-sensitive
   ```

### Phase 3 — Disposable Mirror Rewrite with `git-filter-repo` (`>= 2.47`)

Prepare three local private rule files **outside the repository** (e.g., in `D:/private-backups/filter-rules/`, never committed):

1. `purge-paths.txt` (generated from `python tools/audit_release_privacy.py --history --out tmp/rc6_inventory.json`):
   - All `465` historical path candidates: all `raw_evidence` (254), `private_debug_or_config` (175), `private_agent_record` (20), `private_scratch_or_build` (13), `secret_file_candidate` (`wifi_profiles.txt`, 1), and `editor_undo_artifact` (`..gitignore.un~`, `.README.md.un~`, 2).
   - Ensure the synthetic fixtures (`tests/fixtures/**` and `learning/notes/c2_owned_link/data/handshake_audit/selfcheck.hc22000`) are **excluded** from `purge-paths.txt`.
2. `replace-strings.txt` (for `--replace-text` and `--replace-message`):
   - Exact literal replacement rules (`<exposed-value>==>[REDACTED]`) covering:
     * Exposed Wi-Fi passphrase from `wifi_profiles.txt` / commit `c53df16ab5`
     * Real primary/secondary SSIDs and BSSIDs from historical `app_config.h` and commits `116b5fd452`, `6c71f1b770`, `751caa9979`, `f86a47a254`
     * Real S3 hardware MAC and real `FLIP_*` device names
     * Concrete workstation user paths (`C:\Users\<user>` -> `C:\Users\<user-redacted>`, Dropbox absolute prefixes)
3. *(Optional)* `mailmap.txt` (for `--mailmap`):
   - Maps personal `gmail.com` author/committer emails on the `43` commits to `Haotian Hang <haotianh9@users.noreply.github.com>` (or GitHub numeric noreply email).

Execute on a **fresh disposable bare mirror** first (never on your only working copy!):

```powershell
# Clone fresh bare mirror from the verified offline bundle or origin
git clone --mirror "D:/private-backups/flippergotchi-pre-public/history.bundle" "D:/tmp/fg-rewrite.git"
cd "D:/tmp/fg-rewrite.git"

# Remove any non-public local tool refs before rewriting
git for-each-ref --format="%(refname)" refs/codex/ | ForEach-Object { git update-ref -d $_ }

# Run git-filter-repo (version >= 2.47)
git filter-repo --sensitive-data-removal `
  --invert-paths --paths-from-file "D:/private-backups/filter-rules/purge-paths.txt" `
  --replace-text "D:/private-backups/filter-rules/replace-strings.txt" `
  --replace-message "D:/private-backups/filter-rules/replace-strings.txt" `
  --mailmap "D:/private-backups/filter-rules/mailmap.txt"
```

### Phase 4 — Verify Rewritten Mirror Locally Before Pushing

```powershell
# Clone the rewritten mirror into a clean test worktree
git clone "D:/tmp/fg-rewrite.git" "D:/tmp/fg-verify"
cd "D:/tmp/fg-verify"

# 1. Full privacy, metadata & history audit MUST return 0 and CANDIDATE-CLEAN
# (Optionally pass --extra-private-terms-file "D:/private-backups/filter-rules/private-terms.txt" locally)
python tools/audit_release_privacy.py --history --fail-on-any-sensitive

# 2. Existing repository integrity, link, secret, and unit-test checks MUST pass
python tools/check_no_secrets.py
python tools/check_doc_links.py
python tools/check_reward_parity.py
python -m unittest discover -s tests -p "test_*.py" -v

# 3. Verify commit-message & author hygiene
git log --all --format="%an <%ae>" | Sort-Object -Unique
git for-each-ref
```

### Phase 5 — Controlled Remote Update & Post-Rewrite Verification

1. Freeze all concurrent pushes/branches on `origin`.
2. Push rewritten `master` (and verified tags only) from `D:/tmp/fg-rewrite.git` with `--force-with-lease` / controlled mirror update; delete any obsolete remote branches.
3. Complete §5 (delete pre-rewrite Actions runs/artifacts, scrub issue history, request GitHub Support unreachable-object cache purge).
4. Re-clone fresh from `origin` into a brand-new directory (never merge old local history into rewritten history!) and re-run `python tools/audit_release_privacy.py --history --fail-on-any-sensitive`.
5. Restore local ignored raw evidence into your working checkout from your protected offline backup using:
   ```powershell
   python tools/preserve_private_evidence.py --repo . restore-raw --backup "D:/private-backups/flippergotchi-pre-public"
   ```
6. Complete [RC7 licensing sign-off](../THIRD_PARTY_NOTICES.md) and record RC9 approval in [docs/first_public_release.md](first_public_release.md) before changing repository visibility to Public.

---

## 7. Ongoing Prevention Controls

- Keep raw captures, device configs (`wifi_profiles*.txt`, `active_targets.txt`, `router_speed_test.txt`), editor undo files (`*.un~`), generated PDFs, and `private/` strictly gitignored.
- Run `python tools/audit_release_privacy.py --fail-on-current-sensitive` alongside `python tools/check_no_secrets.py` before every release candidate freeze.
- Never print raw matched candidate values in CI logs; always review detailed JSON inventories strictly on a private workstation.
