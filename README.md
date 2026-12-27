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

## Development evidence (2026-12-27)

Milestone 23 **`unified-rc1-0`** staged all **three explicit profiles** (`public_unified` `910,416 B` `8c7a2eb7...` booting `DISARMED` with `sdr_tx_run` absent; compile-time `rx_only` `804,448 B` `d373139f...` with `0` TX symbols; bench `private_lab` `911,968 B` `b69fd146...`) alongside the matched FAP (`CE5FD66D...`, `141,816 B`) and `esp32s3-unified-build` CI (`v6.1.1`). On live `public_unified`, the unbroken single-binary **10-min RC3/R8 soak passed `12/12`** (`608.886 s`, `15` cycles, `0 B` delta `126,396 -> 126,396`, **`heap_int_min_floor=61,312 B >= 60,000 B`**, `bss_margin=57,296 B`); **`tools/test_rc1_tx_suite.py` passed `10/10` S3 checks** (`UTX_POWER` readback `2.0 dBm` / `-9 dBm`, `USDR_TX` `build_disabled`, `5/5` disarmed rejects, `UBLE_GATT_SELFTEST`/`SRV`, `UBLE_ADV`, `UWIFI_AP ch=11`, `UESPNOW 5/5`, `UCSI ramp_detected=0`); **`r9` 14/14**, **`r7` 14/14**, and **8/8 native Flipper actions** passed (`0` drops/parse errors). Honest remaining gates before public release (repo remains private): `sdr_calibrated=0` (driver readback only), `two_board_s2_rf_ok` ambient CH11 `delta=-2.0`, OTA BLE peer GATT Write/Read awaits a second BLE peer, 60-min soak, blank-board install, and history/license clearance.

**Release qualification update (2026-12-27):** the first [S3 CI run](https://github.com/haotianh9/flippergotchi/actions/runs/52108215600) failed for both profiles because the custom partition CSV is missing from Git. The 10-minute soak was passive throughout; connected BLE/real data exchange and independently measured low-power TX remain unqualified. See the [RC1-1 next plan](docs/first_public_release.md).

Read the [validation matrix](docs/flippergotchi_validation_matrix.md) for canonical acceptance, [M23 RC1 report](experiments/sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md), [M22 report](experiments/sdr_integration/r9_4_p0_ram_ota_and_ab_stats_2026-12-26.md), and [campaign summary](experiments/sdr_integration/unified_radio_os_campaign_summary_2026-12-25.md) for exact evidence.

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
