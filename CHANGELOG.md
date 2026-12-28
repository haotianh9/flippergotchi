# Changelog

No public GitHub release has been published (repository remains private; only a private staging draft pre-release `v1.0.0-alpha.1-rc1.1-draft` is staged for maintainer review). Internal FAP version 1.0 and engineering milestones R0–R10 are not public release tags.

## Unreleased — v1.0.0-alpha.1 (proposed)

### Intended public highlights

- One ESP32-S3 unified firmware for passive Wi-Fi/CSI, BLE, bounded SDR measurements and qualified standard low-power lab communication, with automatic shared-radio arbitration and disarmed boot.
- Matching Flipper Zero app, on-device measurement control and structured session recording/export.
- Reproducible build, generated identity/manifest/checksums, supported-hardware list, recovery guide and sanitized example data.
- Experimental capabilities, if separately qualified, documented outside supported core actions.

### Known limits and remaining gates

- **Milestone 24 (`unified-rc1-1`, commit `283c3b9`, [CI run 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469) 6/6 GREEN, 2026-12-27 — repo remains private):**
  - Clean-checkout CI (`362` tests, `vendor/` uninitialized) built matched `public_unified` (`995,024 B`, `482bf3c6...`, `PASS [PUBLIC_UNIFIED]`, boots `DISARMED`), `rx_only` (`806,688 B`, `b0a043c3...`, `PASS [RX_ONLY]`, `0` TX symbols), and `public_release` FAP (`157,856 B`, `5da073b9...`, f7 / SDK `1.4.3` / API `87.1`), with `17/17` CI `SHA256SUMS.txt` OK and exact-CI binaries hardware-qualified on **one unbroken `29.0 min` boot (`091f2e20`, `0` reboots, `0` panics, `0 B` heap leak)**:
    - Single-invocation `tools/test_rc1_tx_suite.py --ble-peer`: **`12/12` S3 + real BLE peer PASS in `22.88 s`** (unauth `ATT 0x05` reject, in-window re-advertising, paired LE SC, **`3/3` IEEE CRC32 Write + Notify + Read**, clean RF stop).
    - **`r7` `14/14`**, **`r9` `14/14`**, CI-FAP **`39,128 B` idle heap + `6/6`** (+ `18/18` v2 live actions & 7 real sanitized Flipper RPC screenshots in [docs/quickstart.md](docs/quickstart.md), verbatim standalone example ZIP repro `6/6`).
    - 10-min passive (**`18/18`**, `203` transitions) and 10-min mixed (**`22/22`**, `356` transitions, `102` low-power lab TX ops) soaks both held **`heap_int_min_floor=60,088 B >= 60,000 B`** and **`0 B` net delta** (`PASS_SMOKE_ONLY`).
    - RC6 current tree/assets/screenshots clean (`0` sensitive) + verified offline backup (`2,823,101 B` bundle) & `0`-leak disposable `git-filter-repo` dry-run (live repo untouched); RC7 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) & SPDX 2.3 SBOM ([docs/sbom_rc1.spdx.json](docs/sbom_rc1.spdx.json), refreshed to `283c3b9`) validated. See [M24 RC1-1 report](experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md) (superseding [M23 RC1-0 report](experiments/sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md)).
