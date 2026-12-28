# RC7 Deep Forensic Provenance Audit & Owner Licensing Decision Dossier

**Current owner decision (2026-12-28):** MITNC retention, no permission/counsel emails and no GPL patch. Historical alternatives below are forensic evidence, not active tasks. Follow the [minimum distribution checklist](mitnc_permissions_and_clearance_pack.md): existing compatible rights or explicit withholding of unresolved material. G5 is cleared at M26; G1/G2/G4 remain unresolved until the actual final public scope is cleared.

**RC7 Gate Status (2026-12-28): NO-GO — Owner selected MITNC retention; actual compatible-distribution clearance remains open.**

**Owner decision addendum (`ce5a9dc`, 2026-12-28):** Retain `LicenseRef-MITNC-1.0` on rights-cleared original work; do **NOT** apply the earlier GPL conversion patches in `C:\fg\rc7_owner_decision_pack\` (now explicitly marked **`SUPERSEDED / NOT APPROVED BY OWNER`**). Pursue G1 documented linkage permission/qualified IP-counsel review, G2 written permission or true clean-room specification-driven rewrite + independent review (including tracked `sdr_tx.c`), G4 accurate provenance-specific notices, and G5 AST-verified host-tool decoupling. Hold any uncleared source or binary from public distribution. A removed optional gitlink does not alter source derivation or SDK linkage. Actionable MITNC-preserving permission letters, counsel review brief, clean-room protocol, and optional vendor link-only migration plan live in [MITNC permissions & clearance pack](mitnc_permissions_and_clearance_pack.md); canonical execution path is in [first public release](first_public_release.md). Official Apps Catalog submission is deferred. No legal clearance is established by this decision.
**Audited Source Baseline:** `78dced9` (forensic audit) / synchronized to `ce5a9dc` (2026-12-28 MITNC-retention decision)
**Frozen RC1-1 Binary Baseline:** `283c3b947510f703f4e4e147ff728e08a8aa2a67` ([CI Run 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469), `6/6` GREEN)
**Companion Notices & Verification:** [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) · [MITNC Permissions & Clearance Pack](mitnc_permissions_and_clearance_pack.md) · [LICENSE](../LICENSE) · [docs/sbom_rc1.spdx.json](sbom_rc1.spdx.json) · [docs/first_public_release.md](first_public_release.md) · [tools/check_source_provenance.py](../tools/check_source_provenance.py)

> **Non-legal-advice & non-mutation notice:** This dossier records verified technical, git-historical, symbol-level, and upstream-license facts across the entire tracked FlipperGotchi source tree so the repository owner (and IP counsel, if engaged) can execute explicit, legally defensible clearance on RC7 Gates **G1**, **G2**, **G4**, and **G5**. Dynamic linkage metrics and lexical/token similarity figures are technical evidence, **not** a formal legal determination of copyright derivation. Neither [LICENSE](../LICENSE) nor any `.c`/`.h` source file has been modified by inference. Earlier GPL-conversion staging patches in `C:\fg\rc7_owner_decision_pack\` are strictly **`SUPERSEDED / NOT APPROVED BY OWNER`** and kept outside Git only as historical audit artifacts.

---

## 1. Executive Summary — Key Forensic Findings

A complete file-by-file forensic audit was executed across all `885` pre-audit tracked entries (rising to `888` with this dossier, checker script, and unit test), verified read-only against the pinned upstream reference trees (`vendor/esp-sdr` `3ab3b65`, `vendor/NoModem` `c47d28d`, `vendor/ESP32Marauder` `d9197cf`, `vendor/flipperzero-wifi-marauder` `13e9318`, `vendor/flipperzero-firmware` `e459e2d`), ESP-IDF `v6.1.1` (`051e4c4e`), and the frozen CI `52178448469` `flippergotchi.fap` ELF binary (`5da073b9...`, `157,856 B`).

Five material forensic discoveries sharpen the RC7 decision surface:

1. **Gate G2 — Upstream `NoModem/components/esp_sdr/*` is `GPL-3.0-or-later`, NOT `AGPL-3.0`:**
   - Although `vendor/NoModem/LICENSE` at repository root is `AGPL-3.0-or-later` (because NoModem's cellular stack incorporates `srsRAN 4G` under AGPL-3.0), **every single source and header file** under `vendor/NoModem/components/esp_sdr/` (`esp_sdr.c`, `esp_sdr_rx.c`, `esp_sdr_rx_span.c`, `esp_sdr_tx.c`, `esp_sdr_priv.h`, `radio_guard.ld`, `include/esp_sdr/esp_sdr.h`, `esp_sdr_rx.h`, `esp_sdr_tx.h`) carries explicit **`SPDX-License-Identifier: GPL-3.0-or-later`**, confirmed by `vendor/NoModem/README.md` and `vendor/NoModem/third_party/README.md` (*"`components/esp_sdr` stays GPL-3.0-or-later"*).
   - Whole-tree lexical comparison of all other `unified/` components (`cell_abi`, `cell_pss`, `nr_sync`, `dsp`, `wifi_rx`, `ble_rx`, `radio_hal`, `radio_kernel`, `observation`, `safety`, `flipper_compat`, `app_main.c`) confirmed **zero copied code from NoModem's AGPL-3.0 LTE/srsRAN components**.
   - Additionally, `vendor/esp-sdr/README.md` (`3ab3b65`, `GPL-3.0-or-later`) explicitly states: *"The capture mechanism itself is not covered by copyright, only this code is. You are free to implement it independently under any license."*
   - **Result:** Any copyleft derivation boundary for `components/sdr_rx/` is bounded by **`GPL-3.0-or-later`** (not `AGPL-3.0`). However, concrete non-hardware-fact touchpoints exist in `sdr_rx.c` and `sdr_tx.c` (`0xa5a0055aU` arbitrary sentinel, `cmd_parse` stub wording, macro/extern declaration names and ordering, and `sdr_tx.c` `k_tx_ladder[7]` remaining in the tracked source tree even while compiled out of RC1 binaries). Under the owner's `ce5a9dc` MITNC-retention decision, resolution requires written rightsholder permission, a true clean-room specification-driven rewrite + independent review, or a distribution hold ([clearance pack §2](mitnc_permissions_and_clearance_pack.md#2-gate-g2--esp32-s3-sdr-adapter-firmwareesp32_firmwareunifiedcomponentssdr_rx)).

2. **Gate G2 — ESP-IDF `v6.1.1` GPL-3.0 Compatibility & Binary-Blob Nuance:**
   - All `75` linked ESP-IDF `v6.1.1` archives are permissively licensed (`Apache-2.0`, `MIT`, `BSD-3-Clause`, `BSD-2-Clause`, plus `libgcc.a` under `GPL-3.0-or-later WITH GCC-exception-3.1`) and are **license-compatible with `GPL-3.0-or-later`** once `Apache-2.0` is elected for `Mbed TLS 4.1.1` and `TF-PSA-Crypto 1.1.1` (Gate G3, ready).
   - **Important nuance disclosed honestly:** Espressif distributes precompiled S3 radio static libraries (`libcore.a`, `libnet80211.a`, `libpp.a`, `libphy.a`, `libbtbb.a`, `librftest.a`, `libcoexist.a`, `libbtdm_app.a`) under `Apache-2.0` **in binary object form only** (verified directly in ESP-IDF `v6.1.1` `LICENSE` files). If the owner elects **G2 Option A** (`GPL-3.0-or-later` for distributed S3 firmware binaries), the owner should explicitly note reliance on GPL-3.0 §1 ("System Libraries" for vendor SoC SDK libraries, as used by upstream `esp-sdr` / `NoModem`) and/or attach a GPL-3.0 §7 additional linking permission on original FlipperGotchi unified code for Espressif's Apache-2.0 SoC radio archives.

3. **Gates G1 & G4 — Exact 50-File `firmware/flipper_app/` Audit (Correcting Stale 41-File Count):**
   - `firmware/flipper_app/` contains exactly **`50` `.c`/`.h` source files (`25` `.c`, `25` `.h`, `17,646` total lines)** plus `4` supporting files (`application.fam`, `flippergotchi.png`, `README.md`, `images/.gitkeep`).
   - Git history traces `flippergotchi.c` directly to initial commit `191d84e` (2026-05-11, a 12-line `ufbt` template) across `50` single-owner commits. All `49` `services/*.{c,h}` files show **`0%` lexical overlap** (24-token window) against both `vendor/ESP32Marauder` (`d9197cf`, verified **`MIT License`**, `Copyright (c) 2020 Just Call Me Koko`) and `vendor/flipperzero-wifi-marauder` (`13e9318`, verified **`GPL-3.0-or-later`**). `flippergotchi.c` shows `0%` overlap vs `ESP32Marauder` and `0.13%` (2 occurrences of the idiomatic 4-line Flipper OTG power-enable retry loop) vs `wifi_marauder_app.c`.
   - Frozen CI `52178448469` `flippergotchi.fap` (`5da073b9...`, `157,856 B`, ELF32 ARM `ET_REL`, 13 sections) includes `20` direct Flipper SDK headers and resolves **`149` named `GLOBAL UND` symbols** (`130` Furi/HAL/GUI/Storage/wrapper + `19` libc symbols via Flipper API `87.1`; `150` `UND` table entries including ELF null index `0`; up from `148` pre-M24) inside the shared address space of GPL-3.0-or-later Flipper Zero firmware (`1.4.3`, no linking exception).
   - **0 of 50** FAP `.c`/`.h` files currently carry an `SPDX-License-Identifier` header, and `firmware/flipper_app/LICENSE` does not exist. Under the owner's `ce5a9dc` MITNC-retention decision, the earlier GPL-3.0 conversion staging pack in `C:\fg\rc7_owner_decision_pack\` is **`SUPERSEDED / NOT APPROVED BY OWNER` — DO NOT APPLY**; active Gate G1 clearance proceeds via rightsholder permission inquiry / qualified IP-counsel review (or distribution hold) per [docs/mitnc_permissions_and_clearance_pack.md §1](mitnc_permissions_and_clearance_pack.md#1-gate-g1--flipper-zero-application-firmwareflipper_app--flippergotchifap).

4. **Whole-Source-Tree Clearance — Two Additional Non-ZIP Boundaries & Gate G5 AST Enforcement:**
   - **S2 ESP-SDR bridge overlay (`firmware/esp32_firmware/sdr_bridge/flipper_bridge.h` + `apply_overlay.py`):** Excluded from RC1 binaries, but present in the tracked source tree. `flipper_bridge.h` is designed to be `#include`d directly into `vendor/esp-sdr/main/targets/esp32s2/receiver.c` (`GPL-3.0-or-later`) and calls upstream internal static functions (`spectrum_acquire`, `burst_send_capture`, `prepare_rx`, etc.). Any compiled bridge image combining it with `esp-sdr` must be distributed under `GPL-3.0-or-later`, and its public-source disposition must be decided before a public visibility flip.
   - **Gate G5 — Host Python Flipper RPC decoupling (`tools/` & `analysis/`):** Historically, `5` optional developer scripts (`tools/fgflipper.py`, `archive_flipper_data.py`, `blind_flash_v08_via_flipper.py`, `push_v08_release_to_flipper.py`, `run_flippergotchi_action.py`) added user-installed `~/.ufbt/current/scripts` to `sys.path` and executed `from flipper.storage import FlipperStorage` (`GPL-3.0-or-later`) **in-process** (never bundled). Under `ce5a9dc` P0-C, commit `8062b60` decouples all `5` scripts onto MITNC-original `tools/flipper_serial_cli.py` (`FlipperSerialClient` — pure `pyserial` Flipper CLI + explicit external-process `storage.py` subprocess handoff with port release/reopen; live `COM5` read-only verified; `0` in-process `flipper` imports; future minor cleanup note: `tools/write_router_speed_test_config.py` has zero `flipper` imports and only an unused legacy `sys.path.insert` line). `tools/check_source_provenance.py` runs an automated Python AST scan across all tracked `.py` files in `tools/` and `analysis/` (reporting `gate_g5_status: "CLEAR"` once `0` in-process `flipper` imports remain, or `"ADVISORY"` if any remain).

5. **Whole-Tree SPDX Hygiene & Automated Guard (`tools/check_source_provenance.py`):**
   - `100%` of tracked repository entries are mapped to explicit provenance zones (`0` uninventoried files, `0` unexpected/foreign SPDX headers, `9/9` `vendor/` gitlinks verified in `THIRD_PARTY_NOTICES.md`, plus automated Gate G5 AST import auditing).
   - One minor SPDX syntax typo (`tools/package_rc1_release.py` line 4 trailing period `LicenseRef-MITNC-1.0.`) is fixed alongside Gate G5 decoupling in `8062b60` (`malformed SPDX: 1 -> 0`), adding `LicenseRef-MITNC-1.0` SPDX headers only to confirmed 100% original files (`tools/flipper_serial_cli.py`, the 5 decoupled tools, and `tests/test_mitnc_g5_decoupling.py`); FAP 50-file SPDX headers remain held pending Gate G1 clearance.

---

## 2. Gate G2 — Deep File-by-File Forensic Provenance Audit (`unified/components/sdr_rx/*`)

### 2.1 Tracked File Inventory & Complete Git Creation History

Every tracked file under `firmware/esp32_firmware/unified/components/sdr_rx/` was inspected in full alongside its complete `git log -p` history (`9` commits from `2026-12-25` to `2026-12-27`, single-owner repository history):

| File | Lines | Tokens | Introduced | Subsequent Commits | Current SPDX Header | Linked in RC1 Binaries? |
| --- | ---: | ---: | --- | --- | --- | --- |
| `sdr_rx.c` | 399 | 2,165 | `d6884ee0` (2026-12-25, 327 lines) | `66939983` (session open/capture/close), `f9f756b5` (delegate stats to `fg_dsp`), `34d26fb1` (dedupe unpack), `d04d943f` (save/restore `DUMP_CTRL_REG` & teardown) | `LicenseRef-MITNC-1.0` (with provenance gate notice) | **Yes** (`public_unified` & `rx_only`) |
| `include/sdr_rx.h` | 114 | 372 | `d6884ee0` (2026-12-25, 70 lines) | `66939983` (session struct/API), `d04d943f` (`saved_dump_ctrl`) | `LicenseRef-MITNC-1.0` (with provenance gate notice) | **Yes** (`public_unified` & `rx_only`) |
| `sdr_tx.c` | 669 | 4,814 | `60aed2da` (2026-12-26, 583 lines) | `e248aefd` (`LTE_CELL`/`NR_SSB` synth), `68288397` (`#if FG_SDR_TX_COMPILED` compile-out), `02eef638` (`stop_reason` + cancel poll) | `LicenseRef-MITNC-1.0` | **TX path compiled OUT** (`0` TX symbols verified by `no_tx.cmake`); offline `sdr_tx_selftest` stays compiled; **file present in tracked source tree** |
| `include/sdr_tx.h` | 147 | 528 | `60aed2da` (2026-12-26, 116 lines) | `e248aefd`, `68288397` (`build_disabled` stub), `02eef638` (`stop_reason`) | `LicenseRef-MITNC-1.0` (with provenance gate notice) | Header included; `sdr_tx_run` inlined as `build_disabled` stub in RC1 |
| `radio_guard.ld` | 9 | — | `d6884ee0` (2026-12-25, 9 lines) | None (unchanged) | None (cites `esp-sdr` & `NoModem` in comment) | **Yes** (INTERFACE linker script for both S3 profiles) |
| `CMakeLists.txt` | 6 | — | `d6884ee0` (2026-12-25, 6 lines) | `f9f756b5` (`dsp`), `60aed2da` (`sdr_tx.c`, `safety`), `e248aefd` (`cell_pss`, `nr_sync`) | None | **Yes** (component registration) |

**Git history observation:** None of the 6 files were ever copied wholesale from an upstream commit or stripped of an upstream copyright notice. From commit `d6884ee0` onward, `sdr_rx.c` and `sdr_rx.h` explicitly documented their provenance gate comment referencing published `ESPARGOS/esp-sdr` and `NoModem` hardware findings. However, because the author had direct read access to both `vendor/esp-sdr` and `vendor/NoModem` during development, git origin alone does not establish clean-room legal independence.

### 2.2 Verified Upstream Licenses (Read-Only Inspection of Pinned `vendor/` Trees)

Direct read-only inspection of the pinned upstream checkouts verified the exact file-level license headers:

| Upstream Reference | Pinned Commit | Root `LICENSE` | Relevant Component / File-Level SPDX | Notable Upstream Statement |
| --- | --- | --- | --- | --- |
| `ESPARGOS/esp-sdr` | `3ab3b65` | `GPL-3.0-or-later` | `main/targets/esp32s3/{receiver.c,sram_guard.ld}`, `main/common/{rx_lo.h,burst_gain.h}` -> `GPL-3.0-or-later` | `README.md` §License: *"The capture mechanism itself is not covered by copyright, only this code is. You are free to implement it independently under any license."* |
| `jonathanmuller/NoModem` | `c47d28d` | `AGPL-3.0-or-later` (whole firmware w/ srsRAN) | **ALL files under `components/esp_sdr/`** (`esp_sdr.c`, `esp_sdr_rx.c`, `esp_sdr_rx_span.c`, `esp_sdr_tx.c`, `esp_sdr_priv.h`, `radio_guard.ld`, `include/esp_sdr/*.h`) carry explicit **`SPDX-License-Identifier: GPL-3.0-or-later`** | `third_party/README.md`: *"Outside this folder, `components/esp_sdr` stays GPL-3.0-or-later (based on ESPARGOS esp-sdr, via the esp-sdr-zephyr port this project started from)."* |

### 2.3 Symbol, Function, Register & Expression Provenance Matrix

To separate uncopyrightable hardware facts and standard ESP-IDF APIs from expressive choices that merit legal/owner review, every element of `components/sdr_rx/*` (plus related diagnostic reads in `radio_hal` / `wifi_rx` / `app_main.c`) is categorized into three objective tiers:

| Category / Symbol / Element | Location(s) | Tier | Technical Provenance Assessment |
| --- | --- | --- | --- |
| Exclusive RF lease arbiter (`radio_hal_acquire/release`, `RADIO_OWNER_SDR_RX/TX`), canary guard seeding/verification (`radio_hal_check_guard`, `radio_hal_seed_guard_canaries`) | `sdr_rx.c`, `sdr_tx.c`, `radio_hal.{h,c}` | **Tier 1: Original FlipperGotchi** | Original Radio OS architecture; neither `esp-sdr` nor `NoModem` coexists with `esp_wifi` + `NimBLE` without rebooting. |
| Register snapshot & full RF domain teardown (`saved_dump_ctrl`, `saved_dump_cfg`, `saved_sram_usage`, `saved_lo_reg`, `esp_phy_disable`, `wifi_module_disable`, `esp_wifi_bt_power_domain_off`, `stop_tx_tone(0)`, `rom_pbus_xpd_rx_on(0)`, `rom_set_rxclk_en(0)`) | `sdr_rx.c:165-172, 260-291`, `sdr_tx.c:453-458, 535-568` | **Tier 1: Original FlipperGotchi** | Original coexistence restoration required to hand the radio back cleanly to `esp_wifi` and `NimBLE` (commit `d04d943f`). |
| Multi-frame session API (`sdr_rx_session_open/capture/close`, `sdr_rx_capture_cb`, `sdr_rx_run`, `stats_burst_cb` -> `fg_dsp_iq_stats`) | `sdr_rx.c`, `sdr_rx.h` | **Tier 1: Original FlipperGotchi** | Original API surface and callback contract; delegates DSP statistics to clean-room `fg_dsp.c`. |
| Fail-closed TX safety state machine (`fg_tx_gate_check`, `fg_tx_gate_poll_active`, `FG_SDR_TX_COMPILED`, ISM/OOB shielded/gain caps, `validate_params`, `fill_waveform` for `CW`/`TWOTONE`/`BPSK`/`LTE_PSS`/`NR_PSS`/`LTE_CELL`/`NR_SSB`, `sdr_tx_selftest`) | `sdr_tx.c:91-360, 571-669`, `sdr_tx.h` | **Tier 1: Original FlipperGotchi** | Original RC1-1 fail-closed lab safety architecture and clean-room 3GPP synthetic reference waveforms. |
| Wi-Fi CSI hardware ramp workaround (`WIFI_BB_CSI_CTRL_REG = 0x6001cd0cU`, `REG_CLR_BIT(..., 0x00000c00U)`) and `app_main.c` diagnostic `REG_READ` snapshots | `wifi_rx.c:31-32, 95-105`, `app_main.c:1609-1612` | **Tier 1: Original FlipperGotchi** | Independently diagnosed in commit `d04d943f` during S3 Wi-Fi/SDR coexistence debugging (`0%` upstream overlap). |
| ESP-IDF standard/private-header APIs (`esp_phy_init.h`, `esp_private/periph_ctrl.h`, `esp_private/regi2c_ctrl.h`, `esp_rom_crc.h`, `esp_rom_sys.h`, `esp_timer.h`, `heap_memory_layout.h`, `soc/sensitive_reg.h`, `soc/soc.h`, `SOC_RESERVE_MEMORY_REGION`) | `sdr_rx.c`, `sdr_tx.c` | **Tier 1: Standard ESP-IDF v6.1.1 API (`Apache-2.0`)** | Public/SDK headers shipped directly inside ESP-IDF v6.1.1. |
| Hardware MMIO register addresses & bitfield positions (`0x60033d5c` MAC dump ctrl bits 31/19/18/16/15, `0x60033d64` DAC trigger ctrl bit 15, `0x60033d90` dump config `0x000c2040`, `0x6001c02c` AGC max gain bits 14:8, `SENSITIVE_INTERNAL_SRAM_USAGE_3_REG` bank 0 = `4`, I2C RFPLL `0x62` reg `12` mask `0x0c`, LO divider `0x65` reg `0` mask `0x10`, `2210 MHz` 5/6 divider boundary, `1842..2700 MHz` lock envelope, `82` max gain index) | `sdr_rx.c:32-61`, `sdr_tx.c:34-58` | **Tier 2: Hardware Facts (traced via `esp-sdr` / `NoModem/esp_sdr`)** | Fixed ESP32-S3 silicon register addresses and physical transceiver properties; documented publicly by `ESPARGOS/esp-sdr` (`GPL-3.0-or-later`) and `NoModem/components/esp_sdr` (`GPL-3.0-or-later`). |
| Fixed ESP32-S3 SRAM dump bank memory map (`0x3fcb0000..0x3fce0000` DRAM alias, `0x403a0000..0x403d0000` IRAM alias, three 64 KiB banks, max 16,380 words) & signed 10-bit IQ word bitfield packing (`I: 19:10, Q: 9:0` RX; `I: 9:0, Q: 19:10` TX) | `radio_hal.h`, `radio_guard.ld`, `sdr_rx.h`, `sdr_tx.h`, `fg_dsp.h` | **Tier 2: Hardware Facts** | Physical ESP32-S3 MAC dump SRAM aperture and hardware sample-word bit layout. |
| Espressif ROM / `librftest.a` C ABI `extern` declarations (`rom_pbus_workmode`, `rom_pbus_xpd_rx_on`, `rom_pbus_xpd_tx_off`, `rom_pbus_xpd_tx_on`, `rom_set_rxclk_en`, `stop_tx_tone`, `set_chanfreq`, `set_rf_freq_offset`, `rom_chip_i2c_readReg`, `rom_chip_i2c_writeReg`, `force_rx_gain`, `force_tx_gain`, `force_txon_mode`) | `sdr_rx.c:64-75`, `sdr_tx.c:61-75` | **Tier 2: Vendor ABI Signatures (Ordering/Formatting -> Tier 3)** | Symbol names and signatures are fixed by Espressif's mask ROM and `librftest.a` (`Apache-2.0`); however, the exact declaration block ordering and parameter names (`en`, `mhz`, `bw`, `xtal`, `khz`, `force`, `index`, `bt`, `mode`, `ofs`) closely match `NoModem/components/esp_sdr/src/esp_sdr_priv.h`. |
| Weakest 7 TX gain ladder pairs (`k_tx_ladder[7]`: `{0,0}, {16,0}, {32,0}, {48,0}, {49,0}, {81,0}, {82,0}`) | `sdr_tx.c:77-90` | **Tier 2/3: Vendor `.rodata` Hardware Table via `NoModem/esp_sdr_tx.c`** | Values originate from Espressif's `phy_tx_gain.o .rodata`, reversed and documented in `NoModem/components/esp_sdr/src/esp_sdr_tx.c` (`GPL-3.0-or-later`). Compiled out of RC1 binaries (`#if FG_SDR_TX_COMPILED`), but present in tracked source. |
| Arbitrary software sentinel constant `DUMP_SENTINEL = 0xa5a0055aU` | `sdr_rx.c:41` | **Tier 3: Expressive Touchpoint (NOT a hardware constant)** | Arbitrary author-chosen 32-bit magic pattern matching `esp-sdr/receiver.c` (`0xa5a0055au`) and `NoModem/esp_sdr_priv.h` (`SENTINEL 0xa5a0055aU`). Trivially replaceable in a clean-room cleanup, but notable provenance evidence as currently written. |
| `cmd_parse` stub & comment (`/* Required by Espressif librftest.a archive; no shell is exposed. */`) | `sdr_rx.c:77-85` | **Tier 3: Expressive Touchpoint** | Function signature is dictated by `librftest.a` link requirement, but implementation + comment closely parallel `esp-sdr/main/targets/esp32s3/receiver.c:95-102` (producing the `46`-token longest match). |
| Identical macro identifier vocabulary (`DUMP_CTRL_REG`, `DUMP_CTRL_RUN`, `DUMP_CTRL_TRIGGER`, `DUMP_CTRL_DONE`, `DUMP_CTRL_16MSPS`, `DUMP_CTRL_40MSPS`, `DUMP_CONFIG_REG`, `DUMP_CONFIG_IQ`, `DUMP_TIMEOUT_US`, `DAC_TRIG_REG`, `DAC_CTRL_80MSPS`, `RFPLL_BLOCK`, `RFPLL_STATUS_REG`, `AGC_FORCE_REG`, `AGC_DEFAULT_INDEX`, `CAL_CHANNEL_MHZ`) & `radio_guard.ld` filename/3-assert layout | `sdr_rx.c`, `sdr_tx.c`, `radio_guard.ld` | **Tier 3: Expressive Touchpoint** | Naming conventions closely parallel `NoModem/components/esp_sdr/src/esp_sdr_priv.h` and `radio_guard.ld` (`GPL-3.0-or-later`), even though the surrounding C control flow, state structs, and coexistence teardown are independently authored. |
| Direct 4-call Wi-Fi PHY power-up (`esp_wifi_bt_power_domain_on`, `wifi_module_enable`, `esp_phy_enable(PHY_MODEM_WIFI)`, `phy_wifi_enable_set(1)`) without `esp_wifi_init` | `sdr_rx.c:160-163`, `sdr_tx.c:447-450` | **Tier 2/3: IDF Bring-Up Idiom via `NoModem/esp_sdr.c`** | Mirrors Espressif's internal `wifi_init.c` bring-up sequence as documented in `NoModem/components/esp_sdr/src/esp_sdr.c` `radio_up()` (`GPL-3.0-or-later`). |

### 2.4 Quantitative Lexical Screening (All `unified/` Files vs `esp-sdr` & `NoModem`)

Read-only lexical token screening (comments/whitespace stripped; both `k=24` and tighter `k=12` overlapping token windows) across **every `.c`, `.h`, and `.ld` file** under `firmware/esp32_firmware/unified/`:

| FlipperGotchi File | Upstream File (Upstream File License) | `k=24` Windows | Longest Exact Match | `k=24` Coverage | `k=12` Coverage | Nature of Longest Matching Span |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| `sdr_rx.c` (2,165 tokens) | `esp-sdr/.../esp32s3/receiver.c` (`GPL-3.0-or-later`) | 23 | 46 | 2.12% | 2.12% | `cmd_parse` stub (`librftest.a` link stub) |
| `sdr_rx.c` (2,165 tokens) | `NoModem/components/esp_sdr/src/esp_sdr_priv.h` (`GPL-3.0-or-later`) | 26 | 36 | 4.39% | 6.37% | `extern` ROM/`librftest.a` prototype block |
| `sdr_rx.c` (2,165 tokens) | `NoModem/components/esp_sdr/src/esp_sdr.c` (`GPL-3.0-or-later`) | 0 | 19 | 0.00% | 2.73% | Short `is_wifi_channel_mhz` / `pll_khz` expressions |
| `sdr_rx.c` (2,165 tokens) | `NoModem/components/esp_sdr/src/esp_sdr_rx.c` (`GPL-3.0-or-later`) | 0 | 17 | 0.00% | 1.43% | `REG_WRITE(DUMP_CTRL_REG, ctrl \| ...)` trigger triad |
| `sdr_rx.h` (372 tokens) | `NoModem/components/esp_sdr/include/esp_sdr/esp_sdr_rx.h` (`GPL-3.0-or-later`) | 8 | 28 | 14.52% | 14.52% | Signed 10-bit IQ sign-extension inline + `#ifdef __cplusplus` guard |
| `sdr_tx.c` (4,814 tokens) | `NoModem/components/esp_sdr/src/esp_sdr_priv.h` (`GPL-3.0-or-later`) | 15 | 36 | 1.27% | 2.43% | `extern` ROM/`librftest.a` prototype block |
| `sdr_tx.c` (4,814 tokens) | `NoModem/components/esp_sdr/src/esp_sdr_tx.c` (`GPL-3.0-or-later`) | 0 | 15 | 0.00% | 0.31% | `REG_WRITE(DAC_TRIG_REG, ...)` trigger sequence |
| `sdr_tx.h` (528 tokens) | `NoModem/components/esp_sdr/include/esp_sdr/esp_sdr_rx.h` (`GPL-3.0-or-later`) | 0 | 23 | 0.00% | 8.71% | Signed 10-bit IQ unpack inline + `#ifdef __cplusplus` guard |
| `cell_pss/fg_lte_sss.c` (2,806 tokens) | `NoModem/apps/cell_scan/main/sss.c` (`AGPL-3.0-or-later`) | 7 | 28 | 1.10% | — | Standard 3GPP TS 36.211 §6.11.2.1 LFSR recurrence `(xz[i+4]+xz[i+2]+xz[i+1]+xz[i]) & 1` |
| All other `unified/` files (`wifi_rx`, `ble_rx`, `radio_hal`, `radio_kernel`, `dsp`, `observation`, `safety`, `flipper_compat`, `cell_abi`, `nr_sync`, `app_main.c`) | All `NoModem` & `esp-sdr` files | Standard C/IDF boilerplate only (`#include`, `uart_config_t`, `esp_event_handler_t`, 10-bit shift) | <=30 | ~0% | — | Zero copied application/DSP/protocol code |

