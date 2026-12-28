# Unified low-power radio communication — engineering and acceptance contract

**Current alpha decision (2026-12-28):** existing equipment only; no external calibrated RF instrument or second peer board required for the first alpha. This removes a project qualification task, not legal radio-use obligations or evidence limitations. See [first public release](first_public_release.md) for the active checklist. Preserve the unified runtime, MITNC rights boundary and private advanced research.

## 1. One runtime, three operating contexts

- Field: passive/disarmed by default, autonomous observation never initiates TX; optional genuinely compile-time RX-only.
- Standard lab: authorized, bounded, tested ordinary Wi-Fi/BLE communication through supported SDK interfaces and one shared-radio kernel. No routine firmware swaps or reboot.
- Advanced lab: experimental SDR/cellular TX remains private, separately contained and qualified; no unrestricted waveform or public-network cellular TX in alpha.

## 2. Capability matrix and work order

| Service | M26 evidence / current alpha disposition |
| --- | --- |
| Passive Wi-Fi/CSI, BLE, SDR RX | Tested; retain subject to distribution rights |
| Active Wi-Fi discovery and STA | STA 10/10; standard controlled owned-link scope |
| BLE advertising / GATT server | Advertising and actual encrypted server exchanges verified (9/10 + 149/150); retain failures |
| BLE central/client and SoftAP | Optional focused existing-peer test; if unavailable/fails, defer |
| ESP-NOW | Defer bidirectional support; no second compatible board |
| SDR TX, LTE/NR communication | Private research, not required |
| RX-only | Live 6/6 and rollback; symbol exclusion is not measured RF silence |

## 3. Low-power policy (required before any TX is admitted)

For ordinary standard Wi-Fi/BLE, retain documented SDK controls, conservative nominal defaults (Wi-Fi 2 dBm, BLE -9 dBm on M26) and existing bounded caps. Verify setting/readback, supported board/antenna/profile, application before initial operation, failure propagation, expiry, cancellation, fault and idle/disarmed restoration. No automatic power escalation; fail closed if configuration or permitted operation is uncertain. Keep explicit authorization and approved owned-peer context. Do not enable unsupported services merely because compiled code exists.

These are nominal controller/driver values, not calibrated conducted power/EIRP, peak/average measurement, or proof of physical RF silence or regulatory conformity. `sdr_calibrated=0` remains the correct status; no independently measured emission ceiling is claimed. Applicable regional equipment/channel/power and laboratory restrictions remain. Where physical certification/measurement is required for a use, do not claim that use is qualified. Advanced experimental TX retains separate physical/containment requirements.

## 4. Engineering work packages

| ID | Current minimum acceptance |
| --- | --- |
| TX-A | Passive boot, explicit bounded scope, all dispatch paths fail closed |
| TX-B | Driver setting/readback and cap checks, error/stop telemetry; calibrated physical measurements deferred, not marked passed |
| TX-C | Tested standard owned-link Wi-Fi; SoftAP optional existing-peer exchange |
| TX-D | Tested BLE server and advertising; central/client optional; preserve authentication and reject failures |
| TX-E | Exact M26 two strict 60-min runs passed; repeat affected tests only if executable/configuration changes |
| TX-F | ESP-NOW and advanced TX deferred; maintain explicit unsupported admission |

Use existing [radio-state restore checks](radio_state_restore_acceptance.md) and [first release](first_public_release.md). No new physical or hardware-test result is established by this scope revision.

## 5. Historical milestone evidence and sources

Historical open items and test thresholds below remain part of the evidence record; the current alpha scope is sections 1–4 above. No prior failure or unmeasured quantity is reclassified as a pass.

