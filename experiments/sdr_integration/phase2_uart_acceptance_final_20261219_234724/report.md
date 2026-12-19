# Phase 2 Flipper UART acceptance — PASS

Date: 2026-12-19/20
Transport: Flipper Zero control CDC `COM5`, host-stream CDC `COM6`, Flipper ↔ ESP32 GPIO UART at **115200 baud**
Frequency: channel 6 → **2437 MHz**
FAP: `C:/Users/<user>/.ufbt/build/flippergotchi.fap`, SHA-256 `406d2f859e69f3271f689fb6ef881afba9f8d515a245971f98269dedf4cb0d3c`, 130,544 bytes, Target 7 / API 87.1
Runs: 30 (10 × `SDRSpec`, 10 × `SDRPwr`, 10 × `SDRIQ`), 20 s wait per run, host stream captured for every run.

## Gate result

| Gate | Result |
|---|---|
| 30 runs / 10 cycles per action | **PASS** — 30/30 complete |
| Session continuity | **PASS** — session indices 293–322 contiguous, no restart gaps |
| SDR capability probe | **PASS** — 30/30 `FGCAP ... SDR:1`, no `SDR bridge unavailable` |
| Command replies | **PASS** — 30/30 `FGSDR CONFIG FREQ:2437 RATE:16 FFT:256 AVG:4`, 60/60 `FGRADIO DONE STATUS:OK`, 0 `FGRADIO ERR` / `FGSDR ERR` |
| UART drops | **PASS** — 0 `uart_dropped` across all 30 runs |
| Parser errors | **PASS** — 0 `parser_errors` across all 30 runs |
| Cleanup | **PASS** — 30/30 `cleanup: app_free worker idle, radio stop event recorded` |
| Host stream capture | **PASS** — 0 `stream_error` |
| Snapshot CRC | **PASS** — 10/10 CRC-verified 2048-sample IQ8 payloads read from Flipper UART logs |

## Per-action evidence

| Action | Runs | Evidence | UART health |
|---|---:|---|---|
| `SDRSpec` | 10/10 | 5 spectrum frames per run, 50 total, 256 bins, 2437 MHz | `uart_dropped=0`, `parser_errors=0`, max `rx_queue_peak=293` |
| `SDRPwr` | 10/10 | 10 power readings, `MEAN` 66–78, `PEAK` 125–157 `UNIT:CODE` | `uart_dropped=0`, `parser_errors=0`, max `rx_queue_peak=75` |
| `SDRIQ` | 10/10 | 10 snapshots, `SAMPLES:2048`, CRC OK 10/10, capture ~138 µs | `uart_dropped=0`, `parser_errors=0`, max `rx_queue_peak=335` |

Power replies can be interleaved in the raw log with the `fgradio stop` TX (for example `FGSDRTX fgradio stop` followed by ` POWER MEAN:...`), so the sanitized count uses the `POWER MEAN:` marker rather than a contiguous `FGSDR POWER` substring. This is a log-interleaving presentation artifact, not a command failure: each run still returned `FGRADIO DONE STATUS:OK`.

## Bugs found and fixed during validation

1. **FGCAP was logged but never parsed.** `flippergotchi_process_line_locked()` attempted telemetry parsing first and returned early on non-telemetry lines, so `app->sdr_capabilities.sdr` stayed false and the worker never sent `fgsdr config`. SDR parsing now runs before the telemetry early-return, with a static regression test.
2. **Fixed 400 ms capability wait was too short.** Replaced with `flippergotchi_wait_for_sdr_capability(app, 3000)`, which polls the parsed capability under the I/O mutex.
3. **Launch `channel=` did not populate the SDR channel override.** It now feeds `channel_override_by_action` for channel-capable actions, so `--channel 6` really maps to 2437 MHz.
4. **Transient incomplete `SDRIQ` run in the first 10-cycle pass.** `devrun_2026-12-19_233320_SDRIQ` had empty session/module logs and start-debug stopped after the config command. No crash log was found on device; 5/5 immediate retries passed. The likely contributor was `sdr_session_cmd_*` returning LF-terminated strings while `uart_link_tx_line()` also appends LF, leaving a blank line in logs and an embedded newline in the GUI status. Added `flippergotchi_trim_line_ending()` for config and spectrum/power/snapshot commands. The final 30-cycle gate after this fix had zero incomplete runs.

## Caveats

- This was 10 cycles per action (~17 minutes), not a literal 30-minute continuous waterfall. All commands crossed the real Flipper ↔ ESP32 115200-baud UART path.
- Heap usage was not directly sampled. Thirty clean app start/stop cycles with contiguous session indices and no OOM/restart events are strong evidence, but a dedicated heap trend run remains optional.
- Known-emitter peak check and RF lock-range sweep are still Phase 1/2 remainder items; this run used ambient spectrum at 2437 MHz.

## Artifacts

- Sanitized report: this file.
- Per-run artifacts: `devrun_2026-12-19_234726_SDRSpec` through `devrun_2026-12-20_000351_SDRIQ` in this directory.
- Raw session logs and host streams remain under `experiments/` and are ignored by Git; no raw IQ payload is reproduced here.
