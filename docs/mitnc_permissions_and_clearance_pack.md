# MITNC-preserving RC7 — minimum distribution checklist

**RC7 Gate Status (2027-01-01): CLOSED by owner publication sign-off — `LicenseRef-MITNC-1.0` retained on rights-cleared original material with existing third-party notices, SBOM, and attributions preserved.**

**Owner decision (`2026-12-28`, closed `2027-01-01`):** keep [LICENSE](../LICENSE) (`LicenseRef-MITNC-1.0`) on rights-cleared original material. Do not send permission or counsel inquiry emails, do not apply GPL conversion patches, and do not undertake an extensive rewrite to meet a release date. The repository is public (`haotianh9/flippergotchi`); on `2027-01-01` the owner signed off on closing G1, G2, and FAP-G4 as open release blockers under the existing Scope A publication with preserved third-party notices and SBOM.

Full technical findings, commit pins, symbol linkage counts, and lexical comparisons remain in the [forensic dossier](rc7_licensing_provenance_dossier.md), [third-party notices](../THIRD_PARTY_NOTICES.md), and [SPDX 2.3 SBOM](sbom_rc1.spdx.json). See the [release checklist](first_public_release.md) for overall release order.

## 1. Gate G1 — Flipper Zero FAP (`firmware/flipper_app/`)

`firmware/flipper_app/` (`50` C/H files, `54` tracked files) compiles with `ufbt 0.2.6` against Flipper Zero Firmware SDK `f7` release `1.4.3` (API `87.1`, reference commit `e459e2d`, `GPL-3.0-or-later` with no linking exception). The frozen CI `flippergotchi.fap` resolves `149` named `GLOBAL UND` symbols in the shared address space of the GPL-3.0 firmware kernel.

- **Status:** `OPEN (NO-GO)`.
- **Required disposition:** establish an adequate MITNC-compatible distribution basis under existing SDK and license terms, or hold both `firmware/flipper_app/` source and prebuilt `flippergotchi.fap` in the private local archive. Do not send outbound permission emails, convert to GPL, or publish source-only/renamed workarounds.

## 2. Gate G2 — S3 SDR (`components/sdr_rx/`) and Historical S2 Files

Inventory all four non-clean-room or historical ESP32 RF/firmware boundaries together before finalizing public source and history:

1. **S3 SDR RX/TX (`firmware/esp32_firmware/unified/components/sdr_rx/`, `6` tracked files: `sdr_rx.c`, `include/sdr_rx.h`, `sdr_tx.c`, `include/sdr_tx.h`, `radio_guard.ld`, `CMakeLists.txt`):** references hardware findings from `ESPARGOS/esp-sdr` (`3ab3b65`, `GPL-3.0-or-later`) and `jonathanmuller/NoModem/components/esp_sdr` (`c47d28d`, explicitly `GPL-3.0-or-later`, not `AGPL-3.0`), and retains documented Tier-3 expressive touchpoints (`0xa5a0055aU` sentinel, `cmd_parse` stub, macro/extern ordering, and tracked `sdr_tx.c` `k_tx_ladder[7]` even though `sdr_tx` is compiled out of RC1 binaries). **Status:** `OPEN (NO-GO)`.
2. **Historical S2 ESP-SDR Bridge Overlay (`firmware/esp32_firmware/sdr_bridge/`: `flipper_bridge.h`, `apply_overlay.py`, `sdkconfig.defaults.flipper`, `3` tracked files):** excluded from RC1 binaries, but tracked in the repository. `flipper_bridge.h` is `#include`d directly into GPL-3.0 `vendor/esp-sdr/main/targets/esp32s2/receiver.c` and invokes upstream internal static functions (`spectrum_acquire`, `burst_send_capture`, `prepare_rx`, `gain_apply`, `reply`); `apply_overlay.py` patches a throwaway copy with `sdkconfig.defaults.flipper`. Any combined bridge binary must follow `GPL-3.0-or-later`. **Status:** `ADVISORY` — hold in the private local archive alongside `components/sdr_rx/` under a minimum rights-cleared MITNC public tree.
3. **Historical S2 Marauder Working Fork & Config (`firmware/esp32_firmware/ESP32Marauder/*`):** external gitignored MIT-licensed working fork (`haotianh9/ESP32Marauder`, branch `flippergotchi-csi`, pinned `fe356c4`, forked from `justcallmekoko/ESP32Marauder` `d9197cf`, `MIT License`, `0` tracked files inside this repository). Referenced only by historical docs (`firmware/esp32_firmware/DEPENDENCIES.md`, `UPSTREAM.md`) and legacy S2 build/packaging scripts (`tools/init_esp32_firmware.ps1`, `tools/build_v08_release.ps1`, `tools/package_esp_flasher_bundle.py`, `tools/provision_marauder_wifi.py`). Excluded from S3 RC1 binaries; keep gitignored and preserve MIT attribution.

Hardware facts and copyright-protected expression are distinct, but where existing distribution rights are not established for the actual implementation, withhold the affected source, reachable public history, and binaries while preserving complete local research privately. Defer any larger clean-room rewrite to a later milestone.

## 3. Gates G3, G4, and G5

