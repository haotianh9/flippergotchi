# Contributing to FlipperGotchi

FlipperGotchi is preparing its first public alpha (`v1.0.0-alpha.1`, proposed). Before making changes, read:

- [First public release gates](docs/first_public_release.md) (authoritative alpha scope and RC1–RC9 gates)
- [Unified low-power TX contract](docs/low_power_radio_tx.md) (TX authorization, power caps, and TX-A–TX-F acceptance)
- [Quickstart](docs/quickstart.md) (end-user onboarding, hardware wiring, and installation/recovery paths)
- [Project structure](PROJECT_STRUCTURE.md), [Architecture](docs/flippergotchi_architecture.md), and [Validation matrix](docs/flippergotchi_validation_matrix.md)
- [Evidence policy](docs/evidence_policy.md) and [Third-party notices](THIRD_PARTY_NOTICES.md)

Prioritize reliable, reproducible passive measurements, fail-closed safety boundaries, and qualified low-power standard Wi-Fi/BLE laboratory communication.

## Clean-Clone Contributor Workflow (No Vendor Submodules)

Ordinary development, host analysis, regression tests, Flipper FAP builds, and Unified ESP32-S3 builds do **not** require initializing any of the nine optional upstream reference submodules under `vendor/`.

1. Clone the repository **without** `--recursive`:
   ```sh
   git clone https://github.com/haotianh9/flippergotchi.git
   cd flippergotchi
   ```
2. Leave `vendor/` uninitialized and read-only. Never edit files inside `vendor/` unless explicitly approved for a documented upstream pin review.
3. Do not depend on private maintainer directories, absolute workstation paths, or gitignored local captures. Every documented build and test command must succeed on a clean checkout.
4. Keep raw hardware captures, IQ files, device config exports (`wifi_profiles*.txt`, `active_targets.txt`, `router_speed_test.txt`, `start_debug.txt`), and personal lab notes in gitignored paths (`experiments/`, `private/`) — never commit them to Git. See [publication privacy](docs/publication_privacy.md).

## Private-Lab vs. Public-Alpha Boundary

FlipperGotchi maintains strict separation between public-alpha profiles and private bench research:

| Build profile / artifact | Public alpha status | Allowed capabilities |
| --- | --- | --- |
| `public_unified` (S3) + `release` FAP | Primary public candidate | Passive Wi-Fi/CSI, BLE observer, SDR RX; qualified low-power standard Wi-Fi/BLE lab TX only after explicit bounded authorization (`boots DISARMED`, `auto_tx=0`, `sdr_tx=0`). |
| `rx_only` (S3) | Optional compile-time RX candidate | Receive-only (`lab_tx=0`, `sdr_tx=0`, zero TX symbols enforced by `no_tx.cmake`). |
| `private_lab` (S3) / `dev` bench workflows | **Not a public release artifact** | Bench-only experimental SDR DAC TX / `auto_tx=1` or legacy research workflows. Never stage, relabel, or distribute as a public release binary. |

Contribution rules for RF and transmit paths:

- **No intrusive or uncontrolled TX in public artifacts:** do not add deauth, credential/handshake-oriented workflows, beacon/probe spam, arbitrary raw 802.11 injection, public-network cellular TX, or unrestricted waveform/power controls to the public release distribution or release FAP.
- **Zero autonomous TX:** passive automation (`Auto`, scheduler previews, `Walk Survey`), boot/reset paths, and selftests must never transmit or auto-arm.
- **Common policy boundary:** any standard TX feature proposed for `public_unified` must obey [docs/low_power_radio_tx.md](docs/low_power_radio_tx.md) — explicit bounded authorization checked across the full operation lifetime, fail-closed power configuration and readback before initial frames, clean radio teardown/restoration on stop/expiry/fault, host negative tests and actual relevant hardware/peer evidence. External calibrated RF measurement is deferred for minimum alpha standard services; nominal values are not measured power or certification. Advanced experimental RF remains separately gated.

## Offline Verification and Build Checks

Run the full offline verification suite before opening a pull request or running hardware tests:

```sh
python tools/check_doc_links.py
python tools/check_reward_parity.py
python tools/check_no_secrets.py --staged-only-if-staged
python tools/verify_evidence_manifest.py tests/fixtures/minimal_run/run_info.json
python -m unittest discover -s tests -p 'test_*.py' -v
```

