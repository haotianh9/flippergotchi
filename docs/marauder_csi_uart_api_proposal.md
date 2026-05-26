# Marauder-Compatible FlipperGotchi UART API

This note describes the v0.6 FlipperGotchi-facing UART contract used by the owned
`esp32_firmware/ESP32Marauder` clone. The design goal is still additive Marauder compatibility:
existing Marauder commands remain usable, while FlipperGotchi prefers a small capability and
session API layered on top.

## Flipper-Owned State

Durable Wi-Fi ownership is on the Flipper side:

- multiple profiles are stored on the Flipper SD card
- the selected profile is staged into ESP32 RAM for the active router session
- passwords must never appear in raw logs, host NDJSON, UI text, or reports

## Action Axes

The sensing-related actions are organized by two main axes:

- source: `passive` or `router`
- output: `summary` or `raw`

This yields four main CSI actions:

- Passive CSI Summary
- Passive CSI Raw
- Router CSI Summary
- Router CSI Raw

The router family also includes a non-CSI `Router Link Check` action for maintained link RSSI and
session-state monitoring.

Outside CSI, the same unified action catalog also exposes:

- `AP Scan`
- `Beacon Sniffer`
- `Packet Sniffer`
- `Tracked AP`
- `Active Validation`
- `Active Deauth Trial`

## Preferred Command Surface

### Capability probe

```text
fgcap
```

Expected response:

```text
FGCAP API:2 FLAGS:CSI,WIFI_SESSION,LINK_RSSI,RAW_CSI
```

### Router session commands

```text
wifi -connect -n <ssid> -p <password>
wifi -status
wifi -disconnect
wifi -maintain -ping <hz> -rssi <hz>
```

Compatibility fallback:

```text
join -s
```

### Discovery commands

```text
scanall
channel -s <n>
sniffbeacon
sniffraw
stopscan
```

Current action mapping:

- `AP Scan` -> `scanall`
- `Beacon Sniffer` -> `channel -s <n>` then `sniffbeacon`
- `Packet Sniffer` -> `channel -s <n>` then `sniffraw`
- `Tracked AP` -> `scanall`

Cold manual `Beacon Sniffer` and `Packet Sniffer` runs now bootstrap channel candidates with a
bounded `scanall` stage when the scheduler has no prior channel state.

### CSI commands

```text
csi -start -src passive -fmt summary [-sample <n>] [-duration <sec>] [-filter-mac <mac>]
csi -start -src passive -fmt raw [-sample <n>] [-duration <sec>] [-filter-mac <mac>]
csi -start -src router -fmt summary [-sample <n>] [-ping <hz>] [-duration <sec>] [-filter-mac <mac>]
csi -start -src router -fmt raw [-sample <n>] [-ping <hz>] [-duration <sec>] [-filter-mac <mac>]
csi -status
csi -stop
```

### Active commands

```text
channel -s <n>
sniffbeacon
attack -t deauth -s <src-mac> -d <dst-mac>
stopscan
```

Current active mapping:

- `Active Validation` -> fixed-channel owned-target preflight using `channel -s <n>` plus bounded
  `sniffbeacon`
- `Active Deauth Trial` -> fixed-channel bounded
  `attack -t deauth -s <allowlisted-bssid> -d ff:ff:ff:ff:ff:ff`

The Flipper app does not treat `Active Validation` as a generic scan anymore. It now records
explicit validation phases and whether the configured owned target SSID/BSSID was actually
observed during the bounded dwell.

## ESP32-to-Flipper Output

### CSI summary

```text
CSI_SUM CH:<n> RSSI:<dbm> MAC:<xx:..> LEN:<n> AMP_MEAN_X100:<n> AMP_STD_X100:<n> NF:<dbm> FWI:<0|1> SRC:<passive|router>
```

### Raw CSI

```text
CSI_DATA,...
```

### Link RSSI

```text
RSSI_LINK RSSI:<dbm> CH:<n> SSID:"<ssid>" IP:<ip>
```

### Router status and lifecycle

```text
WIFI_STATUS STATE:<...> SESSION:<0|1> SSID:"<ssid>" IP:<ip> CH:<n> RSSI:<dbm>
WIFI_EVENT EVENT:<...> SSID:"<ssid>" DETAIL:"<detail>" CH:<n> RSSI:<dbm>
```

### CSI status

```text
CSI_STATUS ACTIVE:<0|1> SRC:<...> FMT:<...> CH:<...> SAMPLE:<...> SEEN:<...> EMIT:<...> DROP:<...>
```

## Flipper-Side Structured Outputs

The Flipper app normalizes raw UART lines into:

- AP observations
- beacon observations
- CSI summary records
- capability records
- router link RSSI records
- router status/event records
- action metadata records
- scheduler window records

These are stored on the Flipper SD card and mirrored to host USB as structured NDJSON. Full raw
CSI is intentionally kept local in the raw UART log.

## Auto-Agent Policy Notes

The v0.6 auto agent uses this same API surface. It:

1. probes `fgcap`
2. bootstraps with `AP Scan`
3. runs scheduler-based passive discovery
4. injects passive CSI summary periodically
5. adds router link or router CSI actions when a Flipper profile is selected and firmware
   capabilities allow it
6. only uses active actions when explicitly configured and marked auto-eligible

Raw CSI actions and utility actions are never auto-selected.
