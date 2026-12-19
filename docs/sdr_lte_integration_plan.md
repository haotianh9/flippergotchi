# SDR / LTE-RX integration plan — next hardware milestone

Status: **planning + Phase 0/1 offline preparation** (started 2026-12-19).
Nothing in this plan is hardware-verified yet. Development branch:
`feature/sdr-lte-integration`.

This plan extends FlipperGotchi from a Wi-Fi protocol-layer tool into a portable
**physical-layer radio sensing platform**, using the existing official ESP32-S2
Wi-Fi board. It follows the same evidence discipline as the Walk Survey milestone:
every phase has an acceptance gate, raw captures stay under ignored paths, and no
claim is made before a retained run proves it.

Canonical companions:

- [`current_hardware_bandwidth_constraints.md`](current_hardware_bandwidth_constraints.md) — UART/SD retention limits this plan must respect
- [`flippergotchi_architecture.md`](flippergotchi_architecture.md) — service ownership; new services are added there when they exist
- [`walk_survey.md`](walk_survey.md) — the current autonomous-agent milestone, which stays untouched until SDR manual modes are stable
- [`radio_state_restore_acceptance.md`](radio_state_restore_acceptance.md) — the stop/disconnect/crash recovery contract that mode switching must extend

## 1. Safety and licensing boundary

- **Receive-only.** SDR spectrum/power/IQ-snapshot modes and all LTE features are
  passive. No transmit code, no SIM, no network registration, no user-content
  interception. LTE work is limited to broadcast signals (PSS/SSS/MIB/SIB1) that
  every phone reads before attaching; check local rules before field scans.
- **NoModem's transmit path is out of scope.** Upstream explicitly gates its
  SoftSIM/modem features behind a shielded, authorized lab. We do not build,
  flash, or port any transmitting variant.
