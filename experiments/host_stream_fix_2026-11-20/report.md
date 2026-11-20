# Host-stream NDJSON truncation fix — 2026-11-20

## Symptom

Live captures from COM6 contained garbled NDJSON: many ~60-byte prefixes of
`{"type":"event",...}` concatenated on one physical line, with no valid JSON
objects. The SD-card logs were intact, so this was a host-stream-only defect.

## Root cause

`furi_hal_cdc_send()` forwards directly to a USB IN endpoint. The CDC endpoint
max packet is 64 bytes; larger writes are silently truncated, and writes issued
before the previous TX completion callback are silently dropped. The previous
`flippergotchi_host_stream_send_line()` passed whole ~700-byte JSON lines in
one call (plus a second newline call), so each record lost everything after the
first packet and records ran together.

## Fix

`firmware/flipper_app/services/host_stream.c` now:

- registers the CDC TX completion callback and uses a semaphore to wait for the
  endpoint between packets;
- splits every line (including the added newline) into 64-byte chunks;
- keeps the whole line in one host-stream critical section so automation and
  UART callbacks cannot interleave packets;
- aborts a line on a 50 ms TX timeout instead of blocking forever after a
  disconnect.

## Hardware validation (COM5/COM6, API 87.1)

| Run | FAP | Captured NDJSON lines | Valid JSON lines |
| --- | --- | ---: | ---: |
| `devrun_2026-11-20_185910_Walk` | before fix | 5 | 0 |
| `devrun_2026-11-20_190800_Walk` | mutex-only attempt | 6 | 0 |
| `devrun_2026-11-20_191548_Walk` | chunked sender | 40 | 40 |

The final 25 s Walk Survey completed normally, produced header/start/action/
outcome/stop/footer records on SD, and all 40 host-stream lines parsed as JSON.
Repository checks remain green (24 tests, doc links, reward parity, secret
scan, evidence manifest).
