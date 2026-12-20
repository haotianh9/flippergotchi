# Fresh scheduler decision evidence — 2026-12-10

## Purpose

Measure where the on-device scheduler actually reaches each branch **before** changing policy.
No thresholds, intervals, eligibility flags or reward weights were changed as a result of this
evidence.

## Sources

1. Retained six-window verification sample:
   `experiments/scheduler_optimization/step2_hardware_verification/windows_63.jsonl`
2. Fresh 30-minute passive Walk:
   ignored raw bundle `experiments/walk_survey/devrun_2026-12-10_223806_Walk`;
   sanitized report `experiments/walk_survey/reports/walk_soak_2026-12-10/walk_bundle_report.md`.
3. Short 60 s smoke run used only to validate the launch path:
   `experiments/walk_survey/devrun_2026-12-10_223640_Walk`.

## Commands

```bash
python analysis/replay_scheduler.py \
  experiments/scheduler_optimization/step2_hardware_verification/windows_63.jsonl

python tools/report_walk_bundle.py \
  experiments/walk_survey/devrun_2026-12-10_223806_Walk \
  --out-dir experiments/walk_survey/reports/walk_soak_2026-12-10
```

`walk-survey-passive` is now recognized as a scheduler-driven strategy so replay can process
Walk Survey windows. This changes replay coverage only, not the scheduler policy.

## Measurements

| Sample | Windows | On-device `choice_reason` | Score branch on device | Score branch in replay |
|---|---:|---|---:|---:|
| Retained six-window sample | 6 | `no-candidates` 1, `unvisited-observed` 5 | 0/6 | 5/6 |
| 60 s smoke Walk | 4 | `no-candidates` 1, `unvisited-observed` 3 | 0/4 | replay unavailable (0 driven decisions) |
| 30 min passive Walk | 107 | `no-candidates` 1, `unvisited-observed` 11, `score-coverage` 95 | 95/107 | 106/106 decisions |

On the 30-minute run, replay agreed with the device's next-channel choice on 5/106 comparable
decisions (4.7%). The replay branch usage is therefore not a drop-in description of the current
device behavior.

## Interpretation

- The old claim "the device never reaches the score branch" is true only for the retained
  six-window sample and the short smoke run. The longer passive Walk reaches it often.
- Replay and device branch distributions still disagree substantially. Before any policy tuning,
  collect more passive traces, keep `choice_reason` in every scheduler-window file, and compare
  using matched action sets, time budgets and UART reliability.
- The 30-minute run hit the RX queue cap (peak 2051 / 2048) and 135,889 cumulative dropped bytes.
  Its A/B crossover result is exploratory and fails the reliability gate; it cannot support an
  adaptive-versus-baseline claim.
- Early stopping remains offline-only. The firmware marginal-value floor stays OFF.

## Next evidence gate

Do not tune the scheduler until there are traces from more than one stable site with:

- the same enabled action set and dwell budgets,
- comparable observation time per arm,
- no queue-cap saturation in the paired windows, and
- on-device `choice_reason` preserved alongside replay output for the same window IDs.
