# FlipperGotchi Capture Analysis

## Totals

- Telemetry events: 65
- Window records: 1
- Raw AP observations: 0
- Unique APs/BSSIDs: 0
- Raw AP/client frame lines: 0
- Channel mismatches: 0
- Raw frame PCAPs: 1, total packets 114, EAPOL-like 8, protected data 0
- CSI events: 0 across 0 channels (0 first-word-invalid)
- Mode families: {'Active': 13, 'Router': 52}
- Modules: {}
- Commands seen: {'channel': 1, 'stopscan': 3, 'wifi-throughput': 1}

## Signal Model

- Passive RSSI: None dBm mean, range None..None, spread mean None
- Passive yields: beacon 0.0/s, packet 784.333/s, data 129.067/s, EAPOL 0.533/s
- Router link: RSSI_LINK mean -28.5 dBm (sd 3.47), ping RTT mean 6.0 ms, loss mean 0.0%, throughput mean 4.91 Mbps, requested duration mean 5000.0 ms, reported duration mean 5.0 ms

### CSI Buckets

| bucket | events | chans | MACs | RSSI mean | amp mean x100 | amp std x100 | noise floor | invalid |
|---|---:|---|---:|---:|---:|---:|---:|---:|

## Router And CSI Session

- Wi-Fi states: {'CONNECTED': 8, 'DISCONNECTED': 2, 'IDLE': 2}
- Wi-Fi events: {'CONNECTING': 3, 'GOT_IP': 3, 'CONNECTED': 3, 'MAINTAIN_ON': 1, 'DISCONNECTED': 4}
- Session ids: {'passive_1': 13, 'router_1': 52}
- Link RSSI: 20 events, mean -28.5, sd 3.47
- Active scan AP discoveries: 0; packet summaries: 13 (mean data frames 1544.23, mean unique tx 25.0)
- Link ping: 2 events, RTT mean 6.0 ms, loss mean 0.0%
- Speed tests: 1 events, throughput mean 4.91 Mbps, requested duration mean 5000.0 ms, reported duration mean 5.0 ms, bytes mean 3072.0

## Channel Scores

| ch | score | APs | new | beacons | packets | data | EAPOL | dwell s | pkt/s | data/s | RSSI mean |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 11 | 1.5 | 0 | 0 | 0 | 11765 | 1936 | 8 | 15.0 | 784.333 | 129.067 | 0.0 |

## Recommendation

- Next channel: 11 for about 10s
- Reason: exploitation: highest useful-information score

## Raw Frame PCAPs

| packets | mgmt | ctrl | data | protected | EAPOL-like | linktype | path |
|---:|---:|---:|---:|---:|---:|---:|---|
| 114 | 106 | 0 | 8 | 0 | 8 | 105 | docs\lesson_notes\lesson_13_eapol_reconnect_observation\data\manual_reconnect_primary_2026-06-17\flippergotchi\raw_frames\session_25.pcap |

## Stability Runs

| run | action | stream | wait s | ch | transport | raw bytes | trunc | packets | data | protected | EAPOL-like | stream error |
|---|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---|
| manual_reconnect_primary_2026-06-17 | EAPOL Capture Manual | no | 18.0 | 11 | passive | 32768 | yes | 114 | 8 | 0 | 8 |  |
| router_link_primary_2026-06-17 | Router Link Check | no | 18.0 |  | router | 0 | no | 0 | 0 | 0 | 0 |  |
| router_speed_20a_primary_2026-06-17 | Router Speed Test | no | 36.0 |  | router | 0 | no | 0 | 0 | 0 | 0 |  |
| router_speed_20b_primary_2026-06-17 | Router Speed Test | no | 36.0 |  | router | 0 | no | 0 | 0 | 0 | 0 |  |

## Session Windows

- {"t":181092621,"mode":"sniff","ch":11,"dwell_s":15.0,"aps_seen":0,"new_aps":0,"beacons":0,"probes":26,"mgmt_frames":9829,"ctrl_frames":0,"data_frames":1936,"eapol":8,"rssi_mean":null,"rssi_spread":null,"packet_yield_per_s":784.333,"data_yield_per_s":129.067,"eapol_yield_per_s":0.533,"score":527.72}

## Top APs

| observations | ch | RSSI mean | RSSI sd | age s | BSSID | SSID |
|---:|---:|---:|---:|---:|---|---|