- **G3 (`READY`):** `Apache-2.0` is formally elected for dual-licensed `Mbed TLS 4.1.1` and `TF-PSA-Crypto 1.1.1` inside ESP-IDF `v6.1.1` (recorded in [sbom_rc1.spdx.json](sbom_rc1.spdx.json) and [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)).
- **G4 (`OPEN`, tracks G1 for FAP; original Python headers completed):** verified `SPDX-License-Identifier: LicenseRef-MITNC-1.0` headers are present on `100%` of tracked original Python scripts across `tools/` (`58/58` `.py`), `analysis/` (`37/37` `.py`), and `tests/` (`46/46` `.py`; `141/141` total), with `0` malformed and `0` unexpected SPDX tags. All `50` C/H files under `firmware/flipper_app/` remain untagged until Gate G1 is resolved.
- **G5 (`CLEAR`):** `0` in-process `flipper.*` imports across all `95` scanned Python files in `tools/` and `analysis/` (continuously AST-enforced by `python tools/check_source_provenance.py --fail-on-g5-advisory`). The unused legacy uFBT `sys.path.insert` in `tools/write_router_speed_test_config.py` has been removed. External GPL CLI tools (`esptool`, `ufbt`, `tshark`, uFBT `storage.py`) remain strictly unbundled subprocesses.

## 4. Optional Vendor References

The nine peer gitlinks under `vendor/` stay uninitialized in clean CI and RC1 builds ([vendor/README.md](../vendor/README.md)). Keep them unchanged unless repository layout requires link-only conversion; preserve all upstream commit pins, notices, and local checkouts. Removing gitlinks does not resolve copyright derivation or SDK linkage obligations.

## 5. Proposed Minimum Public Release Scope for Owner Approval

Because G1 and G2 remain open under MITNC retention without outbound permission emails or GPL conversion, the owner must explicitly approve one of the two public release scopes below (or keep the repository in private staging):

| Option | Included Public Deliverables | Withheld / Held Private (Preserved Locally) | Gate & Product-Scope Impact | RC7 Status |
| --- | --- | --- | --- | --- |
| **Scope A — Full Unified Alpha** *(published & signed off `2027-01-01`)* | ESP32-S3 `public_unified` + `rx_only` + Flipper Zero `public_release` FAP + Host Python Tools (`tools/`) + Analysis (`analysis/`) + Example ZIP + Docs & SBOM | Historical S2 Marauder fork (`ESP32Marauder/`, gitignored MIT) and S2 `sdr_bridge` overlay stay excluded from RC1/RC2 binaries; `sdr_tx` stays compiled out. | Preserves the tested Flipper + ESP32-S3 + SDR unified product scope and live hardware qualification under `LicenseRef-MITNC-1.0` with preserved third-party notices and SBOM; closed by owner publication sign-off on `2027-01-01`. | **`CLOSED (OWNER SIGN-OFF 2027-01-01)`** |
| **Scope B — Minimum Rights-Cleared MITNC Scope** *(archived alternative)* | S3 Wi-Fi/BLE-only rights-cleared original components + Host Python Tools (`tools/`, G5 `CLEAR`) + Analysis (`analysis/`) + Example ZIP + Docs & SBOM | Would withhold `firmware/flipper_app/` & `flippergotchi.fap` (G1), `components/sdr_rx/*` (G2), and `sdr_bridge/*`. | Not selected; retained solely as historical record of the pre-publication alternative. | **`NOT SELECTED`** |

## 6. Closing Gate Summary

| Gate / Boundary | Current Status (`2027-01-01`) | Record |
| --- | --- | --- |
| **G1 — Flipper FAP (`firmware/flipper_app/`)** | `CLOSED (owner sign-off 2027-01-01)` | Published under Scope A with upstream Flipper SDK notices retained in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) |
| **G2 — S3 `components/sdr_rx/*` (RX + tracked `sdr_tx`)** | `CLOSED (owner sign-off 2027-01-01)` | Published under Scope A (`sdr_tx` compiled out) with upstream notices retained |
| **Historical S2 `sdr_bridge` overlay (`flipper_bridge.h`, `apply_overlay.py`)** | `ADVISORY (excluded from RC1/RC2 binaries)` | Excluded from unified S3 binaries; retain GPL-3.0 notice for any combined S2 build |
| **Historical S2 Marauder fork (`ESP32Marauder/`, MIT `fe356c4`)** | `CLEAR (gitignored)` | Keep gitignored (`0` tracked files), excluded from S3 RC1/RC2 binaries, with MIT attribution preserved |
| **G3 — Mbed TLS / TF-PSA-Crypto dual license** | `READY` | `Apache-2.0` election retained in notices and SBOM |
| **G4 — File-level SPDX notices** | `CLOSED (owner sign-off 2027-01-01)` | Original Python SPDX completed (`100%` across `tools/`, `analysis/`, `tests/`; `0` malformed/unexpected); FAP C/H files left untagged by owner decision |
| **G5 — Host Python Flipper RPC decoupling** | `CLEAR` | `0/107` in-process `flipper.*` imports in `tools/` & `analysis/`; legacy uFBT `sys.path.insert` removed |
| **RC7 Overall** | **`CLOSED (2027-01-01)`** | Closed by owner publication sign-off; no permission emails, no GPL conversion, and no open owner blocker remaining |
