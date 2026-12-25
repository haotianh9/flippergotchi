# FlipperGotchi Radio OS — unified Wi-Fi, SDR, LTE and 5G roadmap

Status: **Phase 1 PASSED, Phase 2 PASSED, R2 minimal S3 coexistence PASSED on hardware**
(updated 2026-12-25). As of 2026-12-25: S3 is brought up over its CH343 UART bridge (`COM9`),
paired S2/S3 sweeps (E05/E07, E10 passive CSI, E12/E13/E15, E16/E17, CAP16 E11/E14, >=60 s E21
stability) are recorded, and the minimal single-image ESP-IDF 6.1.1 S3 **R2 coexistence proof**
(`firmware/esp32_firmware/unified/`) passed **78/78 live Flipper Zero `COM5` <-> S3 runs (`session_325..402`, `840,598 B`, `SEQ:0..659`,
`0` drops, `0` parser errors, `0` reboots)** including a 10-min Walk Survey (`53` BSSIDs, 21
checksums OK), 2×60 s continuous `SDRSpec` waterfalls (`480` frames @ `4.00 FPS`), and 30-run
E22 loop ([bring-up](../experiments/sdr_integration/flipper_s3_bringup_2026-12-25.md),
[endurance](../experiments/sdr_integration/flipper_s3_endurance_2026-12-25.md),
[R5 endurance](../experiments/sdr_integration/flipper_s3_r5_endurance_2026-12-25.md)).
**R3–R5 (`unified-r5-1`, `33f190eb...`) PASSED live on S3 `COM9`** (R3 `UTASK_SELFTEST` + 4/4
real tasks, R4 `UDSP_SELFTEST`/`UOBS_SELFTEST`, R5a live `CSI_SUM` + `obs_id=5`, R5b `UBLE` ->
`ENOTSUP ble_disabled_mem_guard`, and **152 transitions** `UCYCLE 50 wifi_first` + `25 sdr_first`
with `total_leases=158`, `0` faults, `0 B` heap drift;
[R5 HW report](../experiments/sdr_integration/r5_s3_hw_validation_2026-12-25.md)).
**4-service `unified-r8-0` (`BLE:1`, `7e2b837b...`, `813,264 B`, `DIRAM=107,533 B`, `_bss_end`
margin `56,128 B`, `_iram_end` margin `99,072 B`, zero IDF patches, `no_tx.cmake` PASS incl.
BLE TX/connect) PASSED 12/12 `tools/test_unified_r7.py` on live S3 `COM9` (`ramp_hits: 0`)**
and is synced 4/4 to local `release/esp_flasher/flippergotchi_s3_unified/` and Flipper SD
(`flippergotchi_s3_espsdr/` untouched at `d0b40288...`): `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1
LTE_RX:0 FLAGS:CSI,SDR,BLE`, `UBLE ms=2000` (`adv=126`, `unique_addr=27`, `guard_ok=1`), 5/5
`UTASK submit` (`ble_rx`/`wifi_rx`/`sdr_rx`/`lte_rx`/`nr_rx`, `obs_id=1..5`,
`restoration_failures=0`), **2× `UCYCLE3 count=5`** (`Wi-Fi->SDR->BLE->CSI`, **`0 B` heap drift
on both runs**, `ramp_hits=0`, `cd0c=0x00000007`), multi-burst `ULTE_SCAN` (`bursts=12`,
`1850/2140/2650`) & `UNR_SCAN` (`bursts=8`, `2140/2650`, honest `detected=0 status=-5`), all 6
selftests `ok=1` (`ULTE_PSS` `69.2 ms`, `ULTE_CELL` `87.6 ms`, `UNR_SYNC` `73.3 ms`), final
`UMEM` `free=122,800 min=57,952 stack_hwm=2,504 guard_b0=b1=b2=1`
([R8 HW](../experiments/sdr_integration/r8_s3_hw_validation_2026-12-25.md),
[R8 build](../experiments/sdr_integration/r8_ble_multiservice_2026-12-25.md)). Non-BLE default
`b_unified_s3_r8` (`72529d73...`, `680,496 B`, `+0 B` DIRAM/IRAM/`.data`/`.bss` vs `r5`–`r7-3`)
also passed `no_tx.cmake`. Phase A on `r7-3` (`9787dbdb...`) completed **202 transitions**
(`203` cleanups, `0` faults, `0 B` drift, `cd0c=0x00000007`) plus **live `UBOOTLOADER
confirm=1` proof** (`esptool --before no-reset --after hard-reset chip-id` `rc=0`).
Clean-room golden vectors: [`cell_nr_vectors.py`](../experiments/sdr_integration/cell_nr_vectors_2026-12-25.md)
(7/7, `--selftest` 10/10) + [`lte_mib_vectors.py`](../experiments/sdr_integration/lte_mib_vectors_2026-12-25.md)
(8/8, `--selftest` 10/10, offline synthetic). **R9:** offline simulator only (`"simulated": true`;
[R9 sim](../experiments/sdr_integration/r9_scheduler_sim_2026-12-25.md)).
**Live Flipper `COM5` ↔ 4-service `unified-r8-0` (`BLE:1`, `7e2b837b...`, `COM9` unplugged)
PASSED 43/43 (`session_439..481`):** `33/33` `fgcap`-issuing sessions reported `BLE:1`,
**`115/115` `CSI_SUM` frames with `0` `4527/2611` ramp hits**, `6/6` raw binary `SDRIQ`
`4,096 B` CRC32 OK, **`1,320/1,320` contiguous `SDRSpec` frames @ `4.00 FPS`** (incl. **5×60 s
`1,200`-frame waterfall `SEQ:0..1199`**), 3-min Walk Survey (`50` unique BSSIDs, `54` checksums
OK, `uart_drops=0`, `parser_errors_max=0`, `rx_queue_peak_max=384`, `cleanup=yes`), **`0`
drops, `0` parse errors, `0` reboots**
([Flipper R8 live](../experiments/sdr_integration/flipper_s3_r8_live_2026-12-25.md)).
**Live 4-service `fw=unified-r8-2` (`BLE:1`, `786bec72...`, `821,072 B`, `+0 B` DIRAM/IRAM/
`.data`/`.bss` vs `r8_ble`, `no_tx.cmake` PASS, `0` TX symbols; non-BLE `b_unified_s3_r8_nrmib`
`535323ee...`, `688,192 B`) PASSED 17/17 `tools/test_unified_r7.py` on live S3 `COM9`
(`ramp_hits: 0`, `boot_id=4653beba`)** — **8/8 on-silicon selftests `ok=1`**: `UTASK`, `UDSP`
(`140.89 dB`), `UOBS`, `ULTE_PSS` (`69.2 ms`, `18,436 B`), `ULTE_CELL` (`87.5 ms`, `18,436 B`),
**`ULTE_MIB` (`82.6 ms`, `6,552 B`, TBCC/WAVA)**, `UNR_SYNC` (`73.3 ms`, `24,580 B`), and
**`UNR_MIB` (`43.0 ms`, `24,096 B`, Polar CA-SCL `L=4` + CRC-24C)**. Also passed
`ble -start 2000` (`BLE_SUM ADV:108 UNIQ:21 RSSI_MIN:-100 RSSI_MAX:-35 RSSI_MEAN:-65`),
`UBLE ms=2000` (`adv=104`, `unique_addr=20`), **5/5 `UTASK submit`** (`obs_id=1..5`,
`restoration_failures=0`), **2× `UCYCLE3 count=5`** (`0 B` drift, `ramp_hits=0`,
`cd0c_last=0x00000007`), `ULTE_SCAN bursts=12` & `UNR_SCAN bursts=8` (`status=-5`),
`UCYCLE count=10` (`0 B` drift), post-cycle `UCSI` (`ramp_detected=0`, `cd0c=0x00000007`),
`UBOOTLOADER` no-confirm (`EINVAL`), final `UMEM` `free=122,800 min=57,952 stack_hwm=2,504
guard_b0=b1=b2=1` (Phase A `r8-1` also passed **15/15**;
[R8-2 HW](../experiments/sdr_integration/r8_2_s3_hw_validation_2026-12-25.md),
[R8 NR MIB FW](../experiments/sdr_integration/r8_nr_mib_fw_2026-12-25.md)). **Live Flipper `COM5` native `BLEObs` + 4-radio loop on `unified-r8-2` (`BLE:1`, `786bec72...`,
`BLEObs` FAP `132,500 B` `80456D1E...`, `COM9` unplugged) PASSED 43/43 (`session_482..524`):**
**`9/9` native `BLEObs`** (`4` standalone `3/3/3/5 s` `144..255 adv / 21..30 uniq` + `5` in
loop `143..164 adv / 21..27 uniq`, `capability_ble: true`, `record_type: "ble_summary"`, zero
MACs/payloads), **35/35 7-action 4-radio loop**, **`5/5` raw IQ CRC32 OK**, **`57/57`
`CSI_SUM` / `0` ramp hits**, **`3×60 s` `SDRSpec` waterfall `720/720` (`820/820` unbroken
`SEQ:0..819` @ `4.00 FPS`)**, 3-min Walk (`session_524`, `51` BSSIDs, `65` checksums OK,
`uart_drops=0`, `parser_errors_max=0`, `rx_queue_peak_max=817`, `cleanup=yes`), `0`
drops/parse errors/reboots
([Flipper `BLEObs` live](../experiments/sdr_integration/flipper_s3_r8_2_bleobs_2026-12-25.md)).
**Live `unified-r8-3` (`BLE:1`, `532da4e0...`, `822,016 B`, `boot_id=c4cdd739`) PASSED 19/19
`tools/test_unified_r7.py --cell` on `COM9` (`ramp_hits: 0`):** `fgcell selftest`
(`CELL_SELFTEST ... OK:1`), `fgcell lte 2140 12` (`PAPR_X10:170 CORR_X1000:155 BURSTS:12`),
`fgcell nr 2140 8` (`PAPR_X10:11 CORR_X1000:101 BURSTS:8`), `fgcell bad` -> `FGRADIO ERR ARG`
(`USTATUS owner=IDLE fault_count=0`), all 8 `U*_SELFTEST`s `ok=1`, `ble -start 2000`
(`ADV:103 UNIQ:20 -99/-25/-67`), `UBLE adv=104 uniq=21`, 5/5 `UTASK`, `UCYCLE3 count=5`
(`0 B` drift, `cd0c_last=0x00000007`), final `UMEM` `free=122784 min=64600 stack_hwm=2488
guard_b0=b1=b2=1` ([R8-3 HW](../experiments/sdr_integration/r8_3_s3_hw_validation_2026-12-25.md)).
**Flipper→S3 flashing fixed & staged:** rebuilt `flippergotchi.fap` (`139,936 B`, `403C63EF...`,
adds dual-CDC `uart_bridge.{h,c}`, `bridge=1`, `ESPBoot`/`ESPPwr`, critical `keep_otg` UAF fix,
`LTEScan`/`NRScan`); `push_unified_s3_to_flipper.py --clean-legacy-s2-root` verified **5/5 MD5**
on Flipper SD (3 stale S2 root files removed); `flash_s3_via_flipper.py` enforces CH343 refusal
and reopens `COM5` across Windows single↔dual CDC re-enumeration; live `COM6` bridge verified at
`115200` & `230400` baud (`flippergotchi_s3_espsdr/` untouched `d0b40288...`). **R9 hardware
replay benchmark** (`analysis/r9_hardware_replay.py`, `"simulated": true`,
`"parameter_source": "measured_s3_hardware"`): 60 s × 5 seeds (`4service` `deadline_edf` `0`
misses / `12.44` util/s; `6service_cell` `deadline_edf` `5` misses vs `160` `round_robin`).
**PROVEN zero-touch 4-wire Flipper→S3 flashing & 9-action 4-radio loop (`unified-r8-3`,
`532da4e0...`, `FAP 403C63EF...`, `COM9` unplugged):** `bridge` `app-only` `115200` **PASS
(`72.98 s`, `uinfo/fgcap=True`)** and `bridge` `full` `230400` **PASS (`59.10 s`, 3/3 `Hash of
data verified.`, `clear_dl_rc: 0`, `watchdog-reset`, zero `RST` tap!)**; `3× LTEScan` +
`3× NRScan` **6/6 PASS** (`CELL_SUM` + `cell_summary` JSONL); **27-run 9-action loop
(`session_535..561`) 27/27 PASS** (`0` ramp hits, `60/60` `SDRSpec` `SEQ:0..59`, `3/3` IQ
CRC32 OK, `3/3` `BLEObs`, `3/3` `LTEScan`/`NRScan`, `0` drops/parse errors/reboots); Proof 3
(`esp-flasher` `--flash-wait 180`) honestly partial (likely `esp_flasher.fap` drops 5V on exit;
[M15 self-update & cell](../experiments/sdr_integration/flipper_s3_self_update_and_cell_2026-12-25.md)).
Full R0–R9 closeout: [campaign summary](../experiments/sdr_integration/unified_radio_os_campaign_summary_2026-12-25.md).
Next: tap `RST` if resuming after Proof 3, outdoor/high-gain OTA LTE/NR with a Band 1/3/7/40
antenna, native-USB ring `SPEC`, 60-min R8 soak, R9 on-device A/B trials, and calibrated RF
(E25). Owner handles §8.13 licensing separately (`vendor/` untouched; new code clean-room
`LicenseRef-MITNC-1.0`).
Development branch: `master` (feature history merged in `41b7ec0`).

