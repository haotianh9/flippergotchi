# SDR / LTE integration plan — receive-only sensing, then authorized transmit

Status: **Phase 1 PASSED on hardware; Phase 2 PASSED on hardware**
(bridge surface + Flipper UI/actions + 30-run 115200-baud UART acceptance; started 2026-12-19).
This was repeated start/stop acceptance, not a continuous 30-minute soak.
Next milestone: **independent S2/S3 RF characterization and S3 bring-up**, followed by
S3-first single-image Radio OS feasibility (§8.10–8.12). Both boards are available and the
operator reports that S3 can be connected to Flipper. S3 electrical/transport bring-up and
calibrated RF characterization are not yet verified. Common SDK and coexistence remain open.
Development branch: `master` (feature history merged in `41b7ec0`).

This plan extends FlipperGotchi from a Wi-Fi protocol-layer tool into a portable
**physical-layer radio sensing platform**. ESP32-S2 is the validated reference board;
ESP32-S3 is the primary integration target. It follows the same evidence discipline as the Walk Survey milestone:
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
  mechanism is discussed by upstream; this does not establish a license exemption for a
  combined work. The root `MITNC-1.0` license was added on master. Do not assume compatibility
  with GPL/AGPL or that submodules settle distribution obligations; review before release.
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

## 4. Target architecture

Flipper = decision, display, logging. ESP32 = capture and DSP. The three radio
modules **share the RF hardware and are mutually exclusive** — never concurrent:

> Scope note: the mode-based description below is the delivered **Phase 2**
> control surface. The long-term target is the task-based **Radio OS** in §8;
> user-visible mode switching is not the final architecture.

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

### Phase 4 — Unified firmware / mode switching

> **Superseded as a final UX by §8.** Cold reboot and dual-partition switching
> remain useful *measurement baselines* for RF restore and binary-size questions,
> but the delivered architecture must not require the user to switch modes or
> reboot. See §8.3 for the decision.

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
- Phase 2 is complete: bridge commands, Flipper SDR menu/actions, and the
  115200-baud Flipper UART soak all passed on hardware. Optional follow-up:
  explicit 30-minute continuous waterfall and a direct heap trend sample.
  All DSP stays on the ESP32.
- Rollback to Marauder remains `tmp/esp_flasher/marauder_restore_stage/`.
- **Next milestone: §8.12 independent S2/S3 RF baselines and S3 bring-up.** The
  operator has both boards and can connect S3 to Flipper. Common SDK, combined
  memory and no-reboot coexistence remain unverified. R0 offline evidence is in §8.11.

## 8. Unified Radio OS direction (2026-12-20 decision)

This section records the revised long-term architecture. It supersedes the idea
that the user should select a Wi-Fi / SDR / LTE *mode*. The target is one unified
software system where Wi-Fi, SDR, and LTE are **services** submitting tasks to a
shared radio resource kernel.

**Positioning: FlipperGotchi Radio OS, not multi-mode radio firmware.**

Hardware decision (2026-12-20): use S3 as the primary unified-image development target and
keep S2 as a stable reference/rollback and comparative measurement platform. Do not duplicate
the entire integration effort on S2. Both boards undergo independent receive-side RF and
transport characterization before attributing any difference to unified firmware.

- No reflashing to change function.
- No user-visible radio-mode switch.
- No reboot as the intended final switching mechanism.
- One Flipper App, one control protocol, one task model, one data model.
- Software tasks may be concurrent; physical RF reception at different
  frequencies is still constrained by one shared radio path.

### 8.1 Why the hard part is radio ownership, not compilation

Marauder and ESP-SDR/NoModem reach the same physical hardware through different
paths: Marauder through the public ESP Wi-Fi API and a partially closed
Wi-Fi/PHY driver; ESP-SDR through undocumented PHY/debug interfaces that hand
the ADC receive path to the CPU. Restoring a frequency after an SDR burst is not
enough — PLL, mixer, AGC, ADC routing, SRAM, clocks, and interrupts may all have
changed. A Wi-Fi driver that believes it is still on channel 6 (2437 MHz) while
the SDR has tuned to 2140 MHz cannot be assumed to recover correctly from
`esp_wifi_stop()` → SDR → `esp_wifi_start()`.

