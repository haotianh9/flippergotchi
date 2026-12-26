# First public release — S3 Unified RC1

**Proposed distribution:** FlipperGotchi v1.0.0-alpha.1 (GitHub pre-release).
**Status:** preparation only, 2026-12-26; repository remains private. Baseline: [91f30ad](https://github.com/haotianh9/flippergotchi/commit/91f30adefdd56efa4e8eccf25de7c188ad7495e4).

This document owns the first-release scope, work order and go/no-go gates. The [Radio OS roadmap](sdr_lte_integration_plan.md) continues to own long-term R0–R10 engineering goals; the [validation matrix](flippergotchi_validation_matrix.md) owns existing hardware evidence. The first release is not completion of the research project.

## 1. Release promise and product scope

A new user with a supported ESP32-S3 board, Flipper Zero, SD card and computer can obtain a matching FAP/firmware pair, install it, make useful passive radio measurements, stop safely, save/export a bounded session, reproduce a supplied example, and restore the board without the maintainer's computer or private data. Use one unified S3 runtime, one resource arbiter and one Flipper UI. No routine firmware swaps or reboots; no claim that shared radio hardware can receive independent services simultaneously.

The proposed public profile is **field RX-only with BLE**. Keep the existing lab and legacy backends as separate development/reference tracks, not public alpha binaries or dependencies. This is a release-scope proposal, not a change to the eventual unified research architecture.

| Capability | Alpha commitment | Acceptance scope |
| --- | --- | --- |
| Wi-Fi AP/beacon/RSSI and aggregate packet/CSI observations | Core | Passive summary-level measurements on controlled sources |
| BLE passive advertisement observation | Core | Own reference beacon, summary counts, stop/restore |
| SDR spectrum/power and bounded IQ snapshot | Core | Controlled test signals; frequency/relative-response sanity, CRC; uncalibrated amplitude explicitly labeled |
| Shared radio arbitration, Flipper controls, SD logs, export, offline analysis | Core | Same image, complete/error-labeled sessions, clean-clone example |
| Walk Survey | Experimental, only if separately qualified | One-start portable summary collection; no multi-site scientific efficacy claim |
| RR/EDF/UCB | Research preview, not public automatic default | Passive bounded policies only if qualified; report missed deadlines, no superiority claim |
| LTE/NR synchronization/PBCH/MIB | Research note or offline synthetic example | On-device vectors passed; no ambient cell detection or modem claim; not a core field feature |
| S2/Marauder | Historical/reference development | Not a second officially supported release binary |
| Lab Wi-Fi/BLE TX, legacy intrusive/credential-oriented workflows, raw waveform TX and cellular link operation | Outside alpha distribution and support | Keep separate from the public product; no TX-enabled public binary |
| Calibrated wideband instrument, full-rate IQ streaming, GNSS/M17 and complete 4G/5G terminal | Later research | No release claim |

## 2. Engineering work packages

All core gates apply to the **exact same** RC source commit, FAP, S3 image, build profile and supported board. Older engineering runs are useful prior evidence, not an automatic pass. Record artifact hashes, SDK/API, board, config, run IDs and failures. Re-run affected gates if any binary changes.

| ID | Task | Completion test |
| --- | --- | --- |
| RC1 — public runtime | Freeze S3 field BLE profile and matching public FAP. Use passive allowlist at dispatch, auto and launch-argument boundaries, not only menus. Remove/disable legacy intrusive actions, lab controls, credential/raw frame collection and unsafe entry points from public distribution. Unknown/wrong backends fail closed. Review source distribution scope and host entry points. | Negative tests prove unsupported actions cannot run or be auto-selected; no prohibited TX symbols; controlled RF checks show no unintended transmissions. Normal passive operation does not silently join, probe, advertise or reconnect. |
| RC2 — build and identity | Pin exact ESP-IDF commit/toolchain, uFBT/FAP API and host dependencies. Remove mandatory local absolute paths/private dependencies. Keep all nine optional vendor references uninitialized in public CI; build and package without their source trees (including correct reference metadata and no standalone ESP-SDR bundle). Keep profile-specific output dirs. Fix stale r9-1 bundle label and clarify FGCAP LTE_RX:0 versus synthetic/experimental cellular support; do not simply advertise an unsupported capability. Generate identity from the actual build. Add CI for public FAP plus S3 field BLE build, linked-symbol guards, tests and checksums. | Clean checkout builds and packages both artifacts on a documented host/CI without the maintainer's files or initialized vendor references; manifest matches runtime identity and exact hashes. Current FAP CI alone does not satisfy this. |
| RC3 — resource reliability | Diagnose transient internal RAM allocation peaks by service; reuse current regression and soak tools; test >=100 mixed-service acquire/stop/release transitions and >=60 minutes continuous core workload. Preserve existing 60,000 B internal-free-heap floor; no threshold relaxation to make a run green. | Zero unintended resets, resource guard/command failures, CSI ramps, OOM or silent loss; heap recovers to baseline, minimum internal free heap >=60,000 B and adequate stack headroom. This narrower public-profile test does not close full R8 automatically. |
| RC4 — measurement quality and data | Repeat each core action (proposed >=10 trials each) with controlled AP, BLE and SDR reference source. Check frequency and relative response, units, channels, timing, sequence/CRC where relevant. Test stop/cancel, busy/unsupported, SD missing/full, malformed messages, bounded backpressure, serial disconnect/reconnect and interrupted export. | Core actions return correct bounded measurements and explicit errors; complete sessions have verified manifests, incomplete sessions are marked recoverable/incomplete. No absolute calibration or continuous raw streaming claim. |
| RC5 — installation and recovery | Qualify exact board/revision, flash/PSRAM, power budget, wiring, Flipper firmware/API and host OS. Verify clean blank-board install and direct recovery/rollback, separately from PC-via-Flipper update. Test on independent clean environment and ideally second board/tester. | A tester follows public quickstart, verifies hashes and runtime identity, runs first measurement, exports and restores without private tools or undocumented steps. No unattended flashing claim. |
| RC6 — public privacy and history | Default summary-only, session-scoped identifiers or no identifiers. Inspect source tree, all history/refs, issues/PRs, Actions logs/artifacts and binary/figure metadata for credentials, device names, identifying RF data, exact locations, private paths and unrelated private research. Review public allowlist. | No sensitive/uncleared material in intended publication surface; rotate any exposed credentials. Existing Wi-Fi-only hygiene check is insufficient alone. |
| RC7 — licensing and provenance | Owner chooses licensing/publication model; review actual pinned third-party licenses, copied/derived source, SDK/Flipper linkage, RF dump-register provenance, binary redistribution, corresponding-source and attribution obligations. Complete notices and release SBOM. | Distribution rights resolved or affected materials omitted; maintainer records decision. Current custom license is not changed automatically. |
| RC8 — documentation and examples | Finish [quickstart](quickstart.md) with actual verified wiring diagram, real screenshots, install/rollback and example commands. Keep user-first README/quickstart distinct from optional version-linked learning and developer resources on the same branch. Release downloads contain only allowlisted product files, required notices and examples, not the reference library or whole curriculum. Complete README, supported-board list, release notes, [contributing](../CONTRIBUTING.md), [security](../SECURITY.md), [notices](../THIRD_PARTY_NOTICES.md) and sanitized example output. | Independent user reproduces a controlled measurement/fixture analysis; all links resolve in the intended public tree; no nonexistent assets or unsupported claims. |
| RC9 — publish decision | Freeze exact candidate, stage privately, review RC1–RC8 and optional scope. Record sign-off, commit, version, artifact hashes and support limitations. | Only after owner explicitly approves actual publication and visibility: create exact tag, publish GitHub pre-release and verify downloaded assets. |

### Optional feature gates

Walk Survey: at least three fresh portable sessions of at least 30 min each, real manual MARK, verified completeness, no unaccounted UART drops, bounded power/storage and interruption recovery. If it fails, leave it out of the public default UI and disclose its research status. Multi-location matched scientific A/B is not a first-release prerequisite.

Scheduler preview: qualify bounded passive task selection and stop/cancel; report service exposure and missed deadlines; repeat comparisons under matched conditions. Use manual/bounded round-robin as the public default unless adaptive behavior is qualified. Scientific field superiority is not an alpha gate.

Cellular: synthetic selftests and explicit limitations may be documented after public-scope/provenance review. Real OTA acquisition, additional cellular protocol stages and full communication remain research milestones.

## 3. Work order

1. **Freeze scope and make S3 builds reproducible (RC1/RC2).** Fix public capability contract, version/manifest and CI; identify exact supported board/host. Start RC7 license review in parallel so rights blockers are discovered early.
2. **Qualify the core public pair (RC3/RC4).** Fix RAM peak and transport failures first, then repeat cross-service, measurement, recovery and 60-minute tests. Keep all failed evidence.
3. **New-user onboarding (RC5/RC8).** Clean install, recovery, independent first-use test, screenshots and one small reproducible measurement example. Revise docs against actual results.
4. **Review distribution (RC6/RC7).** Audit current source, history and release assets; complete third-party notices and SBOM. Preserve this repository and sanitize its full reachable history before making it public; use a separate snapshot only if clearance cannot be achieved and the owner changes that decision.
5. **RC freeze and release (RC9).** Freeze candidate, verify all mandatory gates and exact hashes, privately stage assets; maintainer decides go/no-go. Do not start new protocol work on the release-critical path.

## 4. Current gaps at the baseline

- `unified-r9-2` Lab TX+BLE (858,800 B) and matching FAP passed 14/14 + 14/14 regression checks. They are **not** a qualified public field pair. A field BLE sibling has been built; it needs exact-version acceptance.
- M20 605.87 s soak: zero net heap loss, zero reboots and guard/command errors; 11/12 checks because low-watermark was 26,244 B versus 60,000 B requirement. No 60-minute gate yet. See [M20](../experiments/sdr_integration/r9_2_e2e_mib_and_r8_soak_2026-12-26.md).
- Current CI builds FAP dev/release channels and repository integrity tests; no pinned S3 public-build job. Windows build helper has maintainer-specific default paths.
- Current package manifest can report r9-1 for r9-2. Runtime cellular capability flag and implemented experimental scan/selftests need unambiguous definitions.
- Four-wire PC bridge update is proven; untethered update and blank-board/new-user recovery are not proven by this result.
- 30-min legacy Walk lost 135,889 UART bytes; shorter unified Walk passes do not settle portable reliability. R9 hardware scheduler A/B is short and not a field efficacy study.
- Indoor LTE and NR sweeps detected 0/9 each. Do not require an OTA cell decode to release a non-cellular measurement alpha.
- No GitHub Release at baseline; no final public artifacts, privacy/history clearance, complete licenses or independent onboarding test.

## 5. Proposed release assets and version identity

- `flippergotchi-v1.0.0-alpha.1.fap`
- `flippergotchi-s3-field-v1.0.0-alpha.1.zip`: matched bootloader, partition table, app image, generated manifest, verified installation/recovery instructions and applicable notices.
- `flippergotchi-example-v1.0.0-alpha.1.zip`: synthetic or cleared controlled-source dataset, expected output and analysis instructions.
- `SHA256SUMS.txt`, release notes and actual third-party notices/SBOM.

Names are proposals, not currently available downloads. Manifest records source commit, release/runtime version, SDK/toolchain, FAP target/API, board/flash/PSRAM, actual capabilities/profile, binary sizes/hashes/offsets and evidence references. Internal FAP version 1.0 and milestones R0–R10 are not public tags.

## 6. Publication and license boundary

**Decision: keep the current repository.** It remains private until all reachable history, refs, discussions, workflow logs/artifacts and contents are reviewed and sensitive material is removed. Archive originals outside Git, rewrite only after verified backup, re-audit and resolve remote caches/old refs. See [publication privacy review](publication_privacy.md). A new branch alone does not hide history.

Current [LICENSE](../LICENSE) is a custom source-available license with an excluded-party clause, not an OSI-approved open-source license. The owner requested review and correction; the license is now explicitly scoped to rights-cleared original material. Preserve upstream licenses and resolve the SDR/FAP combined-distribution gates before release. Do not market the project as OSI open source under that license. See [OSI definition](https://opensource.org/osd), [GitHub visibility consequences](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility) and the [pinned-license and provenance inventory](../THIRD_PARTY_NOTICES.md).

## 7. Go/no-go record

| Record | Current status |
| --- | --- |
| RC candidate commit and exact artifact identities | Pending |
| Public scope / supported board and host | Proposed, not qualified |
| RC1–RC8 evidence and optional features included/omitted | Pending |
| Privacy/history and license sign-off | Initial audit and current-tree cleanup done; history rewrite, remaining candidate review, component licensing and artifact clearance pending (RC6/RC7 NO-GO) |
| Independent installation and rollback evidence | Pending |
| Maintainer approval to publish | Pending |

After release, retain the exact tag and manifest, triage user reports, issue small bug-fix pre-releases and continue the existing long-term Radio OS roadmap. First-release limitations are not permanent limits on research.