This plan extends FlipperGotchi from a Wi-Fi protocol-layer tool into a portable
**physical-layer radio sensing platform**. ESP32-S2 is the validated reference board;
ESP32-S3 is the primary integration target. It follows the same evidence discipline as the Walk Survey milestone:
every phase has an acceptance gate, raw captures stay under ignored paths, and no
claim is made before a retained run proves it.

**Progression and scope (2026-12-23).** Preserve accepted standalone S2 and Flipper bridge results, then prove a single S3 runtime for ordinary Wi-Fi and RX-SDR before expanding services. The final laboratory image includes supported Wi-Fi/BLE, SDR and cellular research services, with authorized and contained transmission capability; field cellular operation remains receive-only. No routine reboot, reflash, dual-image selection or operator-visible radio mode switch is a valid final architecture. The RF hardware remains shared, so the kernel must admit, queue or reject incompatible tasks. Sections 1–7 retain the initial phase record and constraints; §8 owns forward engineering decisions and R0–R10 gates.

Canonical companions:

- [`current_hardware_bandwidth_constraints.md`](current_hardware_bandwidth_constraints.md) — UART/SD retention limits this plan must respect
- [`flippergotchi_architecture.md`](flippergotchi_architecture.md) — service ownership; new services are added there when they exist
- [`walk_survey.md`](walk_survey.md) — the current autonomous-agent milestone, which stays untouched until SDR manual modes are stable
- [`radio_state_restore_acceptance.md`](radio_state_restore_acceptance.md) — the stop/disconnect/crash recovery contract that the resource kernel must extend

## 1. Safety and licensing boundary (receive-first, then authorized transmit)

- **Field:** ordinary Wi-Fi/BLE operation within the existing authorization boundary; SDR and cellular observation of broadcast/reference signals only. No cellular transmission, third-party user-content interception or collection of subscriber identifiers. Walk Survey remains strictly passive and its evidence contract is unchanged.
- **Lab:** supported standard communication and controlled RF measurement experiments require explicit authorization, owned test devices, matching test credentials, contained/cabled RF setup, verified isolation, and no connection to live subscriber networks. One lab image may contain RX and TX services, but capability is not permission. Boot, reset, controller loss and faults must not authorize emission. The transmitter remains disarmed until an approved bounded test session; independent instrument verification and a physical stop are required. No arbitrary replay, jamming, impersonation of public networks or targeting third parties. See §5.1 and §8.5.
- **Licenses:** ESP-SDR is GPL-3.0-or-later; NoModem is AGPL-3.0; root FlipperGotchi MITNC-1.0 adds downstream restrictions. Review compatibility before combining or distributing derived code; a git submodule is not a license exemption. Existing upstream references remain pinned and read-only. See §8.2 and §8.13.
- **No automatic flashing:** build-only and document-only tasks do not authorize flashing or radio operation. Preserve the verified restore image and require explicit operator approval for hardware work. No secrets in code, logs, manifests or commits.

## 2. Verified upstream facts (checked 2026-12-19)

Sources: <https://espargos.net/espsdr/>, <https://github.com/ESPARGOS/esp-sdr>
(read-only submodule `vendor/esp-sdr`), <https://github.com/jonathanmuller/NoModem>
(read-only submodule `vendor/NoModem`).

| Fact | Value | Source |
| --- | --- | --- |
| ESP-SDR supports ESP32-S2 | yes (USB-OTG CDC + UART0 GPIO43/44) | esp-sdr README chip table |
| S2 sample rates | 16 / 40 / 80 MS/s | esp-sdr README |
| S2 max burst capture | **12,284 complex samples** (`IQ_WORDS` in `main/targets/esp32s2/receiver.c`) | source-verified |
| S2 capture continuity | burst snapshots with gaps; **no continuous capture on S2** | README + `docs/spectrum.md` |
| S2 on-chip FFT | 256–2048 bins, snapshot mode, USB or UART | `docs/spectrum.md` |
| S2 analog bandwidth | ~15–60 MHz | `docs/rx-controls.md` |
| S2 measured tuning range | ~1850–2650 MHz (5/6 LO divider below 2210 MHz); 2750+ not received | `docs/rx-controls.md` measured-range table |
| IQ sample format | 32-bit word: I bits 19–10, Q bits 9–0 (signed 10-bit), gain index bits 27–20; wire formats CAP16 (8-bit) / CAP20 (packed 10-bit), **Q negated on the wire** | espargos.net + `docs/protocol.md` |
| ESP-SDR serial protocol | line-based, **2 Mbaud 8N1**, `INFO`/`CAPS`/`FREQ`/`LIMITS?`/`CAP16`/`CAP20`/`SPEC`, CRC32-protected binary payloads, single-client lease + `SYNC` | `docs/protocol.md` |
| Gain | hardware AGC default or manual PHY-table index; **not calibrated dB**; AGC clips on strong continuous signals | `docs/rx-controls.md` |
| ESP-SDR build | ESP-IDF, pinned commit `25fe69f9` (2026-07-11 master) per `firmware-targets.json`; S2 needs ≥4 MB flash | `firmware-targets.json`, `sdkconfig.defaults.esp32s2` |
| ESP-SDR license | GPL-3.0-or-later | LICENSE |
| NoModem target | **ESP32-S3 only**, ESP-IDF 6.1.1, dual-core + 512 KB SRAM assumed | NoModem README |
| NoModem scanner | receive-only `apps/cell_scan`; PSS/SSS search, PCI, MIB/SIB1 decode, crystal calibration, synthetic-signal `selftest`; build checks that scanner has no TX code | NoModem README |
| NoModem license | AGPL-3.0 | README badge / LICENSE |

Indicative LTE downlink coverage inferred from upstream's measured S2 tuning range, not a local
calibrated board/antenna measurement:

| Band | DL range | Reachable on S2 |
| --- | --- | --- |
| B3 | 1805–1880 MHz | partial: ~1850–1880 MHz |
| B1 | 2110–2170 MHz | yes |
| B7 | 2620–2690 MHz | partial: ~2620–2650 MHz |
| B20/B28 (800/700 MHz) | — | **no** — below PLL range |

### 2.1 Upstream submodules — read-only, kept current

Both upstreams are pinned git submodules under `vendor/` (same convention as the
other six). They are **read-only**: never edit a file in place. To take an upstream
update, fetch it and move the pin, then commit the new pin in this repo:

