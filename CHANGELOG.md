# Changelog

No GitHub release has been published. Internal FAP version 1.0 and engineering milestones R0–R10 are not public release tags.

## Unreleased — v1.0.0-alpha.1 (proposed)

### Intended public highlights

- One ESP32-S3 unified firmware for passive Wi-Fi/CSI, BLE, bounded SDR measurements and qualified standard low-power lab communication, with automatic shared-radio arbitration and disarmed boot.
- Matching Flipper Zero app, on-device measurement control and structured session recording/export.
- Reproducible build, generated identity/manifest/checksums, supported-hardware list, recovery guide and sanitized example data.
- Experimental capabilities, if separately qualified, documented outside supported core actions.

### Known limits and remaining gates

- **Milestone 23 (`unified-rc1-0`, 2026-12-27, repo remains private):** three explicit profiles staged (`public_unified` `910,416 B` `8c7a2eb7...` booting `DISARMED` with `sdr_tx_run` absent; compile-time `rx_only` `804,448 B` `d373139f...` with `0` TX symbols; bench `private_lab` `911,968 B` `b69fd146...`), `esp32s3-unified-build` CI (`v6.1.1`) and `tools/package_rc1_release.py` added, unbroken 10-min RC3/R8 soak passed **`12/12`** (`heap_int_min_floor=61,312 B >= 60,000 B`, `0 B` delta), **`10/10` S3 TX checks** (`UTX_POWER` readback `2.0 dBm`/`-9 dBm`, `UBLE_GATT_SELFTEST`/`SRV`, `UBLE_ADV`, `UWIFI_AP ch=11`, `UESPNOW 5/5`, `USDR_TX` `build_disabled`), **`r9` 14/14**, **`r7` 14/14**, and **8/8 native Flipper actions** (`0` drops/parse errors). See [M23 RC1 report](experiments/sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md).
- Honest open items before public alpha tag: `sdr_calibrated=0` (driver readback only, not externally calibrated RF power), `two_board_s2_rf_ok` ambient CH11 `delta=-2.0`, OTA BLE peer GATT Write/Read awaits a second BLE peer, 60-min continuous soak, blank-board/independent install, history rewrite, and §8.13 licensing clearance.
- LTE/NR synthetic selftests passed; indoor ambient sweeps detected no valid cells. No cellular modem claim.
- Full-rate IQ streaming, calibrated absolute RF power, and confirmatory multi-site autonomous measurement are not promised.
- Qualified ordinary Wi-Fi/BLE TX is in the revised first-release scope. Advanced experimental SDR TX requires separate contained-lab qualification; unrestricted waveforms and legacy intrusive/credential-oriented workflows are outside first public distribution. See [low-power TX contract](docs/low_power_radio_tx.md).
- Licensing, privacy/history review, exact board/API support, final asset hashes and screenshots remain open.

See [first release](docs/first_public_release.md), [validation matrix](docs/flippergotchi_validation_matrix.md) and [experiment index](experiments/README.md). Replace this draft with exact accepted features, fixes, known issues and artifact identities at the approved tag; do not invent a release date.
