# UART health audit (retained A/B)

Bundle: `experiments/ab_multilocation/ab_2026-11-08_174420_home-desk`

This audit reports only what the retained outcome records prove. Burst-level
timing and sequence/CRC evidence are not inferred from cumulative counters.

## By arm

| Arm | Trials | Trials with drops | Dropped bytes | First-drop action(s) |
| --- | ---: | ---: | ---: | --- |
New UART diagnostic counters present in these records: **none**.

| adaptive | 3 | 0 | 0 | none |
| baseline | 3 | 3 | 5573 | Packet Sniffer, Packet Sniffer, Packet Sniffer |

## By action

| Action | Cycles | RX bytes | Consumed | Callbacks | Drops | Max RX bytes/s | Queue peak | Max chunk |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| AP Scan | 6 | 18674 | 0 | 0 | 0 | 238.1 | 0 | 0 |
| Beacon Sniffer | 15 | 235839 | 0 | 0 | 0 | 3789.8 | 0 | 0 |
| Packet Sniffer | 3 | 148537 | 0 | 0 | 5573 | 10283.2 | 0 | 0 |
| Passive CSI Summary | 6 | 9818 | 0 | 0 | 0 | 130.9 | 0 | 0 |

## Per-trial first drop

| Trial | Arm | First-drop cycle | Action | RX bytes/s | Drops in cycle | Novelty |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| 1 | baseline | 5 | Packet Sniffer | 9691.4 | 2017 | 0 |
| 3 | baseline | 5 | Packet Sniffer | 10283.2 | 2182 | 0 |
| 4 | baseline | 5 | Packet Sniffer | 9732.8 | 1374 | 0 |

## Evidence gaps

- health counters are cumulative per outcome; exact burst timing is not retained
- no per-byte sequence numbers or CRC failure counters in the outcome records
- SD write rate and USB host-stream state were not recorded per trial
- novelty after a drop cannot be recovered from the dropped telemetry bytes
