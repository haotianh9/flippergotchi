# Security and RF Safety Disclosure Policy

## Supported Versions and Release Status

No public downloadable release exists yet; the repository remains private while [RC1–RC9 release gates](docs/first_public_release.md) are being closed.

| Artifact / track | Support status | Notes |
| --- | --- | --- |
| Proposed `v1.0.0-alpha.1` (`public_unified` S3 + `release` FAP) | Planned primary public alpha | Passive/disarmed by default; qualified low-power standard Wi-Fi/BLE lab TX only after explicit operator authorization. |
| Optional `rx_only` S3 build | Planned optional compile-time RX build | Zero TX symbols linked (`no_tx.cmake`); verified independently from `public_unified`. |
| `private_lab` S3 image, historical `unified-r*` builds, S2/Marauder, standalone ESP-SDR | **Not supported as public releases** | Engineering/research baselines only; never substitute them for a public release artifact. |

FlipperGotchi is experimental radio research and laboratory software. It is **not** a security-certified, safety-critical, calibrated RF metrology, or regulatory type-approved product.

## Reporting a Vulnerability (Coordinated Disclosure)

Before public repository visibility is enabled, the maintainer will enable **GitHub Private Vulnerability Reporting** on the repository.

- **Preferred channel (once enabled):** GitHub Security Advisories / Private Vulnerability Reporting.
- **Pre-publication channel:** report directly through an existing private maintainer channel.
- **Do NOT disclose publicly first:** never post exploit payloads, TX-gate bypasses, credentials, raw third-party radio captures, IQ dumps, or personal identifiers in public GitHub issues, pull requests, or discussions.

### What to Include in a Report

Please provide:

1. Affected commit SHA or proposed release version, plus `Firmware.bin` / `.fap` SHA-256 hashes from `manifest.json` or `SHA256SUMS.txt`.
2. Build profile (`public_unified`, `rx_only`, `release` FAP, etc.), Flipper firmware/API version, ESP32-S3 board/revision, and host OS.
3. Vulnerability class (RF safety / TX-gate bypass, power-policy bypass, authentication bypass, credential/privacy leak, artifact integrity, parser/memory safety).
4. Minimal reproducible steps using **owned or controlled test sources only** (or offline unit/mock-serial reproduction).
5. Sanitized logs, structured telemetry counters, and observed vs. expected behavior — with all real SSIDs, MACs, passwords, and workstation paths removed.

### Triage and Disclosure Expectations

- This is a research project with no guaranteed response-time SLA, though RF safety and credential-exposure reports are prioritized.
- Where feasible, the maintainer will confirm receipt, reproduce the issue, prepare a fix and regression test, and coordinate disclosure timing before publishing details.

## RF Safety and TX-Gate Vulnerabilities (In Scope — Release Blockers)

Because FlipperGotchi controls live 2.4 GHz radio hardware, **RF safety and transmit-policy defects are treated as security-critical release blockers** (see [docs/low_power_radio_tx.md](docs/low_power_radio_tx.md)). Please report any of the following privately:

- **TX-gate bypasses (`fg_tx_gate`):** any code path, UART command, Flipper menu/CLI launch argument, or scheduler path that emits RF while disarmed, under the wrong TX scope, after lease expiry, or after `STOP` / `UTX_DISARM` / fault / reset.
- **Unexpected autonomous emission:** any path where boot, reset, selftests, passive observation, `Auto`, scheduler previews, or `Walk Survey` transmit RF or persistently auto-arm in `public_unified` or `release` FAP builds.
- **Power-policy bypasses (`fg_tx_power`):** failure to apply and readback-verify low-power Wi-Fi or BLE TX caps *before* initial beacons, probes, advertisements, or connection events; silent continuation at SDK default/maximum power after a driver error; or uncalibrated SDR gain presented as verified dBm.
- **Authentication / access-control bypasses:** unauthenticated or unpaired peers able to read, write, or trigger notifications on BLE GATT lab characteristics, or unauthenticated access to closed SoftAP / ESP-NOW lab endpoints when authenticated access is claimed.
- **Radio restoration / shutdown failures:** failure to terminate active TX, disconnect active peers, release RF arbiter ownership, or restore idle/passive state upon stop, timeout, controller disconnect, or error.
- **Profile contamination:** presence of prohibited symbols (`esp_wifi_80211_tx`, `ble_gap_ext_adv_start`, `sdr_tx_run`, or legacy intrusive actions) in `public_unified`, `rx_only`, or `release` FAP builds.
- **Credential or privacy leakage:** Wi-Fi passphrases, private profiles, or sensitive target identifiers echoed in UART logs, SD telemetry, host USB CDC streams, exported archives, or packaged artifacts (including any bypass of `redact_command`).
- **Build / artifact provenance integrity:** mismatches between `manifest.json`, `SHA256SUMS.txt`, runtime `UINFO`/`FGCAP` identity, and the actual compiled binary profile.

## Private-Lab vs. Public-Alpha Boundary

- **`public_unified` (public alpha candidate):** boots passive/disarmed (`auto_tx=0`, `sdr_tx=0`), rejects all TX commands until explicitly armed for a narrow scope and bounded lease duration, excludes uncontrolled experimental SDR TX and legacy intrusive workflows, and fails closed on unknown/mismatched backends.
- **`rx_only` (optional compile-time RX build):** compiles out TX services (`0` TX symbols). Note that compile-time exclusion is not by itself a substitute for independent RF measurement where institutional compliance requires physical verification.
- **`private_lab` (bench-only development profile):** retains experimental SDR DAC TX and bench automation strictly for owned, independently contained laboratory measurement. **Do not flash, redistribute, or treat a `private_lab` image as a public release**, and do not treat a software flag or gain index as proof of physical RF containment or legal output power.

## Operator Responsibilities and Safe-Use Rules

- **Verify before flashing:** check `SHA256SUMS.txt`, `manifest.json`, target chip/board, and post-flash runtime `UINFO` / `FGCAP` / `UTX_STATUS` identity before running any measurement.
- **Lawful and authorized operation only:** passive observation is not authorization to transmit, connect, or publish third-party radio data. Arming a bounded lab session on the device is an operational interlock, **not** regional spectrum or equipment approval; verify local RF regulations for your country, band, antenna, and setup before any transmission.
- **Immediate stop on anomaly:** stop operation immediately (press **Back/OK** on Flipper, issue `stopscan` / `UTX_DISARM`, or disconnect power) upon unexpected RF behavior, loss of control, overheating, repeated watchdog/brownout resets, or suspected data exposure.
- **Protect captures and credentials:** treat raw captures, IQ snapshots, and `wifi_profiles.txt` as sensitive local data. Rotate any credential ever exposed in logs or Git history. The repository's `tools/check_no_secrets.py` check is a narrow hygiene net, not a comprehensive security or privacy audit; see [publication privacy](docs/publication_privacy.md).
