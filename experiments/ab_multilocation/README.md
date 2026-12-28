# Multi-location A/B — survey policy

This directory holds the randomised multi-location A/B that the roadmap calls for
(`AUTONOMOUS_AGENT_OPTIMIZATION.md` §9.1 experiment A, §9.3). The experiment asks:

> Does the belief-driven **adaptive** survey policy discover more of the environment per unit time
> than the **v0.8 periodic baseline**, once run order is randomised across locations?

## Arms

| Arm | Action | What it runs |
| --- | --- | --- |
| `adaptive` | `Auto` | belief-driven action/dwell selection on the scheduler-chosen channel |
| `baseline` | `Bench` | v0.8 periodic scheduler (`benchmark_mode`, no belief) |

Both arms run through the same launcher and are stopped at the **same wall-clock budget**, so the
comparison is fixed-budget, not fixed-cycle.

## Protocol

1. **Pick a location label** (e.g. `home-living-room`, `office-desk`, `cafe-window`). Run the harness
   once per location, without moving the device mid-trial.
2. **Fixed budget** per trial (start with `120` s).
3. **Randomised, balanced order**: the harness builds `N` adaptive + `N` baseline trials and shuffles
   them with a seed. This is mandatory — otherwise time-of-day traffic drift masquerades as a policy
   difference.
4. **At least 3 locations**, at least **5 trials per arm per location** for a first read. More is
   better; report `n` everywhere.
5. **Do not cherry-pick.** Include failed/empty trials in the manifest; the analyzer counts them.

## Run

```bash
# one bundle per location (repeat for each location)
python tools/run_ab_trials.py \
  --location "home-living-room" \
  --trials-per-arm 5 \
  --budget-seconds 120 \
  --seed 7 \
  --control-port COM5

# aggregate every bundle under the directory (or pass individual ab_* dirs)
python analysis/analyze_ab_trials.py experiments/ab_multilocation
```

Outputs:

- `ab_<timestamp>_<location>/manifest.json` — trial order, arms, run dirs, failures.
- `experiments/ab_multilocation/ab_summary.json` — per-bundle + pooled metrics and CIs.
- `ab_<timestamp>_<location>/ab_report.md` — human-readable comparison with the verdict.

## Metrics

Primary: **new BSSIDs per minute** (`novelty` summed from the outcome records ÷ budget minutes).

Secondary, from the same outcome stream: cycles, telemetry events, execution mix
(`completed/stopped/timeout/error`), observation mix (`valid/empty/failed`), and the Phase-1
`health{rx_bytes, uart_dropped, rx_consumed, rx_callbacks, rx_queue_peak, rx_max_chunk, parser_errors}` totals (system robustness).

`analyze_ab_trials.py` additionally pairs the k-th adaptive trial with the k-th baseline trial
inside each location (`pair_id`, derived for older manifests) and reports a cluster bootstrap that
resamples locations first, then pairs. This is supplementary evidence: the verdict still uses the
trial-level CI, the ≥3-location gate and the reliability gate. New manifests from
`run_ab_trials.py` record `comparison_scope`, `git_head`, a config SHA-256 and the control port;
the historical bundle predates that metadata and is reported as `not declared`.

## Acceptance criteria

<a name="honest-reporting-rule"></a>

The adaptive policy establishes a discovery advantage when the bootstrap 95% confidence interval of
`(adaptive − baseline)` in new BSSIDs/min excludes zero, the pooled trials cover at least
three distinct locations with ≥3 trials per arm, **and** the arms have comparable UART
reliability. A positive CI at one or two locations is reported as **pilot signal only — not a
discovery win**. If one arm drops UART bytes and the other does not, the analyzer appends
`UART reliability confounded` to the verdict; the difference may reflect overflow avoidance as much
as policy quality. Do not override either rule by hand.

## Status