```bash
# one-time after clone
git submodule update --init --recursive vendor/esp-sdr vendor/NoModem

# pull the latest upstream tip into the working tree (does not commit yet)
git submodule update --remote --merge vendor/esp-sdr vendor/NoModem

# review what changed, then record the new pins
git -C vendor/esp-sdr log -1 --oneline
git -C vendor/NoModem log -1 --oneline
git add vendor/esp-sdr vendor/NoModem
git commit -m "chore(vendor): bump esp-sdr / NoModem upstream pins"
```

To pin a specific reviewed commit instead of the tip:
`git -C vendor/esp-sdr checkout <sha>` then `git add vendor/esp-sdr`.
Current pins: `esp-sdr` `3ab3b65` (+ `esp-dsp` `a53a075`), `NoModem` `c47d28d`.
`vendor/esp-sdr` is configured `ignore = untracked` so build output inside it does
not show as parent-repo noise, while any in-place edit to a tracked file still does.

## 3. Hardware baseline and constraints

Our board is the official Flipper Wi-Fi Dev Board: **ESP32-S2-WROVER-N4R2**
(single core 240 MHz, 320 KB SRAM, 4 MB flash, 2 MB PSRAM). The validated
Marauder build target is `esp32s2` (see `AGENTS.md` build commands). PSRAM is
not usable for the capture path — ESP-SDR reserves internal SRAM banks.

Existing link limits (from `current_hardware_bandwidth_constraints.md` and the
2026-12-10 UART experiments):

- Flipper↔ESP32 UART: **115200 baud** (~11.52 KB/s), RX stream buffer 2048 B,
  worker chunk 256 B.
- The 30-minute Walk already saturated this link (135,889 dropped bytes, queue
  peak 2051/2048). SDR must not make this worse.

Bandwidth budget (no protocol overhead):

| Data | Rate | Fits 115200 UART? |
| --- | --- | --- |
| Raw I/Q 16 MS/s × 4 B | 64 MB/s | no (~5556× over) |
| Raw I/Q snapshot 12,284 × 2 B (CAP16) | 24.6 KB per burst | only as chunked, paced file-style transfer |
| On-chip FFT 128 bins × 1 B × 5 FPS | ~640 B/s | yes |
| On-chip FFT 256 bins × 1 B × 5 FPS | ~1.28 KB/s | yes |
| Power monitor 2–5 Hz | <100 B/s | yes |
| LTE cell records / progress | event-driven, ~1 Hz | yes |

**Rule: all DSP (FFT, averaging, peak search, later PSS/SSS correlation) runs on
the ESP32. The Flipper receives results, never a continuous raw stream.** Finite
IQ snapshots are allowed but must use a chunked, CRC-verified transfer in the
spirit of the existing `FGC:FILE` v2 contract, and must be rate-limited so the
2048-byte RX queue never saturates.

Protocol mismatch (resolved in Phase 2): ESP-SDR's native UART defaults to **2 Mbaud**,
our Flipper link is 115200. The Flipper bridge firmware (Phase 2) sets
`CONFIG_ESP_SDR_UART_BAUD=115200` via `sdkconfig.defaults.flipper` and serves the
`fgcap`/`fgradio`/`fgsdr` surface over both UART0 and the native USB CDC. The
`fgsdr` layer keeps frames small (≤512 bins, ~5 FPS cap, hex payload) so the
115200 link is never saturated; all DSP stays on the ESP32.

## 4. Target architecture (Phase 2 reference interface; superseded by §8)

The delivered Phase 2 system is a single installed S2 receive-only ESP-SDR bridge with
Flipper controls. The original Marauder image is a separate baseline. A common application
image and automatic RF resource arbitration do not yet exist. Section 8 defines the
future task-based control model; no operator-visible global RF mode switch is a target.

Validated Phase 2 actions are Spectrum, Power and bounded IQ Snapshot. Waterfall is a
future display of the same FFT frames. LTE/NR service capability remains unavailable until
the corresponding R6/R7 acceptance gates. The current bridge commands and actual hardware
results are recorded in Phase 2 below and in
[the UART acceptance report](../experiments/sdr_integration/phase2_uart_acceptance_final_20261219_234724/report.md).
The future interface extends the existing capability query, SDR configuration/acquisition
and status/stop contract with task and resource identities (§8.6), not a new global mode command.

Validate every requested parameter against capabilities and the measured board-specific
limits. The initial reference settings are 2437 MHz, 16 MS/s, 256 FFT bins, four averages
and auto gain. A 2048-complex-sample IQ8 snapshot was validated with CRC on the Flipper
path. Uncalibrated power remains a relative/code-valued measurement, not dBm.

## 5. Phases and acceptance gates

**Historical Phase 0–6 roadmap.** Phases 0–2 are the delivered standalone/bridge path, with outstanding measurements listed below. Phases 3–6 are superseded for forward execution by §8 (R0–R10); they do not define a second roadmap. Cellular laboratory scope is in §5.1.

### Phase 0 — Baseline and restore path (offline; in progress)

- Record chip/flash/PSRAM, IDF/Arduino versions, UART config, current firmware
  build flags → `experiments/sdr_integration/baseline.md`.
- Confirm known-good Marauder restore images and checksums
  (`tmp/esp_flasher/marauder_restore_stage/`).
- Record standalone upstream licenses and build compatibility (§1–2); combined-image compatibility remains open (§8.2, §8.13).
- Gate: a documented, checksummed path back to the validated Marauder firmware
  exists **before** any experimental image is flashed.

### Phase 1 — Standalone ESP-SDR on ESP32-S2 (PC USB first)

- Build upstream `esp-sdr` for `esp32s2` with its pinned ESP-IDF; do **not**
  modify the main Marauder firmware.
- Flash only on explicit request; the board currently needs manual `BOOT`/`RESET`
  recovery (see `experiments/uart_stress/attempt_2026-12-10.md`).
- Validate over the board's native USB with the upstream browser viewer or a
  small Python client:

| Test | Verifies |
| --- | --- |
| Synthetic/selftest | FFT pipeline correctness |
| IQ capture | raw samples valid, CRC32 clean |
| Known Wi-Fi channel | spectrum peak at expected bin |
| Frequency sweep | actual tunable/lock range on this board |
| Repeated capture | memory stability, no leak/crash |
| Gain sweep | AGC vs manual behavior, clipping onset |

- Gate: retained IQ + spectrum artifacts, measured capture length/rates, and a
  written note on S2 burst gaps. No Flipper integration yet.

### Phase 2 — Flipper-controlled spectrum analyzer (no PC in normal use)

- Add a UART bridge to the standalone SDR firmware compatible with the existing
  FlipperGotchi protocol; then extend the Flipper app.
- Touch points (existing): `action_registry.c/.h`, `capability_state.c/.h`,
  `telemetry_parser.c/.h`, `app_config.h`, `flippergotchi.c`, `uart_link.c/.h`,
  `storage_log.c/.h`. New services: `radio_manager`, `sdr_session`,
  `spectrum_view` (and `lte_session` in Phase 3). Architecture doc updated when
  these land.
- Actions: A1 Spectrum, A2 Waterfall (same FFT frames), A3 Power Monitor,
  A4 IQ Snapshot (bounded, chunked, CRC-verified).
- Original target (continuous soak remains open): 30-minute spectrum/waterfall run with no crash, **zero UART overflow at
  normal load**, cancellable tasks, no sustained heap leak, SD artifacts
  reproducible offline in Python.

**Status (2026-12-20): Phase 2 PASSED on hardware.** The ESP32-S2 overlay
(`fgsdr config/spectrum/power/snapshot`, `fgradio status/reset`, `fgcap`) and the
Flipper-side `sdr_session` service are working; the host client
`tools/flipper_sdr_bridge.py` passed all seven commands over native USB CDC, including
a CRC-clean 2048-sample snapshot. Snapshot uses the upstream IQ8 binary DATA path
because a hand-rolled hex path was not byte-exact on the S2 ROM CDC console. Boot-log
noise and a stray `OK` from gain application were fixed and covered by offline tests.
Bridge report: `experiments/sdr_integration/phase2_validation_2026-12-19_141506/report.md`.

The receive-only **SDR** outer mode exposes `Spectrum`, `Power`, and `IQ Snapshot`
actions. The SDR worker probes `FGCAP ... SDR:1`, applies a 2437 MHz / 16 MS/s /
256-bin / avg 4 / auto-gain configuration through `sdr_session`, maps the existing
channel parameter to 2.4 GHz channels 1–14, and sends commands through the
115200-baud Flipper ↔ ESP32 UART link.

On-device validation found and fixed three real issues: `FGCAP` was being dropped by
the telemetry early-return, the fixed 400 ms capability wait was too short, and
launch `channel=` did not populate the SDR channel override. A transient incomplete
`SDRIQ` run in the first 10-cycle pass was addressed by trimming LF from
`sdr_session_cmd_*` output before TX/status (the UART link adds LF itself).

Final gate: 30/30 runs complete (10 per action), session indices 293–322 contiguous,
30/30 capability probes, 60/60 `FGRADIO DONE STATUS:OK`, 0 UART drops, 0 parser
errors, 30/30 cleanup events, 10/10 snapshot CRCs OK, and no stream errors.
Sanitized report:
`experiments/sdr_integration/phase2_uart_acceptance_final_20261219_234724/report.md`.

A 3-cycle tool-mechanics dry run of `tools/flipper_sdr_uart_soak.py` over ESP32-S2
native USB CDC remains recorded as tool validation only, not the acceptance gate:
`experiments/sdr_integration/phase2_soak_dryrun_2026-12-19_153347/soak.json`.

### Phase 3 — Historical S2-only passive RX feasibility (superseded by S3-first plan)

Port incrementally from NoModem's `cell_scan` as *reference*, not copy-paste:
raw IQ → PSS detection → SSS/PCI → PBCH/MIB → SIB1.