The same radio is also time-shared between Wi-Fi and Bluetooth on ESP32-S3;
there is no guarantee of continuous simultaneous reception at 2437 MHz and
2140 MHz on one radio. Software concurrency is the target; physical
simultaneity is not.

### 8.2 Memory and SDK constraints

- ESP-SDR on S2 requires a fixed **48 KiB** internal SRAM capture region. This
  is a hardware-engineer constraint, not a `malloc()` choice; PSRAM cannot
  replace it. The region must be planned at link time to avoid overwriting
  Wi-Fi buffers or FreeRTOS task stacks.
- NoModem's `radio_guard.ld` reserves roughly **192 KiB** across fixed RX/TX
  regions on S3. Static `.bss`, `.data`, IRAM, and task stacks must be budgeted
  with linker maps, `idf.py size`, and runtime heap statistics.
- Arduino ESP32 Core 4.0.0 maps to ESP-IDF 5.5; NoModem currently pins
  ESP-IDF 6.1.1. On this machine the installed Arduino core is 2.0.11 (IDF
  4.4.5, no CMake component support) and the latest available 3.3.9 declares
  `idf: ">=5.3,<6.1"`. A minimal IDF 6.1.1 project containing that manifest
  fails configure with `no versions of idf match >=5.3,<6.1`, so **Arduino as
  an IDF component is not viable with the pinned upstreams**. ESP-IDF 6.1.1
  is the preferred base; migrate Marauder's high-level functions onto public
  ESP-IDF APIs incrementally. Evidence:
  [`r0_common_sdk_feasibility_2026-12-20.md`](../experiments/sdr_integration/r0_common_sdk_feasibility_2026-12-20.md).

### 8.3 Implementation options and decision

| Option | Description | Status in this plan |
|---|---|---|
| A — single firmware, hot task switching | One image; Radio Resource Kernel arbitrates tasks without reboot | **Final target** |
| B — single firmware, reboot to switch radio stack | Save target mode, reboot, initialize only that backend | Measurement baseline only; not final UX |
| C — dual app partitions selected by Flipper | Marauder and SDR/LTE images coexist; bootloader selects next image | Measurement baseline only; 4 MB flash may be tight |

Reboot/dual-partition experiments are still useful to isolate RF restore,
binary-size, and reserved-SRAM questions. They are **not** the delivered
architecture and must not become a user-facing mode switch.

### 8.4 Radio OS architecture

| Layer | Responsibility |
|---|---|
| Application layer | Wi-Fi, SDR, LTE feature services |
| Radio Resource Kernel | Task scheduling, RF arbitration, memory management, timing, event bus, shared DSP, lab RF safety |
| Radio HAL | Chip-specific RF and fixed-memory control; one HAL, no duplicate driver interfaces |
| Control plane | Flipper UART, task parameters, session lifecycle, telemetry, diagnostics, recovery |

Kernel modules:

| Module | Role |
|---|---|
| Task Scheduler | Queue and prioritize radio tasks |
| RF Arbiter | Decide which service owns the RF path and for how long |
| Memory Manager | Fixed sample regions, shared buffers, heap/IRAM budget |
| Timing Manager | Protocol timing and real-time deadlines |
| Event Bus | Share observations across services |
| Signal Processing | Shared FFT, filters, power, spectrum, IQ analysis |
| Lab RF Safety | Transmit permission, band/power limits, fault stop, disconnect handling |

Shared observation model: center frequency, sample rate, timestamp, gain, signal
quality, protocol type, measurement uncertainty, and capture coverage. Spectrum
analysis and LTE broadcast detection should reuse one valid IQ capture where
possible. Wi-Fi hardware-decoded packets may enter the same model, but must
**not** be assumed synchronous with raw IQ until explicitly validated.

