# Multi-Protocol Autonomous Observation Scheduler — Offline Replay Report (2026-12-29)

**Offline simulation & replay study — NOT live RF field evidence.** Across `N = 20` paired deterministic traces per regime (`budget = 120 s`, `5` modalities: Wi-Fi, BLE, SDR IQ, Cellular, Sub-GHz), in the stationary regime `UCB` gains `+0.191` info/s over `FixedScan` (95% CI `[+0.177, +0.205]`); under non-stationary regime shifts and injected faults `UCB` gains `+0.287` info/s (95% CI `[+0.272, +0.305]`); under the `115200`-baud / `450 KB` / `55 J` constrained budget `UCB` gains `+0.308` info/s (95% CI `[+0.286, +0.329]`). `EDF` achieves the lowest deadline miss rate in unconstrained `1 Mbaud` regimes (stationary `0.0%`, non-stationary `0.8%`). Under the `115200`-baud byte cap, `UCB` cuts overhead tax from `49.6%` to `9.3%` and lowers deadline misses from `15.2%` to `5.7%` by shifting budget away from `3.05 s` raw IQ transfers. Every injected CRC/UART/clipping fault remains strictly isolated in `invalid_data` and never contaminates `no_signal` counts.

> **Methodological scope:** This offline replay validates scheduler software mechanics, 3-state belief accounting (`signal`/`no_signal` vs `unsampled` vs `invalid_data`), hardware resource modeling, and budget enforcement. It does **not** prove on-air field superiority and does **not** replace randomized multi-location paired field trials (`>= 3` locations, `>= 3` reliability-matched trials per arm) required by [`AUTONOMOUS_AGENT_OPTIMIZATION.md`](../../AUTONOMOUS_AGENT_OPTIMIZATION.md) and [`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md).

---

## 1. Model, Calibrated Hardware Resource Parameters, and Reproduction

Each candidate receive-only observation task is parameterized as $a = (m, f, B, \tau)$ across five modalities (`wifi`, `ble`, `sdr_iq`, `cellular`, `subghz`). Hard passive-only (`rx_only = True`) and resource-budget (`time`, `energy`, `bytes_out`) constraints filter candidates into the feasible set $\mathcal{A}_{\text{feas}}$ before policy selection. The adaptive objective scores candidates by expected information rate:

$$J(a) = \frac{\mathbb{E}[\Delta I(a)]}{t_{\text{setup}}(a) + t_{\text{obs}}(a) + t_{\text{restore}}(a)}$$

where $\mathbb{E}[\Delta I(a)]$ combines staleness-discounted per-modality normalized discovery value, exact Beta-Bernoulli predictive entropy reduction, and UCB exploration with fault backoff on consecutive `invalid_data` outcomes.

| Modality | RF Chain | `t_setup` (ms) | `t_restore` (ms) | Active / Overhead Power (W) | Calibration Status & Source |
| --- | --- | ---: | ---: | --- | --- |
| `wifi` | `esp32s3` | `8.432` (+ `300.0` ch settle) | `3.096` + UART tail | `0.55 / 0.35` | Measured S3 hardware ([`r2_unified_2026-12-25.md`](r2_unified_2026-12-25.md), `app_config.h`) |
| `ble` | `esp32s3` | `40.835` | `10.000` + UART tail | `0.48 / 0.35` | Measured S3 hardware ([`r8_2_s3_hw_validation_2026-12-25.md`](r8_2_s3_hw_validation_2026-12-25.md)) |
| `sdr_iq` (`16,380` IQ8) | `esp32s3` | `3.850` | `0.310` + `3,052` (`115200`) / `358` (`1 Mbaud`) | `0.62 / 0.42` | Measured S3 hardware ([`develop_alpha2_walk_iq_qual_2026-12-28.md`](develop_alpha2_walk_iq_qual_2026-12-28.md)) |
| `cellular` (LTE/NR) | `esp32s3` | `3.850` | `0.310` + `CELL_SUM` tail | `0.65 / 0.42` | Measured S3 hardware ([`r8_2_s3_hw_validation_2026-12-25.md`](r8_2_s3_hw_validation_2026-12-25.md)) |
| `subghz` (CC1101) | `flipper_cc1101` | `2.500` | `1.000` (local, `0` UART) | `0.09 / 0.07` | **Modeled** (pending live Flipper CC1101 reference calibration) |

Fixed a priori modality discovery weights (`analysis/multiprotocol_scheduler.py`): `wifi=1.00`, `ble=0.85`, `sdr_iq=1.15`, `cellular=1.35`, `subghz=1.00`.

### Reproduction Command

```powershell
python -B tools/run_multiprotocol_replay.py --seeds 20 --budget-s 120 --base-seed 20261229 --regimes stationary,nonstationary_bursty,bandwidth_constrained,uniform_control --walk-input examples/rc1_sample_session --walk-budget-s 60
```

Configuration: `seeds_per_regime = 20`, `base_seed = 20261229`, `budget_s = 120.0 s`, 95% confidence intervals computed via deterministic `1,000`-resample percentile bootstrap.

---

## 2. Multi-Regime Offline Replay Results (`N = 20` Paired Traces per Regime)

### 2.1 Stationary Heterogeneous Regime (`1 Mbaud`, `120 s`, `80 J` Cap)

Nine tasks across all five modalities with static heterogeneous signal rates and `1–3%` baseline fault probability.

| Policy | Info Rate (ΔI/s, mean ± std) | Info Rate 95% CI | Total ΔI (mean ± std) | Valid Coverage % | Overhead Tax % | Deadline Miss % | Info / Energy (ΔI/J) | Bytes Out (mean) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `0.479 ± 0.015` | `[0.473, 0.486]` | `57.34 ± 1.79` | `69.7 ± 0.6` | `29.3 ± 0.0` | `0.2 ± 0.3` | `1.059 ± 0.033` | `1,409,808` |
| `RoundRobin` | `0.483 ± 0.015` | `[0.477, 0.489]` | `57.86 ± 1.81` | `69.8 ± 0.6` | `29.3 ± 0.0` | `0.2 ± 0.4` | `1.067 ± 0.033` | `1,442,708` |
| `EDF` | `0.506 ± 0.018` | `[0.498, 0.513]` | `60.64 ± 2.14` | `70.9 ± 0.7` | `28.0 ± 0.4` | `0.0 ± 0.0` | `1.146 ± 0.041` | `1,343,807` |
| `UCB` | `0.670 ± 0.036` | `[0.654, 0.685]` | `80.32 ± 4.36` | `79.5 ± 2.2` | `19.4 ± 2.0` | `5.1 ± 0.8` | `1.861 ± 0.155` | `1,977,483` |

**Paired seed-by-seed differences (`N = 20`):**

| Comparison | Paired Mean ± Std | 95% Bootstrap CI |
| --- | ---: | ---: |
| `UCB_minus_FixedScan_info_per_s` | `+0.1910 ± 0.0329` | `[+0.1767, +0.2050]` |
| `UCB_minus_RoundRobin_info_per_s` | `+0.1870 ± 0.0358` | `[+0.1712, +0.2032]` |
| `UCB_minus_EDF_info_per_s` | `+0.1642 ± 0.0450` | `[+0.1439, +0.1819]` |
| `UCB_minus_FixedScan_info_per_j` | `+0.8019 ± 0.1515` | `[+0.7387, +0.8643]` |
| `EDF_minus_FixedScan_miss_rate_pct` | `-0.2197 ± 0.3286` | `[-0.3570, -0.0824]` |
| `EDF_minus_RoundRobin_miss_rate_pct` | `-0.1639 ± 0.3590` | `[-0.3005, -0.0273]` |

### 2.2 Non-Stationary Bursty Regime with Regime Shifts & Injected Faults (`1 Mbaud`, `120 s`, `80 J` Cap)

Active hotspots shift across bands at `T/3` and `2T/3`, with deterministic `crc_fail`, `uart_drop`, and `adc_clipped` fault windows injected on identical timestamps for every policy.

| Policy | Info Rate (ΔI/s, mean ± std) | Info Rate 95% CI | Total ΔI (mean ± std) | Valid Coverage % | Overhead Tax % | Deadline Miss % | Info / Energy (ΔI/J) | Bytes Out (mean) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `0.500 ± 0.028` | `[0.489, 0.512]` | `59.85 ± 3.29` | `67.5 ± 1.1` | `29.3 ± 0.0` | `2.0 ± 0.8` | `1.105 ± 0.061` | `1,409,808` |
| `RoundRobin` | `0.501 ± 0.029` | `[0.489, 0.514]` | `60.06 ± 3.47` | `68.0 ± 0.9` | `29.3 ± 0.0` | `1.9 ± 0.7` | `1.108 ± 0.064` | `1,442,708` |
| `EDF` | `0.516 ± 0.022` | `[0.506, 0.525]` | `61.77 ± 2.69` | `67.0 ± 1.0` | `28.3 ± 0.7` | `0.8 ± 0.5` | `1.174 ± 0.054` | `1,390,112` |
| `UCB` | `0.787 ± 0.037` | `[0.771, 0.802]` | `94.37 ± 4.46` | `78.7 ± 3.7` | `18.7 ± 3.3` | `5.6 ± 0.7` | `2.199 ± 0.232` | `1,950,004` |

**Paired seed-by-seed differences (`N = 20`):**

| Comparison | Paired Mean ± Std | 95% Bootstrap CI |
| --- | ---: | ---: |
| `UCB_minus_FixedScan_info_per_s` | `+0.2873 ± 0.0367` | `[+0.2722, +0.3045]` |
| `UCB_minus_RoundRobin_info_per_s` | `+0.2858 ± 0.0322` | `[+0.2725, +0.2994]` |
| `UCB_minus_EDF_info_per_s` | `+0.2716 ± 0.0355` | `[+0.2552, +0.2853]` |
| `UCB_minus_FixedScan_info_per_j` | `+1.0939 ± 0.2148` | `[+0.9971, +1.1857]` |
| `EDF_minus_FixedScan_miss_rate_pct` | `-1.1982 ± 0.8188` | `[-1.5788, -0.8684]` |
| `EDF_minus_RoundRobin_miss_rate_pct` | `-1.1329 ± 0.8898` | `[-1.5166, -0.7540]` |

### 2.3 Bandwidth- & Energy-Constrained Regime (`115200` Baud, `120 s`, `55 J`, `450 KB` Cap)

At `115200` baud, each `16,380`-sample `sdr_iq` burst consumes `32,900 B` and `3.05 s` of serial transfer time, directly testing resource-aware $J(a)$ and hard byte/energy budget enforcement.

| Policy | Info Rate (ΔI/s, mean ± std) | Info Rate 95% CI | Total ΔI (mean ± std) | Valid Coverage % | Overhead Tax % | Deadline Miss % | Info / Energy (ΔI/J) | Bytes Out (mean) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `0.425 ± 0.030` | `[0.411, 0.437]` | `42.38 ± 3.02` | `49.0 ± 0.8` | `49.6 ± 0.0` | `15.2 ± 1.8` | `0.959 ± 0.068` | `449,852` |
| `RoundRobin` | `0.425 ± 0.031` | `[0.410, 0.437]` | `42.29 ± 3.08` | `49.2 ± 0.8` | `49.5 ± 0.0` | `14.9 ± 1.6` | `0.958 ± 0.070` | `449,852` |
| `EDF` | `0.445 ± 0.020` | `[0.437, 0.453]` | `42.35 ± 1.92` | `47.9 ± 1.0` | `50.8 ± 0.4` | `13.1 ± 4.5` | `1.019 ± 0.045` | `449,921` |
| `UCB` | `0.732 ± 0.042` | `[0.715, 0.749]` | `87.77 ± 4.98` | `89.2 ± 0.8` | `9.3 ± 0.2` | `5.7 ± 0.9` | `2.210 ± 0.233` | `350,599` |

**Paired seed-by-seed differences (`N = 20`):**

| Comparison | Paired Mean ± Std | 95% Bootstrap CI |
| --- | ---: | ---: |
| `UCB_minus_FixedScan_info_per_s` | `+0.3076 ± 0.0515` | `[+0.2861, +0.3293]` |
| `UCB_minus_RoundRobin_info_per_s` | `+0.3076 ± 0.0512` | `[+0.2832, +0.3312]` |
| `UCB_minus_EDF_info_per_s` | `+0.2870 ± 0.0478` | `[+0.2660, +0.3065]` |
| `UCB_minus_FixedScan_info_per_j` | `+1.2517 ± 0.2310` | `[+1.1483, +1.3433]` |
| `EDF_minus_FixedScan_miss_rate_pct` | `-2.1466 ± 4.9277` | `[-4.0770, -0.1071]` |
| `EDF_minus_RoundRobin_miss_rate_pct` | `-1.8373 ± 4.9487` | `[-3.7464, +0.4927]` |

### 2.4 Uniform Negative-Control Regime

Identical dwell (`0.50 s`), identical signal probability (`0.50`), and uniform rates across all five modalities.

| Policy | Info Rate (ΔI/s, mean ± std) | Info Rate 95% CI | Total ΔI (mean ± std) | Valid Coverage % | Overhead Tax % | Deadline Miss % | Info / Energy (ΔI/J) | Bytes Out (mean) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `0.381 ± 0.022` | `[0.372, 0.391]` | `45.72 ± 2.64` | `84.0 ± 0.8` | `14.5 ± 0.0` | `0.0 ± 0.0` | `0.828 ± 0.048` | `298,070` |
| `RoundRobin` | `0.381 ± 0.022` | `[0.371, 0.391]` | `45.72 ± 2.64` | `84.0 ± 0.8` | `14.5 ± 0.0` | `0.0 ± 0.0` | `0.828 ± 0.048` | `298,070` |
| `EDF` | `0.381 ± 0.021` | `[0.372, 0.390]` | `45.60 ± 2.54` | `83.8 ± 0.9` | `14.1 ± 0.2` | `0.0 ± 0.0` | `0.826 ± 0.046` | `297,297` |
| `UCB` | `0.399 ± 0.022` | `[0.389, 0.409]` | `47.79 ± 2.59` | `93.7 ± 0.9` | `4.3 ± 0.3` | `5.5 ± 1.0` | `0.835 ± 0.066` | `347,022` |

**Paired seed-by-seed differences (`N = 20`):**

| Comparison | Paired Mean ± Std | 95% Bootstrap CI |
| --- | ---: | ---: |
| `UCB_minus_FixedScan_info_per_s` | `+0.0177 ± 0.0227` | `[+0.0073, +0.0272]` |
| `UCB_minus_RoundRobin_info_per_s` | `+0.0177 ± 0.0227` | `[+0.0079, +0.0265]` |
| `UCB_minus_EDF_info_per_s` | `+0.0181 ± 0.0267` | `[+0.0058, +0.0286]` |
| `UCB_minus_FixedScan_info_per_j` | `+0.0070 ± 0.0585` | `[-0.0168, +0.0299]` |
| `EDF_minus_FixedScan_miss_rate_pct` | `+0.0000 ± 0.0000` | `[+0.0000, +0.0000]` |
| `EDF_minus_RoundRobin_miss_rate_pct` | `+0.0000 ± 0.0000` | `[+0.0000, +0.0000]` |

---

## 3. Three-State Observation Accounting (`signal` / `no_signal` vs `invalid_data` vs `unsampled`)

Totals summed across all `N = 20` traces per regime. Every `invalid_data` event (`crc_fail`, `uart_drop`, `adc_clipped`, `parser_error`) receives `realized_delta_i = 0.0`, is excluded from `valid_obs_time_s`, triggers consecutive-fault backoff, and is never folded into `no_signal`.

| Regime | Policy | `signal` | `no_signal` | `invalid_data` | `unsampled` Tasks (Total) |
| --- | --- | ---: | ---: | ---: | ---: |
| `stationary` | `FixedScan` | `1792` | `1786` | `62` | `0` |
| `stationary` | `RoundRobin` | `1819` | `1778` | `63` | `0` |
| `stationary` | `EDF` | `1955` | `1693` | `62` | `0` |
| `stationary` | `UCB` | `3522` | `1844` | `74` | `0` |
| `nonstationary_bursty` | `FixedScan` | `1692` | `1746` | `202` | `0` |
| `nonstationary_bursty` | `RoundRobin` | `1718` | `1759` | `183` | `0` |
| `nonstationary_bursty` | `EDF` | `1745` | `1647` | `332` | `0` |
| `nonstationary_bursty` | `UCB` | `4030` | `1405` | `177` | `0` |
| `bandwidth_constrained` | `FixedScan` | `1123` | `739` | `78` | `0` |
| `bandwidth_constrained` | `RoundRobin` | `1118` | `752` | `70` | `0` |
| `bandwidth_constrained` | `EDF` | `1123` | `632` | `67` | `0` |
| `bandwidth_constrained` | `UCB` | `4062` | `1143` | `72` | `0` |
| `uniform_control` | `FixedScan` | `2011` | `2017` | `72` | `0` |
| `uniform_control` | `RoundRobin` | `2011` | `2017` | `72` | `0` |
| `uniform_control` | `EDF` | `2014` | `1998` | `98` | `0` |
| `uniform_control` | `UCB` | `2214` | `2274` | `95` | `0` |

---

## 4. Walk Survey JSONL Adapter Replay (`examples/rc1_sample_session`)

Replayed `5` retained window/outcome records (`budget = 60.0 s`, channels `1, 6, 11`). Counterfactual caveat applies (`counterfactual_caveat = true`): offline replay of a recorded single-radio session exercises the schema adapter and policy mechanics rather than true on-air counterfactuals.

| Policy | Steps | Elapsed (s) | Info Rate (ΔI/s) | Total ΔI | Valid Coverage % | Deadline Miss % | `signal` / `no_signal` / `invalid_data` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `11` | `58.69` | `0.1389` | `8.154` | `93.7` | `81.8` | `11 / 0 / 0` |
| `RoundRobin` | `11` | `58.61` | `0.1391` | `8.153` | `93.8` | `81.8` | `11 / 0 / 0` |
| `EDF` | `11` | `58.61` | `0.1391` | `8.153` | `93.8` | `81.8` | `11 / 0 / 0` |
| `UCB` | `11` | `58.01` | `0.1417` | `8.219` | `94.8` | `54.5` | `11 / 0 / 0` |

---

## 5. Honest Operational Limits and Next Validation Steps

1. **Simulated trace boundary:** Multi-protocol regime traces are synthetic discrete-event models (`simulated = true`). Real RF environments exhibit correlated fading, co-channel interference, and burst timing that offline traces only approximate.
2. **Sub-GHz CC1101 calibration open:** Flipper CC1101 setup (`2.5 ms`), restore (`1.0 ms`), and power (`0.09 W`) figures are datasheet/engineering estimates until live reference-signal measurements on the Flipper Zero calibrate them.
3. **Field superiority gate unchanged:** Promoting any autonomous policy requires matched, randomized multi-location hardware trials (`>= 3` distinct locations, `>= 3` reliability-matched trials per arm, zero confounded UART loss) under [`AUTONOMOUS_AGENT_OPTIMIZATION.md`](../../AUTONOMOUS_AGENT_OPTIMIZATION.md) and [`docs/walk_survey.md`](../../docs/walk_survey.md).
