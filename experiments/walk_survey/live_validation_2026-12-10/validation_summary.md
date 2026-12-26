# Live validation — 2026-12-10

Hardware: Flipper control CDC `COM5`, host-stream CDC `COM6`, ESP32 via Flipper GPIO UART.
FAP rebuilt and installed with `ufbt` / `ufbt launch`: Target 7, API 87.1.

All run bundles are under `experiments/walk_survey/live_validation_2026-12-10/`.
Analyzer outputs are in `reports/`.

## Normal passive stop

Run `devrun_2026-12-10_201428_Beacon` (session 237, 15 s, `--capture-stream`):

- `start_debug.txt` contains `startup: radio recovery stopscan` and complete app-exit cleanup:
  `cleanup: app_free stop requested` and `cleanup: app_free worker idle, radio stop event recorded`.
- Module log contains `radio_state` `stop-command` and `worker-idle`, both with
  `disconnect_command=stopscan`.
- Analyzer: `radio_cleanup_logged=True`, startup recovery events 1, stop events 1,
  worker-idle events 1.
- Host stream: 45 valid NDJSON lines; all 6 device module records mirrored with matching
  `(type, tick)` keys.

## Router v2 connect and teardown

Run `devrun_2026-12-10_201507_RLink` (session 238, 15 s, `--capture-stream`):

- `FGCAP API:2 FLAGS:CSI,WIFI_SESSION,LINK_RSSI,RAW_CSI` parsed and selected the v2 path.
- Owned AP accepted the v2 connect: `WIFI_EVENT EVENT:GOT_IP` / `EVENT:CONNECTED` with
  session IP `[local address withheld]`. This resolves the previous external AP rejection for this session.
- Raw log shows one `TX wifi -connect` and one `TX wifi -disconnect`; no `TX stopscan`.
- Analyzer: `radio_router_teardown_events=2`, `radio_disconnect_commands=['stopscan', 'wifi -disconnect']`,
  `radio_cleanup_logged=True`. The `stopscan` entry is the startup recovery from the preceding
  launch; the router teardown itself was worker-owned `wifi -disconnect`.
- Host stream: 23 valid NDJSON lines; all 6 module records mirrored.

## Forced reboot and startup recovery

A Beacon run (session 239) was launched from the CLI and forcibly rebooted after 6 s with
`power reboot`. The CLI became ready again after reboot. The following run
`devrun_2026-12-10_201624_Beacon` (session 240, 15 s, `--capture-stream`) showed:

- `start_debug.txt` starts with `startup: radio recovery stopscan`.
- Module log records `radio_state` with `phase=startup`, `event=startup-recovery`,
  `reason=previous-session-unknown`, `disconnect_command=stopscan`.
- 39 telemetry lines were produced, so the ESP32 radio was not left orphaned.
- Normal stop records followed: `stop-command` and `worker-idle`, both `stopscan`.
- Analyzer: `radio_cleanup_logged=True`, recovery events 1, commands `['stopscan']`.
- Host stream: 45 valid NDJSON lines; all 6 module records mirrored.

## Framed archive path

The first full `--stream` dry run exposed a real host-tool bug:

1. Every MD5 verification failed with `SerialException("WriteFile failed (PermissionError 13)")`.
   The framed exporter stops/restarts the caller's CLI handle; after stream mode the reused handle
   can no longer write on Windows. A fresh `FlipperStorage` handle works immediately.
2. A rapid sequence also produced intermittent `STREAM_PORT_TIMEOUT` because the previous COM6
   reader thread had not released the interface before the next export.

Fixes applied:

- `tools/archive_flipper_data.py`: `reopen_control_storage()` replaces the CLI handle in a
  `finally` block after each stream export, so verification and subsequent files use a fresh port.
- `tools/fg_file_stream.py`: the reader thread is joined and COM6 is given a short release delay
  before the next export. Failed transfers now preserve their contiguous `.part` prefix instead of
  deleting it, so the next attempt can resume with `stream_offset` and device prefix-CRC verification.
- `tools/archive_flipper_data.py`: bounded retries (up to four attempts) with a fresh control handle
  on each stream error.

Validation of the fixes:

- Five sequential stream exports passed with `fgc-file-v2` and verified MD5 on every file, including
  a file that had previously failed.
- A previously failing 5,309-byte file (`session_100.log`) passed through the archive retry path.
- A 93,755-byte file (`session_119.log`) that failed three single-shot attempts verified through the
  archive path with resume: device/local MD5 `290e49a4a1db6c048d4041984b9303c1`, stream CRC32
  `0aec1f82`.
- Final representative dry-run sweep: 82/82 files verified, 0 failures. The exhaustive 968-file
  sweep was stopped after this representative window because each export is deliberately paced and
  the full pass would take hours; no new failure class appeared after the fixes.

## Regression checks

- `ufbt` build and `ufbt launch`: PASS (Target 7 / API 87.1).
- 42 `unittest` tests: PASS.
- `check_doc_links.py`: OK (76 markdown files).
- `check_reward_parity.py`: OK.
- `check_no_secrets.py`: OK (487 text files).
- `py_compile` for changed tools and `git diff --check`: OK (only LF→CRLF warnings).

## Conclusion

Live validation passed for normal passive stop, router API v2 connect/teardown, forced-reboot
startup recovery, app-exit cleanup, and complete host-stream mirroring. The archive dry run found
and fixed two host-side serial-lifecycle bugs; the repaired path now verifies representative,
previously failing, and large resumed exports with zero failures in the final sweep window.
