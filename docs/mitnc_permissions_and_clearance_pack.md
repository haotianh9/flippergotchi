# MITNC-Preserving RC7 Permissions, Counsel Brief, and Clearance Pack

**Owner Policy Decision (`ce5a9dc`, 2026-12-28):** Retain [`LicenseRef-MITNC-1.0`](../LICENSE) on rights-cleared original FlipperGotchi material. Earlier GPL-3.0 conversion patches staged outside Git in `C:\fg\rc7_owner_decision_pack\` are **`SUPERSEDED / NOT APPROVED BY OWNER`** and must **not** be applied.

**RC7 Distribution Status (2026-12-28): `NO-GO` — Repository remains PRIVATE with `0` public tags.**
This pack provides the actionable technical facts, ready-to-send rightsholder permission request letters, IP counsel review brief, rigorous clean-room specification protocol, and optional vendor-reference hygiene procedure required to pursue lawful MITNC-preserving clearance for **Gate G1** (`firmware/flipper_app/*`) and **Gate G2** (`firmware/esp32_firmware/unified/components/sdr_rx/*`), alongside **Gate G5** host-tool decoupling.

**Companion Authoritative Records:** [LICENSE](../LICENSE) · [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) · [RC7 Forensic Dossier](rc7_licensing_provenance_dossier.md) · [First Public Release (P0-C)](first_public_release.md) · [SPDX 2.3 SBOM](sbom_rc1.spdx.json) · [Provenance Checker](../tools/check_source_provenance.py)

> **Non-Legal-Advice & Integrity Notice:** Nothing in this document is formal legal advice, nor does this document by itself grant third-party rights or clear RC7. Every factual claim below is traced directly to verified repository commits, ELF symbol tables, and upstream license headers.
>
> **Strict Anti-Shortcuts Policy (`ce5a9dc`):**
> - **Direct GitHub distribution does NOT bypass GPL-3.0 obligations.** (`LicenseRef-MITNC-1.0` is a custom source-available license, not OSI open source; official Flipper Apps Catalog submission is deferred, and GitHub pre-release distribution still requires full rights clearance.)
> - **Moving an SDK outside the repository, requiring users to compile locally, or hosting in a separate repository does NOT by itself resolve copyright or GPL linkage questions.**
> - **Renaming macros/constants/sentinels, paraphrasing comments, deleting `vendor/` gitlinks, or citing low lexical token-overlap percentages is NOT a clean-room rewrite and does NOT cure derivation.**
> - **Distribution Hold Rule:** If neither documented rightsholder permission, qualified IP-counsel clearance, nor a verified independent implementation closes a gate, withhold the affected source and binaries from public distribution (or keep the entire repository private) until the owner explicitly approves a scope-reduced publication. Never silently substitute GPL or drop the Flipper UI without explicit owner approval.

---

## 1. Gate G1 — Flipper Zero Application (`firmware/flipper_app/*` & `flippergotchi.fap`)

### 1.1 Exact Verified Technical Facts

| Fact | Verified Value / Evidence |
| --- | --- |
| **Source Scope** | Exactly **`50` originally-authored `.c`/`.h` files** (`25` `.c`, `25` `.h`, `17,646` lines) plus `4` supporting files (`application.fam`, `flippergotchi.png`, `README.md`, `images/.gitkeep`). Complete 50-file table: [dossier §3.2](rc7_licensing_provenance_dossier.md#32-complete-50-file-inventory-firmwareflipper_appch--servicesch). |
| **Authorship & Git Lineage** | Single-owner git history from initial 12-line `ufbt` template commit `191d84e` (`2026-05-11`, `#include <furi.h>`, hello-world scaffold) through `f6c520c` (`50` commits on `flippergotchi.c`). |
| **Third-Party Code Overlap** | **`0%` lexical overlap** (24-token windows) across all **`49` `services/*.{c,h}` files** against both `vendor/ESP32Marauder` (`d9197cf`, verified `MIT`) and `vendor/flipperzero-wifi-marauder` (`13e9318`, verified `GPL-3.0-or-later`). `flippergotchi.c` shows `0%` overlap vs `ESP32Marauder` and `0.13%` vs `wifi_marauder_app.c` (only 2 instances of the idiomatic 4-line Flipper OTG power-enable retry loop). |
| **Build Tool vs Target SDK** | Built with `ufbt 0.2.6` (`GPL-3.0-or-later`, build tool only) against Flipper Zero Firmware SDK `f7` release **`1.4.3`** (API **`87.1`**, SDK ZIP SHA-256 `2e89e70c6b5770440cbf02f2ca01a2f8804e05ddb77f66afdd23ed2584740c7f`; upstream `flipperzero-firmware` reference commit `e459e2d939db7f292d7dcfe6935b8fb2641409e3`, **`GPL-3.0-or-later` with NO linking exception**). |
| **Compiled Binary & Dynamic Linkage** | Frozen CI `52178448469` `public_release` `flippergotchi.fap` (`283c3b9`, `157,856 B`, SHA-256 `5da073b925b186e4...`) is a relocatable ARM32 ELF (`ET_REL`, 13 sections including `.fapmeta`). Directly includes **`20` Flipper SDK headers** and references **`149` named `GLOBAL UND` symbols** (`130` Furi OS/HAL/GUI/Storage/wrapper + `19` libc symbols resolved at load time via Flipper firmware API `87.1`; `150` `UND` rows counting ELF null index `0`), executing in the shared address space of the GPL-3.0 Flipper firmware. |
| **License Tension** | `LicenseRef-MITNC-1.0` Section 2 ("No Claude Exclusion") restricts Anthropic, PBC and its Affiliates. Under FSF GPL-3.0 §§5–7 & 10 interpretation, a "further restriction" cannot be combined with a GPL-3.0 work without an applicable exception or legal basis that the `.fap` is not a derivative/combined work. Root [LICENSE](../LICENSE) §0 forbids distributing an incompatible combination. |
| **Current File SPDX State (Gate G4)** | `0/50` FAP `.c`/`.h` files carry `SPDX-License-Identifier` headers; `firmware/flipper_app/LICENSE` is absent. Do **not** add `LicenseRef-MITNC-1.0` headers until Gate G1 clearance is obtained. |
| **Catalog Scope** | Official Flipper Apps Catalog requires an OSI-approved open-source license; catalog submission is **deferred**. Target distribution is direct GitHub pre-release only, contingent on G1 clearance. |

*Evidentiary caveat:* The `149` dynamically resolved SDK symbols are objective factual evidence of runtime ABI linkage, not a dispositive judicial determination of copyright derivation.

---

### 1.2 Ready-to-Send Linking Permission Request Letter (Flipper Devices Inc.)

> **Recipient:** Flipper Devices Inc. Legal / Licensing Team (use official contact channel at `https://flipperzero.one/contacts` or Flipper Devices' published legal contact; do not commit personal or third-party email addresses into the public repository).
> **Attachments / Links to prepare when sending:** Copy of root [LICENSE](../LICENSE) (`LicenseRef-MITNC-1.0`), summary of the `50` original FAP files and `149` API `87.1` symbols ([dossier §3](rc7_licensing_provenance_dossier.md#3-gates-g1--g4--complete-file-by-file-forensic-audit-firmwareflipper_app)).

```text
Subject: Request for GPL-3.0 §7 Linking Permission / Clarification for Independent .fap Application (FlipperGotchi)

Date: <YYYY-MM-DD>
To: Legal / Licensing Team, Flipper Devices Inc. (https://flipperzero.one/contacts)
From: <Owner Full Name>, Copyright Holder of FlipperGotchi (<owner-email@example.invalid>)

Dear Flipper Devices Legal and Engineering Team,

I am the sole author and copyright holder of FlipperGotchi, an independently authored
Flipper Zero external application (.fap) that acts as a handheld controller and telemetry UI
for passive RF measurement and explicitly authorized low-power Wi-Fi/BLE laboratory tasks
running on an external ESP32-S3 companion board over UART.

Before making any public source or prebuilt .fap release on GitHub, I am writing to request
either (a) an explicit written GPL-3.0 Section 7 linking exception / additional permission,
or (b) written confirmation of Flipper Devices Inc.'s policy permitting independent .fap
applications to interface with the published Flipper Zero Furi API under my custom
source-available license.

1. Independent Authorship & Technical Linkage Facts
- FlipperGotchi's Flipper application (`firmware/flipper_app/`) consists of 50 originally
  authored C/H files (25 .c, 25 .h; 17,646 lines) written from scratch by a single author
  from an initial 12-line uFBT scaffold. Zero source code is copied from
  `flipperzero-firmware` or third-party GPL Flipper apps (audited 0% overlap on all 49
  `services/*.{c,h}` modules).
- The application is built using `ufbt 0.2.6` against the published Flipper Zero `f7` SDK
  `1.4.3` (API `87.1`, reference commit `e459e2d`).
- The compiled `flippergotchi.fap` is a standard relocatable ARM32 ELF (`ET_REL`) that
  includes 20 public SDK headers and resolves 149 named `GLOBAL UND` symbols exclusively
  through the firmware's published dynamic API `87.1` symbol table (130 Furi/HAL/GUI/
  Storage/wrapper symbols and 19 libc symbols).
- FlipperGotchi does NOT redistribute Flipper Zero firmware images (`full.bin`), SDK archives,
  or modified Flipper firmware; users install `flippergotchi.fap` onto their own Flipper Zero.

2. Transparent Disclosure of License Terms (`LicenseRef-MITNC-1.0`)
- I intend to retain my custom source-available license, `LicenseRef-MITNC-1.0` (full text
  attached), on my original FlipperGotchi source code and compiled `flippergotchi.fap`.
- `LicenseRef-MITNC-1.0` grants MIT-style permissions to the public EXCEPT Section 2 ("No
  Claude Exclusion"), which reserves all rights against Anthropic, PBC, its affiliates, and
  its models/pipelines. Section 0 explicitly respects all third-party licenses and does not
  restrict any rights granted independently by Flipper Devices Inc.
- Because `LicenseRef-MITNC-1.0` is a custom source-available license and NOT an OSI-approved
  open-source license, I am NOT requesting inclusion in the official Flipper Apps Catalog.
  Distribution would be strictly via a direct GitHub repository/pre-release with full
  attribution to Flipper Devices Inc.

3. Specific Request
Because `flipperzero-firmware` is licensed under GNU GPL-3.0-or-later without a published
linking exception, and Section 2 of `LicenseRef-MITNC-1.0` would constitute a "further
restriction" under GPL-3.0 §§7 and 10 if a dynamically loaded `.fap` were treated as a
combined work of the firmware:

Could Flipper Devices Inc. grant an explicit written GPL-3.0 §7 additional linking
permission (or confirm an existing official exception covering the public Furi API table)
allowing distribution of the independently authored `firmware/flipper_app/` source code and
compiled `flippergotchi.fap` binaries under `LicenseRef-MITNC-1.0`, when dynamically linked
solely through the published Flipper Zero Furi API?

If third-party contributor copyrights in `flipperzero-firmware` limit Flipper Devices Inc.'s
ability to grant a broad §7 exception, I would also appreciate clarification of which SDK
headers or API boundaries Flipper Devices Inc. owns or controls under CLA.

Until this licensing boundary is clearly resolved (via written permission or qualified legal
counsel review), I am holding all public distribution of the FlipperGotchi `.fap` source and
prebuilt binaries.

Thank you very much for your time, your hardware ecosystem, and your consideration.

Sincerely,
<Owner Full Name>
FlipperGotchi Maintainer
<owner-email@example.invalid>
<GitHub Repository URL (private pending clearance)>
```

---

### 1.3 Ready-to-Send IP Counsel Review Brief (Gate G1)

> **Purpose:** Concise legal-intake brief for qualified copyright / open-source IP counsel if Flipper Devices Inc. declines, does not respond, or cannot cover non-CLA third-party contributors.
> **Evidence Bundle to Provide to Counsel:**
> 1. Root [`LICENSE`](../LICENSE) (`LicenseRef-MITNC-1.0`).
> 2. [`docs/rc7_licensing_provenance_dossier.md`](rc7_licensing_provenance_dossier.md) (§3: 50-file lineage table, 20 included SDK headers, 149 `GLOBAL UND` symbol inventory).
> 3. [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) (§§1–3).
> 4. Exact Flipper SDK `1.4.3` (`f7`, API `87.1`) headers included by `firmware/flipper_app/` (`20` headers) plus `arm-none-eabi-readelf -Ws` dump of `flippergotchi.fap`.

```text
CONFIDENTIAL — ATTORNEY-CLIENT PRIVILEGED REQUEST FOR LEGAL OPINION

Matter:        Copyright & GPL-3.0 Compatibility Review — FlipperGotchi (.fap) under LicenseRef-MITNC-1.0
Client:        <Owner Full Name> (Sole Author & Copyright Holder, FlipperGotchi)
Target Scope:  firmware/flipper_app/ (50 original C/H files, 17,646 lines) & prebuilt flippergotchi.fap (ET_REL)
Distribution:  Direct GitHub pre-release (NOT official Flipper Apps Catalog)

I. EXECUTIVE SUMMARY OF FACTS
- Client authored 50 C/H files from scratch (single-author git history from a 12-line uFBT
  scaffold; 0% code overlap with third-party GPL Marauder services; 0.13% overlap in main
  app limited to two 4-line idiomatic OTG power-enable retry loops).
- Client wishes to distribute the original application under a custom source-available
  license (`LicenseRef-MITNC-1.0`), which adds a field/party restriction (Section 2: "No
  Claude Exclusion" excluding Anthropic, PBC and its affiliates).
- The app compiles with `ufbt 0.2.6` against Flipper Zero Firmware SDK `f7` v1.4.3 (API 87.1,
  `GPL-3.0-or-later`, no published linking exception), includes 20 SDK headers, and produces
  a relocatable ARM32 ELF (`ET_REL`, 157,856 B) with 149 named `GLOBAL UND` symbols resolved
  at runtime inside the Flipper Zero firmware's address space. No Flipper firmware binary is
  bundled or redistributed.

II. SPECIFIC LEGAL QUESTIONS FOR COUNSEL
1. Dynamic ABI Linkage vs. Derivative / Combined Work (GPL-3.0 §§0, 5, 7, 10):
   Under applicable copyright law (including functional-interface / interoperability doctrine)
   and GPL-3.0, does an independently authored `.fap` (`ET_REL`) dynamically resolving 149
   public Furi API `87.1` symbols in the Flipper firmware's shared address space constitute
   a copyright derivative work or "covered work" of `flipperzero-firmware`, or an independent
   work that may lawfully be distributed under `LicenseRef-MITNC-1.0` without Flipper
   Devices' permission?
2. Header Inclusion & Compiled Artifacts (`20` SDK Headers):
   Do any of the 20 directly included Flipper SDK `1.4.3` headers contain copyrightable
   expression (e.g., inline functions, non-trivial macros, or data structures beyond purely
   functional ABI declarations) that becomes embedded in compiled `flippergotchi.fap` object
   code? Does that create a material legal difference between:
   (a) distributing prebuilt `flippergotchi.fap` binaries + source; vs.
   (b) distributing source code (`firmware/flipper_app/*.{c,h}`) only (acknowledging that
       merely requiring end-users to compile locally or hosting the SDK externally does NOT
       cure derivative status if the source itself is deemed derivative)?
3. Scope of a Flipper Devices Inc. GPL-3.0 §7 Permission (if requested/obtained):
   If Flipper Devices Inc. issues a written GPL-3.0 §7 linking exception, does third-party
   contributor copyright in `flipperzero-firmware` (absent full contributor CLA/assignment)
   leave residual infringement risk for any of the 149 called API symbols or 20 headers?
4. Risk Assessment & Mandatory Notices:
   If counsel concludes MITNC distribution is legally defensible (for source-only or source +
   `.fap`), what specific copyright/license boundary notices, header disclosures, and
   distribution boundaries are required to stay compliant with root `LICENSE` §0?
5. Distribution-Hold Fallback Scope:
   If neither rightsholder permission nor a clean legal basis supports MITNC distribution of
   `firmware/flipper_app/`, confirm the exact withholding scope required to avoid exposure
   (source files, Git history refs during RC6 cleanup, prebuilt `.fap`, and build workflows)
   should the owner choose either to keep the entire repository private or to approve a
   separate reduced-scope public release.
```

---

### 1.4 Gate G1 Closure Criteria & Fallback Matrix

| Outcome | Required Written Record | Resulting Action |
| --- | --- | --- |
| **G1-Pass (Rightsholder Permission)** | Written GPL-3.0 §7 linking permission from Flipper Devices Inc. (covering the relevant SDK/API scope, archived with date and counsel/owner sign-off). | Retain `LicenseRef-MITNC-1.0` on `firmware/flipper_app/`; add `SPDX-License-Identifier: LicenseRef-MITNC-1.0` to all 50 FAP C/H files (closes G4); cite exact permission grant in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) and [docs/sbom_rc1.spdx.json](sbom_rc1.spdx.json); keep Flipper Apps Catalog deferred. |
| **G1-Pass (Qualified IP Counsel Opinion)** | Written opinion from qualified IP counsel confirming lawful MITNC distribution for the exact approved surface (source + `.fap`, or source-only). | Follow counsel's exact scope and notice requirements; never ship prebuilt `.fap` if counsel clears source-only. |
| **G1-Hold (Unresolved)** | No sufficient permission or counsel opinion obtained. | **Maintain `NO-GO` distribution hold** on both affected source (where derivative status is unresolved) and prebuilt `flippergotchi.fap`. Keep repository private unless owner explicitly approves a clearly reduced public scope (never silently substitute GPL or drop the Flipper UI). |

---

## 2. Gate G2 — ESP32-S3 SDR Adapter (`firmware/esp32_firmware/unified/components/sdr_rx/*`)

### 2.1 Exact Verified Technical Facts & `sdr_tx.c` Source-Tree Boundary

| Fact | Verified Value / Evidence |
| --- | --- |
| **Tracked File Scope (`6` files)** | `sdr_rx.c` (399 L, 2,165 tokens), `include/sdr_rx.h` (114 L, 372 tokens), `sdr_tx.c` (669 L, 4,814 tokens), `include/sdr_tx.h` (147 L, 528 tokens), `radio_guard.ld` (9 L), `CMakeLists.txt` (6 L). Full audit: [dossier §2](rc7_licensing_provenance_dossier.md#2-gate-g2--deep-file-by-file-forensic-provenance-audit-unifiedcomponentssdr_rx). |
| **Verified Upstream Pins & File Licenses** | (1) [`ESPARGOS/esp-sdr`](https://github.com/ESPARGOS/esp-sdr/tree/3ab3b65bb62f2d9427ee33c2c3b627427e729294) commit **`3ab3b65bb62f2d9427ee33c2c3b627427e729294`** (`3ab3b65`) — **`GPL-3.0-or-later`** (`README.md`: *"The capture mechanism itself is not covered by copyright, only this code is. You are free to implement it independently under any license."*).<br>(2) [`jonathanmuller/NoModem`](https://github.com/jonathanmuller/NoModem/tree/c47d28d62d4e1b0a96826e987c8fd857d81acecb) commit **`c47d28d62d4e1b0a96826e987c8fd857d81acecb`** (`c47d28d`) — repository root is `AGPL-3.0-or-later` (due to `srsRAN`), **but every file under `components/esp_sdr/` explicitly carries `SPDX-License-Identifier: GPL-3.0-or-later`** (`third_party/README.md`: *"`components/esp_sdr` stays GPL-3.0-or-later"*). **Zero** `NoModem` `AGPL-3.0` cellular/srsRAN code is used or linked anywhere in FlipperGotchi. |
| **Tier 1 (Original FlipperGotchi)** | Exclusive RF lease arbiter (`radio_hal`), register snapshot & full PHY/MAC coexistence teardown (`d04d943f`), multi-frame session API, `fg_dsp` IQ statistics, fail-closed TX gate/selftest, and clean-room 3GPP synthetic waveform generators. |
| **Tier 2 (Uncopyrightable Hardware Facts & Vendor ABI)** | Fixed ESP32-S3 silicon MMIO registers (`0x60033d5c`, `0x60033d64`, `0x60033d90`, `0x6001c02c`, `SENSITIVE_INTERNAL_SRAM_USAGE_3_REG`, RFPLL `0x62` / LO divider `0x65`), fixed SRAM dump-bank memory aperture (`0x3fcb0000..0x3fce0000` DRAM / `0x403a0000..0x403d0000` IRAM), 10-bit IQ sample bitfield layout, and Espressif mask-ROM / `librftest.a` (`Apache-2.0`) C ABI symbol names. |
| **Tier 3 (Documented Expressive Touchpoints Requiring Clearance)** | (1) Arbitrary software sentinel `DUMP_SENTINEL = 0xa5a0055aU` (`sdr_rx.c:41`) matching `esp-sdr` (`0xa5a0055au`) & `NoModem` (`SENTINEL 0xa5a0055aU`).<br>(2) `cmd_parse` link stub and comment (`sdr_rx.c:77-85`) paralleling `esp-sdr/.../esp32s3/receiver.c:95-102` (`46`-token longest match).<br>(3) Macro vocabulary (`DUMP_CTRL_*`, `DUMP_CONFIG_*`, `DAC_TRIG_REG`, `RFPLL_*`, `AGC_*`, `CAL_CHANNEL_MHZ`) and `extern` prototype block ordering/parameter names (`sdr_rx.c:32-75`, `sdr_tx.c:34-75`, `36`-token longest match vs `NoModem/components/esp_sdr/src/esp_sdr_priv.h`), plus `radio_guard.ld` filename/3-assert layout.<br>(4) Direct 4-call Wi-Fi PHY power-up idiom (`sdr_rx.c:160-163`, `sdr_tx.c:447-450`) paralleling `NoModem/components/esp_sdr/src/esp_sdr.c` `radio_up()`.<br>(5) `sdr_tx.c:83-90` **`k_tx_ladder[7]`** (see explicit handling below). |
| **Explicit `sdr_tx.c` (`k_tx_ladder[7]`) Handling** | In both `public_unified` and `rx_only` binaries, `FG_SDR_TX_COMPILED == 0` compiles out the TX execution path and `k_tx_ladder[7]` (`{0,0}, {16,0}, {32,0}, {48,0}, {49,0}, {81,0}, {82,0}` — weakest 7 gain pairs from Espressif's `phy_tx_gain.o .rodata`, reversed and documented in `NoModem/components/esp_sdr/src/esp_sdr_tx.c`), and `no_tx.cmake` verifies `0` SDR TX symbols in compiled ELFs. **However, `sdr_tx.c` and `include/sdr_tx.h` remain present in the tracked Git source tree** (and `sdr_tx_selftest()` remains compiled). Therefore, publishing the repository source tree exposes `sdr_tx.c` and `k_tx_ladder[7]`. **Gate G2 clearance MUST explicitly resolve `sdr_tx.c` and `include/sdr_tx.h` before public source release** — binary compile-out alone does NOT clear public source distribution. |

---

### 2.2 Ready-to-Send Permission / Dual-License Request Letters (`esp-sdr` & `NoModem`)

> **Important:** Send both letters (to `ESPARGOS/esp-sdr` maintainers and to the `jonathanmuller/NoModem` author) because `NoModem/components/esp_sdr` itself builds upon `ESPARGOS/esp-sdr` (via `esp-sdr-zephyr`). Record any contributor-ownership caveats in replies (if additional contributors hold copyright on referenced files, their consent or a clean-room rewrite is also required).

#### Letter 2A — To the `ESPARGOS/esp-sdr` Authors / Maintainers

```text
Subject: Attribution & MITNC-Compatible Permission Inquiry for Independent ESP32-S3 SDR Adapter (FlipperGotchi)

Date: <YYYY-MM-DD>
To: Authors / Maintainers of ESPARGOS/esp-sdr (https://github.com/ESPARGOS/esp-sdr)
From: <Owner Full Name>, Maintainer of FlipperGotchi (<owner-email@example.invalid>)

Dear ESPARGOS / esp-sdr Authors,

Thank you for your pioneering ESP32-S3 raw-IQ capture research and documentation in
`ESPARGOS/esp-sdr` (pinned commit `3ab3b65bb62f2d9427ee33c2c3b627427e729294`, licensed
under `GPL-3.0-or-later`).

I am the author of FlipperGotchi, an ESP32-S3 unified passive RF measurement and low-power
Wi-Fi/BLE lab firmware. Before making any public release, I conducted a full provenance
audit of my `components/sdr_rx/` module (`sdr_rx.c`, `include/sdr_rx.h`, `radio_guard.ld`),
which implements an exclusive-lease, no-reboot coexistence RX adapter alongside ESP-IDF
`esp_wifi` and NimBLE.

1. Acknowledgment of Your License & README Statement
- I fully acknowledge that `ESPARGOS/esp-sdr` (`3ab3b65`) is licensed under
  `GPL-3.0-or-later`, and I preserve explicit attribution and commit pins in
  `THIRD_PARTY_NOTICES.md` and our source headers.
- I noted the helpful clarification in your `README.md`: "The capture mechanism itself is
  not covered by copyright, only this code is. You are free to implement it independently
  under any license."
- However, because I studied your repository during development, my provenance audit
  honestly identified a few small non-hardware expressive touchpoints in my own C files:
  * Arbitrary software sentinel constant `0xa5a0055aU` (`sdr_rx.c:41`) matching your
    `0xa5a0055au`;
  * The 7-line `cmd_parse()` link stub required by Espressif `librftest.a` (`sdr_rx.c:77-85`);
  * Linker guard assertion layout in `radio_guard.ld` reserving the three 64 KiB dump banks
    (`0x3fcb0000..0x3fce0000` DRAM / `0x403a0000..0x403d0000` IRAM).

2. Transparent Disclosure of My Project License (`LicenseRef-MITNC-1.0`)
- I intend to retain my custom source-available license, `LicenseRef-MITNC-1.0` (full text
  attached), on my original FlipperGotchi firmware.
- `LicenseRef-MITNC-1.0` is MIT-like except Section 2 ("No Claude Exclusion"), which
  reserves rights against Anthropic, PBC and its affiliates. Because Section 2 is a further
  restriction incompatible with `GPL-3.0-or-later` §§7 and 10, I will NOT distribute any
  GPL-derived code under `LicenseRef-MITNC-1.0`.

3. Specific Request
Would you be willing to grant written permission (or a permissive/MIT dual-license grant)
covering those documented touchpoints in `ESPARGOS/esp-sdr` (`3ab3b65`) — and confirm that
FlipperGotchi's independently authored coexistence RX adapter may be distributed under
`LicenseRef-MITNC-1.0` with full attribution to `ESPARGOS/esp-sdr`?

If you prefer not to grant permission under `LicenseRef-MITNC-1.0` (or if multiple
contributors hold rights in the relevant files), I completely respect your decision and
will either execute a formal clean-room specification-driven rewrite or withhold
`components/sdr_rx/` from public distribution.

Thank you very much for your research and for considering this request.

Sincerely,
<Owner Full Name>
FlipperGotchi Maintainer
<owner-email@example.invalid>
<GitHub Repository URL (private pending clearance)>
```

#### Letter 2B — To the `jonathanmuller/NoModem` Author (`components/esp_sdr`)

```text
Subject: Attribution & MITNC-Compatible Permission Inquiry Regarding NoModem `components/esp_sdr` Findings (FlipperGotchi)

Date: <YYYY-MM-DD>
To: Jonathan Muller / Maintainer of jonathanmuller/NoModem (https://github.com/jonathanmuller/NoModem)
From: <Owner Full Name>, Maintainer of FlipperGotchi (<owner-email@example.invalid>)

Dear Jonathan,

Thank you for your excellent ESP32-S3 SDR engineering work in `jonathanmuller/NoModem`
(pinned commit `c47d28d62d4e1b0a96826e987c8fd857d81acecb`).

I am the author of FlipperGotchi, an ESP32-S3 unified passive RF measurement and low-power
Wi-Fi/BLE lab firmware. Before making any public release, I completed a file-by-file
forensic provenance audit of my `firmware/esp32_firmware/unified/components/sdr_rx/`
directory (`sdr_rx.c`, `include/sdr_rx.h`, `sdr_tx.c`, `include/sdr_tx.h`,
`radio_guard.ld`, `CMakeLists.txt`).

1. Exact Provenance & License Acknowledgment
- I verified and documented in `THIRD_PARTY_NOTICES.md` that every file under your
  `components/esp_sdr/` directory explicitly carries `SPDX-License-Identifier: GPL-3.0-or-later`
  (separate from NoModem's `AGPL-3.0-or-later` srsRAN/LTE stack). Zero `AGPL-3.0` cellular
  or srsRAN code from NoModem is used or linked anywhere in FlipperGotchi.
- My `components/sdr_rx/` implements a separate exclusive-lease coexistence engine with
  full register save/restore teardown for ESP-IDF `esp_wifi` + NimBLE. However, because I
  read `NoModem/components/esp_sdr/` during development, my audit candidly flagged the
  following expressive/structural touchpoints:
  * Arbitrary sentinel `DUMP_SENTINEL = 0xa5a0055aU` (`sdr_rx.c:41`);
  * Macro naming conventions (`DUMP_CTRL_*`, `DUMP_CONFIG_*`, `DAC_TRIG_REG`, `RFPLL_*`,
    `AGC_*`, `CAL_CHANNEL_MHZ`) and `extern` ROM/`librftest.a` prototype ordering and
    parameter names (`sdr_rx.c:32-75`, `sdr_tx.c:34-75`) paralleling `esp_sdr_priv.h`;
  * `radio_guard.ld` filename and 3-assert SRAM dump-bank layout;
  * Direct 4-call Wi-Fi PHY bring-up sequence (`sdr_rx.c:160-163`, `sdr_tx.c:447-450`)
    paralleling `esp_sdr.c` `radio_up()`;
  * `sdr_tx.c` (`k_tx_ladder[7]`: `{0,0}, {16,0}, {32,0}, {48,0}, {49,0}, {81,0}, {82,0}`,
    weakest 7 gain pairs derived from Espressif `phy_tx_gain.o .rodata` as documented in
    `esp_sdr_tx.c`) — note that all SDR TX execution is compiled OUT of FlipperGotchi's
    public binaries (`FG_SDR_TX_COMPILED=0`), but `sdr_tx.c` and `include/sdr_tx.h` remain
    in our tracked source tree.

2. Transparent Disclosure of My Project License (`LicenseRef-MITNC-1.0`)
- I intend to retain my custom source-available license, `LicenseRef-MITNC-1.0` (full text
  attached), on my original FlipperGotchi source code and binaries.
- `LicenseRef-MITNC-1.0` grants MIT-style permissions EXCEPT Section 2 ("No Claude
  Exclusion"), restricting Anthropic, PBC and its affiliates. Because Section 2 is a
  further restriction incompatible with `GPL-3.0-or-later` §§7 and 10, I will NOT
  distribute any GPL-derived code under `LicenseRef-MITNC-1.0` without explicit clearance.

3. Specific Request
Would you be willing to grant written permission (or a permissive/MIT dual-license grant)
for your copyrightable contributions in `NoModem/components/esp_sdr/` (`c47d28d`) covering
the touchpoints above — including both RX (`sdr_rx.{c,h}`, `radio_guard.ld`) and tracked
source (`sdr_tx.{c,h}` including `k_tx_ladder[7]`) — allowing distribution of
FlipperGotchi's `components/sdr_rx/` under `LicenseRef-MITNC-1.0` with full attribution
and commit links to `NoModem` and `ESPARGOS/esp-sdr`?

(I am sending a parallel request to the `ESPARGOS/esp-sdr` maintainers to cover upstream
rights.) If you prefer not to grant permission under `LicenseRef-MITNC-1.0`, I fully
respect your choice and will either perform a formal clean-room specification-driven
rewrite or withhold the affected files from public distribution.

Thank you very much for your open hardware research and your time.

Sincerely,
<Owner Full Name>
FlipperGotchi Maintainer
<owner-email@example.invalid>
<GitHub Repository URL (private pending clearance)>
```

---

### 2.3 Alternative Path: True Clean-Room Specification-Driven Rewrite Protocol (Gate G2)

If rightsholder permission from **all** relevant copyright holders (`ESPARGOS/esp-sdr` and `jonathanmuller/NoModem`, plus any co-contributors) is declined, unreachable, or incomplete, the **only** MITNC-preserving technical route to ship `components/sdr_rx/` is a **true two-team clean-room specification-driven rewrite** audited by an independent reviewer (and IP counsel, if engaged).

> **What is STRICTLY NOT a Clean-Room Rewrite:**
> - **NOT** renaming `DUMP_SENTINEL` (`0xa5a0055aU` -> another magic number) in place;
> - **NOT** renaming macros (`DUMP_CTRL_REG` -> `FG_MAC_CAP_CTRL`), shuffling `extern` lines, or rewriting comments inside the existing `sdr_rx.c` / `sdr_tx.c` files;
> - **NOT** deleting `vendor/esp-sdr` or `vendor/NoModem` gitlinks;
> - **NOT** relying on low `k=24` token-overlap percentages alone.
> In-place edits by an author who previously read `esp-sdr` / `NoModem` do not break copyright derivation.

#### Rigorous 4-Stage Clean-Room Specification Protocol

1. **Stage 1 — Factual Hardware & Functional Specification ("Specification Team"):**
   - Produce a standalone **Hardware Interface & Functional Specification** (`spec_s3_iq_adapter.md`, reviewed before handoff) grounded strictly in **lawful, verifiable hardware and SDK facts**:
     * Official Espressif ESP32-S3 Technical Reference Manual and ESP-IDF `v6.1.1` public/SDK headers (`soc/sensitive_reg.h`, `esp_phy_init.h`, `heap_memory_layout.h`, `soc/soc.h`, `esp_private/periph_ctrl.h`, `esp_private/regi2c_ctrl.h`).
     * Lawful independent hardware verification & binary symbol inspection of Espressif's own `Apache-2.0` precompiled libraries (`librftest.a`, `libphy.a`) shipped in ESP-IDF `v6.1.1` (e.g., `xtensa-esp32s3-elf-nm` confirming required linker ABI symbols and `phy_tx_gain.o` tables if TX is ever included) plus physical bench probing on owned ESP32-S3 hardware.
     * Purely factual behavioral invariants: register addresses and bit positions, fixed SRAM bank physical bounds (`0x3fcb0000..0x3fce0000` DRAM / `0x403a0000..0x403d0000` IRAM), sample word bit packing (`I`/`Q` 10-bit signed layout), RFPLL/LO lock envelope, exclusive `radio_hal` lease contract, register save/restore coexistence invariants, and API signatures required by `app_main.c` / `fg_dsp`.
   - **Strict Specification Exclusion Rules:** The specification MUST contain **zero** source code from `esp-sdr` or `NoModem`, **zero** upstream comments/macro vocabularies/variable names, **zero** upstream arbitrary sentinel values, and **zero** copied code structure.
2. **Stage 2 — Independent / Counsel Audit of the Specification:**
   - An independent reviewer (and qualified IP counsel where required) inspects the specification to certify it contains strictly uncopyrightable hardware facts, vendor ABI facts, and functional requirements before handing it across the wall.
3. **Stage 3 — Zero-Exposure Clean-Room Implementation ("Clean-Room Implementer"):**
   - An implementer with **verifiably zero prior access** to `vendor/esp-sdr`, `vendor/NoModem`, or the prior `components/sdr_rx/*` source files writes a brand-new `components/sdr_rx/` strictly from the audited specification, ESP-IDF `v6.1.1` headers, and live ESP32-S3 hardware testing.
   - Maintain dated provenance records: implementer non-exposure attestation, spec version hash, clean-room commit log, and hardware test logs.
4. **Stage 4 — Independent Provenance Verification & Full Hardware Requalification:**
   - Independent reviewer audits the new implementation against the spec and runs provenance screening + `tools/check_source_provenance.py`.
   - Full 6-job pinned CI rebuild (`public_unified`, `rx_only`, `public_release` FAP), `no_tx.cmake` symbol verification (`0` TX symbols in `rx_only`, `0` SDR TX symbols in `public_unified`), `_bss_end >= 57,000 B` margin check, and full live hardware / endurance requalification (`>= 60,000 B` internal free heap floor, Wi-Fi CSI `0`-ramp post-SDR restore) are mandatory before release.

#### Explicit Disposition Options for `sdr_tx.c` & `k_tx_ladder[7]`

Because `sdr_tx.c` and `include/sdr_tx.h` are present in the tracked source tree even though `FG_SDR_TX_COMPILED == 0` compiles out TX execution and `k_tx_ladder[7]` from public binaries, Gate G2 MUST record one of three explicit dispositions for `sdr_tx.{c,h}` before any public source publication:

1. **Permission Granted:** Written permission from `NoModem` author (and `esp-sdr` if applicable) expressly covers `sdr_tx.{c,h}` and `k_tx_ladder[7]`.
2. **Independent Clean-Room Derivation:** Clean-room Stage 1–3 independently verifies the Espressif `Apache-2.0` `libphy.a` (`phy_tx_gain.o`) hardware table and reimplements `sdr_tx.{c,h}` under documented clean-room provenance + counsel review.
3. **Public Source Withholding (Preserve Private Lab Research):** Keep complete `sdr_tx.{c,h}` in the protected private local research archive and exclude `sdr_tx.c` / `k_tx_ladder[7]` from the public release tree and public Git history during P0-D/RC6 sanitation (replacing public-tree references with a clean minimal `build_disabled` stub verified across all 6 CI jobs, only after explicit owner scope approval).

---

### 2.4 Advisory Boundary: Historical S2 ESP-SDR Bridge Overlay (`firmware/esp32_firmware/sdr_bridge/`)

`firmware/esp32_firmware/sdr_bridge/` (`flipper_bridge.h`, `apply_overlay.py`, `sdkconfig.defaults.flipper`) is **excluded from all RC1 public binaries**, but remains in the tracked source tree. Because `flipper_bridge.h` is designed to be `#include`d directly into `GPL-3.0-or-later` `vendor/esp-sdr/main/targets/esp32s2/receiver.c` and calls upstream static functions:
- Never claim `LicenseRef-MITNC-1.0` over any compiled S2 ESP-SDR bridge binary (any combined binary must follow `GPL-3.0-or-later`).
- Before flipping the repository public, the owner must explicitly decide whether to: (a) seek permission from `ESPARGOS/esp-sdr` covering the bridge overlay, (b) keep the excluded S2 overlay outside the public source tree (retained in the protected local private archive), or (c) address its standalone source boundary with IP counsel.

---

## 3. Gate G5 (Host Python Decoupling) & Gate G4 (Original-File SPDX Hygiene)

### 3.1 Gate G5 — Removing In-Process GPL `flipper.storage` Imports

Per [docs/first_public_release.md](first_public_release.md) §3 P0-C, five optional host developer scripts historically added user-installed `~/.ufbt/current/scripts` to `sys.path` and executed `from flipper.storage import FlipperStorage` (`GPL-3.0-or-later`) in-process:
- `tools/archive_flipper_data.py`
- `tools/blind_flash_v08_via_flipper.py`
- `tools/fgflipper.py`
- `tools/push_v08_release_to_flipper.py`
- `tools/run_flippergotchi_action.py`

**MITNC-Preserving Decoupling Architecture (`8062b60`):**
- All 5 scripts above are decoupled onto an independent MITNC-original `pyserial` Flipper CLI helper (`tools/flipper_serial_cli.py`, `FlipperSerialClient`, stdlib + `pyserial` BSD-3-Clause, handling control/list/walk/stat/size/exist/mkdir/remove/md5 natively and releasing/reopening the serial port around clean external subprocess calls to the user's separately installed `~/.ufbt/current/scripts/storage.py` when `send_file`/`receive_file` transfer is needed; never bundled; verified by `tests/test_mitnc_g5_decoupling.py` and live read-only `COM5` check). *(Minor future hygiene note: `tools/write_router_speed_test_config.py` has `0` `flipper` imports and only an unused legacy `sys.path.insert` line.)*
- **Automated Enforcement:** [`tools/check_source_provenance.py`](../tools/check_source_provenance.py) runs a Python AST scan across **every** tracked `.py` file under `tools/` and `analysis/` (detecting `import flipper`, `from flipper...`, and dynamic `importlib.import_module("flipper...")` / `__import__("flipper...")` calls while ignoring comments, docstrings, and external CLI strings):
  - Reports **`gate_g5_status: "CLEAR"`** once `0` in-process imports exist across `tools/` and `analysis/`.
  - Reports **`gate_g5_status: "ADVISORY"`** (with exact file, line, and import statement) if any in-process import remains.
  - Supports `--fail-on-g5-advisory` as a strict CI/release guard once `8062b60` merges onto `master`.

### 3.2 Gate G4 — Original-File SPDX Discipline

Per `ce5a9dc` P0-C:
- Keep all third-party copyright and license notices intact.
- Fix malformed SPDX tags on confirmed 100% original files (e.g., trailing period on `tools/package_rc1_release.py` line 4: `LicenseRef-MITNC-1.0.` -> `LicenseRef-MITNC-1.0`).
- Add `SPDX-License-Identifier: LicenseRef-MITNC-1.0` **only** to files confirmed 100% original after provenance verification.
- **NEVER** place `LicenseRef-MITNC-1.0` SPDX headers onto copied GPL material, and **hold** SPDX additions on the `50` `firmware/flipper_app/*.{c,h}` files until Gate G1 is resolved.

---

## 4. Optional Vendor Reference Submodule Conversion Plan (`vendor/README.md`)

> **CRITICAL DISCLAIMER — REPOSITORY HYGIENE ONLY, NOT A LICENSE CURE:**
> All nine `vendor/` gitlinks are already **optional and uninitialized** in clean clones and 6/6 CI jobs (`submodules: false`). Converting them to link-only pinned references is **NOT required** merely because upstream projects are GPL/AGPL, and **does NOT resolve Gate G1 or Gate G2** (deleting a gitlink does not alter SDK linkage or copyright derivation). Execute this procedure **only** if the owner explicitly decides that link-only references improve public repository layout or dependency-audit clarity.

### 4.1 Complete Pinned Inventory to Preserve Verbatim (100% Attribution & Exact SHAs)

Every URL, exact 40-character commit SHA, upstream license, and research role below MUST be preserved verbatim in [`vendor/README.md`](../vendor/README.md) and [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) if link-only migration is elected:

| Local Path (`vendor/...`) | Upstream Repository URL | Exact Pinned 40-Char SHA | Short SHA | Verified Upstream License | Research Role |
| --- | --- | --- | --- | --- | --- |
| `vendor/flipperzero-firmware` | `https://github.com/flipperdevices/flipperzero-firmware.git` | `e459e2d939db7f292d7dcfe6935b8fb2641409e3` | `e459e2d` | `GPL-3.0-or-later` | Flipper Zero Furi API & FAP SDK reference (Gate G1) |
| `vendor/unleashed-firmware` | `https://github.com/DarkFlippers/unleashed-firmware.git` | `a96dd64d3520d7643b58e633ab7a99758938c371` | `a96dd64` | `GPL-3.0-or-later` | Reference firmware study only; not an alpha backend |
| `vendor/ESP32Marauder` | `https://github.com/justcallmekoko/ESP32Marauder.git` | `d9197cf063cede379104ca8673c2d952d66575a3` | `d9197cf` | `MIT` | Historical S2 baseline & UART command reference (`0%` FAP overlap) |
| `vendor/flipperzero-wifi-marauder` | `https://github.com/0xchocolate/flipperzero-wifi-marauder.git` | `13e93181f0d515fcb858cdec555cedc5364c45ea` | `13e9318` | `GPL-3.0-or-later` | Historical UI/workflow study (`0%` overlap on all 49 `services/*.{c,h}`) |
| `vendor/blackmagic-esp32-s2` | `https://github.com/flipperdevices/blackmagic-esp32-s2.git` | `9447ee92605c7373d93fe710f6f7e5cc37a7862d` | `9447ee9` | `GPL-3.0-or-later` | Independent S2 probe reference; not in unified build |
| `vendor/FZEasyMarauderFlash` | `https://github.com/SkeletonMan03/FZEasyMarauderFlash.git` | `86bf39bcdfd612907cb49b9d1077b5d9eb102328` | `86bf39b` | `GPL-3.0-or-later` | Legacy flashing reference; not bundled |
| `vendor/esp-sdr` | `https://github.com/ESPARGOS/esp-sdr` | `3ab3b65bb62f2d9427ee33c2c3b627427e729294` | `3ab3b65` | `GPL-3.0-or-later` | Hardware register/ROM findings reference (Gate G2) |
| `vendor/NoModem` | `https://github.com/jonathanmuller/NoModem.git` | `c47d28d62d4e1b0a96826e987c8fd857d81acecb` | `c47d28d` | Root `AGPL-3.0-or-later` (`components/esp_sdr/*` is `GPL-3.0-or-later`) | LTE UE study (`0%` AGPL linked); `components/esp_sdr` findings reference (Gate G2) |
| `vendor/newmodem` | `https://github.com/HeroesLament/newmodem.git` | `68d3b533c653906fca58b8353e505f27dad5e092` | `68d3b53` | `MIT OR Apache-2.0` | 5G NR research study; zero Rust `nrwave` code linked |

### 4.2 Exact Non-Destructive Conversion Procedure (7 Steps)

1. **Preserve Local Developer Checkouts & Modified Trees First (Zero Data Loss):**
   - Inspect `git submodule status` and `git -C vendor/<name> status --short` for all 9 entries.
   - Before touching `.gitmodules` or index entries, archive any initialized or locally modified `vendor/<name>` directories outside Git (e.g., `C:\fg\backups\vendor_checkouts_<YYYY-MM-DD>\`) with SHA-256 verification. Never delete local research copies.
2. **Update `vendor/README.md` to Canonical Link-Only Pinned Reference Table:**
   - Replace submodule initialization instructions in [`vendor/README.md`](../vendor/README.md) with the complete 9-row table above (URL, exact 40-char SHA, verified upstream license, technical role) plus an explicit copy-pasteable manual developer checkout snippet:
     ```sh
     git clone <upstream-url> vendor/<name>
     git -C vendor/<name> checkout <pinned-40-char-sha>
     ```
   - Retain all existing notices in [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) §6 and [`docs/sbom_rc1.spdx.json`](sbom_rc1.spdx.json) verbatim (100% attribution preserved).
3. **Remove Gitlink Index Entries Without Deleting Preserved Local Copies:**
   - Remove the nine `160000` gitlink entries from the Git index only (`git rm --cached vendor/<name>` for each of the 9 paths) and remove `.gitmodules` (`git rm .gitmodules`) so no submodules remain registered while local study checkouts on disk remain intact if desired.
   - Clean up stale local `.git/modules/vendor/*` config references only after verifying the backup in Step 1.
4. **Gitignore Optional Local Developer Checkouts Under `vendor/`:**
   - Add to root `.gitignore`:
     ```gitignore
     # Optional locally cloned upstream research references (link-only pins in vendor/README.md)
     vendor/*
     !vendor/README.md
     ```
   - Confirm `git status` remains clean even when a developer locally clones all 9 pinned repos into `vendor/<name>`.
5. **Update Build, CI, and Provenance Checkers Cleanly:**
   - [`tools/package_rc1_release.py`](../tools/package_rc1_release.py) (`detect_vendor_submodules_status()` and `--require-uninitialized-vendor`): support link-only mode (verifying `0` tracked gitlinks and `0` tracked upstream source files under `vendor/` other than `vendor/README.md`) without breaking clean CI.
   - [`tools/check_source_provenance.py`](../tools/check_source_provenance.py) and `tests/test_source_provenance.py`: verify that when `vendor_gitlinks_count == 0`, all 9 pinned SHAs from `vendor/README.md` remain documented in `THIRD_PARTY_NOTICES.md` and `0` upstream source files are tracked under `vendor/`.
   - [`.github/workflows/build.yml`](../.github/workflows/build.yml): keep `submodules: false`, update step labels from "9 vendor/ submodules uninitialized" to "vendor/ link-only clean checkout", and keep `package_rc1_release.py --check-inputs` green across all 6 jobs.
   - `tools/check_doc_links.py`: confirm `OPTIONAL_DEPENDENCY_ROOTS` still skips optional local `vendor/ESP32Marauder` paths cleanly.
6. **Preserve Historical Tool Compatibility & Evidence:**
   - Verify historical S2 tools referencing local `vendor/esp-sdr` checkouts (`firmware/esp32_firmware/sdr_bridge/apply_overlay.py`, `tools/package_espsdr_flash_bundle.py`) document the exact manual pinned clone command (`3ab3b65`) and exit with a clear message if `vendor/esp-sdr` is absent.
   - Do **not** rewrite historical experiment reports or past commit evidence that accurately noted 9 uninitialized gitlinks at M24/M25.
7. **Run Full Verification Suite After Conversion:**
   ```powershell
   python -B tools/package_rc1_release.py --check-inputs --profile all --require-tracked --require-uninitialized-vendor
   python -B tools/check_source_provenance.py
   python -B tools/check_doc_links.py
   python -B tools/check_no_secrets.py
   python -B tools/audit_release_privacy.py --fail-on-current-sensitive
   python -B -m unittest discover -s tests -p "test_*.py" -v
   ```
   Confirm all 6 CI jobs (`repo-integrity`, `ufbt-build` × 2, `esp32s3-unified-build` × 2, `rc-candidate-manifest`) pass green on a fresh clone.

---

## 5. Master MITNC-Preserving Clearance Tracker (Pre-P0-D / Pre-RC9)

| Gate / Workstream | Active MITNC-Preserving Path | Required Closing Evidence | Current Status |
| --- | --- | --- | --- |
| **G1 — Flipper FAP (`firmware/flipper_app/*`)** | Send Letter 1.2 to Flipper Devices Inc. and/or engage IP Counsel via Brief 1.3; hold source & `.fap` if unresolved. | Written GPL-3.0 §7 linking permission OR written qualified IP-counsel clearance OR owner-approved distribution hold. | **OPEN (`NO-GO`)** |
| **G2 — S3 `components/sdr_rx/*` (incl. `sdr_tx.c`)** | Send Letters 2A & 2B to `ESPARGOS/esp-sdr` (`3ab3b65`) & `NoModem` (`c47d28d`) authors; fallback to 4-stage clean-room spec rewrite (§2.3) or hold/withhold `sdr_tx.c` / `sdr_rx/`. | Written rightsholder permission(s) covering RX + tracked `sdr_tx.c` (`k_tx_ladder[7]`) OR verified clean-room implementation + full hardware requalification OR owner-approved distribution hold. | **OPEN (`NO-GO`)** |
| **G3 — Mbed TLS `4.1.1` & TF-PSA-Crypto `1.1.1`** | Elect `Apache-2.0` from `Apache-2.0 OR GPL-2.0-or-later`. | Recorded in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) & [docs/sbom_rc1.spdx.json](sbom_rc1.spdx.json). | **READY (`Apache-2.0` elected)** |
| **G4 — Accurate Original-File SPDX Headers** | Fix `tools/package_rc1_release.py:4` typo; add MITNC SPDX only on verified original files; hold FAP 50-file SPDX until G1 clears. | `check_source_provenance.py` confirms `0` malformed/unexpected SPDX; FAP 50-file SPDX matches G1 resolution. | **OPEN (`NO-GO`, tracks G1)** |
| **G5 — Host Python `flipper.storage` Decoupling** | Decoupled all 5 `tools/*.py` scripts onto MITNC-original `tools/flipper_serial_cli.py` (`FlipperSerialClient`, pure `pyserial` CLI + external subprocess `storage.py`) in `8062b60`. | `python tools/check_source_provenance.py --fail-on-g5-advisory` reports `gate_g5_status: "CLEAR"` (`0` in-process imports in `tools/` & `analysis/`) once `8062b60` merges. | **DECOUPLED IN `8062b60` (`CLEAR` UPON MERGE; AST VERIFIER READY)** |
| **S2 `sdr_bridge/` Overlay (Excluded)** | Excluded from RC1 binaries; decide public-source disposition prior to repo visibility flip (§2.4). | Owner disposition recorded (permission, counsel boundary, or public-tree exclusion with private archive retained). | **ADVISORY (Pre-Public Repo Flip)** |
| **Optional `vendor/` Link-Only Conversion** | Optional repo-hygiene only (§4); NOT a license cure. | Only if owner elects: 7-step non-destructive conversion + 6/6 clean CI. | **OPTIONAL / DEFERRED** |
| **Superseded GPL Staging Pack (`C:\fg\rc7_owner_decision_pack\`)** | Marked **`SUPERSEDED / NOT APPROVED BY OWNER`** in `README_OWNER_DECISION_PACK.md`. | Zero `.patch` files applied; root [`LICENSE`](../LICENSE) untouched. | **ARCHIVED / DO NOT APPLY** |
