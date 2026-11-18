# A/B multi-location report

Bundles analysed: 1
Comparison scope: not declared

Discovery metric: **new BSSIDs per minute** at a fixed wall-clock budget.
A win is claimed only when the pooled 95% CI of (adaptive − baseline) excludes zero
**and** the trials cover at least 3 distinct locations with comparable UART reliability.

## home-desk

Budget per trial: 60s

| Arm | Trials | New BSSIDs/min (mean ± sd) | New BSSIDs | Cycles | Events |
| --- | ---: | --- | ---: | ---: | ---: |
| adaptive | 3 | 62.00 ± 1.00 | 62.0 | 4.0 | 1008.0 |
| baseline | 3 | 53.00 ± 4.00 | 53.0 | 6.0 | 533.0 |

Difference (adaptive − baseline): **+9.00 BSSID/min**, 95% CI [+5.33, +13.00] → **pilot signal only (adaptive leads, CI > 0; 1/3 locations) — not a discovery win (UART reliability confounded)**

## Overall (all locations pooled)

- adaptive: 3 trials, 62.00 BSSID/min mean
- baseline: 3 trials, 53.00 BSSID/min mean
- difference **+9.00 BSSID/min**, 95% CI [+5.33, +13.00]
- paired within-location difference: 3 pair(s) across 1 location(s), +9.00 BSSID/min, cluster 95% CI [+6.00, +12.00]
- **verdict: pilot signal only (adaptive leads, CI > 0; 1/3 locations) — not a discovery win (UART reliability confounded)**

## System health

- adaptive: UART dropped 0, parser errors 0, rx bytes 165222
- baseline: UART dropped 5573, parser errors 0, rx bytes 247646

## Reliability confound

- adaptive: 0/3 trials had UART drops (0 bytes dropped in total)
- baseline: 3/3 trials had UART drops (5573 bytes dropped in total)

The arms did not share the same transport reliability. The observed rate difference therefore mixes policy quality with RX-overflow avoidance; it is **not** a pure measure of algorithm benefit. Re-run with matched drop-free transport before claiming a discovery win.

## Policy-only view (drop-free trials)

- adaptive: 3 drop-free trial(s), 62.00 BSSID/min mean
- baseline: 0 drop-free trial(s)
- comparison: insufficient drop-free trials in one or both arms

## Honest conclusion

**pilot signal only (adaptive leads, CI > 0; 1/3 locations) — not a discovery win (UART reliability confounded)**

This report does not claim a discovery win unless the pooled 95% CI excludes zero, at least 3 locations contributed randomised trials, and the arms were UART-reliability-matched. A single location is a pilot, not proof.
