# Changelog

No GitHub release has been published. Internal FAP version 1.0 and engineering milestones R0–R10 are not public release tags.

## Unreleased — v1.0.0-alpha.1 (proposed)

### Intended public highlights

- One ESP32-S3 field firmware for passive Wi-Fi, CSI, BLE and bounded SDR measurements, with automatic shared-radio arbitration.
- Matching Flipper Zero app, on-device measurement control and structured session recording/export.
- Reproducible build, generated identity/manifest/checksums, supported-hardware list, recovery guide and sanitized example data.
- Experimental capabilities, if separately qualified, documented outside supported core actions.

### Known limits and remaining gates

- Current lab firmware has passed engineering regressions but is not the public candidate; field-pair regression and endurance acceptance remain open.
- LTE/NR synthetic selftests passed; indoor ambient sweeps detected no valid cells. No cellular modem claim.
- Full-rate IQ streaming, calibrated absolute RF power, and confirmatory multi-site autonomous measurement are not promised.
- Lab TX and legacy intrusive/credential-oriented workflows are outside first public distribution.
- Licensing, privacy/history review, exact board/API support, final asset hashes and screenshots remain open.

See [first release](docs/first_public_release.md), [validation matrix](docs/flippergotchi_validation_matrix.md) and [experiment index](experiments/README.md). Replace this draft with exact accepted features, fixes, known issues and artifact identities at the approved tag; do not invent a release date.
