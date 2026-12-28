# Third-Party Notices, Licensing Analysis, and Code Provenance

**Owner decision (2026-12-28): MITNC retention; NO-GO for unresolved distribution.** Do not apply proposed GPL-conversion patches or change original license by inference. Seek sufficient permissions or documented independent/compatible implementation and qualified legal review for G1/G2/G4/G5; withhold uncleared material. The options and findings below are an audit record. Optional reference gitlinks may be replaced by pinned link-only references if useful, but neither removal nor source-only publication resolves derivation/linkage by itself. See [current release work order](docs/first_public_release.md).

**RC7 Gate Status (2026-12-28): NO-GO — Maintainer Licensing Decision Gate open (Awaiting Explicit Owner Sign-Off on Gates G1, G2, and G4).**
See [LICENSE](LICENSE), [RC7 forensic provenance dossier](docs/rc7_licensing_provenance_dossier.md), [first-public-release gates](docs/first_public_release.md), [ESP32 dependency inventory](firmware/esp32_firmware/DEPENDENCIES.md), [source-tree provenance verifier](tools/check_source_provenance.py), and the machine-readable SPDX 2.3 SBOM at [docs/sbom_rc1.spdx.json](docs/sbom_rc1.spdx.json) (generated and validated by `python tools/generate_release_sbom.py --validate`).

> **Scope disclaimer:** This document and the companion [RC7 forensic provenance dossier](docs/rc7_licensing_provenance_dossier.md) are verified technical licensing and provenance audits of the entire FlipperGotchi tracked source tree and RC1-1 (`v1.0.0-alpha.1` / `unified-rc1-1`) distribution surface. Dynamic linkage counts and lexical token similarity are technical facts, not formal legal determinations, and this audit does not automatically modify [LICENSE](LICENSE) or any source file. The repository owner must explicitly record decisions on the open legal compatibility gates below before publishing public source or binary release artifacts.

---

## 1. Root License Scope (`LicenseRef-MITNC-1.0`)

