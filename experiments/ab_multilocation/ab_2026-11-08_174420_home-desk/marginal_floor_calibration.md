# Marginal-value stop calibration

Source bundle: `experiments/ab_multilocation/ab_2026-11-08_174420_home-desk`; trials replayed: **6**.

This is an offline simulation of the existing firmware rule. It does **not** enable the rule, which remains disabled by default.

## Discovery decay

| Elapsed fraction | Retained discoveries (median) | min | max |
|---|---:|---:|---:|
| 25pct | 0.839 | 0.613 | 0.981 |
| 50pct | 0.967 | 0.758 | 1.000 |
| 75pct | 1.000 | 0.982 | 1.000 |

Median time to 90% of final discoveries: **10.643 s** (min 0.000 s, max 20.946 s).

Observed `best_score_x100`: min 21.000, median 45.000, max 55.000. Candidate floors below the minimum cannot trigger a stop.

## Candidate stop rules

| floor x100 | streak | stopped | retained coverage min / median | time saved median | gate |
|---:|---:|---:|---:|---:|---|
| 0 | 2 | 0/6 | n/a / n/a | n/a | no |
| 0 | 4 | 0/6 | n/a / n/a | n/a | no |
| 0 | 8 | 0/6 | n/a / n/a | n/a | no |
| 20 | 2 | 0/6 | n/a / n/a | n/a | no |
| 20 | 4 | 0/6 | n/a / n/a | n/a | no |
| 20 | 8 | 0/6 | n/a / n/a | n/a | no |
| 45 | 2 | 2/6 | 0.885 / 0.899 | 74.7% | no |
| 45 | 4 | 0/6 | n/a / n/a | n/a | no |
| 45 | 8 | 0/6 | n/a / n/a | n/a | no |
| 50 | 2 | 4/6 | 0.758 / 0.899 | 68.1% | no |
| 50 | 4 | 4/6 | 0.982 / 1.000 | 0.0% | no |
| 50 | 8 | 0/6 | n/a / n/a | n/a | no |
| 55 | 2 | 4/6 | 0.758 / 0.899 | 68.1% | no |
| 55 | 4 | 4/6 | 0.982 / 1.000 | 0.0% | no |
| 55 | 8 | 0/6 | n/a / n/a | n/a | no |
| 60 | 2 | 6/6 | 0.714 / 0.899 | 75.9% | no |
| 60 | 4 | 6/6 | 0.982 / 1.000 | 9.2% | no |
| 60 | 8 | 0/6 | n/a / n/a | n/a | no |

Gate: retain >= 90% of discoveries in every stopped trial and save >= 10% median time. It screens candidates only.

**Conclusion:** No candidate rule passes the conservative gate on this pilot; the default-off policy stays.

## Limits

- best_score_x100 is a reward proxy, not measured information in bits.
- Only retained trials are replayed; no new hardware run was performed.
- A stop that preserves aggregate novelty can still miss rare events in a new environment.
- The firmware default remains AUTO_MARGINAL_FLOOR_X100=0; this report does not enable it.