Hard feasibility math: S2 bursts are ≤12,284 samples ≈ **0.768 ms at 16 MS/s**,
while LTE PSS/SSS recur every **5 ms**. A single burst cannot be assumed to
contain a sync signal. Phase 3 must first measure whether repeated, timed
multi-burst capture can reliably catch PSS/SSS on S2 (single core, 320 KB SRAM).
This describes the earlier S2-only feasibility path. With S3 now available, do not make
S2 LTE development a prerequisite for Radio OS. Keep S2 as a comparative RX reference;
independently evaluate the S3 receiver using controlled sources and synthetic/reference
waveforms before receive-only protocol service integration.

- Gate: synthetic-signal selftest passes on-device; then retained passive scans
  with PCI/frequency/SNR records; crystal-offset estimate reported. All
  receive-only.

### Phase 4 — Unified firmware / mode switching (historical; superseded)

Independent images are useful as measurement references only. The final single-image, no-routine-reboot resource-lifecycle acceptance is R2/R3/R5/R8 in §8. Do not implement dual-boot or manual mode switching as a product milestone.

### Phase 5 — Authorized Wi-Fi transmit integration (historical; superseded)

The existing owned-network communication and authorization contract is preserved as a baseline. The forward Wi-Fi/SDR service migration is R5, with a separate lab acceptance boundary. The standalone RX-only ESP-SDR image remains RX-only. Its capabilities must not be confused with NoModem's S3-specific experimental transmit support.

### Phase 6 — Autonomous radio survey (historical; superseded)

R9 is the sole forward autonomous sensing stage. Do not modify the validated Walk Survey policy before manual measurement, resource lifecycle and data-quality gates pass. See §8.9 for the research objective and independent baselines.

### 5.1 Lab transmission research track (authorized, shielded)

The lab variant uses the same service interfaces and unified runtime as the field variant. Only supported, validated laboratory communication/measurement functions are admitted; physically separate test instruments and base stations remain independent equipment. Field operation remains cellular receive-only. Laboratory work requires explicit authorization and containment (§1), independent measurement, owned test devices and test-only subscriber credentials. RF shutdown, loss-of-control, restart and fault behavior must pass before any transmit service is accepted. NoModem is an LTE **UE**, not an eNodeB; ChipCell is an independent single-user LTE base-station demonstrator. Neither can be assumed to implement the other's current air interface. See §8.5 and §8.13.

| Capability | S2 reference | S3 integration target |
| --- | --- | --- |
| Standard Wi-Fi | Existing reference, authorized operation | Public-IDF migration and regression |
| ESP-SDR I/Q and spectrum | RX-only bridge validated; calibrated performance open | CH343 UART bring-up + E16/E17 done; native-USB ring `SPEC` & Flipper bridge open |
| SDR lab TX | Not validated | NoModem provides a chip-specific experimental TX implementation; independent validation required |
| LTE / NR broadcast RX | S2 decoder not validated | NoModem / nrwave upstream prototypes; local integration open |
| LTE / NR lab UE | Not validated / not a target | Upstream prototypes with limited supported configurations; gated local acceptance pending |

The experimental S3 implementation does not prove arbitrary waveform support, calibrated RF output, or S2 portability. Do not claim any new on-device transmit capability before hardware, isolation, authorization and acceptance evidence exists.

## 6. Overall acceptance metrics (targets, not results)

The Phase 1/2 standalone baseline and remaining measurement requirements remain as recorded. Forward unified-image and lab acceptance is defined once in §8.8. The 30 repeated short runs are not a 30-minute continuous spectrum test; a dedicated endurance run, direct heap trend and controlled reference-source RF checks remain open.

## 7. Current status (2026-12-19)

Done offline:

- Upstream facts verified and recorded (§2). Both upstreams migrated to **read-only
  pinned submodules**: `vendor/esp-sdr` (`3ab3b65`, + `esp-dsp` `a53a075`) and
  `vendor/NoModem` (`c47d28d`); update procedure in §2.1. `tools/build_espsdr_s2.ps1`
  now builds from `vendor/esp-sdr`.
- Phase 0 baseline recorded: `experiments/sdr_integration/baseline.md`
  (restore-image checksums verified against the bundle README).
- `tools/espsdr_probe.py` implemented: PC-direct probe client for the upstream
  line protocol (SYNC/INFO/CAPS/LIMITS?/FREQ/CAP16/CAP20/SPEC) with CRC32
  verification and Q-sign correction; 10 offline unit tests in
  `tests/test_espsdr_probe.py` (synthetic frames, no hardware needed).
- Local toolchain: ESP-IDF **v6.1.1** at `C:/fg/esp-idf` (NoModem's environment,
  untouched); ESP-SDR pins master commit `25fe69f9`, so a dedicated worktree
  `C:/fg/esp-idf-espsdr` was created at that pin with the required submodules and
  the `esp32s2` toolchain installed. Reproducible build via
  `tools/build_espsdr_s2.ps1`; details in `experiments/sdr_integration/build_notes.md`.
- **ESP-SDR `esp32s2` firmware built successfully offline** (2026-12-19), and
  **rebuilt from `vendor/esp-sdr`** after the submodule migration (same source
  `3ab3b65`, app 644,416 B; hash differs only by embedded build timestamp).
  Artifacts + checksums in `experiments/sdr_integration/build_notes.md`. Required
  `--no-configdep` to dodge a Windows `esp-idf-configdep` permission race under
  parallel ninja. Flash bundle staged via `tools/package_espsdr_flash_bundle.py`.
  Phase 1 offline build gate met.
- **Phase 1 on-device validation PASSED (2026-12-19).** Flashed ESP-SDR over the
  ESP32-S2 native USB (esptool v5.7.0, hash verified); app enumerates as USB CDC
  and reports `S2SDR 6 burst 12284`. IQ capture (≥2048 samples, CRC verified),
  spectrum (935 frames/2 s, 0 drops), gain (HARDWARE/MANUAL) and repeated capture
  all pass. Found an S2 USB-console quirk: captures under 2048 samples stall in
  the TX buffer until the next write (probe nudges with `INFO`; regression test
  added). Full report: `experiments/sdr_integration/phase1_validation_2026-12-19.md`.
- Feature branch `feature/sdr-lte-integration` created.

Pending:

- Phase 1 remainder: known-emitter spectrum peak check and RF lock-range sweep with
  a controlled signal source (ambient only so far).
- Phase 2 is complete: bridge commands, Flipper SDR menu/actions, and the
  115200-baud Flipper UART soak all passed on hardware. Optional follow-up:
  explicit 30-minute continuous waterfall and a direct heap trend sample.
  All DSP stays on the ESP32.
- Rollback to Marauder remains `tmp/esp_flasher/marauder_restore_stage/`.
- **Next milestone: §8.12 independent S2/S3 RF baselines and S3 bring-up.** The
  operator has both boards and can connect S3 to Flipper. Common SDK, combined
  memory and no-reboot coexistence remain unverified. R0 offline evidence is in §8.11.

## 8. Unified Radio OS direction (2026-12-20 decision; revised 2026-12-23)

**Positioning: FlipperGotchi Radio OS, not multi-mode radio firmware.** The final product is one ESP32-S3 application image and one runtime with Wi-Fi, BLE, SDR, LTE and 5G NR as services. Flipper submits tasks, not firmware modes. No reflash, reboot, dual-image selection or user-visible global radio-mode switch is permitted in normal operation. Independent images remain test references, not deployment alternatives. Fault-only recovery may reset hardware, but such a reset is a failed normal-operation trial, not a passed task transition.

Use S3 as the primary integration target and S2 as a comparative/rollback platform. The operator reports both boards available; S3 identification, power, transport and RF measurement are still unaccepted. Do not duplicate complete cellular integration on S2. A single RF chain cannot continuously cover incompatible frequencies or simultaneous independent links; software concurrency is not physical RF simultaneity. The kernel admits, queues or rejects task combinations and reports coverage. If a desired concurrency requirement is physically infeasible, retain the one-image objective and report the limit; additional independent RF paths are an optional, separately approved hardware decision.

### 8.1 Why the hard part is radio ownership, not compilation

Public ESP Wi-Fi/BLE APIs use vendor PHY state and a partly closed implementation. The raw-radio path uses undocumented interfaces that may change PLL, mixer, AGC, ADC/DAC routing, clocks, interrupts and fixed SRAM state. A restored center frequency is not proof of restored vendor PHY state. Do not assume a stopped Wi-Fi driver can be restored merely by starting it again.

The first architectural experiment is deliberately small: one S3 image, one ordinary receive-side Wi-Fi function, one bounded raw-IQ receive function, one exclusive resource contract and a known-good reference signal. Establish both directions of resource release and recovery against standalone S3 baselines before writing a large scheduler or importing full protocol stacks. Check non-overlap, actual valid observations, cleanup, timeout and repeatability. If recovery is unreliable, record the limiting state and halt dependent milestones; a boot-based workaround is not acceptance.

### 8.2 Memory and SDK constraints

The measured R0 results (§8.11) are the baseline, not a merged build.

- Installed Arduino ESP32 2.0.11 uses IDF 4.4.5; Arduino 3.3.9 declares IDF >=5.3,<6.1 and the minimal manifest test rejected IDF 6.1.1. The Arduino-component shortcut is not viable for these pins.
- Select **ESP-IDF 6.1.1 + FreeRTOS** as the initial common runtime (NoModem pin). Migrate supported Wi-Fi functions onto public IDF APIs, using the existing Marauder image as a behavioral reference. Adapt ESP-SDR receive code from its distinct IDF 6.2.0 pin after checking ABI/SDK differences. Do not weaken dependency constraints to obtain a superficial build.
- The S2 receive implementation reserves 48 KiB internal SRAM; current S3 ESP-SDR/NoModem layouts reserve 192 KiB. NoModem's standalone LTE image leaves 50,144 B to the measured static .bss guard, not 50,144 B of runtime free heap. Measure the merged layout, static symbols, free/minimum heap, largest block, stack high-water marks and RF-region integrity.
- Use one owner of fixed banks; lease ordinary working buffers from bounded pools, release on all exit paths, reuse large scratch space across mutually exclusive tasks. Place only qualified non-time-critical data in PSRAM. Neither flash nor PSRAM substitutes for fixed hardware-accessible SRAM or timing-sensitive IRAM. Measure actual board capacities; 16 MB flash / 8 MB PSRAM is a useful candidate, not an established requirement.
- Keep C/C++ for IDF integration and a narrow C ABI for Rust nrwave. Its core is no_std, heap-free and fixed-point, while the standalone firmware uses esp-hal and esp-phy with its own runtime/interrupt model. Import the library, not the independent bootloader/firmware. First prove host tests and offline Xtensa static-library/FFI linking with a stub radio; validate ownership, alignment, panic policy, calling convention and working-memory size. Upstream reports ~180 KB working memory; do not directly add this to a different build's .bss or heap margin.
- Complete license review before incorporating or distributing GPL/AGPL-derived code in a combined image. Keep the current root license unchanged unless the owner approves a compatible licensing arrangement (§8.13).

