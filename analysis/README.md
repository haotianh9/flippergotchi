# Offline Analysis & Signal Vectors (`analysis/`)

Pure offline processing of retained captures, sanitized manifests, and synthetic golden vectors — **no serial or radio control**.
Prefer reusing `fgutil.py` and `reward_config.py` instead of duplicating parsing or policy constants.
Raw captures and credentials stay outside Git per the [evidence policy](../docs/evidence_policy.md).

## Shared Utilities & Configuration (3)

| Module | Role |
| --- | --- |
| `fgutil.py` | Shared helpers for host-side analysis scripts (parsing, formatting, I/O) |
| `dependency_policy.py` | On-demand optional-dependency checks with explicit, reportable degradation |
| `reward_config.py` | Single Python-side source of truth for scheduler reward constants (checked by `tools/check_reward_parity.py`) |

## Session Logs, Walk Survey & Reporting (5)

| Module | Role |
| --- | --- |
| `analyze_flippergotchi.py` | Analyze FlipperGotchi raw logs and JSONL telemetry |
| `analyze_walk_survey.py` | Analyze an exported Walk Survey bundle |
| `analyze_ab_trials.py` | Aggregate randomized multi-location A/B manifests into a comparison report |
| `write_flippergotchi_latex_report.py` | Generate data-driven LaTeX fragments under `docs/generated/` for `docs/flippergotchi_report.tex` |
| `clean_flippergotchi_report.ps1` | List or clean intermediate LaTeX build artifacts for the canonical report |

```powershell
python analysis/analyze_flippergotchi.py experiments/flipper_sd/<pull_dir>
```

## Scheduler, Belief Model & R9 Simulations (8)

| Module | Role |
| --- | --- |
| `belief_model.py` | Reference agent belief state and `ACTION_CLASS` parity mapping against `action_registry.c` |
| `calibrate_scheduler.py` | Offline Phase 1 calibration for the autonomous Wi-Fi agent scheduler |
| `calibrate_marginal_floor.py` | Calibrate the optional low-marginal-value stop rule from retained runs |
| `replay_scheduler.py` | Replay retained window data through the channel-scheduler policy |
| `shadow_stop_eval.py` | Shadow evaluation of the marginal-value stop rule on Walk Survey logs |
| `radio_os_scheduler.py` | Offline R9 multi-protocol passive sensing scheduler simulator (**`"simulated": true`**) |
| `r9_hardware_replay.py` | R9 hardware-grounded 4-service replay using measured S3 timings (**`"simulated": true`**, `"parameter_source": "measured_s3_hardware"`) |
| `analyze_r9_ondevice_ab.py` | Parse live `USCHED` transcripts and compare side-by-side against simulated `r9_hardware_replay.py` predictions |

*(8 modules total; simulated outputs are explicitly tagged and must not be reported as live RF measurements.)*

```powershell
python -B analysis/r9_hardware_replay.py --budget-s 60 --seeds 5 --json-out tmp/r9_replay.json
```

## Authorized Wi-Fi Capture & Wireshark Inspection (8)

| Module | Role |
| --- | --- |
| `capture_classifier.py` | Classify retained 802.11 frames by observable capture material |
| `inspect_raw_80211_pcap.py` | Inspect bounded raw 802.11 PCAP artifacts retained by FlipperGotchi |
| `export_wireshark.py` | Export FlipperGotchi telemetry into Wireshark-openable pseudo-PCAP files |
| `inspect_wireshark.py` | Inspect FlipperGotchi Wireshark exports from Python |
| `verify_wireshark_setup.py` | Verify manual and Python Wireshark support for FlipperGotchi exports |
| `audit_handshake.py` | Authorized own-network WPA/WPA2 handshake audit (Lesson 21) |
| `extract_handshake.py` | Convert a retained own-network 802.11 PCAP to hashcat mode 22000 |
| `bench_pmk.py` | Benchmark PMK-derivation implementations and candidate generators |

## UART Diagnostics & Health Audits (3)

| Module | Role |
| --- | --- |
| `verify_uart_stress.py` | Verify a synthetic ESP32→Flipper UART stress capture |
| `audit_uart_diagnostics.py` | Audit the 2026-11-20 UART diagnostic hardware matrix |
| `audit_uart_health.py` | Audit retained A/B outcomes for UART-drop attribution |

## RF Characterization, ESP-SDR & Figure Reports (7)

| Module | Role |
| --- | --- |
| `analyze_rf_benchmark.py` | Aggregate `rf-bench-v1` manifests into sanitized per-condition statistics |
| `compare_rf_boards.py` | Compare paired S2/S3 RF benchmark conditions and draw a dependency-free SVG |
| `plot_rf_benchmark.py` | Render dependency-free SVG figures from `rf-bench-v1` manifests |
| `esp_sdr_iq.py` | Dependency-free IQ-burst spectrum statistics for ESP-SDR CAP16 captures |
| `esp_sdr_noise.py` | Dependency-free relative noise / SNR statistics for ESP-SDR spectrum captures |
| `make_s2_first_round_report.py` | Generate first-round S2 SVG figure bundle and Markdown report from manifests |
| `make_paired_s2_s3_report.py` | Generate paired S2/S3 SVG figure bundle and comparison report from manifests |

*(7 modules total.)*

## Clean-Room Cellular Golden Vectors (4)

All four modules are stdlib-only `LicenseRef-MITNC-1.0` reference suites supporting R6–R8 firmware parity verification (synthetic offline signals, no hardware control).

| Module | Role |
| --- | --- |
| `lte_pss_vectors.py` | 3GPP TS 36.211 LTE PSS golden-vector generator and detector |
| `cell_nr_vectors.py` | 3GPP TS 36.211 504-PCI LTE SSS & TS 38.211 1008-PCI 5G NR PSS/SSS vectors |
| `lte_mib_vectors.py` | 3GPP TS 36.212 / TS 36.211 LTE PBCH/MIB (CRC-16, TBCC/WAVA, rate match, scrambling) |
| `nr_mib_vectors.py` | 3GPP TS 38.212 §7.1 / TS 38.211 §7.3.3 5G NR PBCH/MIB (exact Table 5.3.1.2-1, CRC-24C, Polar CA-SCL) |

```powershell
python analysis/lte_mib_vectors.py --selftest
python analysis/nr_mib_vectors.py --selftest
```

*(3 + 5 + 8 + 8 + 3 + 7 + 4 = 38 modules total.)*

See also [tools/README.md](../tools/README.md), [tests/README.md](../tests/README.md), and [experiments/sdr_integration/reports/README.md](../experiments/sdr_integration/reports/README.md).