- **Milestone 26 `unified-rc1-2` exact-CI live qualification (`68c1bd6`, [CI run 52259810259](https://github.com/haotianh9/flippergotchi/actions/runs/52259810259) `6/6` GREEN, [M26 report](../experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md), 2026-12-28):**
  - **TX-A (CI profiles, fail-closed lockout & live `rx_only`):** Exact CI `public_unified` (`1,007,440 B`, `f0b3f9f6...`, `PASS [PUBLIC_UNIFIED]`, boots `DISARMED`, `UFAULT_SELFTEST ok=1` all 7 sub-checks, `rf_uncertain=0`) and live flashed CI `rx_only` (`813,840 B`, `dac6954a...`, `PASS [RX_ONLY]`, `0` TX symbols; `test_rc1_tx_suite.py --profile rx_only --require-fault-selftest` **`6/6` PASS**, all `7` TX cmds fail-closed `build_disabled err=262`, Flipper `LabStat` logged `PROFILE:rx_only LAB_TX:0`, verified `3/3` rollback to `public_unified` `boot_id=802dfb84`) verified live alongside `public_release` FAP (`157,860 B`, `3e175ff9...`, `Deauth` & `SDRTx` rejected fail-closed).
  - **TX-B (common driver power policy — calibrated external RF instrument still open):** Wi-Fi `8 qdBm` (`2.0 dBm`, cap `34`) & BLE `-9 dBm` (cap `0`) readback and cap rejects PASS; **`sdr_calibrated=0`** (`tx_b_calibrated_rf_power=BLOCKED_NO_INSTRUMENT`, driver readback only; S2 `COM11` two-board check skipped due to Phase 0 ROM-bootloader USB error).
  - **TX-C (real owned-LAN Wi-Fi STA `10/10` PASS; SoftAP client still open):** Phase 2B passed **`10/10`** (`5/5` UDP + `5/5` TCP, `30/30` IEEE CRC32 packets, `crc_err=0`, `0` timeouts, `tx_pwr_qdbm=8`, `10/10` post-TX `UCSI ramp_detected=0`, `75,468 B` floor), closing M25's isolated TCP connect timeout. SoftAP client exchange (`sta_joined=0` in mixed soak) remains `BLOCKED_NO_PEER`.
  - **TX-D (real BLE GATT Server `9/10` + `149/150` mixed; BLE Client RPA discovered/connected, encrypted round-trip open):** Phase 2C BLE Server achieved **`9/10`** (`9/9` unauth `ATT 0x05`, `27` W / `27` R / `27` N, `0` CRC err, `75,176 B` floor; Trial 10 S3 `ok=1`, host `bleak` scan miss) plus **`149/150`** real authenticated encrypted BLE GATT Server passes (`298` W / `298` R / `298` N, `0` CRC err) in Phase 3B mixed 60-min soak. Phase 2D BLE Client (`UBLE_GATT_CLI svc=1`) proved RC1-2 128-bit UUID LTV RPA **`discovered=1`** and **`connected=1`** (`0/1` full encrypted echo due to Win11 unpackaged Win32 `GattServiceProvider` `auth_reject`; Win11 host `ABORTED→STARTED` start race fixed in `tools/ble_gatt_peer_test.py`).
  - **TX-E (BOTH strict fresh-boot 60-min passive & 60-min mixed `--ble-peer` endurance PASS):** Phase 3A **`PASSIVE_60MIN_QUALIFIED` (`24/24`, `boot_id=3c3db584`)**: `3,613.356 s` S3 uptime, `1,231` transitions, `3,091/3,091` cmds, **`80,380 B` floor**, **`0 B` delta**, `tx_always_disarmed=True`; Phase 3B **`MIXED_60MIN_QUALIFIED` (`28/28`, `boot_id=fbe7b600`)**: `3,609.633 s` S3 uptime, `1,049` transitions, `300` TX ops (`150` SoftAP `<=8 qdBm` + `150` BLE GATT `-9 dBm`, `0` SDR TX), **`149/150` real BLE peer passes**, `2,711/2,711` cmds, **`75,584 B` floor**, **`0 B` delta**, `rf_owner_final=IDLE`, `final_tx_armed=0`, `0` reboots/ramps/faults/drops.
  - **TX-F (ESP-NOW & advanced SDR TX):** `UESPNOW` 5/5 send-only smoke passes; authenticated 2nd ESP-NOW peer exchange remains `BLOCKED_NO_PEER`; `USDR_TX` remains compile-time disabled (`build_disabled`).
- **Milestone 24 `unified-rc1-1` exact-CI live proof (`283c3b9`, [CI run 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469), [M24 report](../experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md), 2026-12-27):**
  - **TX-A (CI profiles, admission & disarmed boot):** `public_unified` (`995,024 B`, `482bf3c6...`, `PASS [PUBLIC_UNIFIED]`, `sdr_tx` absent, boots `DISARMED`) and `rx_only` (`806,688 B`, `b0a043c3...`, `PASS [RX_ONLY]`, `0` TX symbols) built cleanly in CI (`vendor/` uninitialized) alongside `public_release` FAP (`157,856 B`, `5da073b9...`, `Deauth` and `SDRTx` rejected fail-closed). `USDR_TX` returns `build_disabled`, `5/5` disarmed TX rejects, wrong-scope reject, mid-op `STOP` cancel (`19 ms`), lease expiry (`2,019 ms`), and `UTX_DISARM` on FAP exit all verified live.
  - **TX-B (common driver power policy — external RF instrument still open):** `UTX_POWER_SELFTEST ok=1 conn_fail_closed=1`, `UBLE_GATT_SELFTEST ok=1 auth_policy_ok=1 unauth_rejected=1 pwr_fail_closed_ok=1`, Wi-Fi `8 qdBm` (`2.0 dBm`, cap `34`) & BLE `-9 dBm` (cap `0`) readback and cap rejects PASS (`tx_b_driver_power_policy=PASS`). **Honest open gate:** `sdr_calibrated=0`, `tx_b_calibrated_rf_power=BLOCKED_NO_INSTRUMENT` (driver readback only, no externally calibrated RF power instrument; unshielded S2 CH11 `delta=-3.0`, `return_to_baseline=1`).
  - **TX-D (real over-the-air BLE GATT bidirectional exchange — PASS):** Single-invocation `tools/test_rc1_tx_suite.py --ble-peer` passed **`12/12` S3 + real BLE peer checks in `22.88 s`** on unbroken CI boot `091f2e20`: host Intel BT LE (`bleak-3.1.0`) ↔ S3 `UBLE_GATT_SRV auth=enc` (`-9 dBm`) verified unauthenticated Read & Write `ATT 0x05` reject (`unauth_rejects=1`), in-window re-advertising, paired LE SC (`authenticated=1`), **`3/3` IEEE CRC32 `FGECHO`→`FGACK` Write + Notify + Read** (`crc_err=0`, `integrity_ok=1`, `rf_owner=IDLE`, `clean_disconnect=1`).
  - **TX-C / TX-F (Wi-Fi STA/SoftAP & ESP-NOW — peer data exchange still open):** `UWIFI_TX_SELFTEST ok=1`, `UWIFI_AP ok=1 ch=11 tx_pwr_qdbm=8`, `UESPNOW ok=1 5/5 tx_pwr_qdbm=8`, and `UCSI ok=1 ramp_detected=0` pass; `tx_c_wifi_bidi` and `tx_f_espnow_bidi` remain honestly `BLOCKED_NO_PEER`.
  - **TX-E (10-min passive + 10-min mixed smoke on unbroken `29.0 min` CI boot `091f2e20` — 60-min soak still open):** Passive **`18/18` PASS** (`605.921 s`, `203` transitions) and Mixed **`22/22` PASS** (`609.872 s`, `356` transitions, `102` admitted low-power lab TX ops = `51` BLE GATT `-9 dBm` + `51` SoftAP `2.0 dBm`, `0` SDR TX, `51/51` post-TX CSI `0` ramps), both with **`heap_int_min_floor=60,088 B >= 60,000 B`** and **`0 B` net heap delta** (`PASS_SMOKE_ONLY`). Full `60-min` (`3,600 s`) passive and mixed runs remain open.
- **Milestone 23 `unified-rc1-0` historical baseline ([RC1-0 report](../experiments/sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md), 2026-12-27):** First three-profile build (`public_unified` `8c7a2eb7...`, `rx_only` `d373139f...`, `private_lab` `b69fd146...`), 10-min passive `12/12` (`61,312 B` floor), `10/10` S3 TX checks (superseded by M24 `unified-rc1-1` above).
- [M22](../experiments/sdr_integration/r9_4_p0_ram_ota_and_ab_stats_2026-12-26.md): `unified-r9-4` RAM headroom (`59,960 B`), `auto_arm` preserve, two-board `2472 MHz` CW (`+21/+51/+47` codes), `N=5` R9 A/B stats.
- [M21](../experiments/sdr_integration/r9_3_sdr_tx_trials_2026-12-26.md): private SDR TX engineering experiments (`unified-r9-3`, historical bench baseline).
- [M20](../experiments/sdr_integration/r9_2_e2e_mib_and_r8_soak_2026-12-26.md): earlier `26,244 B` soak & OFDM MIB E2E selftests.
- [Espressif ESP32-S3 overview](https://www.espressif.com/en/products/socs/esp32-s3/), [Wi-Fi API](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/network/esp_wifi.html), [BLE controller TX power](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/bluetooth/controller_vhci.html), [ESP wireless TX power guide](https://docs.espressif.com/projects/esp-techpedia/en/latest/esp-friends/advanced-development/performance/modify-tx-power.html). Confirm the exact pinned SDK and physical board before assigning values. These are hardware/API reference facts, not project acceptance or regulatory approval.


## 6. M23 source and evidence audit (2026-12-27)

Reviewed at [6828839](https://github.com/haotianh9/flippergotchi/commit/682883978dd423ece70222ed7bc3fed13927e4f6), against the actual M23 report and current sources. This is a read-only engineering audit, not a new experiment or a claim that the fixes below are implemented.

| Work package | Verified progress | Remaining acceptance |
| --- | --- | --- |
| TX-A | Three explicit profiles, local symbol checks and disarmed rejection smoke tests | Full dispatch/launch/auto and ongoing operation permission checks; deny unqualified functions. RX-only symbol exclusions are not proof of measured RF silence. |
| TX-B | Common power configuration/readback; nominal Wi-Fi 2 dBm and BLE -9 dBm | Independent calibrated output and stop evidence not present. Initial SoftAP emission and every connected BLE power state need verified caps; audit ordering, error propagation, cancellation and reset. Do not describe a driver setting as minimum legal power or measured dBm. |
| TX-C | Active scan and SoftAP start passed; STA code exists | M23 has no attached SoftAP client or accepted normal bidirectional Wi-Fi data exchange; establish owned-link end-to-end acceptance. |
| TX-D | GATT client/server and BLE security support are compiled; server initialization passed | M23 `connected=0, writes=0, reads=0`. Security enablement alone is insufficient: reviewed GATT characteristics do not establish authenticated access, connection-power failures need to propagate, and long-running tasks need continuous authorization/stop verification. Verify actual paired/authorized peer access, read/write/notification and negative cases before exposing the service. |
| TX-E | 10-min passive 12/12, 61,312 B minimum heap | Run distinct passive and mixed 60-min endurance suites, >=100 actual transitions, queue/stack/observation/transport and stop checks. Only 1,312 B above the existing minimum; do not relax it. |
| TX-F | ESP-NOW send smoke and private advanced research retained | Send-only evidence is not delivery; current broadcast test is not a qualified authenticated peer exchange. Optional functions remain individually gated. |

FAP action registry still contains legacy development entries and old auto eligibility in `dev` builds; in M26 `unified-rc1-2` (`68c1bd6`, [CI run 52259810259](https://github.com/haotianh9/flippergotchi/actions/runs/52259810259)), exact CI binaries closed both **strict fresh-boot 60-min passive (`24/24`, `80,380 B` floor) and 60-min mixed `--ble-peer` (`28/28`, `75,584 B` floor, `149/150` real BLE peer passes) endurance**, **Wi-Fi STA `10/10`**, **BLE Server `9/10` + `149/150` mixed**, **`UFAULT_SELFTEST ok=1`**, and **live CI `rx_only` `6/6` + verified rollback**, while calibrated external RF power (TX-B), BLE Client encrypted round-trip on a non-Win32 peripheral peer (TX-D; `discovered=1, connected=1` proven), dedicated `10/10` BLE Server repeat, SoftAP client & 2nd ESP-NOW peer exchange (TX-C/TX-F), and S2 `COM11` replug remain honestly open. The primary next work order and RC status are maintained in [first public release](first_public_release.md#3-next-work-order--rc1-2-and-mitnc-preserving-publication), not duplicated here.
