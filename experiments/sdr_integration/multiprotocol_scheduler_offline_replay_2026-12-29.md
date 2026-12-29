# Multi-Protocol Autonomous Observation Scheduler — Offline Replay Report (2026-12-29)

**Offline simulation & replay study — NOT live RF field evidence.** Across `N = 20` paired deterministic traces per regime (`budget = 120 s`, `5` modalities: Wi-Fi, BLE, SDR IQ, Cellular, Sub-GHz), in the stationary regime unconstrained `UCB` gains `+0.191` info/s over `FixedScan` (95% CI `[+0.177, +0.205]`) at `5.1%` deadline misses, while `ucb_fair` gains `+0.124` info/s (95% CI `[+0.114, +0.133]`) while cutting deadline misses to `0.26%`; under non-stationary shifts and injected faults `UCB` gains `+0.287` info/s and `ucb_fair` gains `+0.138` info/s with `1.49%` misses; under the `115200`-baud / `450 KB` / `55 J` constrained budget `UCB` gains `+0.308` info/s (Jain `0.543`), while `ucb_fair` gains `+0.131` info/s, lowers deadline misses from `15.2%` (`FixedScan`) to `6.86%`, and lifts Jain fairness to `0.712`. Root-cause audit of `uniform_control` confirms that `UCB`'s `+0.0177` info/s gain at `5.52%` misses came from heterogeneous switching-overhead batching (`setup_frac` `12.30%` -> `1.97%`) and a priori modality weights (`0.85–1.35`), not RF signal-density advantage; `ucb_fair` cuts those misses to `0.11%`, and under the matched-overhead symmetric negative control (`uniform_matched_overhead`), both `UCB` (`-0.0062`, 95% CI `[-0.0158, +0.0030]`) and `ucb_fair` (`-0.0055`, 95% CI `[-0.0172, +0.0057]`, `0.00%` misses) show zero gain. Every injected CRC/UART/clipping fault remains isolated in `invalid_data` and never contaminates `no_signal` counts.

