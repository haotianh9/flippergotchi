# FlipperGotchi Capture Analysis

## Totals

- Telemetry events: 0
- Window records: 13
- Raw AP observations: 0
- Unique APs/BSSIDs: 0
- Raw AP/client frame lines: 0
- Channel mismatches: 0
- Raw frame PCAPs: 13, total packets 1229, EAPOL-like 0, protected data 13
- CSI events: 0 across 0 channels (0 first-word-invalid)
- Mode families: {'Discovery': 18, 'Active': 92}
- Modules: {}
- Commands seen: {'channel': 13, 'stopscan': 3}

## Signal Model

- Passive RSSI: None dBm mean, range None..None, spread mean None
- Passive yields: beacon 0.0/s, packet 104.963/s, data 4.85/s, EAPOL 0.0/s
- Router link: RSSI_LINK mean None dBm (sd None), ping RTT mean None ms, loss mean None%, throughput mean None Mbps

### CSI Buckets

| bucket | events | chans | MACs | RSSI mean | amp mean x100 | amp std x100 | noise floor | invalid |
|---|---:|---|---:|---:|---:|---:|---:|---:|

## Router And CSI Session

- Wi-Fi states: {}
- Wi-Fi events: {}
- Session ids: {'passive_1': 110}
- Link RSSI: 0 events, mean None, sd None
- Active scan AP discoveries: 0; packet summaries: 110 (mean data frames 127.55, mean unique tx 24.25)
- Link ping: 0 events, RTT mean None ms, loss mean None%
- Speed tests: 0 events, throughput mean None Mbps

## Channel Scores

| ch | score | APs | new | beacons | packets | data | EAPOL | dwell s | pkt/s | data/s | RSSI mean |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 6 | 1.5 | 0 | 0 | 0 | 25191 | 1164 | 0 | 240.0 | 104.963 | 4.85 | 0.0 |

## Recommendation

- Next channel: 6 for about 6s
- Reason: coarse scan saw APs but sniffer has not sampled this channel

## Raw Frame PCAPs

| packets | mgmt | ctrl | data | protected | EAPOL-like | linktype | path |
|---:|---:|---:|---:|---:|---:|---:|---|
| 107 | 101 | 0 | 6 | 5 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |
| 58 | 56 | 0 | 2 | 2 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |
| 53 | 50 | 0 | 3 | 3 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |
| 54 | 52 | 0 | 2 | 1 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |
| 92 | 92 | 0 | 0 | 0 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |
| 95 | 88 | 0 | 7 | 2 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |
| 109 | 109 | 0 | 0 | 0 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |
| 111 | 111 | 0 | 0 | 0 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |
| 108 | 108 | 0 | 0 | 0 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |
| 112 | 112 | 0 | 0 | 0 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |
| 111 | 111 | 0 | 0 | 0 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |
| 109 | 109 | 0 | 0 | 0 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |
| 110 | 110 | 0 | 0 | 0 | 0 | 105 | C:\Users\<user>\<redacted-cloud-path> |

## Stability Runs

| run | action | stream | wait s | ch | transport | raw bytes | trunc | packets | data | protected | EAPOL-like | stream error |
|---|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---|
| devrun_2026-06-15_230559_Packet | Packet Sniffer | no | 8.0 | 6 | passive | 32768 | yes | 107 | 6 | 5 | 0 |  |
| devrun_2026-06-15_231059_Packet | Packet Sniffer | no | 5.0 | 6 | passive | 19475 | no | 58 | 2 | 2 | 0 |  |
| devrun_2026-06-15_231110_Packet | Packet Sniffer | no | 5.0 | 6 | passive | 17548 | no | 53 | 3 | 3 | 0 |  |
| devrun_2026-06-15_231121_Packet | Packet Sniffer | no | 5.0 | 6 | passive | 21966 | no | 54 | 2 | 1 | 0 |  |
| devrun_2026-06-15_231254_Packet | Packet Sniffer | yes | 5.0 | 6 | passive | 32768 | yes | 92 | 0 | 0 | 0 |  |
| devrun_2026-06-15_231307_Packet | Packet Sniffer | yes | 5.0 | 6 | passive | 32768 | yes | 95 | 7 | 2 | 0 |  |
| devrun_2026-06-15_231356_EAPMan | EAPOL Capture Manual | no | 10.0 | 6 | passive | 32768 | yes | 109 | 0 | 0 | 0 |  |
| devrun_2026-06-15_231413_EAPMan | EAPOL Capture Manual | no | 20.0 | 6 | passive | 32768 | yes | 111 | 0 | 0 | 0 |  |
| devrun_2026-06-15_231441_EAPMan | EAPOL Capture Manual | no | 30.0 | 6 | passive | 32768 | yes | 108 | 0 | 0 | 0 |  |
| devrun_2026-06-15_231625_EAPMan | EAPOL Capture Manual | no | 10.0 | 6 | passive | 32768 | yes | 112 | 0 | 0 | 0 |  |
| devrun_2026-06-15_231642_EAPMan | EAPOL Capture Manual | yes | 10.0 | 6 | passive | 32768 | yes | 111 | 0 | 0 | 0 |  |
| devrun_2026-06-15_231749_EAPMan | EAPOL Capture Manual | yes | 10.0 | 6 | passive | 32768 | yes | 109 | 0 | 0 | 0 |  |
| devrun_2026-06-15_231846_EAPMan | EAPOL Capture Manual | yes | 30.0 | 6 | passive | 32768 | yes | 110 | 0 | 0 | 0 |  |