*Methodological caveat:* Token overlap screening locates verbatim declarations and short sequences, and can miss rewritten/re-structured code while flagging standard C idioms and 3GPP mathematical formulas. It is technical evidence for human/counsel review, **not** a legal clearance certificate.

### 2.5 AGPL-3.0 vs GPL-3.0-or-Later Risk Boundary & ESP-IDF Compatibility

1. **Why AGPL-3.0 does NOT attach via `components/sdr_rx/`:**
   - Every referenced file in `vendor/NoModem/components/esp_sdr/` is explicitly licensed **`GPL-3.0-or-later`** (matching upstream `ESPARGOS/esp-sdr`), NOT `AGPL-3.0-or-later`.
   - Zero code from `NoModem`'s AGPL-3.0 components (`components/lte_phy`, `components/lte_ue`, `third_party/srsran`, `apps/*`) is copied or linked anywhere in FlipperGotchi.
   - For completeness on the AGPL-3.0 vs GPL-3.0 distinction: **AGPL-3.0 §13** ("Remote Network Interaction") requires providing Corresponding Source to remote users who interact with a modified version over a computer network (relevant if firmware exposes remote network services such as SoftAP/HTTP/TCP endpoints to external users), whereas **GPL-3.0 §6** triggers Corresponding Source obligations strictly upon conveying/distributing the software. Because the referenced SDR driver layer is `GPL-3.0-or-later`, AGPL-3.0 §13 is not triggered.

