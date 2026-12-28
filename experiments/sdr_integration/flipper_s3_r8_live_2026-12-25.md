# Live Flipper Zero <-> ESP32-S3 `unified-r8-0` (`BLE:1`) Validation (2026-12-25)

Status: **PASS (43/43 live sessions `session_439..481`; 115/115 `CSI_SUM` frames with 0 ramp hits; 6/6 IQ CRC32 OK; 1,320/1,320 `SDRSpec` frames @ 4.00 FPS; 0 drops)**

> Sanitization note: All raw session logs, raw binary IQ payloads, Wi-Fi SSIDs, BSSIDs/MAC addresses, and Walk bundles remain strictly under gitignored `tmp/flipper_s3_r8_live_2026-12-25/`. This report contains only sanitized metrics, sequence ranges, CRC32s, and verification outcomes.

## 1. Test Topology & Firmware Under Test

- **Topology:** Host PC -> USB CDC `COM5` (`0483:5740`) -> **Flipper Zero** -> 5V power + GPIO43/44 UART -> **ESP32-S3** (`COM9` PC USB **unplugged**).
- **ESP32-S3 firmware:** `fw=unified-r8-0` (`BLE:1`, `C:\fg\b_unified_s3_r8_ble`, `unified_r2.bin` `813,264 B`, SHA-256 `7e2b837b9999fd25ab05d18f892f6ac322afae7fc0ceccf759c8d8b98f80e903`, containing the `0x6001cd0c` CSI byte-ramp fix and passive NimBLE 5.0 observer).
- **Flipper capability banner observed across all `fgcap`-issuing sessions:** `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE`.

## 2. Step 1 — Ramp-Free `CSIPSum` Before-vs-After SDR Proof (`session_439..445`)

| Run | Session | Action (`ch=6`) | `BLE:1` | `DONE` | `CSI_SUM` Frames | `AMP_MEAN_X100` / `AMP_STD_X100` | Ramp Hits (`4527/2611`) | Notes |
|---|---|---|---|---|---|---|---|---|
| 1 | `session_439.log` | `CSIPSum` (10 s) | Yes | OK | 1 | `986 / 610` | `0` | Pre-SDR |
| 2 | `session_440.log` | `CSIPSum` (10 s) | Yes | OK | 1 | `1549 / 1065` | `0` | Pre-SDR |
| 3 | `session_441.log` | `SDRSpec` (5 s) | Yes | OK | 0 | n/a | `0` | `20` frames, `SEQ:0..19` contiguous |
| 4 | `session_442.log` | `SDRIQ` (5 s) | Yes | OK | 0 | n/a | `0` | `4,096 B` IQ CRC32 `c23b62be` **OK** |
| 5 | `session_443.log` | `CSIPSum` (10 s) | Yes | OK | 4 | `1506/1055`, `1513/1076`, `1478/1064`, `1078/608` | `0` | Post-SDR |
| 6 | `session_444.log` | `CSIPSum` (10 s) | Yes | OK | 1 | `958 / 611` | `0` | Post-SDR |
| 7 | `session_445.log` | `CSIPSum` (10 s) | Yes | OK | 1 | `1480 / 1059` | `0` | Post-SDR |

Result: **7/7 `BLE:1` & `DONE`, 8/8 real varying `CSI_SUM` frames, 0 `4527/2611` ramp hits, 0 `rx_bytes=0`.**

## 3. Step 2 — 30-Run Multi-Service Loop (`session_446..475`)

5 cycles x (`CSIPSum(ch6, 8 s)` -> `Beacon(ch6, 5 s)` -> `SDRSpec(ch6, 5 s)` -> `SDRPwr(ch6, 5 s)` -> `SDRIQ(ch6, 5 s)` -> `Packet(ch6, 5 s)`):

- **Execution & framing:** `30/30` `rc=0`, `30/30` `FGRADIO DONE STATUS:OK`, `0` `uart_drops`, `0` `parse_errors`, `0` `rx_bytes=0`.
- **Capability banner (`BLE:1`):** `20/20` of all `fgcap`-issuing actions (`CSIPSum`, `SDRSpec`, `SDRPwr`, `SDRIQ`). Note: legacy `Beacon` (`channel -s 6`, `sniffbeacon`, `stopscan`) and `Packet` (`channel -s 6`, `sniffraw -serial`, `stopscan`) do not issue `fgcap`.
- **CSI ramp check (`CSIPSum`):** `7` `CSI_SUM` frames across 5 runs (`AMP_MEAN_X100: 795-1548`, `AMP_STD_X100: 508-1058`), **`0` `4527/2611` ramp hits**.
  - Per-session: `session_446` `912/620`, `session_452` `1077/580`, `session_458` `1051/705`, `session_464` `1548/1058`, `session_470` `884/555`, `997/631`, `795/508`.
