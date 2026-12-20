# Experiments Data

This folder keeps retained run data and firmware bring-up artifacts.

## Subtrees

- `experiments/flipper_sd/`
  - Flipper-path retained validation data
  - current lesson-study source data
  - see `experiments/flipper_sd/README.md`
- `experiments/esp32_usb/`
  - direct USB ESP32 bring-up and firmware proof runs
  - see `experiments/esp32_usb/README.md`
- `experiments/vendor_marauder_control_2026-05-20/`
  - older vendor-control-side experimental material kept for project traceability

- `walk_survey/` — long-run passive survey, sanitized reports and [acceptance](../docs/walk_survey.md)
- `uart_stress/` — synthetic stress attempt; valid source-frame acceptance still open
- `uart_diagnostics_2026-11-20/` — UART diagnostic hardware matrix
- `scheduler_optimization/` — [policy evidence](scheduler_optimization/README.md), including December replay comparison
- `ab_multilocation/` — pilot and confirmatory A/B runbook; confirmatory data incomplete
- `sdr_integration/` — ESP-SDR [build notes](sdr_integration/build_notes.md), Phase 1 and Phase 2 acceptance
- `host_stream_fix_2026-11-20/` — historical host-stream validation

For acceptance decisions use [the validation matrix](../docs/flippergotchi_validation_matrix.md);
raw artifacts are governed by [the evidence policy](../docs/evidence_policy.md).

## Boundary

This folder is for data and experiment outputs only.

Project documentation lives under `docs/`.
