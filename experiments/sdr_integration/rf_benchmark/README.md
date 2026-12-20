# RF benchmark run data

This directory holds **sanitized manifests and derived summaries** for the
[RF characterization campaign](../../../docs/rf_characterization_campaign.md). One
`rf-bench-v1` JSON manifest per run; raw IQ, logs and PCAPs stay outside Git.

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
