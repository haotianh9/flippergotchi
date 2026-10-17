# FlipperGotchi Capture Analysis

## Totals

- Telemetry events: 96
- Window records: 2
- Raw AP observations: 0
- Unique APs/BSSIDs: 30
- Raw AP/client frame lines: 7
- Channel mismatches: 0
- Raw frame PCAPs: 0, total packets 0, EAPOL-like 0, protected data 0
- CSI events: 0 across 0 channels (0 first-word-invalid)
- Mode families: {'Discovery': 96}
- Modules: {'AP Scan': 28, 'Beacon Sniffer': 67}
- Commands seen: {'scanall': 1, 'stopscan': 4, 'channel': 2, 'sniffbeacon': 2}

## Signal Model

- Passive RSSI: -58.5 dBm mean, range -90..-44, spread mean 23.0
- Passive yields: beacon 6.7/s, packet 0.0/s, data 0.0/s, EAPOL 0.0/s
- Router link: RSSI_LINK mean None dBm (sd None), ping RTT mean None ms, loss mean None%, throughput mean None Mbps, requested duration mean None ms, reported duration mean None ms

### CSI Buckets

| bucket | events | chans | MACs | RSSI mean | amp mean x100 | amp std x100 | noise floor | invalid |
|---|---:|---|---:|---:|---:|---:|---:|---:|

## Router And CSI Session

- Wi-Fi states: {}
- Wi-Fi events: {}
- Session ids: {'passive_1': 96}
- Link RSSI: 0 events, mean None, sd None
- Active scan AP discoveries: 0; packet summaries: 0 (mean data frames None, mean unique tx None)
- Link ping: 0 events, RTT mean None ms, loss mean None%
- Speed tests: 0 events, throughput mean None Mbps, requested duration mean None ms, reported duration mean None ms, bytes mean None

## Channel Scores

| ch | score | APs | new | beacons | packets | data | EAPOL | dwell s | pkt/s | data/s | RSSI mean |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 11 | 29.0 | 14 | 13 | 66 | 0 | 0 | 0 | 5.0 | 0.0 | 0.0 | -69.0 |
| 1 | 5.98 | 7 | 7 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -69.0 |
| 6 | 3.23 | 4 | 4 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -78.5 |
| 2 | 2.0 | 1 | 1 | 1 | 0 | 0 | 0 | 5.0 | 0.0 | 0.0 | -48.0 |
| 4 | 1.47 | 2 | 2 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -77.0 |
| 3 | 0.88 | 1 | 1 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -80.0 |
| 10 | 0.88 | 1 | 1 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -58.0 |
| 13 | 0.88 | 1 | 1 | 0 | 0 | 0 | 0 | 15.0 | 0.0 | 0.0 | -67.0 |

## Recommendation

- Next channel: 11 for about 15s
- Reason: exploitation: highest useful-information score

## Stability Runs

| run | action | stream | wait s | ch | transport | raw bytes | trunc | packets | data | protected | EAPOL-like | stream error |
|---|---|---|---:|---:|---|---:|---|---:|---:|---:|---:|---|
| devrun_2026-10-17_101533_Auto | Auto Agent | no | 22.4 |  | passive | 0 | no | 0 | 0 | 0 | 0 |  |

## Session Windows

- {"t":36345135,"mode":"sniff","ch":2,"dwell_s":5.0,"aps_seen":1,"new_aps":0,"beacons":1,"probes":0,"mgmt_frames":0,"ctrl_frames":0,"data_frames":0,"eapol":0,"rssi_mean":-48.0,"rssi_spread":0,"packet_yield_per_s":0.0,"data_yield_per_s":0.0,"eapol_yield_per_s":0.0,"score":3.32}
- {"t":36346783,"mode":"sniff","ch":11,"dwell_s":5.0,"aps_seen":13,"new_aps":2,"beacons":66,"probes":0,"mgmt_frames":0,"ctrl_frames":0,"data_frames":0,"eapol":0,"rssi_mean":-69.0,"rssi_spread":46,"packet_yield_per_s":0.0,"data_yield_per_s":0.0,"eapol_yield_per_s":0.0,"score":18.78}

## Top APs

| observations | ch | RSSI mean | RSSI sd | age s | BSSID | SSID |
|---:|---:|---:|---:|---:|---|---|
| 14 | 11 | -45.36 | 1.44 | 0.0 | <redacted-bssid> | <redacted-target> |
| 13 | 10,11 | -57.15 | 1.46 | 0.029 | <redacted-mac> | NUMERICABLE-0627 |
| 9 | 11 | -80.11 | 2.6 | 0.268 | <redacted-mac> | XXXX-c00c |
| 9 | 11 | -75.78 | 1.23 | 0.152 | <redacted-mac> | Numericable-27b0 |
| 6 | 11 | -76.83 | 1.46 | 0.429 | <redacted-mac> | Numericable-471f |
| 6 | 11 | -81.17 | 2.48 | 0.274 | <redacted-mac> | XXXX-b00b |
| 5 | 11 | -85.0 | 1.1 | 0.109 | <redacted-mac> | GL-SFT1200-0ec |
| 5 | 11 | -81.0 | 0.63 | 0.229 | <redacted-mac> | NUMERICABLE-047C |
| 3 | 11 | -80.67 | 0.94 | 0.358 | <redacted-mac> | NUMERICABLE-108E |
| 3 | 11 | -88.67 | 1.25 | 0.293 | <redacted-mac> | NUMERICABLE-C3A7 |
| 2 | 2 | -47.0 | 1.0 | 2.411 | <redacted-mac> | NUMERICABLE-C3F4 |
| 2 | 11 | -87.0 | 1.0 | 0.237 | <redacted-mac> | NUMERICABLE-4BF8 |