### 8.5 Functional scope

Wi-Fi/Bluetooth: preserve the existing Marauder/FlipperGotchi observation, CSI,
RSSI, link, and owned-network experiment APIs. Keep UART compatibility so prior
experiments and offline analysis remain valid.

SDR:

| Function | RX | TX |
|---|---|---|
| Raw IQ snapshot / spectrum / waterfall / power / sweep / signal analysis | yes | — |
| CW, dual-tone, AM/FM, BPSK/QPSK, OFDM, predefined IQ replay, loopback | planned | planned, lab-gated |

TX items are *planned experiments*, not NoModem-verified capabilities. Each must
be validated with a reference instrument in a shielded or cabled setup.

LTE priorities: P0 cell scanner, PSS/SSS, MIB/SIB, signal quality; P1 SoftSIM,
authorized attach, authentication/security, IP/DNS/UDP/TCP, connection quality;
P2 long connection, 20 MHz; P3 more bands. Reuse NoModem's 10 MHz lab link before
extending it.

### 8.6 Flipper control plane

Flipper moves from *mode selection* to *task submission*. UI states: running,
waiting for resource, paused, completed, failed. Show RF utilization and capture
coverage, not just task status; "running" means the software task exists, not
that it owns the RF path at that instant.

| Control category | Purpose |
|---|---|
| Capability | Chip, firmware version, available services |
| Configuration | Task parameters and limits |
| Session | Create, start, end with unique session ID |
| Status | Progress, errors, current state |
| Data | Spectrum, IQ summary, protocol results |
| Diagnostics | Memory, CPU, UART, reset reason |
| Recovery | Stop task, release resource, return to safe idle |

Every command needs an explicit accept/reject response. Keep 115200 baud as the
first-version control transport; send processed data over UART and keep bulk IQ
export on ESP32 USB for laboratory work.

### 8.7 Radio OS roadmap (R0–R8)

| Stage | Goal | Gate | Current status (2026-12-20) |
|---|---|---|---|
| R0 | Independent RF baselines (§8.12) and common firmware foundation: SDK, dependencies, build system, memory layout | Reproducible standalone S2/S3 baselines; common SDK and S3 memory budget justified | Partial — S2 and S3 standalone ESP-SDR builds pass offline; SDK/size/memory inventory and Arduino-component decision recorded; RF comparison and common-SDK build open |
| R1 | ESP32-S3 bring-up with Flipper UART, power, reset, capability query (start in parallel with R0) | Flipper controls S3 stably | Board available and connectable per operator; not yet accepted |
| R2 | Unified Radio HAL | One RF ownership interface; no duplicate driver paths | Not accepted; future work |
| R3 | Radio Resource Kernel | Task queue, RF arbitration, timing, fault recovery | Not accepted; future work |
| R4 | Shared DSP pipeline | Shared IQ buffer, FFT, filter, power, spectrum | Not accepted; future work |
| R5 | Wi-Fi/SDR coexistence | S3 unified image matches independently measured baselines within declared tolerances, no routine restart | Not accepted; future work |
| R6 | LTE service integration | NoModem RX + authorized lab TX under Flipper control | Not accepted; future work |
| R7 | Single-image task switching | 100 switches without reboot or reflash; results match cold start | Not accepted; future work |
| R8 | Autonomous Radio Agent / multi-radio option | Scheduler optimizes tasks under RF/memory/CPU/timing constraints; add independent RF paths only if single radio is insufficient | Not accepted; future work |

R0–R3 are the feasibility gates. Start R1 electrical/transport bring-up and independent RF
characterization in parallel with offline SDK work. Prove a minimal S3 same-image Wi-Fi/RX-SDR
resource lifecycle before expanding services or designing the full scheduler. If a common SDK,
fixed memory layout or RF recovery cannot be made to work, pause later feature expansion rather
than accumulating code that cannot be integrated.

### 8.8 Validation matrix