The root [LICENSE](LICENSE) (`LicenseRef-MITNC-1.0`, `Copyright (c) 2026 Haotian Hang`) is a **custom source-available license** containing an Excluded Party restriction (Section 2, "No Claude Exclusion", excluding Anthropic, PBC, its affiliates, and its models/pipelines). It is **not** the standard MIT License and is **not** an OSI-approved open-source license ([OSI Open Source Definition](https://opensource.org/osd)).

By [LICENSE](LICENSE) Section 0:
- `LicenseRef-MITNC-1.0` applies **only** to original FlipperGotchi material for which the licensor holds rights.
- Third-party SDKs, libraries, vendor references, and separately licensed files remain governed solely by their own licenses.
- `LicenseRef-MITNC-1.0` **does not authorize** distributing a combined or derivative work whose upstream license prohibits Section 2's further restriction (specifically [GNU GPL v3](https://www.gnu.org/licenses/gpl-3.0.en.html) §§5–7, 10 and [GNU AGPL v3](https://www.gnu.org/licenses/agpl-3.0.en.html) §§5–7, 10).

---

## 2. Maintainer Licensing Decision Gate (RC7 Sign-Off Required)

Every RC1-1 distribution artifact (`public_unified`, `rx_only`, `flippergotchi.fap`, and host Python tools) and the complete tracked source tree (`888` entries, verified `0` uninventoried by `python tools/check_source_provenance.py`) were forensically audited against exact linked libraries, ELF symbols, headers, git histories, and pinned read-only upstream trees. Full file-by-file and symbol-by-symbol evidence is in [docs/rc7_licensing_provenance_dossier.md](docs/rc7_licensing_provenance_dossier.md).

| Gate | Affected Scope / Artifact(s) | Legal / Technical Finding | Compatibility with `LicenseRef-MITNC-1.0` | Maintainer Decision Options | Current Status |
| --- | --- | --- | --- | --- | --- |
| **G1 — Flipper Zero FAP GPL-3.0 linkage** | `flippergotchi.fap` (`firmware/flipper_app/`, `50` C/H files) | Compiled with `ufbt 0.2.6` against Flipper Zero Firmware SDK `f7` release `1.4.3` (API `87.1`, upstream `flipperzero-firmware` pin `e459e2d`, **GPL-3.0-or-later with NO linking exception**). `arm-none-eabi-readelf` on frozen CI `52178448469` `flippergotchi.fap` (`5da073b9...`, `157,856 B`, ARM `ET_REL`) confirms `20` directly included SDK headers and **`149` named `GLOBAL UND` symbols** (`130` Furi/HAL/GUI/Storage/wrapper + `19` libc symbols via Flipper API `87.1`; `150` `UND` rows incl. null index `0`; up from `148` pre-M24) resolved in the shared address space of the GPL-3.0 firmware kernel. Under FSF GPLv3 interpretation (§§5–7, 10) and Flipper App Catalog rules, this forms a combined work subject to GPL-3.0. | **INCOMPATIBLE** — Section 2 ("No Claude Exclusion") is a prohibited "further restriction" under GPL-3.0 §§7 & 10. Root `LICENSE §0` forbids distributing an incompatible combination. | **Option A (Recommended — staging pack ready in `C:\fg\rc7_owner_decision_pack\`):** License `firmware/flipper_app/` (`firmware/flipper_app/LICENSE` + `GPL-3.0-or-later` SPDX headers on all 50 C/H files + Corresponding Source per GPL-3.0 §6) under standard `GPL-3.0-or-later`, updating root `LICENSE §0` with an explicit subdirectory carve-out while keeping `LicenseRef-MITNC-1.0` on separable non-FAP materials.<br>**Option B:** Obtain written IP counsel opinion before distributing any prebuilt `.fap` under MITNC (still ineligible for Flipper App Catalog).<br>**Option C:** Omit prebuilt `flippergotchi.fap` from public RC1 binary downloads until resolved. | **OPEN (NO-GO)** |
| **G2 — S3 `sdr_rx` & `sdr_tx` register/ROM provenance** | `public_unified`, `rx_only`, and tracked source (`components/sdr_rx/{sdr_rx.c,sdr_rx.h,sdr_tx.c,sdr_tx.h,radio_guard.ld}`) | Deep read-only verification established that **every file under `vendor/NoModem/components/esp_sdr/` is explicitly `GPL-3.0-or-later` (NOT `AGPL-3.0`)**, zero `NoModem` AGPL-3.0 LTE/srsRAN code is used or linked anywhere in `unified/`, and `vendor/esp-sdr/README.md` (`3ab3b65`, `GPL-3.0-or-later`) states *"The capture mechanism itself is not covered by copyright, only this code is. You are free to implement it independently under any license."* However, besides hardware-fact MMIO registers (`0x60033d5c`, `0x60033d64`, `0x60033d90`, `0x6001c02c`, RFPLL `0x62`/LO `0x65`) and SRAM bounds (`0x3fcb0000..0x3fce0000`), `sdr_rx.c` and `sdr_tx.c` retain non-hardware expressive touchpoints (arbitrary sentinel `0xa5a0055aU`, `cmd_parse` stub paralleling `esp-sdr`, macro/extern naming paralleling `NoModem/esp_sdr_priv.h`, and `sdr_tx.c` `k_tx_ladder[7]` remaining in tracked source even while compiled out of RC1 binaries). Token overlap (`2.12%` vs `esp-sdr`, `4.39%` vs `NoModem/esp_sdr_priv.h`) is technical fact, not legal proof of non-derivation. | **CONDITIONAL RED GATE (Bounded to `GPL-3.0-or-later`, NOT `AGPL-3.0`)** — Compatible with MITNC *only if* non-derivation is legally cleared or upstream permission is granted. If treated as derivative of `esp-sdr` / `NoModem/components/esp_sdr`, MITNC Section 2 is **INCOMPATIBLE** with `GPL-3.0-or-later`. | **Option A:** License S3 unified firmware / `components/sdr_rx/` (with Corresponding Source and explicit GPL-3.0 §1/§7 System Library notice for Espressif's Apache-2.0 precompiled SoC radio blobs; ESP-IDF open-source stack is GPL-3.0-compatible with Gate G3 Apache-2.0 elected) under **`GPL-3.0-or-later`**, retaining MITNC on separable host/docs/research.<br>**Option B:** Obtain written counsel review or upstream author confirmation + clean up Tier 3 touchpoints (`0xa5a0055aU`, `cmd_parse` stub, macro names) before shipping under MITNC.<br>**Option C:** Exclude `components/sdr_rx/` from public RC1-1 alpha while keeping private lab research. | **OPEN (NO-GO)** |
| **G3 — Mbed TLS / TF-PSA-Crypto dual license** | `public_unified`, `rx_only` (`libmbedtls.a`, `libtfpsacrypto.a`) | ESP-IDF v6.1.1 ships Mbed TLS `4.1.1` + TF-PSA-Crypto `1.1.1` dual-licensed `Apache-2.0 OR GPL-2.0-or-later`. | **COMPATIBLE** with both MITNC and `GPL-3.0-or-later` when electing `Apache-2.0` (incompatible with MITNC if `GPL-2.0-or-later` were elected). | **Action:** Formally elect `Apache-2.0` for Mbed TLS / TF-PSA-Crypto in RC1 distribution notices & SBOM (already recorded in `docs/sbom_rc1.spdx.json`). | **READY (Apache-2.0 elected)** |
| **G4 — FAP file-level SPDX headers & Marauder provenance** | `firmware/flipper_app/flippergotchi.c`, `services/*.{c,h}` (**`50` C/H files**, `17,646` lines) | Exhaustive 50-file audit complete ([dossier §3.2](docs/rc7_licensing_provenance_dossier.md#32-complete-50-file-inventory-firmwareflipper_appch--servicesch)): single-owner git lineage from initial 12-line `ufbt` template `191d84e` (2026-05-11); **`0%` overlap on all `49` `services/*.{c,h}` files** vs both `vendor/ESP32Marauder` (`d9197cf`, verified **MIT**) and `vendor/flipperzero-wifi-marauder` (`13e9318`, verified **GPL-3.0-or-later**); `0.13%` on `flippergotchi.c` (2 standard 4-line Flipper OTG enable retry loops). All **`50` C/H files** currently lack `SPDX-License-Identifier` headers. | Depends on **G1**. Adopting `GPL-3.0-or-later` under G1 Option A resolves both G1 and G4 in one step. | Apply ready-to-use `C:\fg\rc7_owner_decision_pack\proposed_fap_gpl3_spdx.patch` (`git apply --check` verified) once owner signs off on G1. | **OPEN (NO-GO)** |
| **G5 — External GPL host CLI tools & in-process Flipper RPC helpers** | Host workflows (`tools/`, `analysis/`) | `esptool 5.2.0` (`GPL-2.0-or-later`), `ufbt 0.2.6` (`GPL-3.0-or-later`), and `tshark`/Wireshark (`GPL-2.0-or-later`) are invoked strictly as external unbundled CLI processes. **Audit nuance:** `5` optional developer scripts (`tools/fgflipper.py`, `archive_flipper_data.py`, `blind_flash_v08_via_flipper.py`, `push_v08_release_to_flipper.py`, `run_flippergotchi_action.py`) add user-installed `~/.ufbt/current/scripts` to `sys.path` and execute `from flipper.storage import FlipperStorage` **in-process** (`GPL-3.0-or-later`; never bundled). | External CLI invocation is **COMPATIBLE** when unbundled. In-process Python import of GPL-3.0 `flipper.storage` carries an advisory compatibility nuance under FSF GPLv3 interpretation if distributed under MITNC. | Never bundle `esptool`, `ufbt`, `tshark`, or `flipper.*`. For the `5` Flipper-RPC helper scripts, either migrate to pure subprocess `storage.py`/direct `pyserial` CLI OR license those `5` optional helper scripts compatibly (`GPL-3.0-or-later` / `MIT`). | **CLEAR FOR EXTERNAL CLIs / ADVISORY ON 5 RPC SCRIPTS** |

---

## 3. Flipper Zero FAP (`flippergotchi.fap`) — GPL-3.0 Linkage & Corresponding Source Analysis

Because `flippergotchi.fap` is a primary RC1-1 release deliverable, its exact compilation, source history (`50` C/H files), and linkage mechanics were inspected directly against the pinned uFBT `0.2.6` / Flipper Zero `f7` release `1.4.3` SDK and the frozen CI `52178448469` binary (`5da073b9...`, `157,856 B`):

1. **Build Tool vs Target SDK Separation:**
   - **uFBT (`0.2.6`)** is licensed `GPL-3.0-or-later`. Executing uFBT as a build tool does not by itself impose GPL obligations on compiled outputs.
   - **Flipper Zero Firmware SDK (`f7` release `1.4.3`, API `87.1`, reference commit `e459e2d939db7f292d7dcfe6935b8fb2641409e3`)** is licensed **GNU GPL v3 (`GPL-3.0-or-later`)** with **no LGPL exception and no GPL linking exception**.
2. **Verified Dynamic In-Address-Space Linkage (`arm-none-eabi-readelf`):**
   - `firmware/flipper_app/` directly includes `20` Flipper SDK headers (`furi.h`, `furi_hal.h`, `furi_hal_serial.h`, `furi_hal_usb_cdc.h`, `gui/*.h`, `storage/storage.h`, `expansion/expansion.h`, etc.) and compiles with `sdk.opts` (`-nostdlib`, `application_ext.ld`, `api_symbols.csv` Version `87.1`).
   - The frozen CI `flippergotchi.fap` is a relocatable ARM32 ELF (`ET_REL`, 13 sections including `.fapmeta`) carrying **`149` named `GLOBAL UND` symbols** (`130` Furi/HAL/GUI/Storage/wrapper symbols + `19` standard C symbols resolved through Flipper firmware's API `87.1` dynamic symbol table; `150` `UND` rows counting ELF null index `0`) executed in the same address space as the GPL-3.0 Flipper firmware.
   - Although the sampled SDK headers contain pure declarations/struct definitions/macros, intimate runtime linkage over `149` Furi/HAL/GUI data structures and callbacks is widely treated under GPL-3.0 §§5–7 as creating a combined work.
3. **Corresponding Source Obligations (GPL-3.0 §6) if Distributed Under GPL-3.0:**
   - Accompany every `flippergotchi.fap` binary release (or provide a written/network-accessible offer matching the exact binary release tag) with the complete Corresponding Source of `firmware/flipper_app/` (`flippergotchi.c`, all `49` `services/*.{c,h}`, `application.fam`, `flippergotchi.png`, `images/*`), exact build instructions pinning `ufbt==0.2.6` and Flipper SDK `f7` `1.4.3` (API `87.1`), copyright notices, and a verbatim copy of the GNU General Public License v3.0.
   - Distributing `flippergotchi.fap` alone does **not** require redistributing Flipper's `full.bin` firmware image, provided users install it onto their own Flipper Zero and the exact upstream SDK source URL/version is cited.

---

## 4. Pinned Component Inventory for RC1-1 Public Distribution

All versions and commits below were verified against local `C:\fg\esp-idf` (`v6.1.1`), S3 linker maps (`unified_r2.map` for `public_unified` and `rx_only`), `~/.ufbt/current` (`f7` release `1.4.3`), and Python environment AST import audit. Machine-readable equivalent: [docs/sbom_rc1.spdx.json](docs/sbom_rc1.spdx.json).

### 4.1 ESP32-S3 Unified Firmware (`public_unified` & `rx_only`)

Both S3 profiles link against **ESP-IDF `v6.1.1`** (commit `051e4c4eb20346e043cdd47bc388fde75ff8af63`) using toolchain **`xtensa-esp-elf` `esp-15.2.0_20251204`** (`81` `build_components`, `75` linked `.a` archives verified in `unified_r2.map`). Every linked ESP-IDF component is permissively licensed (or covered by GCC Runtime Library Exception 3.1). Note: Espressif's four precompiled SoC radio library sets below are distributed under `Apache-2.0` in binary `.a` form without C source (see [dossier §2.5](docs/rc7_licensing_provenance_dossier.md#25-agpl-30-vs-gpl-30-or-later-risk-boundary--esp-idf-compatibility) for the GPL-3.0 §1/§7 nuance if Gate G2 elects Option A).

| Component / Archive(s) | Pinned Version / Commit | License (SPDX) | Copyright / Supplier | Role & Redistribution Requirement |
| --- | --- | --- | --- | --- |
| **ESP-IDF Core** (`esp_driver_*`, `esp_hw_support`, `esp_system`, `esp_event`, `esp_timer`, `esp_netif`, `nvs_flash`, `bootloader_support`, `spi_flash`, `soc`, `hal`, `log`, `vfs`, etc.) | `v6.1.1` (`051e4c4e`) | `Apache-2.0` | Espressif Systems (Shanghai) CO LTD | Core S3 framework. Include Apache-2.0 license text & copyright notice in binary distribution (§4). |
| **Apache Mynewt NimBLE** (`libbt.a`) | `1.6.0` (`544bb668`) | `Apache-2.0` | The Apache Software Foundation; Espressif Systems | BLE 5.0 host stack (Observer-only in `rx_only`; full GATT/Security in `public_unified`). Include Apache-2.0 notice. |
| **lwIP** (`components/lwip`) | `2.2.0` (`c6f2f878`) | `BSD-3-Clause` | Swedish Institute of Computer Science; lwIP Project | TCP/IP stack in `build_components` (used for RC1-1 SoftAP/STA local lab sockets). Retain BSD-3 copyright & disclaimer. |
| **Mbed TLS** (`libmbedtls.a`) | `4.1.1` (`ce3f3485`) | `Apache-2.0` (elected from `Apache-2.0 OR GPL-2.0-or-later`) | The Mbed TLS Contributors / Trusted Firmware | Crypto/TLS primitives. **Apache-2.0 elected**; include Apache-2.0 text & copyright notice. |
| **TF-PSA-Crypto** (`libtfpsacrypto.a`) | `1.1.1` | `Apache-2.0` (elected from `Apache-2.0 OR GPL-2.0-or-later`) | The Mbed TLS Contributors / Trusted Firmware | PSA Crypto backend inside Mbed TLS 4.1.1. **Apache-2.0 elected**. |
| **FreeRTOS-Kernel** (`libfreertos.a`) | `10.5.1` | `MIT` | Amazon.com, Inc. or its affiliates; Espressif | Dual-core SMP RTOS kernel. Retain MIT license notice. |
| **wpa_supplicant** (`libwpa_supplicant.a`) | `2.10` | `BSD-3-Clause` | Jouni Malinen and contributors (BSD-only since 2012) | WPA/WPA2/802.11 auth support. Retain BSD-3 copyright & disclaimer. |
| **picolibc** (`libc.a`, `libesp_libc.a`) | `1.8.10` | `BSD-3-Clause` | Keith Packard; The Newlib Project | **Active C standard library** (`CONFIG_LIBC_PICOLIBC=y` in RC1 `sdkconfig`). Retain BSD-3/COPYING.picolibc notice. |
| **newlib** (`esp_libc`, inactive option) | `4.5.0` | `BSD-3-Clause` | Red Hat Incorporated and contributors | Alternative libc in ESP-IDF (`CONFIG_LIBC_NEWLIB`; **inactive** in default RC1 builds). |
| **TLSF Heap Allocator** (`libheap.a`) | `2867f688` | `BSD-3-Clause` | Matthew Conte | Dynamic heap allocator. Retain BSD-3 copyright & disclaimer. |
| **ESP32-S3 Wi-Fi Precompiled Libs** (`libcore.a`, `libespnow.a`, `libmesh.a`, `libnet80211.a`, `libpp.a`, `libsmartconfig.a`, `libwapi.a`) | `ec08f0ce` | `Apache-2.0` (precompiled `.a`) | Espressif Systems (Shanghai) CO LTD | Precompiled S3 Wi-Fi MAC/ESP-NOW archives (`components/esp_wifi/lib/LICENSE`). Include Apache-2.0 notice. |
| **ESP32-S3 PHY Precompiled Libs** (`libphy.a`, `libbtbb.a`, `libbttestmode.a`, `librftest.a`) | `20f1db05` | `Apache-2.0` (precompiled `.a`) | Espressif Systems (Shanghai) CO LTD | Precompiled S3 PHY/RF/rftest archives (`components/esp_phy/lib/LICENSE`). Include Apache-2.0 notice. |
| **ESP32-S3 Coex Precompiled Lib** (`libcoexist.a`) | `c758e7b5` | `Apache-2.0` (precompiled `.a`) | Espressif Systems (Shanghai) CO LTD | Precompiled Wi-Fi/BLE coexistence archive (`components/esp_coex/lib/LICENSE`). Include Apache-2.0 notice. |
| **ESP32-S3 BT Controller Precompiled Lib** (`libbtdm_app.a`) | `0a08c4b3` | `Apache-2.0` (precompiled `.a`) | Espressif Systems (Shanghai) CO LTD | Precompiled BLE link-layer controller (`components/bt/controller/lib_esp32c3_family/LICENSE`). Include Apache-2.0 notice. |
| **ESP-ROM Headers** (`libesp_rom.a`) | `v6.1.1` (`051e4c4e`) | `Apache-2.0` | Espressif Systems (Shanghai) CO LTD | Headers & linker tables for on-chip ESP32-S3 mask ROM. |
| **Xtensa HAL** (`libxt_hal.a`, `libxtensa.a`) | `v6.1.1` (`051e4c4e`) | `MIT AND Apache-2.0` | Cadence Design Systems, Inc.; Espressif Systems | Xtensa LX7 architecture HAL. Retain Cadence MIT & Espressif Apache-2.0 notices. |
| **Xtensa GCC Runtime** (`libgcc.a`) | `esp-15.2.0_20251204` | `GPL-3.0-or-later WITH GCC-exception-3.1` | Free Software Foundation, Inc. | Compiler runtime library; GCC Runtime Library Exception 3.1 explicitly permits linking into non-GPL firmware. |
| **micro-ecc** (bootloader subproject, optional) | `v1.1` (`24c60e24`) | `BSD-2-Clause` | Kenneth MacKay | Bootloader ECDSA library (linked only if secure boot / ECDSA enabled). |

### 4.2 Flipper Zero Application (`flippergotchi.fap` Release Profile)

| Component | Pinned Version / Commit | License (SPDX) | Supplier | Linkage & Redistribution Notes |
| --- | --- | --- | --- | --- |
| **Flipper Zero Firmware SDK** (`f7` release) | `1.4.3` (API `87.1`; ref `e459e2d`) | `GPL-3.0-or-later` | Flipper Devices Inc. | **Dynamic in-address-space link** (`149` named `GLOBAL UND` symbols). **Triggers Decision Gate G1** above. |
| **uFBT** (Micro Flipper Build Tool) | `0.2.6` | `GPL-3.0-or-later` | Flipper Devices Inc. | Build tool only (`BUILD_TOOL_OF`); not linked into `.fap`. |

### 4.3 Host Python Tools, Analysis, and Tests (`tools/`, `analysis/`, `tests/`)

| Package | Version | License (SPDX) | Scope / Usage | Bundled in RC1 Release? |
| --- | --- | --- | --- | --- |
| **Python** | `3.13` (CI) / `3.13.3` (local) | `PSF-2.0` | Required host interpreter; core analyzers & unit tests use stdlib only. | No (user-installed) |
| **pyserial** | `3.5` | `BSD-3-Clause` | Required for live serial/USB-CDC tools (`run_flippergotchi_action.py`, `listen_flippergotchi_stream.py`, `flash_s3_via_flipper.py`, etc.). | No (`pip install`) |
| **esptool** | `5.2.0` | `GPL-2.0-or-later` | External standalone CLI flashing tool invoked as a separate process. | **NO — never bundle** |
| **PyYAML** | `6.0.3` | `MIT` | Optional YAML utility. | No |
| **bleak** | `0.22+` / `3.1.0` | `MIT` | Optional BLE GATT Central peer test driver (`tools/ble_gatt_peer_test.py`). | No |
| **winrt** (optional) | Windows optional | `MIT` | Optional Windows BLE pairing helper inside `tools/ble_gatt_peer_test.py`. | No |
| **cryptography** | `48.0.0` | `Apache-2.0 OR BSD-3-Clause` | Optional benchmark tool (`analysis/bench_pmk.py`). | No |
| **passlib** | `1.7.4` | `BSD-3-Clause` | Optional benchmark tool (`analysis/bench_pmk.py`). | No |
| **pycryptodome** | optional | `BSD-2-Clause` | Optional benchmark tool (`analysis/bench_pmk.py`). | No |
| **pyshark** | `0.6+` | `MIT` | Optional PCAP inspector (`analysis/inspect_wireshark.py`); calls external `tshark` (`GPL-2.0-or-later`). | No |
| **Flipper `storage.py` / `flipper.storage` helper** | from uFBT `1.4.3` | `GPL-3.0-or-later` | Imported in-process by 5 optional developer scripts (`tools/fgflipper.py`, `archive_flipper_data.py`, `blind_flash_v08_via_flipper.py`, `push_v08_release_to_flipper.py`, `run_flippergotchi_action.py`) from user-installed uFBT (see Gate G5 advisory). | **NO — never bundle** |

---

## 5. Whole-Source-Tree Provenance Audit (Clean-Room vs Referenced vs Legacy/Excluded)

Verified continuously across all `888` tracked entries by `python tools/check_source_provenance.py` (`0` uninventoried files, `0` unexpected SPDX headers). Full directory table in [docs/rc7_licensing_provenance_dossier.md](docs/rc7_licensing_provenance_dossier.md#4-whole-source-tree-clearance-audit-all-tracked-directories):

| Area / Component | Exact Tracked Scope | Provenance Classification | License Gate / Notes |
| --- | --- | --- | --- |
| **S3 Core Runtime & Radio Arbiter** | `unified/main/app_main.c`, `components/{radio_hal,radio_kernel,observation,dsp,safety}/*`, `partitions.csv`, `sdkconfig.*`, `no_tx.cmake` | **Original FlipperGotchi (clean-room)** | Uses public ESP-IDF v6.1.1 APIs; C/H files carry `SPDX-License-Identifier: LicenseRef-MITNC-1.0`. |
| **S3 Wi-Fi, BLE & Flipper Compat** | `components/{wifi_rx,ble_rx,flipper_compat}/*` | **Original FlipperGotchi (public IDF APIs)** | `wifi_rx.c` includes original `0x6001cd0c` CSI ramp fix (`d04d943f`); `flipper_compat` implements Marauder-compatible UART command strings (protocol compatibility, `0%` Marauder source copied). |
| **S3 Cellular Sync & MIB DSP** | `components/{cell_abi,cell_pss,nr_sync}/*` | **Clean-room 3GPP spec implementation** | Implements published 3GPP TS 36.211/36.212 & TS 38.211/38.212 formulas verified by Python vectors. Zero `NoModem` AGPL-3.0 or `newmodem` code linked or copied. Not a core RC1 alpha promise; separate patent/standards considerations apply to cellular specs. |
| **S3 SDR RX Adapter** | `components/sdr_rx/{sdr_rx.c,include/sdr_rx.h,radio_guard.ld,CMakeLists.txt}` | **Referenced hardware findings (RED GATE)** | Acknowledges undocumented S3 register addresses, SRAM bank bounds, and ROM/`librftest.a` externs from `ESPARGOS/esp-sdr` (`GPL-3.0-or-later`) and `NoModem/components/esp_sdr` (`GPL-3.0-or-later`, NOT AGPL-3.0), plus Tier 3 expressive touchpoints (`0xa5a0055aU`, `cmd_parse` stub, macro/extern naming). **Requires Gate G2 resolution.** |
| **S3 SDR DAC TX Adapter** | `components/sdr_rx/{sdr_tx.c,include/sdr_tx.h}` | **EXCLUDED from RC1 public binaries; PRESENT in tracked source** | TX path compile-time disabled (`FG_LAB_SDR_TX_ENABLE=n`) and symbol-checked absent (`0` SDR TX symbols) by `no_tx.cmake` in both `public_unified` and `rx_only`. Source file remains in tracked tree and references `0x60033d64U` & `k_tx_ladder[7]` — covered by **Gate G2**. |
| **Flipper Zero FAP** | `firmware/flipper_app/` (`flippergotchi.c`, `49` `services/*.{c,h}`, `application.fam`, `flippergotchi.png`, `README.md`, `images/.gitkeep`) | **Original app (`50` C/H files) dynamically linked to GPL-3.0 SDK** | Single-owner history from `191d84e`; `0%` overlap on all `49` `services/*.{c,h}`; `149` named `GLOBAL UND` symbols resolve against GPL-3.0 Flipper firmware (`1.4.3`, API `87.1`). **Requires Gate G1 & G4 resolution.** |
| **S2 ESP-SDR Bridge Overlay** | `firmware/esp32_firmware/sdr_bridge/{flipper_bridge.h,apply_overlay.py,sdkconfig.defaults.flipper}` | **GPL-3.0 overlay — EXCLUDED from RC1 binaries** | `flipper_bridge.h` is `#include`d directly into GPL-3.0 `vendor/esp-sdr` `receiver.c` and calls upstream static internals. Excluded from RC1 binaries; any combined bridge image must follow `GPL-3.0-or-later` (advisory for public source tree). |
| **Legacy S2 Marauder Fork** | `firmware/esp32_firmware/ESP32Marauder/` (gitignored, pin `fe356c4`) | **EXCLUDED from RC1 public distribution** | MIT-licensed upstream fork; historical S2 backend only, not part of S3 RC1 release. |
| **Legacy Diagnostic Sketches** | `firmware/esp32_firmware/{rf_benchmark,uart_stress}/`, `firmware/{usb_cdc_probe,usb_csi_probe}/` | **Original FlipperGotchi — EXCLUDED from RC1 binaries** | Historical benchmark/stress Arduino sketches (`LicenseRef-MITNC-1.0`); not packaged into RC1-1 bundles. |
| **Host Tools, Analysis, Tests, Docs, Examples, Experiments, Learning, Pentest, CI, Root** | `tools/`, `analysis/`, `tests/`, `docs/`, `examples/`, `experiments/`, `learning/`, `pentest/`, `.github/`, `.workbuddy-ai/`, root files | **Original FlipperGotchi (`LicenseRef-MITNC-1.0`)** | 100% original work (`5` optional `tools/` scripts carry Gate G5 advisory for in-process `flipper.storage` import; `1` minor trailing period typo in `tools/package_rc1_release.py` line 4 SPDX tag). |

---

## 6. Verified Optional Vendor Gitlinks (Uninitialized in Public CI & RC1 Builds)

The nine peer gitlinks under `vendor/` are optional developer study references — **all nine stay uninitialized in clean CI and RC1-1 builds** (see [vendor/README.md](vendor/README.md)). A gitlink pin records provenance for reproducible research; it is **not** a build linkage or license grant.

| Project | Pinned Commit & Upstream License | Role in FlipperGotchi / Disposition |
| --- | --- | --- |
| Flipper Zero firmware | [e459e2d — GNU GPL v3](https://github.com/flipperdevices/flipperzero-firmware/blob/e459e2d939db7f292d7dcfe6935b8fb2641409e3/LICENSE) | Hardware API & FAP SDK reference (see Gate G1; RC1-1 builds against pinned uFBT `1.4.3` / API `87.1`). |
| Unleashed firmware | [a96dd64 — GNU GPL v3](https://github.com/DarkFlippers/unleashed-firmware/blob/a96dd64d3520d7643b58e633ab7a99758938c371/LICENSE) | Reference only; not an alpha backend. |
| ESP32 Marauder | [d9197cf — MIT](https://github.com/justcallmekoko/ESP32Marauder/blob/d9197cf063cede379104ca8673c2d952d66575a3/LICENSE) | Historical S2 baseline and UART command behavior reference; verified MIT (`Copyright (c) 2020 Just Call Me Koko`); not linked into S3 unified; `0%` overlap with FAP. |
| Flipper Wi-Fi Marauder | [13e9318 — GNU GPL v3](https://github.com/0xchocolate/flipperzero-wifi-marauder/blob/13e93181f0d515fcb858cdec555cedc5364c45ea/LICENSE) | Historical UI/workflow reference; `0%` overlap on all `49` FAP `services/*.{c,h}`; see Gate G4. |
| Blackmagic ESP32-S2 | [9447ee9 — GNU GPL v3](https://github.com/flipperdevices/blackmagic-esp32-s2/blob/9447ee92605c7373d93fe710f6f7e5cc37a7862d/LICENSE) | Independent reference; not in unified build. |
| FZEasyMarauderFlash | [86bf39b — GNU GPL v3](https://github.com/SkeletonMan03/FZEasyMarauderFlash/blob/86bf39bcdfd612907cb49b9d1077b5d9eb102328/LICENSE) | Legacy flashing reference; not bundled. |
| ESP-SDR | [3ab3b65 — GNU GPL v3](https://github.com/ESPARGOS/esp-sdr/blob/3ab3b65bb62f2d9427ee33c2c3b627427e729294/LICENSE) | Hardware register/ROM findings acknowledged in `sdr_rx.c` (`README.md` disclaims copyright over capture mechanism); see Gate G2. |
| NoModem | [c47d28d — GNU AGPL v3](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/LICENSE) (`components/esp_sdr/*` explicitly `GPL-3.0-or-later`) | LTE UE reference (NOT linked, `0%` AGPL code used); `components/esp_sdr` (`GPL-3.0-or-later`) register/ROM findings acknowledged in `sdr_rx.c`/`sdr_tx.h`; see Gate G2. |
| newmodem / nrwave (HeroesLament) | [68d3b53 — MIT](https://github.com/HeroesLament/newmodem/blob/68d3b533c653906fca58b8353e505f27dad5e092/LICENSE-MIT) OR [Apache-2.0](https://github.com/HeroesLament/newmodem/blob/68d3b533c653906fca58b8353e505f27dad5e092/LICENSE-APACHE) | 5G NR research reference; no Rust `nrwave` code linked in RC1-1. |
| Owned ESP32Marauder fork (gitignored) | [fe356c4 — MIT](https://github.com/haotianh9/ESP32Marauder/blob/fe356c4c6115899ed87237344189cdb742188dbc/LICENSE) | Legacy S2 build dependency; excluded from S3 RC1-1. |

Other study projects listed in [roadmap §8.13](docs/sdr_lte_integration_plan.md#813-upstream-project-roles-provenance-and-labreference-architecture-2026-12-23) (ChipCell, BirriaSDR, GNSS-SDR, OpenRTX, OpenTitan) are link-only references with zero code or binary linkage.

---

## 7. Targeted Source Similarity Screening (Refreshed 2026-12-28)

Read-only lexical token screening (24-token overlapping windows, C comments/whitespace stripped) across **all** `sdr_rx/*` files, all other `unified/` components, and all `50` `firmware/flipper_app/` C/H files against pinned upstream trees (full details & `k=12` results in [docs/rc7_licensing_provenance_dossier.md](docs/rc7_licensing_provenance_dossier.md)):

| Our File | Upstream File (Upstream File License) | Matching 24-Token Windows | Longest Exact Token Sequence | Our File Coverage |
| --- | --- | ---: | ---: | ---: |
| `sdr_rx.c` (2,165 tokens) | [ESP-SDR S3 receiver](https://github.com/ESPARGOS/esp-sdr/blob/3ab3b65bb62f2d9427ee33c2c3b627427e729294/main/targets/esp32s3/receiver.c) (`GPL-3.0-or-later`) | 23 | 46 (`cmd_parse` stub) | 2.12% |
| `sdr_rx.c` (2,165 tokens) | [NoModem esp_sdr_priv.h](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/components/esp_sdr/src/esp_sdr_priv.h) (`GPL-3.0-or-later`) | 26 | 36 (`extern` block) | 4.39% |
| `sdr_rx.c` (2,165 tokens) | [NoModem esp_sdr.c](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/components/esp_sdr/src/esp_sdr.c) / [esp_sdr_rx.c](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/components/esp_sdr/src/esp_sdr_rx.c) (`GPL-3.0-or-later`) | 0 | 0 | 0.00% |
| `sdr_rx.h` (372 tokens) | [NoModem esp_sdr_rx.h](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/components/esp_sdr/include/esp_sdr/esp_sdr_rx.h) (`GPL-3.0-or-later`) | 8 | 28 (10-bit IQ shift + `extern "C"`) | 14.52% |
| `sdr_tx.c` (4,814 tokens) | [NoModem esp_sdr_priv.h](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/components/esp_sdr/src/esp_sdr_priv.h) (`GPL-3.0-or-later`) | 15 | 36 (`extern` block) | 1.27% |
| `sdr_tx.c` (4,814 tokens) | [NoModem esp_sdr_tx.c](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/components/esp_sdr/src/esp_sdr_tx.c) (`GPL-3.0-or-later`) | 0 | 0 | 0.00% |
| `flippergotchi.c` (45,478 tokens) | [Marauder main app](https://github.com/0xchocolate/flipperzero-wifi-marauder/blob/13e93181f0d515fcb858cdec555cedc5364c45ea/wifi_marauder_app.c) (`GPL-3.0-or-later`) | 11 | 30 (2 OTG retry loops) | 0.13% |
| All `49` FAP `services/*.{c,h}` | All `flipperzero-wifi-marauder` (`GPL-3.0-or-later`) & `ESP32Marauder` (`MIT`) | 0 | 0 | 0.00% |

*Caveat:* Lexical overlap screening highlights verbatim extern/register declarations and misses rewritten/renamed code. It does **not** close Gate G1 or Gate G2 on its own.

---

## 8. Redistribution Obligations Checklist (Before RC9 Publish)

Before publishing any RC1-1 GitHub pre-release asset or flipping the repository public:

1. **Resolve Gates G1, G2, and G4** in Section 2 (using `C:\fg\rc7_owner_decision_pack\` if selecting recommended Option A paths) and record explicit maintainer sign-off in [docs/first_public_release.md](docs/first_public_release.md).
2. **Resolve whole-source-tree advisories** (`5` in-process `flipper.storage` helper scripts in `tools/`, `firmware/esp32_firmware/sdr_bridge/flipper_bridge.h` GPL-3.0 overlay boundary, and trailing period in `tools/package_rc1_release.py` SPDX line).
3. **Bundle required notices inside every S3 firmware ZIP**:
   - `LICENSE` (applicable license for the artifact), `THIRD_PARTY_NOTICES.md`, `docs/sbom_rc1.spdx.json`.
   - Verbatim `Apache-2.0` license text and copyright notices (covering ESP-IDF v6.1.1, NimBLE, Mbed TLS/TF-PSA-Crypto elected under Apache-2.0, `esp32-wifi-lib`, `esp-phy-lib`, `esp-coex-lib`, `esp32c3-bt-lib`, `esp_rom`, Xtensa wrappers).
   - Verbatim `MIT` notices (FreeRTOS-Kernel 10.5.1, Cadence Xtensa HAL) and `BSD-3-Clause` / `BSD-2-Clause` copyright & disclaimer notices (lwIP 2.2.0, wpa_supplicant 2.10, picolibc 1.8.10, TLSF, micro-ecc).
   - If Gate G2 elects `GPL-3.0-or-later` for S3 firmware: include full GNU GPL v3 text, exact Corresponding Source archive/tag pointer, and explicit GPL-3.0 §1/§7 notice for Espressif's Apache-2.0 precompiled SoC radio archives.
4. **Bundle required notices for `flippergotchi.fap`** (if Gate G1 elects `GPL-3.0-or-later`):
   - Verbatim GNU GPL v3 license text, copyright notices, and Corresponding Source offer/tag pointer (`firmware/flipper_app/` + `ufbt==0.2.6` + Flipper SDK `f7` `1.4.3` build steps).
5. **Regenerate and validate the SBOM and whole-tree provenance check** on the frozen RC commit:
   ```powershell
   python tools/generate_release_sbom.py --out docs/sbom_rc1.spdx.json
   python tools/generate_release_sbom.py --validate --out docs/sbom_rc1.spdx.json
   python tools/check_source_provenance.py --fail-on-open-gates
   ```
6. **Keep external GPL CLI tools unbundled**: never package `esptool`, `ufbt`, `tshark`, or Flipper SDK `storage.py`/`flipper.*` inside FlipperGotchi release zips.
