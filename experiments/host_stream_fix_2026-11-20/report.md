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

`firmware/flipper_app/services/host_stream.c` now copies each line into a stable
in-flight buffer and emits 63-byte packets from the CDC TX completion callback:

- registers the CDC TX completion callback alongside the existing state callback;
- keeps one line in a dedicated buffer so caller scratch buffers cannot change
  underneath a multi-packet send;
- sends one packet at a time from the callback, staying one byte below the 64-byte
  USB packet size so no zero-length termination packet is needed;
- drops new lines while a line is in flight instead of interleaving them;
- resets an in-flight line on disconnect, because no further TX callback will arrive.

`flippergotchi_write_json_and_stream()` also guards the shared JSON scratch buffers
with a dedicated mutex while a line is copied to the host-stream service.

## Hardware validation (COM5/COM6, API 87.1)

| Run | FAP | Captured NDJSON lines | Valid JSON lines |
| --- | --- | ---: | ---: |
| `devrun_2026-11-20_185910_Walk` | before fix | 5 | 0 |
| `devrun_2026-11-20_190800_Walk` | mutex-only attempt | 6 | 0 |
| `devrun_2026-11-20_191548_Walk` | caller-side 64-byte chunks | 40 | 40 |
| `devrun_2026-11-20_212710_Walk` | caller-side 64-byte chunks, 220 s | 1,189 | 1,067 |
| `devrun_2026-11-20_214629_Walk` | callback-driven 63-byte chunks, 220 s | 1,729 | **1,729** |

The final 220 s Walk Survey completed normally, produced header/start/ARM/MARK/
reference/health/outcome/stop/footer records on SD, and every captured host-stream
line parsed as JSON. Repository checks remain green (24 tests, doc links, reward
parity, secret scan, evidence manifest).