| Experiment | Gate |
|---|---|
| Firmware build | S2/S3 target configurations reproducible |
| Memory integrity | Fixed sample regions do not overlap; no memory corruption |
| Task switching | 100 cycles, no crash, results match cold start |
| Wi-Fi regression | Existing observation/link tests pass after coexistence |
| Standalone RF baselines | Paired S2/S3 observations, valid reference source, quantified uncertainty and declared coverage; separate direct USB and Flipper paths |
| SDR RX | Known signal frequency and power trend correct; unified S3 agrees with its own standalone baseline within declared tolerance |
| SDR TX | Not applicable to receive-only ESP-SDR; separate authorized lab hardware requires independent review and acceptance |
| LTE attach | Repeated registration on authorized test base station |
| LTE data | DNS, UDP, TCP verified |
| UART stress | No overflow at normal telemetry load |
| Endurance | 60 minutes continuous, no abnormal restart |
| RF shutdown | Stop, timeout, and UART disconnect all disable TX |
| Recovery | Induced fault returns to controllable safe state |

Record firmware commit, SDK version, chip, reset reason, minimum heap, largest
contiguous block, RF mode, and UART error counters for every run.

### 8.9 Core research questions

1. **Radio virtualization** — how multiple services share one physical RF path
   without hidden driver state conflicts.
2. **Cross-protocol signal processing** — how spectrum, detection, and protocol
   decode reuse one observation instead of recapturing.
3. **Real-time resource scheduling** — how to decide which tasks can coexist
   under CPU, memory, sampling, and timing constraints.

The autonomous scheduler becomes a constrained optimization problem:

```text
maximize  E[ Σ_j w_j · U_j ]
subject to RF ownership, memory, CPU, and timing feasibility
```

Strict-timing tasks must pass a feasibility check before any reward-based
decision; they are not merely high-weight candidates.

### 8.10 Immediate work order — S3-first

1. **Hardware and transport (R1, in parallel):** identify both boards, validate S3 power,
   pinout and Flipper UART/USB communication; retain existing S2 images and checksums.
2. **RF characterization (R0, §8.12):** measure each board independently with pinned standalone
   software and common reference signals. Separate native USB from Flipper path effects.
3. **Common SDK and static memory (R0, in parallel):** evaluate the recorded toolchains,
   independently reproduce S3 Wi-Fi and receive-only SDR builds, choose a common SDK using
   actual build results, and inspect linker maps and memory headroom. Keep the S3 receive-only
   protocol/reference baseline independent; it is not required for the first Wi-Fi/SDR image.
4. **Minimal S3 single image:** verify normal Wi-Fi observation and RX-only SDR tasks against
   standalone S3 baselines. Measure resource restoration and functional regression before
   expanding the HAL/resource kernel. No reflash or reboot as normal task execution.
5. **Service and control integration:** only after the feasibility gates, expand existing
   supported services, common observations and Flipper task control; receive-only protocol
   integration and resource-aware autonomous research remain later work.

The offline SDK, reserved-region and binary-size inventory is in §8.11 and in
[`experiments/sdr_integration/r0_s3_memory_baseline_2026-12-20.md`](../experiments/sdr_integration/r0_s3_memory_baseline_2026-12-20.md).
The SDK question in item 3 is resolved as a **decision**: Arduino-as-IDF-component is not viable
with IDF 6.1.1; see [`r0_common_sdk_feasibility_2026-12-20.md`](../experiments/sdr_integration/r0_common_sdk_feasibility_2026-12-20.md)
and the public-API migration path in §8.2. Combined build, migration implementation and
coexistence experiments remain open. This work order is a plan, not completed experimental
evidence. The board attached on 2026-12-20 failed USB enumeration (`VID_0000:PID_0003`,
configuration descriptor error), so hardware item 1 is still blocked on a working connection.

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
stacks inside that margin or relocate them. Full per-image figures and hashes
are in the R0 evidence report linked in §8.10.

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
  query remain unverified. NoModem's console uses USB-Serial-JTAG, not the CH343 UART0 bridge.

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
