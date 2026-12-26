# R9 Simulation-vs-Silicon Matched A/B Comparison (`USCHED` vs `r9_hardware_replay.py`, 2026-12-26)

- **Firmware:** `unified-r9-0` Lab TX-gated BLE (`C:\fg\b_unified_s3_r9_lab`, `849,712 B`, `f52412d7...`), flashed zero-touch over Flipper `COM5` ↔ `COM6` bridge (`45.95 s` @ `230400` baud).
- **Source transcript:** `tmp/r9_lab_validation_2026-12-26/r9_usched_ab.log` (gitignored; companion hardware report: [r9_lab_tx_and_ondevice_sched_2026-12-26.md](r9_lab_tx_and_ondevice_sched_2026-12-26.md)).
- **Analysis tool:** `analysis/analyze_r9_ondevice_ab.py` (`--log tmp/r9_lab_validation_2026-12-26/r9_usched_ab.log --json-out tmp/r9_lab_validation_2026-12-26/r9_ab_comparison.json --markdown`).
- **Provenance boundary:** Columns labeled **Meas.** are **`measured_on_silicon`** (`"simulated": false`); columns labeled **Sim.** are **`"simulated": true`**, `"parameter_source": "measured_s3_hardware"` (`analysis/r9_hardware_replay.py`, `5` paired seeds at matched `budget_s=15.0`).
- **Sanitization:** Zero SSIDs, MAC/BSSID addresses, advertising payloads, passphrases, or raw IQ captures.

## 1. Summary Table (`budget_ms=15000`, `12/12` Live Runs)

Total live runs: **12** | All OK / `guard_ok`: **True** | Total CSI ramp hits: **0** | Any heap drift: **False** (`heap_start=122,704 -> heap_end=122,704 B`, `heap_delta=0 B` on every run)

| Profile | Policy | Runs | Meas. Leases (min–max) | Meas. Dwell % | Sim. Dwell % | Δ Dwell % | Meas. Ov % | Meas. Misses | Sim. Misses/run | Δ Misses | Meas. Util/s | Heap Δ (B) | Ramp Hits |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `4service` | `edf` | 3 | `57.0` (`57–57`) | `91.10` | `93.80` | `-2.70` | `8.60` | `0.00` | `0.00` | `+0.00` | `27.87` | `0` | `0` |
| `4service` | `rr` | 3 | `47.0` (`47–47`) | `91.50` | `93.77` | `-2.27` | `8.20` | `0.00` | `0.00` | `+0.00` | `26.24` | `0` | `0` |
| `4service` | `ucb` | 3 | `931.3` (`867–974`) | `18.13` | `94.40` | `-76.27` | `80.87` | `1.33` | `2.00` | `-0.67` | `79.40` | `0` | `0` |
| `6service` | `edf` | 1 | `57.0` (`57–57`) | `92.40` | `94.53` | `-2.13` | `7.30` | `1.00` | `1.00` | `+0.00` | `30.70` | `0` | `0` |
| `6service` | `rr` | 1 | `49.0` (`49–49`) | `94.00` | `95.28` | `-1.28` | `5.80` | `7.00` | `8.00` | `-1.00` | `21.76` | `0` | `0` |
| `6service` | `ucb` | 1 | `937.0` (`937–937`) | `17.80` | `94.31` | `-76.51` | `81.10` | `1.00` | `4.40` | `-3.40` | `77.69` | `0` | `0` |

## 2. Raw Per-Run `USCHED` Breakdown (`svc_steps = wifi,sdr,ble,csi,lte,nr`)

| Profile | Policy | Elapsed (ms) | Steps | Dwell (ms) | Ov (ms) | Misses | Utility (x100) | `svc_steps` |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `4service` | `rr` #1 | `15,195` | `47` | `13,912` | `1,248` | `0` | `39,830` | `12,12,12,11,0,0` |
| `4service` | `rr` #2 | `15,195` | `47` | `13,912` | `1,248` | `0` | `36,425` | `12,12,12,11,0,0` |
| `4service` | `rr` #3 | `15,197` | `47` | `13,912` | `1,251` | `0` | `43,375` | `12,12,12,11,0,0` |
| `4service` | `edf` #1 | `15,390` | `57` | `14,022` | `1,335` | `0` | `48,900` | `12,22,11,12,0,0` |
| `4service` | `edf` #2 | `15,389` | `57` | `14,022` | `1,334` | `0` | `40,285` | `12,22,11,12,0,0` |
| `4service` | `edf` #3 | `15,389` | `57` | `14,022` | `1,334` | `0` | `39,490` | `12,22,11,12,0,0` |
| `4service` | `ucb` #1 | `15,001` | `867` | `3,559` | `11,315` | `3` | `119,430` | `6,859,1,1,0,0` |
| `4service` | `ucb` #2 | `15,013` | `953` | `2,449` | `12,425` | `1` | `119,510` | `2,949,1,1,0,0` |
| `4service` | `ucb` #3 | `15,008` | `974` | `2,171` | `12,690` | `0` | `118,560` | `1,971,1,1,0,0` |
| `6service` | `rr` | `15,178` | `49` | `14,268` | `893` | `7` | `33,030` | `9,8,8,8,8,8` |
| `6service` | `edf` | `15,376` | `57` | `14,219` | `1,127` | `1` | `47,200` | `10,19,9,10,5,4` |
| `6service` | `ucb` | `15,002` | `937` | `2,677` | `12,169` | `1` | `116,555` | `1,932,1,1,1,1` |

## 3. Key Findings & Follow-Up Items

