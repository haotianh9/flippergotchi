# Flipper Zero + ESP32-S3 extended endurance: 10-min Walk, 2×60 s waterfall & 30-run loop (2026-12-25)

Companion to [`flipper_s3_endurance_2026-12-25.md`](flipper_s3_endurance_2026-12-25.md) and
[`r5_unified_2026-12-25.md`](r5_unified_2026-12-25.md). Documents sustained Flipper Zero (`COM5`)
→ GPIO43/44 → ESP32-S3 Unified (`unified_r2.bin`, `337f06f3...`) endurance testing:

1. **Phase 1 — 10-min (600 s) passive Walk Survey (`session_370`)** + framed v2 export & manifest verification.
2. **Phase 2 — 2-min (2× 60 s) continuous `SDRSpec` waterfall (`session_371..372`)** at `4.00 FPS`.
3. **Phase 3 — 30-run E22 cross-service endurance loop (`session_373..402`)**: 6 rounds × `Beacon(ch6) → SDRSpec → SDRPwr → SDRIQ → Packet(ch6)`.
4. **Phase 4 — Flipper SD staging:** rebuilt `.fap` (`130,680 B`, `D12FFF29...`) and R5 unified bundle (`664,704 B`, `33F190EB...`, 4/4 exact sizes) uploaded & verified on Flipper SD.

All raw logs and pulled bundles stay under gitignored `tmp/flipper_s3_r5_endurance_2026-12-25/`.
No Wi-Fi passphrases, SSIDs, MACs, or raw IQ/PCAP payloads are committed.

## Aggregate totals (33 sessions, `session_370..402`)

| Metric | Value |
| --- | ---: |
| Total UART RX bytes (Flipper `COM5` ← S3 GPIO43) | **`620,932 B`** |
| Total `uart_dropped` | **`0`** |
| Total `parser_errors` | **`0`** |
| Max `rx_queue_peak` | **`744 B`** (10-min Walk Survey) |
| Contiguous `FGSDR SPECTRUM` sequence (unbroken since `session_333`!) | **`SEQ:0..659` (`660` frames, 0 S3 reboots across 70 sessions!)** |
| Raw binary `SDRIQ` CRC32 match (`4,096/4,096 B` each) | **`6/6` (`100.0%`)** |

## Phase 1 — 10-min (600 s) passive Walk Survey (`session_370`)

- Command: `tools/run_flippergotchi_action.py --action Walk --control-port COM5 --wait-seconds 600 --capture-stream --destination-root tmp/flipper_s3_r5_endurance_2026-12-25`.
- Health: **`277,087 B` RX**, **`uart_dropped=0`**, **`parser_errors=0`**, `rx_callbacks=8,423`, `rx_queue_peak=744 B`, `55` module outcomes.
- Telemetry (`session_370.jsonl`, `6,573,281 B`): `fgcap=10`, `beacon=4,539`, `scan_ap=1,198`, `packet_summary=80`.
- Exported via `tools/export_walk_survey.py --control-port COM5 --since-index 369 --label s3-unified-10min --destination-root tmp/flipper_s3_r5_endurance_2026-12-25/walk_export`:
  - `20` files, `privacy: pseudonymous-summary`, `checksums: 21`, `windows: 18`.
  - **`tools/verify_walk_manifest.py`:** **OK** (all 21 checksums verified).
  - **`analysis/analyze_walk_survey.py`:** **`53` unique BSSIDs** (`5.292` discoveries/min), **`1` segment**, `9` reference scans (29–41 BSSIDs, Jaccard overlap `0.6842–0.8205`).
  - **`tools/report_walk_bundle.py`:** **`discoveries/min=5.292`, `uart_drops=0`, `cleanup=yes`, `scheduler=available`**.
  - **Provenance caveat:** `session_370` executed on `.fap` `ED96F371...` before the rebuild (`D12FFF29...`), which `export_walk_survey.py` recorded from local `dist/flippergotchi.fap`.

## Phase 2 — 2× 60 s continuous `SDRSpec` waterfall (`session_371..372`)

Command run twice back-to-back: `tools/run_flippergotchi_action.py --action SDRSpec --channel 6 --dwell-ms 60000 --wait-seconds 64 --control-port COM5 --capture-stream`.

| Run | Session | Frames | `SEQ` range | FPS | `rx_bytes` | `uart_dropped` | `parser_errors` | `rx_queue_peak` | `DONE_OK` |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | `session_371.log` | `240` | `156..395` (contiguous) | `4.00` | `136,488` | `0` | `0` | `333 B` | `2` |
| 2 | `session_372.log` | `240` | `396..635` (contiguous) | `4.00` | `136,488` | `0` | `0` | `336 B` | `2` |
| **Total** | — | **`480`** | **`156..635`** | **`4.00`** | **`272,976`** | **`0`** | **`0`** | **`336 B`** | **`4`** |

## Phase 3 — 30-run E22 cross-service endurance loop (`session_373..402`)

6 rounds × `Beacon(ch6) → SDRSpec → SDRPwr → SDRIQ → Packet(ch6)` (7 s each, `--channel 6`):