2. **Compatibility of `GPL-3.0-or-later` with ESP-IDF `v6.1.1` (`public_unified` & `rx_only`):**
   - **Open-source ESP-IDF components:** All open-source components linked into `public_unified` and `rx_only` (`Apache-2.0` core, `Apache Mynewt NimBLE 1.6.0`, `Mbed TLS 4.1.1` & `TF-PSA-Crypto 1.1.1` with **`Apache-2.0` elected** under Gate G3, `lwIP 2.2.0` `BSD-3-Clause`, `wpa_supplicant 2.10` `BSD-3-Clause`, `FreeRTOS-Kernel 10.5.1` `MIT`, `picolibc 1.8.10` `BSD-3-Clause`, `TLSF` `BSD-3-Clause`, `micro-ecc` `BSD-2-Clause`, `Xtensa HAL` `MIT AND Apache-2.0`, and `libgcc.a` `GPL-3.0-or-later WITH GCC-exception-3.1`) are **100% compatible with `GPL-3.0-or-later`** (Apache-2.0 is one-way compatible with GPL-3.0 per FSF and ASF).
   - **Precompiled Espressif SoC radio blobs nuance (disclosed honestly):** Espressif ships `libcore.a`, `libespnow.a`, `libnet80211.a`, `libpp.a`, `libphy.a`, `libbtbb.a`, `librftest.a`, `libcoexist.a`, and `libbtdm_app.a` under `Apache-2.0` **as precompiled binary archives without C source code**. Under GPL-3.0 §6, distributing a binary requires Corresponding Source unless covered by GPL-3.0 §1 ("System Libraries"). Both upstream `ESPARGOS/esp-sdr` (`GPL-3.0-or-later`) and `NoModem` (`AGPL-3.0-or-later`) distribute ESP32-S3 binaries linking these same Espressif SDK archives. If the owner chooses **Option A**, the owner should explicitly document reliance on GPL-3.0 §1 System Libraries for Espressif's vendor SDK archives and consider adding a standard GPL-3.0 §7 additional permission on FlipperGotchi's own unified C files permitting linkage with Espressif's Apache-2.0 precompiled SoC radio libraries (or distributing source-only if avoiding any binary-blob question).

