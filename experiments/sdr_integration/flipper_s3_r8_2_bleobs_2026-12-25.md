# Live Flipper Zero Native `BLEObs` & 4-Radio Regression on `unified-r8-2` (2026-12-25)

Status: **PASS (43/43 live sessions `session_482..524`; 9/9 native `BLEObs` live `BLE_SUM` parsed; 57/57 `CSI_SUM` with 0 ramp hits; 5/5 IQ CRC32 OK; 820/820 `SDRSpec` contiguous @ 4.00 FPS; 0 drops)**

> Sanitization note: All raw session logs, raw binary IQ payloads, Wi-Fi SSIDs, BSSIDs/MAC addresses, BLE advertising payloads, and Walk bundles remain strictly under gitignored `tmp/flipper_s3_r8_2_bleobs_2026-12-25/`. This report contains only sanitized metrics, sequence ranges, CRC32s, and verification outcomes.

## 1. Test Topology & Images Under Test

- **Topology:** Host PC -> USB CDC `COM5` (`0483:5740`) -> **Flipper Zero** -> 5V power + GPIO43/44 UART -> **ESP32-S3** (`COM9` PC USB **unplugged**).
- **Flipper Zero FAP:** `firmware/flipper_app/dist/flippergotchi.fap` (`132,500 B`, SHA-256 `80456D1EC41170E37E5DDBC08BDBE70CBF4618225B3CD8C960E8BE076D162A0B`, `Target: 7, API: 87.1`, w/ native `BLEObs` & `BLE_SUM` parser).
- **ESP32-S3 firmware:** `fw=unified-r8-2` (`BLE:1`, `C:\fg\b_unified_s3_r8_nrmib_ble`, `unified_r2.bin` `821,072 B`, SHA-256 `786bec729ba5e0377426c160ee6eaece22ab4c679b71b6098e7e4d28b3a9a594`).

## 2. Step 1 — First-Ever Live Flipper Zero Native `--action BLEObs` (`session_482..485`)

All 4 runs probed `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE`, emitted `"capability_ble": true`, sent `ble -start <ms>`, parsed `BLE_SUM` natively into `"record_type": "ble_summary"` (`bssid=""`, `ssid=""`, zero MACs/payloads), and returned `FGRADIO DONE STATUS:OK`:

| Run | Session | Dwell (ms) | `ble_adv_count` | `ble_unique_count` | RSSI Min / Max / Mean | `rx_bytes` | Drops / Parse Errors |
|---|---|---|---|---|---|---|---|
| 1 | `session_482.log` | `3,000` | `158` | `24` | `-98 / -23 / -66` | `174` | `0 / 0` |
| 2 | `session_483.log` | `3,000` | `146` | `24` | `-98 / -23 / -67` | `174` | `0 / 0` |
| 3 | `session_484.log` | `3,000` | `144` | `21` | `-96 / -36 / -66` | `174` | `0 / 0` |
| 4 | `session_485.log` | `5,000` | `255` | `30` | `-98 / -23 / -66` | `174` | `0 / 0` |

## 3. Step 2 — 35-Run 7-Action 4-Radio Loop (`session_486..520`)

5 cycles x (`BLEObs(3 s)` -> `CSIPSum(ch6, 8 s)` -> `Beacon(ch6, 5 s)` -> `SDRSpec(ch6, 5 s)` -> `SDRPwr(ch6, 5 s)` -> `SDRIQ(ch6, 5 s)` -> `Packet(ch6, 5 s)`):

- **Execution & framing:** `35/35` `rc=0`, `35/35` `FGRADIO DONE STATUS:OK`, `0` `uart_dropped`, `0` `parse_errors`, `0` `rx_bytes=0`.
- **`BLEObs` (5/5 PASS):** all 5 parsed `capability_ble: true` and live `ble_summary`:
  - `session_486`: `163 adv / 27 uniq`
  - `session_493`: `164 adv / 24 uniq`
  - `session_500`: `162 adv / 21 uniq`
  - `session_507`: `143 adv / 21 uniq`
  - `session_514`: `155 adv / 24 uniq`
- **`CSIPSum` (5/5 PASS, `13` `CSI_SUM` frames, `0` `4527/2611` ramp hits):**
  - `session_487`: `1505/1209`, `1089/601`, `996/536`, `1056/548`, `987/823`, `1018/529`, `1519/1185`
  - `session_494`: `2814/2134`, `2674/2057`
  - `session_501`: `791/606`
  - `session_508`: `975/592`
  - `session_515`: `799/403`, `961/659`