- **Milestone 25 (`unified-rc1-1` final qualification on frozen `283c3b9` / CI `52178448469`, zero firmware/FAP edits, 2026-12-28 — repo remains private):**
  - **Phases 1–3 live hardware:** Real owned-LAN Wi-Fi STA `9/10` (`5/5` UDP + `4/5` TCP, `27/27` CRC32, `0` err, `10/10` post-TX CSI `0` ramps; Trial 10 transient 3 s `tcp_connect` fail-closed restore); real BLE GATT Server **`10/10`** (`10/10` unauth `ATT 0x05`, `30` W / `60` R / `30` N, `0` CRC err, RTT `56.5–241.0 ms`, `10/10` silence + CSI restore); BLE Client `BLOCKED_NO_BLE_PERIPHERAL_PEER` (WinRT RPA); Flipper `public_release` `12/12` + interactive `LabArm → BLEAdv [STOP 201.9 ms] → LabDisarm` + `12/12` adverse serial recovery PASS (`0` drops/errors/reboots).
  - **Phase 4A 60-min passive endurance `FAIL` + RCA + grader fix (`265380b`):** Fresh-boot soak (`boot_id=06ded3f1`, `uptime_ms_start=9,385 ms`) ran cleanly for `53.51 min` (`3,210.604 s`, `2,720/2,720` cmds OK, `1,087` transitions, `6,508` leases, `80,428 B` floor, `0 B` drift), then permanently hung silently at `seq=2721` (`USCHED`, `129` unanswered `lines: []`). Root-cause analysis identified unsubscribed `app_main` TWDT + unbounded `esp_nimble_hci_deinit()` / `nimble_port_stop()` blocking across `1,627+` NimBLE init/deinit cycles; endurance grader blindspot fixed fail-closed (`265380b`, re-grade exit `1` `FAIL`). **Phase 4B & Phase 5** are `BLOCKED_S3_HUNG_NEEDS_PHYSICAL_RST`.
  - **Non-destructive RC5/RC6/RC7 closeout merged:** RC5 clean-host onboarding rehearsal + Quickstart manifest fix (`bd571e8`, [report](experiments/sdr_integration/rc5_onboarding_rehearsal_2026-12-28.md)); RC6 `13,679`-file local-originals backup + restore proof (`0` mismatches) + refreshed `78dced9` `0`-leak dry-run + GitHub inventory (`8d07cc3`, [docs/publication_privacy.md](docs/publication_privacy.md)); RC7 forensic provenance dossier confirming `vendor/NoModem/components/esp_sdr/` is `GPL-3.0-or-later` (not `AGPL-3.0`), `50` FAP C/H files (`149` named `GLOBAL UND`), and `tools/check_source_provenance.py` (`ed7890e`, [dossier](docs/rc7_licensing_provenance_dossier.md)). See [M25 final qualification report](experiments/sdr_integration/rc1_1_final_qualification_2026-12-28.md).
- **Honest open gates before any public alpha tag:**
  - Resolve the Phase 4A 53.6-min hang (tap physical `RST` on `283c3b9` or open `unified-rc1-2` with TWDT/NimBLE hardening) and pass fresh-boot `60-min` (`3,600 s`) continuous passive & mixed wall-clock endurance soaks (RC3) plus Phase 5 `rx_only` spot-check & rollback.
  - Calibrated external RF power measurement (`sdr_calibrated=0`, driver readback only; unshielded S2 ambient CH11 masked `2.0 dBm` SoftAP) (TX-B / RC4).
  - SoftAP client exchange, non-RPA BLE peripheral peer (Phase 2B), and 2nd ESP-NOW peer exchange (TX-C / TX-D / TX-F).
  - Physical blank-second-board first-time install and direct rollback rehearsal (RC5; host-side rehearsal passed).
  - Owner-executed credential rotation, live history rewrite, and GitHub-side Actions/log cleanup (RC6 `NO-GO`).
  - Owner Maintainer Licensing Decision Gate sign-off on FAP GPL-3.0 linkage (Gate G1), `sdr_rx` provenance (Gate G2), and FAP SPDX headers (Gate G4) (RC7 `NO-GO`), plus explicit owner publication sign-off (RC9).
- LTE/NR synthetic selftests passed; indoor ambient sweeps detected no valid cells. No cellular modem claim.
- Full-rate IQ streaming, calibrated absolute RF power, and confirmatory multi-site autonomous measurement are not promised.
- Qualified ordinary Wi-Fi/BLE TX is in the revised first-release scope. Advanced experimental SDR TX requires separate contained-lab qualification; unrestricted waveforms and legacy intrusive/credential-oriented workflows are outside first public distribution. See [low-power TX contract](docs/low_power_radio_tx.md).

See [first release](docs/first_public_release.md), [validation matrix](docs/flippergotchi_validation_matrix.md) and [experiment index](experiments/README.md). Replace this draft with exact accepted features, fixes, known issues and artifact identities at the approved tag; do not invent a release date.