### 8.3 Implementation options and decision

| Option | Role |
| --- | --- |
| A — one image, one runtime, automatic resource arbitration | **Only final target**. No normal restart, no global mode selection; independent service requests and truthful resource state. |
| B — one image, restart to select a stack | Cold-start reference/diagnostic only; not a deliverable or an acceptance shortcut. |
| C — dual images or dual partitions | Standalone measurement and rollback reference only. |
| D — additional independent RF hardware | Later option only if measured requirements cannot be satisfied with one RF chain; preserve service/data contract and seek owner approval before changing hardware scope. |

### 8.4 Radio OS architecture

Keep the existing FAP, evidence and analysis paths. New code belongs under `firmware/esp32_firmware/unified/`; the existing `rf_benchmark/`, `sdr_bridge/` and pinned Marauder fork remain independent baselines. Do not create another repository or another competing roadmap.

```text
Flipper (task UI, action catalog, SD evidence, optional host export)
    -> versioned UART control plane (task/session IDs, caps, events)
    -> ESP-IDF / FreeRTOS single runtime
       Wi-Fi | BLE | SDR | LTE UE | NR UE services
          -> Radio Resource Kernel (admission, lifecycle, time, memory, policy)
          -> shared observation and DSP interfaces
          -> Radio HAL (vendor PHY adapter + raw-IQ adapter)
          -> physical RF path / fixed sample memory
    <- structured results, measured coverage and errors
```

| Component | Contract / implementation responsibility |
| --- | --- |
| Radio HAL | One logical interface for capability, state, time, bounded acquisition and calibration; two implementation backends (vendor PHY and raw-IQ), not two independent owners. Do not assume closed PHY can be replaced by our HAL. Hardware-independent fake/file sources enable offline tests; measured support ranges are distinct from requested ranges. |
| Resource kernel | Task queue, admission, exclusive RF leases, deadlines, memory pools, cancellation and fault recovery. States: submitted, waiting, running, paused where supported, completed, failed, canceled. Separate task status from actual RF ownership. Prevent stale events via task/session/boot identity. |
| Shared DSP | Sample format, units, timebase, validity/gap metadata, bounded buffers, FFT/PSD, filters, resampling, correlation, frequency-error estimation. Preserve optimized LTE/NR implementations first; consolidate only after numerical, memory and timing equivalence tests. Later abstract OFDM, channel estimation, modulation and FEC where appropriate, not all protocol-specific semantics. |
| Observation/event bus | Immutable observation IDs, explicit buffer lifetime and provenance, reuse only compatible valid data. Hardware-decoded Wi-Fi packets are not necessarily synchronous with I/Q. Multiple consumers must not silently overwrite or re-label data. |
| Services | Common lifecycle/capability/result contracts with protocol-specific internals. No service independently initializes a second runtime or claims RF resources outside the kernel. |
| Control server | Versioned commands, asynchronous events, bounded queues, health counters and backward-compatibility adapters. Real-time protocol work remains on ESP32, never UART-driven symbol-by-symbol. |
| Lab safety and recovery | Fail-closed session policy; separate capability and permission; independent physical stop, instrumentation and fault acceptance (§1). Routine task completion must not depend on reset. |
| Host analysis | Reuse existing Python analysis/evidence, virtual radio and known test vectors. Keep raw captures and credentials out of Git; export bulk I/Q on appropriate host transport only. |

Resource requirements R_j = (frequency, bandwidth, RF residence, deadline, CPU demand, memory). The kernel needs measured overhead, not a presumed switching period. Incompatible resources have at most one owner at a time; strict communication deadlines are feasibility constraints, not reward weights. Background analysis may reuse already-captured data, or run without RF, while a link reserves the chain. Do not promise simultaneous Wi-Fi/LTE/NR connections from a single RF front end. On a given CPU core, sum(C_j/P_j) is only a utilization estimate; actual deadline feasibility also depends on blocking, interrupts, jitter, memory/cache and protocol timing.

Observation schema (versioned; optional unavailable fields are null): source/board/boot/task/observation IDs; monotonic timestamp plus optional timebase relation; center frequency, effective bandwidth, sample rate, gain; power value and unit; SNR/estimator, frequency error, uncertainty, calibration and validity; capture interval/coverage/gaps; protocol/result kind; payload or external reference. Wi-Fi RSSI, SDR relative power/code, LTE/NR RSRP and calibrated input power are distinct observables. A spectrum and a detector may refer to the same valid observation; never assume synchrony or availability.

Proposed source layout (create incrementally, not empty scaffolding):
```text
firmware/esp32_firmware/unified/
  main/                    # one entrypoint
  components/
    radio_hal/ radio_kernel/ dsp/ observation/ control_server/ safety/
    wifi_service/ ble_service/ sdr_service/
    lte_service/ nr_service/
  CMakeLists.txt           # pinned common SDK and feature manifest
firmware/flipper_app/services/  # reuse action_registry, uart_link, sdr_session,
                               # telemetry_parser, capability_state, storage_log
tools/ analysis/ tests/ experiments/ docs/  # existing owners and evidence
```

### 8.5 Functional scope

| Service | Initial deliverable | Later qualification |
| --- | --- | --- |
| Wi-Fi | Public-IDF observation, statistics, CSI/RSSI and ordinary owned-link regression against Marauder | Supported existing authorized experiments subject to own readiness/permissions; preserve old evidence and API compatibility |
| BLE | S3 standard broadcast/connection capability where supported | coexistence, latency and resource accounting; no S2 BLE claim |
| SDR RX | existing spectrum, power, bounded IQ; then waterfall/sweep/quality metrics | shared observations, gap-aware capture, calibrated measurements |
| SDR lab | simulation and analysis of standard known test signals | contained, instrument-verified supported RF measurements only; no arbitrary RF replay |
| LTE UE | offline PSS/SSS, PBCH/MIB/SIB and recorded/synthetic broadcast validation | contained authorized NoModem-compatible terminal communication, then broader supported bandwidth and endurance; no public network attach |
| 5G NR UE | offline nrwave, FFI proof, supported broadcast acquisition/decoding | contained authorized prototype link/data and later mobility validation; no production-security or conformance claim |
| Navigation / digital voice | architecture/algorithm study | independent appropriate front ends (GNSS; narrowband FM/M17), later decision |
| External lab/reference | independent Wi-Fi source, qualified receive instrument and approved test system | ChipCell interop research only after compatible interfaces are independently established |

The lab version is one runtime with supported standard receive/transmit service capabilities, subject to §1. The field configuration does not expose cellular TX. No automatic authorization, live network bridging or arbitrary waveform transmission. NoModem RX/TX on S3 is an upstream prototype, not a locally verified new function. Newmodem's security gaps and tested scope must be respected (see §8.13).

### 8.6 Flipper control plane

Extend, rather than replace, the working `fgcap`, `fgsdr` and `fgradio` surfaces via compatibility adapters. The task-based interface must support capability/configuration, submit/accept/reject, task list/status, cancellation with acknowledged terminal state, resource status, observation stream, diagnostics, recovery and emergency stop. Use versioned task/session/boot identities and sequence counters to handle duplicates, stale responses, partial frames, reconnect and cancellation races. A lost response must not be treated as success. Do not replay a transmit session after reset.

Keep UART 115200 baud as the tested initial transport (8N1 nominal 11,520 B/s; less after framing). Preserve the 2048-byte Flipper RX queue constraints. Budget aggregate actual bytes including hex/framing, commands, headers and storage overhead; reserve control/stop capacity, use backpressure and bounded telemetry. Prefer processed spectra/power and event-driven summaries. Finite IQ transfer stays chunked and CRC-checked; continuous high-rate IQ is not a Flipper feature. Host USB capture is a separate measured transport, not evidence that the portable link sustains the same rate.

UI: keep the existing action catalog and familiar navigation, but submit tasks rather than requiring users to change a global RF mode. Task list, instruments, sessions, experiments, diagnostics and saved observations are views of one runtime. Show waiting vs actual acquisition, RF ownership, coverage, errors, calibration state and TX disarmed/authorized status. The existing S2 bridge's legacy mode control remains compatibility-only.

### 8.7 Radio OS roadmap (R0–R10)

Revised numbering keeps R0–R6 and original evidence references; R7 becomes the new NR service, the original R7 transition/acceptance gate moves into R8, and original R8 autonomous research moves to R9. R10 is optional extended laboratory research. E01–E25 remain unchanged. No completed gate is relabeled as accepted without evidence.