- **`SDRSpec` (5/5 contiguous):** `100` frames total (`20`/run, unbroken `SEQ:0..99`).
- **`SDRIQ` (5/5 raw binary `4,096 B` CRC32 OK):** `session_491` `af053cc4`, `session_498` `7c7d1afd`, `session_505` `7fcc252c`, `session_512` `87258950`, `session_519` `041766e2`.

## 4. Step 3 — `3x60 s` Waterfall & 3-Min Walk Survey Regression (`session_521..524`)

### 4.1 `3x60 s` Continuous `SDRSpec` Waterfall (`session_521..523`)
| Run | Session | Frames | FPS | `SEQ` Range | Contiguous | `BLE:1` | `DONE` | `rx_bytes` | Drops / Parse Errors |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `session_521.log` | `240` | `4.00` | `100..339` | Yes | Yes | OK | `136,498` | `0 / 0` |
| 2 | `session_522.log` | `240` | `4.00` | `340..579` | Yes | Yes | OK | `136,498` | `0 / 0` |
| 3 | `session_523.log` | `240` | `4.00` | `580..819` | Yes | Yes | OK | `136,498` | `0 / 0` |

Note: Combined with Step 2 (`SEQ:0..99`), the S3 maintained an unbroken `SEQ:0..819` (`820` frames) across `8` separate `SDRSpec` sessions and `38` total sessions -> **zero S3 reboots**.

### 4.2 3-Minute Passive Walk Survey (`session_524`)
- Exported bundle (gitignored): `tmp/flipper_s3_r8_2_bleobs_2026-12-25/step3_walk_bundle/walk_2026-12-25_202955_r8-2-bleobs-live/` (`64` files, `62` windows, `65` checksums, `pseudonymous-summary`).
- `tools/verify_walk_manifest.py`: **OK** (manifest and all `65` checksums verified).
- `analysis/analyze_walk_survey.py`: `unique_bssids=51`, `segments=1`, `marks=2`, `overlap_with_previous=0.6136`, `uart_dropped_max_cumulative=0`, `parser_errors_max=0`, `rx_queue_peak_max=817` (`queue_cap_hit=false`), `heap_free_bytes_min=20,704`, `radio_cleanup_logged=true`.
- `tools/report_walk_bundle.py`: `discoveries/min=17.165`, `uart_drops=0`, `cleanup=yes`, `scheduler=available`.
- Raw `session_524.log` audit: `4/4` `FGCAP ... BLE:1 FLAGS:CSI,SDR,BLE`, **`44` `CSI_SUM` frames (`AMP_MEAN_X100: 1144..2791`, `AMP_STD_X100: 876..2344`), `0` `4527/2611` ramp hits**.

<a name="5-combined-totals--honest-caveats"></a>

## 5. Combined results and limitations

| Metric | Result |
|---|---|
| Total live Flipper sessions | `43` (`session_482..524`) |
| Native `BLEObs` live `BLE_SUM` sessions | **`9/9` PASS** (Step 1: `4`, Step 2: `5`; `143..255` adv, `21..30` uniq) |
| Total `CSI_SUM` frames / `4527/2611` ramp hits | **`57 / 0`** (Step 2: `13`, Walk: `44`) |
| Raw binary `SDRIQ` `4,096 B` CRC32 | **`5/5` OK** (`session_491`, `498`, `505`, `512`, `519`) |
| Unbroken `SDRSpec` frames (`4.00 FPS`) | **`820/820` (`SEQ:0..819`)** (Step 2: `100`, Step 3: `720`) |
| UART drops / parse errors / S3 reboots | **`0 / 0 / 0`** |

Limits:
- `BLEObs` is strictly passive aggregate observer-only (`BLE_SUM` emits only counts and aggregate RSSI, zero MACs/payloads).
- New offline `fgcell` / `CELL_SUM` (`fw=unified-r8-3`, `C:\fg\b_unified_s3_r8_cell_ble`) and Flipper `LTEScan`/`NRScan` FAP (`134,260 B`, `BBD49FEA...`) were built offline and have not yet been flashed onto S3 or pushed to Flipper SD; both boards remain on silicon-verified `unified-r8-2` (`786bec72...`) and `BLEObs` FAP (`80456D1E...`).
- Walk Survey ran stationary indoors (`segments=1`, scripted `MARK`s); RF power values remain uncalibrated.
