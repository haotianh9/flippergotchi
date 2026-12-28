# R9 Multi-Protocol Passive Sensing Scheduler Simulation (2026-12-25)

> **SIMULATED (`"simulated": true`) — NOT live RF measurements.**
> Synthetic discrete-event benchmark only. Do **not** cite these numbers as
> hardware discovery wins or on-air cellular/Wi-Fi performance.

Companion: [`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md) §8.7 (R9)
& §8.9 (utility / (obs + overhead)); [`r2_unified_2026-12-25.md`](r2_unified_2026-12-25.md)
(measured S3 lease transition latencies).

## 1. Model & Verified Parameters

Tool: [`analysis/radio_os_scheduler.py`](../../analysis/radio_os_scheduler.py) (stdlib-only,
schema `fg-r9-scheduler-sim-v1`, `"simulated": true`).
Tests: [`tests/test_radio_os_scheduler.py`](../../tests/test_radio_os_scheduler.py) (**6/6 OK**).

Single shared ESP32-S3 RF chain with **strict exclusive non-overlap** enforced after every
simulated run (`_verify_exclusive_non_overlap`):

| Modality | Acquire (ms) | Release (ms) | Total switch overhead (ms) | Basis |
| --- | ---: | ---: | ---: | --- |
| `wifi_rx` | 8.0 | 3.0 | 11.0 | Measured S3 warm `WIFI_RX` lease (`r2_unified_2026-12-25.md`: ~7.6–8.5 / ~3.10 ms) |
| `sdr_rx` | 4.0 | 0.2 | 4.2 | Measured S3 warm `SDR_RX` lease (`r2_unified_2026-12-25.md`: ~3.85 / ~0.22 ms) |
| `lte_pss` | 5.0 | 0.5 | 5.5 | Modeled R6 PSS lease transition overhead |

When `adaptive` stays on the same `(modality, slot)`, it models a minimal `0.5 ms` settle
instead of full teardown/reacquire. Policies compared at matched `60 s` wall-clock budget
across `5` paired random seeds (`0..4`):

- **`adaptive`**: decayed-EMA utility + staleness bonus + UCB exploration divided by `(dwell + overhead)` seconds.
- **`round_robin`**: fixed cyclic order across all 7 slots (`wifi_rx`, `sdr_rx`, `lte_pss`).
- **`wifi_only`**: fixed cyclic order across `wifi_rx` slots only (zero SDR/LTE observation).

## 2. Results (60 s budget, 5 seeds, `"simulated": true`)

Reproduce:
```bash
python analysis/radio_os_scheduler.py --budget-s 60 --seeds 5 --json-out tmp/r9_scheduler_sim_2026-12-25.json
```

| Environment | Policy | Mean utility/s ± stdev | Range [min, max] | Mean coverage | Adaptive Δ vs baseline |
| --- | --- | ---: | ---: | ---: | ---: |
| `mixed_dynamic` | `adaptive` | **3.0208 ± 0.3234** | [2.5263, 3.5396] | 95.19% | — |
| `mixed_dynamic` | `round_robin` | 1.7622 ± 0.1662 | [1.4901, 1.9324] | 91.45% | **+71.42%** |
| `mixed_dynamic` | `wifi_only` | 1.4438 ± 0.0693 | [1.3375, 1.5418] | 91.60% | **+109.23%** |
| `lte_sparse` | `adaptive` | **4.1884 ± 0.5250** | [3.6340, 5.0255] | 95.21% | — |
| `lte_sparse` | `round_robin` | 0.9681 ± 0.1441 | [0.8537, 1.2413] | 91.45% | **+332.64%** |
| `lte_sparse` | `wifi_only` | 0.2919 ± 0.0498 | [0.2080, 0.3390] | 91.60% | **+1334.87%** |
| `uniform_control` *(negative control)* | `adaptive` | 1.2871 ± 0.1559 | [1.1260, 1.5683] | 94.21% | — |
| `uniform_control` *(negative control)* | `round_robin` | 1.2552 ± 0.1461 | [1.0935, 1.5204] | 91.44% | +2.54% |
| `uniform_control` *(negative control)* | `wifi_only` | 1.1857 ± 0.1413 | [1.0197, 1.4268] | 87.91% | +8.55% |

Seed-0 `adaptive` modality time shares:
- `mixed_dynamic`: `wifi_rx 29.59%`, `sdr_rx 35.37%`, `lte_pss 35.04%`
- `lte_sparse`: `wifi_rx 20.54%`, `sdr_rx 20.02%`, `lte_pss 59.44%`
- `uniform_control`: `wifi_rx 40.94%`, `sdr_rx 31.47%`, `lte_pss 27.59%`

<a name="3-honest-limitations--what-this-does-not-prove"></a>

## 3. Limitations

- Synthetic Poisson/burst arrivals and assigned `info_value` weights favor heterogeneous
  environments by construction; the `uniform_control` negative control confirms the gain
  collapses to `+2.54%` (coverage savings from fewer full teardowns) when all slots are equal.
- Does not model missed real-world deadlines, real LTE/NR subframe timing, multipath fading,
  AGC settling, or Flipper UART framing backpressure.
- R9 hardware acceptance requires R8 completion plus preregistered matched multi-location
  on-device A/B trials (§8.7–8.9), **not** this simulator.