| Stage | Work / deliverable | Acceptance gate and dependency | Status 2026-12-25 |
| --- | --- | --- | --- |
| R0 | Independent S2/S3 RF baselines; dependency, SDK, license and memory inventory | Reproducible standalone build and controlled reference results; common SDK candidate and memory plan | Partial: S2 baseline and paired S2/S3 sweeps (E05/E07, E10 CSI, E12/E13/E15, E16/E17, CAP16 E11/E14, >=60 s E21) measured (uncalibrated); S3 native-USB ring `SPEC`, E08/E09 and E25 open |
| R1 | S3 identification, electrical/USB/UART/Flipper bring-up; restore image | Stable command/response and transport identity; supply/reset and recovery verified | **Hardware pass (CH343 + Flipper Zero UART; native USB open):** CH343 `COM9` + Flipper `COM5` <-> `GPIO43/44` <-> S3 E03/E20/E22 (`23/23` runs, `0` drops, `0` parser errors; [bring-up](../experiments/sdr_integration/flipper_s3_bringup_2026-12-25.md)); native USB Serial/JTAG (ring `SPEC`) open |
| R2 | Minimal single-image Wi-Fi/RX-SDR HAL proof; no full protocol stacks | Both directions of resource lifecycle, known observations, guard integrity and no routine reboot; R0/R1 physical prerequisites | **Hardware pass + 78-run endurance (2026-12-25):** `unified_r2.bin` (`337f06f3...`) passed direct `COM9` (`43/43` + `19/19` leases, 0 B drift) and **78/78 live Flipper `COM5` runs** (`session_325..402`, `840,598 B`, `SEQ:0..659`, 0 drops, 0 parser errors, 10-min Walk Survey `53` BSSIDs, 2×60 s `SDRSpec` @ `4.00 FPS`, `14/14` IQ CRC32 OK; [bring-up](../experiments/sdr_integration/flipper_s3_bringup_2026-12-25.md), [endurance](../experiments/sdr_integration/flipper_s3_endurance_2026-12-25.md), [R5 endurance](../experiments/sdr_integration/flipper_s3_r5_endurance_2026-12-25.md)); §8.13 license gate open |
| R3 | Resource kernel, task IDs, queues, admission, bounded buffers, cancel/recovery | Host invariants and on-device contention/timeout/cleanup tests; R2 | **Hardware pass on S3 `COM9` (2026-12-25):** `UTASK_SELFTEST ok=1`, 4/4 real `UTASK submit` `COMPLETED` (`restoration_failures=0`, `deadline_misses=0`) ([R5 HW](../experiments/sdr_integration/r5_s3_hw_validation_2026-12-25.md)) |
| R4 | Shared DSP and observation pipeline; test vectors and offline fake/file source | Numerical agreement, metadata/coverage correctness, measured resource/time costs; R2/R3 interface | **Hardware pass on S3 `COM9` (2026-12-25):** `UDSP_SELFTEST ok=1`, `UOBS_SELFTEST ok=1`, 4 valid `obs_v1` records + FFT `<1e-10` vs `analysis/esp_sdr_iq.py` ([R5 HW](../experiments/sdr_integration/r5_s3_hw_validation_2026-12-25.md)) |
| R5 | Public-IDF Wi-Fi/BLE and SDR services; Flipper task UI and backward compatibility | Standalone-vs-unified matched regressions; no disturbance of current Walk Survey, approved lab qualification separately | **Hardware pass on Flipper `COM5` + S3 `COM9` (`BLEObs` 43/43, `9/9` `BLE_SUM`, `0` ramp hits):** `unified-r8-2` (`786bec72...`, `BLEObs` FAP `80456D1E...`): `35/35` 7-action 4-radio loop, `57/57` `CSI_SUM`, `820/820` `SDRSpec`, 3-min Walk `51` BSSIDs ([Flipper `BLEObs` live](../experiments/sdr_integration/flipper_s3_r8_2_bleobs_2026-12-25.md)) |
| R6 | Clean-room / NoModem LTE UE service, RX-first then separately qualified lab communication | Offline vectors, measured runtime/memory, supported reference network tests, fail-closed lab gate; R2–R5 | **Live Flipper `COM5` + S3 `COM9` pass (`unified-r8-3`):** `LTEScan` 6/6 `CELL_SUM` (`BURSTS:12`), `fgcell selftest` `OK:1`, `ULTE_MIB` `82.6 ms / 6,552 B` ([M15 self-update & cell](../experiments/sdr_integration/flipper_s3_self_update_and_cell_2026-12-25.md)) |
| R7 | Clean-room / nrwave NR UE service, host library, C/Rust FFI, RX-first | Same runtime, no duplicate HAL/boot; memory and timing budget; authorized reference validation only after lab gate; offline work may parallel R6 | **Live Flipper `COM5` + S3 `COM9` pass (`unified-r8-3`):** `NRScan` 6/6 `CELL_SUM` (`BURSTS:8`), `UNR_MIB` `43.0 ms / 24,096 B`, `test_unified_r7.py --cell` **19/19 PASS** ([M15 self-update & cell](../experiments/sdr_integration/flipper_s3_self_update_and_cell_2026-12-25.md)) |
| R8 | Full multi-service validation, original R7 no-reboot gate, regression/endurance | One image, all admitted services, >=100 cross-service lifecycle trials and >=60 min endurance; retained failures; R5–R7 | **Partial (202 transitions + `1,200`-frame & `820`-frame waterfalls + 43/43 `BLEObs` + 27/27 9-action loop; 60-min soak open):** [M15 self-update & cell](../experiments/sdr_integration/flipper_s3_self_update_and_cell_2026-12-25.md) (`SEQ:0..59`, `0` drops/reboots) |
| R9 | Autonomous multi-protocol passive radio sensing | Offline replay, preregistered matched A/B with reliable data, resource-feasible actions; R8 | Open (**offline sim / hardware replay only**, `"simulated": true`, `"parameter_source": "measured_s3_hardware"`; `analysis/r9_hardware_replay.py`, [R9 sim](../experiments/sdr_integration/r9_scheduler_sim_2026-12-25.md)) |
| R10 | Independent ChipCell/BirriaSDR/reference system, GNSS/M17 and hardware security extensions | Separate interface/evidence gates, no mandatory expansion of core single-S3 scope | Optional research |

R0/R1 and offline SDK/FFI/test-vector work may overlap. The **critical path is R0/R1 -> R2 -> R3/R4 -> R5 -> R6/R7 -> R8 -> R9**. R2 is a stop/go gate: if same-image resource release, fixed memory or driver recovery fails, diagnose and record the constraint before expanding feature scope. No reflash/reboot workaround counts. Optional reference equipment is not a prerequisite for the first common-image experiment.

### 8.8 Validation matrix

Targets below are proposed engineering gates, not measured outcomes. Preregister metric-specific tolerances based on repeated standalone S3 reference measurements before evaluating the unified image. Separate unsupported capability, invalid observation, valid empty observation, and actual failure. Do not delete failed runs or average incompatible conditions.

| Gate | Required evidence |
| --- | --- |
| Build / dependencies | Pinned commits, SDK/toolchain, component/feature versions and image hashes, linker/partition reports; no unresolved license decision for distribution |
| R1 physical path | Identified module/flash/PSRAM, safe wiring/supply, direct USB and Flipper transport checks, restore receipt; no inferred capability from board name |
| R2 RF lifecycle | Wi-Fi-only and RX-SDR-only vs standalone; both orderings; cancel/timeout/duplicate task/invalid request; known reference output, no overlap, no normal reset; log restore failures |
| Memory | Guard assertions, fixed-region integrity, measured minimum internal heap, largest block, stack high-water marks and long-run trend; no sustained leak or overwrite |
| DSP | Deterministic known vectors, frequency/PSD/error and clipping/coverage checks; comparison with independent implementations; measure processing cost and quantization |
| Wi-Fi/BLE | Supported ordinary observation, CSI and owned-link tests vs reference; existing action/log schema and Walk Survey regression; standard BLE capability proven on S3 |
| SDR | Known-source signal presence, spectral position, relative power and gain trend; report uncertainty/calibration; compare unified S3 to standalone S3, not S2 alone |
| LTE and NR | Offline vectors and broadcast decode, supported configuration and timing report; separate approved contained lab communication acceptance, no public network or interoperability claim beyond tested configuration |
| Concurrent requests | At least 100 ordinary cross-service lifecycle trials without unplanned restart/reflash; accepted tasks obey deadlines, incompatible work waits or is rejected; data coverage reported |
| Endurance / transport | >=60 min representative workload, >=30 min spectrum soak, zero UART overflow at declared normal load, bounded queues, CRC-valid snapshots and reproducible export |
| Safe stop / recovery | Cancel, timeout, controller disconnect and induced fault; independent verification of RF shutdown for lab hardware; no unauthorized auto-resume, no claim based on logs alone |
| Scientific acceptance | Firmware hash, board/config/transport/reference, timing, sample validity, raw-evidence location and failures; sanitized manifests and uncertainty; matched repeats (see §8.12) |

Use existing host tests, documentation checks and CI, then add fake-HAL tests, C/Rust interface smoke tests, deterministic event replay, resource lease and cancellation invariants, DSP fixture tests and explicit hardware-only acceptance. CI build success is not on-air or RF evidence. Keep actual hardware runs manual/approved.

### 8.9 Core research questions

1. **Radio virtualization:** Which hardware/driver resource transitions can be safely abstracted without reset, and which combinations are physically infeasible?
2. **Cross-protocol DSP:** When can multiple analyzers share one valid observation, and what measurable CPU/RF cost does this save?
3. **Resource-constrained modem:** What is the actual per-core, fixed SRAM and timing cost of the LTE/NR prototype under the same runtime?
4. **Autonomous radio sensing:** Given partially observed RF activity and bounded sampling, what scheduling policy produces more reliable new information per unit time?

For task a = (instrument, frequency, bandwidth, dwell, configuration), estimate expected information gain divided by observation plus overhead time over the feasible task set. Observation model y_m = H_m(x) + noise distinguishes measurement modality from latent RF environment. Hard resource/authorization rules precede utility optimization. Keep ordinary autonomous survey receive-only; existing separately authorized Wi-Fi workflows remain separate from this research policy. Reuse agent_belief, channel_scheduler and auto_policy concepts only after manual service acceptance. Compare against fixed sweep and existing Wi-Fi baselines at matched observation/time/energy budget, using held-out data, capture coverage and the existing multi-location A/B discipline; do not claim a win from a single pilot.

Metrics: valid capture coverage = valid acquired time / measured requested observation time; integration ratio = Q_unified / Q_standalone for a matched metric where a ratio is meaningful (use differences for dB or signed quantities); deadline misses, restoration failures, latency/jitter, task completion, queue/heap/stack trends, UART drops, valid observation accuracy, energy and information gain per unit time. Report unavailable values explicitly and retain failures and uncertainty.

