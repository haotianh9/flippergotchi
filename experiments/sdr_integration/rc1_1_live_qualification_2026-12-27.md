# M24 / `unified-rc1-1` Live Hardware & CI Qualification Report (2026-12-27)

**Status:** **IN PROGRESS — NO PUBLIC TAG YET (v1 `349d4ac` & v2 `769b395b` complete; v3 S3 final polish & live re-verification pending)**

- **Repository visibility:** Remains **PRIVATE** (`0` GitHub Releases published; `v1.0.0-alpha.1` proposed only).
- **CI & bit-level parity:** **6/6 GitHub Actions CI jobs GREEN** on both v1 ([run 52139668460](https://github.com/haotianh9/flippergotchi/actions/runs/52139668460), `349d4ac`) and v2 ([run 52158113775](https://github.com/haotianh9/flippergotchi/actions/runs/52158113775), `769b395b`) with **0 B code/data diff** between Linux CI and local Windows builds for S3 `public_unified` and Flipper `public_release`/`dev` FAPs.
- **Live silicon milestones achieved:**
  - **Real over-the-air BLE GATT bidirectional exchange:** Host Intel BT LE (`bleak-3.1.0`) ↔ live ESP32-S3 `UBLE_GATT_SRV` (`auth=enc`, nominal `-9 dBm`) verified **unauthenticated `ATT 0x05` rejection**, **in-window re-advertising (`rediscovered=True`)**, and **`3/3` `FGECHO` → `FGACK` Write + Notify + Read IEEE CRC32 round-trips** (`crc_err=0`, `integrity_ok=1`, post-stop rescan `0` matches).
  - **Flipper Zero `public_release` FAP RAM crisis resolved:** Idle free heap increased from **`3,672 B` → `39,232 B`** (`+35,560 B` reclaimed; max contiguous block `1,888 B` → `37,416 B`), passing **`18/18` live actions + negative exclusions** (`0` OOM, `0` reboots, `0` UART drops, `0` parse errors) and yielding **7 real sanitized 128×64 RPC UI screenshots** embedded in [docs/quickstart.md](../../docs/quickstart.md).
  - **10-minute mixed-service endurance (`tools/run_rc1_endurance.py`):** Passed **`22/22` checks** on both v1 (`76,708 B` floor, `0 B` net delta, `349` transitions, `100` low-power TX ops) and v2 (`74,648 B` floor, `0 B` net delta, `349` transitions, `100` low-power TX ops) — honestly labeled **`PASS_SMOKE_ONLY`** (`MIXED_SMOKE_NOT_60MIN`; full 60-minute `3,600 s` wall-clock RC3 runs remain open).
- **Remaining v2 blocker holding back v3 freeze:** Phase 4a v2 passive soak caught **Bug #5** (`USCHED` Core 0 `StoreProhibited` at `vPortYieldFromInt+0x2a`, `t=85.33 s`, suspected `ble_rx` NimBLE teardown race) and a **`-108 B`** heavy-session heap floor dip (`59,892 B` vs. strict `60,000 B` floor caused by `CONFIG_ESP_IPC_TASK_STACK_SIZE=2048`). Both are targeted in v3 (§9).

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
- **Open SBOM hygiene note:** Tracked `docs/sbom_rc1.spdx.json` (`c4bf6bc7...`) still cites pre-merge commit `98fb62aa...` in package comment strings; regenerate with `tools/generate_release_sbom.py --source-commit <final_sha>` prior to final freeze/tagging.

---

## 3. Five Real Hardware Bugs Caught Across v1 & v2 Qualification

Live silicon testing on exact RC1-1 binaries caught **five real defects** (4 in v1, 1 new concurrency bug + 1 heap-budget side effect in v2) that static checks and unit tests alone could not surface:

| Bug | Severity | First Caught | Subsystem | Root Cause | Fix & Live Verification Status |
|---|---|---|---|---|---|
| **#1** | **CRITICAL** | v1 (`349d4ac`) | S3 `fg_tx_power.c` | `UTX_POWER_SELFTEST` & `UBLE_GATT_SELFTEST` called `fg_tx_power_apply_ble_conn_handle(0xFFFFU, &dummy)` → `esp_ble_tx_power_set_enhanced()` while BT controller was idle (`LoadProhibited`, `EXCVADDR=0x00000038`, `PC=0x4203f0f4`). | **FIXED & VERIFIED LIVE on v2 (`2da7f17`):** Guarded on `esp_bt_controller_get_status() == ESP_BT_CONTROLLER_STATUS_ENABLED` and `conn_handle <= 0x0EFF`. Both selftests pass with `0` panics (`11/11` S3 TX suite checks PASS). |
| **#2** | **HIGH** | v1 (`349d4ac`) | S3 `ble_gatt.c` + WinRT peer harness | `BLE_GAP_EVENT_DISCONNECT` set `srv->done = true` after an unauthenticated probe disconnected, halting advertising before Step 3 paired reconnect; `--ble-peer` `ms=8000` was shorter than WinRT pairing (`~15.8–17.9 s`). | **S3 FIXED & VERIFIED LIVE on v2 (`2da7f17` + `507b8fc`):** Re-advertising after unauth disconnect confirmed live (`rediscovered=True` at `t=17.93 s`) and `3/3` paired CRC32 passed. Two WinRT harness items remain for v3 (stale cached bond unpair + `>35.8 s` total two-step WinRT duration vs. `30000 ms` server cap). |
| **#3** | **CRITICAL (Showstopper)** | v1 (`349d4ac`) | Flipper `public_release` FAP RAM | `171,296 B` FAP (`97,650 B` `SHF_ALLOC` + `8,192 B` stack + `~24.4 KB` app/views) left only **`3,672 B` free heap (`1,888 B` max block)** on Flipper 1.4.3 — every runnable action and RPC screenshot OOM-rebooted Flipper (`session_620..632.*` all `0 B`). | **100% FIXED & VERIFIED LIVE on v2 (`ce2e186`):** Reclaimed **`+35,560 B`** idle heap (`39,232 B` free, `37,416 B` max block, `13,480 B` min across all actions), **`18/18` live actions PASS**, `0` reboots, 7 real RPC screenshots captured. |
| **#4** | **CRITICAL** | v1 (`349d4ac`) | S3 `sdkconfig.defaults` (`ipc0` stack) | `CONFIG_ESP_IPC_TASK_STACK_SIZE=1024` overflowed Core 0 `ipc0` under BT/Wi-Fi ISR nesting (`r_rwbtdm_isr_wrapper_hack`) at `t=314.46 s` (~183rd BLE lease, `b371c9f0 -> 5943b983`). | **ELIMINATED on v2 (`2da7f17`, `0` `ipc0` overflows across both 10-min soaks):** Setting `2048` (`+2 KB` across 2 cores) nudged heavy-session `heap_int_min` to `59,892 B` (`-108 B` below `60,000 B`). Tuning to **`1536`** in v3 recovers `+1,024 B` internal RAM. |
| **#5** | **CRITICAL** | v2 (`769b395b`) | S3 `ble_rx.c` teardown under `USCHED` | At `t=85.33 s` of v2 passive soak (`96d6e5c4`), `USCHED policy=rr budget_ms=6000 profile=4service` panicked (`StoreProhibited`, `PC=0x40382ee6` `vPortYieldFromInt+0x2a`, `EXCVADDR=0xfffffec0`). Suspected race: `nimble_port_stop()` → fixed `vTaskDelay(10)` → `nimble_port_deinit()` without host-task-exit semaphore. | **OPEN in v2 — TARGETED IN v3:** Synchronize NimBLE host-task shutdown before `nimble_port_deinit()` and re-verify full fresh-boot passive + mixed soaks (§9). |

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

## 8. RC1–RC9 Release Gate Summary at v2 (`769b395b`)

| Gate | Status at v2 (`769b395b`) | Evidence & Honest Open Items |
|---|---|---|
| **RC1 — Public runtime** | **Substantially verified (open RF cal & Wi-Fi peer)** | `no_tx` PASS (`public_unified` & `rx_only`); `11/11` S3 TX checks PASS; OTA BLE GATT `3/3` CRC32 PASS; FAP exclusions `2/2` PASS. External calibrated RF power (`sdr_calibrated=0`) and bidirectional Wi-Fi STA/SoftAP/ESP-NOW peer data proofs remain open. |
| **RC2 — Build & identity** | **PASS (refresh SBOM commit at v3 freeze)** | `6/6` CI jobs GREEN on v1 & v2, `vendor/` uninitialized in CI, `0 B` S3/FAP code diff vs. local, single candidate manifest & `17/17` checksums verified. |
| **RC3 — Resource reliability** | **OPEN (v3 fix + 60-min soaks)** | `ipc0` overflow eliminated; 10-min mixed `22/22` passed twice (`76,708 B` / `74,648 B`, `0 B` delta); Bug #5 (`USCHED`/`ble_rx` teardown race) & `-108 B` heavy-session floor dip targeted in v3; `60-min` (`3,600 s`) passive & mixed runs remain open. |
| **RC4 — Measurement quality & data** | **Partial** | `r7` `14/14`, `r9` `14/14`, OTA BLE GATT `3/3` CRC32, Flipper `18/18` live actions (`0` drops / `0` parse errors). Repeated `>=10`-trial controlled-source matrix and external RF power calibration remain open. |
| **RC5 — Install & recovery** | **Partial** | 4-wire PC-via-Flipper bridge update (`230400`, `3/3` hashes, `watchdog-reset`) verified on v1 & v2. Independent blank-board first install and second-board/clean-environment recovery remain open. |
| **RC6 — Public privacy & history** | **Current tree CLEAN / History OPEN** | Current tree + all 27 unpacked release files + 7 PNG screenshots verified `current_true_sensitive=0`, `metadata_true_sensitive=0`, `0` binary ASCII/seed hits. Reachable Git history sanitization & remote log cleanup remain open (repo stays PRIVATE). |
| **RC7 — Licensing & provenance** | **Notices & SBOM validated / Sign-off OPEN** | `THIRD_PARTY_NOTICES.md` & `docs/sbom_rc1.spdx.json` (`39` pkgs / `59` rels) validated; SBOM commit refresh and final maintainer rights sign-off remain open. |
| **RC8 — Documentation & examples** | **Substantially complete** | [quickstart.md](../../docs/quickstart.md) updated with 7 real sanitized Flipper screenshots; standalone example ZIP reproduced verbatim (`6/6` `test_rc1_example_repro.py` OK); final README/release-notes sync pending v3 freeze. |
| **RC9 — Publish decision** | **HOLD / NO-GO** | Repository remains `PRIVATE` with `0` releases pending v3 live verification, open RC3–RC7 gates, and explicit maintainer approval. |

---

## 9. Upcoming RC1-1 v3 Final Live Verification Pass *(PLACEHOLDER — PENDING EXECUTION)*

> **PENDING LIVE HARDWARE EXECUTION — DO NOT POPULATE BEFORE v3 SILICON RUNS COMPLETE.**
> This section is reserved for the final `unified-rc1-1` v3 verification pass after `@fix-v3` lands and CI + local parity builds complete.

### 9.1 v3 Changes Under Verification

1. **Bug #5 fix (`ble_rx.c` teardown synchronization):** Wait on NimBLE host-task-exit semaphore before `nimble_port_deinit()` to eliminate the `USCHED` Core 0 `StoreProhibited` race.
2. **Heap floor margin restoration (`CONFIG_ESP_IPC_TASK_STACK_SIZE=1536`):** Recover `+1,024 B` internal RAM relative to v2 (`2048`) while preserving `0` `ipc0` overflows, keeping even heavy R7+R9+BLE-GATT-exercised boots cleanly `>= 60,000 B`.
3. **Windows WinRT single-invocation BLE peer hardening:** Unpair stale Windows cached bonds (`CONFIG_BT_NIMBLE_NVS_PERSIST=n`) and align single-window `UBLE_GATT_SRV` timeout / discovery so `test_rc1_tx_suite.py --ble-peer` passes end-to-end in a single invocation.
4. **SBOM provenance refresh:** Regenerate `docs/sbom_rc1.spdx.json` against the final v3 freeze commit and verify `6/6` CI GREEN + bit-level parity.

### 9.2 v3 Verification Ledger *(To Be Populated Post-Run)*

| Gate / Verification Item | Target Criteria | v3 Observed Result |
|---|---|---|
| **v3 Source Commit & CI Run** | `6/6` GREEN, `vendor_submodules_uninitialized=true`, `0 B` S3/FAP code diff | *PENDING* |
| **Exact v3 Artifact SHA-256s** | `public_unified`, `rx_only`, `public_release.fap`, `candidate_manifest.json` (`17/17` OK) | *PENDING* |
| **Live Flash & Identity** | Zero-touch bridge flash `3/3` hashes, `UINFO` / `FGCAP` / `UTX_STATUS armed=0` | *PENDING* |
| **`test_rc1_tx_suite.py --ble-peer`** | `11/11` S3 checks + single-invocation WinRT unauth reject + re-adv + `3/3` CRC32 PASS | *PENDING* |
| **Live R7 & R9 Regressions** | `14/14` R7 PASS + `14/14` R9 PASS (`0` ramps, single `boot_id`) | *PENDING* |
| **10-Min Fresh-Boot PASSIVE Soak** | `0` reboots, `0` `USCHED`/`ipc0` panics, `heap_int_min_floor >= 60,000 B`, `0 B` delta | *PENDING* |
| **10-Min MIXED Soak** | `22/22` PASS (`0` reboots, `heap_int_min_floor >= 60,000 B`, `0 B` delta, `0` ramps) | *PENDING* |
| **Heavy-Session Heap Floor Check** | `heap_int_min >= 60,000 B` even on R7+R9+BLE-GATT-exercised boot | *PENDING* |
| **v3 Disposition / Next Step** | Gate decision for extended 60-min RC3 runs, RC5–RC7 closure, and maintainer sign-off | *PENDING* |
