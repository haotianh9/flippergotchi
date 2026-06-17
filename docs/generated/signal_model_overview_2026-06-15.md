# FlipperGotchi Capture Analysis

## Totals

- Telemetry events: 204
- Window records: 2
- Raw AP observations: 0
- Unique APs/BSSIDs: 74
- Raw AP/client frame lines: 3
- Channel mismatches: 0
- Raw frame PCAPs: 0, total packets 0, EAPOL-like 0, protected data 0
- CSI events: 9 across 1 channels (0 first-word-invalid)
- CSI sources: {'passive': 5, 'router': 4}
- Mode families: {'CSI': 38, 'Discovery': 200, 'Router': 2}
- Modules: {'Passive CSI Summary': 5, 'Router CSI Summary': 4, 'Beacon Sniffer': 144, 'Packet Sniffer': 51}
- Commands seen: {'channel': 3, 'stopscan': 7, 'scanall': 2, 'sniffbeacon': 1}

## Signal Model

- Passive RSSI: -69.0 dBm mean, range -89..-53, spread mean 36.0
- Passive yields: beacon 8.4/s, packet 281.9/s, data 105.0/s, EAPOL 0.0/s
- Router link: RSSI_LINK mean -30.89 dBm (sd 3.28), ping RTT mean 0.0 ms, loss mean 100.0%, throughput mean None Mbps

### CSI Buckets

| bucket | events | chans | MACs | RSSI mean | amp mean x100 | amp std x100 | noise floor | invalid |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| passive_summary | 5 | 6 | 3 | -65.6 | 859.4 | 685.0 | -93.0 | 0 |
| router_summary | 4 | 6 | 1 | -34.0 | 1577.0 | 1637.5 | -93.0 | 0 |

## Router And CSI Session

- Wi-Fi states: {'CONNECTED': 4}
- Wi-Fi events: {'CONNECTING': 1, 'GOT_IP': 1, 'CONNECTED': 1, 'MAINTAIN_ON': 1}
- Session ids: {'passive_1': 206, 'router_1': 34}
- Link RSSI: 19 events, mean -30.89, sd 3.28
- Active scan AP discoveries: 0; packet summaries: 5 (mean data frames 959.6, mean unique tx 78.4)
- Link ping: 1 events, RTT mean 0.0 ms, loss mean 100.0%
- Speed tests: 0 events, throughput mean None Mbps

## Channel Scores

| ch | score | APs | new | beacons | packets | data | EAPOL | dwell s | pkt/s | data/s | RSSI mean |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 39.6 | 32 | 31 | 84 | 2819 | 1050 | 0 | 10.0 | 281.9 | 105.0 | -69.0 |
| 11 | 13.96 | 18 | 15 | 0 | 1 | 1 | 0 | 15.0 | 0.067 | 0.067 | -73.22 |
| 6 | 13.73 | 16 | 16 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -76.9 |
| 4 | 3.16 | 4 | 4 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -72.5 |
| 7 | 1.73 | 2 | 2 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -82.33 |
| 3 | 1.69 | 3 | 2 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -49.5 |
| 13 | 1.42 | 2 | 2 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -69.0 |
| 9 | 0.88 | 1 | 1 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -83.0 |
| 10 | 0.88 | 1 | 1 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -54.0 |
| 5 | 0.35 | 1 | 0 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -24.0 |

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
| devrun_2026-05-23_200435_CSIPSum | Passive CSI Summary | no | 18.0 |  | passive | 0 | no | 0 | 0 | 0 | 0 |  |
| devrun_2026-05-23_200502_CSIRSum | Router CSI Summary | no | 22.0 |  | router | 0 | no | 0 | 0 | 0 | 0 |  |
| devrun_2026-05-23_201230_Beacon | Beacon Sniffer | no | 22.0 |  | passive | 0 | no | 0 | 0 | 0 | 0 |  |
| devrun_2026-06-08_205719_RLink | Router Link Check | yes | 25.0 |  | router | 0 | no | 0 | 0 | 0 | 0 |  |
| devrun_2026-06-08_220054_RSpeed | Router Speed Test | no | 42.0 |  | router | 0 | no | 0 | 0 | 0 | 0 |  |
| devrun_2026-06-08_221029_Packet | Packet Sniffer | no | 28.0 |  | passive | 0 | no | 0 | 0 | 0 | 0 |  |

## Session Windows

- {"t":44687185,"mode":"sniff","ch":1,"dwell_s":5.0,"aps_seen":23,"new_aps":3,"beacons":84,"probes":0,"mgmt_frames":0,"ctrl_frames":0,"data_frames":0,"eapol":0,"rssi_mean":-69.0,"rssi_spread":36,"packet_yield_per_s":0.0,"data_yield_per_s":0.0,"eapol_yield_per_s":0.0,"score":24.99}
- {"t":12339322,"mode":"sniff","ch":1,"dwell_s":5.0,"aps_seen":0,"new_aps":0,"beacons":0,"probes":10,"mgmt_frames":1769,"ctrl_frames":0,"data_frames":1050,"eapol":0,"rssi_mean":null,"rssi_spread":null,"packet_yield_per_s":563.8,"data_yield_per_s":210.0,"eapol_yield_per_s":0.0,"score":431.86}

## Top APs

| observations | ch | RSSI mean | RSSI sd | age s | BSSID | SSID |
|---:|---:|---:|---:|---:|---|---|
| 13 | 1 | -53.54 | 1.65 | 0.0 | <redacted-bssid> | <redacted-target> |
| 13 | 1 | -57.92 | 1.44 | 0.026 | <redacted-mac> | Numericable-8b18 |
| 10 | 1 | -64.1 | 4.39 | 0.039 | <redacted-mac> | NUMERICABLE-5F8E |
| 10 | 1 | -65.3 | 3.49 | 0.033 | <redacted-mac> | NUMERICABLE-61EA |
| 7 | 1 | -81.0 | 3.74 | 0.255 | <redacted-mac> | NUMERICABLE-0691 |
| 7 | 1 | -76.71 | 2.19 | 0.383 | <redacted-mac> | Numericable-ef88 |
| 6 | 1 | -70.17 | 3.93 | 0.524 | <redacted-mac> | NUMERICABLE-4683 |
| 6 | 1 | -77.5 | 1.26 | 0.367 | <redacted-mac> | NUMERICABLE-56DE |
| 5 | 1 | -85.2 | 1.33 | 0.322 | <redacted-mac> | NUMERICABLE-2405 |
| 5 | 1 | -75.2 | 1.94 | 0.084 | <redacted-mac> | NUMERICABLE-F90F |
