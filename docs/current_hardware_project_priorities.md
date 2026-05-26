# Current Hardware Project Priorities

This note keeps the next project steps inside the current validated hardware boundary:

- `Flipper Zero`
- `current ESP32 Wi-Fi board`
- `current v0.6 FlipperGotchi app`
- `current owned Marauder-compatible firmware`
- `Flipper SD`
- `Windows Python / Wireshark analysis tools`

## Priorities

- `P0`: stabilize session and log alignment
  - keep `raw/telemetry/windows/modules` consistent for every action
  - make session cleanup and retained-run curation routine
- `P1`: make `Packet Sniffer` counters influence reward
  - move beyond beacon-only bias
  - bring `probes / data_frames / eapol` into scheduler value
- `P2`: run dedicated CSI stability work
  - `Passive CSI Summary`
  - `Router CSI Summary`
  - confirm stable structured CSI telemetry capture
- `P3`: compare scheduler strategies
  - baseline current score
  - compare against simpler or more exploratory policies through `Scheduler Benchmark`
- `P4`: treat `Active Validation` as passive-map ground truth
  - own AP only
  - no disruptive default behavior
- `P5`: keep `Controlled Deauth Lab` bounded and manual
  - own AP only
  - own client only
  - allowlist required
  - separate logs
  - not part of the default auto loop

## Explicitly Not Current Priorities

These may be future directions, but they are not part of the current roadmap:

- `GPS`
- `ESP32-C5`
- `LoRa`
- `HaLow`
- `openwifi`
- multi-node sensing
