# Changelog

FlipperGotchi [`v1.0.0-alpha.1`](https://github.com/haotianh9/flippergotchi/releases/tag/v1.0.0-alpha.1) is published as a GitHub Pre-Release on the public repository `haotianh9/flippergotchi`. Internal FAP version 1.0 and engineering milestones R0–R10 are internal development labels, not public release tags.

## [Unreleased]

Post-release integration moves to the `develop` branch branched from `v1.0.0-alpha.1`. See the 7-stage [post-release development plan](docs/sdr_lte_integration_plan.md#9-post-release-development-plan) (`alpha.2` standard communications & portable Walk Survey → `alpha.3` 16k IQ/DSP → `alpha.3–alpha.4` live LTE/NR broadcast RX → `alpha.4` Radio Observatory & Sub-GHz → `beta.1` multi-protocol autonomous scheduling).

## [1.0.0-alpha.1] - 2026-12-28

First public GitHub Pre-Release pairing the hardware-qualified ESP32-S3 `unified-rc1-2` firmware (`public_unified` and optional `rx_only`) with the scoped `public_release` Flipper Zero application (`f7` / SDK `1.4.3` / API `87.1`). See the [release checklist](docs/first_public_release.md) and [post-release development plan](docs/sdr_lte_integration_plan.md#9-post-release-development-plan).

### Released capabilities

- **Unified ESP32-S3 Radio OS (`unified-rc1-2`):** One firmware image (`public_unified`, `1,007,440 B`, `76%` app free) combining passive Wi-Fi/CSI, passive BLE observer, bounded relative SDR spectrum/power/IQ capture, and qualified standard low-power Wi-Fi STA / BLE advertising / encrypted BLE GATT server laboratory communications with shared-radio arbitration, `app_main` TWDT supervision, RTC NOINIT fault telemetry, fail-closed `rf_uncertain` lockout, and disarmed boot (`armed=0`, nominal driver caps `2.0 dBm` Wi-Fi / `-9 dBm` BLE).
- **Compile-time RX-only S3 build (`rx_only`, `813,840 B`):** Optional receive-only image verified with `0` TX symbols (`no_tx: PASS [RX_ONLY]`) and verified rollback to `public_unified`.
- **Scoped `public_release` Flipper Zero FAP (`152,812 B`, `SHF_ALLOC = 81,530 B <= 84.5 KB`, `36` qualified actions):** On-device control, session recording, bounded framed export, and fail-closed exclusion of both legacy intrusive actions (`Deauth`, `EAPLab`, `EAPMan`, `PLab`, `SDRTx`) and deferred peer actions (`LabAP`, `GattCli`, `LabESPNow`, plus standalone `wifi_ap`/`espnow` arm scopes — retained in `dev` FAP `171,628 B`).
- **Reproducible packaging & provenance:** Clean-checkout 6-job CI (pinned ESP-IDF `v6.1.1`, `ufbt 0.2.6` / Flipper SDK `1.4.3` API `87.1`, all 9 `vendor/` submodules uninitialized), single-commit `candidate_manifest.json`, `SHA256SUMS.txt`, SPDX 2.3 SBOM ([docs/sbom_rc1.spdx.json](docs/sbom_rc1.spdx.json)), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), sanitized example dataset (`flippergotchi-example-v1.0.0-alpha.1.zip` reproducing `analysis/analyze_flippergotchi.py` verbatim), `141/141` (`100%`) `LicenseRef-MITNC-1.0` SPDX headers across tracked original Python files (`tools/` `58/58`, `analysis/` `37/37`, `tests/` `46/46`), and MITNC Gate G5 `CLEAR`.

### Hardware qualification baseline (`68c1bd6` S3 + `ccde099` FAP)

- **ESP32-S3 endurance & standard services (M26 `68c1bd6`, `0 B` S3 firmware/config diff to `v1.0.0-alpha.1`, [M26 report](experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md)):**
  - **60-min passive (`PASSIVE_60MIN_QUALIFIED`, `24/24`, `boot_id=3c3db584`):** `3,613.356 s` S3 uptime, `308` cycles, `1,231` transitions, `3,091/3,091` commands answered, `80,380 B` internal heap floor (`>=60,000 B`), `0 B` net delta, `0` reboots/ramps/faults/drops, `tx_always_disarmed=True`.
  - **60-min mixed `--ble-peer` (`MIXED_60MIN_QUALIFIED`, `28/28`, `boot_id=fbe7b600`):** `3,609.633 s` S3 uptime, `150` cycles, `1,049` transitions, `300` low-power TX ops, `149/150` real authenticated encrypted BLE GATT peer exchanges (`298` W / `298` R / `298` N, `0` CRC errors), `2,711/2,711` commands answered, `75,584 B` heap floor, `0 B` net delta, `rf_owner_final=IDLE`, `final_tx_armed=0`.
  - **Dedicated live checks:** Wi-Fi STA `10/10` (`5/5` UDP + `5/5` TCP, `30/30` CRC32, `0` timeouts); BLE GATT Server `9/10` standalone + `149/150` mixed + post-fix `14/14` suite PASS & focused `rf_stopped_confirmed=True` silence check (`UCSI ramp_detected=0`); R7/R9 `14/14`; live CI `rx_only` `6/6` + `3/3` rollback (`boot_id=802dfb84`).
- **Scoped `public_release` Flipper FAP live verification (`ccde099`, CI `52333375347`, `152,812 B`):** `8/8` qualified actions PASS (`APScan`, `CSIPSum`, `BLEObs`, `LabStat`, `LabArm`, `BLEAdv`, `GattSrv`, `LabDisarm`; `0` UART drops, `0` parse errors, `0` reboots; Flipper heap `142,376 B` idle → `42,424 B` running `CSIPSum` → `136,336 B` idle) and `5/5` excluded actions fail closed (`LabAP`, `GattCli`, `LabESPNow`, `Deauth`, `SDRTx` rejected with `0` session logs).

### Known limitations and deferred scope

- **Deferred peer capabilities (excluded fail-closed from `public_release` FAP, retained in `dev` FAP):** Wi-Fi SoftAP client exchange (`LabAP`, single host Wi-Fi adapter), BLE GATT Client encrypted echo (`GattCli`, Win11 unpackaged WinRT `GattServiceProvider` `auth_reject`), and ESP-NOW (`LabESPNow`, no second S3 peer).
- **RF calibration & cellular/research boundaries:** `sdr_calibrated=0` (SDR RX reports uncalibrated relative power `UNIT:CODE`; `UTX_POWER` reports nominal driver readback only). LTE/NR sync and MIB decoders pass synthetic selftests only (`FGCAP LTE_RX:0`; indoor ambient sweeps detected no valid cells). Full-rate IQ streaming, portable Walk Survey UART-drop remediation, and confirmatory multi-site scheduler A/B studies remain post-release work ([§9](docs/sdr_lte_integration_plan.md#9-post-release-development-plan)).
- **Installation path:** Demonstrated installation and rollback use the 4-wire Flipper dual-CDC bridge (Path C); independent blank-board direct USB installation remains unverified (direct S3 USB absent on the 4-wire qualification harness).
- **Excluded workflows:** Experimental SDR TX (`USDR_TX` compiled out in `public_unified` and `rx_only`), unrestricted waveforms, and legacy intrusive/credential-oriented workflows are outside public admission ([docs/low_power_radio_tx.md](docs/low_power_radio_tx.md)).

### Open post-public governance advisories

- **History cleanup & urgent credential rotation (RC6):** The repository owner changed `haotianh9/flippergotchi` to `PUBLIC` and authorized publishing `v1.0.0-alpha.1` prior to running the live `git-filter-repo` history rewrite and remote Actions/artifact cleanup. Current `HEAD` and all `v1.0.0-alpha.1` release assets pass `audit_release_privacy.py` with `0` sensitive or metadata leaks, but pre-rewrite history remains reachable; **rotate any historically exposed Wi-Fi credentials immediately** and track owner-executed history sanitization in [docs/publication_privacy.md](docs/publication_privacy.md).
- **Licensing / provenance sign-off (RC7):** Original rights-cleared material retains [LicenseRef-MITNC-1.0](LICENSE) (`141/141` Python SPDX headers complete, Gate G5 `CLEAR`). Owner clearance for Gate G1 (`firmware/flipper_app/`), Gate G2 (`components/sdr_rx/*` and historical S2 `sdr_bridge` overlay), and FAP Gate G4 under Scope A vs Scope B remains open and tracked in [docs/mitnc_permissions_and_clearance_pack.md](docs/mitnc_permissions_and_clearance_pack.md) and [docs/first_public_release.md](docs/first_public_release.md).

### Historical engineering snapshots

- **Milestone 26 (`unified-rc1-2`, `68c1bd6`, [CI 52259810259](https://github.com/haotianh9/flippergotchi/actions/runs/52259810259)):** [M26 RC1-2 live qualification report](experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md).
- **Milestone 25 (`unified-rc1-1`, `283c3b9`, final qualification + 53.5-min hang RCA + RC5/RC6/RC7 closeout):** [M25 report](experiments/sdr_integration/rc1_1_final_qualification_2026-12-28.md), [RC5 onboarding rehearsal](experiments/sdr_integration/rc5_onboarding_rehearsal_2026-12-28.md), [RC7 provenance dossier](docs/rc7_licensing_provenance_dossier.md).
- **Milestone 24 (`unified-rc1-1`, `283c3b9`, [CI 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469)):** [M24 RC1-1 report](experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md) (superseding [M23 RC1-0 report](experiments/sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md)).

See [first release](docs/first_public_release.md), [validation matrix](docs/flippergotchi_validation_matrix.md), and [experiment index](experiments/README.md).
