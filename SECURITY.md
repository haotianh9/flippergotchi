# Security and responsible reporting

## Supported versions

No public release is available yet. The proposed public alpha is not a security-certified or production system. Release notes will identify the supported artifact pair and limitations; historical development images are not supported public releases.

## Reporting a vulnerability

Before publication the maintainer should enable a private reporting channel (prefer GitHub private vulnerability reporting). Until enabled, use an existing private communication channel with the maintainer. Do not post exploit details, credentials, raw captures or personal identifiers in public issues. Include affected commit/version, board/profile, impact, a controlled reproducibility description and sanitized logs. No response-time guarantee is made.

## Product boundaries

The proposed primary public alpha defaults to passive/disarmed operation and admits qualified normal low-power Wi-Fi/BLE laboratory tasks only through a bounded explicit authorization and verified power policy. Optional genuine RX-only builds must be identified separately. Verify actual artifact identity against the manifest. No auto-arming at public boot/reset, unsolicited reconnect, unrestricted waveform generation or public-network cellular TX. Advanced experimental RF research requires independent containment and measurement. See [low-power TX contract](docs/low_power_radio_tx.md). Only collect authorized measurements. Observation is not authorization; do not publish private radio data. Stop use on unexpected RF behavior, loss of control, overheating, repeated resets or possible data exposure.

The [release gates](docs/first_public_release.md) require source/history/asset privacy review, dependency/provenance review, safety and recovery tests and verified checksums. The current credential check is narrow and is not a comprehensive security audit.