- **Aggregate (`endurance_30run_summary.json`):** **`30/30` PASS**, **`70,869 B` RX**, **`uart_dropped=0`**, **`parser_errors=0`**, max `rx_queue_peak=319 B`.
- **`Beacon` (6×):** `78`, `78`, `84`, `86`, `79`, `81` (**`486`** beacons total).
- **`SDRSpec` (6×):** 4× 256-bin frames/run, contiguous **`SEQ:636..659`** (`24` frames, 0 S3 reboots).
- **`SDRPwr` (6×):** `MEAN:34/41/39/29/35/38 PEAK:139/135/134/140/115/136` (uncalibrated relative codes).
- **`SDRIQ` (6×):** **6/6 raw binary IQ `4,096/4,096 B` CRC32 OK** (`f91d7d6e`, `6e88b6fc`, `50b8dd03`, `7f5cfc96`, `be705c9b`, `ad3c3d2f`; `134 µs` each, zero CRLF mangling).
- **`Packet` (6×):** **`5/5` `packet_summary`** telemetry records parsed per round (**`30`** total).

| Round | `Beacon` (`rx`/cnt) | `SDRSpec` (`rx`/`SEQ`) | `SDRPwr` (`rx`/mean:peak) | `SDRIQ` (`rx`/CRC32) | `Packet` (`rx`/cnt) |
| --- | --- | --- | --- | --- | --- |
| R1 (`373..377`) | `4,087` / `78` | `2,440` / `636..639` | `207` / `34:139` | `4,333` / `f91d7d6e` OK | `676` / `5` |
| R2 (`378..382`) | `4,022` / `78` | `2,440` / `640..643` | `207` / `41:135` | `4,333` / `6e88b6fc` OK | `677` / `5` |
| R3 (`383..387`) | `4,339` / `84` | `2,440` / `644..647` | `207` / `39:134` | `4,333` / `50b8dd03` OK | `675` / `5` |
| R4 (`388..392`) | `4,361` / `86` | `2,440` / `648..651` | `207` / `29:140` | `4,333` / `7f5cfc96` OK | `675` / `5` |
| R5 (`393..397`) | `4,014` / `79` | `2,440` / `652..655` | `207` / `35:115` | `4,333` / `be705c9b` OK | `678` / `5` |
| R6 (`398..402`) | `4,107` / `81` | `2,440` / `656..659` | `207` / `38:136` | `4,333` / `ad3c3d2f` OK | `678` / `5` |

## Phase 4 — Flipper SD staging

1. **Updated `flippergotchi.fap` (`BLE:` `FGCAP` parsing + `find_record()` boundary fix):**
   - Local: `firmware/flipper_app/dist/flippergotchi.fap` (**`130,680 B`**, SHA-256 `D12FFF2906FB4EAD0F50189BC367560DD9D02E3FE39FCE46459C076B44F9E636`).
   - Uploaded to `/ext/apps/GPIO/flippergotchi.fap` via `COM5`; Flipper SD `size` confirmed **`130,680 B`**.
2. **R5 unified ESP Flasher bundle (`fw=unified-r5-1`, [`r5_unified_2026-12-25.md`](r5_unified_2026-12-25.md)):**
   Uploaded `release/esp_flasher/flippergotchi_s3_unified/` to `/ext/apps_data/esp_flasher/flippergotchi_s3_unified/` via `COM5` and verified exact byte sizes with `FlipperStorage.size(...)` (**4/4 matched**):

| File | Flash offset | Local SHA-256 | Size (local = SD) |
| --- | ---: | --- | ---: |
| `bootloader.bin` | `0x0` | `17209B65366761825B91ED1C0B14A9FCB5524F216920D7ED0D6461D5ADCFD8F7` | `18,832 B` |
| `partitions.bin` | `0x8000` | `C9A826E85500D14D1854CE78E47452D4614A1BE371BBD056278D2CB3398FBBFD` | `3,072 B` |
| `Firmware.bin` | `0x10000` | `33F190EB7FCBEE7C2CEB1281A0A6BF52CF216439C354FB99CAF3FDCFC2B31463` | `664,704 B` |
| `README.txt` | — | `340436DC1EDE5C20A030493F079D2F440442411656076E79ABCEA6A3135289C2` | `1,275 B` |

Standalone ESP-SDR S3 restore bundle (`/ext/apps_data/esp_flasher/flippergotchi_s3_espsdr/`, `D0B40288...`) remains untouched on Flipper SD. Currently flashed S3 firmware remains `unified_r2.bin` (`337f06f3...`) until R5 (`33F190EB...`) is flashed via Flipper `ESP Flasher` or PC CH343.

## Caveats

- All RF metrics (RSSI, `POWER MEAN/PEAK`, FFT codes) are **uncalibrated, relative, descriptive values** — not dBm.
- `session_370` executed on `.fap` `ED96F371...` before the rebuild/upload (`D12FFF29...`), which is why `export_walk_survey.py` recorded `D12FFF29...` from local `dist/flippergotchi.fap`.
- `unified-r5-1` (`33F190EB...`) is **staged on Flipper SD**, not yet flashed or hardware-tested on S3.
