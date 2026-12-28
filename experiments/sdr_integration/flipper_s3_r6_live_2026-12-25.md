# Live Flipper Zero (`COM5`) <-> ESP32-S3 `r6` (`44bd4f04...`) multi-service validation (2026-12-25)

Companion to [`r5_s3_hw_validation_2026-12-25.md`](r5_s3_hw_validation_2026-12-25.md),
[`r6_cleanroom_pss_2026-12-25.md`](r6_cleanroom_pss_2026-12-25.md), and
[`flipper_s3_r5_endurance_2026-12-25.md`](flipper_s3_r5_endurance_2026-12-25.md).
Documents live Flipper Zero (`COM5`, powering S3 over 5V + GPIO43/44; S3 PC USB `COM9`
unplugged) running **`b_unified_s3_r6`** (`44bd4f0446bb8a7eddcb2a54c60bf481ec6d112f1029d6e5a208d00690bf4c43`,
`666,528 B`) across **36 consecutive sessions (`session_403..438`)**.

All raw logs and pulled artifacts stay under gitignored `tmp/flipper_s3_r6_live_2026-12-25/`.
No Wi-Fi passphrases, SSIDs, MAC addresses, or raw IQ/PCAP payloads are committed.

## Aggregate totals (36 sessions, `session_403..438`)

| Metric | Value |
| --- | ---: |
| Total UART RX bytes (Flipper `COM5` ← S3 GPIO43) | **`473,987 B`** |
| Total `uart_dropped` | **`0`** |
| Total `parser_errors` | **`0`** |
| Max `rx_queue_peak` | **`339 B`** |
| Contiguous `FGSDR SPECTRUM` sequence | **`SEQ:0..739` (`740` frames, 0 S3 reboots across all 36 sessions!)** |
| `BLE:0` parsed in `FGCAP` (`CSIPSum`/`SDR*` runs) | **`26/26` (`100.0%`)** |
| Raw binary `SDRIQ` CRC32 match (`4,096/4,096 B` each) | **`5/5` (`100.0%`)** |
| `csi_summary` telemetry records parsed (`CSIPSum`) | **`49`** (`22` standalone + `27` loop) |

## 1. Flipper SD `r6` bundle sync receipt (`COM5`)

Synced `/ext/apps_data/esp_flasher/flippergotchi_s3_unified/` from local
`release/esp_flasher/flippergotchi_s3_unified/` (`r6`) and verified exact byte sizes
with `FlipperStorage.size(...)` (**4/4 matched**):

| File | Flash offset | Local SHA-256 | Size (local = SD) |
| --- | ---: | --- | ---: |
| `bootloader.bin` | `0x0` | `EE55D21AE5E99EE89D1E394D4339FD29B9E314F01924C51238C8CEA286F0649A` | `18,832 B` |
| `partitions.bin` | `0x8000` | `C9A826E85500D14D1854CE78E47452D4614A1BE371BBD056278D2CB3398FBBFD` | `3,072 B` |
| `Firmware.bin` | `0x10000` | `44BD4F0446BB8A7EDDCB2A54C60BF481EC6D112F1029D6E5A208D00690BF4C43` | `666,528 B` |
| `README.txt` | — | `7E8EF3B55120F93E1345A8E4A47304609AA2842263B2B102E6877A1D1413FA1D` | `1,278 B` |

Standalone ESP-SDR S3 restore bundle (`/ext/apps_data/esp_flasher/flippergotchi_s3_espsdr/`, `d0b40288...`) untouched.

## 2. Open R5 Flipper `CSIPSum` regression — CLOSED (3/3 PASS)

Ran 3× `tools/run_flippergotchi_action.py --action CSIPSum --channel 6 --dwell-ms 10000 --wait-seconds 12 --control-port COM5 --capture-stream` (`csipsum_3x_summary.json`):

| Run | Session | `rx_bytes` | `uart_dropped` | `parser_errors` | `csi_summary` parsed | `DONE_OK` | `FGRADIO ERR` | `FGCAP` `BLE:0` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | `session_403.log` | `947` | `0` | `0` | `9` | `2` | `0` | Yes |
| 2 | `session_404.log` | `858` | `0` | `0` | `8` | `2` | `0` | Yes |
| 3 | `session_405.log` | `591` | `0` | `0` | `5` | `2` | `0` | Yes |