To verify the self-contained RC1 analysis example specifically:

```sh
python -m unittest tests/test_rc1_example_repro.py -v
```

Write new Python unit tests under `tests/test_*.py` using the Python standard library `unittest.TestCase` so they run cleanly under both `python -m unittest discover` (used in CI) and `pytest`.

### Firmware Build Hygiene (When Modifying Firmware)

- **Flipper Zero FAP (`firmware/flipper_app/`):**
  - Use official Flipper firmware APIs only (no private APIs).
  - Preserve Expansion disable/restore on UART acquisition/exit, OTG power state preservation, and command password redaction (`redact_command`).
  - Keep modules small (one concern per file under `services/`).
  - Build and verify both `public_release` (fail-closed default: `ufbt` or `ufbt --extra-define=FLIPPERGOTCHI_PUBLIC_RELEASE=1`) and `dev` (`ufbt --extra-define=FLIPPERGOTCHI_PROFILE_DEV=1`) FAP profiles against the pinned `ufbt` / `f7` SDK version documented in `.github/workflows/build.yml` (`ufbt` `0.2.6`, `f7` SDK `1.4.3`, API `87.1`).
- **Unified ESP32-S3 (`firmware/esp32_firmware/unified/`):**
  - Build against pinned ESP-IDF `v6.1.1` (commit `051e4c4eb20346e043cdd47bc388fde75ff8af63`) using `tools/build_unified_s3.ps1 -Profile <public_unified|rx_only>` or `idf.py`.
  - Confirm `radio_guard.ld` SRAM dump-bank assertions pass, `no_tx.cmake` symbol checks pass for every affected profile, and internal free heap remains `>= 60,000 B` during runtime tests.
- **No automatic flashing:** build and test scripts must never flash attached hardware unless the operator explicitly invokes a flashing command and has a verified direct-USB recovery/rollback path ready. See the [hardware development guide](docs/current_hardware_development_guide.md).

## Pull Requests and Evidence Discipline

- Keep each PR focused on one problem or work package.
- Explain the motivation, affected components, tests run, failure modes, compatibility impact, and exact evidence type (offline unit test, fake-radio simulation, or live hardware).
- **Do not conflate compilation or simulation with hardware acceptance.** Never claim a hardware gate passed without recorded hardware evidence from the exact candidate binary hashes.
- **Preserve negative results and hard thresholds.** Do not relax pass/fail thresholds (such as the `60,000 B` internal free heap floor or `>= 100` cross-service transitions) after observing a failure. If an optional feature fails qualification, disable or omit it explicitly rather than weakening safety guards.
- Avoid destructive Git operations (`reset --hard`, force-push) on shared branches.

## Bug Reports

Include:

- Exact release tag or Git commit SHA, and binary SHA-256 hashes from `manifest.json` / `SHA256SUMS.txt` (if applicable)
- Flipper Zero firmware version, FAP target/API, and FAP build profile (`release` vs `dev`)
- ESP32-S3 board/module revision, flash/PSRAM size, and firmware profile (`public_unified`, `rx_only`, or `private_lab`)
- Host OS and Python / `esptool` version
- Minimal reproducible steps using owned or controlled test sources, expected vs. actual behavior, and sanitized counters or synthetic fixtures
- Clear statement of whether the observation came from real hardware or offline simulation

Never attach Wi-Fi passphrases, private profiles, raw third-party frames or IQ captures, real third-party BSSIDs/SSIDs, personal device names, or private workstation paths to public issues. Report security or RF safety defects privately via [SECURITY.md](SECURITY.md).

## Licensing, Provenance, and Rights

Original rights-cleared FlipperGotchi material is licensed under the custom source-available [`LICENSE`](LICENSE) (`LicenseRef-MITNC-1.0`, which is **not** an OSI-approved open-source license). Third-party libraries, SDKs, and upstream references retain their own licenses and copyright notices; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

By submitting a contribution, you confirm that:

1. You have the right to submit the code, documentation, or synthetic test data.
2. Any third-party code, header, asset, or standards table referenced or adapted is explicitly disclosed with its upstream source, commit/version, and license.
3. No incompatible copyleft/proprietary combination is introduced into public release artifacts without an explicit maintainer licensing resolution.
4. No synthetic fixture reuses real captured identifiers, credentials, or personal data.
