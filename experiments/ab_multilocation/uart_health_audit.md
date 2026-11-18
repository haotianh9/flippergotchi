# UART health audit (retained A/B)

Bundle: `experiments/ab_multilocation/ab_2026-11-08_174420_home-desk`

This audit reports only what the retained outcome records prove. Burst-level
timing, sequence gaps, RX-buffer occupancy, SD rate and host-stream state are
not available in these logs.

## By arm

| Arm | Trials | Trials with drops | Dropped bytes | First-drop action(s) |
| --- | ---: | ---: | ---: | --- |
| adaptive | 3 | 0 | 0 | none |
| baseline | 3 | 3 | 5573 | Packet Sniffer, Packet Sniffer, Packet Sniffer |

## By action

| Action | Cycles | RX bytes | Drops | Max RX bytes/s |
| --- | ---: | ---: | ---: | ---: |
| AP Scan | 6 | 18674 | 0 | 238.1 |
| Beacon Sniffer | 15 | 235839 | 0 | 3789.8 |
| Packet Sniffer | 3 | 148537 | 5573 | 10283.2 |
| Passive CSI Summary | 6 | 9818 | 0 | 130.9 |

## Per-trial first drop

| Trial | Arm | First-drop cycle | Action | RX bytes/s | Drops in cycle | Novelty |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| 1 | baseline | 5 | Packet Sniffer | 9691.4 | 2017 | 0 |
| 3 | baseline | 5 | Packet Sniffer | 10283.2 | 2182 | 0 |
| 4 | baseline | 5 | Packet Sniffer | 9732.8 | 1374 | 0 |

## Evidence gaps

- health counters are cumulative per outcome; exact burst timing is not retained
- no per-byte sequence numbers, CRC failures or RX-buffer occupancy in these logs
- SD write rate and USB host-stream state were not recorded per trial
- novelty after a drop cannot be recovered from the dropped telemetry bytes
