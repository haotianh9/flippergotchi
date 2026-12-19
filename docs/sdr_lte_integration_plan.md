# SDR / LTE integration plan — receive-only sensing, then authorized transmit

Status: **Phase 1 PASSED on hardware; Phase 2 bridge surface PASSED on hardware;
Phase 2 Flipper UI/action integration implemented and FAP-built, not yet hardware-soaked**
(started 2026-12-19).
Development branch: `feature/sdr-lte-integration`.

This plan extends FlipperGotchi from a Wi-Fi protocol-layer tool into a portable
**physical-layer radio sensing platform**, using the existing official ESP32-S2
Wi-Fi board. It follows the same evidence discipline as the Walk Survey milestone:
every phase has an acceptance gate, raw captures stay under ignored paths, and no
claim is made before a retained run proves it.

**Progression: receive-only first, then authorized transmission.** Phases 0–4
build a passive sensing foundation (SDR spectrum + LTE broadcast). Transmission is
added only afterwards (Phase 5) and only where it is legal and authorized — the
existing **Wi-Fi/Marauder** transmit path on owned networks. Cellular transmit is
**not** a portable-device capability; it is a separate, gated shielded-lab research
track (§5.1). See §1 for the boundary.

Canonical companions:

- [`current_hardware_bandwidth_constraints.md`](current_hardware_bandwidth_constraints.md) — UART/SD retention limits this plan must respect
- [`flippergotchi_architecture.md`](flippergotchi_architecture.md) — service ownership; new services are added there when they exist
- [`walk_survey.md`](walk_survey.md) — the current autonomous-agent milestone, which stays untouched until SDR manual modes are stable
- [`radio_state_restore_acceptance.md`](radio_state_restore_acceptance.md) — the stop/disconnect/crash recovery contract that mode switching must extend

## 1. Safety and licensing boundary (receive-first, then authorized transmit)

The platform is built **receive-only first**; transmit is added later and only
where it is legal and authorized. Three distinct transmit realities:

- **SDR sensing is passive — ESP-SDR has no transmit path.** ESP-SDR taps the
  ESP32 Wi-Fi RX path; it cannot emit arbitrary waveforms. Spectrum, waterfall,
  power and IQ-snapshot modes never transmit. There is no "SDR TX" to enable.
- **Wi-Fi transmit is the legitimate transmit path (Phase 5).** The existing
  Marauder Wi-Fi actions (deauth / beacon / probe, etc.) already transmit and stay
  available under the owned-network / authorization gates. Phase 5 coordinates
  SDR sensing with these authorized Wi-Fi actions. It does **not** add arbitrary
  RF replay, jamming, or any transmit outside the authorized mission scope.
- **Cellular on the portable FIELD device stays receive-only.** In the field, LTE
  work is limited to broadcast signals (PSS/SSS/MIB/SIB1) that every phone reads
  before attaching. No SIM, no network registration, no user-content interception,
  and no cellular transmit in the field. Check local rules before field scans.
- **Cellular transmit = authorized shielded-LAB research track (§5.1).** In a
  contained, authorized lab, full transmit research is in scope (Wi-Fi and cellular
  testbed). The containment — shielded enclosure, test SIMs / your own test UEs, no
  live-network bridge, no targeting of real subscribers — is what makes it legal
  and harmless, not a limitation on the research. It is a bench setup, never the
  portable field configuration. We do not build a field IMSI catcher, jammer, or
  third-party content interceptor.