### 2.6 Gate G2 Clearance Paths Under Owner MITNC Retention (`ce5a9dc`)

| Path | Action Required by Owner | Status & Trade-Offs |
| --- | --- | --- |
| **Active Path 1 — Rightsholder Permission / Dual-License (MITNC-Preserving)** | Send Letters 2A & 2B in [docs/mitnc_permissions_and_clearance_pack.md §2.2](mitnc_permissions_and_clearance_pack.md#22-ready-to-send-permission--dual-license-request-letters-esp-sdr--nomodem) to `ESPARGOS/esp-sdr` (`3ab3b65`) and `jonathanmuller/NoModem` (`c47d28d`) authors covering RX (`sdr_rx.{c,h}`, `radio_guard.ld`) and tracked source (`sdr_tx.{c,h}` incl. `k_tx_ladder[7]`); verify contributor scope with counsel if multiple authors hold rights. | **Primary owner-approved MITNC path (`OPEN`).** Preserves `LicenseRef-MITNC-1.0` and full SDR features if all relevant rights holders grant written permission. |
| **Active Path 2 — True Two-Team Clean-Room Specification-Driven Rewrite** | Follow the 4-stage protocol in [docs/mitnc_permissions_and_clearance_pack.md §2.3](mitnc_permissions_and_clearance_pack.md#23-alternative-path-true-clean-room-specification-driven-rewrite-protocol-gate-g2) grounded strictly in lawful Espressif ESP32-S3 TRM, ESP-IDF `v6.1.1` headers, and lawful inspection of `Apache-2.0` `librftest.a`/`libphy.a`, with independent spec audit, zero-exposure implementer, and full CI/HW requalification. Explicitly: **renaming constants/macros or deleting `vendor/` gitlinks is NOT clean-room.** | **Secondary MITNC path (`OPEN`).** High engineering and requalification effort, but eliminates dependency on upstream consent when executed strictly. |
| **Active Path 3 — Distribution Hold / Public-Source Exclusion** | Keep `components/sdr_rx/` (or `sdr_tx.{c,h}` specifically if RX clears) withheld from public release source, public Git history (during P0-D), and public binaries while preserving complete private local lab research. Requires explicit owner scope decision; never silently drop advertised capabilities. | **Mandatory fallback while unresolved (`NO-GO`).** |
| *(Historical Superseded Alternative — NOT APPROVED)* **Former Option A (`GPL-3.0-or-later` conversion)** | Earlier audit staged `C:\fg\rc7_owner_decision_pack\proposed_g2_option_a_sdr_rx_gpl3.patch`. | **`SUPERSEDED / NOT APPROVED BY OWNER (2026-12-28 — MITNC RETAINED)` — DO NOT APPLY.** Retained solely as historical audit context. |

---

## 3. Gates G1 & G4 — Complete File-by-File Forensic Audit (`firmware/flipper_app/*`)

### 3.1 Upstream License Verification & Origin Lineage

Read-only verification of upstream repositories pinned in `vendor/`:

| Upstream Repository | Pinned Commit | Verified `LICENSE` Text | Relevance to `firmware/flipper_app/` |
| --- | --- | --- | --- |
| `vendor/flipperzero-firmware` | `e459e2d` (SDK `1.4.3`, API `87.1`) | **GNU GPL v3 (`GPL-3.0-or-later`)** — **NO linking exception** | **Direct dynamic runtime linkage** (`149` undefined symbols resolved into firmware address space). **Triggers Gate G1.** |
| `vendor/ESP32Marauder` | `d9197cf` | **MIT License** (`Copyright (c) 2020 Just Call Me Koko`) | Historical ESP32 UART command protocol reference only. **`0%` code overlap** across all 50 FAP files. |
| `vendor/flipperzero-wifi-marauder` | `13e9318` | **GNU GPL v3 (`GPL-3.0-or-later`)** | Historical UI/workflow inspiration (`application.fam` originally mentioned "Marauder workflows" in `178cedf`; updated to "Unified passive RF measurement and low-power Wi-Fi/BLE lab app" in `8731014`). **`0%` overlap on all 49 `services/*.{c,h}` files**; `0.13%` on `flippergotchi.c` (only 2 instances of the 4-line Flipper OTG enable loop). |

**Git creation history proof:**
- Commit `191d84e` (`2026-05-11`, single owner) created `flipper_app/flippergotchi.c` as a 12-line `ufbt` skeleton (`#include <furi.h>`, `FURI_LOG_I("TEST", "Hello world")`), proving FlipperGotchi was authored from scratch rather than forked from `flipperzero-wifi-marauder` or `ESP32Marauder`.
- Every commit across `firmware/flipper_app/` (`50` commits on `flippergotchi.c` through `f6c520c` on `2026-12-27`) is authored by the repository owner (`Haotian Hang` / `FlipperGotchi Developer`).

### 3.2 Complete 50-File Inventory (`firmware/flipper_app/*.{c,h}` & `services/*.{c,h}`)

All `50` tracked C/H files (`25` `.c`, `25` `.h`, `17,646` total lines; plus `4` non-C files: `application.fam`, `flippergotchi.png`, `README.md`, `images/.gitkeep`) were individually audited for git history, SPDX presence, and 24-token lexical overlap against both `vendor/ESP32Marauder` (`MIT`) and `vendor/flipperzero-wifi-marauder` (`GPL-3.0-or-later`):

| # | File (`firmware/flipper_app/...`) | Lines | Tokens | First Commit (Date) | Commits | Current SPDX | Overlap vs `ESP32Marauder` (MIT) | Overlap vs `flipperzero-wifi-marauder` (GPL-3.0) | Provenance Verdict |
| ---: | --- | ---: | ---: | --- | ---: | --- | ---: | ---: | --- |
| 1 | `flippergotchi.c` | 7,964 | 45,478 | `191d84e` (2026-05-11) | 50 | Missing | 0% | 0.13% (2 OTG retry loops: L5667–5672, L7843–7848) | Original FlipperGotchi; dynamic GPL-3.0 SDK link |
| 2 | `services/action_outcome.c` | 40 | 135 | `11eaca2` (2026-10-18) | 1 | Missing | 0% | 0% | Original FlipperGotchi |
| 3 | `services/action_outcome.h` | 51 | 79 | `11eaca2` (2026-10-18) | 1 | Missing | 0% | 0% | Original FlipperGotchi |
| 4 | `services/action_outcome_derive.c` | 67 | 217 | `4578b31` (2026-11-18) | 2 | Missing | 0% | 0% | Original FlipperGotchi |
| 5 | `services/action_outcome_derive.h` | 27 | 58 | `4578b31` (2026-11-18) | 1 | Missing | 0% | 0% | Original FlipperGotchi |
| 6 | `services/action_registry.c` | 1,179 | 5,607 | `1e4bae7` (2026-05-26) | 27 | Missing | 0% | 0% | Original FlipperGotchi |
| 7 | `services/action_registry.h` | 190 | 482 | `1e4bae7` (2026-05-26) | 23 | Missing | 0% | 0% | Original FlipperGotchi |
| 8 | `services/active_targets_config.c` | 101 | 749 | `c75db04` (2026-06-20) | 5 | Missing | 0% | 0% | Original FlipperGotchi |
| 9 | `services/active_targets_config.h` | 37 | 111 | `c75db04` (2026-06-20) | 3 | Missing | 0% | 0% | Original FlipperGotchi |
| 10 | `services/active_trials.c` | 556 | 3,238 | `eca5877` (2026-05-15) | 12 | Missing | 0% | 0% | Original FlipperGotchi |
| 11 | `services/active_trials.h` | 127 | 422 | `eca5877` (2026-05-15) | 11 | Missing | 0% | 0% | Original FlipperGotchi |
| 12 | `services/agent_belief.c` | 292 | 1,191 | `5f6ce9f` (2026-10-18) | 7 | Missing | 0% | 0% | Original FlipperGotchi |
| 13 | `services/agent_belief.h` | 210 | 299 | `5f6ce9f` (2026-10-18) | 7 | Missing | 0% | 0% | Original FlipperGotchi |
| 14 | `services/app_config.h` | 533 | 935 | `efddf78` (2026-05-15) | 28 | Missing | 0% | 0% | Original FlipperGotchi |
| 15 | `services/auto_policy.c` | 355 | 1,459 | `1e4bae7` (2026-05-26) | 17 | Missing | 0% | 0% | Original FlipperGotchi |
| 16 | `services/auto_policy.h` | 82 | 161 | `1e4bae7` (2026-05-26) | 13 | Missing | 0% | 0% | Original FlipperGotchi |
| 17 | `services/capability_state.c` | 98 | 580 | `1e4bae7` (2026-05-26) | 5 | Missing | 0% | 0% | Original FlipperGotchi |
| 18 | `services/capability_state.h` | 55 | 139 | `1e4bae7` (2026-05-26) | 5 | Missing | 0% | 0% | Original FlipperGotchi |
| 19 | `services/channel_scheduler.c` | 287 | 1,647 | `eca5877` (2026-05-15) | 10 | Missing | 0% | 0% | Original FlipperGotchi |
| 20 | `services/channel_scheduler.h` | 101 | 317 | `eca5877` (2026-05-15) | 8 | Missing | 0% | 0% | Original FlipperGotchi |
| 21 | `services/file_stream.c` | 231 | 1,454 | `d39b40c` (2026-11-23) | 3 | Missing | 0% | 0% | Original FlipperGotchi |
| 22 | `services/file_stream.h` | 19 | 46 | `d39b40c` (2026-11-23) | 2 | Missing | 0% | 0% | Original FlipperGotchi |
| 23 | `services/host_stream.c` | 183 | 894 | `1e4bae7` (2026-05-26) | 9 | Missing | 0% | 0% | Original FlipperGotchi |
| 24 | `services/host_stream.h` | 19 | 66 | `1e4bae7` (2026-05-26) | 3 | Missing | 0% | 0% | Original FlipperGotchi |
| 25 | `services/lab_config.c` | 143 | 1,213 | `8731014` (2026-12-27) | 2 | Missing | 0% | 0% | Original FlipperGotchi |
| 26 | `services/lab_config.h` | 42 | 133 | `8731014` (2026-12-27) | 1 | Missing | 0% | 0% | Original FlipperGotchi |
| 27 | `services/lab_radio.c` | 1,151 | 8,289 | `8731014` (2026-12-27) | 2 | Missing | 0% | 0% | Original FlipperGotchi |
| 28 | `services/lab_radio.h` | 252 | 838 | `8731014` (2026-12-27) | 1 | Missing | 0% | 0% | Original FlipperGotchi |
| 29 | `services/mission_state.c` | 83 | 360 | `e1f47b4` (2026-10-18) | 2 | Missing | 0% | 0% | Original FlipperGotchi |
| 30 | `services/mission_state.h` | 83 | 154 | `e1f47b4` (2026-10-18) | 2 | Missing | 0% | 0% | Original FlipperGotchi |
| 31 | `services/router_session.c` | 102 | 515 | `1e4bae7` (2026-05-26) | 5 | Missing | 0% | 0% | Original FlipperGotchi |
| 32 | `services/router_session.h` | 41 | 131 | `1e4bae7` (2026-05-26) | 3 | Missing | 0% | 0% | Original FlipperGotchi |
| 33 | `services/router_speed_test_config.c` | 67 | 448 | `c08ba8a` (2026-06-09) | 5 | Missing | 0% | 0% | Original FlipperGotchi |
| 34 | `services/router_speed_test_config.h` | 28 | 93 | `c08ba8a` (2026-06-09) | 3 | Missing | 0% | 0% | Original FlipperGotchi |
| 35 | `services/sdr_session.c` | 167 | 1,392 | `e0c6779` (2026-12-19) | 3 | Missing | 0% | 0% | Original FlipperGotchi |
| 36 | `services/sdr_session.h` | 62 | 243 | `e0c6779` (2026-12-19) | 2 | Missing | 0% | 0% | Original FlipperGotchi |
| 37 | `services/storage_log.c` | 234 | 1,268 | `eca5877` (2026-05-15) | 8 | Missing | 0% | 0% | Original FlipperGotchi |
| 38 | `services/storage_log.h` | 55 | 221 | `eca5877` (2026-05-15) | 6 | Missing | 0% | 0% | Original FlipperGotchi |
| 39 | `services/telemetry_parser.c` | 736 | 5,045 | `eca5877` (2026-05-15) | 11 | Missing | 0% | 0% | Original FlipperGotchi |
| 40 | `services/telemetry_parser.h` | 107 | 350 | `eca5877` (2026-05-15) | 10 | Missing | 0% | 0% | Original FlipperGotchi |
| 41 | `services/text_util.c` | 122 | 763 | `618d744` (2026-10-18) | 2 | Missing | 0% | 0% | Original FlipperGotchi |
| 42 | `services/text_util.h` | 47 | 118 | `618d744` (2026-10-18) | 2 | Missing | 0% | 0% | Original FlipperGotchi |
| 43 | `services/uart_bridge.c` | 291 | 1,575 | `30b3998` (2026-12-25) | 1 | Missing | 0% | 0% | Original FlipperGotchi |
| 44 | `services/uart_bridge.h` | 21 | 66 | `30b3998` (2026-12-25) | 1 | Missing | 0% | 0% | Original FlipperGotchi |
| 45 | `services/uart_link.c` | 208 | 1,018 | `eca5877` (2026-05-15) | 8 | Missing | 0% | 0% | Original FlipperGotchi |
| 46 | `services/uart_link.h` | 51 | 151 | `eca5877` (2026-05-15) | 5 | Missing | 0% | 0% | Original FlipperGotchi |
| 47 | `services/walk_session.c` | 203 | 1,143 | `dd79171` (2026-11-20) | 2 | Missing | 0% | 0% | Original FlipperGotchi |
| 48 | `services/walk_session.h` | 117 | 331 | `dd79171` (2026-11-20) | 2 | Missing | 0% | 0% | Original FlipperGotchi |
| 49 | `services/wifi_profiles.c` | 380 | 2,024 | `1e4bae7` (2026-05-26) | 3 | Missing | 0% | 0% | Original FlipperGotchi |
| 50 | `services/wifi_profiles.h` | 49 | 198 | `1e4bae7` (2026-05-26) | 2 | Missing | 0% | 0% | Original FlipperGotchi |

### 3.3 Exact Dynamic Linkage Analysis (`arm-none-eabi-readelf` on Frozen CI FAP)

Inspection of the exact frozen CI `52178448469` `public_release` binary (`flippergotchi.fap`, `157,856 B`, SHA-256 `5da073b925b186e4...`, ELF32 ARM `ET_REL`, 13 sections):

- **20 directly included Flipper Zero SDK headers:** `expansion/expansion.h`, `furi.h`, `furi/core/memmgr.h`, `furi/core/memmgr_heap.h`, `furi_hal.h`, `furi_hal_random.h`, `furi_hal_serial.h`, `furi_hal_serial_control.h`, `furi_hal_usb.h`, `furi_hal_usb_cdc.h`, `gui/canvas.h`, `gui/elements.h`, `gui/gui.h`, `gui/modules/submenu.h`, `gui/modules/text_box.h`, `gui/modules/text_input.h`, `gui/modules/widget.h`, `gui/view.h`, `gui/view_dispatcher.h`, `storage/storage.h`.
- **`149` named `GLOBAL UND` symbols** (`150` `UND` rows in `.symtab` including ELF null symbol index `0`; up from `148` pre-M24 before `lab_radio`/`lab_config` updates; `130` Flipper/Furi/HAL/GUI/Storage/wrapper + `19` libc = `149`):
  - **Furi OS / Kernel / Sync / Memory (`33`):** `__furi_crash_implementation`, `furi_delay_ms`, `furi_get_tick`, `furi_log_print_format`, `furi_mutex_{acquire,alloc,free,release}`, `furi_record_{close,open}`, `furi_semaphore_{acquire,alloc,free,release}`, `furi_stream_buffer_{alloc,free,receive,send}`, `furi_string_set_str`, `furi_thread_{alloc,alloc_ex,flags_set,flags_wait,free,get_id,join,set_callback,set_context,set_name,set_stack_size,start}`, `memmgr_get_free_heap`, `memmgr_heap_get_max_free_block`.
  - **Furi HAL / Serial / USB CDC / Power / RTC / Expansion (`27`):** `expansion_{disable,enable}`, `furi_hal_cdc_{receive,send,set_callbacks}`, `furi_hal_power_{disable_otg,enable_otg,get_pct,is_charging,is_otg_enabled}`, `furi_hal_random_get`, `furi_hal_rtc_get_datetime`, `furi_hal_serial_{async_rx,async_rx_available,async_rx_start,async_rx_stop,control_acquire,control_release,deinit,init,is_baud_rate_supported,set_br,tx,tx_wait_complete}`, `furi_hal_usb_{get_config,set_config}`, `usb_cdc_dual`.
  - **GUI / View / Submenu / TextBox / TextInput / Widget (`55`):** `canvas_{clear,draw_str,set_color,set_font}`, `elements_button_{center,left,right}`, `submenu_*`, `text_box_*`, `text_input_*`, `view_*`, `view_dispatcher_*`, `widget_*`.
  - **Storage (`13`):** `storage_common_fs_info`, `storage_file_{alloc,close,exists,free,is_open,open,read,seek,size,sync,write}`, `storage_simply_mkdir`.
  - **Flipper snprintf wrappers (`2`):** `__wrap_snprintf`, `__wrap_vsnprintf`.
  - **Standard C / libc symbols resolved through Flipper firmware's dynamic API `87.1` table (`19`):** `atoi`, `calloc`, `free`, `malloc`, `memcpy`, `memmove`, `memset`, `sscanf`, `strchr`, `strcmp`, `strcpy`, `strdup`, `strlcpy`, `strlen`, `strncmp`, `strrchr`, `strstr`, `strtol`, `strtoul`.
- **Legal compatibility conclusion for Gate G1:** Under FSF GPL-3.0 §§5–7 and 10 interpretation (and Flipper Devices App Catalog policy), a relocatable module executing in the same address space and exchanging internal data structures across `149` symbols with a GPL-3.0 firmware kernel (with no linking exception) is treated as a combined work requiring GPL-3.0 compatibility. `149` dynamically resolved symbols are objective technical evidence of linkage, not a dispositive judicial determination. `LicenseRef-MITNC-1.0` Section 2 ("No Claude Exclusion") is a prohibited "further restriction" under GPL-3.0 §§7 and 10 if GPL applies, and root [LICENSE](../LICENSE) Section 0 prohibits distributing an incompatible combination.
- **Active owner-selected resolution path (`ce5a9dc`, MITNC retained):** Pursue a written GPL-3.0 §7 linking permission from Flipper Devices Inc. and/or written legal opinion from qualified IP counsel ([docs/mitnc_permissions_and_clearance_pack.md §1](mitnc_permissions_and_clearance_pack.md#1-gate-g1--flipper-zero-application-firmwareflipper_app--flippergotchifap)), deferring official Flipper Apps Catalog submission. If neither adequate basis is obtained, hold both affected source (where derivative status is unresolved) and prebuilt `flippergotchi.fap` from public distribution. Do **not** apply the superseded GPL conversion patch below.

### 3.4 Superseded Pre-Decision Staging Pack (`C:\fg\rc7_owner_decision_pack\`, SUPERSEDED / NOT APPROVED BY OWNER — DO NOT APPLY)

> **WARNING:** On 2026-12-28 (`ce5a9dc`), the repository owner retained `LicenseRef-MITNC-1.0` and **did NOT approve** the earlier GPL-3.0 conversion patches below. `C:\fg\rc7_owner_decision_pack\README_OWNER_DECISION_PACK.md` has been updated to mark every patch **`SUPERSEDED / NOT APPROVED BY OWNER (2026-12-28 — MITNC RETAINED)`**. Keep strictly outside Git as an immutable historical audit archive — **DO NOT APPLY**.

| Archived File | Historical Pre-Decision Role (`78dced9`) | Current Status (2026-12-28) | SHA-256 |
| --- | --- | --- | --- |
| `README_OWNER_DECISION_PACK.md` | Updated warning banner marking all GPL conversion patches superseded & pointing to `docs/mitnc_permissions_and_clearance_pack.md` | **Updated (`SUPERSEDED` notice recorded)** | `86231c07b625075e60bb4e4d31d9f0d16c20590a123239c5d1cf886babebb52d` |
| `proposed_firmware_flipper_app_LICENSE.txt` | Verbatim FSF GNU General Public License v3.0 (35,149 B) | **`SUPERSEDED / NOT APPROVED BY OWNER` — DO NOT APPLY** | `3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986` |
| `proposed_fap_gpl3_spdx.patch` | Proposed `GPL-3.0-or-later` SPDX headers for 50 FAP `.c`/`.h` files | **`SUPERSEDED / NOT APPROVED BY OWNER` — DO NOT APPLY** | `a1e3b15afa117b1281f6322269344e5c5e74431b13933fe35fea5702993cda65` |
| `fap_spdx_header_plan.json` | 50-file inventory (17,646 lines); proposed GPL SPDX strings not approved | **Historical inventory only — GPL SPDX strings `SUPERSEDED`** | `64a1d9e8421eac8653edc20abbcf1a4b7dd45373350394fc23f6e08e8ac9cc76` |
| `proposed_root_LICENSE_boundary.patch` | Proposed root `LICENSE` Section 0 carve-out patch | **`SUPERSEDED / NOT APPROVED BY OWNER` — DO NOT APPLY** | `0315a84b2a2765adf997c95a63f259824892851876585bbba238d0f2b4343915` |
| `proposed_g2_option_a_sdr_rx_gpl3.patch` | Proposed `GPL-3.0-or-later` conversion for `unified/components/sdr_rx/*` | **`SUPERSEDED / NOT APPROVED BY OWNER` — DO NOT APPLY** | `8c048137744a60c776090155a5f28624daa419989c418a47b87ea0d3e84af2cd` |

---

## 4. Whole-Source-Tree Clearance Audit (All Tracked Directories)

Per [docs/first_public_release.md](first_public_release.md) §3 RC7, clearance covers **the entire tracked source tree**, not merely the release ZIP allowlist. Every tracked entry is continuously audited by `python tools/check_source_provenance.py` (`0` uninventoried files, `0` unexpected SPDX headers, `9/9` vendor gitlinks verified in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)):

| Provenance Zone (`check_source_provenance.py`) | Tracked Entries | Code Files | Valid SPDX | Missing / Malformed SPDX | RC1 Binary? | Gate / Disposition |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| `s3_unified_sdr_rx` (`firmware/esp32_firmware/unified/components/sdr_rx/`) | 6 | 5 | 4 | 1 (`radio_guard.ld`) | Yes (`sdr_tx` compiled out) | **Gate G2 (OPEN — NO-GO)** |
| `s3_unified_clean_room` (all other `firmware/esp32_firmware/unified/`) | 52 | 29 | 28 | 1 (`no_tx.cmake`) | Yes | Clean-room original (`LicenseRef-MITNC-1.0`); links permissive ESP-IDF v6.1.1 (Gate G3 Apache-2.0 elected) |
| `flipper_app` (`firmware/flipper_app/`) | 54 | 50 | 0 | 50 | Yes | **Gates G1 & G4 (OPEN — `NO-GO`)**; MITNC retained — pursue permission/counsel clearance ([clearance pack §1](mitnc_permissions_and_clearance_pack.md#1-gate-g1--flipper-zero-application-firmwareflipper_app--flippergotchifap)) |
| `esp_sdr_bridge_overlay` (`firmware/esp32_firmware/sdr_bridge/`) | 3 | 2 | 0 | 2 | No (excluded) | **Advisory (Whole-Tree):** `flipper_bridge.h` `#include`s into GPL-3.0 `vendor/esp-sdr` `receiver.c`. Excluded from RC1 binaries; any combined bridge build must follow `GPL-3.0-or-later`. |
| `legacy_esp32_helpers` (`firmware/esp32_firmware/{rf_benchmark,uart_stress}/`, `firmware/usb_*`, firmware `.md`) | 9 | 4 | 0 | 4 | No (excluded) | Original diagnostic Arduino sketches & docs (`LicenseRef-MITNC-1.0`); excluded from RC1 binaries. |
| `host_tools_flipper_rpc` (dynamic AST zone for `tools/` & `analysis/`) | 5 -> 0 (`8062b60`) | 5 -> 0 | 0 | — | No (host only) | **Gate G5 (AST-Scanned):** Dynamically populated by `check_source_provenance.py` AST import scan (`ADVISORY` while >0 scripts import `flipper.*` in-process; transitions automatically to **`CLEAR`** and `host_tools_general` once P0-C host-tools commit `8062b60` merges). |
| `host_tools_general` (all other `tools/`) | 61 | 60 | 3 | 56 missing + 1 malformed (`package_rc1_release.py` trailing `.`) | No (host only) | Original host tools (`LicenseRef-MITNC-1.0`); uses stdlib + optional permissive PyPI libs (`pyserial` BSD-3, `bleak` MIT) + unbundled external CLIs (`esptool` GPL-2.0, `ufbt` GPL-3.0). |
| `analysis_scripts` (`analysis/`) | 39 | 38 | 0 | 38 | No (host only) | Original analysis/DSP/reporting scripts (`LicenseRef-MITNC-1.0`); optional `pyshark`/`tshark`, `cryptography`, `passlib`, `pycryptodome` unbundled. |
| `unit_tests` (`tests/`) | 51 | 43 | 2 | 41 | No (dev/CI) | Original stdlib unit tests and synthetic fixtures (`LicenseRef-MITNC-1.0`). |
| `docs_and_sbom` (`docs/`) | 39 | 0 | 0 | 0 | No (SBOM bundled) | Original documentation, 7 sanitized 128×64 Flipper UI screenshots, and SPDX 2.3 SBOM. |
| `examples_sanitized` (`examples/`) | 8 | 0 | 0 | 0 | Example ZIP | Original sanitized RC1 sample session (`LicenseRef-MITNC-1.0`). |
| `experiments_evidence` (`experiments/`) | 454 | 0 | 0 | 0 | No (raw gitignored) | Original sanitized experiment reports, manifests, and SVGs (`LicenseRef-MITNC-1.0`). |
| `learning_curriculum` (`learning/`) | 73 | 0 | 0 | 0 | No | Original lesson notes and synthetic self-check fixture (`LicenseRef-MITNC-1.0`). |
| `pentest_notes` (`pentest/`) | 5 | 0 | 0 | 0 | No | Historical design notes (`LicenseRef-MITNC-1.0`); intrusive actions excluded from RC1. |
| `ci_and_agent_config` (`.github/`, `.workbuddy-ai/`) | 6 | 0 | 0 | 0 | No | Original CI workflow and developer skill docs (`LicenseRef-MITNC-1.0`). |
| `root_repo_files` (13 root files) | 13 | 0 | 0 | 0 | `LICENSE`/`THIRD_PARTY_NOTICES.md` | Original governance, license, notices, and READMEs. |
| `vendor_gitlinks` + `vendor_readme` (`vendor/`) | 10 (`9` gitlinks + `README.md`) | 0 | 0 | 0 | No (all 9 uninitialized) | All 9 gitlink pins & upstream licenses verified in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) §6. |
| **Total Tracked Source Tree** | **888** | **236** | **37** | **198 missing + 1 malformed** | — | **100% Inventoried (`0` uninventoried); RC7 = `NO-GO` pending owner sign-off** |

---

## 5. Owner RC7 MITNC-Preserving Clearance Checklist (Mandatory Before P0-D / RC9 Publish)

- [ ] **Gate G1 (`firmware/flipper_app/` & `flippergotchi.fap`):** Send linking permission request to Flipper Devices Inc. and/or obtain written qualified IP-counsel review ([clearance pack §1](mitnc_permissions_and_clearance_pack.md#1-gate-g1--flipper-zero-application-firmwareflipper_app--flippergotchifap)), or record explicit distribution hold on affected source and `.fap`. (Official Flipper Apps Catalog deferred; prior GPL conversion patch `SUPERSEDED / NOT APPROVED`.)
- [ ] **Gate G2 (`unified/components/sdr_rx/*` incl. tracked `sdr_tx.c` & `k_tx_ladder[7]`):** Obtain written MITNC-compatible permission from `ESPARGOS/esp-sdr` (`3ab3b65`) & `jonathanmuller/NoModem` (`c47d28d`) authors ([clearance pack §2.2](mitnc_permissions_and_clearance_pack.md#22-ready-to-send-permission--dual-license-request-letters-esp-sdr--nomodem)), OR complete the 4-stage clean-room specification-driven rewrite + independent review + full hardware requalification (§2.3), OR hold/withhold affected source and binaries. (Prior GPL conversion patch `SUPERSEDED / NOT APPROVED`.)
- [x] **Gate G3 (`Mbed TLS 4.1.1` & `TF-PSA-Crypto 1.1.1`):** `Apache-2.0` formally elected in [docs/sbom_rc1.spdx.json](sbom_rc1.spdx.json) and [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
- [ ] **Gate G4 (Original-File SPDX Hygiene):** Verify `tools/package_rc1_release.py` line 4 trailing-period fix (`8062b60`, `0` malformed SPDX) and keep `SPDX-License-Identifier: LicenseRef-MITNC-1.0` strictly on confirmed 100% original files; add FAP 50-file SPDX headers **only after** Gate G1 clears.
- [ ] **Gate G5 & Whole-Tree Advisories:** After merging P0-C host-tools commit `8062b60` (`tools/flipper_serial_cli.py`), confirm `python tools/check_source_provenance.py --fail-on-g5-advisory` reports `gate_g5_status: CLEAR` (`0` in-process `flipper.*` imports in `tools/` & `analysis/`), clean up the unused legacy `sys.path.insert` in `tools/write_router_speed_test_config.py` if desired, and record public-tree disposition of excluded S2 `firmware/esp32_firmware/sdr_bridge/flipper_bridge.h`.
- [ ] **Optional `vendor/` Link-Only Conversion (Repo Hygiene Only — Not a License Cure):** Only if owner elects later, follow the non-destructive 7-step procedure in [clearance pack §4](mitnc_permissions_and_clearance_pack.md#4-optional-vendor-reference-submodule-conversion-plan-vendorreadmemd).
- [ ] **Post-Clearance Verification:** Update [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md), [docs/first_public_release.md](first_public_release.md), and `tools/generate_release_sbom.py`; regenerate and validate [docs/sbom_rc1.spdx.json](sbom_rc1.spdx.json); verify `python tools/check_source_provenance.py --fail-on-open-gates --fail-on-g5-advisory` exits `0`; rebuild and re-verify any modified binaries on clean CI.
