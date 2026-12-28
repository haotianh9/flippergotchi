# FlipperGotchi

**English** | [简体中文](README.zh-CN.md)

A portable radio research platform for Flipper Zero and ESP32-S3.

**Private development — first public alpha planned, not yet released.** FlipperGotchi brings Wi-Fi/CSI, BLE and bounded SDR measurements and qualified low-power laboratory communication into one ESP32-S3 runtime and one Flipper Zero interface, with automatic arbitration of the shared RF path, on-device recording and offline analysis.

## Start here

| I want to… | Read |
| --- | --- |
| Install and use FlipperGotchi | [Quickstart (draft)](docs/quickstart.md) |
| Check supported features and limitations | [First public alpha scope](docs/first_public_release.md#1-release-promise-and-product-scope), [Changelog](CHANGELOG.md) |
| Build or contribute | [Build](#build), [Contributing](CONTRIBUTING.md) |
| Report a security issue | [Security](SECURITY.md) |

No downloadable public release exists yet. The first release is proposed as `v1.0.0-alpha.1`; exact supported board, FAP/API, firmware identity and install/recovery instructions must pass the release gates first.

## Planned first public alpha

| Feature | Intended release scope |
| --- | --- |
| Wi-Fi | Passive observations/CSI plus qualified low-power lab active discovery and owned-link data exchange |
| BLE | Passive observation, low-power lab advertising and planned connected GATT communication |
| SDR | Spectrum, power and bounded IQ snapshots; no absolute RF calibration claim |
| Unified radio runtime | Automatic exclusive RF resource arbitration; no routine firmware switching |
| Data | Structured local sessions, export and offline analysis |
| Experimental research | Walk Survey, adaptive scheduling, advanced contained SDR TX and LTE/NR research subject to separate qualification |

The primary candidate boots passive/disarmed and provides qualified normal low-power Wi-Fi/BLE lab communication in the same runtime. A true compile-time RX-only image is optional. Current private bench builds are development evidence, not public binaries. Experimental SDR TX remains separately qualified contained research; no unrestricted RF generator, full cellular modem, simultaneous independent RF receiver or continuous full-rate IQ streaming claim. See [release scope](docs/first_public_release.md) and [low-power TX policy](docs/low_power_radio_tx.md).

## Hardware and installation

The intended setup uses Flipper Zero, a microSD card, a qualified ESP32-S3 board, GPIO UART wiring and a computer for installation. Follow the [quickstart](docs/quickstart.md) for verified hardware requirements, connection, supported versions and the first measurement once the candidate is qualified. Existing users should follow the [hardware development and recovery guide](docs/current_hardware_development_guide.md); FAP installation does not update the ESP32 firmware.

## Development evidence (2026-12-28)

Milestone 24 **`unified-rc1-1`** (`283c3b9`, [CI run 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469) **6/6 GREEN**, `362` tests, `vendor/` uninitialized) closed clean-checkout CI/packaging and hardware-qualified the **exact CI-built binaries** (`public_unified` `995,024 B` `482bf3c6...` booting `DISARMED` with `no_tx: PASS [PUBLIC_UNIFIED]`; optional compile-time `rx_only` `806,688 B` `b0a043c3...` with `0` TX symbols; `public_release` FAP `157,856 B` `5da073b9...`, f7 / SDK `1.4.3` / API `87.1`) over **one unbroken `29.0 min` ESP32-S3 boot (`091f2e20`, `0` reboots, `0` panics, `0 B` heap leak)**. Milestone 25 then ran final qualification on that **exact frozen `283c3b9` binary pair** (zero firmware/FAP edits) alongside non-destructive RC5/RC6/RC7 closeout:

- **Real Wi-Fi STA & 10× BLE GATT Server (M25 Phases 1–2A):** Real owned-LAN Wi-Fi STA (`UWIFI_JOIN` ↔ PC `sta-peer-server`, zero host Wi-Fi disruption) passed **`9/10`** (`5/5` UDP + `4/5` TCP, `27/27` CRC32 packets, `0` err, `10/10` post-TX CSI `0` ramps; Trial 10 transient 3 s `tcp_connect` timeout restored fail-closed). Real BLE GATT Server (`UBLE_GATT_SRV` ↔ Windows `bleak-3.1.0`) passed **`10/10`** (`10/10` unauth `ATT 0x05` reject, in-window re-adv, paired LE SC, `30/30` writes, `60/60` reads, `30/30` notifies, `0` CRC err, RTT `56.5–241.0 ms`, `10/10` post-stop RF silence + CSI restore). BLE Client (`UBLE_GATT_CLI`) is honestly `BLOCKED_NO_BLE_PERIPHERAL_PEER` (WinRT RPA).
- **Flipper `public_release` Workflow, Adverse Recovery & Screenshots (M24–M25 Phase 3):** **`r7` `14/14`**, **`r9` `14/14`**, FAP idle heap **`39,128 B`**, **`12/12`** FAP actions/exclusions + single-session interactive `LabArm → BLEAdv [mid-op STOP 201.9 ms] → LabDisarm` + **`12/12`** adverse serial recovery checks PASS (`0` drops/parse errors/reboots), **7 sanitized 128×64 Flipper RPC screenshots** in [quickstart](docs/quickstart.md), and verbatim standalone example ZIP reproduction (`6/6`).
- **Endurance Status — 10-Min Smoke PASS vs. Phase 4A 60-Min Passive `FAIL` (M24–M25):** M24 10-min passive (`18/18`) and 10-min mixed (`22/22`) passed (`60,088 B` floor, `0 B` delta, `PASS_SMOKE_ONLY`). In M25 Phase 4A, fresh-boot 60-min passive endurance (`boot_id=06ded3f1`) ran cleanly for **`53.51 min` (`3,210.604 s`, `2,720/2,720` cmds OK, `1,087` transitions, `6,508` leases, `80,428 B` floor, `0 B` drift)** before silently hanging on **`seq=2721` (`USCHED`, `129` unanswered)** — honestly graded **`FAIL`**. Root-cause analysis traced the silent wedge to unsubscribed `app_main` TWDT plus unbounded `esp_nimble_hci_deinit()` / `nimble_port_stop()` blocking across `1,627+` NimBLE init/deinit cycles; the endurance grader blindspot was fixed fail-closed (`265380b`). Phase 4B (60-min mixed) & Phase 5 (`rx_only` spot-check) are **`BLOCKED_S3_HUNG_NEEDS_PHYSICAL_RST`**.
- **Non-destructive RC5/RC6/RC7 Deliverables & Private Staging:** RC5 clean-host onboarding rehearsal passed ([report](experiments/sdr_integration/rc5_onboarding_rehearsal_2026-12-28.md), physical blank-board flash pending); RC6 `13,679`-file local-originals backup + restore proof (`0` mismatches) + refreshed `78dced9` `0`-leak dry-run + GitHub cleanup inventory verified ([privacy review](docs/publication_privacy.md)); RC7 forensic provenance dossier verified `vendor/NoModem/components/esp_sdr/` is `GPL-3.0-or-later` (not `AGPL-3.0`), `50` FAP C/H files (`149` named `GLOBAL UND`), `check_source_provenance.py` (`0` uninventoried), and SPDX 2.3 SBOM ([docs/sbom_rc1.spdx.json](docs/sbom_rc1.spdx.json)) ([dossier](docs/rc7_licensing_provenance_dossier.md)). A **private staging draft** (`v1.0.0-alpha.1-rc1.1-draft`) is staged while the repository stays **private** with no public tag.

**Honest remaining gates before any public release:** resolve the Phase 4A 53.6-min hang (physical `RST` or `unified-rc1-2` TWDT/NimBLE fix) and pass fresh-boot 60-min passive & mixed soaks (RC3) + Phase 5 `rx_only` spot-check, calibrated external RF power measurement (`sdr_calibrated=0`, TX-B), SoftAP client / non-RPA BLE peripheral / 2nd ESP-NOW peer tests (TX-C/TX-D/TX-F), physical blank-board install & recovery (RC5), owner-executed credential rotation + live history rewrite + GitHub log cleanup (RC6 `NO-GO`), and owner RC7 Gates G1/G2/G4 licensing sign-off (RC7 `NO-GO`).

Read the [M25 final qualification report](experiments/sdr_integration/rc1_1_final_qualification_2026-12-28.md), [M24 RC1-1 qualification report](experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md), [RC5 onboarding rehearsal](experiments/sdr_integration/rc5_onboarding_rehearsal_2026-12-28.md), [validation matrix](docs/flippergotchi_validation_matrix.md), [M23 RC1-0 report](experiments/sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md), and [campaign summary](experiments/sdr_integration/unified_radio_os_campaign_summary_2026-12-25.md) for exact evidence.

## Build

The planned public release is one matched FAP/S3 pair. For development, clone the source normally (without recursive submodules):

```sh
git clone https://github.com/haotianh9/flippergotchi.git
cd flippergotchi
```

Until publication, repository access is restricted. Existing FAP development build:

```sh
cd firmware/flipper_app
ufbt
```

Build the S3 image using the [Unified S3 build guide](firmware/esp32_firmware/unified/README.md) and its pinned ESP-IDF environment. The public clean-checkout, pinned toolchain and packaging path is still an RC2 gate. The optional [nine developer reference submodules](vendor/README.md) need not be downloaded for ordinary use or for the intended public build. Historical standalone reference build helpers have separate dependencies.

## Developer resources

- [Documentation index](docs/README.md): architecture, commands, hardware, transport and recovery.
- [Project structure](PROJECT_STRUCTURE.md): firmware, tools, analysis, tests and experiments.
- [First public release plan](docs/first_public_release.md) and [long-term Radio OS roadmap](docs/sdr_lte_integration_plan.md).
- [Experiment evidence](experiments/README.md), [data policy](docs/evidence_policy.md) and [publication privacy review](docs/publication_privacy.md), including local-only preservation before synchronization.
- [Upstream reference library](vendor/README.md) and [contribution guide](CONTRIBUTING.md).

## Default Update Path

Use the [hardware guide](docs/current_hardware_development_guide.md) for the verified development update and recovery procedures. PC-via-Flipper update of a compatible S3 is demonstrated; blank-board onboarding and unattended recovery are not yet qualified. Flash only with explicit operator approval.

## Host USB Stream

Control and host-stream CDC are distinct; see [transport limits](docs/current_hardware_bandwidth_constraints.md) and [agent workflow](AGENTS.md#usb-cdc-stream).

## Learning and research (optional)

The [learning track](learning/README.md) is a separate, optional educational resource maintained with the project. It is not part of installation or required reading. The [documentation index](docs/README.md) also links to research notes and evidence. Curated teaching materials remain on the same default branch for version consistency; personal records and raw identifying data remain in the maintainer's gitignored local research archive.

## Acknowledgements and license

FlipperGotchi builds on the Flipper SDK, ESP-IDF and its components. We acknowledge the important code, protocol, hardware and architecture references from Flipper Zero firmware, Unleashed, ESP32 Marauder, Flipper Wi-Fi Marauder, Blackmagic ESP32-S2, FZEasyMarauderFlash, ESP-SDR, NoModem and **HeroesLament/newmodem (nrwave)**. These nine upstream reference projects are maintained as equal peers in the optional developer library, but not all are linked dependencies. Our system work combines resource arbitration, instrument control, data recording, scheduling and measurement validation.

See [third-party notices and code provenance](THIRD_PARTY_NOTICES.md) for exact pinned source links, license terms, technical roles, known reuse and unresolved provenance questions. Original rights-cleared work is under the custom [MITNC-1.0 source-available license](LICENSE); third-party material retains its applicable license. The project is not advertised as OSI open source. S3/FAP distribution clearance remains open.
