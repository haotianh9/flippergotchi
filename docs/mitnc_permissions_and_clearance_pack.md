# MITNC-preserving RC7 — minimum distribution checklist

**RC7 Gate Status (2026-12-28): NO-GO — `LicenseRef-MITNC-1.0` retained; pending explicit owner scope and clearance approval.**

**Owner decision (2026-12-28):** keep [LICENSE](../LICENSE) (`LicenseRef-MITNC-1.0`) on rights-cleared original material. Do not send permission or counsel inquiry emails, do not apply GPL conversion patches, and do not undertake an extensive rewrite to meet a release date. Existing rights must support every published item; otherwise withhold affected source, reachable public history, and binaries in the local private archive. Keep the repository private until the final distribution scope and privacy cleanup pass.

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
- **G4 (`OPEN`, tracks G1 for FAP; original Python headers completed):** verified `SPDX-License-Identifier: LicenseRef-MITNC-1.0` headers are present on `100%` of tracked original Python scripts in `tools/` (`58/58` `.py`) and `analysis/` (`37/37` `.py`), and on all verified original Python tests in `tests/` (`45/46` `.py`; `tests/test_fap_release_admission.py` stays separate pending release-admission checks), with `0` malformed and `0` unexpected SPDX tags. All `50` C/H files under `firmware/flipper_app/` remain untagged until Gate G1 is resolved.
- **G5 (`CLEAR`):** `0` in-process `flipper.*` imports across all `95` scanned Python files in `tools/` and `analysis/` (continuously AST-enforced by `python tools/check_source_provenance.py --fail-on-g5-advisory`). The unused legacy uFBT `sys.path.insert` in `tools/write_router_speed_test_config.py` has been removed. External GPL CLI tools (`esptool`, `ufbt`, `tshark`, uFBT `storage.py`) remain strictly unbundled subprocesses.

## 4. Optional Vendor References

The nine peer gitlinks under `vendor/` stay uninitialized in clean CI and RC1 builds ([vendor/README.md](../vendor/README.md)). Keep them unchanged unless repository layout requires link-only conversion; preserve all upstream commit pins, notices, and local checkouts. Removing gitlinks does not resolve copyright derivation or SDK linkage obligations.

## 5. Proposed Minimum Public Release Scope for Owner Approval

Because G1 and G2 remain open under MITNC retention without outbound permission emails or GPL conversion, the owner must explicitly approve one of the two public release scopes below (or keep the repository in private staging):

| Option | Included Public Deliverables | Withheld / Held Private (Preserved Locally) | Gate & Product-Scope Impact | RC7 Status |
| --- | --- | --- | --- | --- |
| **Scope A — Full Unified Alpha** *(requires resolving G1 + G2 first)* | ESP32-S3 `public_unified` + `rx_only` (`68c1bd6` / CI `52259810259` 2× 60-min qualified pair) + Flipper Zero `public_release` FAP + Host Python Tools (`tools/`) + Analysis (`analysis/`) + Example ZIP + Docs & SBOM | Entire repository and private draft stay private until G1 and G2 clear. Historical S2 Marauder fork (`ESP32Marauder/`, gitignored MIT) and S2 `sdr_bridge` overlay stay excluded from RC1 binaries; `sdr_tx` stays compiled out. | Preserves the tested Flipper + ESP32-S3 + SDR unified product scope and exact M26 hardware qualification without firmware rebuild. Blocked until G1 (FAP GPL-3.0 SDK linkage) and G2 (S3 `components/sdr_rx/*` provenance) have an established MITNC-compatible basis. | **`NO-GO`** *(held private until G1 + G2 clear)* |
| **Scope B — Minimum Rights-Cleared MITNC Scope** *(holds G1 FAP, G2 `sdr_rx`, & S2 overlay in local private archive)* | S3 Wi-Fi/BLE-only rights-cleared original components (`app_main.c`, `radio_hal`, `radio_kernel`, `wifi_rx`, `ble_rx`, `observation`, `dsp`, `safety`, `flipper_compat`, `cell_abi`, `cell_pss`, `nr_sync` on Apache-2.0/MIT/BSD ESP-IDF `v6.1.1` with G3 Apache-2.0 elected) + Host Python Tools (`tools/`, G5 `CLEAR`, `58/58` `.py` SPDX) + Analysis (`analysis/`, `37/37` `.py` SPDX) + Example ZIP + Docs & SBOM | Withholds `firmware/flipper_app/` & `flippergotchi.fap` (G1), `firmware/esp32_firmware/unified/components/sdr_rx/*` (`sdr_rx`, `sdr_tx`, `radio_guard.ld`, G2), and `firmware/esp32_firmware/sdr_bridge/*` (`flipper_bridge.h`, `apply_overlay.py`, `sdkconfig.defaults.flipper`, historical S2 GPL-3.0 overlay) in the local private archive and excludes them from public source, reachable public history, and public binaries. `ESP32Marauder/` remains gitignored external MIT reference. | Clears G1, G2, G4, and the S2 overlay for the published subset under `LicenseRef-MITNC-1.0` with zero permission emails and zero GPL conversion. **Explicitly withholds both Flipper FAP and SDR RX, changing the public product scope** — requires explicit owner scope approval first, followed by a rebuilt/requalified S3 Wi-Fi/BLE-only image, updated docs/SBOM, and RC6 history cleanup. | **`NO-GO`** *(pending explicit owner scope approval, subset rebuild/requalification, and RC6 cleanup)* |

## 6. Closing Gate Summary

| Gate / Boundary | Current Status | Minimum Outcome Required |
| --- | --- | --- |
| **G1 — Flipper FAP (`firmware/flipper_app/`)** | `OPEN (NO-GO)` | Existing MITNC-compatible rights established (Scope A), or source + `.fap` withheld in private archive with owner scope approval (Scope B) |
| **G2 — S3 `components/sdr_rx/*` (RX + tracked `sdr_tx`)** | `OPEN (NO-GO)` | Existing MITNC-compatible rights established (Scope A), or component withheld in private archive with owner scope approval (Scope B) |
| **Historical S2 `sdr_bridge` overlay (`flipper_bridge.h`, `apply_overlay.py`)** | `ADVISORY` | Excluded from RC1 binaries; withhold in private archive under Scope B or retain GPL-3.0 notice for any combined S2 build |
| **Historical S2 Marauder fork (`ESP32Marauder/`, MIT `fe356c4`)** | `CLEAR (gitignored)` | Keep gitignored (`0` tracked files), excluded from S3 RC1 binaries, with MIT attribution preserved |
| **G3 — Mbed TLS / TF-PSA-Crypto dual license** | `READY` | `Apache-2.0` election retained in notices and SBOM |
| **G4 — File-level SPDX notices** | `OPEN (tracks G1 for FAP)` | Original Python SPDX completed (`tools/` `58/58`, `analysis/` `37/37`, `tests/` `45/46`; `0` malformed/unexpected); `50` FAP C/H files stay untagged until G1 resolves |
| **G5 — Host Python Flipper RPC decoupling** | `CLEAR` | `0/95` in-process `flipper.*` imports in `tools/` & `analysis/`; legacy uFBT `sys.path.insert` removed |
| **RC7 Overall** | **`NO-GO`** | Remains `NO-GO` and repository remains private until final public scope, history, and assets are cleared and approved by the owner |
