# RC5 / RC8 Independent Clean-Environment Onboarding & Recovery Rehearsal (2026-12-28)

**Verdict:** **HOST-SIDE CLEAN-ENVIRONMENT ONBOARDING & BINARY VERIFICATION PASS — PHYSICAL BLANK-SECOND-BOARD USB FLASH / RECOVERY PENDING LIVE HARDWARE EXECUTION**

- **Target gate:** [first_public_release.md](../../docs/first_public_release.md) §2 RC5/RC8 & §3 P1; [quickstart.md](../../docs/quickstart.md).
- **Live CI verification (`78dced9`):** [CI run 52186559618](https://github.com/haotianh9/flippergotchi/actions/runs/52186559618) on `78dced9950cb5ba773dc58bc34079aed895cb8be` — **6/6 jobs GREEN** (`vendor/` uninitialized, `362` unit tests OK in `28.761 s`).
- **Audited candidate release assets:** Exact **8 staged CI [52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469) (`283c3b947510f703f4e4e147ff728e08a8aa2a67`)** assets copied in isolation into `C:\fg\rc5_clean_rehearsal\downloads\` alongside a clean `git archive HEAD` snapshot (`0` `.git/`, `0` initialized `vendor/` submodules, `0` private maintainer files).
- **Hardware boundary (strict & honest):** **ZERO COM ports, Flipper Zero devices, or ESP32-S3 boards were touched during this rehearsal.** This rehearsal validates the complete clean-host onboarding, verification, binary-header, partition-table, ELF-metadata, and offline-reproduction workflow. Physical blank-second-board direct USB `erase-flash` / `write-flash` (Path A) and recovery/rollback (Path B) remain **PENDING live execution on a second compatible ESP32-S3 board or an owner-approved erase of a recoverable board**.

---

## 1. Live CI Verification (`78dced9` — Run `52186559618`)

Command executed:

```powershell
gh run view 52186559618 --json databaseId,headSha,status,conclusion,createdAt,updatedAt,url,jobs
```

Result: `status=completed`, `conclusion=success`, `headSha=78dced9950cb5ba773dc58bc34079aed895cb8be`, created `2026-12-27T23:14:09Z`, completed `2026-12-27T23:19:17Z`.

| # | CI Job Name | Job ID | Duration | Conclusion |
| --- | --- | ---: | ---: | --- |
| 1 | `repository integrity checks` (`362` tests, `vendor_all_uninitialized=True`, links/secrets/manifest OK) | `161376181946` | `1m42s` | `success` |
| 2 | `ufbt 0.2.6: FAP public_release (pinned SDK 1.4.3 / API 87.1)` | `161376181935` | `27s` | `success` |
| 3 | `ufbt 0.2.6: FAP dev (pinned SDK 1.4.3 / API 87.1)` | `161376181948` | `26s` | `success` |
| 4 | `esp-idf v6.1.1: S3 unified (public_unified)` | `161376181993` | `4m42s` | `success` |
| 5 | `esp-idf v6.1.1: S3 unified (rx_only)` | `161376181649` | `4m43s` | `success` |
| 6 | `RC single-candidate manifest & checksums` | `161377972358` | `11s` | `success` |

All 5 expected CI artifacts were uploaded: `flippergotchi-fap-public_release-f7-sdk1.4.3-api87.1`, `flippergotchi-fap-dev-f7-sdk1.4.3-api87.1`, `flippergotchi-s3-unified-public_unified`, `flippergotchi-s3-unified-rx_only`, and `flippergotchi-rc-candidate`.

---

## 2. Isolated Clean-Host Workspace & Top-Level `SHA256SUMS.txt` Verification

Only the 8 staged CI `52178448469` release assets were copied from `C:\fg\rc1_1_v3_release_assets\` into `C:\fg\rc5_clean_rehearsal\downloads\`:

| Asset | Size (B) | SHA-256 (verified via Quickstart PowerShell `Get-FileHash`) |
| --- | ---: | --- |
| `flippergotchi-v1.0.0-alpha.1.fap` | `157,856` | `5da073b925b186e42c6e043708e08e6363c5188e1cbe4486678ffd1c783aa873` |
| `flippergotchi-s3-unified-v1.0.0-alpha.1.zip` | `703,039` | `9699e636d5b6f0958f9823adad88e09b5101ecb52d26b44b606325cc90aef090` |
| `flippergotchi-s3-rx-only-v1.0.0-alpha.1.zip` | `573,512` | `c571c4f0274b74178e9e698b4ad0d6adf585b5acefe74dd53f4c4b48b25f2c87` |
| `flippergotchi-example-v1.0.0-alpha.1.zip` | `9,910` | `4cea462306a47b1de8048dca0cc1b753c3d7705168b13413e3bccfe624510d19` |
| `candidate_manifest.json` | `13,191` | `6c13c13c17df352e7d015ade4e415d555b8a5aef490d659afae7a6db095e2ac9` |
| `sbom_rc1.spdx.json` | `40,118` | `c4bf6bc7f4e01d2c4c42f50bb17161c11d7a9130838697cb9670c5e76f8d1a88` |
| `THIRD_PARTY_NOTICES.md` | `26,351` | `ecc0a3aee6e7cc4cd1ce4ed2e4e58cd90fcccd2072b9a66d2b574441a50c2d4c` |
| `SHA256SUMS.txt` | `690` | Manifest covering all 7 assets above (`7/7` OK) |

### Verbatim Quickstart PowerShell `Get-FileHash` Check (Both `pwsh` and Windows PowerShell 5.1)

Executed the exact snippet from `docs/quickstart.md` §3.0 on both PowerShell 7 (`pwsh`) and native Windows PowerShell 5.1 (`powershell.exe -NoProfile`):

```powershell
Set-Location 'C:\fg\rc5_clean_rehearsal\downloads'
Get-Content SHA256SUMS.txt | ForEach-Object {
    $expected, $file = $_ -split '\s+', 2
    $actual = (Get-FileHash -Algorithm SHA256 $file.Trim()).Hash.ToLower()
    if ($actual -ne $expected.ToLower()) { throw "SHA-256 MISMATCH for $file" }
    Write-Host "OK  $file"
}
```

Result (**7/7 PASS** on both `pwsh` and `powershell.exe` 5.1):

```text
OK  flippergotchi-v1.0.0-alpha.1.fap
OK  flippergotchi-s3-unified-v1.0.0-alpha.1.zip
OK  flippergotchi-s3-rx-only-v1.0.0-alpha.1.zip
OK  flippergotchi-example-v1.0.0-alpha.1.zip
OK  candidate_manifest.json
OK  sbom_rc1.spdx.json
OK  THIRD_PARTY_NOTICES.md
```

Note on staged SBOM revision: `downloads/sbom_rc1.spdx.json` (`40,118 B`, `c4bf6bc7...`) and repo `docs/sbom_rc1.spdx.json` (`41,046 B`, refreshed in `db62c2c` for `283c3b947510`) both passed `python -B tools/generate_release_sbom.py --validate` (`39` packages, `59` relationships); before final RC9 publication, release asset packaging will regenerate all assets together from the final clean commit per `docs/first_public_release.md` §3 P1.

---

## 3. Unpacked S3 Bundles (`public_unified` & `rx_only`) Integrity Verification

Both S3 ZIP archives were unpacked into isolated directories (`C:\fg\rc5_clean_rehearsal\unpacked\s3_unified\` and `...\s3_rx_only\`). Each archive contains **7 files**: `bootloader.bin`, `partitions.bin`, `Firmware.bin`, `manifest.json`, `SHA256SUMS.txt`, `LICENSE` (`6,452 B`), and `THIRD_PARTY_NOTICES.md` (`26,351 B`).

1. **Internal `SHA256SUMS.txt` (Windows PowerShell 5.1 verbatim):**
   - `public_unified`: **3/3 OK** (`bootloader.bin`, `partitions.bin`, `Firmware.bin`).
   - `rx_only`: **3/3 OK** (`bootloader.bin`, `partitions.bin`, `Firmware.bin`).
2. **Bundled `LICENSE` and `THIRD_PARTY_NOTICES.md` hash match against `manifest.json`:**
   - `LICENSE` raw & LF-normalized SHA-256: `c8faac44032c7ac7...` — matches `manifest.json` `notices_and_sbom.license_sha256` (`true`) in both bundles.
   - `THIRD_PARTY_NOTICES.md` raw & LF-normalized SHA-256: `ecc0a3aee6e7cc4c...` — matches `manifest.json` `notices_and_sbom.third_party_notices_sha256` (`true`) in both bundles.
   - `notices_and_sbom.vendor_submodules_bundled == false` and `standalone_espsdr_bundled == false` in both bundles.
3. **`manifest.json` & `candidate_manifest.json` policy checks:**
   - `public_unified`: `schema_version=fg-rc-profile-manifest-v1`, `firmware_version=unified-rc1-1`, `profile=public_unified`, `tx_flags={ble_rx:true, lab_tx:true, sdr_tx:false, auto_arm:false}`, `boot_policy.boot_state=disarmed`, `provenance.build_matches_packaging_head=true`, `build_git_commit=283c3b947510f703f4e4e147ff728e08a8aa2a67`, `power_policy={wifi_qdbm: 8..34 default 8 (2.0 dBm), ble_dbm: -12..0 default -9, sdr_calibrated: false}`, linker `_bss_end` margin `57,264 B`.
   - `rx_only`: `schema_version=fg-rc-profile-manifest-v1`, `firmware_version=unified-rc1-1`, `profile=rx_only`, `tx_flags={ble_rx:true, lab_tx:false, sdr_tx:false, auto_arm:false}`, `boot_policy.boot_state=compile_time_rx_only`, `provenance.build_matches_packaging_head=true`, `build_git_commit=283c3b947510f703f4e4e147ff728e08a8aa2a67`, `power_policy.tx_compiled=false`, linker `_bss_end` margin `58,400 B`.
   - `candidate_manifest.json`: `schema_version=fg-rc-candidate-manifest-v1`, `provenance.all_artifacts_same_commit=true`, `vendor_submodules_uninitialized=true`, `flipper_fap[0].sha256=5da073b925b186e4...` (matches `flippergotchi-v1.0.0-alpha.1.fap`).
   - **Quickstart schema discrepancy caught & fixed (§8):** Individual S3 bundle `manifest.json` files set `"flipper_fap": null`; the matching `.fap` SHA-256 is in top-level `candidate_manifest.json` at `flipper_fap[0].sha256`.

---

## 4. `esptool image-info` & `gen_esp32part.py` Verification

Tools used: `Python 3.13.3`, `esptool v5.2.0`, and `gen_esp32part.py` (ESP-IDF `v6.1.1`).

Commands executed on both unpacked profiles:

```sh
python -m esptool --chip esp32s3 image-info <profile-dir>/bootloader.bin
python -m esptool --chip esp32s3 image-info <profile-dir>/Firmware.bin
python C:\fg\esp-idf\components\partition_table\gen_esp32part.py <profile-dir>/partitions.bin
```

### 4.1 `esptool image-info` Results vs. `docs/quickstart.md`

| Image | Size (B) | Flash Offset | Chip ID | Flash Mode / Freq / Size | Checksum & SHA-256 Footer | ESP-IDF | `app_desc` (`Project` / `App version`) | Embedded `FW_VERSION` |
| --- | ---: | --- | --- | --- | --- | --- | --- | --- |
| `public_unified/bootloader.bin` | `18,832` | `0x0` | `9 (ESP32-S3)` | `DIO` / `80m` / `4MB` | `0x60` (valid) / `c25a7899...` (valid) | `v6.1.1` | Bootloader v1 (`Dec 27 2026 22:08:00`) | n/a |
| `public_unified/Firmware.bin` | `995,024` | `0x10000` | `9 (ESP32-S3)` | `DIO` / `80m` / `4MB` | `0x22` (valid) / `5d1f8387...` (valid) | `v6.1.1` | `unified_r2` / `283c3b9` (`Dec 27 2026 22:08:59`) | `unified-rc1-1` (`2` hits in `.rodata`) |
| `rx_only/bootloader.bin` | `18,832` | `0x0` | `9 (ESP32-S3)` | `DIO` / `80m` / `4MB` | `0x68` (valid) / `844b1ec2...` (valid) | `v6.1.1` | Bootloader v1 (`Dec 27 2026 22:07:25`) | n/a |
| `rx_only/Firmware.bin` | `806,688` | `0x10000` | `9 (ESP32-S3)` | `DIO` / `80m` / `4MB` | `0x7d` (valid) / `5ed88d07...` (valid) | `v6.1.1` | `unified_r2` / `283c3b9` (`Dec 27 2026 22:09:10`) | `unified-rc1-1` (`1` hit in `.rodata`) |

- **Exact `app_desc` note:** `firmware/esp32_firmware/unified/CMakeLists.txt` sets `project(unified_r2)` without overriding `PROJECT_VER`, so ESP-IDF populates the binary `esp_app_desc_t.version` field (`App version` in `esptool image-info`) from `git describe` of the exact CI commit (`283c3b9`). The FlipperGotchi runtime version string `FW_VERSION = "unified-rc1-1"` (`app_main.c:48`) is embedded in `.rodata` of both images, reported at runtime by `UINFO fw=unified-rc1-1`, and recorded as `"firmware_version": "unified-rc1-1"` in `manifest.json` and `candidate_manifest.json`.
- **Profile binary sanity check:** `FG-GATT-LAB` appears `1` time in `public_unified/Firmware.bin` and **`0` times** in `rx_only/Firmware.bin`.
- **`esptool v5.2.0` CLI syntax verification:** Verified via `python -m esptool --help`, `write-flash --help`, and `erase-flash --help` that every flag in `docs/quickstart.md` Path A and Path B (`--chip esp32s3`, `--before default-reset`, `--after hard-reset`, `write-flash --flash-mode dio --flash-freq 80m --flash-size 4MB`, `erase-flash`, and Path C `--after watchdog-reset`) is natively accepted by `esptool v5.2.0`.

### 4.2 `gen_esp32part.py` Results (`0x8000` `partitions.bin`, Both Profiles Byte-Identical)

Both `public_unified/partitions.bin` and `rx_only/partitions.bin` (`3,072 B`, SHA-256 `c9a826e85500d14d1854ce78e47452d4614a1be371bbd056278d2cb3398fbbfd`) decoded identically:

```text
Parsing binary partition input...
Verifying table...
# ESP-IDF Partition Table
# Name, Type, SubType, Offset, Size, Flags
nvs,data,nvs,0x9000,24K,
phy_init,data,phy,0xf000,4K,
factory,app,factory,0x10000,4032K,
```

Matches `firmware/esp32_firmware/unified/partitions.csv` (`d79b8f59eb2c06a7...`) and `docs/quickstart.md` (`nvs` `0x9000` 24 KiB, `phy_init` `0xf000` 4 KiB, `factory` `0x10000` 4,032 KiB) **100%**.

---

## 5. Clean `git archive` Example Reproduction & Path C `--dry-run`

A clean source archive was exported into `C:\fg\rc5_clean_rehearsal\clean_repo\` via `git archive --format=zip HEAD` + `Expand-Archive` (`Has .git: False`, `vendor/` contains only `README.md` and 9 empty submodule placeholders, `0` untracked or private maintainer files).

| Check (executed inside `clean_repo`) | Command | Result |
| --- | --- | --- |
| Pre-build inputs & uninitialized `vendor/` | `python -B tools/package_rc1_release.py --check-inputs --profile all --require-uninitialized-vendor` | **PASS** (`7 files`, `partitions.csv=d79b8f59eb2c`, `vendor_all_uninitialized=True`) |
| Unpacked example ZIP manifest checksums | Verified all `6/6` `checksums_sha256_lf` entries in `unpacked/example/rc1_sample_session/manifest.json` | **6/6 MATCH** |
| Quickstart analyzer on unpacked example ZIP | `python analysis/analyze_flippergotchi.py <unpacked>/rc1_sample_session --json-out ... --md-out ...` | **PASS** — `report.md` **byte-identical (`3,733 B`)** to `expected_report.md`; `summary.json` **exact match** to `expected_summary.json` after path normalization (`14` events, `3` APs, `3` CSI events, `0` malformed lines, rec ch `6`) |
| Quickstart analyzer on clean repo example | `python analysis/analyze_flippergotchi.py examples/rc1_sample_session --json-out ... --md-out ...` | **PASS** — `report.md` **byte-identical (`3,733 B`)**; `summary.json` **exact match** |
| Quickstart automated example test | `python -B -m unittest tests/test_rc1_example_repro.py -v` | **6/6 OK** (`0.816 s`) |
| Minimal CI evidence fixture | `python -B tools/verify_evidence_manifest.py tests/fixtures/minimal_run/run_info.json` | **PASS** (`6 artifact(s), 0 absent locally, 0 failure(s)`) |
| Path C bridge `--dry-run` (`public_unified` & `rx_only`) | `python -B tools/flash_s3_via_flipper.py --dry-run --method bridge --mode full --baud 230400 --bundle-dir <profile-dir>` | **PASS** on both profiles — exact `0x0`/`0x8000`/`0x10000` `dio/80m/4MB`, `0x6000812C` `watchdog-reset`, and `UINFO + fgcap` verify plan |

---

## 6. Flipper Zero `.fap` ELF Metadata & Exclusion Audit

Inspected `C:\fg\rc5_clean_rehearsal\downloads\flippergotchi-v1.0.0-alpha.1.fap` with both `~/.ufbt/toolchain/x86_64-windows/bin/arm-none-eabi-readelf.exe -h -S -x .fapmeta -sW` and a Python ELF32 parser:

- **Exact size & hash:** **`157,856 B`**, SHA-256 `5da073b925b186e42c6e043708e08e6363c5188e1cbe4486678ffd1c783aa873` — matches `candidate_manifest.json` `flipper_fap[0]` (`size=157856`, `fap_profile=public_release`, `fap_version=1.0`) **100%**.
- **ELF32 header:** `Class: ELF32`, `Data: 2's complement, little endian`, `Type: REL`, `Machine: ARM`, `Flags: 0x5000000 (Version5 EABI)`, `Entry: 0xd999`, `13` sections (`.text` `0x0e424 B`, `.rodata` `0x065fb B`, `.bss` `0x4 B`, `.fapmeta` `0x55 B`).
- **`.fapmeta` (`FlipperApplicationManifestV1`) decoded (`85 B`):**
  - `manifest_magic = 0x52474448` (`"HDGR"`), `manifest_version = 1`
  - `api_version = 87.1` (`major = 87` [`0x0057`], `minor = 1` [`0x0001`]) — matches pinned Flipper SDK `1.4.3` / API `87.1`
  - `hardware_target_id = 7` (`f7`)
  - `stack_size = 4096`, `app_version = 1.0` (`0x00010000`), `name = "FlipperGotchi"`
- **Excluded intrusive UI/action/command audit:**
  - **`0` occurrences** of `Active (Dev)`, `Protocol Lab`, `Deauth`, `EAPLab`, `EAPMan`, `PLab`, `SDRTx`, `fgsdr tx`, `attack -t deauth`, and **`0`** intrusive action symbols in `.symtab` (`arm-none-eabi-readelf -sW`; only non-intrusive target-config query helpers `flippergotchi_active_trials_{reason,select_target,target_configured}` remain).
  - **Expected `public_release` strings present:** `public_release`, `LabStat`, `LabArm`, `LabDisarm`, `ActScan`, `DirScan`, `LabSTA`, `LabAP`, `BLEAdv`, `GattSrv`, `GattCli`, `LabESPNow`.
  - **Fail-closed denylist / profile-parser note (verified in `.rodata` + source):** `sniffpmkid` (`0xfe95`) and `USDR_TX` (`0xfed4`) appear `1` time each strictly inside `lab_radio.c:677-687`'s contiguous outbound UART rejection denylist `blocked_cmds[]` (`flippergotchi_lab_command_is_admitted()`), and `private_lab` (`0xf988`) appears `1` time inside `lab_radio.c:125,165`'s backend profile parser so the FAP detects and flags a `private_lab` backend fail-closed.

---

## 7. Privacy Audit of Clean Rehearsal Surfaces

Executed `python -B tools/audit_release_privacy.py --fail-on-current-sensitive` across all three clean rehearsal trees:

| Surface | Files Inspected | `current_path_candidates` | `current_true_sensitive` | `metadata_true_sensitive` | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| `C:\fg\rc5_clean_rehearsal\downloads` (8 staged assets) | `8` | `0` | `0` | `0` | **PASS (0 leaks)** |
| `C:\fg\rc5_clean_rehearsal\unpacked` (all 3 unpacked ZIPs) | `22` | `0` | `0` | `0` | **PASS (0 leaks)** |
| `C:\fg\rc5_clean_rehearsal\clean_repo` (`git archive HEAD`) | `875` (`27` media/binary assets) | `0` | `0` | `0` | **PASS (0 leaks)** |

---

## 8. Quickstart Friction Discovered & Fixed Surgically

Executing `docs/quickstart.md` literally against the actual CI `52178448469` download assets surfaced **three concrete onboarding friction points**, all fixed surgically in [docs/quickstart.md](../../docs/quickstart.md):

1. **Schema mismatch in §3.0 item 3 (`flipper_fap.sha256`):** Individual unpacked S3 bundle `manifest.json` files contain `"flipper_fap": null`; the matched `.fap` SHA-256 and cross-artifact commit check live in top-level `candidate_manifest.json` (`provenance.all_artifacts_same_commit: true` and `flipper_fap[0].sha256`). Updated §3.0 item 3 to instruct inspecting both `manifest.json` and `candidate_manifest.json`.
2. **Download layout & two-stage `SHA256SUMS.txt` (§3.0 items 1–2, 5):** Clarified that release downloads arrive as top-level versioned assets (`flippergotchi-v1.0.0-alpha.1.fap`, `flippergotchi-s3-*-v1.0.0-alpha.1.zip`, `candidate_manifest.json`, `sbom_rc1.spdx.json`, `THIRD_PARTY_NOTICES.md`, top-level `SHA256SUMS.txt`), that `SHA256SUMS.txt` is verified both at the downloads level and inside the unpacked S3 ZIP folder, and that `flippergotchi-v1.0.0-alpha.1.fap` is renamed to `/ext/apps/GPIO/flippergotchi.fap` on the Flipper SD card.
3. **Standalone example ZIP path note (§4.6) & Path A verification status:** Clarified passing the unpacked `rc1_sample_session` directory from `flippergotchi-example-v1.0.0-alpha.1.zip` to `analysis/analyze_flippergotchi.py`, and updated the Path A verification banner to distinguish passed clean-host verification from pending physical blank-second-board flashing.

---

<a name="9-honest-boundary--what-remains-open-for-full-rc5-closure"></a>

## 9. Boundary — What Remains Open for Full RC5 Closure

- **Passed in this rehearsal:** Clean-host onboarding without private maintainer files or initialized `vendor/` submodules; top-level and internal `SHA256SUMS.txt` verification via verbatim Quickstart PowerShell `Get-FileHash` (both `pwsh` and Windows PowerShell 5.1); `esptool image-info` + `gen_esp32part.py` binary/partition parity for both `public_unified` and `rx_only`; FAP ELF `.fapmeta` (`f7`, API `87.1`, `157,856 B`) and intrusive-exclusion audit; clean `git archive` verbatim example reproduction; Path C `--dry-run`; and zero-leak privacy audit.
- **PENDING live hardware execution (NOT claimed closed here):**
  - Physical direct-USB `erase-flash` and `write-flash` (Path A) on a **blank second ESP32-S3 board** (or owner-approved erase of a recoverable board), followed by 4-wire Flipper harness bring-up and live `fgcap`/`UINFO`/`UTX_STATUS`/`UTX_POWER` identity check.
  - Physical direct-USB recovery and rollback (Path B) from a deliberately erased/faulted state back to the known-good image.
  - Independent Linux/macOS host onboarding verification (Windows host verified here).
