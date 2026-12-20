# Future Extensions

This note lists hardware and course directions that are intentionally out of scope for the current
FlipperGotchi study path.

Current boundary:

- `Flipper Zero`
- `current ESP32 Wi-Fi board`
- `current v1.0 FlipperGotchi app`
- `current owned Marauder-compatible firmware`
- `Flipper SD`
- `Windows Python / Wireshark analysis tools`

The established lesson sequence above is Wi-Fi/Marauder-specific. The broader project already has
hardware-validated manual receive-only ESP-SDR actions on ESP32-S2. That does not yet establish a
curated SDR curriculum or a unified radio image. S3 and integrated LTE are still research work;
see [the integration roadmap](../../docs/sdr_lte_integration_plan.md).

Future extensions only:

- `GPS`
- `ESP32-C5`
- `5 GHz-specific sensing`
- `Linux + monitor-mode USB adapter + Wireshark` raw-capture study branch
- `LoRa`
- `HaLow`
- `openwifi`
- multi-node synchronization
- external GPS/SD boards
- dual-C5 hardware variants

These items are not part of the current lesson sequence.

They are also not covered by the current retained validation data under
`experiments/flipper_sd/validation_snapshot_2026-05-23.md`.

For the in-boundary roadmap, use:

- `docs/current_hardware_development_guide.md`
- `docs/current_hardware_bandwidth_constraints.md`

## Separate Raw-Capture Study Branch

One especially useful future branch is:

- `Linux + monitor-mode USB adapter + Wireshark`

Purpose:

- validate how the current FlipperGotchi packet summaries relate to true raw wireless evidence

Example validation question:

- if FlipperGotchi says `channel 1` had `data_frames = 10`, does a same-place raw monitor capture
  also show clear data-frame activity on channel `1`?

Important distinction:

- this branch is **not** the same thing as the current-hardware `ESP32 promiscuous/sniffer`
  enhancement work
- the current-hardware ESP32 packet-sniffer expansion remains in
  `docs/current_hardware_development_guide.md` under `P2`

This branch is intentionally **not** in the current hardware course because it depends on:

- a Linux-capable host setup
- a monitor-mode-capable USB Wi-Fi adapter
- a raw Wireshark/pcap workflow outside the present Flipper/ESP32 stack

So it belongs in `future extensions`, not in the current validated lesson sequence.
