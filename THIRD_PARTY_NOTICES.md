# Third-Party Notices, Licensing Analysis, and Code Provenance

**RC7 Gate Status (2026-12-27): NO-GO — Maintainer Licensing Decision Gate open.**
See [LICENSE](LICENSE), [first-public-release gates](docs/first_public_release.md), [ESP32 dependency inventory](firmware/esp32_firmware/DEPENDENCIES.md), and the machine-readable SPDX 2.3 SBOM at [docs/sbom_rc1.spdx.json](docs/sbom_rc1.spdx.json) (generated and validated by `python tools/generate_release_sbom.py --validate`).

> **Scope disclaimer:** This document is a verified technical licensing and provenance audit of the RC1-1 (`v1.0.0-alpha.1` / `unified-rc1-1`) distribution surface. It is not formal legal advice and does not automatically modify [LICENSE](LICENSE). The repository owner must explicitly record decisions on the open legal compatibility gates below before publishing binary release artifacts.

---

## 1. Root License Scope (`LicenseRef-MITNC-1.0`)

The root [LICENSE](LICENSE) (`LicenseRef-MITNC-1.0`, `Copyright (c) 2026 Haotian Hang`) is a **custom source-available license** containing an Excluded Party restriction (Section 2, "No Claude Exclusion", excluding Anthropic, PBC, its affiliates, and its models/pipelines). It is **not** the standard MIT License and is **not** an OSI-approved open-source license ([OSI Open Source Definition](https://opensource.org/osd)).

By [LICENSE](LICENSE) Section 0:
- `LicenseRef-MITNC-1.0` applies **only** to original FlipperGotchi material for which the licensor holds rights.
- Third-party SDKs, libraries, vendor references, and separately licensed files remain governed solely by their own licenses.
- `LicenseRef-MITNC-1.0` **does not authorize** distributing a combined or derivative work whose upstream license prohibits Section 2's further restriction (specifically [GNU GPL v3](https://www.gnu.org/licenses/gpl-3.0.en.html) §§5–7, 10 and [GNU AGPL v3](https://www.gnu.org/licenses/agpl-3.0.en.html) §§5–7, 10).

---

## 2. Maintainer Licensing Decision Gate (RC7 Sign-Off Required)

Every RC1-1 distribution artifact (`public_unified`, `rx_only`, `flippergotchi.fap`, and host Python tools) was audited against its exact linked libraries, headers, and upstream provenance. The table below identifies every compatibility issue requiring explicit owner sign-off:

| Gate | Affected RC1-1 Artifact(s) | Legal / Technical Finding | Compatibility with `LicenseRef-MITNC-1.0` | Maintainer Decision Options | Current Status |
| --- | --- | --- | --- | --- | --- |
| **G1 — Flipper Zero FAP GPL-3.0 linkage** | `flippergotchi.fap` (`firmware/flipper_app/`) | Compiled with `ufbt 0.2.6` against Flipper Zero Firmware SDK `f7` release `1.4.3` (API `87.1`, upstream `flipperzero-firmware` pin `e459e2d`, **GPL-3.0-or-later with NO linking exception**). ELF inspection (`arm-none-eabi-readelf`) confirms `flippergotchi.fap` is an ARM `ET_REL` binary dynamically resolving **148 undefined Furi/HAL/GUI/Storage symbols** in the same address space as the GPL-3.0 firmware kernel. Under FSF GPLv3 interpretation (§§5–7, 10) and Flipper Devices App Catalog rules, this forms a combined work subject to GPL-3.0. | **INCOMPATIBLE** — Section 2 ("No Claude Exclusion") is a prohibited "further restriction" under GPL-3.0 §§7 & 10. Root `LICENSE §0` forbids distributing an incompatible combination. | **Option A (Recommended):** Dual-structure the repo by licensing `firmware/flipper_app/` (and distributed `flippergotchi.fap` binaries + Corresponding Source per GPL-3.0 §6) under standard `GPL-3.0-or-later` (`firmware/flipper_app/LICENSE`), keeping `LicenseRef-MITNC-1.0` on separable non-FAP materials (host tools, research prose, docs, datasets).<br>**Option B:** Obtain written IP counsel opinion before distributing any prebuilt `.fap` under MITNC (still ineligible for Flipper official App Catalog).<br>**Option C:** Omit prebuilt `flippergotchi.fap` from public RC1 binary downloads until resolved. | **OPEN (NO-GO)** |
| **G2 — S3 `sdr_rx` register/ROM provenance** | `public_unified`, `rx_only` (`components/sdr_rx/sdr_rx.c`, `sdr_rx.h`, `radio_guard.ld`) | `sdr_rx.c` uses undocumented ESP32-S3 MAC dump registers (`0x60033d5c`, `0x60033d90`, `0x6001c02c`, RFPLL/LO I2C `0x62`/`0x65`), fixed dump-bank SRAM guard bounds (`0x3fcb0000..0x3fce0000`), and ROM/`librftest.a` externs acknowledged as hardware findings from **ESPARGOS/esp-sdr** (`3ab3b65`, **GPL-3.0-or-later**) and **NoModem** (`c47d28d`, **AGPL-3.0-or-later**). Lexical screening found `2.12%` overlap vs `esp-sdr/receiver.c` and `4.70%` vs `NoModem/esp_sdr_priv.h` (mostly extern prototypes/constants). Because author had access to upstream code, automated token screening is not legal proof of clean-room non-derivation. | **CONDITIONAL RED GATE** — Compatible *only if* confirmed non-derivative (functional hardware facts only) or permission granted. If deemed derivative of `esp-sdr` (GPL-3.0) or `NoModem` (AGPL-3.0), MITNC Section 2 is **INCOMPATIBLE**. | **Option A:** Obtain written provenance/counsel sign-off or upstream author permission confirming non-derivation.<br>**Option B:** Release the S3 unified firmware binary + corresponding source under `GPL-3.0-or-later` (if `esp-sdr`-derived only) or `AGPL-3.0-or-later` (if `NoModem`-derived), retaining MITNC on separable host/docs/research.<br>**Option C:** Exclude `sdr_rx` from public RC1 S3 images until cleared. | **OPEN (NO-GO)** |
| **G3 — Mbed TLS / TF-PSA-Crypto dual license** | `public_unified`, `rx_only` (`libmbedtls.a`, `libtfpsacrypto.a`) | ESP-IDF v6.1.1 ships Mbed TLS `4.1.1` + TF-PSA-Crypto `1.1.1` dual-licensed `Apache-2.0 OR GPL-2.0-or-later`. | **COMPATIBLE** when electing `Apache-2.0` (incompatible if `GPL-2.0-or-later` were elected). | **Action:** Formally elect `Apache-2.0` for Mbed TLS / TF-PSA-Crypto in RC1 distribution notices & SBOM (already recorded in `docs/sbom_rc1.spdx.json`). | **READY (Apache-2.0 elected)** |
| **G4 — FAP file-level SPDX headers & Marauder trace** | `firmware/flipper_app/flippergotchi.c`, `services/*.{c,h}` | All 41 C/H files under `firmware/flipper_app/` currently have **no** `SPDX-License-Identifier` header; `application.fam` notes historical Marauder workflow inspiration (`flipperzero-wifi-marauder`, GPL-3.0). Prior screening showed `0.15%` overlap on `flippergotchi.c` and `0%` on `uart_link.c`, but `services/*.c` history has not been exhaustively audited. | Depends on **G1**. If `firmware/flipper_app/` adopts `GPL-3.0-or-later` under G1 Option A, GPL-3.0 Marauder compatibility is also resolved (while preserving any applicable copyright notices). | Audit `services/*.c` history and add explicit `SPDX-License-Identifier` headers matching the owner's G1 decision. | **OPEN** |
| **G5 — External GPL host CLI tools** | Host workflows (`tools/`, `analysis/`) | `esptool 5.2.0` (`GPL-2.0-or-later`), `ufbt 0.2.6` (`GPL-3.0-or-later`), `tshark`/Wireshark (`GPL-2.0-or-later`), and Flipper SDK `storage.py` (`GPL-3.0-or-later`) are invoked as external CLI tools or optional developer scripts. | **COMPATIBLE** as long as they are **never bundled** into `LicenseRef-MITNC-1.0` archives and are invoked strictly as separate user-installed processes. | Keep unbundled; document user installation via `pip` / OS packages in `docs/quickstart.md`. | **CLEAR (unbundled)** |

---

## 3. Flipper Zero FAP (`flippergotchi.fap`) — GPL-3.0 Linkage & Corresponding Source Analysis

Because `flippergotchi.fap` is a primary RC1-1 release deliverable, its exact compilation and linkage mechanics were inspected directly against the pinned uFBT `0.2.6` / Flipper Zero `f7` release `1.4.3` SDK:

1. **Build Tool vs Target SDK Separation:**
   - **uFBT (`0.2.6`)** is licensed `GPL-3.0-or-later`. Executing uFBT as a build tool does not by itself impose GPL obligations on compiled outputs.
   - **Flipper Zero Firmware SDK (`f7` release `1.4.3`, API `87.1`, reference commit `e459e2d939db7f292d7dcfe6935b8fb2641409e3`)** is licensed **GNU GPL v3 (`GPL-3.0-or-later`)** with **no LGPL exception and no GPL linking exception**.
2. **Verified Dynamic In-Address-Space Linkage (`arm-none-eabi-readelf`):**
   - `firmware/flipper_app/` includes 27 SDK headers (`furi.h`, `furi_hal.h`, `furi_hal_serial.h`, `furi_hal_usb_cdc.h`, `gui/*.h`, `storage/storage.h`, `expansion/expansion.h`, etc.) and compiles with `sdk.opts` (`-nostdlib`, `application_ext.ld`, `api_symbols.csv` Version `87.1`).
   - The resulting `flippergotchi.fap` is a relocatable ARM32 ELF (`ET_REL`, 16 sections including `.fapmeta`) carrying **148 undefined (`UND`) symbols** (`furi_thread_alloc_ex`, `furi_hal_serial_tx`, `furi_hal_power_enable_otg`, `gui_add_view_port`, `storage_file_open`, `canvas_draw_str`, `expansion_disable`, etc.) resolved at runtime directly into the GPL-3.0 Flipper firmware's shared address space via the firmware's dynamic symbol table.
   - Although the sampled SDK headers contain zero `static inline` function bodies (pure declarations/struct definitions/macros), intimate runtime linkage over 148 Furi/HAL/GUI data structures and callbacks is widely treated under GPL-3.0 §§5–7 as creating a combined work.
3. **Corresponding Source Obligations (GPL-3.0 §6) if Distributed Under GPL-3.0:**
   - Accompany every `flippergotchi.fap` binary release (or provide a written/network-accessible offer matching the exact binary release tag) with the complete Corresponding Source of `firmware/flipper_app/` (`flippergotchi.c`, `services/*.{c,h}`, `application.fam`, `flippergotchi.png`, `images/*`), exact build instructions pinning `ufbt==0.2.6` and Flipper SDK `f7` `1.4.3` (API `87.1`), copyright notices, and a verbatim copy of the GNU General Public License v3.0.
   - Distributing `flippergotchi.fap` alone does **not** require redistributing Flipper's `full.bin` firmware image, provided users install it onto their own Flipper Zero and the exact upstream SDK source URL/version is cited.

---

## 4. Pinned Component Inventory for RC1-1 Public Distribution

All versions and commits below were verified against local `C:\fg\esp-idf` (`v6.1.1`), S3 linker maps (`unified_r2.map` for `public_unified` and `rx_only`), `~/.ufbt/current` (`f7` release `1.4.3`), and Python environment imports. Machine-readable equivalent: [docs/sbom_rc1.spdx.json](docs/sbom_rc1.spdx.json).

### 4.1 ESP32-S3 Unified Firmware (`public_unified` & `rx_only`)

Both S3 profiles link against **ESP-IDF `v6.1.1`** (commit `051e4c4eb20346e043cdd47bc388fde75ff8af63`) using toolchain **`xtensa-esp-elf` `esp-15.2.0_20251204`** (`81` `build_components`, `75` linked `.a` archives verified in `unified_r2.map`). Every linked ESP-IDF component is permissively licensed (or covered by GCC Runtime Library Exception 3.1):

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
| **ESP32-S3 Wi-Fi Precompiled Libs** (`libcore.a`, `libespnow.a`, `libmesh.a`, `libnet80211.a`, `libpp.a`, `libsmartconfig.a`, `libwapi.a`) | `ec08f0ce` | `Apache-2.0` | Espressif Systems (Shanghai) CO LTD | Precompiled S3 Wi-Fi MAC/ESP-NOW archives (`components/esp_wifi/lib/LICENSE`). Include Apache-2.0 notice. |
| **ESP32-S3 PHY Precompiled Libs** (`libphy.a`, `libbtbb.a`, `libbttestmode.a`, `librftest.a`) | `20f1db05` | `Apache-2.0` | Espressif Systems (Shanghai) CO LTD | Precompiled S3 PHY/RF/rftest archives (`components/esp_phy/lib/LICENSE`). Include Apache-2.0 notice. |
| **ESP32-S3 Coex Precompiled Lib** (`libcoexist.a`) | `c758e7b5` | `Apache-2.0` | Espressif Systems (Shanghai) CO LTD | Precompiled Wi-Fi/BLE coexistence archive. Include Apache-2.0 notice. |
| **ESP32-S3 BT Controller Precompiled Lib** (`libbtdm_app.a`) | `0a08c4b3` | `Apache-2.0` | Espressif Systems (Shanghai) CO LTD | Precompiled BLE link-layer controller (`components/bt/controller/lib_esp32c3_family/LICENSE`). Include Apache-2.0 notice. |
| **ESP-ROM Headers** (`libesp_rom.a`) | `v6.1.1` (`051e4c4e`) | `Apache-2.0` | Espressif Systems (Shanghai) CO LTD | Headers & linker tables for on-chip ESP32-S3 mask ROM. |
| **Xtensa HAL** (`libxt_hal.a`, `libxtensa.a`) | `v6.1.1` (`051e4c4e`) | `MIT AND Apache-2.0` | Cadence Design Systems, Inc.; Espressif Systems | Xtensa LX7 architecture HAL. Retain Cadence MIT & Espressif Apache-2.0 notices. |
| **Xtensa GCC Runtime** (`libgcc.a`) | `esp-15.2.0_20251204` | `GPL-3.0-or-later WITH GCC-exception-3.1` | Free Software Foundation, Inc. | Compiler runtime library; GCC Runtime Library Exception 3.1 explicitly permits linking into non-GPL firmware. |
| **micro-ecc** (bootloader subproject, optional) | `v1.1` (`24c60e24`) | `BSD-2-Clause` | Kenneth MacKay | Bootloader ECDSA library (linked only if secure boot / ECDSA enabled). |

### 4.2 Flipper Zero Application (`flippergotchi.fap` Release Profile)

| Component | Pinned Version / Commit | License (SPDX) | Supplier | Linkage & Redistribution Notes |
| --- | --- | --- | --- | --- |
| **Flipper Zero Firmware SDK** (`f7` release) | `1.4.3` (API `87.1`; ref `e459e2d`) | `GPL-3.0-or-later` | Flipper Devices Inc. | **Dynamic in-address-space link** (148 Furi/HAL/GUI/Storage symbols). **Triggers Decision Gate G1** above. |
| **uFBT** (Micro Flipper Build Tool) | `0.2.6` | `GPL-3.0-or-later` | Flipper Devices Inc. | Build tool only (`BUILD_TOOL_OF`); not linked into `.fap`. |

### 4.3 Host Python Tools, Analysis, and Tests (`tools/`, `analysis/`, `tests/`)

| Package | Version | License (SPDX) | Scope / Usage | Bundled in RC1 Release? |
| --- | --- | --- | --- | --- |
| **Python** | `3.13` (CI) / `3.13.3` (local) | `PSF-2.0` | Required host interpreter; core analyzers & unit tests use stdlib only. | No (user-installed) |
| **pyserial** | `3.5` | `BSD-3-Clause` | Required for live serial/USB-CDC tools (`run_flippergotchi_action.py`, `listen_flippergotchi_stream.py`, `flash_s3_via_flipper.py`, etc.). | No (`pip install`) |
| **esptool** | `5.2.0` | `GPL-2.0-or-later` | External standalone CLI flashing tool invoked as a separate process. | **NO — never bundle** |
| **PyYAML** | `6.0.3` | `MIT` | Optional YAML utility. | No |
| **bleak** | `0.22+` | `MIT` | Optional BLE GATT Central peer test driver (`tools/ble_gatt_peer_test.py`). | No |
| **cryptography** | `48.0.0` | `Apache-2.0 OR BSD-3-Clause` | Optional benchmark tool (`analysis/bench_pmk.py`). | No |
| **passlib** | `1.7.4` | `BSD-3-Clause` | Optional benchmark tool (`analysis/bench_pmk.py`). | No |
| **pycryptodome** | optional | `BSD-2-Clause` | Optional benchmark tool (`analysis/bench_pmk.py`). | No |
| **pyshark** | `0.6+` | `MIT` | Optional PCAP inspector (`analysis/inspect_wireshark.py`); calls external `tshark` (`GPL-2.0-or-later`). | No |
| **Flipper `storage.py` / `flipper` protobuf helper** | from uFBT `1.4.3` | `GPL-3.0-or-later` | External Flipper SDK script invoked optionally by `tools/fgflipper.py`, `archive_flipper_data.py`. | **NO — never bundle** |

---

## 5. File-Level Provenance Audit (Clean-Room vs Referenced vs Legacy/Excluded)

| Area / Component | Exact Files | Provenance Classification | License Gate / Notes |
| --- | --- | --- | --- |
| **S3 Core Runtime & Radio Arbiter** | `unified/main/app_main.c`, `components/radio_hal/*`, `components/radio_kernel/*`, `components/observation/*`, `components/dsp/*`, `components/safety/*` | **Original FlipperGotchi (clean-room)** | Uses only public ESP-IDF APIs; carries `SPDX-License-Identifier: LicenseRef-MITNC-1.0`. |
| **S3 Wi-Fi, BLE & Flipper Compat** | `components/wifi_rx/*`, `components/ble_rx/*`, `components/flipper_compat/*` | **Original FlipperGotchi (public IDF APIs)** | `flipper_compat` implements Marauder-compatible UART command strings (protocol compatibility, no Marauder source copied). |
| **S3 Cellular Sync & MIB DSP** | `components/cell_abi/*`, `components/cell_pss/*`, `components/nr_sync/*` | **Clean-room 3GPP spec implementation** | Implements published 3GPP TS 36.211/36.212 & TS 38.211/38.212 algorithms verified by Python vectors. Zero `NoModem` or `newmodem` code linked. Not a core RC1 alpha promise; separate patent/standards considerations apply to cellular specs. |
| **S3 SDR RX Adapter** | `components/sdr_rx/sdr_rx.c`, `include/sdr_rx.h`, `radio_guard.ld` | **Referenced hardware findings (RED GATE)** | Acknowledges undocumented S3 register addresses, SRAM bank bounds, and ROM/`librftest.a` externs from `ESPARGOS/esp-sdr` (GPL-3.0-or-later) and `NoModem` (AGPL-3.0-or-later). **Requires Gate G2 resolution.** |
| **S3 SDR DAC TX Adapter** | `components/sdr_rx/sdr_tx.c`, `include/sdr_tx.h` | **EXCLUDED from RC1 public builds** | Compile-time disabled (`FG_LAB_SDR_TX_ENABLE=n`) and symbol-checked absent (`0` SDR TX symbols) by `no_tx.cmake` in both `public_unified` and `rx_only`. Private bench profile only. |
| **Flipper Zero FAP** | `firmware/flipper_app/flippergotchi.c`, `services/*.{c,h}`, `application.fam`, `flippergotchi.png` | **Original app dynamically linked to GPL-3.0 SDK** | Inspired by Marauder workflows; 148 Furi/HAL/GUI symbols link dynamically to GPL-3.0 Flipper firmware. **Requires Gate G1 & G4 resolution.** |
| **Legacy S2 Marauder Fork** | `firmware/esp32_firmware/ESP32Marauder/` (gitignored, pin `fe356c4`) | **EXCLUDED from RC1 public distribution** | MIT-licensed upstream fork; historical S2 backend only, not part of S3 RC1 release. |
| **Standalone ESP-SDR / RF Benchmark / UART Stress** | `firmware/esp32_firmware/{sdr_bridge,rf_benchmark,uart_stress}/` | **EXCLUDED from RC1 public binaries** | Historical/benchmark firmware helpers; not packaged into RC1-1 S3 unified release bundles. |

---

## 6. Verified Optional Vendor Gitlinks (Uninitialized in Public CI & RC1 Builds)

The nine peer gitlinks under `vendor/` are optional developer study references — **all nine stay uninitialized in clean CI and RC1-1 builds** (see [vendor/README.md](vendor/README.md)). A gitlink pin records provenance for reproducible research; it is **not** a build linkage or license grant.

| Project | Pinned Commit & Upstream License | Role in FlipperGotchi / Disposition |
| --- | --- | --- |
| Flipper Zero firmware | [e459e2d — GNU GPL v3](https://github.com/flipperdevices/flipperzero-firmware/blob/e459e2d939db7f292d7dcfe6935b8fb2641409e3/LICENSE) | Hardware API & FAP SDK reference (see Gate G1; RC1-1 builds against pinned uFBT `1.4.3` / API `87.1`). |
| Unleashed firmware | [a96dd64 — GNU GPL v3](https://github.com/DarkFlippers/unleashed-firmware/blob/a96dd64d3520d7643b58e633ab7a99758938c371/LICENSE) | Reference only; not an alpha backend. |
| ESP32 Marauder | [d9197cf — MIT](https://github.com/justcallmekoko/ESP32Marauder/blob/d9197cf063cede379104ca8673c2d952d66575a3/LICENSE) | Historical S2 baseline and UART command behavior reference; not linked into S3 unified. |
| Flipper Wi-Fi Marauder | [13e9318 — GNU GPL v3](https://github.com/0xchocolate/flipperzero-wifi-marauder/blob/13e93181f0d515fcb858cdec555cedc5364c45ea/LICENSE) | Historical UI/workflow reference; see Gate G4. |
| Blackmagic ESP32-S2 | [9447ee9 — GNU GPL v3](https://github.com/flipperdevices/blackmagic-esp32-s2/blob/9447ee92605c7373d93fe710f6f7e5cc37a7862d/LICENSE) | Independent reference; not in unified build. |
| FZEasyMarauderFlash | [86bf39b — GNU GPL v3](https://github.com/SkeletonMan03/FZEasyMarauderFlash/blob/86bf39bcdfd612907cb49b9d1077b5d9eb102328/LICENSE) | Legacy flashing reference; not bundled. |
| ESP-SDR | [3ab3b65 — GNU GPL v3](https://github.com/ESPARGOS/esp-sdr/blob/3ab3b65bb62f2d9427ee33c2c3b627427e729294/LICENSE) | Hardware register/ROM findings acknowledged in `sdr_rx.c`; see Gate G2. |
| NoModem | [c47d28d — GNU AGPL v3](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/LICENSE) | LTE UE reference & hardware findings acknowledged in `sdr_rx.c`; NOT linked. See Gate G2. |
| newmodem / nrwave (HeroesLament) | [68d3b53 — MIT](https://github.com/HeroesLament/newmodem/blob/68d3b533c653906fca58b8353e505f27dad5e092/LICENSE-MIT) OR [Apache-2.0](https://github.com/HeroesLament/newmodem/blob/68d3b533c653906fca58b8353e505f27dad5e092/LICENSE-APACHE) | 5G NR research reference; no Rust `nrwave` code linked in RC1-1. |
| Owned ESP32Marauder fork (gitignored) | [fe356c4 — MIT](https://github.com/haotianh9/ESP32Marauder/blob/fe356c4c6115899ed87237344189cdb742188dbc/LICENSE) | Legacy S2 build dependency; excluded from S3 RC1-1. |

Other study projects listed in [roadmap §8.13](docs/sdr_lte_integration_plan.md#813-upstream-project-roles-provenance-and-labreference-architecture-2026-12-23) (ChipCell, BirriaSDR, GNSS-SDR, OpenRTX, OpenTitan) are link-only references with zero code or binary linkage.

---

## 7. Targeted Source Similarity Screening (2026-12-26)

Read-only lexical token screening (24-token overlapping windows, C comments/whitespace stripped) against pinned upstream files:

| Our File | Upstream File | Matching 24-Token Windows | Longest Exact Token Sequence | Our File Coverage |
| --- | --- | ---: | ---: | ---: |
| `sdr_rx.c` (2,170 tokens) | [ESP-SDR S3 receiver](https://github.com/ESPARGOS/esp-sdr/blob/3ab3b65bb62f2d9427ee33c2c3b627427e729294/main/targets/esp32s3/receiver.c) | 23 | 46 | 2.12% |
| `sdr_rx.c` (2,170 tokens) | [NoModem esp_sdr.c](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/components/esp_sdr/src/esp_sdr.c) | 0 | 0 | 0% |
| `sdr_rx.c` (2,170 tokens) | [NoModem esp_sdr_rx.c](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/components/esp_sdr/src/esp_sdr_rx.c) | 0 | 0 | 0% |
| `sdr_rx.c` (2,170 tokens) | [NoModem private header](https://github.com/jonathanmuller/NoModem/blob/c47d28d62d4e1b0a96826e987c8fd857d81acecb/components/esp_sdr/src/esp_sdr_priv.h) | 33 | 41 | 4.70% |
| `flippergotchi.c` (37,431 tokens) | [Marauder main app](https://github.com/0xchocolate/flipperzero-wifi-marauder/blob/13e93181f0d515fcb858cdec555cedc5364c45ea/wifi_marauder_app.c) | 11 | 30 | 0.15% |
| `uart_link.c` (1,022 tokens) | [Marauder UART](https://github.com/0xchocolate/flipperzero-wifi-marauder/blob/13e93181f0d515fcb858cdec555cedc5364c45ea/wifi_marauder_uart.c) | 0 | 0 | 0% |

*Caveat:* Lexical overlap screening highlights verbatim extern/register declarations and misses rewritten/renamed code. It does **not** close Gate G1 or Gate G2 on its own.

---

## 8. Redistribution Obligations Checklist (Before RC9 Publish)

Before publishing any RC1-1 GitHub pre-release asset:

1. **Resolve Gates G1, G2, and G4** in Section 2 and record explicit maintainer sign-off in [docs/first_public_release.md](docs/first_public_release.md).
2. **Bundle required notices inside every S3 firmware ZIP**:
   - `LICENSE` (applicable license for the artifact), `THIRD_PARTY_NOTICES.md`, `docs/sbom_rc1.spdx.json`.
   - Verbatim `Apache-2.0` license text and copyright notices (covering ESP-IDF v6.1.1, NimBLE, Mbed TLS/TF-PSA-Crypto elected under Apache-2.0, `esp32-wifi-lib`, `esp-phy-lib`, `esp-coex-lib`, `esp32c3-bt-lib`, `esp_rom`, Xtensa wrappers).
   - Verbatim `MIT` notices (FreeRTOS-Kernel 10.5.1, Cadence Xtensa HAL) and `BSD-3-Clause` / `BSD-2-Clause` copyright & disclaimer notices (lwIP 2.2.0, wpa_supplicant 2.10, picolibc 1.8.10, TLSF, micro-ecc).
   - If Gate G2 elects GPL-3.0/AGPL-3.0 for S3 firmware: include full GPL/AGPL v3 text and exact Corresponding Source archive/tag pointer.
3. **Bundle required notices for `flippergotchi.fap`** (if Gate G1 elects `GPL-3.0-or-later`):
   - Verbatim GNU GPL v3 license text, copyright notices, and Corresponding Source offer/tag pointer (`firmware/flipper_app/` + `ufbt==0.2.6` + Flipper SDK `f7` `1.4.3` build steps).
4. **Regenerate and validate the SBOM** on the frozen RC commit:
   ```powershell
   python tools/generate_release_sbom.py --out docs/sbom_rc1.spdx.json
   python tools/generate_release_sbom.py --validate --out docs/sbom_rc1.spdx.json
   ```
5. **Keep external GPL CLI tools unbundled**: never package `esptool`, `ufbt`, `tshark`, or Flipper SDK `storage.py` inside FlipperGotchi release zips.
