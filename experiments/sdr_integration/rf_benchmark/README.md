# RF benchmark run data

This directory holds **sanitized manifests and derived summaries** for the
[RF characterization campaign](../../../docs/rf_characterization_campaign.md). One
`rf-bench-v1` JSON manifest per run; raw IQ, logs and PCAPs stay outside Git.

## Dataset Index

| Folder | Board(s) | Experiments | Files | Companion report |
| --- | --- | --- | ---: | --- |
| `s2_baseline_2026-12-24/` | S2 | E11–E13, E15–E19, E21 | 41 manifests | [S2 ESP-SDR baseline](../s2_esp_sdr_baseline_2026-12-24.md) |
| `s2_e05_2026-12-24/` | S2 | E05 (CH 6, 5×30 s) | 5 manifests + 2 summaries | [S2 E05 report](../s2_e05_2026-12-24.md) |
| `s2_e14_2026-12-24/` | S2 | E14 (2400/2437/2472 MHz) | 15 manifests | [S2 E14 report](../s2_e14_2026-12-24.md) |
| `s3_paired_2026-12-25/` | S2, S3 | E16, E17, CAP16 E11/E14 | 20 manifests + `identity.json` | [S3 solo + paired S2/S3](../s3_solo_paired_2026-12-25.md) |
| `s3_paired_e05_2026-12-25/` | S2, S3 | E05/E07 (CH 1/6/11 concurrent) | 22 manifests | [Paired S2/S3 figures](../reports/paired_s2_s3_2026-12-25/README.md) |
| `s3_paired_sdr_sweeps_2026-12-25/` | S2, S3 | E12 freq, E13 rate, E15 gain, E21 stability | 37 manifests + `identity.json` | [Extended sweeps + E10 CSI](../s2_s3_extended_2026-12-25.md) |
| `s3_paired_e10_csi_2026-12-25/` | S2, S3 | E10 passive CSI (CH 1/6/11 concurrent) | 22 manifests + `summary_index.json` | [Extended sweeps + E10 CSI](../s2_s3_extended_2026-12-25.md) |

## Manifest fields

Use `tools/rf_benchmark_manifest.py::new_manifest` rather than hand-writing files. Required
fields: `run_id`, `experiment_id` (E01–E25), `board` (`S2`/`S3`), `chip`, `firmware`
(name, source commit, SDK, image SHA-256), `transport` (`usb`/`flipper`), `source`
(type, calibration status), `conditions`, `timestamps`, numeric `metrics`, `failures`,
`raw_evidence` (availability/location only), and optional `notes`.

A firmware that accepts a command is not proof of RF reception: record only observed metrics,
and mark unavailable quantities as missing rather than estimating them.

## Analyze

```bash
python analysis/analyze_rf_benchmark.py . \
  --metric rssi_dbm --condition-fields channel,distance_m,antenna \
  --json-out reports/summary_rssi.json --md-out reports/summary_rssi.md

python analysis/compare_rf_boards.py . \
  --metric rssi_dbm --condition-fields channel,distance_m,antenna \
  --json-out reports/compare_rssi.json --svg-out reports/compare_rssi.svg
```

The comparator pairs only conditions present on both boards. It reports unpaired conditions
separately; it never fills them in. Keep output reports sanitized and commit only derived data.