## Session Windows

- {"t":7946845,"mode":"sniff","ch":6,"dwell_s":5.0,"aps_seen":0,"new_aps":0,"beacons":0,"probes":10,"mgmt_frames":146,"ctrl_frames":0,"data_frames":8,"eapol":0,"rssi_mean":null,"rssi_spread":null,"packet_yield_per_s":30.8,"data_yield_per_s":1.6,"eapol_yield_per_s":0.0,"score":24.5}
- {"t":8243849,"mode":"sniff","ch":6,"dwell_s":5.0,"aps_seen":0,"new_aps":0,"beacons":0,"probes":4,"mgmt_frames":203,"ctrl_frames":0,"data_frames":16,"eapol":0,"rssi_mean":null,"rssi_spread":null,"packet_yield_per_s":43.8,"data_yield_per_s":3.2,"eapol_yield_per_s":0.0,"score":31.86}
- {"t":8255229,"mode":"sniff","ch":6,"dwell_s":5.0,"aps_seen":0,"new_aps":0,"beacons":0,"probes":4,"mgmt_frames":276,"ctrl_frames":0,"data_frames":19,"eapol":0,"rssi_mean":null,"rssi_spread":null,"packet_yield_per_s":59.0,"data_yield_per_s":3.8,"eapol_yield_per_s":0.0,"score":41.26}
- {"t":8266744,"mode":"sniff","ch":6,"dwell_s":5.0,"aps_seen":0,"new_aps":0,"beacons":0,"probes":4,"mgmt_frames":371,"ctrl_frames":0,"data_frames":20,"eapol":0,"rssi_mean":null,"rssi_spread":null,"packet_yield_per_s":78.2,"data_yield_per_s":4.0,"eapol_yield_per_s":0.0,"score":52.94}
- {"t":8360353,"mode":"sniff","ch":6,"dwell_s":5.0,"aps_seen":0,"new_aps":0,"beacons":0,"probes":6,"mgmt_frames":462,"ctrl_frames":0,"data_frames":21,"eapol":0,"rssi_mean":null,"rssi_spread":null,"packet_yield_per_s":96.6,"data_yield_per_s":4.2,"eapol_yield_per_s":0.0,"score":64.58}
- {"t":8374038,"mode":"sniff","ch":6,"dwell_s":5.0,"aps_seen":0,"new_aps":0,"beacons":0,"probes":8,"mgmt_frames":585,"ctrl_frames":0,"data_frames":28,"eapol":0,"rssi_mean":null,"rssi_spread":null,"packet_yield_per_s":122.6,"data_yield_per_s":5.6,"eapol_yield_per_s":0.0,"score":81.3}
- {"t":8426422,"mode":"sniff","ch":6,"dwell_s":30.0,"aps_seen":0,"new_aps":0,"beacons":0,"probes":12,"mgmt_frames":868,"ctrl_frames":0,"data_frames":38,"eapol":0,"rssi_mean":null,"rssi_spread":null,"packet_yield_per_s":30.2,"data_yield_per_s":1.267,"eapol_yield_per_s":0.0,"score":21.76}
- {"t":8453380,"mode":"sniff","ch":6,"dwell_s":30.0,"aps_seen":0,"new_aps":0,"beacons":0,"probes":30,"mgmt_frames":1729,"ctrl_frames":0,"data_frames":76,"eapol":0,"rssi_mean":null,"rssi_spread":null,"packet_yield_per_s":60.167,"data_yield_per_s":2.533,"eapol_yield_per_s":0.0,"score":40.84}

## Top APs

| observations | ch | RSSI mean | RSSI sd | age s | BSSID | SSID |
|---:|---:|---:|---:|---:|---|---|
