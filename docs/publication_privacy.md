# Publication privacy — same-repository review

Status: initial audit and current-tree cleanup, **not cleared for public visibility**. Preserve this repository, its useful non-sensitive engineering history and scientific summaries. Do not create a replacement repository by default. Keep original raw research data locally at existing gitignored paths or in a protected local archive, not a public Git branch. Only Git's publication surface is being sanitized.

## Verified findings

- Pre-cleanup tree: 165 tracked experiment/learning `.log` or `.ndjson` files (about 3.04 MB), despite ignore rules. Sample logs include network identifiers. Remove the raw copies from the public-facing tree; retain reviewed aggregate results and manifests. The separately documented synthetic known-answer fixture is not classified as a real capture.
- 19 private agent memory files and one temporary evidence map were tracked. Samples contain network identifier patterns and private workstation paths. They are outside the public product.
- At review time one branch (`master`), no tags, no releases, no pull requests and two issues were visible. Issue text/comments were sampled by identifier-pattern checks; this does not prove clearance. The Actions artifact endpoint reported 216 artifacts. Review all available runs/logs and retained artifacts, including earlier builds, separately.
- Original historical blobs still exist after a normal cleanup commit. Credential-only current-tree CI does not scan all history, file formats, network identifiers, personal data or GitHub-side surfaces. Do not mark RC6 complete.

## Second current-tree cleanup and deletion scope (2026-12-26)

A further tree inspection found 136 raw `start_debug.txt` files, two exported `active_targets.txt` files and one `router_speed_test.txt` file. The target exports contain actual primary/secondary SSID/BSSID fields and the speed-test export contains a real local target address. These are private operational data, not public examples. This cleanup removes all 139 copies from current HEAD and prevents accidental re-addition; manifests and scientific summaries are retained. The deleted bytes remain in old Git objects until the verified history rewrite.

Permanent removal scope includes all real raw captures (including debug output, packet/handshake material, raw IQ), actual profile/target/speed-test exports, private agent diaries/temporary evidence maps, and legacy scratch `out/`/temporary capture artifacts. Preserve synthetic fixtures only when independently identified as synthetic. For useful source/docs/JSON/SVG reports, remove actual identifiers, credentials, private paths and identifying metadata rather than deleting numerical evidence; keep standard example identifiers and generic field names distinct. The expanded scanner emits only categories, counts and optional current path indices to CI; the local JSON inventory supplies paths for private review. It does not publish matched values.

## Confirmed credential and default-target exposure

A documented earlier experiment confirms a plaintext Wi-Fi profile was once committed. This is a genuine credential exposure, not a regex-only candidate. The affected credential must be treated as compromised and rotated if still in use, including any reuse elsewhere. Do not copy its value, structure, captured proof or real network identifiers into public notes.

The Flipper app had actual maintainer target SSIDs/BSSIDs as compile-time defaults. These defaults are now empty; users must configure authorized targets locally. The previous synthetic handshake fixture also reused a real AP identifier; it was replaced with a fully fictional known-answer dataset. The original fixture and source/configuration values must be purged from reachable history, not merely overwritten. Personal operational details have been removed from the corresponding learning data pack.

## Expanded inventory (after debug/config removal)

The private history inventory at the bilingual README cleanup commit found 463 distinct path candidates: 254 raw-evidence paths, 175 debug/config exports, 20 agent records, 13 scratch/build paths and one secret-file-name candidate. It examined 2,392 reachable blobs, of which 2,278 were text and 114 were binary or undecodable. The 518 historical text candidates are **not all confirmed secrets**; match classes include ordinary source fields, examples and actual identifiers. The profile format and source-default correlation are now checked separately. Do not copy any matched credential or identifying value into the inventory.

Nine JSON/Markdown/LaTeX analysis reports with actual AP tables were converted to report-local ordinal labels while preserving numerical measurements. These labels are not cross-report identity keys. This is a privacy transformation of derived reports, not a rewrite of raw measurements.

## Measured first private CI audit (2026-12-26)

