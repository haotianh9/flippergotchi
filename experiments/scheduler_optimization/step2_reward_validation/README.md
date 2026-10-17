# Step 2 — reward validation (offline)

Validates the information-gain reward against the pre-Step-2 reward, on the retained
window evidence.

Reproduce:

```
python analysis/replay_scheduler.py --validate-reward <pull_dir> [<pull_dir> ...]
```

## Result (92 retained windows, state-free reward terms)

| candidate | corr(new entities/s) | corr(stations/s) | corr(throughput/s) |
|---|---:|---:|---:|
| v1 — pre-Step-2 (novelty + throughput) | **−0.160** | +0.753 | **+0.993** |
| v2 — current C (information only) | **+0.534** | +0.745 | **+0.445** |
| v1 novelty + 0.5 diversity | +0.329 | +0.877 | +0.556 |
| v1 novelty only | +0.999 | −0.164 | −0.221 |

## Reading

- The pre-Step-2 reward was **throughput, not information**: r = −0.160 against new
  entities while r = +0.993 against management+data frames per second. Raw frame
  volume decided the channel allocation.
- v2 more than reverses the primary alignment (−0.160 → +0.534) and demotes
  throughput to +0.445, while holding station-level correlation essentially flat
  (+0.753 → +0.745).
- `v1 novelty only` scores +0.999 on entities but −0.164 on stations, i.e. it would
  optimise purely for AP discovery and ignore the client side of the environment.
  v2 is the better fit for the stated objective (the whole local Wi-Fi picture),
  which is why it is what the firmware implements.

## Method note

Only the state-free reward terms are compared (exploration, coverage and the
recent-channel penalty are excluded). Those depend on scheduler history, and
including them lets row ordering flip the sign of the result.

## Still outstanding

On-device, the scheduler reached its score branch **0 times in 92 retained
windows** (`no-candidates` 67, `unvisited-observed` 25). The reward is now
correct, but it still has to be reachable before any of it can change behaviour.
See `../../scheduler_optimization/README.md`.
