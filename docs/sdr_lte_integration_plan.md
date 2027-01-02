# FlipperGotchi Radio OS — development roadmap

**Baseline (2026-12-31):** Public repository `haotianh9/flippergotchi` with resynchronized [`v1.0.0-alpha.1`](https://github.com/haotianh9/flippergotchi/releases/tag/v1.0.0-alpha.1) (`635c5d65`, Pre-Release ID `505750016`, M26 `unified-rc1-2` + scoped `public_release` FAP) and `hardware/s3_backpack/` on `master` (`016a1a4`). Active integration on `develop` (`88de856`, `6/6` CI GREEN) passed `v1.0.0-alpha.2` bench qualification (`2 × 60 min` fresh-boot passive/mixed soaks, 1-hour segmented Observatory + UI soak, live `rx_only` + rollback, and `COM5` FAP sync; [2026-12-31 report](../experiments/sdr_integration/alpha2_candidate_endurance_observatory_qual_2026-12-31.md)). See the [M26 report](../experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md) for the `alpha.1` baseline.

Live multi-branch RC6 Git history cleanup and remote Actions/cache/release purging completed on `2026-12-31` (`0` effective leaks across live history); remaining physical/field gates and outside-Git RC6/RC7 owner actions are tracked in the [release checklist](first_public_release.md). Ongoing work proceeds on `develop` under [the post-release plan in section 9](#9-post-release-development-plan). Sections 1–8 preserve the original S2/S3 research phases, design decisions, and R0–R10 evidence. The [validation matrix](flippergotchi_validation_matrix.md) records accepted results.

| Research stage | Current evidence and remaining question |
| --- | --- |
| R0–R1 | S2 reference and S3 CH343/Flipper bring-up measured; native USB data path, additional RF characterization open |
| R2–R5 | Single S3 runtime, resource kernel, DSP, observations and standard Wi-Fi/BLE integration tested |
| R6–R7 | LTE/NR PSS, SSS and PBCH/MIB verified on synthetic signals; real broadcast decode open |
| R8 | M26 strict passive and mixed 60-minute workloads passed; qualify later changes and new services separately |
| R9 | RR/EDF/UCB implemented and pilot tested; portable Walk Survey and scientific policy comparison open |
| R10 | Conditional external hardware and authorized advanced laboratory research |

The target is one shared runtime with automatic resource arbitration, explicit bounded authorization for supported communication tasks, and passive autonomous observation. Flipper controls the instrument and retains portable observations. ESP32 performs capture and time-critical processing. The host handles heavier decoding, analysis and visualization. Keep raw research data in local ignored archives. Reuse existing [power](low_power_radio_tx.md), [transport](current_hardware_bandwidth_constraints.md), [recovery](radio_state_restore_acceptance.md) and [evidence](evidence_policy.md) contracts.

## 1. Safety and licensing boundary (receive-first, then authorized transmit)

- **Field:** ordinary Wi-Fi/BLE operation within the existing authorization boundary; SDR and cellular observation of broadcast/reference signals only. No cellular transmission, third-party user-content interception or collection of subscriber identifiers. Walk Survey remains strictly passive and its evidence contract is unchanged.
- **Lab:** supported standard communication and controlled RF measurement experiments require explicit authorization, owned test devices, matching test credentials, contained/cabled RF setup, verified isolation, and no connection to live subscriber networks. One lab image may contain RX and TX services, but capability is not permission. Boot, reset, controller loss and faults must not authorize emission. The historical r9-3 auto-arm behavior is private development evidence, not an accepted public boot policy; all future release candidates must pass the low-power TX contract. The transmitter remains disarmed until an approved bounded test session; independent instrument verification and a physical stop are required. No arbitrary replay, jamming, impersonation of public networks or targeting third parties. See §5.1 and §8.5.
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

### 2.1 Upstream submodules — optional, pinned and read-only

ESP-SDR and NoModem, together with the ninth peer reference `vendor/newmodem` (nrwave), are pinned under `vendor/` on the same terms as the original six other projects. The [vendor guide](../vendor/README.md) owns optional checkout/update practice; [third-party notices](../THIRD_PARTY_NOTICES.md) own exact pins and attribution. These are developer references, not required public-alpha build dependencies. They are **read-only**: never edit a file in place. Initialize only needed references and update a pin after review:

```bash
# one-time after clone
git submodule update --init --recursive vendor/esp-sdr vendor/NoModem vendor/newmodem

# fetch a reference without automatically advancing its pin
git -C vendor/newmodem fetch origin
# after reviewing the upstream revision and its license:
# git -C vendor/newmodem checkout --detach <reviewed-sha>
# git add vendor/newmodem THIRD_PARTY_NOTICES.md
# git commit -m "chore(vendor): update reviewed nrwave reference pin"
```

To pin a specific reviewed commit instead of the tip:
`git -C vendor/esp-sdr checkout <sha>` then `git add vendor/esp-sdr`.
Current pins: `esp-sdr` `3ab3b65` (+ `esp-dsp` `a53a075`), `NoModem` `c47d28d`, `newmodem` `68d3b53`. The last is a reference checkout, not a linked Rust component.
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
| Standard Wi-Fi | Existing reference, authorized operation | Public-IDF low-power scan, owned STA and local data exchange; optional SoftAP and ESP-NOW |
| Standard BLE | S2 lacks native BLE | S3 low-power advertising and connected GATT central/peripheral; separately qualify supported roles and PHY |
| ESP-SDR I/Q and spectrum | RX-only bridge validated; calibrated performance open | CH343 UART bring-up + E16/E17 done; native-USB ring `SPEC` & Flipper bridge open |
| SDR lab TX | Not validated | M21 short S3 engineering trials; retain contained experimental research, independent power/spectral/containment validation required before any lab preview |
| LTE / NR broadcast RX | S2 decoder not validated | NoModem / nrwave upstream prototypes; local integration open |
| LTE / NR lab UE | Not validated / not a target | Upstream prototypes with limited supported configurations; gated local acceptance pending |

Qualify each transmit service for its hardware, containment, authorized use and operating conditions before admitting it.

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
| Services | Common lifecycle, capability and result contracts with protocol-specific internals. The kernel manages service initialization and RF ownership. |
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
| Wi-Fi | Public-IDF observation, statistics, CSI/RSSI and ordinary low-power owned-link communication against Marauder | Qualified SoftAP/local links and ESP-NOW optional; preserve old evidence and API compatibility |
| BLE | S3 standard low-power broadcasting and prioritized GATT connection roles, as qualified | Additional supported BLE modes, coexistence, latency and resource accounting (S3) |
| SDR RX | existing spectrum, power, bounded IQ; then waterfall/sweep/quality metrics | shared observations, gap-aware capture, calibrated measurements |
| SDR lab | Preserve M21 experimental evidence, simulation and approved reference-signal research | Contained, independently power/spectrum-verified measurements only; no unrestricted public waveform interface or arbitrary RF replay |
| LTE UE | offline PSS/SSS, PBCH/MIB/SIB and recorded/synthetic broadcast validation | contained authorized NoModem-compatible terminal communication, then broader supported bandwidth and endurance; no public network attach |
| 5G NR UE | offline nrwave, FFI proof, supported broadcast acquisition/decoding | contained authorized prototype link/data and later mobility validation |
| Navigation / digital voice | architecture/algorithm study | independent appropriate front ends (GNSS; narrowband FM/M17), later decision |
| External lab/reference | independent Wi-Fi source, qualified receive instrument and approved test system | ChipCell interop research only after compatible interfaces are independently established |

The lab version is one runtime with supported standard receive/transmit service capabilities, subject to §1. The field configuration does not expose cellular TX. No automatic authorization, live network bridging or arbitrary waveform transmission. NoModem RX/TX on S3 is an upstream prototype, not a locally verified new function. Newmodem's security gaps and tested scope must be respected (see §8.13).

### 8.6 Flipper control plane

Extend, rather than replace, the working `fgcap`, `fgsdr` and `fgradio` surfaces via compatibility adapters. The task-based interface must support capability/configuration, submit/accept/reject, task list/status, cancellation with acknowledged terminal state, resource status, observation stream, diagnostics, recovery and emergency stop. Use versioned task/session/boot identities and sequence counters to handle duplicates, stale responses, partial frames, reconnect and cancellation races. A lost response must not be treated as success. Do not replay a transmit session after reset.

Keep UART 115200 baud as the tested initial transport (8N1 nominal 11,520 B/s; less after framing). Preserve the 2048-byte Flipper RX queue constraints. Budget aggregate actual bytes including hex/framing, commands, headers and storage overhead; reserve control/stop capacity, use backpressure and bounded telemetry. Prefer processed spectra/power and event-driven summaries. Finite IQ transfer stays chunked and CRC-checked; continuous high-rate IQ is not a Flipper feature. Host USB capture is a separate measured transport, not evidence that the portable link sustains the same rate.

UI: keep the existing action catalog and familiar navigation, but submit tasks rather than requiring users to change a global RF mode. Task list, instruments, sessions, experiments, diagnostics and saved observations are views of one runtime. Show waiting vs actual acquisition, RF ownership, coverage, errors, calibration state and TX disarmed/authorized status. The existing S2 bridge's legacy mode control remains compatibility-only.

### 8.7 Radio OS roadmap (R0–R10)

The status column records the 2026-12-25/26 campaign. M26 has since completed both strict 60-minute workloads. The current release and post-release gates are separate from this historical record.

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
| R8 | Full multi-service validation, original R7 no-reboot gate, regression/endurance | One image, all admitted services, >=100 cross-service lifecycle trials and >=60 min endurance; retained failures; R5–R7 | **Partial (202 transitions + `1,200`-frame & `820`-frame waterfalls + 43/43 `BLEObs` + 27/27 9-action loop; 60-min soak open):** [M22 report](../experiments/sdr_integration/r9_4_p0_ram_ota_and_ab_stats_2026-12-26.md) (`unified-r9-4`, `608.57 s`, `15` cycles, `0 B` delta, `11/12` checks — **`heap_int_min=59,960 B`**, `+33,716 B` vs `r9-2` `26,244 B`, `40 B` shy of `60,000 B` floor). |
| R9 | Autonomous multi-protocol passive radio sensing | Offline replay, preregistered matched A/B with reliable data, resource-feasible actions; R8 | **Partial: on-device RR/EDF/UCB implemented and benchmarked (`N=5` blocks); multi-site scientific acceptance open.** [M22 `N=5` A/B (`EDF` `1.0` vs `RR` `6.0` misses `p=0.0625`, `UCB` `92.8%` med duty)](../experiments/sdr_integration/r9_4_p0_ram_ota_and_ab_stats_2026-12-26.md); [12-run silicon benchmark and UCB correction](../experiments/sdr_integration/r9_sim_vs_silicon_ab_2026-12-26.md); [R9-2 regression](../experiments/sdr_integration/r9_2_e2e_mib_and_r8_soak_2026-12-26.md). |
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
| Wi-Fi/BLE | Supported ordinary observation, CSI and owned-link tests vs reference; low-power standard TX and connected BLE qualification under [TX contract](low_power_radio_tx.md); existing action/log schema and Walk Survey regression |
| SDR | Known-source signal presence, spectral position, relative power and gain trend; report uncertainty/calibration; compare unified S3 to standalone S3, not S2 alone |
| LTE and NR | Offline vectors and broadcast decode, supported configuration and timing report; separate approved contained laboratory communication tests for each supported configuration |
| Concurrent requests | At least 100 ordinary cross-service lifecycle trials without unplanned restart/reflash; accepted tasks obey deadlines, incompatible work waits or is rejected; data coverage reported |
| Endurance / transport | >=60 min representative workload, >=30 min spectrum soak, zero UART overflow at declared normal load, bounded queues, CRC-valid snapshots and reproducible export |
| Safe stop / recovery | Cancel, timeout, controller disconnect and induced fault; independent verification of RF shutdown for lab hardware; remain disarmed after faults |
| Scientific acceptance | Firmware hash, board/config/transport/reference, timing, sample validity, raw-evidence location and failures; sanitized manifests and uncertainty; matched repeats (see §8.12) |

Use existing host tests, documentation checks and CI, then add fake-HAL tests, C/Rust interface smoke tests, deterministic event replay, resource lease and cancellation invariants, DSP fixture tests and explicit hardware-only acceptance. CI build success is not on-air or RF evidence. Keep actual hardware runs manual/approved.

### 8.9 Core research questions

1. **Radio virtualization:** Which hardware/driver resource transitions can be safely abstracted without reset, and which combinations are physically infeasible?
2. **Cross-protocol DSP:** When can multiple analyzers share one valid observation, and what measurable CPU/RF cost does this save?
3. **Resource-constrained modem:** What is the actual per-core, fixed SRAM and timing cost of the LTE/NR prototype under the same runtime?
4. **Autonomous radio sensing:** Given partially observed RF activity and bounded sampling, what scheduling policy produces more reliable new information per unit time?

For task a = (instrument, frequency, bandwidth, dwell, configuration), estimate expected information gain divided by observation plus overhead time over the feasible task set. Observation model y_m = H_m(x) + noise distinguishes measurement modality from latent RF environment. Hard resource/authorization rules precede utility optimization. Keep ordinary autonomous survey receive-only; existing separately authorized Wi-Fi workflows remain separate from this research policy. Reuse agent_belief, channel_scheduler and auto_policy concepts only after manual service acceptance. Compare against fixed sweep and existing Wi-Fi baselines at matched observation/time/energy budget, using held-out data, capture coverage and the existing multi-location A/B discipline. Use matched repeat trials across multiple locations to evaluate policy performance.

Metrics: valid capture coverage = valid acquired time / measured requested observation time; integration ratio = Q_unified / Q_standalone for a matched metric where a ratio is meaningful (use differences for dB or signed quantities); deadline misses, restoration failures, latency/jitter, task completion, queue/heap/stack trends, UART drops, valid observation accuracy, energy and information gain per unit time. Report unavailable values explicitly and retain failures and uncertainty.

<a name="810-immediate-work-order--s3-first"></a>

### 8.10 Initial S3 work order (historical)

This section records the pre-R2 work order. M26 supersedes the earlier immediate priorities; section 9 sets post-release work.

Four parallel work packages (no hardware flashing without explicit approval):
- **WP1 Hardware/R1:** address recorded S3 enumeration problem, identify exact board and console path, validate power/wiring/restore and Flipper transport (E01–E04). The upstream NoModem README now documents a USB-UART console alternative; this is a lead to evaluate, not a fix proved on this board.
- **WP2 RF/R0:** run E05/E11 common known source, E18/E19 valid-sample and compute timing, E21 endurance after bring-up, using existing E01–E25 campaign and analyzer. Freeze matched standalone S3 reference metrics for E24; E25 calibrated measurements are a later tier, not a prerequisite for offline work.
- **WP3 Foundation/R2:** choose qualified IDF dependencies, prepare license-compatible integration, offline minimal common image and linker budget, then prove ordinary Wi-Fi/RX-SDR resource lifecycle on S3. Begin with required control server, two adapters, memory guard and diagnostics, not the entire future kernel.
- **WP4 Protocol research/R6–R7:** study pinned NoModem interfaces and nrwave library, compare supported standards and memory/time budgets, run offline reference-vector and Rust/C stub-radio tests. Do not import a second ESP runtime or enable a new transmitter before prerequisite gates.

After R2 acceptance build R3/R4, then migrate R5 functions incrementally. Do not block the minimal Wi-Fi/SDR feasibility study on ChipCell, BirriaSDR purchase, full LTE/NR implementation, or professional calibration equipment. Review license and board limitations before making release claims. Preserve existing standalone firmware and S2 hardware as controls.

Sections 8.11–8.13 retain the earlier evidence, reference-measurement design and source inventory. The current status table and section 9 govern remaining work.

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
  identifying ESP32-S3 QFN56 rev v0.2, 16 MB flash, 8 MB PSRAM, dual-core 240 MHz, factory base MAC
  `<redacted-s3-mac>` and running standalone ESP-SDR (`S3SDR 6 burst 16380` at 1 Mbaud UART) plus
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
| RF1 — ordinary Wi-Fi RX | On the same owned AP and common legal 2.4 GHz channels, compare RSSI distributions, received reference-frame count and completeness, packet/CSI availability where supported; repeat at controlled signal levels/geometry | Matched traffic and reference counts; report relative RSSI |
| RF2 — SDR frequency response | Verify a known received signal, frequency error, reproducible detected frequency range, effective bandwidth/passband and unsupported settings; distinguish center/DC artifact from real signal | Compare against a known reference, not command range or ambient energy. Full range requires an appropriate contained/calibrated reference setup |
| RF3 — SDR signal quality | Measure relative noise floor, SNR, gain repeatability, linearity/compression, clipping and usable dynamic range; absolute sensitivity only with calibrated input levels and defined detection criterion | Report raw codes/relative units when uncalibrated; record gain mode and measurement bandwidth. Do not compare raw FFT magnitudes from unmatched settings |
| RF4 — capture and timing | Supported sample rates/widths, burst length, acquisition duration, inter-burst gap, valid-sample throughput, capture duty cycle, missing/corrupt data, frequency/timing stability and heap trend | Distinguish ADC rate, usable samples, wall-clock capture coverage and export throughput; do not assume continuous sampling or infer precise gaps without valid timestamps |
| RF5 — Flipper transport | Repeat common RF1–RF4 observables at compatible settings via Flipper; compare checksums, UART/USB errors, end-to-end delay, coverage and bounded continuous-session behavior | Validate each board/backend independently; report transport/firmware/power confounds. Existing S2 30-run acceptance is not an S3 result |
| RF6 — compare and freeze | Summarize paired results, variability, uncertainty, board-specific limits and retained baseline IDs; preregister equivalence tolerances for later unified S3 regression | Report paired results and uncertainty; use relative measurements when calibration is unavailable |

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
The RF0–RF6 tests and the later 100-transition and endurance tests have separate acceptance criteria.


### 8.13 Upstream project roles, provenance and lab/reference architecture (2026-12-23)

These are reviewed upstream capabilities and proposed integration roles, not hardware results on FlipperGotchi. Keep read-only vendor pins unchanged by this planning revision; any new direct dependency needs a reviewed pin, license inventory, reproducible build and acceptance tests. The nine selected developer references are pinned peers, including newmodem/nrwave; other study and independent-equipment projects remain linked references rather than additional submodules.

| Project / source | Verified upstream role and limitation | FlipperGotchi decision |
| --- | --- | --- |
| [ESP-SDR](https://github.com/ESPARGOS/esp-sdr/tree/3ab3b65bb62f2d9427ee33c2c3b627427e729294) | GPL-3.0-or-later, RX-only debug capture, board-specific frequency coverage and snapshot/stream limits | Existing reference, candidate RX HAL adapter; preserve S2 evidence |
| [NoModem](https://github.com/jonathanmuller/NoModem/tree/961c3ac1c07193c6ed492eb3cc1704ffa9005651) | AGPL-3.0, LTE UE on S3, primarily 10 MHz FDD with experimental 20 MHz; author reports 24/24 lab tests, short links and small MTU | R6 protocol/service reference; current repository pin remains c47d28d; no base-station functionality inferred |
| [newmodem / nrwave](https://github.com/HeroesLament/newmodem/tree/68d3b533c653906fca58b8353e505f27dad5e092) | MIT OR Apache-2.0; independent Rust implementation referencing hardware knowledge, not NoModem code. Author reports limited 5 MHz TDD NR link and mobility experiments. See [feature/evidence table](https://github.com/HeroesLament/newmodem/blob/68d3b533c653906fca58b8353e505f27dad5e092/ARE_WE_5G_YET.md): sequence-number and concealed-identity gaps; encryption/conformance not established for all paths | R7 peer developer reference at `vendor/newmodem` (pin `68d3b53`); host library and narrow C ABI research only after feasibility. Prototype security and conformance remain research tasks |
| [ChipCell](https://github.com/whstudio123/ChipCell/tree/7e934e4a6901b243a9d4ccabe1f371c827599d0b) | GPL-3.0, independent ESP32-S31 single-user LTE base-station prototype; reported 5 MHz TDD unlike current NoModem UE FDD path. [Interop note](https://github.com/whstudio123/ChipCell/blob/7e934e4a6901b243a9d4ccabe1f371c827599d0b/docs/interop.md) explicitly unverified. Default image can emit on power-up | R10 independent authorized lab research/reference only; not an R6 dependency and not a Flipper field service. Do not power/flash an emitting configuration outside approved containment |
| [BirriaSDR](https://github.com/luigifcruz/BirriaSDR/tree/3b227724d7a8ea9f447248b45ce8c586f818ed5f) | MIT, supported MT7961/MT7972 USB Wi-Fi dongles repurposed as RX-only SDR; reports up to 80 MS/s complex, 14-bit IQ, uncalibrated gain/sensitivity | Optional independent host reference receiver and streaming/error-model study. Not an ESP32 or Flipper driver; check actual band overlap and calibration. Professional measurement still needed for absolute power |
| [ESP32 Space Observatory](https://github.com/Keven-Crick/esp32-space-observatory/tree/98ee134872ca3ba3571f590fac893993c30dae36) | GPLv3, ESP-SDR-based receive-only capture, host LTE/NR broadcast decoding, timed snapshots, band panoramas, orbital association and optional Flipper receive observations. C6 Starlink DTC evidence over the US; S3 BLE and snapshot tests, live satellite/cell decode open | Independent local reference and synthetic-data benchmark for section 9; retain its own license and use a separate checkout, with no new mandatory dependency or firmware swap in the final product |
| [GNSS-SDR](https://github.com/gnss-sdr/gnss-sdr) | GPL-3.0-or-later, modular source/conditioning/acquisition/tracking/observables/PVT pipeline | DSP interface and parameter-estimation reference; GNSS requires suitable RF front end, not the verified S3/Birria frequency ranges |
| [OpenRTX](https://github.com/OpenRTX/OpenRTX/tree/d7ad4963cd03dc594f0cdffae9b222f07b575018) | GPL-3.0, portable radio firmware, platform abstraction, FM/M17 and audio pipeline | Embedded modularity reference; optional independent narrowband radio later, not evidence S3 can implement its RF bands |
| [OpenTitan](https://github.com/lowRISC/opentitan) | Apache-2.0, open silicon root of trust, RTL and secure boot/key management | Security architecture study; use appropriate existing MCU security facilities and protect test credentials; no assumption OpenTitan is a drop-in SIM |
| [Marauder](https://github.com/justcallmekoko/ESP32Marauder) / owned fork | Existing validated Wi-Fi baseline; separate Arduino runtime | R5 behavioral/API reference; incremental compatible public-IDF service migration, not concatenating firmware images |

Reference setup: keep S2 and the existing router for independent Wi-Fi measurements, S3 as device under test, Flipper as controller, and PC/Python/GNU Radio as analysis host. Add BirriaSDR or another suitable reference receiver only if useful in the measured band. Calibrated source/power/frequency instrumentation and independently verified isolation are prerequisites for absolute claims and approved transmit qualification. Use a compatible authorized reference system for LTE/NR protocol validation rather than assuming ChipCell interoperability. The R10 test equipment may be physically independent; the S3 terminal still uses one image and one runtime.

Licensing gate (updated 2026-12-25): owner confirmed §8.13 licensing is tracked separately and does not block R6/R7 engineering progress. The eight then-existing read-only `vendor/` submodules remained untouched (newmodem was added later as a ninth peer reference), and all new FlipperGotchi R6/R7 firmware and analysis files (`components/cell_abi/`, `components/cell_pss/`, `components/nr_sync/`, `analysis/lte_pss_vectors.py`, `analysis/cell_nr_vectors.py`) are clean-room `LicenseRef-MITNC-1.0`. Combined binary redistribution of GPL/AGPL upstream code still requires separate license compatibility review before any external release; do not modify root `LICENSE` in this revision.

The original upstream inventory was reviewed on 2026-12-23; the Space Observatory entry was reviewed on 2026-12-28. Use [third-party notices](../THIRD_PARTY_NOTICES.md) and [RC7](mitnc_permissions_and_clearance_pack.md) for the actual per-file provenance and distribution decisions.


## 9. Post-release development plan

### 9.1 Release order and development workflow

Start from the actual rights-cleared first public release. The version labels below are proposed milestones; release only the functions that pass their tests. Keep the existing hardware for the first six stages.

| Stage | Deliverable | Proposed milestone |
| --- | --- | --- |
| 1 | Maintain alpha, complete standard communications | alpha.2 |
| 2 | Reliable one-start portable Walk Survey | alpha.2 |
| 3 | Shared IQ capture, transport and spectrum pipeline | alpha.3 |
| 4 | Live LTE/NR public broadcast reception and decoding | alpha.3–alpha.4 |
| 5 | Local Radio Observatory, including Flipper Sub-GHz observations | alpha.4 |
| 6 | Autonomous cross-protocol observation and scientific comparison | beta.1 |
| 7 | Conditional hardware extensions and advanced laboratory research | later |

After `v1.0.0-alpha.1`, `develop` branched from the release tag on `master`. Keep `master` for validated releases (`016a1a4`), `develop` for integration (`88de856`), and short-lived `feature/*` branches for individual changes. Use the existing six-job CI, the common [AGENTS.md](../AGENTS.md), and [.agents/skills/](../.agents/skills) on all branches. Merge after relevant tests pass and preserve exact release tags. All remote branches on `haotianh9/flippergotchi` are public: keep private captures, credentials, unresolved third-party material, and private agent state in protected local archives. Live multi-branch Git history cleanup and remote purge completed on `2026-12-31` (`0` effective leaks); outside-Git credential rotation confirmation, GitHub Support unreachable-object purge, and [RC7](mitnc_permissions_and_clearance_pack.md) G1/G2/FAP-G4 rights clearance tracked in [first_public_release.md](first_public_release.md) and [publication_privacy.md](publication_privacy.md) remain active governance requirements before `master` promotion. Retain the MITNC license on rights-cleared original material and use independent reference tools under their own terms.

Keep four evidence states in reports: implemented, synthetic/offline tested, hardware tested, and qualified for the supported release scope. A successful service start is distinct from a successful data exchange. An unavailable instrument or peer is a recorded constraint and does not prevent work on unrelated capabilities.

### 9.2 Stage 1 — Maintain the release and complete standard communications

Use the first release and M26 measurements as the regression baseline. Work in the existing `radio_hal`, `radio_kernel`, `wifi_rx`, `ble_rx`, `safety` and Flipper lab-control services.

| Work | Next action | Acceptance |
| --- | --- | --- |
| User-reported bugs | Reproduce against exact release identity; add a regression before fixing | Reproducer passes; affected behavior and recovery pass |
| Build and installation | Keep pinned SDKs, manifests and checksum validation; exercise install, first measurement, stop, export and rollback | Independent repeatable workflow on the supported board and host |
| Wi-Fi STA and SoftAP | Retain STA data integrity; use an existing compatible computer/phone for real authenticated SoftAP data exchange | Actual received and returned data, errors, clean disconnect and restore; at least 10 recorded attempts per supported mode |
| BLE peripheral and central | Retain server evidence; qualify the central role with a compatible existing peripheral when available | Authenticated read/write/notification and clean stop, integrity and connection outcomes |
| ESP-NOW | Defer real peer qualification until a compatible second device is available | Authorized peer delivery and response, verified data; keep unsupported until tested |
| Transport and recovery | Review radio owner, deadline, cancellation, queue pressure, memory, and host disconnect/reset regressions | Existing RC1-2 bounds retained; new failures reproducible and fixed |

The current nominal Wi-Fi and BLE power policy remains in [low_power_radio_tx.md](low_power_radio_tx.md). All normal receive/communication services share the same runtime. Add a new standard service only when supported by the actual chip, with explicit authorization and bounded operation. Use existing host tests and hardware tools; avoid expanding the feature list simply to fill a release. External RF calibration remains a later optional measurement task for standard communications.

### 9.3 Stage 2 — Portable observation and data integrity

Continue [Walk Survey / Issue 1](walk_survey.md) before relying on its results for policy optimization. M26 stationary mixed-service endurance does not resolve the historical portable UART-loss results.

1. Reproduce the old transport failure using deterministic synthetic payloads and existing UART diagnostics; measure sequence loss, queue occupancy and consumer timing. Check whether loss arises at ESP32 output, Flipper UART, parser, SD write or host export. Reuse the existing tools rather than introducing a second transport stack.
2. Keep the observation path bounded: prioritize event summaries and explicit health records, account for omitted samples, and separate raw snapshots from ordinary logs. Resume interrupted export using the existing framed archive protocol. Test truncated sessions, unavailable/full SD and host disconnects.
3. Run three independent portable sessions of at least 30 minutes on the unified S3 pair. Start once, walk with the device, use real manual MARK events, stop, export and verify completeness offline. No PC tethering is needed for routine survey. Use session-local pseudonyms and keep exact locations private.
4. Save the firmware identity, run duration, sample validity, coverage, queue/drop counters, battery/endurance observations, MARKs and export checksums. Compare with stationary controls. Valid empty observations and transport failures receive distinct labels.

Acceptance: three complete portable runs, no unexplained data loss, valid nonzero counters when signals are present, recorded interruptions/stop reasons, verified export and no unintended reset. Preserve failed attempts. Once the collection path passes, use the existing AB/BA mechanism for the scientific work in stage 6. The release does not wait for policy superiority.

### 9.4 Stage 3 — SDR capture, transport and shared signal processing

Use `firmware/esp32_firmware/unified/components/sdr_rx/`, `dsp/`, `observation/`, `flipper_compat/`, existing `analysis/esp_sdr_iq.py` and host capture clients.

The current adapter supports 16/40/80 MS/s and up to 16,380 complex samples per burst within 1842–2700 MHz. The Flipper snapshot API currently caps the burst at 4,096 samples. At 16 MS/s these are 1.02375 ms and 0.256 ms respectively. The 115200 baud 8N1 path carries at most 11,520 bytes/s before application overhead. A 16,000-point IQ8 snapshot requires 32,000 bytes and at least 2.78 s on that link. These are sample-count and link-rate calculations; effective analog bandwidth, capture gaps and actual latency require measurement.

| Task | Implementation target | Evidence |
| --- | --- | --- |
| Common IQ record | Extend the existing format with sample count/rate, center frequency, gain, quantization/IQ convention, sequence, capture timestamp, clipping, CRC and gap validity | Known synthetic signal round-trip; host and firmware metadata agree |
| Long bounded bursts | Expose full-burst receive capture through a bounded host path using the current capture-session API | Exact sample count/CRC; 100 repeated captures, measured heap and clean restoration |
| Independent transport paths | Keep Flipper UART for control/summary. Evaluate the S3 native USB path if the actual board exposes it; otherwise use the validated direct CH343 UART path exclusively when the Flipper connection is disconnected. Avoid simultaneous competing UART0 drivers. | Measured goodput, gaps, retry/drop counters and transport ownership; no inferred streaming capacity from link speed |
| Spectrum/panorama | Reuse shared FFT/PSD, windows, power scaling and gain metadata. Stitch frequency segments on a common axis, preserve gaps and noise-floor estimates. | Known signals, repeated frequencies, consistent relative power; compare standalone and unified S3 at matched settings |
| Clock and artifact study | Measure local oscillator error, IQ sign, clipping, gain dependence, board spurs and repeatability with controlled owned references and receive-only public broadcasts | Measured frequency error and variance, documented corrections, artifact/empty-signal controls |

The upstream observatory reports roughly 1 ms snapshots every 36 ms on C6 and every 77 ms on its tested S3. Use these as comparative results, not requirements for the current CH343-equipped board. Record valid acquired time divided by requested observation time; the radio and transport are burst-limited. Store compact observation summaries on Flipper and raw snapshots on the host. A continuous raw stream becomes a separate capability only after measured bandwidth, memory and recovery tests.

Start with host decoding on files and synthetic inputs. Move computation onto S3 only after profiling demonstrates a clear latency, energy or transfer benefit. Keep the existing fixed SRAM dump-bank guard and 60,000 B internal heap floor; avoid moving time-critical DMA buffers into PSRAM without hardware validation.

### 9.5 Stage 4 — Actual LTE/NR broadcast reception

The M20 synthetic OFDM tests decoded LTE and NR MIB on S3, while indoor LTE/NR sweeps yielded zero detections in nine tested channels per protocol. The priority is to close the RF-to-decode evidence gap with the existing receive-only services. See [R9-2 report](../experiments/sdr_integration/r9_2_e2e_mib_and_r8_soak_2026-12-26.md).

Use the current `cell_abi`, `cell_pss`, `nr_sync` and vector-test files. Run an independent Space Observatory checkout at [98ee134](https://github.com/Keven-Crick/esp32-space-observatory/tree/98ee134872ca3ba3571f590fac893993c30dae36) first with its [synthetic samples](https://github.com/Keven-Crick/esp32-space-observatory/blob/98ee134872ca3ba3571f590fac893993c30dae36/samples/README.md). It uses GPLv3, and its firmware extends ESP-SDR. Keep the reference implementation and recordings separate. Compare observable results and design independent interfaces from public specifications; apply the actual distribution review before publishing any reused material.

| Order | Work | Acceptance |
| --- | --- | --- |
| C1 | Decode synthetic LTE/NR broadcast fixtures offline; add noise, frequency/time offset, bandwidth and incorrect/empty fixtures | Known PCI/MIB values and CRC; record detection probability and false positives over a declared input range |
| C2 | Receive actual public LTE synchronization/broadcast signals using the present S3 and antenna | Repeatable PSS/SSS, CRC-valid MIB and consistent cell ID/frame observations on separate captures |
| C3 | Improve gap-aware frequency/timing acquisition, repeated broadcast observations and host-side decoding | Matched comparison with current blind snapshots using equal observation time and recorded gaps |
| C4 | Extend public LTE system-information decode, then NR MIB and SIB1 | CRC-valid data and consistent public broadcast fields; qualify each supported bandwidth/numerology separately |
| C5 | Integrate the accepted RX decoder into shared observations and Flipper summary views | End-to-end capture/decode/export, validity and timing metadata, no degradation of accepted Wi-Fi/BLE restoration |

For the first local experiments select documented European downlink allocations within the current tuning range, starting with LTE Band 1 or Band 7. Band 3 overlaps only part of the current S3 LO range. Determine actual carrier/bandwidth availability from reception and suitable public reference data; a frequency allocation alone does not establish a detectable cell. A 16 MS/s snapshot can cover one LTE subframe in time, subject to the valid sample count, but supported bandwidth also depends on the analog path and sampling margin. Use host-side frequency correction and timing analysis before embedded optimization. Record temperature, sample rate, board/antenna and frequency-error evidence; do not copy the other project's measured 30 ppm S3 value as our board's correction.

Restrict this stage to permitted broadcast and synchronization observations. Retain public technical fields and aggregate reception quality; keep local cell observations and time/location combinations private. No subscriber traffic, identifiers, network attachment or cellular transmission is needed for these experiments.

### 9.6 Stage 5 — Radio Observatory and Flipper Sub-GHz

Build the observatory as another consumer of the same observation records. It should work with files/synthetic data, direct S3 capture, and portable Flipper session exports. Use the existing host analysis tree rather than duplicating the DSP library.

| Module | First version |
| --- | --- |
| Local viewer | Loopback-only web or desktop view with time-series, spectrum/waterfall, Wi-Fi/BLE aggregates and reception status; explicit distinction between replay/synthetic and live measurements |
| Broadcast observations | Display decoded public system information and quality/CRC flags from stage 4, with UTC timestamps and acquisition gaps |
| Flipper Sub-GHz | Add bounded receive-only relative-level observations through supported Flipper APIs; evaluate the built-in CC1101 on an owned reference signal before long ambient scans. Keep the existing Flipper UART controller and independent Sub-GHz resource ownership coherent. |
| Orbital context | Compute predicted satellite passes from dated public orbital elements and host UTC time, with an independent test fixture and expiry handling |
| Space reception study | Compare measured signals with appropriate locally available broadcast allocations, Doppler trends and pass geometry. Keep candidate and confirmed associations distinct. Require repeated valid decodes and independent checks before attributing a signal to a satellite. |

The reference observatory demonstrated Starlink Direct to Cell at 1992.5 MHz in the US on C6. Its S3 indoor test received BLE but did not decode satellites or terrestrial cells; European presets are synthetic-validated. Verify local service and broadcast frequency availability before attempting the space reception stage. Begin with ground-cell reception and an offline orbital display. Use only the present antenna/board for initial attempts and retain empty/failed observations. The Flipper add-on in the reference repository was tested on a simulated device; actual CC1101 sensitivity and timing need local evidence.

Acceptance for the first observatory milestone: reproducible local display of retained sessions, real received observations with valid metadata, matched capture/decoder results, no external data sharing by default, and accurate synthetic/replay/measurement labels. Satellite confirmation is an independent research gate; a working viewer, frequency peak or predicted pass does not establish a received satellite. Keep station location and raw data local.

### 9.7 Stage 6 — Autonomous cross-protocol observation and scientific comparison

Integrate accepted measurement tasks into the existing resource kernel and policy framework. Reuse `analysis/radio_os_scheduler.py`, `analysis/replay_scheduler.py`, [optimization specification](../AUTONOMOUS_AGENT_OPTIMIZATION.md), and the [Walk Survey experiment](walk_survey.md).

Parameterize each candidate receive-only observation task as $a = (m, f, B, \tau)$ — modality/instrument $m$, center frequency $f$, effective bandwidth $B$, and dwell duration $\tau$ — with measured resource cost and coverage. Over the feasible receive-only task set $\mathcal{A}_{\text{feas}}$, evaluate policies against the constrained expected information-rate objective

$$J(a) = \frac{\mathbb{E}[\Delta I(a)]}{T_{\text{obs}}(a) + T_{\text{switch}}(a)}$$

subject to hard RF-ownership, deadline, memory, and authorization constraints (hard constraints precede utility optimization). Compare fixed sweep / round robin, EDF and the existing UCB policy before adding more advanced methods. Keep automatic observation receive-only; manual communication tasks use their separate explicit authorization.

1. Record decision inputs, available actions, selection reason, timing, outcome and missing observations in the common schema. The same trace should replay deterministically offline.
2. Measure task cost and measurement quality from accepted stage 2–5 data. Model a missed or invalid observation separately from a valid quiet band. Compare policies on identical replay inputs before on-device tests.
3. Predeclare discovery, repeated-measurement coverage, valid decoded broadcast count, deadline misses, resource overhead, energy/battery and loss metrics. Normalize by wall time and valid observation time. Use fixed protocol-specific weights or report each metric separately; avoid scoring changes after seeing results.
4. Run paired, randomized trials at matched wall-clock budgets with comparable transport reliability. Preserve the existing at least three locations and at least three trials per arm/location acceptance minimum; use five or more where feasible and report paired uncertainty. Hold out sites or sessions when choosing policy parameters. Keep failures in denominators and report unequal loss as a confounder.
5. Promote a policy only when the preregistered improvement criteria and resource/deadline limits pass on held-out evidence. Keep RR/manual as reproducible baselines. Extend battery-powered one-start operation after the portable and observation tests pass.

Use the common software/hardware qualification gates: exact artifact hashes, at least 100 valid cross-service transitions, separate >=3,600 s passive and representative mixed workloads after relevant executable/configuration changes, >=60,000 B internal heap, verified restoration and accounted transport loss. The earlier N=5 scheduler blocks are a pilot; retain them and test their conclusions using new matched data. Scientific superiority remains a separate result from release engineering.

### 9.8 Stage 7 — Conditional extensions and long-term maintenance

The core plan uses the existing S3, S2 reference and Flipper. Reconsider additional hardware after the preceding tests identify a specific constraint.

| Extension | Trigger for starting |
| --- | --- |
| ESP32-C6 or another compatible board | A measured antenna/front-end or peer-communication constraint that the existing boards cannot resolve. Compare the same observation protocol across boards. |
| External antenna/receiver or calibrated RF equipment | A stated sensitivity, frequency range, independent power or isolation question requiring that equipment. Select the equipment after documenting the gap. |
| Extended standard Wi-Fi/BLE/ESP-NOW capabilities | Documented native hardware support, real compatible peer, actual data exchange and resource budget |
| Advanced SDR/cellular laboratory research (R10) | Separate authorized equipment, sufficient RF isolation, physical verification and rights review. Prioritize simulation and receive-side work while these prerequisites are unavailable. |
| GNSS, narrowband digital voice, other bands | Suitable independent front end and demonstrated need; separate hardware and acceptance decision |

Keep releases small and maintain the existing core. Update the bilingual README, Quickstart, validation matrix and affected learning lessons with actual results after each milestone. The [learning track](../learning/README.md) should connect RF sampling, IQ/FFT, frequency synchronization, public broadcast decoding, orbital predictions and autonomous measurement to the actual experiments. Place new code in existing firmware, tools and analysis owners; introduce a new module only when its responsibility and interface are clear.

### 9.9 First-round post-release task order

Execute these eight priorities in order, running independent host/offline tasks in parallel while keeping `master` clean and integrating work through `develop`:

| Priority | Stage / Track | Target | Deliverable and next action | Exit check |
| ---: | --- | --- | --- | --- |
| 1 | Release / CI | `develop` setup | Create `develop` from `v1.0.0-alpha.1`, verify 6-job CI on `develop`, and retain the released `alpha.1` binary pair for rollback | `develop` CI 6/6 green; rollback bundle checksums verified |
| 2 | Governance (`RC6`/`RC7`) | **CLOSED (`2027-01-01`)** | Live multi-branch history rewrite and remote purge completed `2026-12-31` (`0` effective leaks); owner publication sign-off closed outside-Git RC6 and RC7 G1/G2/FAP-G4 items on `2027-01-01` ([publication_privacy.md](publication_privacy.md), [RC7 pack](mitnc_permissions_and_clearance_pack.md)) | **Closed** — no open governance blockers |
| 3 | Stage 1 — Standard comms | `alpha.2` | Triage `alpha.1` bug reports; run real authenticated SoftAP (`LabAP`) and non-Win32 BLE Central (`GattCli`) peer exchanges | Reproducers + `>=10` recorded attempts per newly supported mode with CRC integrity and clean restore |
| 4 | Stage 2 — Walk Survey | `alpha.2` | Reproduce the historical portable UART-loss condition deterministically, bound SD/export resilience, and execute `3 × 30 min` independent manual-MARK Walk Survey runs | `3` complete portable runs, zero unexplained drops, verified export checksums, zero unintended resets |
| 5 | Stages 3–4 — Reference baseline | `alpha.3` | Run [ESP32 Space Observatory `98ee134`](https://github.com/Keven-Crick/esp32-space-observatory/tree/98ee134872ca3ba3571f590fac893993c30dae36) in a separate gitignored checkout (GPLv3 preserved) on its synthetic fixtures and document format compatibility with `analysis/lte_pss_vectors.py` and `analysis/cell_nr_vectors.py` | Independent synthetic decode comparison recorded; zero GPL code copied into MITNC files |
| 6 | Stage 3 — 16k IQ & DSP | `alpha.3` | Implement common IQ metadata and bounded `16,380`-sample host capture over CH343 `1 Mbaud` (or native USB if exposed); measure real goodput and capture duty cycle | `100` repeated CRC-checked captures, measured heap `>=60,000 B`, clean RF restoration |
| 7 | Stage 4 — Live LTE/NR RX | `alpha.3–alpha.4` | Run the first passive European Band 1 / Band 7 LTE broadcast captures on the existing S3, measure board-specific LO frequency error, and close the RF-to-MIB/SIB1 gap | Repeatable live PSS/SSS and CRC-valid MIB decodes with recorded board LO error and gap metadata |
| 8 | Stage 5 & docs sync | `alpha.4` & ongoing | Build the loopback-only local Radio Observatory viewer, evaluate bounded Flipper Sub-GHz CC1101 RX on an owned reference signal, and sync `learning/` lessons, validation matrix, and bilingual `README.md` after each milestone | Reproducible local viewer (`synthetic`/`replay`/`live` labeled), CC1101 reference log, docs and lessons in sync |

### 9.10 Current `develop` progress (2026-12-31) and remaining physical/field experiments

Software and offline engineering for work packages WP1–WP6, Sprint 3–4 integration, Sprint 6 reliability hardening, and Space Observatory Phase 1 (`SO-01..SO-09`) integrate on `develop` (`88de856`), while `master` tracks resynchronized `v1.0.0-alpha.1` (`635c5d65`) plus `hardware/s3_backpack/` (`016a1a4`). Earlier Stage 1–4 bench checks on `develop` are recorded in [`develop_alpha2_walk_iq_qual_2026-12-28.md`](../experiments/sdr_integration/develop_alpha2_walk_iq_qual_2026-12-28.md). Offline synthetic benchmarks, astrodynamics comparisons, and replays validate implementation correctness and statistical bounds; they do not replace hardware qualification or field experiments.

#### Completed software and offline deliverables on `develop` (WP1–WP6 + Sprint 3 integration)

| Work package | Stage | Integrated modules and evidence | Current evidence tier |
| --- | --- | --- | --- |
| WP1 — S3 IQ batching & gap-aware DSP | Stage 3 | `firmware/esp32_firmware/unified/main/app_main.c`, `iq_transport.{c,h}` (`USDR_CAP` `bursts=1..100`, 256-sample zero-malloc stack streaming, TWDT feeding, abortable TX, unconditional SDR lease release to `IDLE`/`rf_uncertain=0`, dual `UART0` + Native `USB_SERIAL_JTAG`); `tools/s3_iq_capture.py` (100+ burst batching, dynamic timeout scaling, `512 KiB` non-stalling RX buffering, cancel/timeout recovery, `UBAUD 115200` revert); `analysis/sdr_signal_analysis.py` (4 burst modes and `DiscontinuousBurstError` non-stitching guard); [Native USB live qualification](../experiments/sdr_integration/sprint3_native_usb_s3_qual_2026-12-29.md) | Hardware-tested on Native USB (`COM12`, `303A:1001`, CI `52609916952`: `100/100` bursts `3.276 MB` CRC32 PASS at `359.31 KB/s`, `0 B` heap delta, `H4`/`H5` recovery PASS); CH343 `1 Mbaud` H1/H2 pending |
| WP2 — Automated observatory pipeline | Stages 3–4 | `analysis/observatory_pipeline.py` and `tools/auto_radio_observatory.py` (`mock`/`replay`/`live` with lazy `pyserial`, WP3 hardened decoder wired end-to-end with DC/spur notching, 1/2/4-TX SFBC LTE and DMRS-MRC NR PBCH, discontinuous multi-burst consensus, default `10` bursts with adaptive `10 -> 50` escalation on PSS/PCI/SNR hits, physical CFO decomposition separating `apparent_cfo_hz` / `apparent_ppm` from receiver XTAL, carrier center offset, and Doppler, multi-cycle `--cycles`/`--interval-s` atomic `live_status.json` + `observatory_summary.json` checkpoints, and guaranteed `IDLE`/`115200` teardown) | Live-hardware tested on `COM12` (`eu_band1`/`eu_band7`/`ism_24`, `0` failures, `40 MHz` spurs auto-filtered, exact `--source replay` parity) + offline `mock`/`replay` verified |
| WP3 — Cellular decoder stress hardening | Stage 4 | `analysis/cellular_decoder_stress.py`, `tools/run_cellular_stress_suite.py`, and [cellular stress benchmark](../experiments/sdr_integration/cellular_blind_phase_multipath_benchmark_2026-12-29.md) (10 ms/20 ms blind-phase geometry, 1/2/4-TX CRS+SFBC PBCH, EPA/EVA + `20–55` LSB DC + FFT spur notching, discontinuous multi-burst PCI/ppm/MIB consensus with physical CFO decomposition `static_terrestrial` vs `moving_or_leo` validity flags, `0/900` offline + `0/465` live indoor LTE/NR negative-control false alarms) | Offline synthetic + live indoor RF negative-control (`0/465` per RAT) verified; outdoor OTA MIB decode open |
| WP4 — Local Radio Observatory UI & SGP4 sky ephemeris | Stage 5 | `tools/radio_observatory_ui.py`, `tools/observatory_ui_static/`, clean-room `analysis/sky_ephemeris.py`, and [SGP4 validation report](../experiments/sdr_integration/sky_ephemeris_sgp4_validation_2026-12-29.md) (loopback-only `127.0.0.1` default, 100% offline assets, `403` path-traversal rejection, WP3 hardened cellular decode + physical CFO attribution on `/api/session/<id>/cellular`, dynamic `--sessions-dir` rescan, `/api/live/status`, `/api/sessions` query filtering, `Off/2s/5s/15s` auto-refresh, clean-room MITNC near-Earth SGP4 passing 4/4 physics invariants and quantifying `kepler_j2` timing/Doppler errors at `0/24/72 h`) | Live-capture 6-tab UI (`200 OK`, `99` gaps, `403` traversal) + offline `--self-check`/`--validate-sgp4` verified |
| WP5 — Passive Flipper Sub-GHz observation | Stage 5 | `firmware/flipper_app/services/subghz_obs.{h,c}` (strictly passive RX-only CC1101 RSSI/frequency observation, zero TX API calls, guaranteed `idle`/`sleep` restore, compile-gated behind `FLIPPERGOTCHI_ENABLE_SUBGHZ_OBS` off in `public_release`) and `analysis/subghz_passive_obs.py` | ARM cross-compile/symbol audit and offline tests verified; live CC1101 reference calibration open |
| WP6 — Multi-protocol offline replay scheduler | Stage 6 | `analysis/multiprotocol_scheduler.py`, `tools/run_multiprotocol_replay.py`, and [multi-protocol offline replay report](../experiments/sdr_integration/multiprotocol_scheduler_offline_replay_2026-12-29.md) ($a=(m,f,B,\tau)$, 3-state accounting isolating `invalid_data` from `no_signal`, per-modality coverage/step-share and Jain fairness, switching-overhead breakdown, `ucb_fair` constrained scheduler, `uniform_control` root-cause audit + symmetric `uniform_matched_overhead` negative control with 95% CIs crossing `0`, and `HardwareResourceModel.from_calibration_json()` / `--calibration-json` `measured` vs `modeled` provenance hook) | Offline simulated replay verified with live-measured S3 Wi-Fi/BLE/SDR timing calibration (`subghz` modeled); field A/B superiority open |

#### Physical hardware check update (2026-12-29 – 2026-12-31)

- **Sprint 3 Native USB (`303A:1001`, `COM12`) live qualification ([`sprint3_native_usb_s3_qual_2026-12-29.md`](../experiments/sdr_integration/sprint3_native_usb_s3_qual_2026-12-29.md)):** Flashed exact CI `52609916952` (`576a926`) `public_unified` (`Firmware.bin` `1,020,848 B`, SHA-256 `f984be91...`, dual `UART0` + `USB_SERIAL_JTAG`) to `COM12` (`3/3` hashes verified in `9.5 s`). Passed zero-reset port reopen (`boot_id=2937d1cb`), `100/100` bursts (`3,276,000 B`) IEEE CRC32 at `359.31 KB/s` (`9.118 s`, `eta_capture=0.011252`, `0` gaps, `0 B` steady-state heap delta, `DiscontinuousBurstError` guard), `H4` mid-burst `STOP` cancel, `H5` abrupt `COM12` disconnect self-recovery to `IDLE`, live `eu_band1`/`eu_band7`/`ism_24` Observatory sweeps (`0` failures, exact `--source replay` parity), `4×100` indoor Band 1/7 WP3 decodes (`0/465` LTE & `0/465` NR false alarms, honest `no_indoor_decode`), live 6-tab Observatory UI verification (`200 OK` + `403` traversal), live S3 timing calibration in WP6 replay, and `UFAULT_SELFTEST ok=1` (`65/65` leases/cleanups, `heap_int_min=76,872 B`, `1,193.5 s` unbroken boot). Live CH343 `1 Mbaud` (`H1`/`H2`) and Flipper 4-wire bridge reconnect (`H7`) remain open for when the cable is moved to the `UART` jack / 4-wire harness.
- **Sprint 4 live decoupled acquisition, A3/A4/phase, Flipper CC1101 & multi-protocol scheduler qualification ([`sprint4_live_decoupled_cc1101_sched_qual_2026-12-30.md`](../experiments/sdr_integration/sprint4_live_decoupled_cc1101_sched_qual_2026-12-30.md)):** Executed strictly passive RX-only qualification on the same unbroken S3 boot (`boot_id=2937d1cb`, `66,894.8 s` uptime, `644/644` leases/cleanups, `0` faults/overflows/reboots, `heap_int_min=72,112 B`, `0 B` drift, `UFAULT_SELFTEST ok=1`) paired with Flipper Zero (`COM5`, Official `1.4.3` `8622f1a2`). Passed P0 concurrent UI + `async_process` (`PID 56144`) jittered Band 1 stress (`160/160` bursts, `16/16` segments, `0` `tx_write_err`/CRC/HTTP errors, `14/14` bounded `202` async UI cellular jobs `max_concurrent_observed=1`), P1 controlled RF A3 gain sweeps (`2140`/`2437 MHz`), A4 `+2 MHz` LO center-shift external-vs.-spur classification (`-1,999.6`/`-1,982.1 kHz` shifted carriers vs. `-5.000 MHz` stationary spur), `50`-burst fixed-vs.-jittered phase comparison (`mod 20 ms` occupancy `3/10 -> 6/10`, $\chi^2$ `-60.6%`, `high -> moderate`), P1 live `COM5` CC1101 verification (`24/24` stock `subghz rx` fallback + `36/36` `rx_carrier` 4-band RSSI `0.094–0.167 dB` std on 433/435/868 MHz, `86.75/147.90 ms` tune/teardown), and P2 `2 × 30 s` live paired `FixedScan`/`EDF`/`ucb_fair` pilot (`411/411` live steps, `0` faults, `0.00%` misses) with **5/5-measured** hardware calibration in WP6 replay (`uniform_matched_overhead` CIs crossing `0`).
- **`v1.0.0-alpha.2` single-candidate 2×60-min endurance, 1-hour Observatory, and `rx_only` qualification ([`alpha2_candidate_endurance_observatory_qual_2026-12-31.md`](../experiments/sdr_integration/alpha2_candidate_endurance_observatory_qual_2026-12-31.md)):** After earlier Gate 2 endurance soaks exposed an ESP-IDF `v6.1.1` `libpp.a:wDev_IndicateFrame` unsigned memcpy underflow on truncated HT A-MPDU CSI RX descriptors, commit `96f9e14` ([CI run 52984950681](https://github.com/haotianh9/flippergotchi/actions/runs/52984950681), `6/6` GREEN, `17/17` CI `SHA256SUMS.txt`, `all_artifacts_same_commit=true`, `vendor/` uninitialized) added a `wDev_ProcessRxSucData` descriptor bounds guard plus zero-DRAM `RTC_NOINIT` panic/reset telemetry. Exact CI `96f9e14` binaries passed all four live bench gates on `COM12` + `COM5`: fresh-boot 60-min passive (`PASSIVE_60MIN_QUALIFIED` `24/24`, `boot_id=8bbaccaf`, `3,605.791 s`, `1,227` transitions, `3,081/3,081` cmds, `75,104 B` floor, `0 B` drift, `rx_desc_drops=10`), distinct fresh-boot 60-min mixed + live BLE GATT peer (`MIXED_60MIN_QUALIFIED` `28/28`, `boot_id=8e729c50`, `3,611.303 s`, `874` transitions, `121/125` real BLE GATT passes, `2,261/2,261` cmds, `70,304 B` floor, `0 B` drift, `rx_desc_drops=9`), 1-hour segmented Observatory + concurrent UI soak (`boot_id=4977c650`, `3,605.478 s`, `235/235` segments = `2,350` bursts `0` CRC err, `107.45 MiB <= 512 MiB`, `60/60` async UI jobs `0` HTTP err, `119,596 B` floor; `8/2,977` recoverable USB-JTAG aborts; host Windows `os.replace()` retry widened), live `rx_only` (`6/6` fail-closed TX suite + `5/5` IQ8 CRC32) + verified rollback (`public_unified` `3/3`, `5/5` IQ8 CRC32, `UFAULT_SELFTEST ok=1`), `COM5` FAP sync (`156,528 B`, MD5 `f63e5035...`), and private `7/7` candidate staging. `hardware/s3_backpack/` 3D printing/assembly and owner RC6/RC7 publication sign-off closed on `2027-01-01`; outdoor A1/A2/A5 walks, `3 × 30 min` Walk Surveys, and CH343/4-wire reconnect remain open.

#### Remaining physical, field, and release-freeze experiments (`H1–H6` + `alpha.2`)

| ID | Experiment / gate | Required hardware/field evidence |
| --- | --- | --- |
| H1 | Mechanical enclosure and antenna mount | **DONE (`2027-01-01`)** — `hardware/s3_backpack/` 3D printing and mechanical assembly completed by maintainer |
| H2 | Portable power and runtime check | Measured Flipper 5 V OTG and battery draw across continuous Walk Survey and passive observation sessions |
| H3 | `3 × 30 min` real-button Walk Survey | Three independent battery-powered portable walks (`>=30 min` each) with physical button `MARK` events, framed SD export, checksum verification, zero unexplained UART drops, and zero unintended resets |
| H4 | Direct S3 `1 Mbaud` CH343 & Flipper reconnect check | Native USB (`303A:1001`, `COM12`) `100`-burst `359.31 KB/s` capture, cancel, and disconnect recovery PASS (`sprint3_native_usb_s3_qual_2026-12-29.md`); remaining: CH343 (`1A86:55D3`) `115200` + `1 Mbaud` + `UBAUD` idle auto-revert check on the `UART` jack and Flipper 4-wire harness reconnect verification |
| H5 | Outdoor passive LTE/NR broadcast & CC1101 reference capture | Multi-burst outdoor EU Band 1 / Band 7 captures (`K >= 20–50`) on S3 measuring real board crystal ppm and achieving repeatable CRC-valid public LTE/NR MIB decodes; live owned-reference calibration of Flipper CC1101 `subghz_obs` |
| H6 | Optional standard communication peers (`SoftAP` / `BLE Client`) | `>=10` authenticated data exchanges each for `LabAP` and non-Win32 `GattCli` against compatible peers when available (`ESP-NOW` deferred until a compatible second device is available) |
| `alpha.2` freeze | Single-candidate CI binary freeze & `2 × 60 min` soak | **Bench PASS on `96f9e14` (CI `52984950681`), post-rewrite binary/source parity verified on `88de856` (CI `53026867577`), RC6/RC7 governance CLOSED (`2027-01-01`)** (`alpha2_candidate_endurance_observatory_qual_2026-12-31.md`: `24/24` 60-min passive, `28/28` 60-min mixed + BLE peer, 1-hour Observatory + UI, `6/6` `rx_only` + rollback, `COM5` FAP sync, `0 B` diff across `firmware/` and metadata-only binary delta); remaining before `master` merge / tag: H2–H4 (`A1`–`A2`) |

### 9.11 Sprint 6 reliability hardening and Space Observatory roadmap (`SO-01..SO-09`)

Sprint 6 and Space Observatory Phase 1 advance Stages 3–5 on `develop` with frozen S3/Flipper firmware (`0` edits under `firmware/**`), clean-room `LicenseRef-MITNC-1.0` host/analysis modules (zero GPL code copied from upstream references), and strict separation between offline verification and live RF claims.

#### Sprint 6 reliability and release-readiness deliverables

| Track | Modules and CI gates | Purpose and acceptance |
| --- | --- | --- |
| CSI RX-descriptor guard regression | [`tests/test_csi_rx_guard.py`](../tests/test_csi_rx_guard.py) | Validates `fg_guarded_process_rx_suc_data` and `__wrap_wdev_funcs_init` across `buf == NULL`, truncated HT A-MPDU killer frames (`first_len=152`, `192 < 44+256`), exact lower/upper bounds, multi-descriptor `end_len > end_size`, `wDev_DiscardFrame` recycling, and zero false drops via Python mirror logic, static C/CMake checks, and native host-C compilation when `gcc` is present |
| CI ESP-IDF `v6.1.1` / `libpp.a` compatibility gate | [`tools/check_esp_idf_csi_guard_compat.py`](../tools/check_esp_idf_csi_guard_compat.py), [`.github/workflows/build.yml`](../.github/workflows/build.yml) | Runs on both S3 CI profiles (`public_unified`, `rx_only`) to verify pinned ESP-IDF `v6.1.1` / `CONFIG_IDF_TARGET_ESP32S3=y`, active `__wrap_wdev_funcs_init` / `fg_guarded_process_rx_suc_data` / `wDev_ProcessRxSucData` / `wDev_DiscardFrame` / `__wrap_esp_panic_handler` wiring, `.iram0.text` placement with `0` FPU instructions for `session_csi_cb` / `ucsi_diag_cb` / `fc_csi_pkt_cb`, and enabled `CONFIG_ESP_INT_WDT=y` + `CONFIG_ESP_TASK_WDT=y` |
| `rx_desc_drops` endurance & capture health tracking | [`tools/run_rc1_endurance.py`](../tools/run_rc1_endurance.py), [`tools/s3_iq_capture.py`](../tools/s3_iq_capture.py) | Reports `rx_desc_drops_max` and `rx_desc_drops_delta` from `UINFO` in endurance summaries/reports and capture device state without relaxing any RC3 pass/fail gate |
| WP2 sampling-phase efficiency | `analysis/receiver_diagnostics.py`, `tools/run_receiver_diagnostics.py` | Separates host wait from device capture time and compares effective valid decodes per second across fixed (`~91 ms`), jittered, and fast burst schedules |
| Post-rewrite binary parity | [`docs/first_public_release.md`](first_public_release.md), [`alpha2_candidate_endurance_observatory_qual_2026-12-31.md`](../experiments/sdr_integration/alpha2_candidate_endurance_observatory_qual_2026-12-31.md) | Proves `0 B` diff across `firmware/` and metadata-only binary delta (`esp_app_desc_t` version/time/ELF SHA-256 and FAP `__TIME__`/`.gnu_debuglink` CRC32) between pre-rewrite `96f9e14` (CI `52984950681`) and post-rewrite `88de856` (CI `53026867577`) |

#### Space Observatory work packages (`SO-01..SO-09`, integrated into Stages 3–5)

| ID | Work package | Primary modules | Evidence tier |
| --- | --- | --- | --- |
| `SO-01` | Unified `R01–R09` receiver diagnostics (`sample-rate`, `(I, -Q)` sign & IRR, noise floor vs frequency/gain, DC offset, LO-shift spur separation, CFO/drift model, UTC accuracy, BLE sensitivity/quantization, longitudinal drift) + WP2 decodes/s timing evaluator | `analysis/receiver_diagnostics.py`, `tools/run_receiver_diagnostics.py` | **12h + `WP-HW1` live PASS** (`720` cycles, `29,884/29,884` CRC32, live `revert_baud_and_recover_idle()` + retry verified on real `tx_write_err` abort; [`2027-01-02` report](../experiments/sdr_integration/live_hw_hardening_dual_sat_sched_2027-01-02.md)) |
| `SO-02` | Clean-room `LicenseRef-MITNC-1.0` BLE 1M GFSK physical-layer raw-IQ synthesizer & decoder (whitening, CRC-24, CFO recovery, AWGN `0%` false-CRC negative control, IQ-sign detection, optional black-box cross-check) | `analysis/receiver_diagnostics.py` | **12h + Theil–Sen `WP-HW3` PASS** (`849` CRC-24 decodes, MAD outlier screening + pure-Python Theil–Sen drift estimator verified; [`2027-01-02` report](../experiments/sdr_integration/live_hw_hardening_dual_sat_sched_2027-01-02.md)) |
| `SO-03` | Per-burst device-to-UTC linear clock model $t_{\text{UTC}} = a t_{\text{device}} + b$ with RTT half-width uncertainty bounds $\sigma_t$ in burst manifests | [`tools/s3_iq_capture.py`](../tools/s3_iq_capture.py) | **Windowed `WP-HW2` PASS** (`8,558` probes: `8` NTP slew windows isolated, global RMSE `46.562 ms` → local median **`1.456 ms`**, steady `-4.575 ppm`; [`2027-01-02` report](../experiments/sdr_integration/live_hw_hardening_dual_sat_sched_2027-01-02.md)) |
| `SO-04` | Live bench & outdoor `R01–R09` receiver characterization, BLE 1M raw-IQ verification, and board-specific LO ppm calibration on S3 + Flipper CC1101 | Hardware campaign (`COM12` / `COM5`) | **Indoor `22.35 h` unbroken boot PASS** (`5,307/5,307` leases, `0` faults, `rx_desc_drops=0`; outdoor follow-up open; [`2027-01-02` report](../experiments/sdr_integration/live_hw_hardening_dual_sat_sched_2027-01-02.md)) |
| `SO-05` | Separate CelesTrak OMM JSON + 3-line TLE orbital catalog and SatNOGS DB JSON transmitter catalog joined by NORAD ID, capability-filtered to S3 (`1842–2700 MHz`) and CC1101 (`400–406`, `435–438 MHz`) with explicit transmitter verification status (never assuming US `1992.5 MHz` D2C in Europe), plus Vallado AIAA 2006-6753 SGP4 reference verification | `analysis/satellite_catalog.py`, [`analysis/sky_ephemeris.py`](../analysis/sky_ephemeris.py) | **Live catalog fetch + Vallado PASS** (`97` OMM / `5,224` tx -> `192` targets, `0.0053 mm` RMS; [`2026-12-31` report](../experiments/sdr_integration/space_observatory_live_diagnostics_ble_sat_2026-12-31.md)) |
| `SO-06` | Discontinuous burst time-frequency tracking, stationary terrestrial/spur background modeling, and Doppler-aligned non-coherent weak-signal integration ($\sim\sqrt{N}$ SNR gain) + `D05` real-background injection benchmark | `analysis/satellite_signal_tracking.py`, `tools/run_weak_signal_injection_bench.py` | **Real-background injection PASS** (`100` S-band bursts, `100%` hit `N=5` down to `-15 dB`, `0/3` false attr; `SALSAT` DC-sidelobe false positive refuted via `NEG`/`ZERO` controls → `WP-HW6` background subtraction queued; [`2027-01-02` report](../experiments/sdr_integration/live_hw_hardening_dual_sat_sched_2027-01-02.md)) |
| `SO-07` | Constrained multi-model $\chi^2_s$ satellite attribution solving bounded $(b_0, b_1)$ least squares against `stationary_terrestrial`, `linear_drift`, and `internal_spur` null models, enforcing `reject_stale_tle=True` and downgrading single-epoch CFO strictly to `candidate_only` | `analysis/satellite_signal_tracking.py`, [`analysis/sky_ephemeris.py`](../analysis/sky_ephemeris.py) | **Real-background & multi-sat PASS** (`delta_bic_vs_null=38,376.8`, `0/3` neg-ctrl false attr; [`2027-01-01` report](../experiments/sdr_integration/space_observatory_desktop_campaign_2027-01-01.md)) |
| `SO-08` | Automated multi-instrument pass planner & observatory runner (`D01`-hardened per-burst UTC phase classification, honest CC1101/off-window validity, S3 fail-closed recovery, non-overlapping scheduler) + concurrent dual-RX execution (`WP-HW4`), unified CLI (`desk`/`field`/`satellite`/`portable`/`report`), and turnkey `tools/run_desktop_campaign.ps1` | `tools/auto_satellite_observatory.py`, `tools/space_observatory_cli.py`, `tools/run_desktop_campaign.ps1` | **Concurrent dual-RX live `SALSAT` + `1,017/1,017` scheduler parity PASS** (`COM12` `96.0%` + `COM5` `94.4%` in-pass, `10/10` live 5-modality runs `max_j_err=0.0`; [`2027-01-02` report](../experiments/sdr_integration/live_hw_hardening_dual_sat_sched_2027-01-02.md)) |
| `SO-09` | Live outdoor satellite pass campaigns, repeated multi-pass attribution, and longitudinal reception validation | Outdoor field campaign (`tools/space_observatory_cli.py field\|satellite\|report`) | Open outdoor field gate |
