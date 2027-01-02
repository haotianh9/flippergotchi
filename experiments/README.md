# Experiments — evidence index

This directory owns retained measurement manifests, sanitized results and reference-build
receipts. It does not own the future development roadmap. Raw captures remain outside Git
under the [evidence policy](../docs/evidence_policy.md); a tracked manifest is not proof
that its raw files exist on a fresh clone.

| Campaign | Evidence / entry point |
| --- | --- |
| Current Flipper-path validation and lesson source runs | [flipper_sd/](flipper_sd/README.md); [capture index](flipper_sd/CAPTURES.md) |
| Direct ESP32 USB bring-up | [esp32_usb/](esp32_usb/README.md) |
| Long passive Walk Survey and export | [walk_survey/](walk_survey); [runbook](../docs/walk_survey.md) |
| Confirmatory multi-location Wi-Fi A/B | [ab_multilocation/](ab_multilocation/README.md); pilot exists, confirmatory result open |
| Scheduler evaluation | [scheduler_optimization/](scheduler_optimization/README.md); [December trace](scheduler_optimization/fresh_trace_2026-12-10.md) |
| UART health and synthetic stress | [diagnostics](uart_diagnostics_2026-11-20/uart_diagnostics.md), [stress attempt](uart_stress/attempt_2026-12-10.md) |
| Host stream repair | [November report](host_stream_fix_2026-11-20/report.md) |
| SDR and Radio OS feasibility | [sdr_integration/](sdr_integration/README.md): standalone/bridge acceptance, offline R0, paired S2/S3 sweeps, Unified S3 R2–R9 & RC1 ([campaign summary](sdr_integration/unified_radio_os_campaign_summary_2026-12-25.md), [M20 `r9-2` E2E MIB & soak](sdr_integration/r9_2_e2e_mib_and_r8_soak_2026-12-26.md), [M21 `r9-3` SDR DAC TX](sdr_integration/r9_3_sdr_tx_trials_2026-12-26.md), [M22 `r9-4` RAM/OTA/A-B stats](sdr_integration/r9_4_p0_ram_ota_and_ab_stats_2026-12-26.md), [M23 `unified-rc1-0` RC1](sdr_integration/rc1_0_low_power_tx_gatt_and_soak_2026-12-26.md), [Stage 3/4 Space Observatory clean-room benchmark](sdr_integration/space_observatory_cleanroom_benchmark_2026-12-28.md), [`develop` `alpha.2` live Walk/IQ/BLE qualification](sdr_integration/develop_alpha2_walk_iq_qual_2026-12-28.md), [cellular blind-phase/multipath/negative-control benchmark *(offline)*](sdr_integration/cellular_blind_phase_multipath_benchmark_2026-12-29.md), [sky ephemeris Kepler+J2 vs SGP4 validation *(offline)*](sdr_integration/sky_ephemeris_sgp4_validation_2026-12-29.md), [multi-protocol scheduler offline replay *(simulated)*](sdr_integration/multiprotocol_scheduler_offline_replay_2026-12-29.md), [Sprint 3 ESP32-S3 Native USB live qualification](sdr_integration/sprint3_native_usb_s3_qual_2026-12-29.md), [Sprint 4 live decoupled acquisition, A3/A4/phase, Flipper CC1101 & multi-protocol scheduler qualification](sdr_integration/sprint4_live_decoupled_cc1101_sched_qual_2026-12-30.md), [`v1.0.0-alpha.2` single-candidate 2×60-min endurance, 1h Observatory & `rx_only` qualification](sdr_integration/alpha2_candidate_endurance_observatory_qual_2026-12-31.md), [Space Observatory Phase 2 live receiver diagnostics, BLE 1M raw-IQ decoding & satellite pass qualification (`SO-01`–`SO-09`)](sdr_integration/space_observatory_live_diagnostics_ble_sat_2026-12-31.md), [Space Observatory automated desktop campaign (`D01`–`D07`, 2027-01-01)](sdr_integration/space_observatory_desktop_campaign_2027-01-01.md), [Space Observatory 12-hour unattended desktop campaign (`D01`–`D07`, 2027-01-01)](sdr_integration/space_observatory_12h_desktop_campaign_2027-01-01.md), [Connected-hardware hardening (`WP-HW1`–`WP-HW5`), dual-RX `SALSAT` pass & `1,017/1,017` replay parity (2027-01-02)](sdr_integration/live_hw_hardening_dual_sat_sched_2027-01-02.md)) |

Use the [validation matrix](../docs/flippergotchi_validation_matrix.md) for acceptance
decisions. Use the [RF characterization plan](../docs/rf_characterization_campaign.md)
and [Radio OS roadmap](../docs/sdr_lte_integration_plan.md) for prospective experiments.

Keep raw evidence, synthetic fixtures and derived reports distinct. Never treat a
simulated run, build-only receipt or an upstream author report as a local RF result.
Preserve existing run IDs and file paths when organizing data; record missing artifacts
and failed trials rather than silently removing them.
