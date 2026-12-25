# RF Benchmark Report Bundles

Reproducible, dependency-free SVG figure sets and sanitized JSON/Markdown summaries generated
from committed `rf-bench-v1` manifests under [`../rf_benchmark/`](../rf_benchmark/README.md).
No raw IQ, log or PCAP payload is committed.

| Bundle | Date | Scope | Source manifests | Generator |
| --- | --- | --- | --- | --- |
| [s2_first_round_2026-12-24/](s2_first_round_2026-12-24/README.md) | 2026-12-24 | Standalone S2 figures (9 SVGs + JSON sidecars: E05, E11–E19, E14) | `s2_baseline_2026-12-24/`, `s2_e05_2026-12-24/`, `s2_e14_2026-12-24/` | `analysis/make_s2_first_round_report.py` |
| [paired_s2_s3_2026-12-25/](paired_s2_s3_2026-12-25/README.md) | 2026-12-25 | Paired S2 vs S3 comparisons (9 SVGs + comparison JSONs: E05/E07 CH 1/6/11, E10 CSI, E12/E13/E15, E16, CAP16 E11) | `s3_paired_e05_2026-12-25/`, `s3_paired_2026-12-25/`, `s3_paired_sdr_sweeps_2026-12-25/`, `s3_paired_e10_csi_2026-12-25/` | `analysis/make_paired_s2_s3_report.py` |

See the parent [SDR integration evidence index](../README.md) for narrative reports and the
[validation matrix](../../../docs/flippergotchi_validation_matrix.md) for acceptance status.
