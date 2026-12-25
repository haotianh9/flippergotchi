# Flipper Zero + ESP32-S3 endurance, Walk Survey & 30 s continuous waterfall (2026-12-25)

Companion to [`flipper_s3_bringup_2026-12-25.md`](flipper_s3_bringup_2026-12-25.md) and
[`r2_unified_flipper_2026-12-25.md`](r2_unified_flipper_2026-12-25.md). Documents sustained
Flipper Zero (`COM5`) → GPIO43/44 → ESP32-S3 Unified (`unified_r2.bin`, `337f06f3...`)
endurance testing:

1. **180 s passive Walk Survey (`session_348`)** + framed v2 export & manifest verification.
2. **Rebuilt `.fap` (`130,596 B`, `ED96F371...`)** deployed to `/ext/apps/GPIO/flippergotchi.fap` with `--dwell-ms` continuous SDR support.
3. **Real 30 s continuous `SDRSpec` waterfall (`session_349`)** at `4.00 FPS`.
4. **20-run cross-service endurance loop (`session_350..369`)**: `Beacon(ch6) → SDRSpec → SDRPwr → SDRIQ → Packet(ch6)` × 4 rounds.
5. **Phase 3 (Flipper SD R3+R4 bundle staging):** updated `flippergotchi_s3_unified/` (`660,400 B`, `F8EF672D...`) uploaded and 4/4 exact-size verified on Flipper SD.

All raw logs and pulled bundles stay under gitignored `tmp/flipper_s3_endurance_2026-12-25/`.
No Wi-Fi passphrases, SSIDs, MACs, or raw IQ/PCAP payloads are committed.

## Aggregate totals (22 sessions, `session_348..369`)

| Metric | Value |
| --- | ---: |
| Total UART RX bytes (Flipper `COM5` ← S3 GPIO43) | **`159,191 B`** |
| Total `uart_dropped` | **`0`** |
| Total `parser_errors` | **`0`** |
| Max `rx_queue_peak` | **`400 B`** (Walk Survey) |
| Contiguous `FGSDR SPECTRUM` sequence (combined with prior `session_333..346`) | **`SEQ:0..155` (`156` frames, 0 S3 reboots across `333..369`!)** |
| Raw binary `SDRIQ` CRC32 match (`4,096/4,096 B` each) | **`4/4` (`100.0%`)** |

## 1. 180 s passive Walk Survey (`session_348`) & framed v2 export

- Command: `tools/run_flippergotchi_action.py --action Walk --control-port COM5 --wait-seconds 180 --capture-stream --destination-root tmp/flipper_s3_endurance_2026-12-25`.
- Health: **`44,422 B` RX**, **`uart_dropped=0`**, **`parser_errors=0`**, `rx_callbacks=1,670`, `rx_queue_peak=400 B`, `18` outcome records.
- Telemetry (`session_348.jsonl`, `1,065,741 B`): `fgcap=4`, `beacon=671`, `scan_ap=252`, `packet_summary=20`.
- Exported via `tools/export_walk_survey.py --control-port COM5 --since-index 347 --label s3-unified-3min --destination-root tmp/flipper_s3_endurance_2026-12-25/walk_export`:
  - `11` files, `privacy: pseudonymous-summary`, `checksums: 12`, `windows: 9`.
  - **`tools/verify_walk_manifest.py`:** **OK** (all checksums verified).
  - **`analysis/analyze_walk_survey.py`:** **`37` unique BSSIDs** (`12.319` discoveries/min), **`1` segment**, `2` reference scans (`22` and `29` BSSIDs, Jaccard overlap `0.6452`).
  - **`tools/report_walk_bundle.py`:** **`discoveries/min=12.319`, `uart_drops=0`, `cleanup=yes`, `scheduler=available`**.
  - **Provenance caveat:** `analysis.md` records `FAP SHA-256: ed96f371...` because `export_walk_survey.py` hashes the *current local* `dist/flippergotchi.fap` (rebuilt during the 3-minute Walk); `session_348` actually executed on the previous `.fap` (`D979D24C...`, `130,520 B`).

## 2. Updated `.fap` & real 30 s continuous `SDRSpec` waterfall (`session_349`)

- Uploaded rebuilt `firmware/flipper_app/dist/flippergotchi.fap` (**`130,596 B`**, SHA-256 `ED96F371B0C1A0E9D84F20FCD8F62AA35852FAAC887E44238D2D8227CF7EC774`) to `/ext/apps/GPIO/flippergotchi.fap`; Flipper SD `size` confirmed **`130,596 B`**.
- Command: `tools/run_flippergotchi_action.py --action SDRSpec --channel 6 --dwell-ms 30000 --wait-seconds 34 --control-port COM5 --capture-stream --destination-root tmp/flipper_s3_endurance_2026-12-25`.
- Result (`session_349.log`, `68,500 B`):
  - **`120` `FGSDR SPECTRUM` frames**, **`SEQ:20..139` contiguous (`4.00 FPS` exact)** — continued seamlessly from `session_346` (`SEQ:16..19`) with **zero S3 reboots** across the Walk Survey and `.fap` upload.
  - **`68,248 B` RX**, **`uart_dropped=0`**, **`parser_errors=0`**, `rx_callbacks=823`, `rx_queue_peak=341 B`, `DONE_OK=2`.

