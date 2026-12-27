# FlipperGotchi Capture Analysis

## Totals

- Telemetry events: 14
- Window records: 3
- Raw AP observations: 0
- Unique APs/BSSIDs: 3
- Raw AP/client frame lines: 0
- Channel mismatches: 0
- Raw frame PCAPs: 0, total packets 0, EAPOL-like 0, protected data 0
- CSI events: 3 across 1 channels (0 first-word-invalid)
- CSI sources: {'passive': 3}
- Mode families: {'Discovery': 11, 'CSI': 3}
- Modules: {'Beacon Sniffer': 9, 'Passive CSI Summary': 3}
- Action outcomes: 2 (2 valid, 0 empty, 0 fault)
- Commands seen: {'channel': 4, 'sniffbeacon': 3, 'stopscan': 4}

## Signal Model

- Passive RSSI: -60.5 dBm mean, range -72..-46, spread mean 1.67
- Passive yields: beacon 0.6/s, packet 2.067/s, data 0.467/s, EAPOL 0.0/s
- Router link: RSSI_LINK mean None dBm (sd None), ping RTT mean None ms, loss mean None%, throughput mean None Mbps, requested duration mean None ms, reported duration mean None ms

### CSI Buckets

| bucket | events | chans | MACs | RSSI mean | amp mean x100 | amp std x100 | noise floor | invalid |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| passive_summary | 3 | 6 | 1 | -47.0 | 1840.0 | 215.0 | -95.0 | 0 |

## Router And CSI Session

- Wi-Fi states: {}
- Wi-Fi events: {}
- Session ids: {'rc1_example_1': 14}
- Link RSSI: 0 events, mean None, sd None
- Active scan AP discoveries: 0; packet summaries: 1 (mean data frames 6.0, mean unique tx 2.0)
- Link ping: 0 events, RTT mean None ms, loss mean None%
- Speed tests: 0 events, throughput mean None Mbps, requested duration mean None ms, reported duration mean None ms, bytes mean None

## Channel Scores

| ch | score | APs | new | beacons | packets | data | EAPOL | dwell s | pkt/s | data/s | RSSI mean |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 6 | 2.33 | 1 | 1 | 4 | 22 | 6 | 0 | 5.0 | 4.4 | 1.2 | -47.0 |
| 1 | 2.13 | 1 | 1 | 3 | 6 | 1 | 0 | 5.0 | 1.2 | 0.2 | -63.0 |
| 11 | 2.05 | 1 | 1 | 2 | 3 | 0 | 0 | 5.0 | 0.6 | 0.0 | -71.5 |

## Recommendation

- Next channel: 6 for about 10s
- Reason: exploitation: highest useful-information score

## CSI Summary

| ch | events | MACs | RSSI mean | amp mean | amp std mean | csi len mean | noise floor | invalid |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 6 | 3 | 1 | -47.0 | 18.4 | 2.15 | 128.0 | -95.0 | 0 |

## Stability Runs

| run | action | stream | wait s | ch | transport | raw bytes | trunc | packets | data | protected | EAPOL-like | stream error |
|---|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---|
| modules | Passive CSI Summary | no |  |  | passive | 0 | no | 0 | 0 | 0 | 0 |  |

## Session Windows

- {"t":5500,"mode":"sniff","ch":1,"dwell_s":5.0,"aps_seen":1,"new_aps":1,"beacons":3,"probes":0,"mgmt_frames":4,"ctrl_frames":1,"data_frames":1,"eapol":0,"rssi_mean":-63.0,"rssi_spread":2,"packet_yield_per_s":1.2,"data_yield_per_s":0.2,"eapol_yield_per_s":0.0,"score":2.13}
- {"t":11500,"mode":"sniff","ch":6,"dwell_s":5.0,"aps_seen":1,"new_aps":1,"beacons":4,"probes":1,"mgmt_frames":14,"ctrl_frames":2,"data_frames":6,"eapol":0,"rssi_mean":-47.0,"rssi_spread":2,"packet_yield_per_s":4.4,"data_yield_per_s":1.2,"eapol_yield_per_s":0.0,"score":2.33}
- {"t":16500,"mode":"sniff","ch":11,"dwell_s":5.0,"aps_seen":1,"new_aps":1,"beacons":2,"probes":0,"mgmt_frames":3,"ctrl_frames":0,"data_frames":0,"eapol":0,"rssi_mean":-71.5,"rssi_spread":1,"packet_yield_per_s":0.6,"data_yield_per_s":0.0,"eapol_yield_per_s":0.0,"score":2.05}

## Top APs

| observations | ch | RSSI mean | RSSI sd | age s | BSSID | SSID |
|---:|---:|---:|---:|---:|---|---|
| 4 | 6 | -47.0 | 0.71 | 4.4 | 02:00:00:00:00:01 | FG-LAB-EXAMPLE |
| 3 | 1 | -63.0 | 0.82 | 10.5 | 02:00:00:00:00:02 | FG-LAB-REF-CH1 |
| 2 | 11 | -71.5 | 0.5 | 0.0 | 02:00:00:00:00:03 | FG-LAB-REF-CH11 |