### 8.10 Immediate work order — S3-first

Four parallel work packages (no hardware flashing without explicit approval):
- **WP1 Hardware/R1:** address recorded S3 enumeration problem, identify exact board and console path, validate power/wiring/restore and Flipper transport (E01–E04). The upstream NoModem README now documents a USB-UART console alternative; this is a lead to evaluate, not a fix proved on this board.
- **WP2 RF/R0:** run E05/E11 common known source, E18/E19 valid-sample and compute timing, E21 endurance after bring-up, using existing E01–E25 campaign and analyzer. Freeze matched standalone S3 reference metrics for E24; E25 calibrated measurements are a later tier, not a prerequisite for offline work.
- **WP3 Foundation/R2:** choose qualified IDF dependencies, prepare license-compatible integration, offline minimal common image and linker budget, then prove ordinary Wi-Fi/RX-SDR resource lifecycle on S3. Begin with required control server, two adapters, memory guard and diagnostics, not the entire future kernel.
- **WP4 Protocol research/R6–R7:** study pinned NoModem interfaces and nrwave library, compare supported standards and memory/time budgets, run offline reference-vector and Rust/C stub-radio tests. Do not import a second ESP runtime or enable a new transmitter before prerequisite gates.

After R2 acceptance build R3/R4, then migrate R5 functions incrementally. Do not block the minimal Wi-Fi/SDR feasibility study on ChipCell, BirriaSDR purchase, full LTE/NR implementation, or professional calibration equipment. Review license and board limitations before making release claims. Preserve existing standalone firmware and S2 hardware as controls.

§8.11 is the offline evidence snapshot (2026-12-20); §8.12 is the canonical reference-measurement design. §8.13 records new projects' provenance and integration roles. None of revised R2–R10 tasks are claimed complete.

### 8.11 R0 offline baseline (collected 2026-12-20)

This is evidence collection only; no S3 hardware, coexistence test, or unified
build has been run. Measurements came from the current checkout and local
toolchains.

**Toolchain / SDK versions**

| Item | Measured value | Source |
|---|---|---|
| Arduino ESP32 core installed | `2.0.11` (CLI reports latest `3.3.9`) | `arduino-cli core list --config-file C:/fg/arduino-cli-local.yaml` |
| Arduino core 2.0.11 embedded ESP-IDF | `v4.4.5` | `C:/fg/arduino-data/packages/esp32/hardware/esp32/2.0.11/platform.txt`, `DIDF_VER` flag |
| NoModem ESP-IDF | `v6.1.1` | `C:/fg/esp-idf`, `idf.py --version` |
| ESP-SDR pinned ESP-IDF | `v6.2.0` at commit `25fe69f946` | `C:/fg/esp-idf-espsdr`, `idf.py --version` |
| `vendor/NoModem` pin | `c47d28d62d4e1b0a96826e987c8fd857d81acecb` | `git submodule status` |
| `vendor/esp-sdr` pin | `3ab3b65bb62f2d9427ee33c2c3b627427e729294` | `git submodule status` |

This is already three distinct IDF generations (4.4.5 / 6.1.1 / 6.2.0).
The long-term plan's Arduino Core 4.0.0 ↔ IDF 5.5 example does **not** describe
this machine. R0 must choose one base SDK before a merged build; R2 is the Radio HAL stage.

**Fixed RF memory regions**

| Target | Reserved region | Size | Link assertions |
|---|---|---:|---|
| ESP32-S2 ESP-SDR | `0x3fff0000..0x3fffc000` | 48 KiB | `_data_end/_bss_end <= 0x3fff0000`, `_iram_end <= 0x40060000` |
| ESP32-S3 ESP-SDR | `0x3fcb0000..0x3fce0000` | 192 KiB | `_data_end/_bss_end <= 0x3fcb0000`, `_iram_end <= 0x403a0000` |
| NoModem S3 | `0x3fcb0000..0x3fce0000` | 192 KiB | same three assertions |

The S2 figure is upper SRAM; the S3 figure is the three dump banks. Both are
reserved with `SOC_RESERVE_MEMORY_REGION` and enforced by linker assertions, so
they must be handled at link time, not by heap allocation.

**Binary-size baseline**

| Image | Size | Note |
|---|---:|---|
| Marauder Arduino app (`C:/fg/b_flipper_uart_dbg/esp32_marauder.ino.bin`) | 1,001,408 B | current Flipper-path build |
| ESP-SDR S2 standalone (`vendor/esp-sdr/build-s2/esp_sdr.bin`) | 644,416 B | Phase 1 image |
| ESP-SDR Flipper bridge (`tmp/espsdr_flipper_build/build-flipper/esp_sdr.bin`) | 649,312 B | Phase 2 image |
| NoModem `cell_scan` (`C:/fg/NoModem/apps/cell_scan/build/cell_scan.bin`) | 327,104 B | RX-only image; DIRAM 94,166 B / 341,760 B |
| NoModem `lte_sockets` (`C:/fg/NoModem/apps/lte_sockets/build/lte_sockets.bin`) | 566,304 B | lab-configured TX-capable image, example cell/placeholder SIM; DIRAM 113,510 B / 341,760 B |

The existing Marauder 4 MB partition table already provides `app0` and `app1`
at 1,920 KiB each. Marauder + bridge totals 1,650,720 B, and Marauder +
`lte_sockets` totals 1,567,712 B; both fit a 1,920 KiB app partition on flash
size alone. These are sums of separate builds, not a merged image.

The linker maps show the tightest fixed-memory margin is `lte_sockets` `.bss`:
`_bss_end = 0x3fca3c20` leaves **50,144 B** before the reserved
`0x3fcb0000..0x3fce0000` S3 dump banks; IRAM margin is 106,752 B before
`0x403a0000`. A merged Wi-Fi/SDR/LTE image must fit Marauder buffers and task
stacks inside that margin or relocate them. Full per-image figures and hashes are in the [R0 memory baseline](../experiments/sdr_integration/r0_s3_memory_baseline_2026-12-20.md); the SDK selection is supported by the [R0 common-SDK feasibility report](../experiments/sdr_integration/r0_common_sdk_feasibility_2026-12-20.md).

**Still unknown**

- Arduino 2.0.11 has no IDF component build; Arduino 3.3.9 requires IDF
  `<6.1` and is rejected by IDF 6.1.1. Marauder features must be migrated
  onto public IDF APIs for a merged image (decision recorded in §8.10).
  The migration itself is not implemented.
- Whether the fixed S3 RF region can coexist with Wi-Fi buffers and FreeRTOS
  stacks in one merged image.
- Whether raw ADC capture and the native Wi-Fi driver can coexist without
  reboot on real hardware.
- S3 is now available and can be connected to Flipper according to the operator; exact board/module,
  flash/PSRAM, antenna, wiring, electrical safety and actual enumeration/transport acceptance still
  need to be recorded. The board attached on 2026-12-20 failed USB enumeration
  (`VID_0000:PID_0003`, configuration descriptor failure), so S3 UART, power, reset and capability
  query remain unverified. The tested pinned NoModem console uses USB-Serial-JTAG, not the CH343 UART0 bridge. The newer upstream console alternative mentioned in §8.10 is not a locally verified remedy.
  **2026-12-25 update:** S3 was brought up via its CH343 UART0 bridge (`COM9`, `1A86:55D3`),
  identifying ESP32-S3 QFN56 rev v0.2, 16 MB flash, 8 MB PSRAM, dual-core 240 MHz, MAC
  `<redacted-mac>` and running standalone ESP-SDR (`S3SDR 6 burst 16380` at 1 Mbaud UART) plus
  `rf_benchmark` (`s3_uart`). Native USB Serial/JTAG (ring `SPEC`) and Flipper GPIO/UART
  acceptance remain unverified.

### 8.12 Independent RF characterization campaign (RF0–RF6)

The detailed 7-stage / 25-experiment execution plan (E01–E25, benchmark matrix, software
module layout, required figures and the first-round checklist) is canonical in
[`docs/rf_characterization_campaign.md`](rf_characterization_campaign.md).

**Scientific objective.** Separate board-level RF performance, firmware implementation,
transport limitations and later integration losses. The two boards are experimental systems,
not interchangeable samples of the bare chips. An antenna/module difference must not be
misattributed to S2 vs S3 silicon. Characterization is receive-first and uses owned normal
Wi-Fi sources or authorized controlled laboratory references. No arbitrary RF transmission,
third-party content collection, or live cellular attach is part of this campaign.

#### Experimental factors and controls

| Factor | Levels / control |
|---|---|
| Device under test (DUT) | S2 reference, S3 primary target; one receiver under test at a time |
| Firmware | Pinned standalone native Wi-Fi and ESP-SDR receive-only builds; record capabilities and exact SDK/hash |
| Transport | PC/direct USB first; then equivalent Flipper-mediated run; record any unavoidable firmware or power-path difference |
| Signal reference | Independent source, not the DUT; fixed owned AP for normal Wi-Fi tests; calibrated RF source/reference instrument in a properly contained lab when available |
| Physical setup | Same position, orientation, polarization and surroundings; documented antenna/module, power arrangement and reference distance; never assume antenna equivalence |
| Repetition | Pilot to verify measurement range; then at least five paired measurement blocks per selected condition, alternate/randomize board order and preserve failed runs |

First measure what each board genuinely supports; compare common settings only. Report extra
capabilities separately. An unsupported setting is not a failed measurement. A command accepted
by the firmware is not proof of RF reception. Hardware identity is distinct from chip identity;
absolute input power requires a calibrated reference at the DUT input. Do not connect RF ports
or power sources until board documentation, ratings, attenuation and safe wiring are verified.

#### Measurement work packages