## 3. 20-run cross-service endurance loop (`session_350..369`)

4 rounds × `Beacon(ch6) → SDRSpec → SDRPwr → SDRIQ → Packet(ch6)` (7 s each, `--channel 6`):

- **Aggregate (`endurance_20run_summary.json`):** **`20/20` PASS**, **`46,521 B` RX**, **`uart_dropped=0`**, **`parser_errors=0`**, max `rx_queue_peak=251 B`.
- **`Beacon` (4×):** `71`, `73`, `92`, `75` beacons (**`311`** total).
- **`SDRSpec` (4×):** 4× 256-bin frames/run, contiguous **`SEQ:140..155`** (`16` frames, 0 S3 reboots).
- **`SDRPwr` (4×):** `MEAN:44/33/36/47 PEAK:111/131/113/130` (uncalibrated relative codes).
- **`SDRIQ` (4×):** **4/4 raw binary IQ `4,096/4,096 B` CRC32 OK** (`1172969c`, `11dac5f2`, `8b19150b`, `947c8870`; `134 µs` each, zero CRLF mangling).
- **`Packet` (4×):** **`5/5` `packet_summary`** telemetry records parsed per round (**`20`** total).

| Round | `Beacon` (`rx`/cnt) | `SDRSpec` (`rx`/`SEQ`) | `SDRPwr` (`rx`/mean:peak) | `SDRIQ` (`rx`/CRC32) | `Packet` (`rx`/cnt) |
| --- | --- | --- | --- | --- | --- |
| R1 (`350..354`) | `3,611` / `71` | `2,440` / `140..143` | `207` / `44:111` | `4,333` / `1172969c` OK | `673` / `5` |
| R2 (`355..359`) | `3,706` / `73` | `2,440` / `144..147` | `207` / `33:131` | `4,333` / `11dac5f2` OK | `674` / `5` |
| R3 (`360..364`) | `4,693` / `92` | `2,440` / `148..151` | `207` / `36:113` | `4,333` / `8b19150b` OK | `675` / `5` |
| R4 (`365..369`) | `3,889` / `75` | `2,440` / `152..155` | `207` / `47:130` | `4,333` / `947c8870` OK | `680` / `5` |

## 4. Phase 3 — Flipper SD staging of R3+R4 unified bundle

Uploaded updated `release/esp_flasher/flippergotchi_s3_unified/` (`fw=unified-r4-1`,
[`r3_r4_unified_2026-12-25.md`](r3_r4_unified_2026-12-25.md)) to
`/ext/apps_data/esp_flasher/flippergotchi_s3_unified/` on Flipper Zero (`COM5`) and verified
exact byte sizes with `FlipperStorage.size(...)` (**4/4 matched**):

| File | Flash offset | Local SHA-256 | Size (local = SD) |
| --- | ---: | --- | ---: |
| `bootloader.bin` | `0x0` | `17209B65366761825B91ED1C0B14A9FCB5524F216920D7ED0D6461D5ADCFD8F7` | `18,832 B` |
| `partitions.bin` | `0x8000` | `C9A826E85500D14D1854CE78E47452D4614A1BE371BBD056278D2CB3398FBBFD` | `3,072 B` |
| `Firmware.bin` | `0x10000` | `F8EF672D53606DFCF225423D70E6B939810AA9CD2BC09EB445F9C1B8FDA42E4C` | `660,400 B` |
| `README.txt` | — | `A6CCE7B53AB2E3BD53F7E4009FC6B586E1781ADD6FDB3C186A72FC9CBC6968D7` | `1,275 B` |

The standalone ESP-SDR S3 restore bundle (`/ext/apps_data/esp_flasher/flippergotchi_s3_espsdr/`,
`D0B40288...`) remains untouched on Flipper SD. Currently flashed S3 firmware remains
`unified_r2.bin` (`337f06f3...`) until R3+R4 is flashed via Flipper `ESP Flasher` or PC CH343.

## Caveats

- All RF metrics (RSSI, `POWER MEAN/PEAK`, FFT codes) are **uncalibrated, relative, descriptive values** — not dBm.
- `session_348` ran on `.fap` `D979D24C...` before the `.fap` rebuild/upload (`ED96F371...`), which is why `export_walk_survey.py` recorded the newer local `.fap` hash in `analysis.md`.
- R3+R4 (`F8EF672D...`) is **staged on Flipper SD**, not yet flashed or hardware-tested on S3.
