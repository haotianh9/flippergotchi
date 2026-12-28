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

Milestone 26 **`unified-rc1-2`** (`68c1bd6`, [CI run 52259810259](https://github.com/haotianh9/flippergotchi/actions/runs/52259810259) **6/6 GREEN**, `406/406` tests, `vendor/` uninitialized, MITNC `Gate G5: CLEAR`, `17/17` CI `SHA256SUMS.txt` verified) resolved the M25 53.6-min hang (`app_main` TWDT, RTC fault telemetry, fail-closed `rf_uncertain` lockout, bounded NimBLE/Wi-Fi teardown, `UBLE_GATT_CLI svc=1` RPA discovery, TCP connect retry) and independently hardware-qualified the **exact CI-built binaries** (`public_unified` `1,007,440 B` `f0b3f9f6...`, `rx_only` `813,840 B` `dac6954a...`, `public_release` FAP `157,860 B` `3e175ff9...`, f7 / SDK `1.4.3` / API `87.1`):

- **Strict Fresh-Boot 60-Min Passive & 60-Min Mixed (`--ble-peer`) Endurance PASS (M26 Phases 3A–3B, RC3 / TX-E):**
  - **60-min PASSIVE (`PASSIVE_60MIN_QUALIFIED`, `24/24` PASS):** fresh `boot_id=3c3db584`, **`3,613.356 s`** S3 uptime (`3,614.247 s` elapsed), `308` cycles, **`1,231` cross-service transitions**, **`3,091/3,091` cmds answered**, **`80,380 B` internal heap floor** (`>=60,000 B`), **`0 B` net heap delta**, `0` reboots/ramps/faults/drops, `tx_always_disarmed=True`.
  - **60-min MIXED (`MIXED_60MIN_QUALIFIED`, `28/28` PASS):** distinct fresh `boot_id=fbe7b600`, **`3,609.633 s`** S3 uptime (`3,610.570 s` elapsed), `150` cycles, **`1,049` cross-service transitions**, `300` low-power TX ops (`150` SoftAP `<=8 qdBm` + `150` BLE GATT `-9 dBm`, `0` SDR TX), **`149/150` real authenticated encrypted BLE GATT peer passes** (`298` W / `298` R / `298` N, `0` CRC errors), **`2,711/2,711` cmds answered**, **`75,584 B` floor**, **`0 B` delta**, `0` reboots/ramps/faults/drops, `rf_owner_final=IDLE`, `final_tx_armed=0`.
- **Wi-Fi STA `10/10`, BLE Server `9/10` + `149/150` Mixed, `UFAULT_SELFTEST`, R7/R9 `14/14` & CI-FAP `11/11` (M26 Phase 2):** Owned-LAN Wi-Fi STA passed **`10/10`** (`5/5` UDP + `5/5` TCP, `30/30` CRC32, `0` timeouts, `75,468 B` floor); BLE Server passed **`9/10`** (`27` W / `27` R / `27` N, `75,176 B` floor; Trial 10 S3 `ok=1`, host `bleak` scan miss) plus `149/150` mixed; BLE Client (`UBLE_GATT_CLI svc=1`) proved RPA `discovered=1` and `connected=1` (`0/1` full encrypted echo due to Win11 unpackaged Win32 `GattServiceProvider` `auth_reject`); Phase 2A TX suite `14/15` (`UFAULT_SELFTEST ok=1`; host WinRT `ABORTED→STARTED` race fixed post-run); R7/R9 **`14/14`** and all `11` CI-FAP actions/exclusions clean (`0` drops/parse errors/reboots; Flipper heap `idle_before=142,632 B`, `running_csipsum=39,432 B`, `idle_after=25,816 B`; `Deauth` & `SDRTx` rejected fail-closed).
- **Live CI `rx_only` (`6/6`) + Verified Rollback & Private Staging (M26 Phase 4 & RC5–RC7):** Live `rx_only` (`dac6954a...`) passed `test_rc1_tx_suite.py --profile rx_only --require-fault-selftest` **`6/6`** (all `7` TX cmds fail-closed `build_disabled err=262`, Flipper `LabStat` logged `PROFILE:rx_only LAB_TX:0`), followed by verified `3/3` rollback to CI `public_unified` (`boot_id=802dfb84`). Prior M25 RC5 clean-host onboarding rehearsal, RC6 local-originals backup/restore + refreshed RC1-2 offline Git bundle, and RC7 forensic dossier + `Gate G5: CLEAR` (`0/95` `.py`) are preserved; the **private staging draft pre-release** is refreshed to `68c1bd6` while the repository remains **private** with **0 public tags**.

**Honest remaining gates before any public release:** calibrated external RF power instrument (`sdr_calibrated=0`, TX-B), BLE Client encrypted round-trip on a non-Win32 peripheral peer & dedicated `10/10` BLE Server repeat (`9/10` + `149/150` mixed achieved), SoftAP real client peer (`sta_joined=0`) & 2nd ESP-NOW peer (TX-C/TX-D/TX-F), secondary S2 `COM11` physical replug, physical blank-board USB install & recovery (RC5), owner-executed credential rotation + live history rewrite + GitHub log cleanup (RC6 `NO-GO`), and owner RC7 MITNC Gates G1/G2/G4 clearance (RC7 `NO-GO`) + RC9 sign-off.

Read the [M26 RC1-2 qualification report](experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md), [M25 RC1-1 qualification & hang RCA](experiments/sdr_integration/rc1_1_final_qualification_2026-12-28.md), [M24 RC1-1 report](experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md), [RC5 onboarding rehearsal](experiments/sdr_integration/rc5_onboarding_rehearsal_2026-12-28.md), [validation matrix](docs/flippergotchi_validation_matrix.md), and [campaign summary](experiments/sdr_integration/unified_radio_os_campaign_summary_2026-12-25.md) for exact evidence.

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