| ID | Question and measurements | Acceptance / interpretation |
|---|---|---|
| RF0 — identity and transport | Chip/module/revision, flash/PSRAM, antenna type, supply, firmware/SDK/hash; direct USB and Flipper enumeration, capability response, stability, reset/cleanup | Record both boards and verify communication separately; S2 historical results retained, S3 not yet run |
| RF1 — ordinary Wi-Fi RX | On the same owned AP and common legal 2.4 GHz channels, compare RSSI distributions, received reference-frame count and completeness, packet/CSI availability where supported; repeat at controlled signal levels/geometry | Matched ordinary traffic and reference counts; no sensitivity in dBm claimed from uncalibrated over-the-air RSSI |
| RF2 — SDR frequency response | Verify a known received signal, frequency error, reproducible detected frequency range, effective bandwidth/passband and unsupported settings; distinguish center/DC artifact from real signal | Compare against a known reference, not command range or ambient energy. Full range requires an appropriate contained/calibrated reference setup |
| RF3 — SDR signal quality | Measure relative noise floor, SNR, gain repeatability, linearity/compression, clipping and usable dynamic range; absolute sensitivity only with calibrated input levels and defined detection criterion | Report raw codes/relative units when uncalibrated; record gain mode and measurement bandwidth. Do not compare raw FFT magnitudes from unmatched settings |
| RF4 — capture and timing | Supported sample rates/widths, burst length, acquisition duration, inter-burst gap, valid-sample throughput, capture duty cycle, missing/corrupt data, frequency/timing stability and heap trend | Distinguish ADC rate, usable samples, wall-clock capture coverage and export throughput; do not assume continuous sampling or infer precise gaps without valid timestamps |
| RF5 — Flipper transport | Repeat common RF1–RF4 observables at compatible settings via Flipper; compare checksums, UART/USB errors, end-to-end delay, coverage and bounded continuous-session behavior | Validate each board/backend independently; report transport/firmware/power confounds. Existing S2 30-run acceptance is not an S3 result |
| RF6 — compare and freeze | Summarize paired results, variability, uncertainty, board-specific limits and retained baseline IDs; preregister equivalence tolerances for later unified S3 regression | No superiority claim from one ambient capture; missing calibrated equipment is explicitly a limitation, not a reason to invent RF metrics |

Ordinary standards-compliant owned-link TX behavior may be checked separately if needed for
Wi-Fi regression. Absolute transmitter power or modulation-quality claims require appropriate
instrumentation and a separate authorized measurement setup; they are not a prerequisite for
the receive-first unified-image milestone.

#### Metrics and evidence

For a valid common observation interval, report reference-signal detection probability,
frequency error, SNR (with the stated signal/noise estimator and bandwidth), clipping fraction,
and board-to-board paired differences with uncertainty. Report median and dispersion or
intervals across paired blocks, rather than only the best run. For capture coverage, use
valid acquired time divided by measured observation time, and report missing/invalid intervals.
If timing is unavailable, mark coverage unavailable rather than assuming gap-free capture.

At 115200 baud with 8N1 the nominal serial payload ceiling is 11,520 B/s before application
framing. A complex 8-bit I + 8-bit Q stream sampled at 16 MS/s would require 32 MB/s before
framing. Therefore direct USB and Flipper UART measurements must distinguish raw acquisition
from bounded summaries and exported snapshots. Neither transport should be assumed to provide
continuous lossless IQ at the ADC sample rate.

Retain a per-run manifest with board ID, chip/module, firmware hash, SDK, transport, supply and
antenna setup, source/reference calibration status, common configuration, timestamps, quality
metrics, failure flags and raw-evidence availability. Keep sensitive/raw captures outside Git;
commit sanitized derived tables, aggregate plots, configuration metadata and acceptance reports
under `experiments/sdr_integration/` according to [the evidence policy](evidence_policy.md).

**Two evidence tiers.** Tier A can begin immediately with owned normal Wi-Fi traffic, direct
USB and Flipper paths: functionality, relative comparisons, capture timing and data integrity.
Tier B uses suitable calibrated instrumentation and contained RF fixtures for defensible
frequency-response, sensitivity and dynamic-range measurements. Tier A is not a replacement
for Tier B. Do not block all software work on unavailable laboratory instruments; label the
unmeasured RF quantities and close them before claiming calibrated performance.

**Integration gate.** Freeze the independently measured S3 baseline and common comparison
protocol before accepting the minimal unified image. Compare unified S3 against standalone S3,
not against S2 alone. A first same-image milestone requires repeatable normal Wi-Fi observation
and RX-SDR tasks, restored resources, unchanged reference metrics within preregistered tolerances,
no routine reboot/reflash and retained failure accounting. Preserve S2 as an independent control.
The later 100-transition and endurance gates remain separate. No RF0–RF6 results are claimed
in this plan.


### 8.13 Upstream project roles, provenance and lab/reference architecture (2026-12-23)

These are reviewed upstream capabilities and proposed integration roles, not hardware results on FlipperGotchi. Keep read-only vendor pins unchanged by this planning revision; any new direct dependency needs a reviewed pin, license inventory, reproducible build and acceptance tests. Projects used only for study or independent equipment do not need submodules.

| Project / source | Verified upstream role and limitation | FlipperGotchi decision |
| --- | --- | --- |
| [ESP-SDR](https://github.com/ESPARGOS/esp-sdr/tree/3ab3b65bb62f2d9427ee33c2c3b627427e729294) | GPL-3.0-or-later, RX-only debug capture, board-specific frequency coverage and snapshot/stream limits | Existing reference, candidate RX HAL adapter; preserve S2 evidence |
| [NoModem](https://github.com/jonathanmuller/NoModem/tree/961c3ac1c07193c6ed492eb3cc1704ffa9005651) | AGPL-3.0, LTE UE on S3, primarily 10 MHz FDD with experimental 20 MHz; author reports 24/24 lab tests, short links and small MTU | R6 protocol/service reference; current repository pin remains c47d28d; no base-station functionality inferred |
| [newmodem / nrwave](https://github.com/HeroesLament/newmodem/tree/68d3b533c653906fca58b8353e505f27dad5e092) | MIT OR Apache-2.0; independent Rust implementation referencing hardware knowledge, not NoModem code. Author reports limited 5 MHz TDD NR link and mobility experiments. See [feature/evidence table](https://github.com/HeroesLament/newmodem/blob/68d3b533c653906fca58b8353e505f27dad5e092/ARE_WE_5G_YET.md): sequence-number and concealed-identity gaps; encryption/conformance not established for all paths | R7 host library and narrow C ABI first; replace standalone runtime with shared interface only after feasibility. No production security claim |
| [ChipCell](https://github.com/whstudio123/ChipCell/tree/7e934e4a6901b243a9d4ccabe1f371c827599d0b) | GPL-3.0, independent ESP32-S31 single-user LTE base-station prototype; reported 5 MHz TDD unlike current NoModem UE FDD path. [Interop note](https://github.com/whstudio123/ChipCell/blob/7e934e4a6901b243a9d4ccabe1f371c827599d0b/docs/interop.md) explicitly unverified. Default image can emit on power-up | R10 independent authorized lab research/reference only; not an R6 dependency and not a Flipper field service. Do not power/flash an emitting configuration outside approved containment |
| [BirriaSDR](https://github.com/luigifcruz/BirriaSDR/tree/3b227724d7a8ea9f447248b45ce8c586f818ed5f) | MIT, supported MT7961/MT7972 USB Wi-Fi dongles repurposed as RX-only SDR; reports up to 80 MS/s complex, 14-bit IQ, uncalibrated gain/sensitivity | Optional independent host reference receiver and streaming/error-model study. Not an ESP32 or Flipper driver; check actual band overlap and calibration. Professional measurement still needed for absolute power |
| [GNSS-SDR](https://github.com/gnss-sdr/gnss-sdr) | GPL-3.0-or-later, modular source/conditioning/acquisition/tracking/observables/PVT pipeline | DSP interface and parameter-estimation reference; GNSS requires suitable RF front end, not the verified S3/Birria frequency ranges |
| [OpenRTX](https://github.com/OpenRTX/OpenRTX/tree/d7ad4963cd03dc594f0cdffae9b222f07b575018) | GPL-3.0, portable radio firmware, platform abstraction, FM/M17 and audio pipeline | Embedded modularity reference; optional independent narrowband radio later, not evidence S3 can implement its RF bands |
| [OpenTitan](https://github.com/lowRISC/opentitan) | Apache-2.0, open silicon root of trust, RTL and secure boot/key management | Security architecture study; use appropriate existing MCU security facilities and protect test credentials; no assumption OpenTitan is a drop-in SIM |
| [Marauder](https://github.com/justcallmekoko/ESP32Marauder) / owned fork | Existing validated Wi-Fi baseline; separate Arduino runtime | R5 behavioral/API reference; incremental compatible public-IDF service migration, not concatenating firmware images |

Reference setup: keep S2 and the existing router for independent Wi-Fi measurements, S3 as device under test, Flipper as controller, and PC/Python/GNU Radio as analysis host. Add BirriaSDR or another suitable reference receiver only if useful in the measured band. Calibrated source/power/frequency instrumentation and independently verified isolation are prerequisites for absolute claims and approved transmit qualification. Use a compatible authorized reference system for LTE/NR protocol validation rather than assuming ChipCell interoperability. The R10 test equipment may be physically independent; the S3 terminal still uses one image and one runtime.

Licensing gate (updated 2026-12-25): owner confirmed §8.13 licensing is tracked separately and does not block R6/R7 engineering progress. All 8 read-only `vendor/` submodules remain untouched, and all new FlipperGotchi R6/R7 firmware and analysis files (`components/cell_abi/`, `components/cell_pss/`, `components/nr_sync/`, `analysis/lte_pss_vectors.py`, `analysis/cell_nr_vectors.py`) are clean-room `LicenseRef-MITNC-1.0`. Combined binary redistribution of GPL/AGPL upstream code still requires separate license compatibility review before any external release; do not modify root `LICENSE` in this revision.

The review used upstream documentation as of 2026-12-23. Published upstream results do not replace local tests. No new firmware, RF emission, Git submodule update, license change or hardware operation is performed by this document revision.