All 3 runs returned `obs=valid`, `FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:0 LTE_RX:0 FLAGS:CSI,SDR`, and `FGRADIO DONE STATUS:OK`.

## 3. 30-run multi-service loop (`session_406..435`) — 30/30 PASS

5 cycles × (`CSIPSum(ch6) → Beacon(ch6) → SDRSpec(ch6) → SDRPwr(ch6) → SDRIQ(ch6) → Packet(ch6)`, 7 s each, `r6_30run_summary.json`):

- **Aggregate:** `62,189 B` RX, `0` drops, `0` parser errors, `27` `csi_summary`, `395` beacons, `25` `packet_summary`, **`SEQ:0..19`** contiguous (`20` frames), **`5/5` raw binary IQ CRC32 OK** (`4,096/4,096 B` each, zero CRLF mangling), **`20/20` `BLE:0` parsed** across `CSIPSum`/`SDR*`.

| Round | `CSIPSum` (`rx`/cnt) | `Beacon` (`rx`/cnt) | `SDRSpec` (`rx`/`SEQ`) | `SDRPwr` (`rx`/mean:peak) | `SDRIQ` (`rx`/CRC32) | `Packet` (`rx`/cnt) |
| --- | --- | --- | --- | --- | --- | --- |
| R1 (`406..411`) | `351` / `2` | `4,804` / `93` | `2,438` / `0..3` | `213` / `42:139` | `4,339` / `652f35e3` OK | `682` / `5` |
| R2 (`412..417`) | `1,063` / `10` | `4,866` / `94` | `2,438` / `4..7` | `213` / `52:109` | `4,339` / `425edb5b` OK | `682` / `5` |
| R3 (`418..423`) | `440` / `3` | `3,415` / `66` | `2,440` / `8..11` | `213` / `31:137` | `4,339` / `c3465caf` OK | `677` / `5` |
| R4 (`424..429`) | `440` / `3` | `3,685` / `70` | `2,442` / `12..15` | `213` / `35:106` | `4,339` / `3a835f46` OK | `676` / `5` |
| R5 (`430..435`) | `974` / `9` | `3,798` / `72` | `2,442` / `16..19` | `213` / `38:118` | `4,339` / `49505be3` OK | `676` / `5` |

## 4. 3× 60 s continuous `SDRSpec` waterfall (`session_436..438`) — 720/720 frames

Ran 3× `--action SDRSpec --channel 6 --dwell-ms 60000 --wait-seconds 64 --control-port COM5 --capture-stream` (`r6_3x60s_summary.json`):

| Run | Session | Frames | `SEQ` range | FPS | `rx_bytes` | `uart_dropped` | `parser_errors` | `rx_queue_peak` | `BLE:0` | `DONE_OK` |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| 1 | `session_436.log` | `240` | `20..259` (contig) | `4.00` | `136,414` | `0` | `0` | `330 B` | Yes | `2` |
| 2 | `session_437.log` | `240` | `260..499` (contig) | `4.00` | `136,494` | `0` | `0` | `339 B` | Yes | `2` |
| 3 | `session_438.log` | `240` | `500..739` (contig) | `4.00` | `136,494` | `0` | `0` | `318 B` | Yes | `2` |
| **Total** | — | **`720`** | **`20..739`** | **`4.00`** | **`409,402`** | **`0`** | **`0`** | **`339 B`** | **`3/3`** | **`6`** |

<a name="caveats--honest-observations"></a>

## Observations and limits

- All RF metrics (RSSI, `POWER MEAN/PEAK`, FFT codes, `AMP_MEAN_X100`/`AMP_STD_X100`) are **uncalibrated, relative values** — not dBm.
- In standalone `CSIPSum` (`session_403..405`), sampled `csi_summary` records all reported `AMP_MEAN_X100:4527 AMP_STD_X100:2611` across `csi_len=256` and `128` at `RSSI=-46` — worth checking `wifi_rx` CSI summary scaling/refresh in a future pass.
- `COM5` was closed cleanly after testing; Flipper SD and S3 flash are now in exact sync on `r6` (`44bd4f04...`).
