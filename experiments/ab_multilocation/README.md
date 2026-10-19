# Multi-location A/B — survey policy

This directory holds the randomised multi-location A/B that the roadmap calls for
(`AUTONOMOUS_AGENT_OPTIMIZATION.md` §9.1 experiment A, §9.3). Its purpose is to answer one
question honestly:

> Does the belief-driven **adaptive** survey policy discover more of the environment per unit time
> than the **v0.8 periodic baseline**, once run order is randomised across locations?

## Arms

| Arm | Action | What it runs |
| --- | --- | --- |
| `adaptive` | `Auto` | belief-driven action/channel/dwell selection |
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
`health{rx_bytes, uart_dropped, parser_errors}` totals (system robustness).

## Honest reporting rule

A win is claimed **only** when the bootstrap 95% confidence interval of
`(adaptive − baseline)` in new BSSIDs/min excludes zero. Anything else is reported as
**inconclusive — not yet a win**. A single location is a pilot, not proof.

The analyzer enforces this wording; do not override it by hand.

## Status

**Harness ready; the experiment has not been run yet.** No "beats baseline" claim exists until at
least three locations have been collected and the pooled CI excludes zero.
