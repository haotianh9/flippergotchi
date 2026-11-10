# A/B multi-location report

Bundles analysed: 1

Discovery metric: **new BSSIDs per minute** at a fixed wall-clock budget.
A win is claimed only when the pooled 95% CI of (adaptive − baseline) excludes zero
**and** the trials cover at least 3 distinct locations.

## home-desk

Budget per trial: 60s

| Arm | Trials | New BSSIDs/min (mean ± sd) | New BSSIDs | Cycles | Events |
| --- | ---: | --- | ---: | ---: | ---: |
| adaptive | 3 | 62.00 ± 1.00 | 62.0 | 4.0 | 1008.0 |
| baseline | 3 | 53.00 ± 4.00 | 53.0 | 6.0 | 533.0 |

Difference (adaptive − baseline): **+9.00 BSSID/min**, 95% CI [+5.33, +13.00] → **pilot signal only (adaptive leads, CI > 0; 1/3 locations) — not a discovery win**

## Overall (all locations pooled)

- adaptive: 3 trials, 62.00 BSSID/min mean
- baseline: 3 trials, 53.00 BSSID/min mean
- difference **+9.00 BSSID/min**, 95% CI [+5.33, +13.00]
- **verdict: pilot signal only (adaptive leads, CI > 0; 1/3 locations) — not a discovery win**

## System health

- adaptive: UART dropped 0, parser errors 0, rx bytes 165222
- baseline: UART dropped 5573, parser errors 0, rx bytes 247646

## Honest conclusion

**pilot signal only (adaptive leads, CI > 0; 1/3 locations) — not a discovery win**

This report does not claim a discovery win unless the pooled 95% CI excludes zero and at least 3 locations contributed randomised trials. A single location is a pilot, not proof.