- **Licenses.** ESP-SDR is `GPL-3.0-or-later`; NoModem is `AGPL-3.0`. Upstream
  sources stay in separate reference checkouts (`C:/fg/esp-sdr`, `C:/fg/NoModem`),
  never edited in place, mirroring the `vendor/` submodule policy. Any code we
  derive from them must carry the compatible license and be disclosed before
  release; our Flipper-side bridge/services are written independently against the
  documented wire protocol where possible. The capture *mechanism* itself is not
  copyrighted (only ESP-SDR's code is), per upstream's license note.
- **No automatic flashing.** Per `AGENTS.md`, flashing ESP-SDR or any new ESP32
  image happens only on explicit user request, and only after the known-good
  Marauder restore path is confirmed (Phase 0).

## 2. Verified upstream facts (checked 2026-12-19)

Sources: <https://espargos.net/espsdr/>, <https://github.com/ESPARGOS/esp-sdr>
(cloned to `C:/fg/esp-sdr`), <https://github.com/jonathanmuller/NoModem>
(existing checkout `C:/fg/NoModem`).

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

LTE band reachability on our S2 board (downlink, from the measured range above):

| Band | DL range | Reachable on S2 |
| --- | --- | --- |
| B3 | 1805–1880 MHz | partial: ~1850–1880 MHz |
| B1 | 2110–2170 MHz | yes |
| B7 | 2620–2690 MHz | partial: ~2620–2650 MHz |
| B20/B28 (800/700 MHz) | — | **no** — below PLL range |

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

Protocol mismatch to solve in Phase 2: ESP-SDR's native UART runs at **2 Mbaud**,
our Flipper link at 115200. Options: (a) bridge firmware re-times ESP-SDR output
to 115200 with bounded framing; (b) make the SDR UART baud configurable and
negotiate it via `fgcap`; (c) keep 2 Mbaud only for PC-direct development.
Decision is deferred to Phase 2 measurements — do not assume (a) is free.

## 4. Target architecture

Flipper = decision, display, logging. ESP32 = capture and DSP. The three radio
modules **share the RF hardware and are mutually exclusive** — never concurrent:

```
outer modes (existing)          proposed additions
  Survey / Walk / Auto ...        SDR      → Spectrum, Waterfall, Power, IQ Snapshot
  Owned Link / Protocol Lab       LTE_RX   → Band Scan, Cell Search, Cell Details,
                                           Signal Monitor, Crystal Cal, Self Test
```

Mode switching extends the existing recovery contract: before every switch,
stop the running task, release the RF lease, flush buffers, restore calibrated
registers, and log a `radio_state` event; on fault, return to a safe idle state
(and reset the ESP32 only as a last resort). This is the SDR analogue of the
verified `stopscan` / startup-recovery behavior.

Proposed UART surface (**not implemented yet**; extends the existing
`FGCAP`/`FGSCAN` naming style, task IDs, progress, error codes, timeouts,
cancel-ack, drop counters and firmware version):

```
Flipper → ESP32                 purpose
  fgcap                         capability query (adds SDR:1 LTE_RX:0/1 flags)
  fgradio status                current radio mode/state
  fgradio mode wifi|sdr|lte_rx  exclusive mode switch
  fgsdr config -freq -rate -fft -avg -gain
  fgsdr spectrum | power | snapshot
  fglte scan | monitor | selftest
  fgradio stop | reset | selftest

ESP32 → Flipper (examples)
  FGCAP CHIP:ESP32S2 SDR:1 LTE_RX:0
  FGRADIO MODE:SDR STATE:READY
  FGSDR CONFIG FREQ:2437 RATE:16 FFT:256
  FGSDR POWER MEAN:-42.5 PEAK:-31.2
  FGSDR SPECTRUM SEQ:12 BINS:128 DATA:...
  FGRADIO DONE STATUS:OK
```

`LTE_RX:0` until Phase 3 proves decode on S2; the Flipper enables/disables menu
entries from advertised capabilities, never from assumptions. Parameters
(freq/rate/FFT/gain) must be validated against ranges the ESP32 reports
(`LIMITS?`-style), because S2 tuning outside ~1850–2650 MHz does not lock.

Initial SDR parameter defaults (proposed, subject to Phase 1 measurement):
center 2437 MHz, rate 16 MS/s, FFT 256 (128/512 options), averaging 1/4/8/16,
gain auto/manual, display 2–5 FPS, snapshot 1024 complex samples to start,
save-to-SD on/off.

## 5. Phases and acceptance gates

### Phase 0 — Baseline and restore path (offline; in progress)

- Record chip/flash/PSRAM, IDF/Arduino versions, UART config, current firmware
  build flags → `experiments/sdr_integration/baseline.md`.
- Confirm known-good Marauder restore images and checksums
  (`tmp/esp_flasher/marauder_restore_stage/`).
- Check upstream licenses and build compatibility (done: §1–2).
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
- Gate: 30-minute spectrum/waterfall run with no crash, **zero UART overflow at
  normal load**, cancellable tasks, no sustained heap leak, SD artifacts
  reproducible offline in Python.

### Phase 3 — Passive LTE broadcast detection on S2 (feasibility first)

Port incrementally from NoModem's `cell_scan` as *reference*, not copy-paste:
raw IQ → PSS detection → SSS/PCI → PBCH/MIB → SIB1.

Hard feasibility math: S2 bursts are ≤12,284 samples ≈ **0.768 ms at 16 MS/s**,
while LTE PSS/SSS recur every **5 ms**. A single burst cannot be assumed to
contain a sync signal. Phase 3 must first measure whether repeated, timed
multi-burst capture can reliably catch PSS/SSS on S2 (single core, 320 KB SRAM).
If only PSS/SSS detection is achievable, that is still a valuable LTE signal
identifier; MIB/SIB1 decode is a stretch goal. Consider an S3 board **only** if
S2 capture/compute is proven insufficient — not before.

- Gate: synthetic-signal selftest passes on-device; then retained passive scans
  with PCI/frequency/SNR records; crystal-offset estimate reported. All
  receive-only.

### Phase 4 — Unified firmware / mode switching

Start with **separate firmwares** (Marauder vs SDR) — switching means reflashing.
Then evaluate, in order: dual-app partitions (4 MB flash is tight) → single
unified firmware (best UX, highest RF/memory/driver conflict risk). Research
Arduino-ESP32 vs ESP-IDF coexistence before attempting the unified build; the
validated Marauder path is Arduino-based while ESP-SDR is ESP-IDF-based.

- Gate: 100 consecutive Wi-Fi↔SDR mode switches with full Wi-Fi regression
  (Survey/Walk/Owned Link smoke) after each return to Wi-Fi, and a logged
  `radio_state` restore event per switch.

### Phase 5 — Autonomous radio survey (last)

Only after manual SDR modes are stable: extend the agent action space to
`a = (mode, center_freq, dwell)` with observations
`{P(f), SNR, occupancy, signal type, uncertainty}`, maximizing expected
information gain per unit time **including switch cost**:
`a* = argmax E[ΔI(a)] / (T(a) + T_switch(a))`.
This connects to `agent_belief.c`, `channel_scheduler.c`, `auto_policy.c`.
The validated Wi-Fi Auto Agent and Walk Survey policy stay frozen until then;
SDR actions enter the registry as new `auto_eligible` candidates only after
their own reliability evidence exists.

## 6. Overall acceptance metrics (targets, not results)

- 30-minute spectrum display without crash.
- Zero UART overflow under normal SDR load.
- Every task cancellable with cancel-ack.
- No sustained memory leak (heap counters in health records, as in Walk).
- SD artifacts reproducible offline (Python).
- Wi-Fi regression passes after any mode switch.

## 7. Current status (2026-12-19)

Done offline:

- Upstream facts verified and recorded (§2); `esp-sdr` cloned to `C:/fg/esp-sdr`
  with `esp-dsp` submodule; NoModem checkout present at `C:/fg/NoModem`.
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
- **ESP-SDR `esp32s2` firmware built successfully offline** (2026-12-19):
  `C:/fg/esp-sdr/build-s2/esp_sdr.bin` (644,416 B) + bootloader + partition
  table, checksummed in `experiments/sdr_integration/build_notes.md`. Required
  `--no-configdep` to dodge a Windows `esp-idf-configdep` permission race under
  parallel ninja. Phase 1 offline build gate met; on-device validation still
  needs the board connected, recovered, and flashing approval.
- Feature branch `feature/sdr-lte-integration` created.

Blocked / pending:

- **Hardware not connected.** No flashing or on-device validation until the
  board is attached; the ESP32 also still needs the manual `BOOT`/`RESET`
  recovery documented in `experiments/uart_stress/attempt_2026-12-10.md`.
- Flashing any experimental image requires explicit user approval (AGENTS.md).
- Phase 2 baud-bridge decision awaits Phase 1 measurements.