- **`SDRSpec`:** `5/5` contiguous (`100` frames total, `20` frames/run, `SEQ:0..19`).
- **`SDRIQ` (4,096 B raw binary IQ CRC32):** `5/5` **OK** — `session_450` `a3ef0d27`, `session_456` `c335abf8`, `session_462` `1bbb06db`, `session_468` `ccd2bdf5`, `session_474` `b9b352c8`.

## 4. Step 3 — 5x60 s Continuous `SDRSpec` Waterfall (`session_476..480`)

| Run | Session | Frames | FPS | `SEQ` Range | Contiguous | `BLE:1` | `DONE` | `rx_bytes` | Drops / Parse Errors |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `session_476.log` | `240` | `4.00` | `0..239` | Yes | Yes | OK | `136,388` | `0 / 0` |
| 2 | `session_477.log` | `240` | `4.00` | `240..479` | Yes | Yes | OK | `136,498` | `0 / 0` |
| 3 | `session_478.log` | `240` | `4.00` | `480..719` | Yes | Yes | OK | `136,498` | `0 / 0` |
| 4 | `session_479.log` | `240` | `4.00` | `720..959` | Yes | Yes | OK | `136,498` | `0 / 0` |
| 5 | `session_480.log` | `240` | `4.00` | `960..1199` | Yes | Yes | OK | `136,698` | `0 / 0` |

Result: **1,200/1,200 contiguous frames across 300 s at exact `4.00 FPS` (`SEQ:0..1199` unbroken across 5 separate sessions -> zero S3 reboots), `0` drops, `0` parse errors.**

## 5. Step 4 — 3-Minute Passive Walk Survey Regression (`session_481`)

- Exported bundle (gitignored): `tmp/flipper_s3_r8_live_2026-12-25/step4_walk_bundle/walk_2026-12-25_191056_r8-ble-live/` (`53` files, `51` windows, `54` checksums, `pseudonymous-summary`).
- `tools/verify_walk_manifest.py`: **OK** (manifest and all `54` checksums verified).
- `analysis/analyze_walk_survey.py`: `unique_bssids=50`, `segments=1`, `marks=2` (scripted at `~69.3 s` and `~122.6 s`), `overlap_with_previous=0.6061`, `uart_dropped_max_cumulative=0`, `parser_errors_max=0`, `rx_queue_peak_max=384`, `radio_cleanup_logged=true`, `radio_disconnect_commands=["stopscan"]`.
- `tools/report_walk_bundle.py`: `discoveries/min=16.827`, `uart_drops=0`, `cleanup=yes`, `scheduler=available`.
- Raw `session_481.log` audit: `4/4` `FGCAP ... BLE:1 FLAGS:CSI,SDR,BLE`, **`100` `CSI_SUM` frames (`AMP_MEAN_X100: 1040..2770`, `AMP_STD_X100: 567..2340`), `0` `4527/2611` ramp hits**.

<a name="6-combined-totals--honest-caveats"></a>

## 6. Combined results and limitations

| Metric | Result |
|---|---|
| Total live Flipper sessions | `43` (`session_439..481`) |
| `fgcap`-issuing sessions reporting `BLE:1` | `33/33` (Step 1: `7`, Step 2: `20`, Step 3: `5`, Step 4: `1` [`4` banners]) |
| Total `CSI_SUM` frames / `4527/2611` ramp hits | **`115 / 0`** (Step 1: `8`, Step 2: `7`, Step 4: `100`) |
| Raw binary `SDRIQ` `4,096 B` CRC32 | **`6/6` OK** (`session_442`, `450`, `456`, `462`, `468`, `474`) |
| `SDRSpec` contiguous frames (`4.00 FPS`) | **`1,320/1,320`** (Step 1: `20`, Step 2: `100`, Step 3: `1,200`) |
| UART drops / parse errors / S3 reboots | **`0 / 0 / 0`** |

Limits:
- This run exercised **existing FAP actions** (`CSIPSum`, `Beacon`, `Packet`, `SDRSpec`, `SDRPwr`, `SDRIQ`, `Walk`) against `unified-r8-0` (`BLE:1`); the new `ble -start [ms]` (`BLE_SUM`) Flipper-compat command and `ULTE_MIB_SELFTEST` were built offline in `unified-r8-1` (`C:\fg\b_unified_s3_r8_mib_ble`) and have not yet been flashed onto S3.
- Legacy `Beacon` and `Packet` actions do not send `fgcap`, so `BLE:1` is verified on all `fgcap`-issuing actions (`33/33`) rather than `Beacon`/`Packet`.
- Walk Survey ran stationary indoors (`segments=1`, scripted `MARK`s); RF power values remain uncalibrated.
