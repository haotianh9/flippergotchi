# Experiment 1 — UART diagnostic counter validation (2026-11-20)

Device: **COM5** (Flipper Zero + ESP32 Marauder), FAP git HEAD `aa5eeaebbb724c8e26d93f26e81bfdf62937a151`, FAP SHA-256 `38651eaec19f27c9a9e756b0034fb9887cde81f784ba17a4a5ddf9755b714213`.

All four new counters (`rx_consumed`, `rx_callbacks`, `rx_queue_peak`, `rx_max_chunk`) were present in real hardware outcome records for the first time. Raw `devrun_*` captures are git-ignored (regenerable); this report is the committed derived artifact, produced by `analysis/audit_uart_diagnostics.py`.

## Pass criteria

- [x] new_counters_present_on_hardware
- [x] low_medium_traffic_drop_free
- [x] byte_conservation_holds
- [x] high_load_queue_cap_reproduced
- [x] parser_errors_zero

## Per-condition summary

| Condition | Trials (valid/failed) | Trials w/ drops | Total dropped | Max queue peak | Cap hits | Conservation OK |
|---|---|---|---|---|---|---|
| APScan 15s (chNone) | 3/3 (0 failed) | 0 | 0 | 137 | 0 | 3 |
| Beacon 5s (chNone) | 3/3 (0 failed) | 0 | 0 | 112 | 0 | 3 |
| Packet 10s (ch1) | 3/3 (0 failed) | 3 | 9707 | 2048 | 3 | 3 |
| Packet 5s (ch1) | 3/3 (0 failed) | 3 | 5595 | 2050 | 3 | 3 |
| capture_failures | 0/2 (2 failed) | n/a | n/a | n/a | n/a | n/a |

## Per-trial detail

| Trial | Condition | rx_bytes | consumed | dropped | residual | queue peak | max chunk | callbacks | parser errors |
|---|---|---|---|---|---|---|---|---|---|
| 004743_APScan | APScan 15s (chNone) | 994 | 967 | 0 | 27 | 115 | 115 | 37 | 0 |
| 004824_APScan | APScan 15s (chNone) | 384 | 384 | 0 | 0 | 87 | 87 | 22 | 0 |
| 004848_APScan | APScan 15s (chNone) | 769 | 769 | 0 | 0 | 137 | 137 | 30 | 0 |
| 004920_Beacon | Beacon 5s (chNone) | 246 | 246 | 0 | 0 | 84 | 84 | 9 | 0 |
| devrun_2026-11-20_004951_Beacon | capture failure | — | — | — | — | — | — | — | — |
| devrun_2026-11-20_005244_Beacon | capture failure | — | — | — | — | — | — | — | — |
| 005629_Beacon | Beacon 5s (chNone) | 250 | 250 | 0 | 0 | 66 | 66 | 15 | 0 |
| 005710_Beacon | Beacon 5s (chNone) | 328 | 328 | 0 | 0 | 112 | 112 | 14 | 0 |
| 005804_Packet | Packet 5s (ch1) | 15643 | 13023 | 2611 | 9 | 2048 | 256 | 68 | 0 |
| 005852_Packet | Packet 5s (ch1) | 15673 | 13854 | 1819 | 0 | 2050 | 256 | 76 | 0 |
| 005933_Packet | Packet 5s (ch1) | 12098 | 10513 | 1165 | 420 | 2048 | 256 | 50 | 0 |
| 010013_Packet | Packet 10s (ch1) | 55407 | 52722 | 2685 | 0 | 2048 | 256 | 333 | 0 |
| 010053_Packet | Packet 10s (ch1) | 54036 | 51047 | 2989 | 0 | 2048 | 256 | 316 | 0 |
| 010137_Packet | Packet 10s (ch1) | 7214 | 1825 | 4033 | 1356 | 2048 | 256 | 14 | 0 |

## Interpretation and limits

The 2048-byte RX queue saturates under Packet Sniffer on the confirmed-active channel: every high-load trial reached the cap and dropped 1165-4033 bytes, while all low/medium trials stayed below 137 bytes with zero drops. Byte conservation holds. This attributes the historical baseline drops to RX-buffer saturation, but does NOT by itself separate a sustained average-rate limit from short bursts or a slow consumer thread - that needs the synthetic framed UART test.

## Evidence gaps (still open)

- counters are cumulative per outcome; per-burst timing is not retained
- no per-byte sequence numbers or CRC failure counters in these logs
- sustained average-rate limit vs short burst vs slow consumer cannot be separated here
- host-stream on/off comparison and wider dwell sweep not yet run
- The measurements cover one location; cross-environment performance remains untested.
- synthetic ESP32→Flipper framed throughput test (Experiment 2) not yet executed