**1 of 3 locations collected.** First bundle `ab_2026-11-08_174420_home-desk` (2026-11-08, COM5,
seed 7, 3 trials/arm at 60 s, order `baseline → adaptive → baseline → baseline → adaptive →
adaptive`, 6/6 trials succeeded): adaptive 62.0 vs baseline 53.0 new BSSIDs/min, +9.00, 95% CI
[+5.33, +13.00]. Verdict: **pilot signal only — not a discovery win** (1/3 locations). The baseline
arm also produced 3 `execution:error` records with `uart_dropped` 1374–2182, which is the first
hardware observation of the Phase-1 RX-overflow branch. Because **all** baseline trials dropped
bytes and **none** of the adaptive trials did, the summary additionally marks the comparison
`UART reliability confounded`; the +9 figure cannot isolate algorithm quality from avoiding
overflow. `ab_summary.json` also carries `reliability_strata.drop_free`; here it has adaptive n=3,
baseline n=0, so **no policy-only confidence interval exists**. The paired within-location
difference is also +9.00 BSSID/min (3 pairs, cluster 95% CI [+6.00, +12.00]), which is still one
location and still reliability-confounded.

Still needed: two more locations at ≥3 trials/arm each with matched UART reliability (120 s budget
recommended), then pool with `analysis/analyze_ab_trials.py experiments/ab_multilocation`. Use
`--data-root <dir>` if the raw captures are relocated. Establishing an advantage requires a pooled CI that excludes zero across those locations and matched UART reliability. Raw `devrun_*`
trial captures are ignored by git; the manifest, report and pooled summary are retained. Manifests
store `run_dir` relative to their bundle (`run_dir_style: bundle-relative`) so the summary is
reproducible from another clone once captures are restored.

## UART health audit

`analysis/audit_uart_health.py` reconstructs per-cycle RX/drop deltas from the retained outcome
records. [`uart_health_audit.md`](uart_health_audit.md) and `uart_health_audit.json` are committed.
All three baseline trials first dropped bytes in the **Packet Sniffer** cycle (cycle 5,
9.7–10.3 kB/s, 1,374–2,182 bytes dropped each); adaptive trials dropped none. The audit explicitly
lists missing evidence (per-byte sequence numbers, RX-buffer occupancy, SD and host-stream rates),
so burst-level causation remains unresolved. The audit supports the UART-health analysis; the synthetic ESP32-to-Flipper throughput test addresses the remaining question. The firmware now records
`rx_consumed`, `rx_callbacks`, `rx_queue_peak` and `rx_max_chunk` for the next capture; those
counters are build-verified only, so the committed audit still reports RX-buffer occupancy as
missing for the **historical 2026-11-08 logs** until a new hardware run exists. The audit tool
detects the fields automatically.

### 2026-11-20 hardware validation (Experiment 1)

The new counters have since been validated on real hardware (COM5, git HEAD `aa5eeae`) across the
12-trial matrix in the
[2026-11-20 roadmap](../../docs/next_experiments_2026-11-20.md):
[`uart_diagnostics.md`](../uart_diagnostics_2026-11-20/uart_diagnostics.md) and
`uart_diagnostics.json` are committed. All four counters appeared in real outcome records; low/medium
traffic stayed drop-free with queue peaks ≤137 bytes, while all six Packet Sniffer trials (fixed ch1)
hit the 2048-byte RX cap and dropped 1,165–4,033 bytes with byte conservation intact. This attributes
the historical baseline drops to RX-buffer saturation but does **not** change the A/B verdict: the
pilot remains 1/3 locations and reliability-confounded. It does not by itself separate a sustained
average-rate limit from short bursts or a slow consumer thread — the synthetic framed UART test
(Experiment 2) is still outstanding.

## Marginal-value stop calibration

`analysis/calibrate_marginal_floor.py` replays the retained outcomes and simulates the firmware's
low-value streak rule without enabling it. The generated
[`marginal_floor_calibration.md`](ab_2026-11-08_174420_home-desk/marginal_floor_calibration.md)
and JSON report show that no candidate floor/streak pair passes the conservative gate on this
pilot: safer settings retained discoveries but saved too little time, while settings that saved
time lost too much coverage. The firmware default (`AUTO_MARGINAL_FLOOR_X100=0`) therefore stays
off. This is an offline screening result, not evidence about rare events in new environments.
