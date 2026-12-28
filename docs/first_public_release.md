# First public release — S3 Unified RC1

**Target:** `v1.0.0-alpha.1`, GitHub pre-release.

**Current decision (2026-12-28): minimum first alpha with existing equipment; no permission emails, no additional RF instrument or second board, no automatic GPL conversion, same repository, approved history sanitation.** M26 `unified-rc1-2` passed the two strict 60-min endurance runs and the tested standard communications on exact [CI 52259810259](https://github.com/haotianh9/flippergotchi/actions/runs/52259810259) (`68c1bd6`); final M26 [CI 52300741124](https://github.com/haotianh9/flippergotchi/actions/runs/52300741124) (`2cb3d1e`) 6/6 green, 407 tests reported. The [M26 report](../experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md) retains all measurements and failures. The existing private draft (8 assets) is not publication approval. RC6/RC7 remain NO-GO.

This document is the single current release checklist; [Radio OS roadmap](sdr_lte_integration_plan.md) and historical reports retain longer-term goals. Do not treat historical incomplete research tasks as new alpha blockers.

## 1. Release promise and product scope

Use the existing ESP32-S3/Flipper Zero setup and Windows host. Preserve one unified runtime. Support only rights-cleared and demonstrably functioning capabilities; keep unqualified or uncleared development material private. No absolute RF measurement, measured emission ceiling, conformity or full cellular modem claim.

| Capability | Minimum scope decision |
| --- | --- |
| Wi-Fi passive, CSI, BLE observation, local logs/export | Core subject to actual source clearance |
| Wi-Fi active discovery / STA owned-link exchange | Retain tested normal standard communication with nominal conservative driver power and bounded explicit authorization |
| BLE advertising / encrypted GATT server | Retain; M26 9/10 standalone + 149/150 mixed peer exchanges, 0 CRC errors. Accept evidence of functionality and record two unsuccessful host discovery attempts, not 10/10 success. |
| BLE central/client and SoftAP | One focused test using existing compatible peer if available; if unavailable or unsuccessful, defer as unsupported, not a blocking dependency on new equipment |
| ESP-NOW peer exchange | Deferred; no second compatible device. No claim of bidirectional validation. |
| SDR spectrum/power/bounded IQ | Retain relative RX only if G2 rights cleared |
| Advanced SDR TX, live cellular TX, legacy intrusive/credential workflows | Outside first public admission; preserve lawful private research, no unrestricted TX |
| RX-only | Separately tested optional build; no normal switching required |
| Walk Survey / adaptive scheduling | Existing optional research, not a first-release prerequisite |

The project-level instrument requirement is removed for ordinary standard Wi-Fi/BLE TX. TX-B remains **software/driver policy evidence only**; `sdr_calibrated=0` remains honest. Existing nominal 2 dBm Wi-Fi / -9 dBm BLE defaults and conservative caps, explicit permission, fault/stop/expiry gates and applicable board/antenna and radio requirements stay in force. Do not infer physical safety/compliance from logs, or admit any mode whose safe permitted operation is uncertain. External calibrated RF and additional peer hardware remain future work, not mandatory project tasks.

## 2. Engineering work packages

| Gate | Current minimum acceptance |
| --- | --- |
| RC1 / RC4 | Exact M26 standard services retain their tested status. Verify nominal driver setting/readback, denied unauthorized actions, bounded lifetime, data integrity and idle/disarmed restoration. No measured RF power or silence claim. Optional unverified modes must remain unavailable as supported release actions (not just hidden menus). |
| RC2 | Passed pinned clean CI for existing pair. Repeat for changed candidate/source scope. |
| RC3 | Passed separate 3613.356 s passive and 3609.633 s mixed, 1231/1049 transitions, 80380/75584 B heap minima, 0 unanswered commands/resets/net drift. Preserve >=3600 s and >=60000 B criteria; rerun affected tests when executable/configuration changes, not solely for docs. |
| RC5 | Existing clean-host rehearsal and live RX-only/rollback retained. One direct USB install/recovery on existing board with verified backup and approved flashing, no mass erase or second board required. If not feasible, limit support to demonstrated bridge workflow and mark blank-board path unverified. |
| RC6 | Existing archive/restore and disposable rewrite evidence retained; refresh final backups, rotate exposed credentials, owner-only approved remote rewrite, cleanup and fresh-clone audit. |
| RC7 | No outbound correspondence; resolve by existing licenses and provenance, compatible independent material or explicit distribution exclusions. G5 cleared; G1/G2/G4 not presumed cleared. No license conversion. |
| RC8 | Same-page bilingual README, Quickstart, examples, concise known limitations and actual release scope. |
| RC9 | Reconcile final source, verified assets, notices/SBOM/checksums; explicit owner publication decision after all applicable gates. |

### Optional feature gates

No purchase/borrowing of extra hardware, extra software package registry, web site deployment, new protocol work, full cellular/SDR TX or confirmatory field science for this alpha. Any optional feature becomes supported only after actual relevant evidence. Retain all original work privately. Do not weaken negative safety/authorization checks.

## 3. Next work order — RC1-2 and MITNC-preserving publication

### Step 1 — Freeze the tested baseline

- [x] M26 exact CI pair (`68c1bd6`) and two 60-minute tests, Wi-Fi STA 10/10, BLE server real exchanges, RX-only and rollback, private draft.
- [ ] Keep that pair as reference; verify current identity, passive/disarmed boot, driver defaults, final idle/disarm and existing host-fix regression. Do not re-open RC1-3 for a documentation-only change.

### Step 2 — Finish only feasible communication checks (RC1/RC4)

- [ ] Use existing Windows/owned equipment; check ordinary STA, BLE advertising/server and passive observations. Reuse M26 results; one focused BLE-server repeat after the host fix is useful, not an endless 10/10 pursuit. Preserve all unsuccessful attempts and error labels.
- [ ] Try SoftAP client and BLE central encrypted exchange once if an already available compatible peer can be used without disrupting primary network or bypassing authentication. If blocked, explicitly defer. ESP-NOW peer validation and S2 external reference replug are deferred. No instrument or new board required.
- [ ] At freeze, enforce the included/unsupported capability list in FAP, UART and host/automation dispatch. Use existing build/profile gates; no new architecture. Unsupported/unauthorized operations fail closed; repeat affected hardware/CI tests if gating changes binaries. Keep power readback and low nominal defaults; no power escalation.

### Step 3 — One installation/recovery check (RC5)

- [ ] With existing S3, preserve verified recovery pair and any local state, confirm direct USB path, perform one approved safe install/rollback if feasible. No second board or destructive erase for the sake of a test. Record supported board/host and actual first-use results. Existing clean-host/bridge evidence is retained; explicitly disclose if physical blank-board onboarding remains unverified.

### Step 4 — Close the minimum distribution boundary (RC7)

- [ ] Use existing [MITNC clearance checklist](mitnc_permissions_and_clearance_pack.md), [forensic dossier](rc7_licensing_provenance_dossier.md) and [notices](../THIRD_PARTY_NOTICES.md). Do not send permission/counsel request emails, apply GPL conversion patches, or initiate a large speculative rewrite. Review existing applicable permissions and the actual source/linkage. Record only supported conclusions.
- [ ] For G1 FAP, G2 SDR RX/TX and historical S2 overlay, retain only material for which distribution under the chosen terms is established. If adequate basis is unavailable, withhold affected source and binaries from public distribution, including reachable history, while preserving all local originals. G4 accurate SPDX/notices follow actual rights; G5 already passed. Do not claim link-only submodule conversion fixes derivative/linkage obligations.
- [ ] If this means omitting a core FAP/SDR component, present one explicit minimum rights-cleared scope for owner approval rather than repeatedly waiting for permission. Full project stays private if full scope cannot be cleared. A reduced public source/tool distribution must be independently rights-cleared and accurately labeled, not advertised as the complete paired product. Retain MITNC on eligible original material, original third-party terms and attribution. Official Apps Catalog deferred. No emails.
- [ ] Leave optional pinned vendor gitlinks uninitialized; only convert to link-only if an actual layout/dependency need arises. Preserve pinned references and local checkouts. No removal solely to claim compliance.

### Step 5 — Approved cleanup once after scope freeze (RC6)

- [ ] Rotate historically exposed credentials now. Freeze intended final source/ref set and concurrent pushes. Refresh the verified 13,679-file archive and RC1-2 bundle with new local/ignored originals, archive draft assets/evidence outside Git, confirm restoration.
- [ ] Use [publication privacy runbook](publication_privacy.md) on a fresh disposable mirror with updated rules and all aliases. Review intended exclusions if rights-cleared scope is reduced. Verify exact approved final tree, all refs, no confirmed sensitive findings and tests. Do not erase attribution or claim that filtering itself cures license obligations.
- [ ] Owner executes controlled live update only after final backup/dry-run verification, under AGENTS.md. No automated force-push, no backup ref pushed. Remove affected old Actions/logs/artifacts/caches/issue histories and stale draft references after archiving required evidence. Re-clone, restore local ignored data and re-audit; keep original repository private.

### Step 6 — Minimal repository presentation and release (RC8/RC9)

- [x] Same-page bilingual README with in-page language anchors; old Chinese filename is only a compatibility pointer.
- [ ] Set repository About: description `A portable radio research platform for Flipper Zero and ESP32-S3: Wi-Fi, BLE, SDR observation, and controlled lab communications.`; website `https://github.com/haotianh9/flippergotchi/blob/master/docs/quickstart.md`; topics `flipper-zero, esp32-s3, esp-idf, wifi, bluetooth-low-energy, software-defined-radio, embedded-systems, radio-research`. In About settings keep Releases visible, hide unused Packages/Deployments if offered. No separate site or registry package. For authenticated owner CLI: `gh repo edit haotianh9/flippergotchi --description "A portable radio research platform for Flipper Zero and ESP32-S3: Wi-Fi, BLE, SDR observation, and controlled lab communications." --homepage "https://github.com/haotianh9/flippergotchi/blob/master/docs/quickstart.md" --add-topic "flipper-zero,esp32-s3,esp-idf,wifi,bluetooth-low-energy,software-defined-radio,embedded-systems,radio-research"`. No visibility flag.
- [ ] Rebuild from clean final history, reconcile old/new source mapping and exact executable hashes, requalify affected changes. Refresh existing draft only with cleared artifacts, correct notices/SBOM/manifest/checksums, supported scope and known limitations. Verify download and documented installation. No GitHub Packages publishing task.
- [ ] Owner separately approves final source/binary scope, tag and visibility after all applicable gates. Use existing private draft as staging; no public tag or repo visibility change while RC6/RC7 remain open.

## 4. Historical milestone evidence

The entries below record previous qualification snapshots. The active minimum checklist is section 3; old instrument/extra-peer/blank-second-board targets are historical or deferred, not current alpha blockers.

- **RC2 clean-checkout CI & exact product pair (`283c3b9`, [CI run 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469)) — PASS:**
  - `6/6` CI jobs GREEN (`362` tests, `vendor_submodules_uninitialized=true`, tracked `firmware/esp32_firmware/unified/partitions.csv` `d79b8f59eb2c...`, pinned ESP-IDF `v6.1.1` container + `ufbt 0.2.6` / Flipper SDK `1.4.3` API `87.1`, `17/17` CI `SHA256SUMS.txt` OK, `all_artifacts_same_commit=true`).
  - `public_unified` (`995,024 B`, `482bf3c6eedc9a01...`, `PASS [PUBLIC_UNIFIED]`, `bss_margin=57,264 B`, boots `DISARMED`, `sdr_tx` absent), `rx_only` (`806,688 B`, `b0a043c3caea303a...`, `PASS [RX_ONLY]`, `0` TX symbols, `bss_margin=58,400 B`), and `public_release` FAP (`157,856 B`, `5da073b925b186e4...`).
  - Full M24 evidence (including v1/v2 bit-level parity, all 5 live hardware bugs fixed, and v3 exact-CI hardware runs): [M24 RC1-1 report](../experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md) (superseding historical M23 baseline [rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md](../experiments/sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md)).
- **Exact-CI live hardware qualification on unbroken `29.0 min` boot `091f2e20`:**
  - **Single-invocation `tools/test_rc1_tx_suite.py --ble-peer`:** **`12/12` S3 + real BLE peer checks PASS in `22.88 s`** (`tx_a_profile_and_gate`, `tx_b_driver_power_policy`, `tx_d_ble_gatt_bidi`, `post_tx_passive_restore` all PASS; host `bleak-3.1.0` ↔ live S3 `UBLE_GATT_SRV auth=enc` `-9 dBm`: unauth `ATT 0x05` Read/Write reject, in-window re-advertising, paired LE SC, **`3/3` IEEE CRC32 Write + Notify + Read**, `clean_disconnect=1`, `rf_owner=IDLE`).
  - **Regressions & exact CI-FAP:** `r7` **`14/14`** and `r9` **`14/14`** PASS (`0` ramps); CI `public_release` FAP idle heap **`39,128 B`** (`6/6` live actions/exclusions on CI-FAP + `18/18` on v2, `0` drops/parse errors/reboots; `Deauth` & `SDRTx` rejected fail-closed).
  - **10-min passive & mixed soaks (same unbroken heavy boot `091f2e20`):** Passive **`18/18` PASS** (`605.921 s`, `51` cycles, `203` transitions, `1,020` `USCHED` steps) and Mixed **`22/22` PASS** (`609.872 s`, `51` cycles, `356` transitions, `102` admitted low-power TX ops), both **`heap_int_min_floor=60,088 B >= 60,000 B`** and **`0 B` net heap delta** (`121,988 -> 121,988 B`, `0` panics/overflows/ramps/drops). Honestly labeled **`PASS_SMOKE_ONLY`** — full `60-min` (`3,600 s`) passive and mixed runs remain open for RC3.
- **RC6 / RC7 / RC8 progress:**
  - **RC6:** Current tree (`885` files), unpacked v3 release bundle (`27` files), and 7 live Flipper RPC screenshots pass `tools/audit_release_privacy.py` (`0` sensitive findings). Offline bare mirror + Git bundle (`2,823,101 B`) verified and disposable `git-filter-repo 2.47.0` dry-run confirmed `0` effective true-sensitive leaks across `HEAD` and all `173` rewritten commits (live repo untouched).
  - **RC7:** [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) and SPDX 2.3 SBOM ([sbom_rc1.spdx.json](sbom_rc1.spdx.json), `39` packages / `59` relationships, refreshed to `283c3b947510`) validated. Maintainer Licensing Decision Gate (G1 FAP GPL-3.0 linkage, G2 `sdr_rx` provenance, G4 FAP SPDX headers) remains open.
  - **RC8:** [quickstart.md](quickstart.md) updated with 7 real sanitized 128×64 Flipper RPC screenshots; standalone example ZIP reproduced verbatim (`6/6` `test_rc1_example_repro.py` OK).
- **M25 final qualification & RC5/RC6/RC7 closeout (2026-12-28, frozen CI `52178448469` / `283c3b9`, zero FW/FAP edits — [M25 report](../experiments/sdr_integration/rc1_1_final_qualification_2026-12-28.md)):**
  - **Phases 1–3 live hardware:** Phase 1 real Wi-Fi STA `9/10` (`5/5` UDP + `4/5` TCP, `27/27` CRC32, `0` err, `10/10` post-TX CSI `0` ramps; Trial 10 transient 3 s `tcp_connect` fail-closed restore); Phase 2A real BLE Server **`10/10`** (`10/10` unauth `ATT 0x05`, `30` W / `60` R / `30` N, `0` CRC err, RTT `56.5–241.0 ms`, `10/10` silence + CSI restore); Phase 2B BLE Client honestly `BLOCKED_NO_BLE_PERIPHERAL_PEER` (WinRT RPA); Phase 3 Flipper `public_release` `12/12` + interactive `LabArm→BLEAdv→STOP(201.9 ms)→LabDisarm` + `12/12` adverse serial recovery PASS (`0` drops/errors/reboots).
  - **Phase 4A honest `FAIL` + RCA + grader fix:** Fresh-boot 60-min passive soak (`boot_id=06ded3f1`, `uptime_ms_start=9,385 ms`) ran cleanly for `53.51 min` (`3,210.604 s`, `2,720/2,720` cmds OK, `1,087` transitions, `6,508` leases, `80,428 B` floor, `0 B` drift), then silently hung on `seq=2721` (`USCHED`, `129` unanswered `lines: []`). Root-cause analysis identified unsubscribed `app_main` TWDT + unbounded `esp_nimble_hci_deinit()` / `nimble_port_stop()` blocking across `1,627+` NimBLE init/deinit cycles; endurance grader blindspot fixed fail-closed (`265380b`, re-grade exit `1` `FAIL`). **Phase 4B & Phase 5** are `BLOCKED_S3_HUNG_NEEDS_PHYSICAL_RST`.
  - **Non-destructive RC5/RC6/RC7 closeout:** RC5 clean-host onboarding rehearsal PASS ([rc5_onboarding_rehearsal_2026-12-28.md](../experiments/sdr_integration/rc5_onboarding_rehearsal_2026-12-28.md), physical blank-board flash pending); RC6 `13,679`-file local-originals backup + restore proof (`0` mismatches) + refreshed `78dced9` `0`-leak dry-run ([publication_privacy.md](publication_privacy.md), **NO-GO** pending owner rewrite); RC7 forensic dossier confirming `NoModem/components/esp_sdr/` is `GPL-3.0-or-later` (not `AGPL-3.0`), `50` FAP C/H files (`149` named `GLOBAL UND`), `check_source_provenance.py` (`0` uninventoried), and 3 verified staging patches outside Git ([rc7_licensing_provenance_dossier.md](rc7_licensing_provenance_dossier.md), **NO-GO** pending owner G1/G2/G4 sign-off).
- **M26 `unified-rc1-2` exact-CI live hardware qualification (2026-12-28, `68c1bd6` / [CI run 52259810259](https://github.com/haotianh9/flippergotchi/actions/runs/52259810259) `6/6` GREEN, `406/406` tests, MITNC `Gate G5: CLEAR`, [M26 report](../experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md)):**
  - **RC2 exact product pair (`68c1bd6`, `17/17` CI `SHA256SUMS.txt` verified):** `public_unified` (`1,007,440 B`, `f0b3f9f6...`, `PASS [PUBLIC_UNIFIED]`, `bss_margin=57,232 B`), `rx_only` (`813,840 B`, `dac6954a...`, `PASS [RX_ONLY]`, `0` TX symbols, `bss_margin=58,384 B`), `public_release` FAP (`157,860 B`, `3e175ff9...`, f7 / SDK `1.4.3` / API `87.1`).
  - **RC3 / TX-E — BOTH strict fresh-boot 60-min soaks PASS (independently re-graded with 100% parity):**
    - **Phase 3A PASSIVE (`PASSIVE_60MIN_QUALIFIED`, `24/24`):** `boot_id=3c3db584`, `s3_uptime_delta_s=3,613.356 s`, `elapsed_s=3,614.247 s`, `308` cycles, `1,231` transitions, `3,091/3,091` cmds, **`80,380 B` floor**, **`0 B` delta**, `0` reboots/ramps/faults/drops, `tx_always_disarmed=True`.
    - **Phase 3B MIXED `--ble-peer` (`MIXED_60MIN_QUALIFIED`, `28/28`):** distinct `boot_id=fbe7b600`, `s3_uptime_delta_s=3,609.633 s`, `elapsed_s=3,610.570 s`, `150` cycles, `1,049` transitions, `300` low-power TX ops (`150` SoftAP `<=8 qdBm` [`sta_joined=0`] + `150` BLE GATT `-9 dBm`, `0` SDR TX), **`149/150` real BLE GATT peer passes** (`298` W / `298` R / `298` N, `0` CRC err), `2,711/2,711` cmds, **`75,584 B` floor**, **`0 B` delta**, `0` reboots/ramps/faults/drops, `rf_owner_final=IDLE`, `final_tx_armed=0`.
  - **Phases 2 & 4 live hardware:** Phase 2A `14/15` (`UFAULT_SELFTEST ok=1` all 7 sub-checks, real BLE Server PASS; host WinRT `ABORTED→STARTED` race fixed post-run); Phase 2B Wi-Fi STA **`10/10`** (`5/5` UDP + `5/5` TCP, `30/30` CRC32, `0` timeouts, `75,468 B` floor); Phase 2C BLE Server `9/10` (`27` W / `27` R / `27` N, `75,176 B` floor; Trial 10 S3 `ok=1`, host `bleak` scan miss; + `149/150` mixed); Phase 2D BLE Client `0/1` (`discovered=1, connected=1`, Win11 WinRT `auth_reject`); Phase 2E R7/R9 **`14/14`** + `11/11` CI-FAP (`idle_before=142,632 B`, `running_csipsum=39,432 B`, `idle_after=25,816 B`, `Deauth`/`SDRTx` fail-closed); Phase 4 live CI `rx_only` **`6/6`** + Flipper `LabStat` `PROFILE:rx_only LAB_TX:0` + verified `3/3` rollback to `public_unified` (`boot_id=802dfb84`).
- **Historical M26 staging and then-open evidence (superseded by the minimum scope above):** Private draft pre-release refreshed to `68c1bd6` / CI `52259810259` (`8/8` assets) and offline RC6 backup bundle refreshed. Remaining gates before public publication: calibrated external RF power instrument (`sdr_calibrated=0`, TX-B), BLE Client encrypted round-trip on non-Win32 peripheral peer & dedicated `10/10` BLE Server repeat (`9/10` + `149/150` mixed achieved), SoftAP client (`sta_joined=0`) & 2nd ESP-NOW peer (TX-C/TX-D/TX-F), S2 `COM11` physical replug, physical blank-board USB install & recovery (RC5), owner-executed credential rotation + live history rewrite + GitHub log cleanup (RC6 `NO-GO`), and owner RC7 MITNC G1/G2/G4 clearance (`NO-GO`) + RC9 sign-off.

## 5. Proposed release assets and version identity

- `flippergotchi-v1.0.0-alpha.1.fap`
- `flippergotchi-s3-unified-v1.0.0-alpha.1.zip`: primary unified image, disarmed by default with qualified standard lab capabilities, matched bootloader/partitions, generated manifest, verified installation/recovery instructions and applicable notices.
- Optional `flippergotchi-s3-rx-only-v1.0.0-alpha.1.zip`: only if a genuinely compile-time RX-only build is qualified; no routine switching required. Advanced experimental lab assets are separately reviewed and not a mandatory public download.
- `flippergotchi-example-v1.0.0-alpha.1.zip`: synthetic or cleared controlled-source dataset, expected output and analysis instructions.
- `SHA256SUMS.txt`, release notes and actual third-party notices/SBOM.

These names are proposed final public assets; the existing private draft is staged. Publish only items whose source/distribution rights and supported scope are established. Manifest records source commit, release/runtime version, SDK/toolchain, FAP target/API, board/flash/PSRAM, actual capabilities/profile, compiled TX vs boot authorization, supported nominal driver power-policy table and explicit lack of physical calibration, binary sizes/hashes/offsets and evidence references. Internal FAP version 1.0 and milestones R0–R10 are not public tags.

## 6. Publication and license boundary

**Decision: keep the current repository.** It remains private until all reachable history, refs, discussions, workflow logs/artifacts and contents are reviewed and sensitive material is removed. Archive originals outside Git, rewrite only after verified backup, re-audit and resolve remote caches/old refs. See [publication privacy review](publication_privacy.md). A new branch alone does not hide history.

Current [LICENSE](../LICENSE) is a custom source-available license with an excluded-party clause, not an OSI-approved open-source license. The owner requested review and correction; the license is now explicitly scoped to rights-cleared original material. Preserve upstream licenses and resolve the SDR/FAP combined-distribution gates before release. Do not market the project as OSI open source under that license. See [OSI definition](https://opensource.org/osd), [GitHub visibility consequences](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility) and the [pinned-license and provenance inventory](../THIRD_PARTY_NOTICES.md).

## 7. Go/no-go record

| Record | Current status |
| --- | --- |
| RC1/RC2/RC3 baseline | M26 exact pair verified, pinned CI and both strict endurance runs passed |
| RC4 nominal software policy and peer communication | Driver readback and tested Wi-Fi STA/BLE server evidence retained; no calibrated RF claim. Optional BLE client/SoftAP if feasible; ESP-NOW deferred. Final capability admission check open. |
| RC5 | Existing clean-host and RX-only/rollback pass; existing-board direct USB check if feasible, no blank-second-board requirement |
| RC6 | Owner approved cleanup; original-data archive and bundle prepared, final rewrite/rotation/remote cleanup not executed |
| RC7 | MITNC retained, no permission emails; G5 clear, G1/G2/G4 rights boundary still NO-GO until established or affected material withheld with owner-approved scope |
| RC8 | Bilingual same-page README and draft docs/example present; final scope reconciliation pending |
| RC9 | Private draft staged; final assets, tag and visibility pending owner approval |

No public release until the applicable technical, rights and privacy gates are satisfied. Preserve all private research and local originals.
