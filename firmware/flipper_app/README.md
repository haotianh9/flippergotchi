# FlipperGotchi Flipper Zero App (`firmware/flipper_app/`)

Flipper Zero FAP (`v1.0`, built with `ufbt` for `Target: 7, API: 87.1`) providing one action catalog, two-level UI, UART transport, dual-CDC USB-UART bridge (`bridge=1`), structured SD logging, host streaming, and scoped Wi-Fi/BLE laboratory controls. M26 RC1-2 is the current tested baseline; the [release checklist](../../docs/first_public_release.md) defines supported functions.

## Build Profiles (`ufbt`)

The app builds from a single `application.fam` manifest (`appid="flippergotchi"`) with fail-closed release admission by default (`services/app_config.h`):

```powershell
cd firmware/flipper_app

# Public release profile (fail-closed default: FLIPPERGOTCHI_PUBLIC_RELEASE=1)
ufbt

# Internal dev/bench profile (FLIPPERGOTCHI_PUBLIC_RELEASE=0)
ufbt --extra-define=FLIPPERGOTCHI_PROFILE_DEV=1
```

Output: `firmware/flipper_app/dist/flippergotchi.fap` (do NOT run `ufbt launch` unapproved).

| Profile | Macro | Admission Boundary |
| --- | --- | --- |
| `public_release` (default) | `FLIPPERGOTCHI_PUBLIC_RELEASE=1` | Excludes legacy intrusive/credential actions (`Deauth`, `EAPLab`, `EAPMan`, `PLab`) and experimental SDR TX (`SDRTx`) across registry, menus, CLI/launch args, UART dispatch, and `auto_policy`. Passive automation (`Auto`/`Bench`/`Walk`) is strictly zero-TX. |
| `dev` | `FLIPPERGOTCHI_PROFILE_DEV=1` (or `FLIPPERGOTCHI_PUBLIC_RELEASE=0`) | Retains legacy dev/bench actions for regression testing. Never distribute as public release artifact. |

## Layout

| Path | Role |
| --- | --- |
| `application.fam` | FAP manifest, entry point, stack size, icon metadata |
| `flippergotchi.c` | App shell, UI views, launch-arg parser, worker dispatch, lifecycle & teardown |
| `services/` | Modular C services (action registry, belief/policy, UART link & dual-CDC bridge, lab radio & config, SDR/BLE/cell/CSI/Walk sessions, telemetry parser, storage logs, Wi-Fi profiles, host stream) |
| `images/`, `flippergotchi.png` | UI assets and launcher icon |
| `dist/` | Local `ufbt` build output (`flippergotchi.fap`, gitignored) |

### Key `services/` Modules

- **Catalog, admission & capabilities:** `action_registry.{h,c}`, `app_config.h`, `capability_state.{h,c}`, `action_outcome.{h,c}`, `action_outcome_derive.{h,c}`
- **Standard low-power lab (RC1-1):** `lab_radio.{h,c}` (S3 `FGCAP`/`UINFO`/`UTX_*`/`UWIFI_*`/`UBLE_*`/`UESPNOW` protocol, fail-closed backend/power/scope admission, UART command filter, secret redaction), `lab_config.{h,c}` (non-secret SD config)
- **Transport & bridge:** `uart_link.{h,c}`, `uart_bridge.{h,c}` (dual-CDC `CDC1` transparent UART0 bridge), `host_stream.{h,c}`, `file_stream.{h,c}`
- **Radio & session handlers:** `sdr_session.{h,c}`, `router_session.{h,c}`, `walk_session.{h,c}`, `telemetry_parser.{h,c}`, `active_targets_config.{h,c}`, `active_trials.{h,c}`, `router_speed_test_config.{h,c}`
- **Storage, profiles & policy:** `storage_log.{h,c}`, `wifi_profiles.{h,c}`, `agent_belief.{h,c}`, `auto_policy.{h,c}`, `channel_scheduler.{h,c}`, `mission_state.{h,c}`, `text_util.{h,c}`

## Standard Low-Power Lab UI (`public_release`)

The menu inventory below describes implemented actions. The final supported list follows the release checklist; BLE client, SoftAP and ESP-NOW remain optional or deferred until their peer tests pass.

All standard low-power TX actions probe `fgcap`, `UINFO`, `UTX_STATUS`, and `UTX_POWER` first and **fail closed** on `rx_only`, unknown/wrong backends, missing compiled capabilities, disarmed state, or out-of-scope leases:

- **`Lab TX`** outer mode:
  - `Lab TX Status` (`LabStat`) — profile, capabilities, armed state & remaining lease, Wi-Fi/BLE TX power readback (`UTX_POWER`), RF owner
  - `Lab TX Arm (30s)` (`LabArm`) — explicit scoped operator authorization (`UTX_ARM confirm=1 scope=<std_scope> ms=<lease>`); never allows `sdr_tx`, `all`, or `auto=1` in release
  - `Lab TX Disarm` (`LabDisarm`) — immediate `STOP` + `UTX_DISARM`
- **`WiFi Lab`** outer mode:
  - `Active Scan` (`ActScan`), `Directed Active Scan` (`DirScan`)
  - `STA Link Exchange` (`LabSTA` -> `UWIFI_JOIN`, uses selected Wi-Fi Profile + optional UDP/TCP echo peer)
  - `SoftAP Lab` (`LabAP` -> `UWIFI_AP`, WPA2-PSK >= 8 chars from selected Wi-Fi Profile, bounded local echo server)
  - `ESP-NOW Peer` (`LabESPNow` -> `UESPNOW`, explicitly gated: requires Gate ON, unicast peer MAC, and 8-32 char RAM-only key)
- **`BLE Lab`** outer mode:
  - `BLE Advertising` (`BLEAdv` -> `UBLE_ADV`)
  - `BLE GATT Server` (`GattSrv` -> `UBLE_GATT_SRV`, displays ephemeral 6-digit MITM passkey on screen; supports `mitm`/`enc`)
  - `BLE GATT Client` (`GattCli` -> `UBLE_GATT_CLI`, connects to configured owned peer MAC with auth + echo integrity)

Exiting the app in `public_release` sends `UTX_DISARM` (unless entering `ESPBoot` ROM download mode) and scrubs RAM-only passkey/key buffers.

## Launch Arguments

Arguments are passed via Flipper CLI `loader open "/ext/apps/GPIO/flippergotchi.fap" "<args>"`:

- `bridge=1,baud=115200` — Dual-CDC transparent UART0 bridge (`CDC1`, skips `app_alloc()` and startup `stopscan`)
- `action=<short_name>,autostart=1[,ch=<1..14>][,dwell=<ms>]` — Auto-launch an admitted action (e.g., `BLEObs`, `SDRSpec`, `CSIPSum`, `LabStat`, `LabArm`, `LabDisarm`, `ActScan`, `LabSTA`, `LabAP`, `BLEAdv`, `GattSrv`, `GattCli`, `LabESPNow`). Excluded actions fail closed and never fall back to `AutoAgent`.
- `stream=<sd_path>[,offset=<bytes>]` — Framed SD file export over host-stream CDC

See [docs/flippergotchi_architecture.md](../../docs/flippergotchi_architecture.md) and [docs/low_power_radio_tx.md](../../docs/low_power_radio_tx.md).
