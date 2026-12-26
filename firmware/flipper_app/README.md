# FlipperGotchi Flipper Zero App (`firmware/flipper_app/`)

Flipper Zero FAP (`v1.0`, built with `ufbt` for `Target: 7, API: 87.1`) providing one action catalog, two-level UI, UART transport, dual-CDC USB-UART bridge (`bridge=1`), structured SD logging, and host streaming.

## Layout

| Path | Role |
| --- | --- |
| `application.fam` | FAP manifest, entry point, stack size, icon metadata |
| `flippergotchi.c` | App shell, UI views, launch-arg parser, worker dispatch, lifecycle & teardown |
| `services/` | Modular C services (action registry, belief/policy, UART link & dual-CDC bridge, SDR/BLE/cell/CSI/Walk sessions, telemetry parser, storage logs, Wi-Fi profiles, host stream) |
| `images/`, `flippergotchi.png` | UI assets and launcher icon |
| `dist/` | Local `ufbt` build output (`flippergotchi.fap`, gitignored) |

### Key `services/` Modules

- **Catalog & capabilities:** `action_registry.{h,c}`, `app_config.h`, `capability_state.{h,c}`, `action_outcome.{h,c}`, `action_outcome_derive.{h,c}`
- **Transport & bridge:** `uart_link.{h,c}`, `uart_bridge.{h,c}` (dual-CDC `CDC1` transparent UART0 bridge), `host_stream.{h,c}`, `file_stream.{h,c}`
- **Radio & session handlers:** `sdr_session.{h,c}`, `router_session.{h,c}`, `walk_session.{h,c}`, `telemetry_parser.{h,c}`, `active_targets_config.{h,c}`, `active_trials.{h,c}`, `router_speed_test_config.{h,c}`
- **Storage, profiles & policy:** `storage_log.{h,c}`, `wifi_profiles.{h,c}`, `agent_belief.{h,c}`, `auto_policy.{h,c}`, `channel_scheduler.{h,c}`, `mission_state.{h,c}`, `text_util.{h,c}`

## Build (`ufbt`)

```powershell
cd firmware/flipper_app
ufbt
# Output: firmware/flipper_app/dist/flippergotchi.fap (do NOT run `ufbt launch` unapproved)
```

## Launch Arguments & Utility Actions

Arguments are passed via Flipper CLI `loader open "/ext/apps/GPIO/flippergotchi.fap" "<args>"`:

- `bridge=1,baud=115200` — Dual-CDC transparent UART0 bridge (`CDC1`, skips `app_alloc()` and startup `stopscan`, suitable for `UBOOTLOADER` + `esptool`)
- `action=<short_name>,autostart=1[,ch=<1..14>][,dwell=<ms>]` — Auto-launch a specific action (e.g., `BLEObs`, `LTEScan`, `NRScan`, `R9Sched`, `SDRSpec`, `SDRIQ`, `SDRTx`, `CSIPSum`, `ActScan`, `LabArm`, `LabDisarm`)
- `stream=<sd_path>[,offset=<bytes>]` — Framed SD file export over host-stream CDC

Utility actions in the `Utility` outer mode:

- `ESPBoot` (`UBOOTLOADER confirm=1`, keeps 5V OTG on exit)
- `ESPPwr` (cycles 5V OTG rail)
- `LabArm` (`fglab arm 30000 all`, sets `skip_stopscan_on_exit` so exiting does **not** send `stopscan` / disarm `fg_tx_gate`)
- `LabDisarm` (`fglab disarm`)

Startup recovery `stopscan` is automatically skipped when launching `ActScan`, `DirScan`, `SDRTx`, `LabArm`, or `LabDisarm` so `LabArm` followed by `ActScan`/`SDRTx` keeps the Lab TX gate armed.

See [docs/flippergotchi_architecture.md](../../docs/flippergotchi_architecture.md) for the full action catalog and [tools/README.md](../../tools/README.md) for host orchestration.
