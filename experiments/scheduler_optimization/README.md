# Scheduler optimization — progress

Offline-first improvement of the auto-agent's channel scheduler. Each step is committed
separately and validated against retained evidence before any firmware change ships.

Reproduce anything here with `analysis/replay_scheduler.py` (a line-cited Python port of
`firmware/flipper_app/services/channel_scheduler.c`, needed because this machine has no host
C compiler or ARM emulator).

## Status

| Step | What | Outcome |
|---|---|---|
| 1 | Selection bugs: tie-break, rotation override, dead state | Shipped (`1e02614`). Moves 13/42 replayed decisions; correct hygiene, does not fix allocation. |
| 2 | Throughput reward → information-gain reward | Shipped (`de6fc09`). corr(new entities/s) −0.160 → +0.534. See `step2_reward_validation/`. |
| 3 | Per-channel mean + variance → UCB index | Not started. Now clearly the right next step: the reward is correct, so an uncertainty term has something sound to be uncertain about. |
| 4 | Scheduler decision trace in the window JSONL | Shipped: `choice_reason` is retained and `replay_scheduler.on_device_branch_usage()` reads it. Fresh trace reviewed in [`fresh_trace_2026-12-10.md`](fresh_trace_2026-12-10.md); no policy tuning. |

## The blocking finding

On-device, the scheduler reached its **score branch 0 times in 92 retained windows**:

```
no-candidates        67
unvisited-observed   25
score-coverage        0
coverage-rotation     0
```

Reproduce the device-versus-replay split on the six retained verification windows:

```bash
python analysis/replay_scheduler.py \
  experiments/scheduler_optimization/step2_hardware_verification/windows_63.jsonl
```

The replay reaches `score-coverage` 5 times on the same sequence, while the device reaches it
0 times. That is a model/device reachability gap, not evidence that the score branch is better;
the replay policy is not promoted until fresh traces and matched field data say so.

So all the scoring machinery — yield, novelty, exploration, the EMA — has never influenced a
channel choice on real data. Two causes:

1. Most scheduler-driven windows have **no candidate channels at all**, because candidates
   come from `observe()` on telemetry and a fresh session starts empty.
2. Otherwise the **unvisited branch always wins**: `observe()` keeps adding candidate channels
   faster than `mark_visit()` retires them.

Steps 2 and 3 improve the reward and the selection rule, but neither makes the score branch
reachable. Step 4 (trace) plus a candidate-population fix are the prerequisite.

## Verified facts (all from retained evidence)

- Pre-Step-2 reward tracked throughput, not information: r = −0.160 against new entities/s,
  r = +0.993 against mgmt+data frames/s.
- Post-Step-2 reward: r = +0.534 against new entities/s, r = +0.445 against throughput.
- Novelty was already only 0.2% of the mean reward (yield 98.4%) — but mean share is not
  influence; the terms that decide the ranking are the ones with variance.
- Sessions re-init the scheduler on every app start, so replay must reset per `session_id`.
- Non-scheduler actions (EAPOL manual, deauth lab) choose their channel from the
  owned-target allowlist, so their dwell must be excluded from any scheduler-allocation
  measurement.
