# M24 / `unified-rc1-1` Live Hardware & CI Qualification Report (2026-12-27)

**Status:** **v3 COMPLETE ON EXACT CI BINARIES (`283c3b9`, CI `52178448469`) — PRIVATE DRAFT PRE-RELEASE STAGED, NO PUBLIC TAG YET**

- **Repository visibility:** Remains **PRIVATE** (`0` public releases; only a private staging draft pre-release `v1.0.0-alpha.1-rc1.1-draft` is staged for owner review; no public git tag created).
- **CI & bit-level parity:** **6/6 GitHub Actions CI jobs GREEN** across v1 ([run 52139668460](https://github.com/haotianh9/flippergotchi/actions/runs/52139668460), `349d4ac`), v2 ([run 52158113775](https://github.com/haotianh9/flippergotchi/actions/runs/52158113775), `769b395b`), and v3 ([run 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469), `283c3b947510`, `vendor_submodules_uninitialized=true`, `17/17` CI `SHA256SUMS.txt` OK, `0 B` code/data diff between Linux CI and local builds on v1/v2, and **exact CI `52178448469` binaries flashed and hardware-qualified directly in v3**).
- **Live silicon milestones achieved (all 5 v1/v2 hardware bugs fixed & verified on unbroken `29.0 min` CI boot `091f2e20`, §9):**
  - **Single-invocation real over-the-air BLE GATT bidirectional exchange (`22.88 s`):** Host Intel BT LE (`bleak-3.1.0`) ↔ live ESP32-S3 `UBLE_GATT_SRV` (`auth=enc`, nominal `-9 dBm`) passed **`12/12` S3 + BLE peer checks in one invocation** (`tx_a`, `tx_b` driver policy, `tx_d` BLE GATT bidi, post-TX passive restore): unauthenticated Read & Write rejected (`ATT 0x05`, `unauth_rejects=1`), in-window re-advertising, paired LE SC, and **`3/3` `FGECHO` → `FGACK` Write + Notify + Read IEEE CRC32 round-trips** (`crc_err=0`, `integrity_ok=1`, `rf_owner=IDLE`, `clean_disconnect=1`).
  - **Flipper Zero `public_release` FAP RAM crisis resolved:** Idle free heap increased from **`3,672 B` → `39,232 B`** (local v2) / **`39,128 B`** (exact CI v3 FAP `5da073b9...`), passing **`18/18` live actions + negative exclusions** on v2 and **`6/6`** on exact CI v3 FAP (`0` OOM, `0` reboots, `0` UART drops, `0` parse errors) with **7 real sanitized 128×64 RPC UI screenshots** embedded in [docs/quickstart.md](../../docs/quickstart.md).
  - **Unbroken `29.0 min` CI boot `091f2e20` endurance (`tools/run_rc1_endurance.py`):** Both **10-min passive (`18/18` PASS, `203` transitions, `60,088 B` floor, `0 B` delta)** and **10-min mixed (`22/22` PASS, `356` transitions, `102` admitted low-power TX ops, `60,088 B` floor, `0 B` delta)** passed back-to-back on the exact heavy R7+R9+BLE-GATT+CI-FAP boot (`0` `USCHED`/NimBLE panics, `0` `ipc0` overflows, `0` reboots) — honestly labeled **`PASS_SMOKE_ONLY`** (`PASSIVE_SMOKE_NOT_60MIN` / `MIXED_SMOKE_NOT_60MIN`).
  - **RC6 offline backup + 0-leak disposable history-rewrite dry-run & RC7 SPDX 2.3 SBOM:** Verified offline bare mirror + Git bundle (`2,823,101 B`) and disposable `git-filter-repo 2.47.0` dry-run confirmed `0` effective true-sensitive leaks across `HEAD` and all `173` rewritten commits (live repo untouched); [docs/sbom_rc1.spdx.json](../../docs/sbom_rc1.spdx.json) (`39` packages / `59` relationships) validated and refreshed to `283c3b947510`.
- **Honest remaining pre-public gates (repo stays PRIVATE):** Full `60-min` (`3,600 s`) continuous passive & mixed wall-clock soaks (RC3), calibrated external RF power instrument (`sdr_calibrated=0`, TX-B), bidirectional Wi-Fi STA/SoftAP & 2nd ESP-NOW peer tests (TX-C/TX-F), independent blank-board first install & recovery (RC5), owner-executed credential rotation + live history rewrite + GitHub log cleanup (RC6), and owner Maintainer Licensing Decision Gate sign-off (RC7 Gates G1 GPL-3.0 FAP linkage & G2 `sdr_rx` provenance).

> **Privacy & safety note:** All raw UART logs, JSONL transcripts, local build artifacts, and local staging archives stay strictly outside Git on the maintainer bench. Zero private SSIDs, passphrases, hardware MAC/BSSIDs, workstation user paths, Flipper device names, or personal emails appear in this report. Live Wi-Fi SoftAP and ESP-NOW ran strictly at minimum nominal power (`wifi_req_qdbm=8`, `2.0 dBm`, `ch=11`); BLE GATT and advertising ran at nominal `-9 dBm`; `sdr_calibrated=0` (driver readback only, not externally calibrated RF power).

---

## 1. Qualification Scope & Commit Lineage

This report documents Milestone 24 (`unified-rc1-1`) progression from the M23 `unified-rc1-0` baseline ([rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md](rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md)) against the release gates defined in [first_public_release.md](../../docs/first_public_release.md) and [low_power_radio_tx.md](../../docs/low_power_radio_tx.md).

### 1.1 RC1-1 v1 (`349d4acdfd51ffef79b5469c3011b48c4410b71b`)

Merged cleanly from `98fb62a` (`0` conflicts, `0` force-pushes/history rewrites):

- `05078db` ← `d67a8c6`: Clean-checkout CI/packaging, tracked `firmware/esp32_firmware/unified/partitions.csv` (`d79b8f59eb2c...`).
- `e111124` ← `71f4189`: ESP32-S3 `unified-rc1-1` low-power TX gate, BLE GATT authentication, SoftAP, ESP-NOW, and `no_tx` enforcement.
- `dab91b9` ← `8731014`: Flipper `public_release` FAP admission profile, standard lab UI (`Lab TX` / `WiFi Lab` / `BLE Lab`), and `belief_model.py`.
- `7a4a521` ← `a0cce44`: RC3/RC4 negative test suite, BLE/Wi-Fi peer drivers, and `run_rc1_endurance.py`.
- `f2d866f` ← `0278b3b`: RC6 privacy auditor (`tools/audit_release_privacy.py`) / runbook and RC7 `THIRD_PARTY_NOTICES.md` + `docs/sbom_rc1.spdx.json`.
- `fa697ad` ← `e92e900`: RC5/RC8 [quickstart.md](../../docs/quickstart.md), `CONTRIBUTING.md`, `SECURITY.md`, synthetic [rc1_sample_session](../../examples/rc1_sample_session/README.md), and MAC redactions.
- `7b2ceb1`, `76086c1`, `349d4ac`: Cross-branch privacy false-positive cleanup, `GITHUB_ACTIONS=true` vendor-uninitialized test gate, CI workflow job-name fix, and Python `3.13.18` pin for `ubuntu-26.04`.

**Integrated repo gates on `349d4ac`:** `unittest` **355/355 OK** (`skipped=1`), `check_doc_links.py` OK (`172` md), `check_reward_parity.py` OK (`2` macros, `4` terms), `check_no_secrets.py` OK (`809` text files), `audit_release_privacy.py --fail-on-current-sensitive` exit `0` (`current_tracked_files=877`, `current_path_candidates=0`, `current_true_sensitive=0`, `metadata_true_sensitive=0`), `generate_release_sbom.py --validate` OK (`39` packages, `59` relationships), `package_rc1_release.py --check-inputs --profile all --require-tracked` OK (`7` files), CI `--require-uninitialized-vendor` PASS (`submodules: false`).

### 1.2 RC1-1 v2 (`769b395b33d8c955ac6ccdb53f14cbc82484b6c6`)

Targeted fixes for Bugs #1–#4 merged cleanly onto `349d4ac` (`0` conflicts, `0` force-pushes/history rewrites):

- `2da7f17` ← `f6fddb4`: S3 BLE TX power controller state + `conn_handle` guard (Bug #1), GATT re-advertising on unauthenticated disconnect (Bug #2), and `CONFIG_ESP_IPC_TASK_STACK_SIZE=2048` (Bug #4).
- `ce2e186` ← `bfd67a8` + `f6c520c`: Flipper FAP ~`37 KB` runtime RAM reclamation (Bug #3), `FLIPPERGOTCHI_LINE_SIZE=384`, and `host_stream.c` NUL-bound clamp.
- `507b8fc` ← `bc68dcb`: BLE peer `--ble-peer-ms 30000`, Step 3 reconnect retries, endurance bridge initial drain, and in-soak counter delta accounting.
- `769b395`: Classified `"unset"` sentinel in `flippergotchi.c` as benign placeholder in `tools/audit_release_privacy.py` with regression test in `tests/test_privacy_and_sbom.py`.

**Integrated repo gates on `769b395b`:** `unittest` **360/360 OK** (`skipped=1`, `161.134 s`), `check_doc_links.py` OK (`172` md), `check_reward_parity.py` OK (`2` macros, `4` terms), `check_no_secrets.py` OK (`809` text files), `audit_release_privacy.py --fail-on-current-sensitive` exit `0` (`current_path_candidates=0`, `current_true_sensitive=0`, `metadata_true_sensitive=0`), `generate_release_sbom.py --validate` OK (`39` packages, `59` relationships), `package_rc1_release.py --check-inputs --profile all --require-tracked` OK (`7` files), `verify_evidence_manifest.py` (`6/6` OK), and all 5 runner `--dry-run` checks OK.

---

## 2. CI vs. Local Build Verification & Bit-Level Parity (RC2)

Both v1 and v2 passed **6/6 GitHub Actions CI jobs** (`repository integrity checks`, `ufbt 0.2.6: FAP public_release` on pinned SDK `1.4.3` / API `87.1`, `ufbt 0.2.6: FAP dev`, `esp-idf v6.1.1: S3 unified (public_unified)`, `esp-idf v6.1.1: S3 unified (rx_only)`, and `RC single-candidate manifest & checksums`). Both CI runs enforced `submodules: false` (`vendor_submodules_uninitialized=true`), `all_artifacts_same_commit=true`, `build_matches_packaging_head=true`, and `packaging_git_dirty=false`. All CI `SHA256SUMS.txt` verified **17/17 OK** (`3/3`, `3/3`, `1/1`, `1/1`, `9/9`) with **9/9 byte-identical** cross-checks against `flippergotchi-rc-candidate`.

### 2.1 RC1-1 v1 Bit-Level Parity (`349d4ac`, CI Run `52139668460`)

| Artifact | Size (CI / Local) | CI SHA-256 (prefix) | Local SHA-256 (prefix) | Exact Bit-Level Diff |
|---|---:|---|---|---|
| `partitions.bin` (both profiles) | `3,072` / `3,072 B` | `c9a826e85500d14d` | `c9a826e85500d14d` | **0 B (100% byte-identical)** |
| `public_unified/bootloader.bin` | `18,832` / `18,832 B` | `893a98e626805161` | `f87827e10f274bb3` | **38 B:** `5 B` `__TIME__` (`0x55..0x5b`) + `33 B` XOR/SHA-256 footer (`0x496f..0x498f`); **0 code/data diff** |
| `public_unified/Firmware.bin` | `993,808` / `993,808 B` | `c2d13bd6b11906ed` | `c9eeb610df964188` | **70 B:** `5 B` `app_desc.time` (`0x71..0x77`) + `32 B` `app_elf_sha256` (`0xb0..0xcf`) + `33 B` footer (`0xf29ef..0xf2a0f`); **0 code/data diff** |
| `rx_only/bootloader.bin` | `18,832` / `18,832 B` | `ccc410670a951e15` | `3122efd525a3f706` | **38 B:** `5 B` `__TIME__` + `33 B` footer; **0 code/data diff** |
| `rx_only/Firmware.bin` | `806,496` / `806,496 B` | `5410d6ce70a6be6b` | `2f9d51891cfc5f6f` | **70 B:** `5 B` `app_desc.time` + `32 B` `app_elf_sha256` + `33 B` footer (`0xc4e3f..0xc4e5f`); **0 code/data diff** |
| `fap/public_release` (`87.1`/`1.4.3`) | `171,296` / `171,296 B` | `6811ad6c41821336` | `96d31798307f98c5` | **211 B:** `0 B` app C code; `201 B + 1 B` `.symtab` in host `libgcc.a` `__udivmoddi4` (`698` vs `700 B`, padded) + `5 B` `.rodata` `__TIME__` + `4 B` `.gnu_debuglink` CRC32 |
| `fap/dev` (`87.1`/`1.4.3`) | `179,548` / `179,548 B` | `9366108235904639` | `cd6e7169e25cd734` | **209 B:** `0 B` app C code; `201 B + 1 B` `libgcc.a` `__udivmoddi4` + `4 B` `.rodata` `__TIME__` + `3 B` `.gnu_debuglink` CRC32 |

- Local bench-only `private_lab/Firmware.bin` (excluded from CI and public manifests): `994,512 B`, SHA-256 `3f5edd0e6e6a794bc47405f2ca6ac94b0a0cd635be421cbe71bd25370159d938`, `_bss_end` margin `57,184 B`.

### 2.2 RC1-1 v2 Bit-Level Parity (`769b395b`, CI Run `52158113775`)

| Artifact | Size (CI / Local) | CI SHA-256 (prefix) | Local SHA-256 (prefix) | Exact Bit-Level Diff |
|---|---:|---|---|---|
| `public_unified/partitions.bin` | `3,072` / `3,072 B` | `c9a826e85500d14d` | `c9a826e85500d14d` | **0 B (100% byte-identical)** |
| `public_unified/bootloader.bin` | `18,832` / `18,832 B` | `73fae044c2be3005` | `c0c86e8323c815d1` | **39 B:** `6 B` `__TIME__` + `33 B` footer; **0 code/data diff** |
| `public_unified/Firmware.bin` | `994,896` / `994,896 B` (`+1,088 B` vs v1) | `89129df567c98767` | `47c78de94ffe0ecb` | **69 B:** `4 B` `app_desc.time` + `32 B` `app_elf_sha256` + `33 B` footer; **0 code/data diff** |
| `rx_only/bootloader.bin` | `18,832` / `18,832 B` | `e02970dc0e475be7` | `9c2cf4b1` *(staged post-CI)* | CI `3/3` verified; local `3/3` staged after initial parity diff |
| `rx_only/Firmware.bin` | `806,496` / `806,496 B` | `eccc4b5dd4de5f87` | `30c840029235c932` | CI `3/3` + `PASS [RX_ONLY]` verified; local `3/3` + identical linker margins |
| `fap/public_release` (`87.1`/`1.4.3`) | `157,856` / `157,856 B` (**`-13,440 B` vs v1**) | `c380427c0f565547` | `2754a387174daede` | **ONLY 9 B diff (`0 B` in `.text`!):** `5 B` `.rodata` `__TIME__` + `4 B` `.gnu_debuglink` CRC32 |
| `fap/dev` (`87.1`/`1.4.3`) | `171,588` / `171,588 B` (**`-7,960 B` vs v1**) | `83afde9a066b8b9d` | `f8ceab5e5ba17e2f` | **ONLY 8 B diff (`0 B` in `.text`!):** `4 B` `.rodata` `__TIME__` + `4 B` `.gnu_debuglink` CRC32 |

- Local bench-only `private_lab/Firmware.bin` (excluded from CI and public manifests): `995,584 B`, SHA-256 `e9e967da223d00994b914605fbd3b86518ce49e045d63d96623573f0adb14e3b`, `_bss_end` margin `57,184 B`.
- **Linker margins (CI == Local byte-for-byte across v1 and v2):**
  - `public_unified`: `_iram_end=0x40387d00` (`99,072 B` margin), `_data_end=0x3fc9d656` (`76,202 B` margin), `_bss_end=0x3fca20a0` (`57,184 B` margin).
  - `rx_only`: `_iram_end=0x40387d00` (`99,072 B` margin), `_data_end=0x3fc9d632` (`76,238 B` margin), `_bss_end=0x3fca1c30` (`58,320 B` margin).
- **`no_tx` linked-symbol gate (CI == Local):** `public_unified` → `PASS [PUBLIC_UNIFIED]` (`0` SDR TX, raw 802.11, or ext_adv symbols; gate + power + poll linked); `rx_only` → `PASS [RX_ONLY]` (`0` TX symbols).

### 2.3 Privately Staged `v1.0.0-alpha.1` Candidate Assets (v2 CI Run `52158113775`, Local Only — Not Published)

Built strictly from CI `52158113775` artifacts + LF-normalized allowlist (`0` `vendor/`, `0` `private_lab`, `0` private data; deterministic ZIPs `testzip=OK`, `SHA256SUMS.txt` `7/7` OK via Python and Quickstart PowerShell `Get-FileHash`):

| Candidate Asset | Size (B) | SHA-256 (v2 CI `769b395b`) |
|---|---:|---|
| `flippergotchi-v1.0.0-alpha.1.fap` | `157,856` | `c380427c0f56554767213dd73ccd407166b4d0aed597dbe1dd9ac74629775239` |
| `flippergotchi-s3-unified-v1.0.0-alpha.1.zip` (`7` files) | `702,809` | `6a8fff450e697f2af1ff97e482b1652893e57cf70d69d343a72cd1b96673dcdb` |
| `flippergotchi-s3-rx-only-v1.0.0-alpha.1.zip` (`7` files) | `573,434` | `082906c7153f38c0acf2efc9d008c99f8560fbc2039025b18d56779a01fccecb` |
| `flippergotchi-example-v1.0.0-alpha.1.zip` (`8` files) | `9,910` | `716fbd0e22ee08508ecd71b1efbe4a1e34d87b659cf193aab15543fa34a9114b` |
| `candidate_manifest.json` | `13,191` | `503404655c5559aeeb032778d29c07bee1bf99a2d2b425d96980b999b5d05af8` |
| `sbom_rc1.spdx.json` (`39` pkgs / `59` rels) | `40,118` | `c4bf6bc7f4e01d2c4c42f50bb17161c11d7a9130838697cb9670c5e76f8d1a88` |
| `THIRD_PARTY_NOTICES.md` | `26,351` | `ecc0a3aee6e7cc4cd1ce4ed2e4e58cd90fcccd2072b9a66d2b574441a50c2d4c` |
| `SHA256SUMS.txt` (`7/7` OK) | `690` | `5ed09d0c6da33715024c141bd4e0226b04e2caf0ead3c82a837ff23aed2f90d7` |

- **Standalone example ZIP reproduction (both v1 & v2):** Extracted outside the repository tree; `6/6` `manifest.json` raw+LF SHA-256 verified; `analysis/analyze_flippergotchi.py` reproduced `expected_report.md` and `expected_summary.json` **verbatim** (`14` telemetry events, `3` APs, `3` CSI events, `0` malformed lines, recommended next channel `6`); `tests/test_rc1_example_repro.py` **6/6 OK**.
- **Unpacked artifact privacy & binary audit (both v1 & v2, all `27` unpacked files):** `tools/audit_release_privacy.py --fail-on-current-sensitive` exit `0` (`current_path_candidates=0`, `current_true_sensitive=0`, `metadata_true_sensitive=0`), and deep in-memory historical-seed + binary ASCII strings scan (`121` MAC seeds, `5` targets, `2` values, `1` credential, `1` username across all text and `.bin`/`.fap` files) returned **`0` hits**.
- **SBOM hygiene note (resolved in §9.1):** At v2 (`769b395b`) and v3 CI (`283c3b9`), tracked `docs/sbom_rc1.spdx.json` (`c4bf6bc7...`) cited pre-merge commit `98fb62aa...`; `docs/sbom_rc1.spdx.json` was subsequently refreshed on `master` via `tools/generate_release_sbom.py --source-commit 283c3b947510f703f4e4e147ff728e08a8aa2a67` (`--validate` OK).

---

## 3. Five Real Hardware Bugs Caught Across v1 & v2 Qualification

Live silicon testing on exact RC1-1 binaries caught **five real defects** (4 in v1, 1 new concurrency bug + 1 heap-budget side effect in v2) that static checks and unit tests alone could not surface:

| Bug | Severity | First Caught | Subsystem | Root Cause | Fix & Live Verification Status |
|---|---|---|---|---|---|
| **#1** | **CRITICAL** | v1 (`349d4ac`) | S3 `fg_tx_power.c` | `UTX_POWER_SELFTEST` & `UBLE_GATT_SELFTEST` called `fg_tx_power_apply_ble_conn_handle(0xFFFFU, &dummy)` → `esp_ble_tx_power_set_enhanced()` while BT controller was idle (`LoadProhibited`, `EXCVADDR=0x00000038`, `PC=0x4203f0f4`). | **FIXED & VERIFIED LIVE on v2 (`2da7f17`):** Guarded on `esp_bt_controller_get_status() == ESP_BT_CONTROLLER_STATUS_ENABLED` and `conn_handle <= 0x0EFF`. Both selftests pass with `0` panics (`11/11` S3 TX suite checks PASS). |
| **#2** | **HIGH** | v1 (`349d4ac`) | S3 `ble_gatt.c` + WinRT peer harness | `BLE_GAP_EVENT_DISCONNECT` set `srv->done = true` after an unauthenticated probe disconnected, halting advertising before Step 3 paired reconnect; `--ble-peer` `ms=8000` was shorter than WinRT pairing (`~15.8–17.9 s`). | **100% FIXED & VERIFIED LIVE on v3 (`2da7f17` + `507b8fc` + `678bed6`):** Single-invocation `test_rc1_tx_suite.py --ble-peer` (`ms=45000`, stale bond unpair + fast WinRT peer) passed **`12/12` in `22.88 s`** (`unauth_rejects=1`, in-window re-adv, `3/3` paired CRC32, `clean_disconnect=1`). |
| **#3** | **CRITICAL (Showstopper)** | v1 (`349d4ac`) | Flipper `public_release` FAP RAM | `171,296 B` FAP (`97,650 B` `SHF_ALLOC` + `8,192 B` stack + `~24.4 KB` app/views) left only **`3,672 B` free heap (`1,888 B` max block)** on Flipper 1.4.3 — every runnable action and RPC screenshot OOM-rebooted Flipper (`session_620..632.*` all `0 B`). | **100% FIXED & VERIFIED LIVE on v2 & CI v3 (`ce2e186`):** Reclaimed **`+35,560 B`** idle heap (`39,232 B` local v2 / `39,128 B` exact CI v3 FAP `5da073b9...`, `13,480 B` min across all actions), **`18/18`** v2 + **`6/6`** CI v3 live actions PASS, `0` reboots, 7 real RPC screenshots captured. |
| **#4** | **CRITICAL** | v1 (`349d4ac`) | S3 `sdkconfig.defaults` (`ipc0` stack) | `CONFIG_ESP_IPC_TASK_STACK_SIZE=1024` overflowed Core 0 `ipc0` under BT/Wi-Fi ISR nesting (`r_rwbtdm_isr_wrapper_hack`) at `t=314.46 s` (~183rd BLE lease, `b371c9f0 -> 5943b983`). | **100% FIXED & VERIFIED LIVE on v3 (`2da7f17` + `678bed6`):** Tuned to **`1536`** in v3; `0` `ipc0` overflows across unbroken `29.0 min` CI boot `091f2e20`, and heavy-session `heap_int_min_floor` stayed **`60,088 B >= 60,000 B`** (`+196 B` vs v2 `59,892 B`). |
| **#5** | **CRITICAL** | v2 (`769b395b`) | S3 `ble_rx.c` teardown under `USCHED` | At `t=85.33 s` of v2 passive soak (`96d6e5c4`), `USCHED policy=rr budget_ms=6000 profile=4service` panicked (`StoreProhibited`, `PC=0x40382ee6` `vPortYieldFromInt+0x2a`, `EXCVADDR=0xfffffec0`). Root cause: `nimble_port_stop()` → fixed `vTaskDelay(10)` → `nimble_port_deinit()` raced NimBLE host-task exit. | **100% FIXED & VERIFIED LIVE on v3 (`678bed6` ← `2dfaa30`):** Synchronized NimBLE host-task exit with a dedicated teardown semaphore before `nimble_port_deinit()`; **`0` panics / `0` reboots** across `1,020` `USCHED` steps + `559` cross-service transitions (`29.0 min` unbroken CI boot `091f2e20`). |

---

## 4. Flashing & Live Boot Identity (v1 & v2)

Both checkpoints were installed zero-touch over the 4-wire Flipper dual-CDC bridge (`tools/flash_s3_via_flipper.py --method bridge --mode full --baud 230400`, CH343 USB unplugged):

| Checkpoint | Flipper `public_release` FAP (`/ext/apps/GPIO/flippergotchi.fap`) | S3 `public_unified` Full Bridge Flash (`0x0` / `0x8000` / `0x10000`) | Live Identity Confirmed |
|---|---|---|---|
| **v1 (`349d4ac`)** | `171,296 B`, MD5 `92300ddde8984dec1ad43cfa126faa44` (SHA-256 `96d31798307f98c5...`) | `FLASH_RC=0`, `3/3` hashes verified (`Firmware.bin` `993,808 B` in `33.6 s`), `watchdog-reset` | `UINFO fw=unified-rc1-1 profile=public_unified rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0 ble=1 gatt=1 wifi_ap=1 espnow=1`; `FGCAP API:2 ... LAB_TX:1 TX_ARMED:0 GATT:1 WIFI_AP:1 ESPNOW:1 SDR_TX:0`; `UTX_STATUS armed=0 auto_arm=0 reason=boot`; `UMEM iram_margin=99072 bss_margin=57184 heap_int_free=128052 guard_ok=1` |
| **v2 (`769b395b`)** | `157,856 B` (`-13,440 B`), MD5 `650b8fb06c9dd14fd46c649a4fef150f` (SHA-256 `2754a387174daede...`) | `FLASH_EXIT=0`, `clear_dl_rc=0`, `3/3` hashes verified (`Firmware.bin` `994,896 B` in `37.8 s`), `watchdog-reset`, `boot_id=96d6e5c4` | Identical `UINFO` / `FGCAP` / `UTX_STATUS` disarmed-at-boot identity confirmed on `boot_id=96d6e5c4` |

---

## 5. Live S3 TX Contract, Real OTA BLE GATT (`3/3` CRC32), & R7/R9 Regressions

### 5.1 Live `tools/test_rc1_tx_suite.py` & TX Controls

| Check / Test | v1 (`349d4ac`) | v2 (`769b395b`) | Live Evidence |
|---|---|---|---|
| `uinfo_public_unified` & `boot_disarmed_and_sdr_disabled` | **PASS** | **PASS** | `UTX_STATUS armed=0 auto_arm=0 reason=boot`; `USDR_TX ok=0 step=build_disabled err=262` |
| `tx_power_contract` (`UTX_POWER_SELFTEST` + cap rejects) | **FAIL** (Bug #1 panic) | **PASS** | `UTX_POWER_SELFTEST ok=1 defaults=1 wifi_high=1 wifi_low=1 ble_high=1 ble_low=1 sdr_uncal=1 cap_exceed_rejected=1 conn_fail_closed=1 sdr_calibrated=0`; Wi-Fi (`80`/`4`) & BLE (`9`/`-21`) rejected (`err=258`) |
| `ble_gatt_selftest_ok` | **FAIL** (Bug #1 panic) | **PASS** | `UBLE_GATT_SELFTEST ok=1 built=1 init=1 svcs=1 power=1 auth_policy_ok=1 unauth_rejected=1 pwr_fail_closed_ok=1 ble_pwr_dbm=-9 guard_ok=1` |
| `wifi_tx_selftest_ok`, `disarmed_rejects_all_5`, `wrong_scope_rejected` | **PASS** | **PASS** | `5/5` disarmed rejects (`err=259`); wrong-scope `UWIFI_AP` under `ble_gatt` rejected |
| Armed `UBLE_GATT_SRV`, `UWIFI_AP`, `UESPNOW`, `UBLE_ADV` | **PASS** | **PASS** | `UWIFI_AP ok=1 ch=11 tx_pwr_qdbm=8`; `UESPNOW ok=1 5/5 tx_pwr_qdbm=8`; `UBLE_ADV ok=1 ble_pwr_dbm=-9` |
| Mid-op `STOP` cancel & lease expiry | **PASS** | **PASS** | `STOP` aborted `UBLE_GATT_SRV` in `19 ms` (`step=cancelled tx_armed=0 cancel_count=1 rf_owner=IDLE`); lease expiry aborted at `2019 ms` (`step=expired tx_armed=0 expiry_count=1`) |
| `post_tx_passive_restore` | **PASS** | **PASS** | `UCSI ok=1 ramp_detected=0 guard_ok=1` |
| **S3-side TX suite subtotal** | `9/11` | **`11/11` PASS** | All S3 TX safety, cap, selftest, and restore checks green on v2 |
| `two_board_s2_rf_ok` (ESP32-S2 unshielded CH11 observer) | **HONEST MISS** (`delta=-2.0`) | **HONEST MISS** (`delta=+6.0`) | v1: `base=142.0`, `ap=140.0`, `post=141.0`; v2: `base=150.0`, `ap=156.0`, `post=148.0`, `return_to_baseline=1` (below `+10.0` ambient threshold — unshielded room CH11 beacons mask `2.0 dBm` SoftAP; `sdr_calibrated=0`) |

### 5.2 Real Over-the-Air BLE GATT Exchange (`bleak-3.1.0` ↔ Live ESP32-S3)

An independent host Intel Bluetooth LE radio (`bleak-3.1.0` on Windows WinRT) exercised the live ESP32-S3 `UBLE_GATT_SRV` (`auth=enc`, advertised name `FG-GATT-LAB`, service `f9a00001-4647-4c41-4200-000000000001`, nominal `-9 dBm`):

| Metric | v1 (`349d4ac`, split 2-invocation proof) | v2 (`769b395b`, single-window re-adv + paired proof) |
|---|---|---|
| Unauthenticated Read & Write enforcement | **PASS** (RSSI `-75 dBm`): both rejected `ATT 0x05 Insufficient Authentication`; S3 `connected=1 authenticated=0 unauth_rejects=1 writes=0 reads=0 stop_reason=auth_reject` | **PASS**: Step 2 unauth Read & Write both rejected `ATT 0x05 Insufficient Authentication` |
| Re-advertising in same window after unauth disconnect | **FAIL** (Bug #2: `srv->done = true` stopped adv) | **PASS:** `FG-GATT-LAB` re-advertised and rediscovered in-window (`rediscovered=True` at `t=17.93 s`) |
| Paired LE SC (`auth=enc`) `STATUS` read | `"unified-rc1-1 pwr=-9 sec=enc"` (RSSI `-73 dBm`) | `"unified-rc1-1 pwr=-9 sec=enc"` |
| Authenticated `FGECHO` → `FGACK` Write + Notify + Read | **`3/3` IEEE CRC32 verified** (`RTT 61.0–240.6 ms`) | **`3/3` IEEE CRC32 verified** (`RTT 79.1–299.9 ms`) |
| S3 telemetry confirmation | `writes=3 reads=6 notifies=3 rx_pkts=3 tx_pkts=9 rx_bytes=105 tx_bytes=290 crc_err=0 integrity_ok=1 ble_pwr_dbm=-9 guard_ok=1 stop_reason=peer_disconnect rf_owner=IDLE` | `writes=3 reads=6 notifies=3 rx_pkts=3 tx_pkts=9 rx_bytes=111 tx_bytes=302 crc_err=0 integrity_ok=1 ble_pwr_dbm=-9 elapsed_us=17863061 guard_ok=1 stop_reason=peer_disconnect rf_owner=IDLE` |
| Teardown & RF shutdown | `clean_disconnect=1`, post-stop rescan `0` matches (`rf_stopped_confirmed=True`), post-TX `UCSI ramp_detected=0` | `clean_disconnect=1`, post-stop rescan `0` matches |

- **Honest Windows WinRT single-invocation harness notes (for v3):**
  1. Because S3 disables NVS bond persistence (`CONFIG_BT_NIMBLE_NVS_PERSIST=n`), Windows caches a stale LTK across repeated runs until unpaired (`DeviceInformationPairing.UnpairAsync()`).
  2. Combined WinRT discovery + unauth probe + disconnect settle + rediscovery (`17.93 s`) plus `connect(pair=True)` + `3/3` rounds (`17.86 s`) totals ~`35.8 s`, exceeding S3's `30000 ms` `UBLE_GATT_SRV` duration cap by ~`6 s` (`BleakError: Could not pair with device: FAILED` at `30.33 s`). Adjusting the server cap / harness unpair + event-driven discovery in v3 will make single-invocation `test_rc1_tx_suite.py --ble-peer` pass cleanly out of the box.

### 5.3 Live R7 & R9 Regression Suites

- `tools/test_unified_r7.py --cell --lab-tx`: **`14/14 PASS`** on both v1 (`R7_RC=0`, `ramp_hits=0`, single `boot_id`) and v2 (`R7_RC=0`, `boot_ids=["96d6e5c4"]`, `ramp_hits=0`).
- `tools/test_unified_r9.py --require-cell-e2e`: **`14/14 PASS`** on both v1 and v2 (`R9_RC=0`, `boot_auto_arm=false`, `ramp_hits_total=0`, `cell_sweep_ch_count=18`).

---

## 6. Flipper Zero `public_release` FAP Qualification & Real UI Screenshots (v2 `769b395b`)

### 6.1 Flipper RAM Reclamation (Bug #3 Fix Verification)

| Metric (Flipper Zero Official Firmware `1.4.3`, API `87.1`) | v1 (`349d4ac`) | v2 (`769b395b`) | Delta |
|---|---:|---:|---:|
| `.fap` binary size (`public_release`) | `171,296 B` | **`157,856 B`** | `-13,440 B` |
| ELF `SHF_ALLOC` loaded into RAM | `97,650 B` (`.text=68,668`, `.rodata=28,970`, `.ARM.exidx=8`, `.bss=4`) | **`84,515 B`** (`.text=58,404`, `.rodata=26,107`, `.bss=4`) | `-13,135 B` |
| Idle outer-menu **Free Heap** | `3,672 B` *(OOM-crashed on launch)* | **`39,232 B`** | **`+35,560 B`** |
| Idle **Max Contiguous Heap Block** | `1,888 B` | **`37,416 B`** | **`+35,528 B`** |
| Minimum heap across all 18 live actions + interactive UI | OOM reboot | **`13,480 B`** | `0` OOM, `0` reboots (unbroken uptime `2h50m57s` → `3h22m41s`) |

### 6.2 `18/18` Live `public_release` FAP Actions & Negative Exclusions (`session_636..654.*`)

All 18 live runs completed with **`0` UART drops**, **`0` parse errors**, and **`18/18` clean `app_free()` exits**:

- **Passive actions (`6/6` PASS):**
  - `APScan`: `5,565 B` log, `182.6 KB` JSONL
  - `CSIPSum`: `CSI_SUM AMP_MEAN_X100:915..1084`, `0` ramps
  - `BLEObs`: `161` advertisements / `29` unique
  - `SDRSpec`: `2,831 B` bounded sweep output
  - `SDRPwr`: `600 B` bounded power readout
  - `R9Sched`: `STEPS:52 DUTY_X10:851 RAMP:0 GUARD:1`
- **Standard Lab TX actions (`10/10` PASS + interactive single-session proof `session_652..654.log`):**
  - `LabStat`, `LabArm` (`UTX_ARM ok=1 scope=std_all`), `BLEAdv`, `GattSrv`, `LabAP`, `LabDisarm`.
  - Confirmed fail-closed `UTX_DISARM` on `app_free()` exit.
  - Verified live single-session interactive UI flow: `LabArm (30s)` → `BLEAdv (ble_pwr_dbm=-9)` → mid-op `STOP` cancel → `GattSrv` fail-closed disarmed.
- **Negative exclusions (`2/2` PASS):**
  - `Deauth` and `SDRTx` both fail closed on launch (`rejected non-admitted action in public_release profile`, `0` session logs).

### 6.3 Seven Sanitized Live 128×64 Flipper RPC UI Screenshots

All 7 PNGs were captured live over Flipper RPC on `769b395b`, visually inspected for zero private identifiers, verified to contain **only `IHDR` + `IDAT` + `IEND` chunks** (`0` EXIF/`tEXt`/`zTXt`/`iTXt`/`tIME` metadata), verified clean by `tools/audit_release_privacy.py --fail-on-current-sensitive` (`metadata_true_sensitive=0`), and embedded in [docs/quickstart.md](../../docs/quickstart.md):

| File (`docs/assets/screenshots/`) | Size (B) | SHA-256 | Verified Visual Content |
|---|---:|---|---|
| [01_outer_menu.png](../../docs/assets/screenshots/01_outer_menu.png) | `879` | `0522a2f3b34ae8a475fbc6dff973cf67a078fc0ad69c53c36e9f6f57f59b8582` | Outer mode menu (top): `Auto`, `Walk`, `SDR`, `Discovery`, `CSI` |
| [02_lab_tx_outer.png](../../docs/assets/screenshots/02_lab_tx_outer.png) | `918` | `9a3c1b422f14b029849773e64cafb98f6f9f6499e6622d1e0f7270446ef337d8` | Outer mode menu (scrolled): `Connect`, `Lab TX`, `WiFi Lab`, `BLE Lab`, `Utility` (intrusive modes absent) |
| [03_lab_tx_labstat.png](../../docs/assets/screenshots/03_lab_tx_labstat.png) | `1,022` | `9b01d9918606ca18750ca7a66bdf421303f13f64f961ad0c8531a3506f203e70` | `Lab TX → Lab TX Status` selector (`labtx LabStat util/low ch:6`, `tx:N`) |
| [04_labstat_live.png](../../docs/assets/screenshots/04_labstat_live.png) | `1,233` | `6cf8a5fe1a52c807f74d47727b1e07d8b24218c92dc12a80273c033eebd8f4cb` | Live `LabStat`: `DISARMED (OK close)`, `public_unified DIS 0s`, `W:2.00dBm B:-9dBm cal:0`, `sc:none` |
| [05_wifi_lab_menu.png](../../docs/assets/screenshots/05_wifi_lab_menu.png) | `1,011` | `c992732bb5cc54fb811a2d034cba4835aaed12ed74e5e8fb7e1caf174f554d8a` | `WiFi Lab → Active Scan` selector (`wlab ActScan actv/low ch:6`, `tx:Y`) |
| [07_ble_lab_menu.png](../../docs/assets/screenshots/07_ble_lab_menu.png) | `1,042` | `07caeece5e8af5467f143a1ee4b879ac7993ff81cc3345a8885cfaf63ccf9983` | `BLE Lab → BLE Advertising` selector (`blab BLEAdv actv/low ch:6`, `tx:Y`) |
| [08_ble_lab_gattsrv.png](../../docs/assets/screenshots/08_ble_lab_gattsrv.png) | `1,053` | `b5712d164217bdd5b7bb93216d28427a654de2de3d67262e90de78c4cc0e7787` | `BLE Lab → BLE GATT Server` selector (`blab GattSrv actv/low ch:6`, `tx:Y`) |

*(One captured `LabSTA` screenshot showing a private test-profile SSID was deleted immediately without entering Git and is honestly noted as omitted for privacy in [docs/quickstart.md](../../docs/quickstart.md).)*

---

## 7. Live 10-Minute RC3 Endurance Soaks (`tools/run_rc1_endurance.py`)

All endurance runs enforced the unrelaxed **`heap_int_min_floor >= 60,000 B`** hard gate.

| Run | Commit | Duration / Cycles / Valid Transitions | Verdict | `boot_id` / Reboots | Heap Baseline → End (`Delta`) | `heap_int_min_floor` (vs `60,000 B`) | Key Findings |
|---|---|---|---:|---|---|---:|---|
| **4a. v1 Passive** | `349d4ac` | `608.483 s` / `53` cycles / `210` transitions | **FAIL** | `b371c9f0` → `5943b983` (`1` panic) | Post-reboot `127,440 B` | Pre-reboot `60,020 B` / post-reboot `81,376 B` | **Bug #4:** `ipc0` stack overflow at `t=314.46 s` (~183rd BLE lease); post-reboot `~294 s` clean (`0` ramps/guards/drops) |
| **4b. v1 Mixed** | `349d4ac` | `601.701 s` / `50` cycles / `349` transitions / `100` TX (`50` GATT `-9 dBm` + `50` SoftAP `2.0 dBm`, `0` SDR TX) | **`22/22` PASS** (`PASS_SMOKE_ONLY`) | `["5943b983"]` (`0` reboots) | `123,040` → `123,040 B` (**`0 B`**) | **`76,708 B`** (`+16,708 B`) | `heap_int_largest_min=55,296 B`, `stack_hwm_min=1,928 B`, `bss_margin=57,184 B`, `iram_margin=99,072 B`, `50/50` post-TX CSI `0` ramps, `0` guard/obs/UART/CRC/seq/parser/fault errors, `rf_owner=IDLE`, `final_tx_armed=0` |
| **4a. v2 Passive** | `769b395b` | `601.94 s` / `52` cycles / `207` transitions / `0` rejected ops | **FAIL** | `96d6e5c4` → `775ddeaf` (`1` panic) | Post-reboot `125,392 B` | Heavy boot `59,892 B` (`-108 B`) / post-reboot `79,328 B` | **`0` `ipc0` overflows**; **Bug #5:** `USCHED` `StoreProhibited` at `t=85.33 s`; `IPC=2048` caused `-108 B` dip on heavy R7+R9+BLE-GATT boot; post-reboot `519.7 s` clean |
| **4b. v2 Mixed** | `769b395b` | `604.375 s` / `50` cycles / `349` transitions / `100` TX (`0` rejected ops, `0` SDR TX) | **`22/22` PASS** (`PASS_SMOKE_ONLY`) | `["775ddeaf"]` (`0` reboots; `19.5 min` total uptime) | `120,992` → `120,992 B` (**`0 B`**) | **`74,648 B`** (`+14,648 B`) | `heap_int_largest_min=55,296 B`, `stack_hwm_min=1,960 B`, `bss_margin=57,184 B`, `iram_margin=99,072 B`, `50/50` post-TX CSI `0` ramps, `0` guard/obs/UART/fault errors, `wifi_tx_pwr_max_qdbm=8`, `ble_tx_pwr_max_dbm=-9`, `rf_owner=IDLE`, `final_tx_armed=0` |

> **Honest RC3 boundary:** Both `22/22` mixed runs carry explicit verdict **`PASS_SMOKE_ONLY`** (`MIXED_SMOKE_NOT_60MIN`). Full `>= 3,600 s` (60-minute) continuous passive and mixed runs remain required to close RC3.

---

## 8. RC1–RC9 Release Gate Summary at v3 (`283c3b9`, CI `52178448469`)

| Gate | Status at v3 (`283c3b9`) | Evidence & Honest Open Items |
|---|---|---|
| **RC1 — Public runtime** | **Substantially verified (open RF cal & Wi-Fi/ESP-NOW peers)** | `no_tx` PASS (`public_unified` & `rx_only`); single-invocation `12/12` S3 TX + OTA BLE GATT `3/3` CRC32 (`22.88 s`) PASS on exact CI binaries; FAP exclusions `2/2` PASS. External calibrated RF power (`sdr_calibrated=0`, `BLOCKED_NO_INSTRUMENT`) and bidirectional Wi-Fi STA/SoftAP & 2nd ESP-NOW peer data proofs (`BLOCKED_NO_PEER`) remain open. |
| **RC2 — Build & identity** | **PASS** | `6/6` CI jobs GREEN across v1, v2, and v3 (`52178448469`, `362` unit tests), `vendor_submodules_uninitialized=true`, exact CI binaries hardware-verified on `091f2e20`, `17/17` CI + `7/7` release `SHA256SUMS.txt` OK, tracked `docs/sbom_rc1.spdx.json` refreshed to `283c3b947510`. |
| **RC3 — Resource reliability** | **10-min PASS_SMOKE_ONLY / 60-min OPEN** | All 5 hardware bugs resolved (`0` `ipc0` overflows, `0` `USCHED`/NimBLE panics); unbroken `29.0 min` CI boot `091f2e20` passed both 10-min passive (`18/18`, `203` transitions, `60,088 B` floor, `0 B` delta) and 10-min mixed (`22/22`, `356` transitions, `102` TX ops, `60,088 B` floor, `0 B` delta). Full `60-min` (`3,600 s`) continuous passive & mixed wall-clock runs remain open. |
| **RC4 — Measurement quality & data** | **Partial** | Exact CI binaries passed R7 `14/14`, R9 `14/14`, single-invocation OTA BLE GATT `3/3` CRC32 (`22.88 s`), and Flipper `18/18` (v2) + `6/6` (CI v3) live actions (`0` drops / `0` parse errors). Repeated `>=10`-trial controlled-source matrix, Wi-Fi/ESP-NOW peer data proofs, and external RF power calibration remain open. |
| **RC5 — Install & recovery** | **Partial** | 4-wire PC-via-Flipper bridge update (`230400`, `3/3` hashes, `watchdog-reset`) verified across v1, v2, and v3 (`34.0 s`). Independent blank-board first install and clean-environment/second-tester recovery remain open. |
| **RC6 — Public privacy & history** | **Current tree & dry-run CLEAN / Live rewrite OPEN** | Current tree (`885` files), all `27` unpacked v3 release files, and 7 PNG screenshots verified `current_true_sensitive=0`, `metadata_true_sensitive=0`, `0` binary ASCII/seed hits. Verified offline bare mirror + Git bundle (`2,823,101 B`) and disposable `git-filter-repo 2.47.0` dry-run achieved `0` effective true-sensitive leaks across `HEAD` and all `173` rewritten commits (§9.4). Owner-executed credential rotation, live history rewrite, and GitHub-side Actions/log cleanup remain open (repo stays PRIVATE). |
| **RC7 — Licensing & provenance** | **Notices & SBOM validated / Owner sign-off OPEN** | `THIRD_PARTY_NOTICES.md` & `docs/sbom_rc1.spdx.json` (`39` pkgs / `59` rels, refreshed to `283c3b947510`) validated. Owner Maintainer Licensing Decision Gate sign-off remains open: Gate G1 (`flippergotchi.fap` GPL-3.0 linkage vs `LicenseRef-MITNC-1.0`), Gate G2 (`sdr_rx` register/ROM provenance vs `esp-sdr`/`NoModem`), and Gate G4 (FAP SPDX headers). |
| **RC8 — Documentation & examples** | **Complete for RC1-1 draft** | [quickstart.md](../../docs/quickstart.md) updated with 7 real sanitized Flipper screenshots; standalone example ZIP reproduced verbatim (`6/6` `test_rc1_example_repro.py` OK); bilingual README, release scope, TX contract, validation matrix, changelog, and M24 report synced to v3 `283c3b9`. |
| **RC9 — Publish decision** | **PRIVATE DRAFT STAGED / PUBLIC HOLD** | Private draft pre-release (`v1.0.0-alpha.1-rc1.1-draft`) staged on the PRIVATE repository with exact hardware-qualified CI `52178448469` assets (`8/8`). Public tag and visibility flip remain **HOLD / NO-GO** pending open RC3–RC7 gates and explicit owner approval. |

---

## 9. RC1-1 v3 Final Live Hardware Qualification on Exact CI Binaries (`283c3b9`, CI Run `52178448469`)

All five live hardware bugs caught in v1/v2 were resolved and verified end-to-end on **exact CI-built binaries** from [GitHub Actions Run 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469) (`283c3b947510f703f4e4e147ff728e08a8aa2a67`) over **one unbroken `29.0 min` ESP32-S3 boot (`boot_id=091f2e20`, `0 -> 1,740 s`)** and one unbroken Flipper Zero session (`4h56m32s -> 5h20m08s`), with `0` reboots, `0` panics, and `0 B` net heap leak.

### 9.1 v3 Commit Lineage & Targeted Fixes (`769b395b` → `283c3b9`)

Merged cleanly onto `master` (`git merge --no-ff`, `0` conflicts, fast-forward push only):

1. `678bed6` ← `2dfaa30`:
   - **Bug #5 fix (`ble_rx.c` teardown synchronization):** Added dedicated host-task-exit semaphore synchronization prior to `nimble_port_deinit()`, eliminating the `USCHED` Core 0 `StoreProhibited` teardown race.
   - **Heap floor restoration (`CONFIG_ESP_IPC_TASK_STACK_SIZE=1536`):** Recovered `+1,024 B` internal RAM relative to v2 (`2048`) while maintaining `0` `ipc0` stack overflows.
   - **Single-invocation Windows WinRT BLE peer hardening:** Unpairs stale cached Windows LTK bonds (`CONFIG_BT_NIMBLE_NVS_PERSIST=n`), aligns `UBLE_GATT_SRV` window (`ms=45000`), and speeds up discovery/reconnect so `tools/test_rc1_tx_suite.py --ble-peer` completes end-to-end in a single invocation.
2. `283c3b9` ← `8130f3b`: Added 7 sanitized Flipper RPC UI screenshots, updated [docs/quickstart.md](../../docs/quickstart.md), and added this M24 qualification report.
3. **Post-qualification docs & SBOM refresh (docs/SBOM only, `0` firmware/FAP edits):** Refreshed [docs/sbom_rc1.spdx.json](../../docs/sbom_rc1.spdx.json) via `python tools/generate_release_sbom.py --source-commit 283c3b947510f703f4e4e147ff728e08a8aa2a67` (`39` packages / `59` relationships, `--validate` OK) and synchronized canonical RC1-1 docs.

**Integrated repo gates on `283c3b9`:** `unittest` **362/362 OK** (`skipped=1`, `30.654 s` in CI), `check_doc_links.py` OK (`173` md), `check_reward_parity.py` OK (`2` macros, `4` terms), `check_no_secrets.py` OK (`810` text files), `audit_release_privacy.py --fail-on-current-sensitive` exit `0` (`current_tracked_files=885`, `current_true_sensitive=0`, `metadata_assets_inspected=27`, `metadata_true_sensitive=0`), `generate_release_sbom.py --validate` OK (`39` packages, `59` relationships), `package_rc1_release.py --check-inputs --profile all --require-tracked` OK (`7` files, `partitions.csv=d79b8f59eb2c...`).

### 9.2 Exact v3 CI `52178448469` Binaries, Linker Margins, & Private Draft Assets

All 6 GitHub Actions jobs passed GREEN on `283c3b947510` (`all_artifacts_same_commit=true`, `build_matches_packaging_head=true`, `packaging_git_dirty=false`, `vendor_submodules_uninitialized=true`, CI `SHA256SUMS.txt` **17/17 OK**, **9/9** byte-identical cross-check against `flippergotchi-rc-candidate`):

- **S3 `public_unified` (`no_tx: PASS [PUBLIC_UNIFIED]`):**
  - `Firmware.bin`: `995,024 B`, SHA-256 `482bf3c6eedc9a016aabaff31b5851b5237f69c6828357e5aad88c0ea3bef57a`
  - `bootloader.bin`: `18,832 B`, SHA-256 `020fde75f08862d669bab5ed7b6377e599eb976fda1eeb99a44bbd0c005b09bd`
  - `partitions.bin`: `3,072 B`, SHA-256 `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd`
  - Linker margins: `_iram_end=0x40387d00` (`99,072 B`), `_data_end=0x3fc9d656` (`76,202 B`), `_bss_end=0x3fca2050` (`57,264 B`, `+80 B` vs v2), DIRAM `106,425 / 341,760 B` (`31.14%`, `235,335 B` free).
- **S3 `rx_only` (`no_tx: PASS [RX_ONLY]`):**
  - `Firmware.bin`: `806,688 B`, SHA-256 `b0a043c3caea303ac4184a507119d75323ab1b493ba05954c95a8b31bc509afe`
  - `bootloader.bin`: `18,832 B`, SHA-256 `32094157f567545cdf1cf7d443f5f71b8973e9f4d74e34cbe3316cb89bc1fe89`
  - `partitions.bin`: `3,072 B`, SHA-256 `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd`
  - Linker margins: `_iram_end=0x40387d00` (`99,072 B`), `_data_end=0x3fc9d632` (`76,238 B`), `_bss_end=0x3fca1be0` (`58,400 B`, `+80 B` vs v2), DIRAM `105,261 / 341,760 B` (`30.8%`, `236,499 B` free).
- **Flipper Zero FAP (`ufbt 0.2.6`, f7 / SDK `1.4.3` / API `87.1`):**
  - `public_release`: `157,856 B`, SHA-256 `5da073b925b186e42c6e043708e08e6363c5188e1cbe4486678ffd1c783aa873` (MD5 `f2f0e06dbf965157e30e56d1ac31d9a9`)
  - `dev`: `171,588 B`, SHA-256 `d57e11f9d8f9cb78b8342df64637c078c294962f138ef0693e52701b2b55a692`

Staged private draft pre-release assets built strictly from CI `52178448469` + LF-normalized `283c3b9` allowlist (`0` `vendor/`, `0` `private_lab`, `0` private data; `SHA256SUMS.txt` `7/7` OK; standalone example ZIP reproduced verbatim `6/6`; unpacked 27-file privacy + binary ASCII scan `0` hits):

| Private Draft Asset (`v1.0.0-alpha.1-rc1.1-draft`) | Size (B) | SHA-256 (v3 CI `52178448469` / `283c3b9`) |
|---|---:|---|
| `flippergotchi-v1.0.0-alpha.1.fap` | `157,856` | `5da073b925b186e42c6e043708e08e6363c5188e1cbe4486678ffd1c783aa873` |
| `flippergotchi-s3-unified-v1.0.0-alpha.1.zip` (`7` files) | `703,039` | `9699e636d5b6f0958f9823adad88e09b5101ecb52d26b44b606325cc90aef090` |
| `flippergotchi-s3-rx-only-v1.0.0-alpha.1.zip` (`7` files) | `573,512` | `c571c4f0274b74178e9e698b4ad0d6adf585b5acefe74dd53f4c4b48b25f2c87` |
| `flippergotchi-example-v1.0.0-alpha.1.zip` (`8` files) | `9,910` | `4cea462306a47b1de8048dca0cc1b753c3d7705168b13413e3bccfe624510d19` |
| `candidate_manifest.json` | `13,191` | `6c13c13c17df352e7d015ade4e415d555b8a5aef490d659afae7a6db095e2ac9` |
| `sbom_rc1.spdx.json` (`39` pkgs / `59` rels, at `283c3b9`) | `40,118` | `c4bf6bc7f4e01d2c4c42f50bb17161c11d7a9130838697cb9670c5e76f8d1a88` |
| `THIRD_PARTY_NOTICES.md` | `26,351` | `ecc0a3aee6e7cc4cd1ce4ed2e4e58cd90fcccd2072b9a66d2b574441a50c2d4c` |
| `SHA256SUMS.txt` (`7/7` OK) | `690` | `5df40545e5d49aaa2843116595fdd474523a6f4063bd15b2f7c7932325cd9369` |

*(Note: `docs/sbom_rc1.spdx.json` on `master` was refreshed after hardware sign-off to record `--source-commit 283c3b947510f703f4e4e147ff728e08a8aa2a67`, while the staged draft bundle preserves the exact CI `52178448469` manifest/checksum parity for the hardware-qualified binaries.)*

### 9.3 v3 Live Hardware Qualification Ledger (Unbroken CI Boot `091f2e20`, `29.0 min` Uptime)

| Gate / Verification Item | Target Criteria | v3 Observed Result (Exact CI `52178448469` Binaries) |
|---|---|---|
| **v3 Source Commit & CI Run** | `6/6` GREEN, `vendor_submodules_uninitialized=true` | **PASS:** `283c3b947510`, [CI Run 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469) `6/6` GREEN, `362/362` unit tests, `17/17` CI `SHA256SUMS.txt` OK |
| **Live Flash & Identity (Phase 1)** | Zero-touch bridge flash `3/3` hashes, `UINFO` / `FGCAP` / `UTX_STATUS armed=0` | **PASS:** CI FAP `5da073b9...` (`157,856 B`, MD5 `f2f0e06dbf965157e30e56d1ac31d9a9`) verified on Flipper SD; CI `public_unified` `482bf3c6...` full bridge flash (`230400`, `34.0 s`, `3/3` hashes, `watchdog-reset`, **`boot_id=091f2e20`**); `UINFO fw=unified-rc1-1 profile=public_unified rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0 ble=1 gatt=1 wifi_ap=1 espnow=1`; `UTX_STATUS armed=0 auto_arm=0 reason=boot`; `UMEM iram_margin=99072 bss_margin=57264 heap_int_free=127108 guard_ok=1` |
| **`test_rc1_tx_suite.py --ble-peer` (Phase 2a)** | `12/12` S3 + single-invocation WinRT unauth reject + re-adv + `3/3` CRC32 | **PASS (`12/12` S3 + real BLE peer in `22.88 s`):** `tx_a_profile_and_gate=PASS`, `tx_b_driver_power_policy=PASS`, `tx_d_ble_gatt_bidi=PASS`, `post_tx_passive_restore=PASS`. S3 `UBLE_GATT_SRV ok=1 connected=1 authenticated=1 auth_mode=enc unauth_rejects=1 ms=45000 writes=3 reads=6 notifies=3 rx_pkts=3 tx_pkts=9 rx_bytes=105 tx_bytes=290 crc_err=0 integrity_ok=1 ble_pwr_dbm=-9 elapsed_us=22883562 guard_ok=1 stop_reason=peer_disconnect rf_owner=IDLE`; host `bleak-3.1.0` `unauth_read_rej=1 unauth_write_rej=1 writes=3 reads=3 notifies=3 bytes_tx=105 bytes_rx=234 integrity_errors=0 clean_disconnect=1`. *(Honest open: `two_board_s2_rf_ok` `delta=-3.0` on unshielded CH11, `return_to_baseline=1`; `tx_c_wifi_bidi` & `tx_f_espnow_bidi` `BLOCKED_NO_PEER`; `tx_b_calibrated_rf_power` `BLOCKED_NO_INSTRUMENT`.)* |
| **Live R7 & R9 Regressions (Phase 2b)** | `14/14` R7 PASS + `14/14` R9 PASS (`0` ramps, single `boot_id`) | **PASS:** R7 `--cell --lab-tx` **`14/14 PASS`** (`boot_ids=["091f2e20"]`, `ramp_hits=0`); R9 `--require-cell-e2e` **`14/14 PASS`** (`boot_auto_arm=false`, `ramp_hits_total=0`, `cell_sweep_ch_count=18`) |
| **Exact CI `public_release` FAP (Phase 3)** | Idle heap headroom + live actions & exclusions, `0` drops/reboots | **PASS (`6/6`):** Idle menu free heap **`39,128 B`** (`max block 28,104 B`, `min heap 13,480 B`); `APScan` (`4,483 B`), `LabStat` (`boot_id=091f2e20`), `BLEAdv`, `GattSrv` PASS; `Deauth` & `SDRTx` rejected (`0` session logs); `0` UART drops, `0` parse errors, `0` reboots, `6/6` clean `app_free` |
| **10-Min PASSIVE Soak (Phase 4a, heavy boot)** | `0` reboots, `0` `USCHED`/`ipc0` panics, `heap_int_min_floor >= 60,000 B`, `0 B` delta | **PASS (`18/18`, `PASS_SMOKE_ONLY`, `PASSIVE_SMOKE_NOT_60MIN`):** `605.921 s`, `51` cycles, `204` valid ops, `203` valid transitions (`>= 100`), `1,020` `USCHED` steps, `0` rejected/retries, single `boot_id=091f2e20` (`uptime 503.3 -> 1,108.1 s`), **`heap_baseline=heap_end=121,988 B` (`0 B` delta)**, **`heap_int_min_floor=60,088 B >= 60,000 B`**, `heap_int_largest_min=49,152 B`, `stack_hwm_min=1,304 B`, `bss_margin_min=57,264 B`, `0` ramps/guards/obs/UART/fault deltas, `tx_always_disarmed=true`, `rf_owner=IDLE` (`raw_jsonl_sha256=1a614b61f39eab77...`) |
| **10-Min MIXED Soak (Phase 4b, same boot)** | `22/22` PASS (`0` reboots, `heap_int_min_floor >= 60,000 B`, `0 B` delta, `0` ramps) | **PASS (`22/22`, `PASS_SMOKE_ONLY`, `MIXED_SMOKE_NOT_60MIN`):** `609.872 s`, `51` cycles, `357` valid ops, `356` valid transitions (`>= 100`), `102` admitted low-power lab TX ops (`51` BLE GATT `-9 dBm` + `51` SoftAP `8 qdBm = 2.0 dBm`, `0` SDR TX, `0` cap violations), `0` rejected/retries, same unbroken `boot_id=091f2e20` (`uptime 1,131.1 -> 1,740.0 s = 29.0 min`), **`heap_baseline=heap_end=121,988 B` (`0 B` delta)**, **`heap_int_min_floor=60,088 B >= 60,000 B`**, `heap_int_largest_min=49,152 B`, `stack_hwm_min=1,304 B`, `51/51` post-TX CSI `0` ramps, `0` guards/obs/UART/fault deltas, `rf_owner=IDLE`, `final_tx_armed=0` (`raw_jsonl_sha256=23f4283d82b51382...`) |
| **Heavy-Session Heap Floor Check** | `heap_int_min >= 60,000 B` even on R7+R9+BLE-GATT+CI-FAP boot | **PASS:** **`60,088 B >= 60,000 B`** maintained across both 10-min soaks without rebooting after R7, R9, BLE GATT peer, and CI-FAP runs |
| **v3 Disposition** | Gate decision for staging & public release | **PRIVATE DRAFT STAGED (`v1.0.0-alpha.1-rc1.1-draft`) / PUBLIC HOLD:** All 5 hardware bugs closed on exact CI binaries; public tag and visibility flip remain honestly gated on §9.5 open items and explicit owner approval |

### 9.4 RC6 Verified Offline Backup & Disposable `git-filter-repo` Dry-Run

Prior to any live history modification (live repository and `origin` left 100% untouched, `0` force-pushes):

- **Verified offline backup (stored strictly outside Git):** Bare mirror (`git fsck --full --no-reflogs` clean, `13/13` refs identical) and complete Git bundle (`2,823,101 B`, `git bundle verify` okay, `14` refs incl. `HEAD`, SHA-256 `9F477EC8F25BE06DB9A7B43DACCAEBB95F412DDEB38C1EE5B926B078EB23F211`).
- **Disposable `git-filter-repo 2.47.0` dry-run on an isolated clone:** Pruned `10` non-`master` refs, purged `526` sensitive paths (`465` standard candidates + `61` legacy pre-migration lesson-notes path aliases uncovered during the dry-run), applied local redaction replacements (`--replace-text` & `--replace-message`) and `--mailmap` (`43` personal-domain commits → `0`).
- **Dry-run audit (`tools/audit_release_privacy.py --history` on rewritten clone):** `0` nonstandard refs, `0` historical path candidates, `0` raw `.log`/`.un~` binary blobs (down from `110`), `0` commit-message hits (down from `5`), `0` personal-domain author emails (down from `43`), **`0` effective true-sensitive leaks across `HEAD` and all `173` rewritten commits** (`18` text matches verified benign documentation/comment prose), and exact `HEAD` tree parity (`0` source/code/test/tool files altered).

### 9.5 Honest Remaining Pre-Public Gates (No Overclaiming)

The repository remains **PRIVATE** with **0 public releases** until the maintainer closes and approves:

1. **RC3 — 60-minute continuous wall-clock soaks:** Execute full `>= 3,600 s` passive and mixed-service runs (`full_60min_qualified=true`); v3's `18/18` passive and `22/22` mixed runs are honestly labeled `PASS_SMOKE_ONLY`.
2. **TX-B — Calibrated external RF power measurement:** Measure conducted/EIRP peak & average output, supply current, and temperature with a calibrated instrument (`sdr_calibrated=0`, currently driver readback only; unshielded S2 ambient CH11 masked `2.0 dBm` SoftAP).
3. **TX-C / TX-F — Independent Wi-Fi STA/SoftAP & 2nd ESP-NOW peer tests:** Prove bidirectional owned-AP Wi-Fi STA/SoftAP data exchange and authenticated 2nd-board ESP-NOW delivery (currently `BLOCKED_NO_PEER`).
4. **RC5 — Independent blank-board install & recovery:** Verify first-time install and direct rollback on a clean environment / second board without maintainer files.
5. **RC6 — Owner-executed credential rotation & live history cleanup:** Rotate exposed Wi-Fi credentials, execute the dry-run-validated `git-filter-repo` rewrite on the live repo after final backup confirmation, and purge historical GitHub Actions logs/artifacts/caches.
6. **RC7 & RC9 — Maintainer Licensing Decision Gate & Publish Sign-Off:** Record owner decision on Gate G1 (`flippergotchi.fap` GPL-3.0 linkage vs `LicenseRef-MITNC-1.0`), Gate G2 (`sdr_rx` provenance vs `esp-sdr` GPL-3.0 / `NoModem` AGPL-3.0), and Gate G4 (FAP SPDX headers) in [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md), then explicitly approve final tag creation and repository visibility.
