# Radio state restore acceptance

This checklist applies the Airgorah privileged-agent cleanup lesson to FlipperGotchi:
a stop is only valid when the radio path returns to a known idle/disconnected state
and that transition is visible in the retained evidence.

The Flipper app writes `radio_state` module records on every normal stop:

- `event=stop-command` — emitted after the scan-stop decision.
  - `stop_command_sent=true` for passive/active scan transports.
  - `router_teardown_by_worker=true` for router-transport actions; the app must
    not race `stopscan` against the worker's `wifi -disconnect`.
- `event=worker-idle` — emitted after the automation thread has joined, before
  log close.
- `disconnect_command` on each record names the actual teardown command:
  `stopscan` for passive/active and legacy router sessions, `wifi -disconnect`
  for router sessions when Wi-Fi API v2 is available.
- `cleanup:` lines in `start_debug.txt` record app-exit cleanup, including the
  case where no run was active.

`analysis/analyze_walk_survey.py` counts these records and reports
`radio_cleanup_logged`. A report with both events missing is not evidence of a
clean teardown.

## A. Passive or active scan stop

1. Connect Flipper and ESP32 on the validated wiring.
2. Run any non-router action, for example:
   ```bash
   python tools/run_flippergotchi_action.py --action BeaconSniffer --wait-seconds 15 --capture-stream
   ```
3. Stop with OK/Back or the harness stop.
4. Export the run and inspect `module_*.jsonl`.
5. Pass conditions:
   - one `radio_state` record with `event=stop-command`;
   - one with `event=worker-idle`;
   - `transport_kind=passive` or `active` as appropriate;
   - `stop_command_sent=true`;
   - no subsequent unexpected radio telemetry from ESP32 in the host stream.

## B. Router-transport disconnect

1. Configure an owned Wi-Fi profile and run `Router Link Check` or
   `Router Speed Test`.
2. Stop the run normally.
3. Pass conditions:
   - `radio_state` has `router_teardown_by_worker=true`;
   - `stop_command_sent=false` (no `stopscan` race);
   - worker retained disconnect ownership; `disconnect_command` records whether
     that was `wifi -disconnect` (API v2) or `stopscan` (legacy join fallback);
     if v2 `wifi -connect` fails twice, the worker tries the legacy `join` once
     and the recorded command follows that fallback, including when it fails;
   - for API v2, a subsequent `wifi -status` check reports disconnected/idle;
     for legacy sessions, the raw log must show `TX stopscan` once, owned by the
     worker, with no additional app-level `stopscan`;
   - no ESP32 brownout/restart in the session log.

## C. App exit / back-out cleanup

1. Start a run, then exit the FlipperGotchi app from the running screen.
2. Pass conditions:
   - `start_debug.txt` contains `cleanup: app_free stop requested` and
     `cleanup: app_free worker idle, radio stop event recorded`;
   - module records contain both `stop-command` and `worker-idle`;
   - relaunching the app finds the UART free and `fgcap` succeeds.

## D. Crash / power-cycle recovery

1. During a run, remove Flipper USB power or force-close the app without OK/Back.
2. Reconnect, relaunch FlipperGotchi, and run `fgcap` / `wifi -status` checks.
3. Pass conditions:
   - the next app launch writes `startup: radio recovery stopscan` to
     `start_debug.txt` and the next run's module log contains a
     `radio_state` record with `event=startup-recovery`;
   - ESP32 is not left in an orphaned scan/injection state;
   - a new `fgcap` returns cleanly;
   - router transport reports disconnected unless a new owned session is started;
   - the new session gets a fresh index and does not replay stale telemetry.
4. Record this as a hardware acceptance result; the crashed process cannot write
   its own final log event, so the next boot's behavior is the authoritative test.

## Analyzer check

```bash
python analysis/analyze_walk_survey.py <bundle> \
  --json-out experiments/walk_survey/radio_report.json \
  --md-out experiments/walk_survey/radio_report.md
```

The Markdown report must show `Radio cleanup logged: True` for normal stops.
For crash cases, cite this checklist and the next-boot observations instead.

## Hardware validation — 2026-11-29

- Passive Beacon stop (`devrun_2026-11-29_110452_Beacon`, session 220): both
  `stop-command` and `worker-idle` present with `disconnect_command=stopscan`.
- Router Link Check (`devrun_2026-11-29_110804_RLink`, session 222):
  `router_teardown_by_worker=true`, `stop_command_sent=false`, and
  `disconnect_command=stopscan` matching the single worker-owned `TX stopscan`;
  the ESP32 capabilities were API v1, so the legacy join/disconnect path was
  used rather than `wifi -disconnect`.
- Forced reboot during a live Beacon run: sessions 224/225 were empty, proving
  the orphaned-radio failure mode. After adding startup recovery, session 226
  logged `event=startup-recovery` and produced 47 beacon telemetry records.
- Framed v2 export of `module_222.jsonl`: 2,467 bytes, CRC32 `f1470dbf`, and a
  640-byte resume completed with device/local MD5
  `018c255a3f61c7ce744dd2092c462aa5`.
- After startup recovery, `FGCAP API:2 FLAGS:CSI,WIFI_SESSION,LINK_RSSI,RAW_CSI`
  is parsed reliably and the v2 router path is selected. When the owned AP
  rejected both `wifi -connect` attempts and the legacy fallback, session 236
  still recorded worker-owned teardown with `disconnect_command=stopscan`,
  matching the single `TX stopscan`. Host-stream capture also included all
  module records, including teardown, after extending capture through CLI close.

## Follow-up hardware acceptance — 2026-12-10 and 2026-12-19/20

- [December 10 validation](../experiments/walk_survey/live_validation_2026-12-10/validation_summary.md):
  normal passive stop, successful router API v2 connection and worker-owned disconnect,
  forced-reboot startup recovery, and complete module mirroring were observed.
- [SDR Phase 2 acceptance](../experiments/sdr_integration/phase2_uart_acceptance_final_20261219_234724/report.md):
  all 30 repeated runs completed, returned successful completion markers and recorded normal cleanup.
  The SDR worker uses its own stop request; existing Marauder `stopscan` recovery evidence must
  not be interpreted as universal recovery across backends.

A future single-image system must independently demonstrate safe teardown, timeout, restart and
resource release for each backend. Those combined-firmware gates are not validated.
