# FlipperGotchi Capture Analysis

## Totals

- Telemetry events: 90
- Window records: 2
- Raw AP observations: 0
- Unique APs/BSSIDs: 0
- Raw AP/client frame lines: 0
- Channel mismatches: 0
- Raw frame PCAPs: 0, total packets 0, EAPOL-like 0, protected data 0
- CSI events: 9 across 1 channels (0 first-word-invalid)
- CSI sources: {'passive': 5, 'router': 4}
- Mode families: {'CSI': 38, 'Router': 52}
- Modules: {'Passive CSI Summary': 5, 'Router CSI Summary': 4}
- Commands seen: {'channel': 2, 'stopscan': 3, 'wifi-throughput': 1}

## Signal Model

- Passive RSSI: -69.0 dBm mean, range -89..-53, spread mean 36.0
- Passive yields: beacon 8.4/s, packet 0.1/s, data 0.1/s, EAPOL 0.1/s
- Router link: RSSI_LINK mean -29.67 dBm (sd 3.58), ping RTT mean 6.0 ms, loss mean 0.0%, throughput mean 4.91 Mbps, requested duration mean 5000.0 ms, reported duration mean 5.0 ms

### CSI Buckets

| bucket | events | chans | MACs | RSSI mean | amp mean x100 | amp std x100 | noise floor | invalid |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| passive_summary | 5 | 6 | 3 | -65.6 | 859.4 | 685.0 | -93.0 | 0 |
| router_summary | 4 | 6 | 1 | -34.0 | 1577.0 | 1637.5 | -93.0 | 0 |

## Router And CSI Session

- Wi-Fi states: {'CONNECTED': 12, 'DISCONNECTED': 2, 'IDLE': 2}
- Wi-Fi events: {'CONNECTING': 4, 'GOT_IP': 4, 'CONNECTED': 4, 'MAINTAIN_ON': 2, 'DISCONNECTED': 4}
- Session ids: {'passive_1': 6, 'router_1': 84}
- Link RSSI: 39 events, mean -29.67, sd 3.58
- Active scan AP discoveries: 0; packet summaries: 0 (mean data frames None, mean unique tx None)
- Link ping: 2 events, RTT mean 6.0 ms, loss mean 0.0%
- Speed tests: 1 events, throughput mean 4.91 Mbps, requested duration mean 5000.0 ms, reported duration mean 5.0 ms, bytes mean 3072.0

## Channel Scores

| ch | score | APs | new | beacons | packets | data | EAPOL | dwell s | pkt/s | data/s | RSSI mean |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 2.13 | 0 | 0 | 84 | 1 | 1 | 1 | 10.0 | 0.1 | 0.1 | -69.0 |

## Recommendation

- Next channel: 1 for about 15s
- Reason: exploitation: highest useful-information score

## CSI Summary

| ch | events | MACs | RSSI mean | amp mean | amp std mean | csi len mean | noise floor | invalid |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 6 | 9 | 4 | -51.56 | 11.78 | 11.08 | 270.22 | -93.0 | 0 |

## Stability Runs

| run | action | stream | wait s | ch | transport | raw bytes | trunc | packets | data | protected | EAPOL-like | stream error |
|---|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---|
| passive_raw_retained | Passive CSI Raw | no | 16.0 |  | passive | 0 | no | 0 | 0 | 0 | 0 |  |
| passive_summary_retained | Passive CSI Summary | no | 18.0 |  | passive | 0 | no | 0 | 0 | 0 | 0 |  |
| router_link_primary_2026-06-17 | Router Link Check | no | 18.0 |  | router | 0 | no | 0 | 0 | 0 | 0 |  |
| router_raw_primary | Router CSI Raw | no | 18.0 |  | router | 0 | no | 0 | 0 | 0 | 0 |  |
| router_speed_20a_primary_2026-06-17 | Router Speed Test | no | 36.0 |  | router | 0 | no | 0 | 0 | 0 | 0 |  |
| router_speed_20b_primary_2026-06-17 | Router Speed Test | no | 36.0 |  | router | 0 | no | 0 | 0 | 0 | 0 |  |
| router_summary_primary | Router CSI Summary | no | 22.0 |  | router | 0 | no | 0 | 0 | 0 | 0 |  |

## Session Windows

- {"t":44687185,"mode":"sniff","ch":1,"dwell_s":5.0,"aps_seen":23,"new_aps":3,"beacons":84,"probes":0,"mgmt_frames":0,"ctrl_frames":0,"data_frames":0,"eapol":0,"rssi_mean":-69.0,"rssi_spread":36,"packet_yield_per_s":0.0,"data_yield_per_s":0.0,"eapol_yield_per_s":0.0,"score":24.99}
- {"t":44719145,"mode":"sniff","ch":1,"dwell_s":5.0,"aps_seen":0,"new_aps":0,"beacons":0,"probes":2,"mgmt_frames":0,"ctrl_frames":0,"data_frames":1,"eapol":1,"rssi_mean":null,"rssi_spread":null,"packet_yield_per_s":0.2,"data_yield_per_s":0.2,"eapol_yield_per_s":0.2,"score":3.4}

## Top APs

| observations | ch | RSSI mean | RSSI sd | age s | BSSID | SSID |
|---:|---:|---:|---:|---:|---|---|
