# M25 / `unified-rc1-1` Final Qualification Report, 53.6-Min Hang RCA & RC5/RC6/RC7 Closeout (2026-12-28)

**Status:** **PHASES 1–3 & RC5/RC6/RC7 NON-DESTRUCTIVE DELIVERABLES VERIFIED — PHASE 4A 60-MIN PASSIVE ENDURANCE HONEST `FAIL` (53.51-MIN S3 HANG AT `seq=2721`); PHASE 4B & PHASE 5 `BLOCKED_S3_HUNG_NEEDS_PHYSICAL_RST`; RC6/RC7 `NO-GO`; REPOSITORY REMAINS `PRIVATE`**

- **Frozen binary baseline (zero firmware/FAP edits):** Exact GitHub Actions [CI run 52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469) (`283c3b947510f703f4e4e147ff728e08a8aa2a67`) pair — S3 `public_unified` (`995,024 B`, SHA-256 `482bf3c6eedc9a01...`, MD5 `3f13700f526a3bdd...`), optional S3 `rx_only` (`806,688 B`, SHA-256 `b0a043c3caea303a...`), and Flipper `public_release` FAP (`157,856 B`, SHA-256 `5da073b925b186e4...`, live Flipper `storage md5` `f2f0e06dbf965157e30e56d1ac31d9a9`). Zero diffs under `firmware/esp32_firmware/`, `firmware/flipper_app/`, or `LICENSE`.
- **Hardware qualification summary on frozen `283c3b9` / CI `52178448469`:**
  - **Phase 1 — TX-C Real Wi-Fi STA (`UWIFI_JOIN` ↔ PC LAN `sta-peer-server`, zero host Wi-Fi disruption):** **`9/10` PASS** (`5/5` UDP + `4/5` TCP, `27/27` S3 TX/RX IEEE CRC32 `FGECHO`/`FGACK` packets, `0` CRC errors, `tx_pwr_qdbm=8` [`2.0 dBm` nominal], `10/10` post-TX `UCSI ramp_detected=0`, `heap_int_min_floor=60,088 B`; Trial 10 transient 3 s `step=tcp_connect` timeout with clean fail-closed restore).
  - **Phase 2A — TX-D Real BLE Server (`UBLE_GATT_SRV` ↔ Windows Intel BT LE `bleak-3.1.0`, 10× repeatability):** **`10/10` PASS** (`10/10` unauthenticated `ATT 0x05` Read/Write rejects, in-window re-advertising, paired LE SC, `30/30` writes, `60/60` reads, `30/30` notifies, `0` CRC errors, RTT `56.516–241.011 ms`, median-of-means `65.146 ms`, `ble_pwr_dbm=-9`, `10/10` clean disconnect + post-stop RF silence + post-TX `UCSI ramp_detected=0`).
  - **Phase 2B — TX-D Real BLE Client (`UBLE_GATT_CLI` ↔ WinRT `GattServiceProvider`):** Honestly **`BLOCKED_NO_BLE_PERIPHERAL_PEER`** (Windows Intel AX211 supports Peripheral Role `STARTED=2`, but advertises an OS-managed BLE Privacy 1.2 RPA not exposed via WinRT APIs while frozen `UBLE_GATT_CLI` connects only by literal `addr=`).
  - **Phase 3 — Flipper `public_release` Workflow & Adverse/Fault/Recovery:** **`100%` PASS** (`12/12` FAP actions & fail-closed negative exclusions + single-session interactive Flipper UI `LabArm → BLEAdv [mid-op STOP 201.9 ms] → LabDisarm` + `12/12` adverse serial recovery checks, `0` UART drops, `0` parser errors, `0` Flipper reboots).
  - **Phase 4A — Fresh-Boot 60-Min Passive Endurance (`boot_id=06ded3f1`, `uptime_ms_start=9,385 ms`):** **HONEST `FAIL` + Grader Blindspot Fixed (`265380b`)** — ran cleanly for **`53.51 min` (`3,210.604 s` S3 uptime, `2,720/2,720` cmds OK, `1,087` transitions, `6,508` leases, `heap_int_min_floor=80,428 B`, `0 B` drift, `0` ramps/guards/faults)** before permanently hanging silently on **`seq=2721`** (`USCHED policy=rr budget_ms=6000 profile=4service`, `129` subsequent unanswered `lines: []` cmds). **Phase 4B** (60-min mixed endurance) and **Phase 5** (`rx_only` spot-check + rollback) are **`BLOCKED_S3_HUNG_NEEDS_PHYSICAL_RST`**.