> **Methodological scope:** This offline replay validates scheduler software mechanics, 3-state belief accounting (`signal`/`no_signal` vs `unsampled` vs `invalid_data`), deadline/fairness constraints (`ucb_fair`), switching-overhead decomposition, and calibrated hardware resource modeling. It does **not** establish on-air field superiority and does **not** replace randomized multi-location paired field trials (`>= 3` locations, `>= 3` reliability-matched trials per arm) required by [`AUTONOMOUS_AGENT_OPTIMIZATION.md`](../../AUTONOMOUS_AGENT_OPTIMIZATION.md) and [`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md).

---

## 1. Model, Calibrated Hardware Resource Provenance, and Reproduction

Each candidate receive-only observation task is parameterized as $a = (m, f, B, \tau)$ across five modalities (`wifi`, `ble`, `sdr_iq`, `cellular`, `subghz`). Hard passive-only (`rx_only = True`) and resource-budget (`time`, `energy`, `bytes_out`) constraints filter candidates into the feasible set $\mathcal{A}_{\text{feas}}$ before policy selection. The adaptive objective scores candidates by expected information rate:

$$J(a) = \frac{\mathbb{E}[\Delta I(a)]}{t_{\text{setup}}(a) + t_{\text{obs}}(a) + t_{\text{restore}}(a)}$$

where $\mathbb{E}[\Delta I(a)]$ combines staleness-discounted per-modality normalized discovery value, exact Beta-Bernoulli predictive entropy reduction, and UCB exploration with consecutive-fault backoff on `invalid_data`. Five policies are compared on identical paired traces:

- `FixedScan`: deterministic static sweep without same-slot fastpath skipping.
- `RoundRobin`: cyclic equal-visit schedule with same-slot fastpath enabled.
- `EDF`: earliest-deadline-first urgency dispatch with fault backoff.
- `UCB`: unconstrained greedy maximization of $J(a)$ (no deadline or cross-modality coverage floor).
- `ucb_fair` (`UCB-Constrained`): maximizes $J(a)$ subject to (1) exact EDF slack-stealing admissibility with a one-retry fault cushion and byte-budget overload pacing, plus (2) a per-modality coverage fairness floor (`>= 65%` of cross-modality mean visits per task).

### Hardware Calibration Provenance Table

Built-in defaults (`built_in_s3_m26_develop_defaults`); external live measurements plug in directly via `--calibration-json <path>` and `HardwareResourceModel.from_calibration_json(path)`.

| Modality | RF Chain | Provenance | `t_setup` (ms) | `t_restore` (ms) | Active / Overhead Power (W) | Source & Notes |
| --- | --- | --- | ---: | ---: | --- | --- |
| `wifi` | `esp32s3` | `measured` | `8.432` (+ `300.0` ch settle) | `3.096` + UART tail | `0.55 / 0.35` | [`r2_unified_2026-12-25.md`](r2_unified_2026-12-25.md); firmware/flipper_app/services/app_config.h |
| `ble` | `esp32s3` | `measured` | `40.835` | `10.000` + UART tail | `0.48 / 0.35` | [`r8_2_s3_hw_validation_2026-12-25.md`](r8_2_s3_hw_validation_2026-12-25.md) |
| `sdr_iq` | `esp32s3` | `measured` | `3.850` | `0.310` + `3,052` (`115200`) / `358` (`1 Mbaud`) | `0.62 / 0.42` | [`develop_alpha2_walk_iq_qual_2026-12-28.md`](develop_alpha2_walk_iq_qual_2026-12-28.md) (32,760 B in 3.039 s @ 115200) |
| `cellular` | `esp32s3` | `measured` | `3.850` | `0.310` + `CELL_SUM` tail | `0.65 / 0.42` | [`r8_2_s3_hw_validation_2026-12-25.md`](r8_2_s3_hw_validation_2026-12-25.md) (ULTE_SCAN 423.988 ms, UNR_SCAN 127.589 ms) |
| `subghz` | `flipper_cc1101` | **`modeled`** | `2.500` | `1.000` (local, `0` UART) | `0.09 / 0.07` | CC1101 datasheet wake/PLL settle + idle/sleep estimate; pending Flipper CC1101 reference measurement |

Fixed a priori modality discovery weights (`analysis/multiprotocol_scheduler.py`): `wifi=1.00`, `ble=0.85`, `sdr_iq=1.15`, `cellular=1.35`, `subghz=1.00` (set identically to `1.00` in `uniform_matched_overhead`). Cross-modality fairness uses Jain's index $J_{\text{Jain}} = (\sum_m r_m)^2 / (M \sum_m r_m^2)$ over per-task valid visit rates $r_m$ across all present modalities.

### Reproduction Command

```powershell
python -B tools/run_multiprotocol_replay.py --seeds 20 --budget-s 120 --base-seed 20261229 --regimes stationary,nonstationary_bursty,bandwidth_constrained,uniform_control,uniform_matched_overhead --walk-input examples/rc1_sample_session --walk-budget-s 60
```

Configuration: `seeds_per_regime = 20`, `base_seed = 20261229`, `budget_s = 120.0 s`, 95% confidence intervals computed via deterministic `1,000`-resample percentile bootstrap.

---

## 2. Multi-Regime Offline Replay Results (`N = 20` Paired Traces per Regime)

### 2.1 Stationary Heterogeneous Regime (`1 Mbaud`, `120 s`, `80 J` Cap)

Nine tasks across all five modalities with static heterogeneous signal rates and `1–3%` baseline fault probability.

| Policy | Info Rate (ΔI/s, mean ± std) | Info Rate 95% CI | Valid Cov % | Setup / Obs / Restore % | Switches | Deadline Miss % | Jain Fairness | Info/J | Bytes Out |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `0.479 ± 0.015` | `[0.473, 0.486]` | `69.7 ± 0.6` | `16.93 / 70.66 / 12.40` | `181.0` | `0.22 ± 0.33` | `0.9994` | `1.059` | `1,409,808` |
| `RoundRobin` | `0.483 ± 0.015` | `[0.477, 0.490]` | `69.8 ± 0.6` | `16.64 / 70.67 / 12.70` | `182.0` | `0.16 ± 0.36` | `0.9994` | `1.067` | `1,442,708` |
| `EDF` | `0.506 ± 0.018` | `[0.498, 0.513]` | `70.9 ± 0.7` | `16.34 / 71.98 / 11.68` | `182.1` | `0.00 ± 0.00` | `0.9812` | `1.146` | `1,343,807` |
| `UCB` | `0.670 ± 0.036` | `[0.655, 0.686]` | `79.5 ± 2.2` | `3.18 / 80.59 / 16.23` | `106.3` | `5.10 ± 0.84` | `0.7342` | `1.861` | `1,977,483` |
| `ucb_fair` (`UCB-Constrained`) | `0.603 ± 0.024` | `[0.591, 0.612]` | `74.4 ± 1.0` | `13.06 / 75.48 / 11.46` | `170.4` | `0.26 ± 0.32` | `0.8586` | `1.492` | `1,376,966` |

**Mean per-modality valid coverage ratio (valid obs time / elapsed wall time) and step share:**

| Policy | `wifi` cov / step | `ble` cov / step | `sdr_iq` cov / step | `cellular` cov / step | `subghz` cov / step |
| --- | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `40.9% / 34.1%` | `9.9% / 11.0%` | `1.6% / 22.0%` | `6.8% / 11.0%` | `10.4% / 22.0%` |
| `RoundRobin` | `41.0% / 33.9%` | `9.9% / 10.9%` | `1.7% / 22.4%` | `6.9% / 10.9%` | `10.4% / 21.9%` |
| `EDF` | `39.9% / 32.8%` | `11.0% / 12.0%` | `1.5% / 20.3%` | `5.6% / 8.9%` | `12.8% / 26.0%` |
| `UCB` | `15.0% / 8.6%` | `14.0% / 10.4%` | `2.2% / 19.5%` | `12.8% / 13.5%` | `35.7% / 48.0%` |
| `ucb_fair` (`UCB-Constrained`) | `31.3% / 22.3%` | `10.2% / 9.7%` | `1.5% / 17.2%` | `8.5% / 11.5%` | `23.0% / 39.3%` |

**Paired seed-by-seed differences (`N = 20`):**

| Comparison | Paired Mean ± Std | 95% Bootstrap CI |
| --- | ---: | ---: |
| `UCB_minus_FixedScan_info_per_s` | `+0.1910 ± 0.0329` | `[+0.1767, +0.2050]` |
| `UCB_minus_RoundRobin_info_per_s` | `+0.1870 ± 0.0358` | `[+0.1712, +0.2032]` |
| `UCB_minus_EDF_info_per_s` | `+0.1642 ± 0.0450` | `[+0.1439, +0.1819]` |
| `UCB_minus_FixedScan_info_per_j` | `+0.8019 ± 0.1515` | `[+0.7387, +0.8643]` |
| `UCB_minus_FixedScan_miss_rate_pct` | `+4.8828 ± 0.9504` | `[+4.4607, +5.2934]` |
| `ucb_fair_minus_FixedScan_info_per_s` | `+0.1236 ± 0.0230` | `[+0.1139, +0.1334]` |
| `ucb_fair_minus_RoundRobin_info_per_s` | `+0.1195 ± 0.0282` | `[+0.1076, +0.1314]` |
| `ucb_fair_minus_EDF_info_per_s` | `+0.0968 ± 0.0296` | `[+0.0835, +0.1088]` |
| `ucb_fair_minus_UCB_info_per_s` | `-0.0675 ± 0.0349` | `[-0.0819, -0.0522]` |
| `ucb_fair_minus_UCB_miss_rate_pct` | `-4.8444 ± 0.7903` | `[-5.1687, -4.5193]` |
| `ucb_fair_minus_UCB_jain_fairness` | `+0.1244 ± 0.0494` | `[+0.1039, +0.1469]` |
| `ucb_fair_minus_FixedScan_info_per_j` | `+0.4328 ± 0.0730` | `[+0.4023, +0.4643]` |
| `EDF_minus_FixedScan_miss_rate_pct` | `-0.2197 ± 0.3286` | `[-0.3844, -0.0824]` |
| `EDF_minus_RoundRobin_miss_rate_pct` | `-0.1639 ± 0.3590` | `[-0.3279, -0.0273]` |

### 2.2 Non-Stationary Bursty Regime with Regime Shifts & Injected Faults (`1 Mbaud`, `120 s`, `80 J` Cap)

Active hotspots shift across bands at `T/3` and `2T/3`, with deterministic `crc_fail`, `uart_drop`, and `adc_clipped` fault windows injected on identical timestamps for every policy.

| Policy | Info Rate (ΔI/s, mean ± std) | Info Rate 95% CI | Valid Cov % | Setup / Obs / Restore % | Switches | Deadline Miss % | Jain Fairness | Info/J | Bytes Out |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `0.500 ± 0.028` | `[0.489, 0.512]` | `67.5 ± 1.1` | `16.93 / 70.66 / 12.40` | `181.0` | `1.95 ± 0.79` | `0.9983` | `1.105` | `1,409,808` |
| `RoundRobin` | `0.501 ± 0.029` | `[0.489, 0.515]` | `68.0 ± 0.9` | `16.64 / 70.67 / 12.70` | `182.0` | `1.89 ± 0.70` | `0.9989` | `1.108` | `1,442,708` |
| `EDF` | `0.516 ± 0.022` | `[0.506, 0.525]` | `67.0 ± 1.0` | `16.17 / 71.75 / 12.08` | `175.2` | `0.75 ± 0.51` | `0.9751` | `1.174` | `1,390,112` |
| `UCB` | `0.787 ± 0.037` | `[0.771, 0.802]` | `78.7 ± 3.7` | `2.81 / 81.28 / 15.90` | `77.7` | `5.59 ± 0.71` | `0.6798` | `2.199` | `1,950,004` |
| `ucb_fair` (`UCB-Constrained`) | `0.638 ± 0.022` | `[0.627, 0.647]` | `72.5 ± 1.6` | `13.14 / 75.55 / 11.31` | `172.4` | `1.49 ± 0.76` | `0.8250` | `1.586` | `1,366,562` |

**Mean per-modality valid coverage ratio (valid obs time / elapsed wall time) and step share:**

| Policy | `wifi` cov / step | `ble` cov / step | `sdr_iq` cov / step | `cellular` cov / step | `subghz` cov / step |
| --- | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `39.5% / 34.1%` | `9.8% / 11.0%` | `1.5% / 22.0%` | `6.8% / 11.0%` | `9.9% / 22.0%` |
| `RoundRobin` | `39.8% / 33.9%` | `9.8% / 10.9%` | `1.6% / 22.4%` | `6.9% / 10.9%` | `9.9% / 21.9%` |
| `EDF` | `38.0% / 32.7%` | `10.5% / 11.6%` | `1.3% / 20.9%` | `5.2% / 8.3%` | `12.1% / 26.5%` |
| `UCB` | `16.1% / 9.2%` | `10.7% / 7.9%` | `2.1% / 18.6%` | `13.5% / 14.2%` | `36.4% / 50.1%` |
| `ucb_fair` (`UCB-Constrained`) | `30.8% / 22.3%` | `8.5% / 8.0%` | `1.4% / 16.7%` | `8.7% / 11.7%` | `23.2% / 41.3%` |

**Paired seed-by-seed differences (`N = 20`):**

| Comparison | Paired Mean ± Std | 95% Bootstrap CI |
| --- | ---: | ---: |
| `UCB_minus_FixedScan_info_per_s` | `+0.2873 ± 0.0367` | `[+0.2722, +0.3045]` |
| `UCB_minus_RoundRobin_info_per_s` | `+0.2858 ± 0.0322` | `[+0.2725, +0.2994]` |
| `UCB_minus_EDF_info_per_s` | `+0.2716 ± 0.0355` | `[+0.2552, +0.2853]` |
| `UCB_minus_FixedScan_info_per_j` | `+1.0939 ± 0.2148` | `[+0.9971, +1.1857]` |
| `UCB_minus_FixedScan_miss_rate_pct` | `+3.6392 ± 1.2095` | `[+3.0452, +4.1157]` |
| `ucb_fair_minus_FixedScan_info_per_s` | `+0.1378 ± 0.0230` | `[+0.1279, +0.1472]` |
| `ucb_fair_minus_RoundRobin_info_per_s` | `+0.1363 ± 0.0173` | `[+0.1285, +0.1431]` |
| `ucb_fair_minus_EDF_info_per_s` | `+0.1221 ± 0.0198` | `[+0.1137, +0.1305]` |
| `ucb_fair_minus_UCB_info_per_s` | `-0.1495 ± 0.0309` | `[-0.1630, -0.1373]` |
| `ucb_fair_minus_UCB_miss_rate_pct` | `-4.0980 ± 1.0777` | `[-4.5526, -3.6507]` |
| `ucb_fair_minus_UCB_jain_fairness` | `+0.1452 ± 0.0549` | `[+0.1236, +0.1685]` |
| `ucb_fair_minus_FixedScan_info_per_j` | `+0.4804 ± 0.0497` | `[+0.4591, +0.5006]` |
| `EDF_minus_FixedScan_miss_rate_pct` | `-1.1982 ± 0.8188` | `[-1.5515, -0.8433]` |
| `EDF_minus_RoundRobin_miss_rate_pct` | `-1.1329 ± 0.8898` | `[-1.4889, -0.7806]` |

### 2.3 Bandwidth- & Energy-Constrained Regime (`115200` Baud, `120 s`, `55 J`, `450 KB` Cap)

At `115200` baud, each `16,380`-sample `sdr_iq` burst consumes `32,900 B` and `3.05 s` of serial transfer time, directly testing resource-aware $J(a)$, byte-budget pacing, and hard byte/energy caps.

| Policy | Info Rate (ΔI/s, mean ± std) | Info Rate 95% CI | Valid Cov % | Setup / Obs / Restore % | Switches | Deadline Miss % | Jain Fairness | Info/J | Bytes Out |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `0.425 ± 0.030` | `[0.411, 0.437]` | `49.0 ± 0.8` | `12.12 / 50.42 / 37.46` | `96.0` | `15.21 ± 1.77` | `0.9339` | `0.959` | `449,852` |
| `RoundRobin` | `0.425 ± 0.031` | `[0.412, 0.437]` | `49.2 ± 0.8` | `11.94 / 50.52 / 37.54` | `96.0` | `14.90 ± 1.62` | `0.9359` | `0.958` | `449,852` |
| `EDF` | `0.445 ± 0.020` | `[0.437, 0.454]` | `47.9 ± 1.0` | `11.60 / 49.20 / 39.20` | `89.3` | `13.06 ± 4.51` | `0.9298` | `1.019` | `449,921` |
| `UCB` | `0.732 ± 0.042` | `[0.715, 0.749]` | `89.2 ± 0.8` | `3.03 / 90.66 / 6.32` | `64.4` | `5.74 ± 0.91` | `0.5426` | `2.210` | `350,599` |
| `ucb_fair` (`UCB-Constrained`) | `0.556 ± 0.036` | `[0.541, 0.572]` | `56.5 ± 2.8` | `9.64 / 58.09 / 32.27` | `98.8` | `6.86 ± 2.69` | `0.7123` | `1.397` | `449,914` |

**Mean per-modality valid coverage ratio (valid obs time / elapsed wall time) and step share:**

| Policy | `wifi` cov / step | `ble` cov / step | `sdr_iq` cov / step | `cellular` cov / step | `subghz` cov / step |
| --- | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `28.7% / 38.1%` | `7.7% / 13.4%` | `0.5% / 12.4%` | `4.8% / 12.4%` | `7.2% / 23.7%` |
| `RoundRobin` | `28.9% / 38.1%` | `7.7% / 13.4%` | `0.5% / 12.4%` | `4.8% / 12.4%` | `7.3% / 23.7%` |
| `EDF` | `28.0% / 37.8%` | `7.6% / 13.4%` | `0.5% / 13.2%` | `3.7% / 9.4%` | `8.0% / 26.2%` |
| `UCB` | `17.1% / 10.1%` | `14.3% / 11.0%` | `0.1% / 0.8%` | `13.5% / 15.0%` | `44.3% / 63.1%` |
| `ucb_fair` (`UCB-Constrained`) | `22.5% / 22.5%` | `7.0% / 9.2%` | `0.4% / 8.0%` | `6.7% / 12.7%` | `19.8% / 47.6%` |

**Paired seed-by-seed differences (`N = 20`):**

| Comparison | Paired Mean ± Std | 95% Bootstrap CI |
| --- | ---: | ---: |
| `UCB_minus_FixedScan_info_per_s` | `+0.3076 ± 0.0515` | `[+0.2861, +0.3293]` |
| `UCB_minus_RoundRobin_info_per_s` | `+0.3076 ± 0.0512` | `[+0.2832, +0.3312]` |
| `UCB_minus_EDF_info_per_s` | `+0.2870 ± 0.0478` | `[+0.2660, +0.3065]` |
| `UCB_minus_FixedScan_info_per_j` | `+1.2517 ± 0.2310` | `[+1.1483, +1.3433]` |
| `UCB_minus_FixedScan_miss_rate_pct` | `-9.4671 ± 2.1931` | `[-10.4751, -8.5416]` |
| `ucb_fair_minus_FixedScan_info_per_s` | `+0.1310 ± 0.0396` | `[+0.1137, +0.1499]` |
| `ucb_fair_minus_RoundRobin_info_per_s` | `+0.1311 ± 0.0422` | `[+0.1141, +0.1484]` |
| `ucb_fair_minus_EDF_info_per_s` | `+0.1104 ± 0.0399` | `[+0.0922, +0.1273]` |
| `ucb_fair_minus_UCB_info_per_s` | `-0.1766 ± 0.0336` | `[-0.1905, -0.1624]` |
| `ucb_fair_minus_UCB_miss_rate_pct` | `+1.1240 ± 3.1914` | `[-0.1873, +2.5570]` |
| `ucb_fair_minus_UCB_jain_fairness` | `+0.1697 ± 0.0500` | `[+0.1489, +0.1899]` |
| `ucb_fair_minus_FixedScan_info_per_j` | `+0.4379 ± 0.1019` | `[+0.3922, +0.4814]` |
| `EDF_minus_FixedScan_miss_rate_pct` | `-2.1466 ± 4.9277` | `[-4.0213, +0.2328]` |
| `EDF_minus_RoundRobin_miss_rate_pct` | `-1.8373 ± 4.9487` | `[-3.9474, +0.3646]` |

### 2.4 Heterogeneous-Overhead Uniform Control (`uniform_control`)

Identical dwell (`0.50 s`), identical signal probability (`0.50`), and uniform latent rates across all five modalities, retaining real heterogeneous S3/CC1101 switching costs and a priori modality value weights (`0.85–1.35`).

| Policy | Info Rate (ΔI/s, mean ± std) | Info Rate 95% CI | Valid Cov % | Setup / Obs / Restore % | Switches | Deadline Miss % | Jain Fairness | Info/J | Bytes Out |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `0.381 ± 0.022` | `[0.372, 0.391]` | `84.0 ± 0.8` | `12.30 / 85.51 / 2.19` | `204.0` | `0.00 ± 0.00` | `0.9997` | `0.828` | `298,070` |
| `RoundRobin` | `0.381 ± 0.022` | `[0.372, 0.390]` | `84.0 ± 0.8` | `12.30 / 85.51 / 2.19` | `204.0` | `0.00 ± 0.00` | `0.9997` | `0.828` | `298,070` |
| `EDF` | `0.381 ± 0.021` | `[0.372, 0.390]` | `83.8 ± 0.9` | `11.96 / 85.86 / 2.19` | `199.6` | `0.00 ± 0.00` | `0.9999` | `0.826` | `297,297` |
| `UCB` | `0.399 ± 0.022` | `[0.390, 0.408]` | `93.7 ± 0.9` | `1.97 / 95.70 / 2.33` | `61.2` | `5.52 ± 1.04` | `0.9206` | `0.835` | `347,022` |
| `ucb_fair` (`UCB-Constrained`) | `0.393 ± 0.027` | `[0.381, 0.404]` | `90.0 ± 1.0` | `5.92 / 91.91 / 2.17` | `124.2` | `0.11 ± 0.20` | `0.9687` | `0.834` | `318,126` |

**Mean per-modality valid coverage ratio (valid obs time / elapsed wall time) and step share:**

| Policy | `wifi` cov / step | `ble` cov / step | `sdr_iq` cov / step | `cellular` cov / step | `subghz` cov / step |
| --- | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `16.9% / 20.0%` | `16.6% / 20.0%` | `16.8% / 20.0%` | `16.9% / 20.0%` | `16.8% / 20.0%` |
| `RoundRobin` | `16.9% / 20.0%` | `16.6% / 20.0%` | `16.8% / 20.0%` | `16.9% / 20.0%` | `16.8% / 20.0%` |
| `EDF` | `16.6% / 19.7%` | `16.9% / 20.5%` | `16.8% / 19.9%` | `16.9% / 20.1%` | `16.6% / 19.9%` |
| `UCB` | `11.9% / 12.7%` | `17.8% / 19.0%` | `20.0% / 21.3%` | `24.7% / 26.5%` | `19.3% / 20.5%` |
| `ucb_fair` (`UCB-Constrained`) | `14.9% / 16.7%` | `17.0% / 18.8%` | `17.6% / 19.5%` | `21.9% / 24.4%` | `18.6% / 20.6%` |

**Paired seed-by-seed differences (`N = 20`):**

| Comparison | Paired Mean ± Std | 95% Bootstrap CI |
| --- | ---: | ---: |
| `UCB_minus_FixedScan_info_per_s` | `+0.0177 ± 0.0227` | `[+0.0073, +0.0272]` |
| `UCB_minus_RoundRobin_info_per_s` | `+0.0177 ± 0.0227` | `[+0.0079, +0.0265]` |
| `UCB_minus_EDF_info_per_s` | `+0.0181 ± 0.0267` | `[+0.0058, +0.0286]` |
| `UCB_minus_FixedScan_info_per_j` | `+0.0070 ± 0.0585` | `[-0.0168, +0.0299]` |
| `UCB_minus_FixedScan_miss_rate_pct` | `+5.5206 ± 1.0356` | `[+5.0637, +5.9555]` |
| `ucb_fair_minus_FixedScan_info_per_s` | `+0.0112 ± 0.0294` | `[-0.0013, +0.0239]` |
| `ucb_fair_minus_RoundRobin_info_per_s` | `+0.0112 ± 0.0294` | `[-0.0018, +0.0248]` |
| `ucb_fair_minus_EDF_info_per_s` | `+0.0116 ± 0.0296` | `[-0.0016, +0.0246]` |
| `ucb_fair_minus_UCB_info_per_s` | `-0.0065 ± 0.0276` | `[-0.0172, +0.0053]` |
| `ucb_fair_minus_UCB_miss_rate_pct` | `-5.4070 ± 1.1131` | `[-5.8676, -4.9226]` |
| `ucb_fair_minus_UCB_jain_fairness` | `+0.0480 ± 0.0373` | `[+0.0308, +0.0640]` |
| `ucb_fair_minus_FixedScan_info_per_j` | `+0.0059 ± 0.0548` | `[-0.0179, +0.0296]` |
| `EDF_minus_FixedScan_miss_rate_pct` | `+0.0000 ± 0.0000` | `[+0.0000, +0.0000]` |
| `EDF_minus_RoundRobin_miss_rate_pct` | `+0.0000 ± 0.0000` | `[+0.0000, +0.0000]` |

### 2.5 Matched-Overhead Symmetric Negative Control (`uniform_matched_overhead`)

Identical dwell (`0.50 s`), identical signal probability (`0.50`), identical unit modality weights (`1.00`), and strictly matched overhead (`20 ms` setup, `10 ms` restore, `0 ms` same-slot switching delta, `512 B`, identical power) across all five modalities.

| Policy | Info Rate (ΔI/s, mean ± std) | Info Rate 95% CI | Valid Cov % | Setup / Obs / Restore % | Switches | Deadline Miss % | Jain Fairness | Info/J | Bytes Out |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `0.375 ± 0.019` | `[0.367, 0.383]` | `92.6 ± 0.9` | `3.77 / 94.34 / 1.89` | `225.0` | `0.00 ± 0.00` | `0.9996` | `0.763` | `115,712` |
| `RoundRobin` | `0.375 ± 0.019` | `[0.367, 0.383]` | `92.6 ± 0.9` | `3.77 / 94.34 / 1.89` | `225.0` | `0.00 ± 0.00` | `0.9996` | `0.763` | `115,712` |
| `EDF` | `0.374 ± 0.025` | `[0.363, 0.385]` | `92.5 ± 0.9` | `3.77 / 94.34 / 1.89` | `220.6` | `0.00 ± 0.00` | `0.9999` | `0.760` | `115,712` |
| `UCB` | `0.369 ± 0.016` | `[0.362, 0.376]` | `92.6 ± 0.8` | `3.77 / 94.34 / 1.89` | `80.5` | `5.58 ± 1.34` | `0.9667` | `0.751` | `115,712` |
| `ucb_fair` (`UCB-Constrained`) | `0.370 ± 0.021` | `[0.360, 0.378]` | `92.4 ± 0.9` | `3.77 / 94.34 / 1.89` | `136.4` | `0.00 ± 0.00` | `0.9864` | `0.752` | `115,712` |

**Mean per-modality valid coverage ratio (valid obs time / elapsed wall time) and step share:**

| Policy | `wifi` cov / step | `ble` cov / step | `sdr_iq` cov / step | `cellular` cov / step | `subghz` cov / step |
| --- | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `18.9% / 20.4%` | `18.5% / 19.9%` | `18.4% / 19.9%` | `18.4% / 19.9%` | `18.3% / 19.9%` |
| `RoundRobin` | `18.9% / 20.4%` | `18.5% / 19.9%` | `18.4% / 19.9%` | `18.4% / 19.9%` | `18.3% / 19.9%` |
| `EDF` | `18.3% / 19.7%` | `18.7% / 20.1%` | `18.5% / 20.1%` | `18.6% / 20.1%` | `18.4% / 20.0%` |
| `UCB` | `18.1% / 19.5%` | `19.3% / 20.8%` | `18.7% / 20.0%` | `17.8% / 19.4%` | `18.8% / 20.4%` |
| `ucb_fair` (`UCB-Constrained`) | `18.2% / 19.7%` | `18.5% / 19.9%` | `19.1% / 20.6%` | `18.1% / 19.7%` | `18.5% / 20.0%` |

**Paired seed-by-seed differences (`N = 20`):**

| Comparison | Paired Mean ± Std | 95% Bootstrap CI |
| --- | ---: | ---: |
| `UCB_minus_FixedScan_info_per_s` | `-0.0062 ± 0.0225` | `[-0.0158, +0.0030]` |
| `UCB_minus_RoundRobin_info_per_s` | `-0.0062 ± 0.0225` | `[-0.0161, +0.0040]` |
| `UCB_minus_EDF_info_per_s` | `-0.0046 ± 0.0252` | `[-0.0158, +0.0065]` |
| `UCB_minus_FixedScan_info_per_j` | `-0.0126 ± 0.0459` | `[-0.0336, +0.0043]` |
| `UCB_minus_FixedScan_miss_rate_pct` | `+5.5751 ± 1.3422` | `[+5.0000, +6.1505]` |
| `ucb_fair_minus_FixedScan_info_per_s` | `-0.0055 ± 0.0265` | `[-0.0172, +0.0057]` |
| `ucb_fair_minus_RoundRobin_info_per_s` | `-0.0055 ± 0.0265` | `[-0.0170, +0.0042]` |
| `ucb_fair_minus_EDF_info_per_s` | `-0.0040 ± 0.0311` | `[-0.0177, +0.0095]` |
| `ucb_fair_minus_UCB_info_per_s` | `+0.0006 ± 0.0299` | `[-0.0125, +0.0129]` |
| `ucb_fair_minus_UCB_miss_rate_pct` | `-5.5751 ± 1.3422` | `[-6.1504, -4.9999]` |
| `ucb_fair_minus_UCB_jain_fairness` | `+0.0198 ± 0.0283` | `[+0.0085, +0.0322]` |
| `ucb_fair_minus_FixedScan_info_per_j` | `-0.0112 ± 0.0539` | `[-0.0336, +0.0114]` |
| `EDF_minus_FixedScan_miss_rate_pct` | `+0.0000 ± 0.0000` | `[+0.0000, +0.0000]` |
| `EDF_minus_RoundRobin_miss_rate_pct` | `+0.0000 ± 0.0000` | `[+0.0000, +0.0000]` |

---

## 3. Root-Cause Audit: Why `UCB` Gained Info/s with `~5.5%` Misses in `uniform_control`

In the original `uniform_control` regime, all five modalities share identical latent RF activity (`p = 0.50`, `4.0` events/s, `25`-entity novelty pool, `0.50 s` dwell, `10.0 s` deadline), yet unconstrained `UCB` achieved `+0.0177` info/s over `FixedScan` (95% CI `[+0.0073, +0.0272]`) while incurring `5.52%` deadline misses. Decomposing wall-clock overhead (`setup_frac`, `obs_frac`, `restore_frac`), switch counts, and per-modality step shares identifies three concrete causes:

1. **Heterogeneous switching overhead and same-slot dwell batching:** Under the calibrated ESP32-S3/CC1101 resource model, switching into `wifi_ch6` costs `308.4 ms` setup+settle, whereas staying on `wifi_ch6` drops setup to `2.0 ms` (`t_total` drops from `~0.812 s` to `~0.503 s`, inflating $J(a)$ by `1.61×`); `ble_adv` costs `50.8 ms` on switch vs `12.0 ms` same-slot, while `subghz_433` (`3.5 ms`) and `cell_lte_b1` (`6.8 ms`) switch almost for free. `FixedScan` and `RoundRobin` switch on `204.0` steps (`setup_frac = 12.30%`, `obs_frac = 85.51%`), whereas unconstrained `UCB` batches contiguous dwells (`61.2` switches), collapsing `setup_frac` to `1.97%` and expanding `obs_frac` to `95.70%`.
2. **A priori modality value weight asymmetry:** `MODALITY_VALUE_WEIGHTS` assigns `cellular = 1.35`, `sdr_iq = 1.15`, `wifi = 1.00`, `subghz = 1.00`, and `ble = 0.85`. Combined with lower switching overhead on `cellular`/`sdr_iq`, unconstrained `UCB` shifts step share away from high-setup `wifi` (`12.7%`) toward `cellular` (`26.5%`) and `sdr_iq` (`21.3%`), lowering Jain fairness from `0.9997` to `0.9206`.
3. **Missing deadline and coverage constraints in unconstrained `UCB`:** Multi-step dwell batching without slack tracking routinely leaves idle modalities unvisited past their `10.0 s` deadline (`5.52%` misses). Adding EDF slack-stealing and the modality coverage floor in `ucb_fair` cuts misses from `5.52%` to `0.11%` and lifts Jain fairness to `0.9687`.

Removing switching-overhead asymmetry and modality-weight asymmetry in `uniform_matched_overhead` eliminates the spurious gain completely:

| Control Regime | Policy | Info Rate (ΔI/s) | Δ vs `FixedScan` (95% CI) | Setup / Obs / Restore % | Switches | Deadline Miss % | Jain Fairness |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `uniform_control` *(het. overhead)* | `FixedScan` | `0.3814` | baseline | `12.30 / 85.51 / 2.19` | `204.0` | `0.00%` | `0.9997` |
| `uniform_control` *(het. overhead)* | `UCB` | `0.3991` | `+0.0177` (`[+0.0073, +0.0272]`) | `1.97 / 95.70 / 2.33` | `61.2` | `5.52%` | `0.9206` |
| `uniform_control` *(het. overhead)* | `ucb_fair` | `0.3927` | `+0.0112` (`[-0.0013, +0.0239]`) | `5.92 / 91.91 / 2.17` | `124.2` | `0.11%` | `0.9687` |
| `uniform_matched_overhead` *(sym.)* | `FixedScan` | `0.3751` | baseline | `3.77 / 94.34 / 1.89` | `225.0` | `0.00%` | `0.9996` |
| `uniform_matched_overhead` *(sym.)* | `UCB` | `0.3689` | `-0.0062` (`[-0.0158, +0.0030]`) | `3.77 / 94.34 / 1.89` | `80.5` | `5.58%` | `0.9667` |
| `uniform_matched_overhead` *(sym.)* | `ucb_fair` | `0.3695` | `-0.0055` (`[-0.0172, +0.0057]`) | `3.77 / 94.34 / 1.89` | `136.4` | `0.00%` | `0.9864` |

In `uniform_matched_overhead`, every policy experiences identical `3.77% / 94.34% / 1.89%` setup/obs/restore fractions, both `UCB` and `ucb_fair` have 95% info/s difference CIs spanning `0.0` (with tiny non-positive means expected under concave diminishing novelty), and `ucb_fair` eliminates unconstrained `UCB`'s random-streak deadline misses (`5.58%` -> `0.00%`).

---

## 4. Three-State Observation Accounting (`signal` / `no_signal` vs `invalid_data` vs `unsampled`)

Totals summed across all `N = 20` traces per regime. Every `invalid_data` event (`crc_fail`, `uart_drop`, `adc_clipped`, `parser_error`) receives `realized_delta_i = 0.0`, is excluded from `valid_obs_time_s`, triggers consecutive-fault backoff, and is never folded into `no_signal`.

| Regime | Policy | `signal` | `no_signal` | `invalid_data` | `unsampled` Tasks (Total) |
| --- | --- | ---: | ---: | ---: | ---: |
| `stationary` | `FixedScan` | `1792` | `1786` | `62` | `0` |
| `stationary` | `RoundRobin` | `1819` | `1778` | `63` | `0` |
| `stationary` | `EDF` | `1955` | `1693` | `62` | `0` |
| `stationary` | `UCB` | `3522` | `1844` | `74` | `0` |
| `stationary` | `ucb_fair` | `2640` | `1570` | `71` | `0` |
| `nonstationary_bursty` | `FixedScan` | `1692` | `1746` | `202` | `0` |
| `nonstationary_bursty` | `RoundRobin` | `1718` | `1759` | `183` | `0` |
| `nonstationary_bursty` | `EDF` | `1745` | `1647` | `332` | `0` |
| `nonstationary_bursty` | `UCB` | `4030` | `1405` | `177` | `0` |
| `nonstationary_bursty` | `ucb_fair` | `2600` | `1578` | `184` | `0` |
| `bandwidth_constrained` | `FixedScan` | `1123` | `739` | `78` | `0` |
| `bandwidth_constrained` | `RoundRobin` | `1118` | `752` | `70` | `0` |
| `bandwidth_constrained` | `EDF` | `1123` | `632` | `67` | `0` |
| `bandwidth_constrained` | `UCB` | `4062` | `1143` | `72` | `0` |
| `bandwidth_constrained` | `ucb_fair` | `1808` | `704` | `87` | `0` |
| `uniform_control` | `FixedScan` | `2011` | `2017` | `72` | `0` |
| `uniform_control` | `RoundRobin` | `2011` | `2017` | `72` | `0` |
| `uniform_control` | `EDF` | `2014` | `1998` | `98` | `0` |
| `uniform_control` | `UCB` | `2214` | `2274` | `95` | `0` |
| `uniform_control` | `ucb_fair` | `2125` | `2186` | `92` | `0` |
| `uniform_matched_overhead` | `FixedScan` | `2202` | `2235` | `83` | `0` |
| `uniform_matched_overhead` | `RoundRobin` | `2202` | `2235` | `83` | `0` |
| `uniform_matched_overhead` | `EDF` | `2211` | `2220` | `89` | `0` |
| `uniform_matched_overhead` | `UCB` | `2181` | `2257` | `82` | `0` |
| `uniform_matched_overhead` | `ucb_fair` | `2186` | `2242` | `92` | `0` |

---

## 5. Walk Survey JSONL Adapter Replay (`examples/rc1_sample_session`)

Replayed `5` retained window/outcome records (`budget = 60.0 s`, channels `1, 6, 11`). Counterfactual caveat applies (`counterfactual_caveat = true`): offline replay of a recorded single-radio session exercises the schema adapter and policy mechanics rather than true on-air counterfactuals.

| Policy | Steps | Elapsed (s) | Info Rate (ΔI/s) | Total ΔI | Setup / Obs / Restore % | Valid Cov % | Deadline Miss % | `signal` / `no_signal` / `invalid_data` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `FixedScan` | `11` | `58.69` | `0.1389` | `8.154` | `5.78 / 93.71 / 0.51` | `93.7` | `81.8` | `11 / 0 / 0` |
| `RoundRobin` | `11` | `58.61` | `0.1391` | `8.153` | `5.64 / 93.84 / 0.51` | `93.8` | `81.8` | `11 / 0 / 0` |
| `EDF` | `11` | `58.61` | `0.1391` | `8.153` | `5.64 / 93.84 / 0.51` | `93.8` | `81.8` | `11 / 0 / 0` |
| `UCB` | `11` | `58.01` | `0.1417` | `8.219` | `4.68 / 94.82 / 0.51` | `94.8` | `54.5` | `11 / 0 / 0` |
| `ucb_fair` (`UCB-Constrained`) | `11` | `58.61` | `0.1391` | `8.153` | `5.64 / 93.84 / 0.51` | `93.8` | `81.8` | `11 / 0 / 0` |

---

## 6. Operational Limits and Next Validation Steps

1. **Simulated trace boundary:** Multi-protocol regime traces are synthetic discrete-event models (`simulated = true`). Real RF environments exhibit correlated fading, co-channel interference, and burst timing that offline traces only approximate.
2. **Live hardware calibration hook ready:** `HardwareResourceModel.from_calibration_json(path)` and `--calibration-json` accept measured ESP32-S3 `115200` / `1 Mbaud` transfer, setup, and restore timings plus future Flipper CC1101 Sub-GHz measurements with per-modality `measured` / `modeled` provenance tags. Until live Flipper CC1101 reference measurements replace the `modeled` Sub-GHz row, `subghz` timings remain engineering estimates.
3. **Field superiority gate unchanged:** Promoting any autonomous policy (`UCB` or `ucb_fair`) requires matched, randomized multi-location hardware trials (`>= 3` distinct locations, `>= 3` reliability-matched trials per arm, zero confounded UART loss) under [`AUTONOMOUS_AGENT_OPTIMIZATION.md`](../../AUTONOMOUS_AGENT_OPTIMIZATION.md) and [`docs/walk_survey.md`](../../docs/walk_survey.md).