1. **`rr` and `edf` validate the R9 replay model tightly:**
   - Dwell % agrees within **`-1.28%` to `-2.70%`** (consistent small unmodeled FreeRTOS/UART/guard overhead across ~50 leases).
   - Deadline-miss predictions match **exactly (`+0.00`)** on `4service` (`rr=0`, `edf=0`) and `6service` `edf` (`1`), and within `-1.00` on `6service` `rr` (`7` vs `8`).
   - On `6service` (`+ LTE 12-burst / NR 8-burst`), **`edf` cuts deadline misses by 86% (`7 -> 1`)** while sustaining **`92.40%` active dwell** and `+41%` utility/s (`30.70` vs `21.76`).
2. **Real-hardware sim-to-real catch on `ucb` (`-76.3%` to `-76.5%` dwell delta):**
   - `analysis/r9_hardware_replay.py` assumed consecutive same-slot `ucb` leases skip PHY teardown (`0.5 ms` settle). On real silicon, `cmd_usched` executes full `sdr_rx_run()` teardown/reacquire on every step (~`13.1 ms` wall overhead per `1 ms` burst; `12,690 ms / 971 ≈ 13.1 ms`), so **`ucb` thrashed `859–971` SDR bursts in `15 s` (`80.9–81.1%` overhead tax)**.
   - **Follow-up (`r9-1`):** Add a real persistent-session fast path (or minimum per-service cooldown / actual measured `~13.1 ms` SDR step overhead in `r9_hardware_replay.py` and `utility_x100` normalized to real wall step time) so `ucb` cannot starve Wi-Fi/BLE/CSI/cellular slots.
3. **`USCHED_SELFTEST` `edf=0` root cause (fixture bug, not scheduler bug):**
   - In `components/radio_kernel/radio_kernel.c`, at `t=3600` in `rk_sched_selftest()`, slot `1` (`last_end=2100, dl=1500`) has slack `3600 - (3600 + 1) = -1` (overdue), whereas slot `2` (`last_end=0, dl=4000`) has slack `4000 - (3600 + 400) = 0`. `sched_pick_next(RK_POLICY_EDF, ...)` correctly selected slot `1` (more urgent); the selftest assertion mistakenly checked `edf_pick == 2U`.
   - **Follow-up (`r9-1`):** Fix the `edf_pick` test vector in `rk_sched_selftest()` (keeping `deadline_edf` urgency ordering intact).
4. **Zero-drift robustness:** Even through **`974` consecutive RF transitions in `15 s`**, `unified-r9-0` held **`heap_delta=0 B` (`122,704 -> 122,704 B`), `guard_ok=1`, and `ramp_hits=0`** across all 12 runs.

## 4. `unified-r9-1` Verification Addendum (`r9-0` vs `r9-1` Live Silicon)

After fixing `rk_sched_selftest()` (`last_end[1] = 3000;`) and adding duty-efficiency scaling (`eff = actual_dwell / step_wall_ms`) + `cooldown = (age_ratio < 0.25f) ? age_ratio * 4.0f : 1.0f` in `components/radio_kernel/radio_kernel.c`, `unified-r9-1` (`1a4dbcfb...`, `850,000 B`) was flashed zero-touch (`47.68 s` @ `230400`) and re-benchmarked on the identical `12 × 15 s` schedule (`tmp/runs/2026-12-s3-unified/r9_1_validation_2026-12-26/r9_1_tx_and_sched.log`; companion report: [r9_1_consistent_fw_validation_2026-12-26.md](r9_1_consistent_fw_validation_2026-12-26.md)).

- **`USCHED_SELFTEST`:** **`ok=1 parse=1 rr=1 edf=1 ucb=1 deadline=1`** (fixed from `ok=0 edf=0`).
- **Health (12/12):** `ok=1`, `guard_ok=1`, **`ramp_hits=0`**, **`heap_delta=0 B`** (`122,704 -> 122,704 B`).

| Profile | Policy | `r9-0` Dwell % | **`r9-1` Dwell %** | Sim. Dwell % | `r9-1` Δ Dwell % | `r9-1` Ov % | `r9-1` Leases | `r9-1` Misses | `r9-1` Util/s |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `4service` | `edf` | `91.10` | **`91.00`** | `93.80` | `-2.80` | `8.70` | `57.0` | **`0.00`** | `53.26` |
| `4service` | `rr` | `91.50` | **`91.40`** | `93.77` | `-2.37` | `8.20` | `47.0` | **`0.00`** | `30.52` |
| `4service` | `ucb` | `18.13` | **`94.33`** | `94.40` | **`-0.07`** | **`5.37`** | **`41.0`** | `4.00` | **`80.31`** |
| `6service` | `edf` | `92.40` | **`92.40`** | `94.53` | `-2.13` | `7.30` | `57.0` | **`1.00`** | **`102.36`** |
| `6service` | `rr` | `94.00` | **`93.90`** | `95.28` | `-1.38` | `5.90` | `49.0` | `7.00` | `71.60` |
| `6service` | `ucb` | `17.80` | **`96.00`** | `94.31` | **`+1.69`** | **`3.70`** | **`40.0`** | `3.00` | `85.66` |

- **Result:** The sim-to-real `ucb` gap closed completely — **`4service` `ucb` moved from `-76.27%` to `-0.07%` vs replay** (`18.13% -> 94.33%` dwell, `80.87% -> 5.37%` overhead, balanced `svc_steps=18..19, 3..4, 4..7, 12..15`), and **`6service` `ucb` reached `96.00%` dwell** (`3.70%` overhead, down from `81.10%`).