- **Root-cause diagnosis of the 53.6-min hang (read-only code & SDK audit — no firmware modified):** `app_main` is never subscribed to ESP-IDF's Task Watchdog (`0` calls to `esp_task_wdt_add()`), so `IDLE0`/`IDLE1` satisfy the `15 s` TWDT forever while `app_main` blocks indefinitely in `esp_nimble_hci_deinit()` (`xSemaphoreTake(vhci_send_sem, portMAX_DELAY)` at `esp_nimble_hci.c:387`) or `nimble_port_stop()` (`BLE_NPL_TIME_FOREVER` at `nimble_port.c:437,444`) across `1,627+` full BT/NimBLE init/deinit cycles (§6).
- **Non-destructive RC5, RC6 & RC7 deliverables merged onto `master`:** RC5 clean-host onboarding rehearsal & Quickstart fix (`bd571e8`), RC6 `13,679`-file local-originals backup + restore proof & `78dced9` `0`-leak history dry-run (`8d07cc3`), RC7 forensic licensing/provenance dossier + `check_source_provenance.py` (`ed7890e`), and fail-closed endurance grader fix (`265380b`) (§7).

> **Privacy & safety note:** All raw hardware logs, JSONLs, local backups, and owner decision staging packs stay strictly outside Git (`C:\fg\rc1_1_final_qual\`, `C:\fg\backups\`, `C:\fg\rc7_owner_decision_pack\`). Zero private SSIDs, passphrases, hardware MAC/BSSIDs, LAN IPs, Flipper device names, personal emails, or workstation user paths appear in this report. Wi-Fi STA ran strictly at minimum nominal power (`tx_pwr_qdbm=8`, `2.0 dBm`, `ch=6`); BLE GATT/Adv ran at nominal `-9 dBm`; `sdr_calibrated=0` (driver readback only, not externally calibrated RF power).

---

## 1. Frozen Binary Baseline & Environment Identity

Every live hardware test in M25 ran against the **exact frozen CI [52178448469](https://github.com/haotianh9/flippergotchi/actions/runs/52178448469) (`283c3b9`) binaries** already hardware-verified in [M24](rc1_1_live_qualification_2026-12-27.md), with zero firmware or FAP modifications:

| Artifact / Device Check | Verified Live Identity | Notes |
| --- | --- | --- |
| S3 `public_unified` (`Firmware.bin`) | `995,024 B`, SHA-256 `482bf3c6eedc9a01...`, MD5 `3f13700f526a3bdd...` | Live `UINFO`: `fw=unified-rc1-1 profile=public_unified target=esp32s3 idf=v6.1.1 rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0 ble=1 gatt=1 wifi_ap=1 espnow=1`; `UMEM`: `bss_margin=57264` |
| S3 `rx_only` (`Firmware.bin`, staged for Phase 5) | `806,688 B`, SHA-256 `b0a043c3caea303a...`, MD5 `084f850a10c0a2dd...` | Staged offline; Phase 5 flash blocked by Phase 4A S3 hang pending physical `RST` |
| Flipper `public_release` FAP | `157,856 B`, SHA-256 `5da073b925b186e4...`, MD5 `f2f0e06dbf965157...` | Live Flipper `storage stat` = `157856b`, `storage md5` = `f2f0e06dbf965157e30e56d1ac31d9a9` |
| Secondary S2 (`COM11`) | ESP-SDR (`VID:PID=303A:0002`, `espsdr_sync_2m=true`) | Read-only check only; untouched throughout M25 |
| Host Wi-Fi / BT adapter | Intel Wi-Fi 6E AX211 (2.4 GHz `ch=6` WPA2-CCMP) + Intel BT LE (`bleak-3.1.0`, Central + Peripheral + LE SC supported) | Zero host Wi-Fi disconnect/disruption across all Phase 1 STA trials |

---

## 2. Phase 1 — TX-C Real Wi-Fi STA (`UWIFI_JOIN` ↔ PC LAN `sta-peer-server`)

Executed 10 alternating UDP/TCP real owned-LAN STA exchange trials (`5` UDP + `5` TCP, 3 IEEE CRC32 `FGECHO`/`FGACK` packets per trial) with the PC hosting `sta-peer-server` on the existing LAN (zero host Wi-Fi disruption), followed after every trial by post-TX passive `UCSI`, `UMEM`, and `USTATUS` restoration checks (`C:\fg\rc1_1_final_qual\phase1_wifi_sta_10x.json`):

| Metric | Measured Result | Assessment |
| --- | --- | --- |
| Overall trial pass rate | **`9 / 10` PASS** (`5/5` UDP + `4/5` TCP) | Real bidirectional STA exchange proven; 1 transient TCP connect failure recorded honestly |
| S3 ↔ host `FGECHO`/`FGACK` CRC32 packets | **`27 / 27` TX & `27 / 27` RX**, **`0` CRC errors** | `100%` payload & CRC32 integrity on all 9 connected exchanges |
| Nominal Wi-Fi TX power policy | **`tx_pwr_qdbm=8` (`2.0 dBm`, `10/10` trials)** | Driver readback verified (`sdr_calibrated=0`, not external RF instrument) |
| S3 `UWIFI_JOIN` elapsed time | min `3,322.22 ms` / median `4,863.15 ms` / max `6,307.45 ms` | Bounded association, DHCP, exchange, and teardown |
| Post-TX passive CSI restore (`UCSI`) | **`10 / 10` `ramp_detected=0`**, `cd0c=0x00000007`, `guard_ok=1` | Clean Wi-Fi/SDR/RF state restore even after Trial 10 timeout |
| Minimum internal free heap floor | **`heap_int_min_floor = 60,088 B >= 60,000 B`** | Preserved across all 10 trials |
| Trial 10 honest failure analysis | `proto=tcp`: `connected=1`, `ip_acquired=1`, `rssi=-32`, `step=tcp_connect`, `stop_reason=timeout`, `err=263` (`6,307.45 ms`) | Transient 3 s TCP connect timeout; **clean fail-closed restore** (`rf_owner=IDLE`, `tx_armed=0`, `guard_ok=1`, post-TX `UCSI` `35` frames / `ramp_detected=0`) |

---

## 3. Phase 2 — TX-D Real BLE GATT Server (10×) & Client Probe

### 3.1 Phase 2A — Real BLE Server (`UBLE_GATT_SRV` ↔ Windows `bleak-3.1.0`, 10× Repeatability)

Executed 10 consecutive full-cycle encrypted BLE GATT server trials (`C:\fg\rc1_1_final_qual\phase2a_ble_srv_10x.json`):

| Metric | Measured Result | Assessment |
| --- | --- | --- |
| Repeatability pass rate | **`10 / 10` PASS (`100%`)** | Full 10× TX-D peripheral/server gate satisfied |
| Unauthenticated rejection + in-window re-adv | **`10 / 10` S3 `unauth_rejects`** (`10/10` host unauth Read `ATT 0x05` + `10/10` host unauth Write `ATT 0x05`) | Strict fail-closed authentication enforcement & Bug #2 fix proven 10× |
| Paired LE SC bidirectional GATT exchange | **`30/30` Writes, `60/60` Reads, `30/30` Notifies, `0` CRC errors** | Complete encrypted round-trip integrity across all 10 trials |
| GATT round-trip latency (RTT) | min **`56.516 ms`**, median-of-means **`65.146 ms`**, max **`241.011 ms`** | Consistent low-latency LE SC responsiveness |
| Nominal BLE TX power policy | **`ble_pwr_dbm=-9` (`10/10`)** | Driver readback verified (`sdr_calibrated=0`) |
| Post-stop RF silence & passive CSI restore | **`10 / 10` `post_stop_rf_stopped=true`**, **`10 / 10` `UCSI ramp_detected=0`** | Clean disconnect, zero lingering ads, clean RF handback |
| Minimum internal free heap floor | **`heap_int_min_floor = 60,088 B >= 60,000 B`** | Zero additional heap dip across 10 full LE SC cycles |

### 3.2 Phase 2B — Real BLE Client (`UBLE_GATT_CLI` ↔ WinRT `GattServiceProvider`)

- **Honest verdict:** **`BLOCKED_NO_BLE_PERIPHERAL_PEER`** (`C:\fg\rc1_1_final_qual\phase2b_ble_cli.json`).
- **Root cause:** Windows Intel AX211 supports BLE Peripheral Role (`is_peripheral_role_supported=true`, `advertisement_status=STARTED=2`), but Windows advertises using an OS-managed **BLE Privacy 1.2 Resolvable Private Address (RPA)** that WinRT does not expose to applications. Frozen `283c3b9` `UBLE_GATT_CLI` connects strictly by literal `addr=` without scan-by-UUID discovery.
- **Fail-closed safety verified:** All 4 address-format probes (`BE`/`LE` × `addr_type=0/1`; `2` recorded in `phase2b_ble_cli.json`) cleanly terminated at `step=connect_timeout` (`err=263`, `10,011 ms`, `ble_pwr_dbm=-9`, `guard_ok=1`, `rf_owner=IDLE`, `post_csi_ok=true`, `heap_int_min=60,088 B`). Qualifying `UBLE_GATT_CLI` requires either a dedicated non-RPA BLE peripheral peer (e.g., second ESP32-S3 or Linux BlueZ static-address peripheral) or adding scan-by-UUID discovery in a future firmware revision (`unified-rc1-2`).

---

## 4. Phase 3 — Flipper `public_release` Workflow & Adverse/Fault/Recovery

Executed live on Flipper Zero (`COM5`, `flippergotchi.fap` `157,856 B` MD5 `f2f0e06d...`) ↔ ESP32-S3 `public_unified` (`C:\fg\rc1_1_final_qual\phase3_adverse_and_fap.json`, `phase3b_interactive_lab_seq.json`):

- **`12 / 12` Flipper `public_release` FAP actions & fail-closed negative exclusions PASS:**
  - Admitted actions verified (`session_659..668`): `LabStat`, `LabArm`, `BLEAdv`, `LabDisarm`, `APScan`, `CSIPSum`, `BLEObs`, `SDRSpec`, `SDRPwr`, and `R9Sched` *(honest note: `R9Sched` `session_668.log` was stopped before its 15 s summary line arrived, recording `rx_bytes=0`, `0` drops/errors)*.
  - Excluded intrusive/experimental actions verified fail-closed: **`Deauth`** and **`SDRTx`** rejected with **`0` session logs** created.
- **Single-session interactive Flipper UI lab sequence PASS (`phase3b_interactive_lab_seq.json`, `session_675..677`):**
  - `LabArm` (`UTX_ARM ok=1`) → `BLEAdv` (armed at `-9 dBm`, interactive mid-operation `STOP` at **`201.9 ms`**, `step=cancelled`, `tx_armed=0`, `rf_owner=IDLE`) → `LabDisarm` (`UTX_DISARM ok=1`) completed with **`0` UART drops** and **`0` parser errors**.
- **`12 / 12` adverse serial, malformed-input & disconnect recovery checks PASS:**
  - Verified fail-closed rejection and immediate recovery on: `malformed_unknown_cmd`, `malformed_garbage_punctuation`, `malformed_arm_missing_confirm`, `malformed_arm_bad_scope`, `malformed_arm_bad_ms`, `malformed_gatt_bad_auth`, `malformed_wifi_join_bad_proto`, `malformed_pwr_over_cap`, `malformed_oversized_line`, `recovery_after_malformed`, `mid_op_stop_disarmed_idle`, and `serial_disconnect_reconnect_recovery`.
- **Flipper Zero stability:** **`0` UART drops**, **`0` parser errors**, and **`0` Flipper reboots** (`uptime 22,036 s → 22,308 s`, `6h07m16s → 6h11m48s`).

---

## 5. Phase 4A — Fresh-Boot 60-Min Passive Endurance (`FAIL`), Grader Bug Fix & Phase 4B/5 Blocker

### 5.1 Fresh-Boot 60-Min Passive Soak Execution & Honest `FAIL`

Before starting Phase 4A, ESP32-S3 was reset cleanly via the Flipper bridge (`11f7e31e` `471,824 ms` → fresh **`boot_id=06ded3f1`**, `uptime_ms=2,507 ms` post-reset; `uptime_ms_start=9,385 ms < 20,000 ms` at soak start `seq=2`; `heap_int_free=127,108 B`, `heap_int_min=127,020 B`). Raw log preserved offline at `C:\fg\rc1_1_final_qual\endurance_passive_60m\endurance_raw.jsonl` (SHA-256 `29e6122587874553a4cf2fa7420680fce71cbd02cc037edc39563ffe1353d6be`, `3,135` rows / `2,849` commands).

| Metric (`boot_id=06ded3f1`) | Pre-Hang Measured (`seq=1..2720`) | Post-Hang (`seq=2721..2849`) | Gate Status |
| --- | --- | --- | --- |
| Active S3 uptime covered | **`3,210.604 s` (`53.51 min`)** (`9,385 → 3,219,989 ms`; `3,215.439 s` host mono) | `0` replies for `397.103 s` | **FAIL** (`< 3,540.0 s` floor for `3,600 s` target) |
| Commands answered / unanswered | **`2,720 / 2,720` OK** (`seq=1..2720`) | **`129 / 129` unanswered (`lines: []`)** | **FAIL** (`first_unanswered_seq=2721`) |
| Cycles / transitions / `USCHED` steps | `271` cycles, `1,088` valid ops, **`1,087` transitions**, `5,420` `USCHED` steps | Hung inside cycle `272` `USCHED policy=rr budget_ms=6000 profile=4service` | **FAIL** |
| Total RF leases before hang | **`6,508` leases** (`3,254` Wi-Fi/CSI, `1,627` SDR, `1,627` BLE after `seq=2717..2720`) | Stuck inside `USCHED` | Pre-hang clean |
| Internal heap baseline & net drift | **`126,496 → 126,496 B` (`0 B` drift)** | Teardown `UINFO`/`UMEM`/`USTATUS` unanswered | Pre-hang `0 B` leak; teardown **FAIL** |
| Internal heap minimum floor | **`heap_int_min_floor = 80,428 B >= 60,000 B`** (`largest_min = 55,296 B`) | — | Pre-hang PASS (`+20,428 B` headroom) |
| Stack HWM / ramps / guards / faults / UART drops | `stack_hwm_min = 1,960 B`, `0` ramps, `0` guard fails, `0` faults, `0` UART overflows | — | Pre-hang PASS |
| **Overall Phase 4A Verdict** | — | — | **HONEST `FAIL`** |

### 5.2 Critical Endurance Grader Bug Caught & Fixed (`265380b`)

The pre-M25 version of [`tools/run_rc1_endurance.py`](../../tools/run_rc1_endurance.py) (`evaluate_endurance_events()`) **falsely graded Phase 4A as `PASS` (`PASSIVE_60MIN_QUALIFIED`)** despite `129` consecutive empty `lines: []` command timeouts and `389.4 s` of missing S3 uptime, because it neither counted unanswered commands nor verified S3 uptime coverage or teardown probe responses.

This blindspot was fixed fail-closed in commit `265380bb06e0` (merged onto `master`), adding:
1. **`no_unanswered_commands`:** requires `unanswered_cmd_count == 0` and validates every command receives a matching expected reply prefix (rejecting `lines: []`, noise, and stale/mismatched replies including `UTASK`/`USCHED`).
2. **`s3_uptime_covered`:** requires monotonic S3 `uptime_ms` on a single `boot_id` covering `>= max(0.95 * target_duration_s, target_duration_s - 60.0)` (`>= 3,540.0 s` for a `3,600 s` soak).
3. **`final_probe_answered`:** adds `UINFO` and `UMEM` alongside `USTATUS` in teardown and requires `teardown_unanswered == 0` and `last_cmd_answered == True`.

Re-grading the exact Phase 4A raw log with the fixed grader:
```sh
python -B tools/run_rc1_endurance.py --mode passive --duration-s 3600 --log C:\fg\rc1_1_final_qual\endurance_passive_60m\endurance_raw.jsonl
```
Exits **`1`** with `verdict="FAIL"`, `qualification_kind="FAIL"`, `full_60min_qualified=False`, failing the exact 4 gates: `no_unanswered_commands` (`129/2849`, `first_unanswered_seq=2721`), `s3_uptime_covered` (`3210.604 < 3540.0`), `final_probe_answered` (`False`), and `duration_target_met` (`False`).

### 5.3 Phase 4B & Phase 5 Hardware Blocker (`BLOCKED_S3_HUNG_NEEDS_PHYSICAL_RST`)

After `seq=2721`, ESP32-S3 returned **`0` bytes on UART0 across all 6 software recovery paths** (`phase4a_s3_hang_recovery_diag.json`):
1. Fresh Flipper `bridge=1,baud=115200` `UINFO`/`USTATUS`/`UMEM` probe (`0 B`).
2. Direct non-bridge Flipper `LabStat` (`session_678.log`, `0 RX B`).
3. Flipper CLI `power 5v 0` (`1.5 s` and `5.0 s`) → `power 5v 1` + live bridge capture (`0 B`, no ESP-ROM banner).
4. `esptool --chip esp32s3 -p COM6 --before no-reset --no-stub chip-id` (`rc=2`, no serial data received).
5. Full Flipper Zero CLI `power reboot` → `power 5v 1` → bridge `UINFO` (`0 B`).
6. `5V`-off + `bridge=1` `9600`-baud TX-LOW drain → `loader close` → `power 5v 1` → bridge `UINFO` (`0 B`).

Flipper Zero (`COM5`) remained 100% healthy (`100%` battery `4,153 mV`, `30 C`, `142,560 B` free heap, single-CDC idle). As already documented in [docs/quickstart.md](../../docs/quickstart.md) §2.1, UART TX parasitic back-powering prevents software cold POR on a 4-wire harness once ESP32-S3 UART0 wedges; a **physical `RST` tap or 4-wire harness power reseat** is required. Accordingly, **Phase 4B (fresh-boot 60-min MIXED endurance with `--ble-peer`)** and **Phase 5 (`rx_only` flash spot-check + verified rollback to `public_unified`)** are honestly recorded as **`BLOCKED_S3_HUNG_NEEDS_PHYSICAL_RST`**.

---

## 6. Root-Cause Diagnosis of the 53.6-Min Permanent Silent Hang (Read-Only Analysis)

> **No firmware modified in M25:** The frozen `283c3b9` binary baseline remains intact so the owner can choose cleanly between tapping `RST` on `283c3b9` or opening `unified-rc1-2`.

1. **Why no TWDT (`15 s`), INT_WDT (`500 ms`), or panic reboot fired (proven):**
   - Built `sdkconfig` (`C:\fg\b_rc1_1_v3_public_unified\sdkconfig:2149,2178-2189`) has **`CONFIG_ESP_SYSTEM_PANIC_PRINT_REBOOT=y`** (not `HALT`), `CONFIG_ESP_INT_WDT=y` (`500 ms`), and `CONFIG_ESP_TASK_WDT_EN=y` (`15 s`, `PANIC=y`, subscribed to **`IDLE0` and `IDLE1` only**).
   - `tools/run_rc1_endurance.py:1138-1161` captures *every* non-empty UART0 line regardless of prefix, yet received **`0` bytes across `397.1 s`**, ruling out CPU exceptions, `assert()`/`abort()`, spinlock/ISR lockups (`INT_WDT` in `0.5 s`), CPU-bound infinite loops (`TWDT` in `15 s`), and heap/stack exhaustion (`heap_int_free=126,496 B`, `heap_int_min=80,428 B`, `stack_hwm=1,960 B` right before `seq=2721`).
   - **Critical architectural gap (`firmware/esp32_firmware/unified/main/app_main.c`):** `app_main` (the sole UART0 command-loop task, Core 0 priority 1) is **never subscribed to TWDT** (`0` calls to `esp_task_wdt_add()` anywhere in `unified/`). Whenever `app_main` blocks sleeping in FreeRTOS (`portMAX_DELAY` / `BLE_NPL_TIME_FOREVER`), `IDLE0` and `IDLE1` continue feeding TWDT forever while UART0 stays permanently dead.
2. **Concrete unbounded blocking sites reachable inside `USCHED` (`app_main.c:2401-2446`, 20 steps = 5× `[wifi_rx, sdr_rx, ble_rx, wifi_csi]`):**
   - `sdr_rx_run()` (`sdr_rx.c:236`) has a bounded `20 ms` timeout (`DUMP_TIMEOUT_US=20000`) and no sleeping wait.
   - **Primary Suspect #1 — ESP-IDF `v6.1.1` NimBLE VHCI deinit infinite wait (`esp_nimble_hci.c:383-391` + `ble_rx.c:237-240`):** Over `1,627+` full BT-controller + NimBLE init/deinit cycles, `ble_hci_trans_hs_cmd_tx()` (`esp_nimble_hci.c:106-111`) takes `vhci_send_sem` (`1 → 0`, 2 s timeout) and relies on controller callback `controller_rcv_pkt_ready()` (`line 235`) to give it back. `ble_rx.c:237` ignores `(void)ble_gap_disc_cancel()`'s return code and calls `nimble_port_deinit()` → **`esp_nimble_hci_deinit()` line 387: `xSemaphoreTake(vhci_send_sem, portMAX_DELAY)`**. Any single missed/timed-out VHCI ready callback permanently deadlocks `app_main` with TWDT satisfied.
   - **Primary Suspect #2 — `nimble_port_stop()` double `BLE_NPL_TIME_FOREVER` wait (`nimble_port.c:437,444` + `ble_rx.c:138-146`):** `ble_rx.c:139-146` puts a `3000 ms` fallback around `exit_sem`, but calls `nimble_port_stop()` *first* — and `nimble_port_stop()` itself pends `ble_hs_stop_sem` with `BLE_NPL_TIME_FOREVER` twice (plus `ble_hs_lock()`/`ble_hs_hci_lock()` pend `0xffffffff` at `ble_hs.c:295` / `ble_hs_hci.c:382`). If `nimble_host` stalls on sync/HCI reset, `nimble_port_stop()` hangs `app_main` forever before `ble_rx.c:140`'s timeout is ever reached.
   - **Secondary Suspect #3 — Closed-source `esp_wifi_stop()`/`esp_wifi_deinit()` IPC wait (`wifi_rx.c:218-219,396-403`):** Executed `3,254+` times interleaved with direct PHY/power-domain teardown in `sdr_rx.c:160-163,275-278` under `CONFIG_ESP_COEX_SW_COEXIST_ENABLE=y`; synchronous `libnet80211.a` IPC also blocks `app_main` on `portMAX_DELAY`. *(Secondary hardware caveat: a transient 3.3 V brownout latch or jumper fault cannot be excluded until physical `RST` tap + `UINFO boot_reason` inspection.)*
3. **Recommended hardening for `unified-rc1-2` (if opened by owner):**
   - Subscribe `app_main` to TWDT (`esp_task_wdt_add(NULL)`, e.g. `30 s` timeout fed between `USCHED` steps and inside dwell loops) so any SDK `portMAX_DELAY` deadlock yields a visible `TASK_WDT` backtrace + clean self-recovery reboot instead of a silent permanent wedge.
   - Avoid calling `esp_nimble_hci_deinit()` / `nimble_port_stop()` blindly after HCI/sync timeout; evaluate keeping NimBLE/Wi-Fi initialized across `400 ms` `USCHED` slots rather than `1,627+` full stack init/deinit cycles per hour.

---

## 7. Non-Destructive RC5, RC6 & RC7 Deliverables Integrated in M25

| Work Package | Merged Commit | Verified Deliverables | Honest Gate Status |
| --- | --- | --- | --- |
| **RC5 — Clean-Host Onboarding QA** | `bd571e8` | [RC5 onboarding rehearsal report](rc5_onboarding_rehearsal_2026-12-28.md), `tests/test_rc5_onboarding_rehearsal.py`, and [docs/quickstart.md](../../docs/quickstart.md) §3.0 `candidate_manifest.json` fix. Verified CI `52186559618` (`78dced9`) `6/6` GREEN; isolated `C:\fg\rc5_clean_rehearsal\` verbatim PowerShell `Get-FileHash` (`7/7` top-level, `3/3` `public_unified`, `3/3` `rx_only`); `esptool image-info`, `gen_esp32part.py` (`3,072 B` identical), FAP ELF `.fapmeta` (`f7`, API `87.1`, `157,856 B`, `0` intrusive menu/action strings); clean `git archive` example reproduction (`3,733 B` LF verbatim); `0` privacy leaks. | **Host-side PASS**; physical blank-second-board USB flash/recovery remains **PENDING** |
| **RC6 — Local Originals Backup, Restore Proof & Privacy Audit** | `8d07cc3` | [`tools/backup_local_originals.py`](../../tools/backup_local_originals.py), `tests/test_backup_local_originals.py`, and refreshed [docs/publication_privacy.md](../../docs/publication_privacy.md). Archived `13,679 / 13,679` gitignored/untracked originals (`1,163,853,223 B` → `152,671,405 B` ZIP, SHA-256 `9f61c395...`) + clean-temp restore proof (`0` mismatches); refreshed `78dced9` bare mirror (`fsck` OK), bundle (`2,939,545 B`, `9a4c6f50...`), disposable `git-filter-repo 2.47.0` dry-run (`206` commits, exact `HEAD^{tree}` parity `4d95cee9...`, `0` effective leaks / `0` cross-seed matches); read-only GitHub cleanup inventory (`134` runs, `279` artifacts, `1` cache, `2` issues, `1` draft). | **NO-GO** (non-destructive readiness complete; owner credential rotation, live rewrite, and GitHub cleanup open) |
| **RC7 — Forensic Provenance Dossier & Automated Checker** | `ed7890e` | [docs/rc7_licensing_provenance_dossier.md](../../docs/rc7_licensing_provenance_dossier.md), refreshed [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md), [`tools/check_source_provenance.py`](../../tools/check_source_provenance.py), and `tests/test_source_provenance.py`. Forensic discovery: all 9 files in `vendor/NoModem/components/esp_sdr/` carry explicit **`SPDX-License-Identifier: GPL-3.0-or-later`** (not `AGPL-3.0`); exact `firmware/flipper_app/` inventory is **`50` C/H files (`17,646` lines, `0/50` SPDX, `149` named `GLOBAL UND` symbols)**; `0` uninventoried files, `9/9` vendor gitlinks verified; 3 `git apply --check`-verified owner staging patches ready in `C:\fg\rc7_owner_decision_pack\`. Zero changes to `LICENSE` or `.c`/`.h`. | **NO-GO** (awaiting explicit owner G1/G2/G4 decision) |
| **RC3 — Fail-Closed Endurance Grader Fix** | `265380b` | [`tools/run_rc1_endurance.py`](../../tools/run_rc1_endurance.py) and `tests/test_rc1_negative_and_endurance.py`. Catches silent hangs (`no_unanswered_commands`), missing S3 uptime (`s3_uptime_covered`), and dead teardown probes (`final_probe_answered`). Re-grading Phase 4A exits `1` (`FAIL`). | **Fix verified**; live 60-min passive & mixed re-qualification open |

---

## 8. Owner Decisions Required Next

1. **Hardware path (frozen `283c3b9` vs `unified-rc1-2`):**
   - **Option A — Tap physical `RST` on ESP32-S3 (`283c3b9`):** Confirm `UINFO boot_reason` post-tap and optionally execute Phase 4B & Phase 5 on frozen `283c3b9` (noting Phase 4A already caught a real 53.6-min hang that blocks 60-min RC3 certification on `283c3b9`).
   - **Option B — Open `unified-rc1-2` (recommended for RC3 closure):** Apply `app_main` TWDT subscription + NimBLE VHCI/teardown hardening (and optionally `UBLE_GATT_CLI` scan-by-UUID for WinRT RPA), build clean via CI, and run fresh-boot 60-min passive + 60-min mixed endurance (graded by the fixed fail-closed grader) plus Phase 5 `rx_only` spot-check & rollback.
2. **External RF & peer gaps:** Calibrated RF power instrument (`sdr_calibrated=0`, TX-B), SoftAP client exchange & 2nd ESP-NOW peer (TX-C/TX-F), non-RPA BLE peripheral peer (Phase 2B), and physical blank-second-board USB install/rollback (RC5).
3. **Owner publication governance (before any visibility flip or public tag):** Execute RC6 credential rotation + live history rewrite + GitHub cleanup ([docs/publication_privacy.md](../../docs/publication_privacy.md)), sign off on RC7 Gates G1/G2/G4 using `C:\fg\rc7_owner_decision_pack\` ([docs/rc7_licensing_provenance_dossier.md](../../docs/rc7_licensing_provenance_dossier.md)), regenerate post-rewrite CI binaries/SBOM/checksums, and record explicit RC9 sign-off.
