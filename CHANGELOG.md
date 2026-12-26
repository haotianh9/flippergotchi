# Changelog

No GitHub release has been published. Internal FAP version 1.0 and engineering milestones R0–R10 are not public release tags.

## Unreleased — v1.0.0-alpha.1 (proposed)

### Intended public highlights

- One ESP32-S3 unified firmware for passive Wi-Fi/CSI, BLE, bounded SDR measurements and qualified standard low-power lab communication, with automatic shared-radio arbitration and disarmed boot.
- Matching Flipper Zero app, on-device measurement control and structured session recording/export.
- Reproducible build, generated identity/manifest/checksums, supported-hardware list, recovery guide and sanitized example data.
- Experimental capabilities, if separately qualified, documented outside supported core actions.

### Known limits and remaining gates

- Private r9-3 lab firmware has passed engineering regressions and short SDR TX trials but is not the public candidate; low-power policy, explicit arming, connected BLE, mixed-service endurance and release-pair acceptance remain open.
- LTE/NR synthetic selftests passed; indoor ambient sweeps detected no valid cells. No cellular modem claim.
- Full-rate IQ streaming, calibrated absolute RF power, and confirmatory multi-site autonomous measurement are not promised.
- Qualified ordinary Wi-Fi/BLE TX is in the revised first-release scope. Advanced experimental SDR TX requires separate contained-lab qualification; unrestricted waveforms and legacy intrusive/credential-oriented workflows are outside first public distribution. See [low-power TX contract](docs/low_power_radio_tx.md).
- Licensing, privacy/history review, exact board/API support, final asset hashes and screenshots remain open.

See [first release](docs/first_public_release.md), [validation matrix](docs/flippergotchi_validation_matrix.md) and [experiment index](experiments/README.md). Replace this draft with exact accepted features, fixes, known issues and artifact identities at the approved tag; do not invent a release date.
