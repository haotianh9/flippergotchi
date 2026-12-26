# FlipperGotchi Capture Analysis

## Totals

- Telemetry events: 50
- Raw AP observations: 0
- Unique APs/BSSIDs: 50
- Raw AP/client frame lines: 2
- Channel mismatches: 0
- Raw frame PCAPs: 1, total packets 11, EAPOL-like 0, protected data 0
- CSI events: 0 across 0 channels (0 first-word-invalid)
- Mode families: {'Discovery': 53}
- Modules: {'Packet Sniffer': 50}
- Commands seen: {'scanall': 1, 'stopscan': 2, 'channel': 1}

## Router And CSI Session

- Wi-Fi states: {}
- Wi-Fi events: {}
- Session ids: {'passive_1': 53}
- Link RSSI: 0 events, mean None, sd None
- Active scan AP discoveries: 0; packet summaries: 0 (mean data frames None, mean unique tx None)
- Link ping: 0 events, RTT mean None ms, loss mean None%
- Speed tests: 0 events, throughput mean None Mbps

## Channel Scores

| ch | score | APs | new | beacons | raw APs | data | dwell s | beacons/s | RSSI mean | RSSI sd |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 14.72 | 17 | 17 | 0 | 0 | 0 | 15.0 | 0.0 | -77.18 | 9.84 |
| 11 | 12.18 | 14 | 14 | 0 | 0 | 1 | 15.0 | 0.0 | -80.14 | 7.39 |
| 6 | 8.32 | 10 | 10 | 0 | 0 | 0 | 15.0 | 0.0 | -74.7 | 17.02 |
| 4 | 1.72 | 2 | 2 | 0 | 0 | 0 | 15.0 | 0.0 | -82.5 | 1.5 |
| 3 | 1.68 | 2 | 2 | 0 | 0 | 1 | 15.0 | 0.0 | -44.0 | 4.0 |
| 5 | 0.88 | 1 | 1 | 0 | 0 | 0 | 15.0 | 0.0 | -87.0 | 0.0 |
| 7 | 0.88 | 1 | 1 | 0 | 0 | 0 | 15.0 | 0.0 | -84.0 | 0.0 |
| 9 | 0.88 | 1 | 1 | 0 | 0 | 0 | 15.0 | 0.0 | -84.0 | 0.0 |
| 12 | 0.88 | 1 | 1 | 0 | 0 | 0 | 15.0 | 0.0 | -45.0 | 0.0 |
| 13 | 0.88 | 1 | 1 | 0 | 0 | 0 | 15.0 | 0.0 | -57.0 | 0.0 |

## Recommendation

- Next channel: 1 for about 10s
- Reason: exploitation: highest useful-information score

## Raw Frame PCAPs

| packets | mgmt | ctrl | data | protected | EAPOL-like | linktype | path |
|---:|---:|---:|---:|---:|---:|---:|---|
| 11 | 9 | 0 | 1 | 0 | 0 | 105 | experiments\flipper_sd\devrun_2026-06-08_230522_Packet\flippergotchi\raw_frames\session_1.pcap |

## Session Windows

- {"t":15612197,"mode":"bootstrap-scan","ch":12,"dwell_s":15.0,"aps_seen":1,"new_aps":1,"beacons":0,"probes":0,"data_frames":0,"rssi_mean":-45.0,"score":0.88}
- {"t":15613160,"mode":"bootstrap-scan","ch":13,"dwell_s":15.0,"aps_seen":1,"new_aps":1,"beacons":0,"probes":0,"data_frames":0,"rssi_mean":-57.0,"score":0.88}
- {"t":15615053,"mode":"bootstrap-scan","ch":1,"dwell_s":15.0,"aps_seen":17,"new_aps":17,"beacons":0,"probes":0,"data_frames":0,"rssi_mean":-77.18,"score":14.72}
- {"t":15617125,"mode":"bootstrap-scan","ch":3,"dwell_s":15.0,"aps_seen":2,"new_aps":2,"beacons":0,"probes":0,"data_frames":0,"rssi_mean":-44.0,"score":1.65}
- {"t":15618194,"mode":"bootstrap-scan","ch":4,"dwell_s":15.0,"aps_seen":2,"new_aps":2,"beacons":0,"probes":0,"data_frames":0,"rssi_mean":-82.5,"score":1.72}
- {"t":15619097,"mode":"bootstrap-scan","ch":5,"dwell_s":15.0,"aps_seen":1,"new_aps":1,"beacons":0,"probes":0,"data_frames":0,"rssi_mean":-87.0,"score":0.88}

## Top APs

Network identifiers are report-local labels; measurement values are unchanged. Labels are not join keys across reports.

| observations | ch | RSSI mean | RSSI sd | age s | AP label | Network label |
|---:|---:|---:|---:|---:|---|---|
| 1 | 11 | -88.0 | 0.0 | 0.588 | AP-01 | Network-01 |
| 1 | 11 | -71.0 | 0.0 | 0.0 | AP-02 | Network-02 |
| 1 | 11 | -89.0 | 0.0 | 0.513 | AP-03 | Network-03 |
| 1 | 6 | -76.0 | 0.0 | 5.165 | AP-04 | Network-04 |
| 1 | 6 | -86.0 | 0.0 | 5.575 | AP-05 | Network-05 |
| 1 | 4 | -81.0 | 0.0 | 7.491 | AP-06 | Network-06 |