The first cleanup removed all 165 tracked experiment/learning log files and all 19 private memory files plus the temporary map from current HEAD. Read-back confirmed zero of those paths remained; the synthetic fixture was retained. The [first cleanup CI](https://github.com/haotianh9/flippergotchi/actions/runs/51990160511) passed repository integrity, Markdown links, existing credential checks, both FAP builds and 258 regression tests.

The full-history triage in that private CI reported:

| Surface | Count |
| --- | ---: |
| Current tracked paths | 966 |
| Current path candidates | 2 |
| Current text files with at least one candidate pattern | 90 |
| Current other files not content-reviewed by text scanner | 21 |
| Historical unique path candidates | 279 |
| Historical raw-evidence paths | 254 |
| Historical private-agent paths | 20 |
| Historical secret-file-name candidates | 5 |
| Historical reachable blobs | 2,366 |
| Historical text blobs inspected | 2,252 |
| Historical text blobs with at least one candidate pattern | 417 |
| Historical binary/undecodable blobs | 114 |

The two current path candidates were the Wi-Fi profile **source implementation** (.c and .h), not actual saved profile files. The path classifier was corrected to avoid this false positive; rerun before claiming updated counts. Other pattern hits can include deliberately synthetic data, source field names, example paths and actual identifying information. Neither all 90 nor all 417 are proven sensitive or proven harmless. Manually classify them; do not dump matched text into CI logs. The 279 historical candidates are from the pre-correction path classifier, not an exact deletion list. Historical path aliases and binary contents remain in scope. Audit counts are a snapshot, not permanent truth.

**Current decision: NO-GO for public visibility.** The current-tree cleanup is real, but historical blobs, local backup/rewriting, content and metadata review, Actions artifact/log cleanup and license clearance are unfinished. Keep the existing repository private while those gates are closed.

## Local preservation before sync or history rewrite

The owner's explicit requirement is to **retain all original information locally**. Removing a tracked path from Git is not permission to delete the local research archive, and a normal pull may delete a formerly tracked file. Preserve first, then synchronize. Do not push an archive branch, backup bundle, private report, or recovered configuration to GitHub.

- Existing raw run paths under `experiments/`, `learning/`, `pentest/` and local capture/work directories can remain in the checkout when ignored and untracked. This preserves existing analysis workflows.
- The new root `private/` is ignored. Use it for original unredacted reports, personal learning notes, local configuration copies and recovered historical data. Keep tracked public reports separate; avoid copying private originals over them.
- Use protected, preferably encrypted local storage for the independent backup. Old exposed credentials are historical evidence, not operational credentials; rotate them and do not reactivate them. Do not publish backup contents or its private manifest.

[Local preservation tool](../tools/preserve_private_evidence.py) is read-only with respect to the repository during backup. It creates a Git bundle of all locally reachable refs/HEAD, verifies an independent mirror and its refs, and copies local evidence directories plus modified/untracked non-ignored files with SHA-256 verification. It never pushes, deletes or prints file contents. Include any evidence outside the default roots explicitly; review symlinks, nested repositories, external storage and unreachable local objects separately. Keep the backup outside the checkout; the tool does not provide encryption itself.

Before the first pull containing privacy cleanup, obtain the script via the private GitHub file page or `git fetch origin` and extract it without changing the working tree. Run it from a full authenticated checkout, with a new destination on protected storage:

```powershell
python tools/preserve_private_evidence.py --repo . backup --destination "D:/private-backups/flippergotchi-pre-public"
```

If the script is not yet in the local checkout, download it to a temporary directory and substitute that script path in the command. Do not pull first just to obtain it. After verification and normal sync, restore missing raw paths from the backup only where they are untracked and ignored:

```powershell
python tools/preserve_private_evidence.py --repo . restore-raw --backup "D:/private-backups/flippergotchi-pre-public"
```

Restore-raw does not restore credential/target configuration files into live paths and never overwrites existing local files. If an earlier cleanup was already pulled, recover the most recent available versions of historical private files in bulk, including old configuration and work-memory files, into ignored `private/recovered-history/`. The optional flag also restores missing ignored raw evidence at its original paths (after restoring the live worktree backup):

```powershell
python tools/preserve_private_evidence.py --repo . recover-history --backup "D:/private-backups/flippergotchi-pre-public" --restore-original-raw
```

All original committed versions remain in the independent recovery mirror. Historical configuration copies are archived, not automatically installed on the device. To recover a pre-cleanup file or report without reintroducing old Git objects into the clean repository, read it directly from the recovery mirror into an ignored location:

```powershell
python tools/preserve_private_evidence.py --repo . recover-file --backup "D:/private-backups/flippergotchi-pre-public" --ref <old-commit> --path <repo-relative-file>
```

The destination is under `private/recovered/<commit>/`, not the original tracked public path. The historical mirror remains a private backup, not another public repository. Verify local evidence coverage before any history rewrite. The current connected GitHub session cannot verify files or backups on the owner's workstation.

## Publication decision and sequence

1. On the authenticated local checkout, follow the local preservation procedure above and make a verified backup of the full reachable Git history and original local evidence to encrypted/access-controlled storage outside the checkout. Verify restoration on a separate local copy. Do not push an archive branch/tag back to this repo. Rotate actual exposed credentials or tokens if found.
2. Run `python tools/audit_public_release.py --history --out tmp/publication_privacy_inventory.json` in a full clone. This is a non-destructive triage tool; candidate counts and paths (local JSON only) are not a complete privacy/security audit. Use additional redacted secret scanning (e.g. Gitleaks), review manifests, free-text notes and author/commit metadata, media/figure metadata and binary artifacts. Replace identifiable fields with explicitly synthetic or privacy-preserving values; never mislabel modified data as raw measurement. Keep scientific summaries where rights and privacy permit.
3. Check all remote refs and path aliases, not just HEAD. Use a fresh local mirror and `git-filter-repo --sensitive-data-removal` (version >=2.47) with an exact reviewed path/removal and replacement specification. The private memory directory, temporary evidence map, real raw logs and any additional sensitive files across history must be included. Review a dry-run/disposable rewrite; do not indiscriminately drop all experiment directories or all JSON/figures. Rebuild historical documentation links that require correction. A normal `git rm` and `.gitignore` do not purge old objects.
4. Compare the cleaned candidate tree and retained history, verify source/build/test integrity and private backup, then update the original remote through a controlled history rewrite. Freeze concurrent pushes, check remote HEAD/refs before updating, and have all local clones re-clone or rebase onto clean history (never merge old history). Record the commit mapping privately; old public references may need updating. GitHub Support may need to remove cached objects/refs that still expose non-rotatable sensitive data; do not assume force-push itself is sufficient.
5. Inspect and, when needed, remove historical Actions runs/logs/artifacts and sensitive issue/comment content. Review forks, deployments, LFS, archived refs and cached pages. GitHub makes Actions history and logs visible when a repo goes public. The connector currently supports repository/commit reads and ordinary Git writes, not full local object-store rewriting and verified off-repository backups or complete Actions deletion. Perform the missing operations in the authorized local environment before changing visibility.
6. Re-run the history and current-tree audit on a clean clone of the rewritten remote, review all remaining candidate matches manually, verify build and documentation, complete [licensing review](../THIRD_PARTY_NOTICES.md) and record explicit release approval. Only then change the existing repo to public.

Official procedures: [GitHub sensitive-data removal](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository), [repository visibility consequences](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility).

## Prevention

Keep raw and private data outside Git; use session summaries and deterministic synthetic examples in public. New CI must not publish sensitive candidate strings, even when it fails. Add pre-commit/push protection and enforce a clean path inventory for the eventual release. Current audit output intentionally shows counts, not network identifiers, credentials or private path contents. Review results on a private workstation.

**Release criterion:** no unreviewed sensitive material in the intended public surface; independent history, asset and metadata review complete. A green build, a clear HEAD or a custom license change alone is insufficient.
