# First public release — S3 Unified RC1

**Status (2026-12-28):** [`v1.0.0-alpha.1`](https://github.com/haotianh9/flippergotchi/releases/tag/v1.0.0-alpha.1) published as a GitHub Pre-Release on the now-**`PUBLIC`** repository (`haotianh9/flippergotchi`).

**Release record and honest governance disclosure (2026-12-28):** The tested `unified-rc1-2` S3 firmware (`68c1bd6`, `0 B` S3 firmware/config diff to `v1.0.0-alpha.1`) and scoped `public_release` Flipper FAP (`152,812 B`, live verified at `ccde099` / [CI 52333375347](https://github.com/haotianh9/flippergotchi/actions/runs/52333375347)) are published with MITNC retained on rights-cleared original material. The [M26 report](../experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md) retains all measurements and failures. **Open post-public advisories:** The repository owner flipped `haotianh9/flippergotchi` to `PUBLIC` and authorized publishing `v1.0.0-alpha.1` *before* executing the live `git-filter-repo` history rewrite / Actions cleanup (Step 4, RC6) and *before* closing Gate G1/G2/FAP-G4 rights approval (Step 3, RC7). Rotate any historically exposed Wi-Fi credentials immediately ([publication_privacy.md](publication_privacy.md)); Step 3 and Step 4 remain explicitly open below.

This is the release checklist. The [Radio OS roadmap](sdr_lte_integration_plan.md) and [7-stage post-release development plan](sdr_lte_integration_plan.md#9-post-release-development-plan) govern ongoing work on `develop`.

## 1. Release promise and product scope

Use the existing ESP32-S3, Flipper Zero and Windows setup. Release the tested capabilities in one unified runtime after confirming distribution rights.

| Capability | Minimum scope decision |
| --- | --- |
| Wi-Fi passive, CSI, BLE observation, local logs/export | Core subject to actual source clearance |
| Wi-Fi active discovery / STA owned-link exchange | Retain tested normal standard communication with nominal conservative driver power and bounded explicit authorization |
| BLE advertising / encrypted GATT server | Retain; M26 9/10 standalone + 149/150 mixed peer exchanges, 0 CRC errors. Accept evidence of functionality and record two unsuccessful host discovery attempts, not 10/10 success. |
| BLE central/client and SoftAP | Tested on existing hardware and deferred to `dev` FAP: host has one active Wi-Fi adapter (no SoftAP peer), and Win11 unpackaged WinRT `GattServiceProvider` rejects unbonded `ENCRYPTION_REQUIRED` pairing (`auth_reject`). Excluded fail-closed from `public_release` FAP. |
| ESP-NOW peer exchange | Deferred to `dev` FAP: a second compatible device is needed for bidirectional testing. Excluded fail-closed from `public_release` FAP. |
| SDR spectrum/power/bounded IQ | Retain relative RX only if G2 rights cleared |
| Advanced SDR TX, live cellular TX, legacy intrusive/credential workflows | Outside first public admission; preserve lawful private research, no unrestricted TX |
| RX-only | Separately tested optional build; no normal switching required |
| Walk Survey / adaptive scheduling | Existing optional research, not a first-release prerequisite |

TX-B uses driver configuration and readback. The nominal defaults are 2 dBm for Wi-Fi and -9 dBm for BLE. Keep the existing power caps, authorization, expiry, cancellation and fault checks. Follow applicable equipment and radio requirements. External calibration (`sdr_calibrated=0`) and additional peer tests are deferred.

## 2. Engineering work packages

| Gate | Current minimum acceptance |
| --- | --- |
| RC1 / RC4 | Exact M26 standard services retain their tested status. Verify nominal driver setting/readback, denied unauthorized actions, bounded lifetime, data integrity and idle/disarmed restoration. Record runtime RF state and driver settings. Enforce the supported action list at dispatch. |
| RC2 | Passed pinned clean CI for existing pair. Repeat for changed candidate/source scope. |
| RC3 | Passed separate 3613.356 s passive and 3609.633 s mixed, 1231/1049 transitions, 80380/75584 B heap minima, 0 unanswered commands/resets/net drift. Preserve >=3600 s and >=60000 B criteria; rerun affected tests when executable/configuration changes, not solely for docs. |
| RC5 | Existing clean-host rehearsal and live RX-only/rollback retained. One direct USB install/recovery on existing board with verified backup and approved flashing, no mass erase or second board required. If not feasible, limit support to demonstrated bridge workflow and mark blank-board path unverified. |
| RC6 | Existing archive/restore and disposable rewrite evidence retained; refresh final backups, rotate exposed credentials, owner-only approved remote rewrite, cleanup and fresh-clone audit. |
| RC7 | No outbound correspondence; resolve by existing licenses and provenance, compatible independent material or explicit distribution exclusions. G5 cleared; G1/G2/G4 not presumed cleared. No license conversion. |
| RC8 | Same-page bilingual README, Quickstart, examples, concise known limitations and actual release scope. |
| RC9 | Reconcile final source, verified assets, notices/SBOM/checksums; explicit owner publication decision after all applicable gates. |

### Optional feature gates

Use the available equipment. Keep optional protocols, external calibration and confirmatory field studies for later releases. Retain research data privately and preserve safety checks.

## 3. Next work order — RC1-2 and MITNC-preserving publication

The current release baseline is the M26 CI pair (`68c1bd6`). The two 60-minute tests, Wi-Fi STA, BLE server, RX-only and rollback have passed. Use existing equipment and preserve the original research data. The following checklist covers the remaining work.

### Step 1 — Repository presentation

- [x] Same-page bilingual README; the old Chinese file redirects to the Chinese section.
- [x] Shared `AGENTS.md` and [.agents/skills/](../.agents/skills) guide all contributors; legacy `.workbuddy-ai/` skills and memory records are archived outside Git under ignored local `private/` storage (`0` tracked files).
- [x] Set and verified the GitHub About description, homepage (`docs/quickstart.md`), and all eight topics via `gh repo edit` / `gh repo view`. Repository visibility is now `PUBLIC` (owner-flipped on 2026-12-28), and `v1.0.0-alpha.1` is published as a GitHub Pre-Release. Hiding unused Packages and Deployments in the About sidebar remains a GitHub Web UI toggle.

### Step 2 — Local hardware check

- [x] Verified live S3 (`unified-rc1-2`, `public_unified`, unbroken `boot_id=802dfb84`, `armed=0`, `rf_owner=IDLE`, `wifi_actual_qdbm=8`, `ble_actual_dbm=-9`, `sdr_calibrated=0`, `guard_ok=1`) and Flipper FAP identities against M26 CI `52259810259` (`68c1bd6`). Post-fix BLE server smoke tests passed (`test_rc1_tx_suite.py --ble-peer --require-fault-selftest` `14/14` PASS + focused BLE server smoke PASS with `unauth_rejects=1`, `3/3` CRC32, `rf_stopped_confirmed=True`, post-TX `UCSI ramp_detected=0`).
- [x] Verified peer-limited exclusions on existing equipment: host has only one active Wi-Fi adapter (SoftAP client exchange deferred); fixed WinRT `serve-peripheral` async start verified (`advertising_started=True`, `STARTED`), and live S3 `UBLE_GATT_CLI svc=1 auth=enc` reached `discovered=1, connected=1` before failing closed on Win11 `auth_reject` (BLE client deferred); ESP-NOW peer exchange and external RF calibration remain deferred.
- [x] Applied the final supported-action list fail-closed in the `public_release` Flipper FAP (`152,812 B`, `SHF_ALLOC = 81,530 B <= 84.5 KB`; `36` qualified actions): `LabAP`, `GattCli`, and `LabESPNow` (plus standalone `wifi_ap`/`espnow` arm scopes) are excluded from menus, registry, CLI launch, worker dispatch, and UART TX alongside `Deauth`/`EAPLab`/`EAPMan`/`PLab`/`SDRTx`, and retained only in the `dev` FAP profile (`FLIPPERGOTCHI_PROFILE_DEV=1`). S3 `public_unified` / `rx_only` sources stay unchanged, preserving M26's two 60-minute endurance passes (`3,613.356 s` passive / `3,609.633 s` mixed; floors `80,380 B` / `75,584 B >= 60,000 B`).
- [x] Checked serial topology and recovery pair: direct ESP32-S3 USB (`1A86:55D3` / `303A:1001`) is physically absent on the current 4-wire harness; preserved rollback bundle checksums are verified, the demonstrated 4-wire Flipper bridge path is documented, and blank-board direct USB installation remains marked unverified in [Quickstart](quickstart.md).

### Step 3 — Distribution scope

- [x] Reviewed the [MITNC checklist](mitnc_permissions_and_clearance_pack.md), [forensic dossier](rc7_licensing_provenance_dossier.md), and [notices](../THIRD_PARTY_NOTICES.md); completed `141/141` (`100%`) `LicenseRef-MITNC-1.0` SPDX headers on original Python files (`tools/` `58/58`, `analysis/` `37/37`, `tests/` `46/46`; `0` malformed/unexpected), verified Gate G5 `CLEAR` (`0/95` in-process `flipper.*` imports), inventoried historical S2 `sdr_bridge` overlay and gitignored S2 `ESP32Marauder/` fork, and recorded the Scope A vs Scope B decision table. The owner retains MITNC with no permission emails or GPL conversion.
- [ ] Obtain explicit owner approval for Gate G1 (FAP), Gate G2 (S3 `components/sdr_rx/*` and historical S2 `sdr_bridge` overlay), and FAP Gate G4 under [Scope A vs Scope B](mitnc_permissions_and_clearance_pack.md#5-proposed-minimum-public-release-scope-for-owner-approval). Keep uncleared material in the private local archive and out of any public source, reachable history, and binaries.
- [x] Kept the nine optional pinned `vendor/` references uninitialized in clean CI with upstream attribution preserved ([vendor/README.md](../vendor/README.md)).

### Step 4 — Offline backup, urgent credential rotation, and owner history cleanup (OPEN POST-PUBLIC ADVISORY)

- [ ] **URGENT — Rotate the exposed Wi-Fi credentials immediately** (repository is now `PUBLIC` while pre-rewrite history including commit `c53df16ab5` remains reachable; see [publication_privacy.md](publication_privacy.md#4-credential-rotation-checklist-immediate-owner-action-required)). Freeze the final source and stop concurrent pushes before rewriting history.
- [ ] Refresh final Git and local-originals backups at the frozen pre-rewrite commit (pre-merge `ede834f` `13,684`-file archive + clean-temp restore proof with `0` mismatches and `ccde099` Git bundle are verified; refresh once ready to rewrite).
- [ ] Follow the [privacy runbook](publication_privacy.md) on a fresh disposable mirror of the exact final refs (the `ede834f` `git-filter-repo` dry-run confirmed `0` effective true-sensitive leaks and exact tree parity; repeat on the final frozen refs with any approved scope exclusions).
- [ ] The owner performs the approved live history update after checking the exact old and new refs. Archive required evidence before clearing affected remote Actions/logs/artifacts/caches, issue histories and stale release references, request GitHub Support unreachable-object purge, re-clone the cleaned repository, restore ignored local data, and repeat the privacy scan.

### Step 5 — Publish `v1.0.0-alpha.1` and transition to `develop`

- [x] Built from clean-checkout 6-job CI on `master` (all 9 `vendor/` submodules uninitialized, `0 B` S3/FAP/LICENSE source diff vs hardware-verified `ccde099`, `17/17` CI `SHA256SUMS.txt` verified), refreshed `docs/sbom_rc1.spdx.json`, assembled the 8 allowlisted release assets (`7/7` `SHA256SUMS.txt`, `0` privacy leaks across unpacked files), and reconciled README, CHANGELOG, Quickstart, and examples with the actual `v1.0.0-alpha.1` scope.
- [x] Created annotated tag `v1.0.0-alpha.1` on `master`, published GitHub Pre-Release `v1.0.0-alpha.1` (converted from staging draft `500097090`; `0` leftover drafts), independently verified downloaded assets (`7/7` SHA-256 + verbatim `examples/rc1_sample_session/` analyzer reproduction), and created `develop` from `v1.0.0-alpha.1`.
- [ ] **Post-rewrite follow-up:** After the owner executes Step 3 (RC7) and Step 4 (RC6) live history sanitization, rebuild from the rewritten source and re-verify release assets/manifests against the cleaned history.

Ongoing work proceeds on `develop` (branched from `v1.0.0-alpha.1`) under the [post-release development plan](sdr_lte_integration_plan.md#9-post-release-development-plan). Keep Step 3 and Step 4 tracked until closed by the owner.

## 4. Historical milestone evidence

The entries below record previous qualification snapshots. The active minimum checklist is section 3; old instrument/extra-peer/blank-second-board targets are historical or deferred, not current alpha blockers.

- **RC2 clean-checkout CI & exact product pair (`283c3b9`, [CI run 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469)) — PASS:**
  - `6/6` CI jobs GREEN (`362` tests, `vendor_submodules_uninitialized=true`, tracked `firmware/esp32_firmware/unified/partitions.csv` `d79b8f59eb2c...`, pinned ESP-IDF `v6.1.1` container + `ufbt 0.2.6` / Flipper SDK `1.4.3` API `87.1`, `17/17` CI `SHA256SUMS.txt` OK, `all_artifacts_same_commit=true`).
  - `public_unified` (`995,024 B`, `482bf3c6eedc9a01...`, `PASS [PUBLIC_UNIFIED]`, `bss_margin=57,264 B`, boots `DISARMED`, `sdr_tx` absent), `rx_only` (`806,688 B`, `b0a043c3caea303a...`, `PASS [RX_ONLY]`, `0` TX symbols, `bss_margin=58,400 B`), and `public_release` FAP (`157,856 B`, `5da073b925b186e4...`).
  - Full M24 evidence (including v1/v2 bit-level parity, all 5 live hardware bugs fixed, and v3 exact-CI hardware runs): [M24 RC1-1 report](../experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md) (superseding historical M23 baseline [rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md](../experiments/sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md)).
- **Exact-CI live hardware qualification on unbroken `29.0 min` boot `091f2e20`:**
  - **Single-invocation `tools/test_rc1_tx_suite.py --ble-peer`:** **`12/12` S3 + real BLE peer checks PASS in `22.88 s`** (`tx_a_profile_and_gate`, `tx_b_driver_power_policy`, `tx_d_ble_gatt_bidi`, `post_tx_passive_restore` all PASS; host `bleak-3.1.0` ↔ live S3 `UBLE_GATT_SRV auth=enc` `-9 dBm`: unauth `ATT 0x05` Read/Write reject, in-window re-advertising, paired LE SC, **`3/3` IEEE CRC32 Write + Notify + Read**, `clean_disconnect=1`, `rf_owner=IDLE`).
  - **Regressions & exact CI-FAP:** `r7` **`14/14`** and `r9` **`14/14`** PASS (`0` ramps); CI `public_release` FAP idle heap **`39,128 B`** (`6/6` live actions/exclusions on CI-FAP + `18/18` on v2, `0` drops/parse errors/reboots; `Deauth` & `SDRTx` rejected fail-closed).
  - **10-min passive & mixed soaks (same unbroken heavy boot `091f2e20`):** Passive **`18/18` PASS** (`605.921 s`, `51` cycles, `203` transitions, `1,020` `USCHED` steps) and Mixed **`22/22` PASS** (`609.872 s`, `51` cycles, `356` transitions, `102` admitted low-power TX ops), both **`heap_int_min_floor=60,088 B >= 60,000 B`** and **`0 B` net heap delta** (`121,988 -> 121,988 B`, `0` panics/overflows/ramps/drops). Labeled **`PASS_SMOKE_ONLY`** — full `60-min` (`3,600 s`) passive and mixed runs remain open for RC3.
- **RC6 / RC7 / RC8 progress:**
  - **RC6:** Current tree (`885` files), unpacked v3 release bundle (`27` files), and 7 live Flipper RPC screenshots pass `tools/audit_release_privacy.py` (`0` sensitive findings). Offline bare mirror + Git bundle (`2,823,101 B`) verified and disposable `git-filter-repo 2.47.0` dry-run confirmed `0` effective true-sensitive leaks across `HEAD` and all `173` rewritten commits (live repo untouched).
  - **RC7:** [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) and SPDX 2.3 SBOM ([sbom_rc1.spdx.json](sbom_rc1.spdx.json), `39` packages / `59` relationships, refreshed to `283c3b947510`) validated. Maintainer Licensing Decision Gate (G1 FAP GPL-3.0 linkage, G2 `sdr_rx` provenance, G4 FAP SPDX headers) remains open.
  - **RC8:** [quickstart.md](quickstart.md) updated with 7 real sanitized 128×64 Flipper RPC screenshots; standalone example ZIP reproduced verbatim (`6/6` `test_rc1_example_repro.py` OK).
- **M25 final qualification & RC5/RC6/RC7 closeout (2026-12-28, frozen CI `52178448469` / `283c3b9`, zero FW/FAP edits — [M25 report](../experiments/sdr_integration/rc1_1_final_qualification_2026-12-28.md)):**
  - **Phases 1–3 live hardware:** Phase 1 real Wi-Fi STA `9/10` (`5/5` UDP + `4/5` TCP, `27/27` CRC32, `0` err, `10/10` post-TX CSI `0` ramps; Trial 10 transient 3 s `tcp_connect` fail-closed restore); Phase 2A real BLE Server **`10/10`** (`10/10` unauth `ATT 0x05`, `30` W / `60` R / `30` N, `0` CRC err, RTT `56.5–241.0 ms`, `10/10` silence + CSI restore); Phase 2B BLE Client `BLOCKED_NO_BLE_PERIPHERAL_PEER` (WinRT RPA); Phase 3 Flipper `public_release` `12/12` + interactive `LabArm→BLEAdv→STOP(201.9 ms)→LabDisarm` + `12/12` adverse serial recovery PASS (`0` drops/errors/reboots).
  - **Phase 4A `FAIL` + RCA + grader fix:** Fresh-boot 60-min passive soak (`boot_id=06ded3f1`, `uptime_ms_start=9,385 ms`) ran cleanly for `53.51 min` (`3,210.604 s`, `2,720/2,720` cmds OK, `1,087` transitions, `6,508` leases, `80,428 B` floor, `0 B` drift), then silently hung on `seq=2721` (`USCHED`, `129` unanswered `lines: []`). Root-cause analysis identified unsubscribed `app_main` TWDT + unbounded `esp_nimble_hci_deinit()` / `nimble_port_stop()` blocking across `1,627+` NimBLE init/deinit cycles; endurance grader blindspot fixed fail-closed (`265380b`, re-grade exit `1` `FAIL`). **Phase 4B & Phase 5** are `BLOCKED_S3_HUNG_NEEDS_PHYSICAL_RST`.
  - **Non-destructive RC5/RC6/RC7 closeout:** RC5 clean-host onboarding rehearsal PASS ([rc5_onboarding_rehearsal_2026-12-28.md](../experiments/sdr_integration/rc5_onboarding_rehearsal_2026-12-28.md), physical blank-board flash pending); RC6 `13,679`-file local-originals backup + restore proof (`0` mismatches) + refreshed `78dced9` `0`-leak dry-run ([publication_privacy.md](publication_privacy.md), **NO-GO** pending owner rewrite); RC7 forensic dossier confirming `NoModem/components/esp_sdr/` is `GPL-3.0-or-later` (not `AGPL-3.0`), `50` FAP C/H files (`149` named `GLOBAL UND`), `check_source_provenance.py` (`0` uninventoried), and 3 verified staging patches outside Git ([rc7_licensing_provenance_dossier.md](rc7_licensing_provenance_dossier.md), **NO-GO** pending owner G1/G2/G4 sign-off).
- **M26 `unified-rc1-2` exact-CI live hardware qualification (2026-12-28, `68c1bd6` / [CI run 52259810259](https://github.com/haotianh9/flippergotchi/actions/runs/52259810259) `6/6` GREEN, `406/406` tests, MITNC `Gate G5: CLEAR`, [M26 report](../experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md)):**
  - **RC2 exact product pair (`68c1bd6`, `17/17` CI `SHA256SUMS.txt` verified):** `public_unified` (`1,007,440 B`, `f0b3f9f6...`, `PASS [PUBLIC_UNIFIED]`, `bss_margin=57,232 B`), `rx_only` (`813,840 B`, `dac6954a...`, `PASS [RX_ONLY]`, `0` TX symbols, `bss_margin=58,384 B`), `public_release` FAP (`157,860 B`, `3e175ff9...`, f7 / SDK `1.4.3` / API `87.1`).
  - **RC3 / TX-E — BOTH strict fresh-boot 60-min soaks PASS (independently re-graded with 100% parity):**
    - **Phase 3A PASSIVE (`PASSIVE_60MIN_QUALIFIED`, `24/24`):** `boot_id=3c3db584`, `s3_uptime_delta_s=3,613.356 s`, `elapsed_s=3,614.247 s`, `308` cycles, `1,231` transitions, `3,091/3,091` cmds, **`80,380 B` floor**, **`0 B` delta**, `0` reboots/ramps/faults/drops, `tx_always_disarmed=True`.
    - **Phase 3B MIXED `--ble-peer` (`MIXED_60MIN_QUALIFIED`, `28/28`):** distinct `boot_id=fbe7b600`, `s3_uptime_delta_s=3,609.633 s`, `elapsed_s=3,610.570 s`, `150` cycles, `1,049` transitions, `300` low-power TX ops (`150` SoftAP `<=8 qdBm` [`sta_joined=0`] + `150` BLE GATT `-9 dBm`, `0` SDR TX), **`149/150` real BLE GATT peer passes** (`298` W / `298` R / `298` N, `0` CRC err), `2,711/2,711` cmds, **`75,584 B` floor**, **`0 B` delta**, `0` reboots/ramps/faults/drops, `rf_owner_final=IDLE`, `final_tx_armed=0`.
  - **Phases 2 & 4 live hardware:** Phase 2A `14/15` (`UFAULT_SELFTEST ok=1` all 7 sub-checks, real BLE Server PASS; host WinRT `ABORTED→STARTED` race fixed post-run); Phase 2B Wi-Fi STA **`10/10`** (`5/5` UDP + `5/5` TCP, `30/30` CRC32, `0` timeouts, `75,468 B` floor); Phase 2C BLE Server `9/10` (`27` W / `27` R / `27` N, `75,176 B` floor; Trial 10 S3 `ok=1`, host `bleak` scan miss; + `149/150` mixed); Phase 2D BLE Client `0/1` (`discovered=1, connected=1`, Win11 WinRT `auth_reject`); Phase 2E R7/R9 **`14/14`** + `11/11` CI-FAP (`idle_before=142,632 B`, `running_csipsum=39,432 B`, `idle_after=25,816 B`, `Deauth`/`SDRTx` fail-closed); Phase 4 live CI `rx_only` **`6/6`** + Flipper `LabStat` `PROFILE:rx_only LAB_TX:0` + verified `3/3` rollback to `public_unified` (`boot_id=802dfb84`).
- **Historical M26 staging and then-open evidence (superseded by the minimum scope above):** Private draft pre-release refreshed to `68c1bd6` / CI `52259810259` (`8/8` assets) and offline RC6 backup bundle refreshed. Remaining gates before public publication: calibrated external RF power instrument (`sdr_calibrated=0`, TX-B), BLE Client encrypted round-trip on non-Win32 peripheral peer & dedicated `10/10` BLE Server repeat (`9/10` + `149/150` mixed achieved), SoftAP client (`sta_joined=0`) & 2nd ESP-NOW peer (TX-C/TX-D/TX-F), S2 `COM11` physical replug, physical blank-board USB install & recovery (RC5), owner-executed credential rotation + live history rewrite + GitHub log cleanup (RC6 `NO-GO`), and owner RC7 MITNC G1/G2/G4 clearance (`NO-GO`) + RC9 sign-off.

## 5. Published release assets and version identity (`v1.0.0-alpha.1`)

- `flippergotchi-v1.0.0-alpha.1.fap` (`public_release` FAP, `152,812 B`, Target `f7`, SDK `1.4.3`, API `87.1`)
- `flippergotchi-s3-unified-v1.0.0-alpha.1.zip`: primary `public_unified` image, disarmed by default with qualified standard lab capabilities, matched bootloader/partitions, generated `manifest.json`, `SHA256SUMS.txt`, `LICENSE`, and `THIRD_PARTY_NOTICES.md`.
- `flippergotchi-s3-rx-only-v1.0.0-alpha.1.zip`: optional compile-time RX-only image (`0` TX symbols), matched bootloader/partitions, `manifest.json`, `SHA256SUMS.txt`, `LICENSE`, and `THIRD_PARTY_NOTICES.md`.
- `flippergotchi-example-v1.0.0-alpha.1.zip`: 100% synthetic controlled-source dataset (`rc1_sample_session/`), expected output, and reproduction instructions.
- `candidate_manifest.json`, `sbom_rc1.spdx.json`, `THIRD_PARTY_NOTICES.md`, and `SHA256SUMS.txt` (`7/7` verified).

Manifest records source commit, release/runtime version, SDK/toolchain, FAP target/API, board/flash/PSRAM, actual capabilities/profile, compiled TX vs boot authorization, supported nominal driver power-policy table and explicit lack of physical calibration, binary sizes/hashes/offsets, and evidence references. Internal FAP version 1.0 and milestones R0–R10 are not public tags.

## 6. Publication and license boundary

**Decision: keep the current repository.** On 2026-12-28 the owner changed `haotianh9/flippergotchi` to **`PUBLIC`** and published `v1.0.0-alpha.1` prior to live history rewriting. Archive originals outside Git, rotate any historically exposed credentials immediately, and execute the owner-only history rewrite, remote Actions/artifact cleanup, GitHub Support purge, and fresh-clone re-audit under [publication privacy review](publication_privacy.md). A new branch alone does not hide history.

Current [LICENSE](../LICENSE) is a custom source-available license with an excluded-party clause, not an OSI-approved open-source license. The license is explicitly scoped to rights-cleared original material. Preserve upstream licenses and complete the open owner review of the SDR/FAP combined-distribution gates (G1/G2/FAP-G4) in [mitnc_permissions_and_clearance_pack.md](mitnc_permissions_and_clearance_pack.md). Do not market the project as OSI open source under that license. See [OSI definition](https://opensource.org/osd), [GitHub visibility consequences](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility) and the [pinned-license and provenance inventory](../THIRD_PARTY_NOTICES.md).

## 7. Go/no-go record

| Record | Current status (2026-12-28) |
| --- | --- |
| RC1/RC2/RC3 baseline | PASS — M26 exact S3 pair (`68c1bd6`, `0 B` diff) + scoped FAP (`ccde099`) verified; pinned 6-job CI and both strict 60-min endurance runs passed |
| RC4 nominal software policy and peer communication | PASS (scoped) — Driver readback, Wi-Fi STA (`10/10`), and BLE server (`158/160` + post-fix `14/14` & `rf_stopped_confirmed=True` smoke) passed; external calibration deferred. `LabAP`, `GattCli`, and `LabESPNow` deferred and excluded fail-closed from `public_release` FAP (kept in `dev`). |
| RC5 | PASS (bridge path) — Existing clean-host rehearsal, RX-only, and rollback pass; direct S3 USB absent on current harness, so 4-wire bridge workflow is documented and blank-board USB install stays marked unverified |
| RC6 | **OPEN POST-PUBLIC ADVISORY** — Current `HEAD` and all `v1.0.0-alpha.1` assets have `0` privacy/metadata leaks, and `ede834f`/`ccde099` backups + `0`-leak disposable dry-run are verified; **owner flipped repo to `PUBLIC` before live history rewrite — rotate exposed Wi-Fi credentials immediately** and execute owner-only history/remote cleanup |
| RC7 | **OPEN POST-PUBLIC ADVISORY** — MITNC retained, no permission emails; G5 `CLEAR`, G4 original Python SPDX `141/141` (`100%`) complete, Scope A/B table recorded; owner clearance for G1/G2 & FAP G4 remains open |
| RC8 | PASS — Bilingual same-page README, CHANGELOG, GitHub About, Quickstart, post-release roadmap, and synthetic examples reconciled with published `v1.0.0-alpha.1` scope |
| RC9 | **PUBLISHED PRE-RELEASE (`v1.0.0-alpha.1`)** — Annotated tag pushed, GitHub Pre-Release published (draft `500097090` converted; `0` leftover drafts), `8/8` assets live-download verified (`7/7` SHA-256 + example repro), `develop` branched from `v1.0.0-alpha.1`; post-rewrite rebuild remains open pending Step 4 |

Preserve all private research and local originals strictly outside Git.