- **Licenses.** ESP-SDR is `GPL-3.0-or-later`; NoModem is `AGPL-3.0`. Upstream
  sources are **read-only git submodules** (`vendor/esp-sdr`, `vendor/NoModem`),
  pinned and never edited in place; update by fetching upstream and moving the pin
  (§2.1). Any code we derive from them must carry the compatible license and be
  disclosed before release; our Flipper-side bridge/services are written
  independently against the documented wire protocol where possible. The capture
  *mechanism* itself is not copyrighted (only ESP-SDR's code is), per upstream's
  license note.
- **No automatic flashing.** Per `AGENTS.md`, flashing ESP-SDR or any new ESP32
  image happens only on explicit user request, and only after the known-good
  Marauder restore path is confirmed (Phase 0).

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

LTE band reachability on our S2 board (downlink, from the measured range above):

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
gain auto/manual, display 2–5 FPS, snapshot **≥2048 complex samples** (Phase 1
found the S2 USB-console holds payloads under 2048 samples until the next write),
save-to-SD on/off.

## 5. Phases and acceptance gates

**Receive-only foundation: Phases 0–4. Authorized transmission: Phase 5.
Autonomy: Phase 6. Cellular TX: gated lab track §5.1 only.**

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

**Status (2026-12-19): bridge surface and Flipper SDR menu wiring implemented;
hardware UI soak gate not yet met.** The ESP32-S2 overlay
(`fgsdr config/spectrum/power/snapshot`, `fgradio status/reset`, `fgcap`) and the
Flipper-side `sdr_session` service exist; the host client
`tools/flipper_sdr_bridge.py` passed all seven commands over native USB CDC, including
a CRC-clean 2048-sample snapshot. Snapshot uses the upstream IQ8 binary DATA path
because a hand-rolled hex path was not byte-exact on the S2 ROM CDC console. Boot-log
noise and a stray `OK` from gain application were fixed and covered by offline tests.
Full report: `experiments/sdr_integration/phase2_validation_2026-12-19_141506/report.md`.

A new receive-only **SDR** outer mode now exposes `Spectrum`, `Power`, and `IQ Snapshot`
actions. The SDR worker probes `FGCAP ... SDR:1`, applies a 2437 MHz / 16 MS/s /
256-bin / avg 4 / auto-gain configuration through `sdr_session`, maps the existing
channel parameter to 2.4 GHz channels 1–14, and sends the selected command through
the 115200-baud Flipper ↔ ESP32 UART link. The Flipper FAP builds cleanly
(Target 7, API 87.1). Still pending: on-device Flipper UI validation, the 115200-baud
UART soak, and the 30-minute acceptance gate above.

A 3-cycle tool-mechanics dry run of `tools/flipper_sdr_uart_soak.py` passed over
ESP32-S2 **native USB CDC** (COM11, 115200 baud): 3/3 cycles, 3/3 snapshot CRCs,
0 errors. This is explicitly **not** the Flipper UART acceptance gate; the note
in `experiments/sdr_integration/phase2_soak_dryrun_2026-12-19_153347/soak.json`
records that distinction.

**Hardware acceptance checklist (run when the Flipper is connected):**

1. Confirm ports. Both the Flipper control/host CDC pair and ESP32-S2 native USB
   CDC should be visible; the dry run only had COM11 (ESP32-S2).
2. Install the newly built FAP on the Flipper with `ufbt launch` from
   `firmware/flipper_app`, or build explicitly with
   `ufbt build APPID=flippergotchi UFBT_APP_DIR=<repo>/firmware/flipper_app`.
3. Launch FlipperGotchi and open the new **SDR** outer mode. Frame synthetic
   presses as `press` → `short` → `release`; a bare `short` is discarded by the
   GUI. The app should log `FGCAP ... SDR:1` from the startup probe.
4. Run **SDR Spectrum**, **SDR Power**, and **SDR IQ Snapshot** once each. The
   status line must not show `SDR bridge unavailable`; the start-debug log must
   contain `rx: FGSDR ...` replies and `FGRADIO DONE STATUS:OK`.
5. For the true 115200-baud Flipper ↔ ESP32 soak, repeat the SDR actions for
   30 minutes (or at least 10 cycles per action) while capturing the live stream
   and device health. The PC-side `flipper_sdr_uart_soak.py` writes `fg*` directly
   to a serial port, so it cannot drive the Flipper UART path by itself unless a
   host-command passthrough is added later; use the on-device actions as the real
   gate, and keep the USB CDC soak as tool validation only.
6. Gate: no crash, no sustained heap growth, no UART overflow, snapshot CRCs OK,
   and SD artifacts that replay offline. Write a sanitized report under
   `experiments/sdr_integration/` and link it from this section.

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

### Phase 5 — Authorized Wi-Fi transmit integration (the transmission milestone)

Transmission enters the portable platform here, **after** the receive-only
foundation (Phases 0–4) is stable. The transmit path is the existing Marauder
Wi-Fi driver — not ESP-SDR (which cannot transmit) and not cellular.

- **Sense-then-act, within authorization.** Combine SDR spectrum/occupancy sensing
  with the existing authorized Wi-Fi actions (e.g. observe channel energy, then
  run an owned-network audit action). Every transmit action stays behind the
  existing mission/authorization gates (`Owned Link`, authorization-gated
  Protocol Lab); no transmit is auto-eligible without its own readiness evidence.
- **Reuse, don't reinvent.** Transmit uses the existing `action_registry` /
  `auto_policy` / `radio_state` restore contract. A mode switch to Wi-Fi TX must
  stop the SDR task, release the RF lease and restore state exactly like Phase 4.
- **Hard limits.** No arbitrary-waveform replay, no jamming, no deauth outside the
  owned/authorized network, no cellular transmit. TX is bounded, cancellable
  (cancel-ack), logged, and rate-limited so the 2048-byte RX queue never saturates.
- Gate: a retained sense→act run on an **owned** network with authorization
  recorded, zero UART overflow, clean cancel/stop, and full Wi-Fi + SDR regression
  after returning to receive-only. TX actions gain `auto_eligible` only after
  their own reliability evidence (same discipline as Walk Survey).

### Phase 6 — Autonomous radio survey (last)

Only after manual SDR modes **and** the authorized transmit path are stable:
extend the agent action space to `a = (mode, center_freq, dwell)` with observations
`{P(f), SNR, occupancy, signal type, uncertainty}`, maximizing expected
information gain per unit time **including switch cost**:
`a* = argmax E[ΔI(a)] / (T(a) + T_switch(a))`.
This connects to `agent_belief.c`, `channel_scheduler.c`, `auto_policy.c`.
The validated Wi-Fi Auto Agent and Walk Survey policy stay frozen until then;
SDR actions enter the registry as new `auto_eligible` candidates only after
their own reliability evidence exists. Any autonomous transmit stays within the
Phase 5 authorization gates — the default autonomous survey is receive-only.

### 5.1 Lab transmission research track (authorized, shielded — full TX)

A **bench research track**, separate from the portable field device. In an
authorized, shielded lab, full transmit research is in scope — this is standard RF
testbed work (the same context NoModem upstream targets). The containment below is
what makes it legal and harmless; it is a prerequisite, not a cap on the research:

- **Shielded enclosure / RF box** — nothing radiates into real spectrum.
- **Test SIMs and your own test UEs** — a closed test network, no real subscribers.
- **No bridge to live networks** and no targeting of third-party devices/users.
- **Explicit authorization** for the bands and experiments run in that lab.

Inside that contained lab, transmit research is full-scope: Wi-Fi TX (deauth /
beacon / probe / custom frames) and cellular TX (an LTE eNB/UE testbed via NoModem),
because it affects only your own shielded test network. Running your **own test
eNB** against your **own test UEs** is legitimate testbed research — it is not
impersonating a real operator's base station to deceive real subscribers.

**Hardware capability — honest map of "all available capability":**

| Capability | ESP32-S2 (current board) | ESP32-S3 (lab board) |
| --- | --- | --- |
| ESP-SDR raw IQ / spectrum | **RX only** — no TX path exists | RX only (same mechanism) |
| Wi-Fi TX (Marauder) | **yes** — the real TX capability | yes |
| Cellular TX (NoModem modem/eNB) | **no** — NoModem is S3-only | **yes**, in the shielded lab |
| Passive LTE broadcast RX | yes (Phase 3) | yes |

So: **ESP-SDR cannot be made to transmit on any chip** (it is a receiver); the
portable S2 board's full TX capability is Wi-Fi. Cellular TX research uses an **S3
board in the shielded enclosure** — it is not a port to the portable S2 field device.

The portable field device stays: Wi-Fi TX under owned-network authorization,
cellular receive-only. The lab track is a separate bench setup, never the Flipper
field configuration.

## 6. Overall acceptance metrics (targets, not results)

- 30-minute spectrum display without crash.
- Zero UART overflow under normal SDR load.
- Every task cancellable with cancel-ack.
- No sustained memory leak (heap counters in health records, as in Walk).
- SD artifacts reproducible offline (Python).
- Wi-Fi regression passes after any mode switch.

Transmit-phase (Phase 5) gates, in addition:

- Transmit only within the recorded owned-network / authorization scope; no TX
  outside it, no cellular TX, no arbitrary replay/jamming.
- Sense→act run retained with authorization logged; clean stop/cancel restores
  receive-only state; Wi-Fi **and** SDR regression pass afterwards.
- TX actions are not `auto_eligible` until their own reliability evidence exists.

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
- Phase 2 bridge commands are validated over USB CDC and Flipper SDR menu/action
  wiring is implemented/FAP-built; the 115200-baud Flipper UART path and an
  on-device UI soak still need validation. All DSP stays on the ESP32.
- Rollback to Marauder remains `tmp/esp_flasher/marauder_restore_stage/`.
