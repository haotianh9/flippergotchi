# Flipper Zero + ESP32-S3 unified bring-up & staging (2026-12-25)

Companion to [`r2_unified_flipper_2026-12-25.md`](r2_unified_flipper_2026-12-25.md) and
[`r2_unified_2026-12-25.md`](r2_unified_2026-12-25.md). Documents Flipper Zero (`COM5`)
deployment of the rebuilt unified-`FGCAP` `flippergotchi.fap`, SD staging of both ESP32-S3
ESP Flasher bundles, flashing `unified_r2.bin` (`337f06f3...`) to S3 on `COM9`, full
direct PC `COM9` verification (**10/10 R2 PASS + every Flipper-compat command PASS**),
and the subsequent live Flipper `COM5` `SDRPwr` probe showing `rx_bytes=0` while PC USB
remained attached to the S3 CH343 bridge.

All raw probe logs stay under gitignored `tmp/`. No Wi-Fi passphrases, SSIDs, MACs, or
raw IQ/PCAP payloads are committed.

## Windows PnP / COM port diagnosis

Scanned via `Win32_PnPEntity` and `pyserial.tools.list_ports`:

| Device | Port | VID:PID | Status |
| --- | --- | --- | --- |
| Flipper Zero (`[device name withheld]`) | `COM5` | `0483:5740` | `OK` (`ConfigManagerErrorCode=0`) |
| Flipper host-stream CDC (during app run) | `COM6` | `0483:5740` | Active during probe, closed cleanly |
| Bluetooth virtual serial links | `COM3`, `COM4` | — | Present (unrelated) |
| ESP32-S3 CH343 / native USB | — | — | **Not present** (no `1A86:55D3`, no `303A:*`) |

Only one PnP device on the host reported an error: `PANGP Virtual Ethernet Adapter Secure`
(`ConfigManagerErrorCode=22`, disabled virtual VPN NIC — unrelated to USB/Serial). Zero
errored USB or Serial devices were present.

## Flipper Zero deployment receipt (`COM5`)

1. **`flippergotchi.fap` (rebuilt with unified `FGCAP` prefix fix):**
   - Local: `firmware/flipper_app/dist/flippergotchi.fap` (`130,520 B`, SHA-256 `D979D24C4C82809510ABBF2ECCA25BAC84AD40396F82131CC33E425CEBE849E6`)
   - Remote: `/ext/apps/GPIO/flippergotchi.fap`
   - Verification: uploaded via `tools/push_flippergotchi_fap.py --port COM5`; Flipper SD `size` confirmed **`130,520 B`**.
2. **Existing Flipper SD check:**
   - `/ext/apps/GPIO/esp_flasher.fap`: **present**.
   - Existing `/ext/apps_data/esp_flasher/flippergotchi_v0_7` and `flippergotchi_v0_8` left untouched.
   - Pre-probe highest indices: `logs=322`, `telemetry=322`, `modules=322`.
3. **Staged S3 ESP Flasher bundles on Flipper SD (`/ext/apps_data/esp_flasher/`):**

| Bundle directory | File | Offset | Local SHA-256 | Size (local = SD) |
| --- | --- | ---: | --- | ---: |
| `flippergotchi_s3_unified/` | `bootloader.bin` | `0x0` | `17209B65366761825B91ED1C0B14A9FCB5524F216920D7ED0D6461D5ADCFD8F7` | `18,832 B` |
| `flippergotchi_s3_unified/` | `partitions.bin` | `0x8000` | `C9A826E85500D14D1854CE78E47452D4614A1BE371BBD056278D2CB3398FBBFD` | `3,072 B` |
| `flippergotchi_s3_unified/` | `Firmware.bin` | `0x10000` | `337F06F3CFAB130777C0F84B1C1D4881ADEF9838AEC3DD1AD33E419779BF4386` | `650,272 B` |
| `flippergotchi_s3_unified/` | `README.txt` | — | `0A31EE94D427A6E43AB7D6C32B86C962EAB953F72AF12E3D975E26D79D2A785A` | `1,275 B` |
| `flippergotchi_s3_espsdr/` | `bootloader.bin` | `0x0` | `98D190E8EB019DCCD0FB5AF896BB0B09F01353F072327309D7AD71B55B1F1660` | `20,896 B` |
| `flippergotchi_s3_espsdr/` | `partitions.bin` | `0x8000` | `7F00B6C042A89B15B0CAC534F82ED988CAF29278FF5700B0C511EB1B5BB7C820` | `3,072 B` |
| `flippergotchi_s3_espsdr/` | `Firmware.bin` | `0x10000` | `D0B40288C049F69AE9C121B3AAEA02A1507D4F7B89431A095C3AD484D29F9A49` | `675,056 B` |
| `flippergotchi_s3_espsdr/` | `README.txt` | — | `57F21E599356AEFB8B38473EE7D91AA068F015845B2D56EA64D11DC5AF55FF54` | `1,140 B` |

Every file was verified immediately after upload with `FlipperStorage.size(...)`; 9/9 sizes matched identically (`.fap` + 8 bundle files). Local staged bundles live in gitignored `release/esp_flasher/`.

## Read-only `COM5`/`COM6` probe against current S3

Ran:

```powershell
python tools/run_flippergotchi_action.py --action SDRPower --control-port COM5 --wait-seconds 6 --capture-stream --destination-root tmp/flipper_s3_probe_2026-12-25
```

Results (`session_323`, raw artifacts kept under gitignored `tmp/flipper_s3_probe_2026-12-25/devrun_2026-12-25_103216_SDRPower/`):

- **`COM5` RPC + `COM6` host-stream CDC:** **OK** (`stream_error: null`, `host_stream.ndjson` 2,866 B, `module_323.jsonl` 3,724 B, `uart_dropped: 0`, `parser_errors: 0`).
- **Clean lifecycle:** startup `stopscan`, operator stop `stopscan`, `worker-idle`, and `COM6` closed cleanly leaving only `COM5` active post-probe.
- **UART RX (`rx_bytes: 0`):** **expected** because S3 currently runs standalone ESP-SDR (`S3SDR 6 burst 16380`, `TRANSPORT UART 2000000`), not 115200 baud unified firmware.
- **Follow-up finding (launch-arg mapping):** `start_debug.txt` logged `action=Auto` (`APScan` ran with `TX fgcap`, `TX scanall`, `TX stopscan`) instead of `SDRPower` — worth checking `--action SDRPower` parsing in `flippergotchi.c` before running automated `SDRPower`/`SDRSpectrum`/`SDRSnap` scripts once S3 Unified is flashed.

## Live S3 flash + Phase A direct `COM9` verification (2026-12-25 update)

After ESP32-S3 (`VID_1A86:PID_55D3`, CH343 UART0 bridge) came online on **`COM9`**:

1. Closed any running Flipper app (`loader close` on `COM5`).
2. Flashed `C:\fg\b_unified_s3` (`unified_r2.bin`, `650,272 B`, SHA-256 `337F06F3CFAB130777C0F84B1C1D4881ADEF9838AEC3DD1AD33E419779BF4386`) to **`COM9`** (`--baud 460800 --before default-reset --after hard-reset --flash-mode dio --flash-freq 80m --flash-size 4MB`, offsets `0x0`, `0x8000`, `0x10000`). All three images hash-verified.
3. **`tools/test_unified_r2.py` on `COM9` @ 115200** (`tmp/r2_flipper_compat_com9_2026-12-25.json`): **PASS (10/10)** — `boot_id=5b54af97` (`POWERON`, 0 resets), `ULEASE_TEST ok=1`, cold `USDR` + `UWIFI`, `UCYCLE count=2 wifi_first` (`heap_int_delta=0 B`), `UCYCLE count=2 sdr_first` (`heap_int_delta=0 B`), `13/13` leases, `guard_b0=1 guard_b1=1 guard_b2=1`.
4. **Direct `COM9` Flipper-compat probe** (`tmp/r2_flipper_compat_direct_2026-12-25.log`, sanitized summary — no SSIDs/MACs committed):
   - `fgcap` → `FGCAP API:2 CHIP:ESP32S3 SDR:1 LTE_RX:0 FLAGS:CSI,SDR`
   - `fgradio status` → `FGRADIO MODE:IDLE STATE:READY`
   - `fgradio selftest` → `FGRADIO DONE STATUS:OK`
   - `fgsdr config -freq 2437 -rate 16 -fft 256 -avg 4 -gain auto` → `FGSDR CONFIG FREQ:2437 RATE:16 FFT:256 AVG:4`
   - `fgsdr power 600` → `FGSDR POWER MEAN:36 PEAK:144 UNIT:CODE`, `FGRADIO DONE STATUS:OK`
   - `fgsdr spectrum 600` → 3 valid 256-bin `FGSDR SPECTRUM` frames (`SEQ:0..2`), `FGRADIO DONE STATUS:OK`
   - `fgsdr snapshot 2048` → `DATA 2048 8c2e3b2a 134`, **4096/4096 B, CRC32 `8c2e3b2a` OK**, `FGRADIO DONE STATUS:OK`
   - `fgradio stop` → `FGRADIO DONE STATUS:OK`
   - `channel -s 6` → `Channel set to 6`
   - `sniffbeacon` → live beacons observed; `stopscan` → `FGRADIO DONE STATUS:OK`
   - `sniffraw -serial` → live `FGPKT_SUM CH:6 MGMT:55 CTRL:0 DATA:6 EAPOL:0 FCS_FAIL:0 UNIQUE_TX:9 UNIQUE_RX:5 ...` and `MGMT:113 DATA:9 ...`; `stopscan` → `FGRADIO DONE STATUS:OK`
   - `scanall` → live multi-channel AP scan (CH 1/2/5/6/7); `stopscan` → `FGRADIO DONE STATUS:OK`
   - Post-probe state: `boot_id=5b54af97` unchanged, **`19/19` leases** (`wifi_leases=10`, `sdr_leases=9`, `cleanup_count=19`), `heap_int_free=152,428 B` (`0 B` drift), `guard_b0=1 guard_b1=1 guard_b2=1`.
5. **Phase B live Flipper `COM5` `SDRPwr` probe** (`tmp/flipper_s3_live_2026-12-25/devrun_2026-12-25_104922_SDRPwr`, `session_324`):
   - `start_debug.txt` confirmed canonical short name `action=SDRPwr` entered cleanly (`worker: sdr action=SDRPwr enter`).
   - `session_324.log`: `TX fgcap`, `TX_OK fgcap`, `TX stopscan`, `TX_OK stopscan`.
   - `module_324.jsonl`: **`rx_bytes: 0`, `rx_callbacks: 0`, `uart_dropped: 0`, `parser_errors: 0`**, clean `worker-idle`.
   - Immediate post-probe `COM9` check still returned `UINFO` (`boot_id=5b54af97`, `uptime_ms=286230`), `FGCAP API:2 CHIP:ESP32S3 SDR:1 LTE_RX:0 FLAGS:CSI,SDR`, and unchanged `USTATUS` (`total_leases=19`, `last_release_ms=66594`, `heap_int_free=152,428 B`).
   - **Diagnosis (`[blocked-ch343]`):** With PC USB still attached to the S3 CH343 bridge, CH343 holds/contends on UART0 (`GPIO43/44`) against Flipper Pin 13/14 (or the Flipper-to-S3 UART jumpers are not passing traffic yet), leaving both directions blind to Flipper while PC `COM9` works cleanly. **`unified_r2.bin` (`337f06f3...`) was left flashed on S3.**

## Live Flipper Zero (`COM5`) <-> GPIO43/44 <-> ESP32-S3 Unified matrix — PASS (2026-12-25)

After unplugging the ESP32-S3 PC USB cable (`COM9` CH343 contention cleared), **Flipper Zero (`COM5`)** powered and drove `unified_r2.bin` (`337f06f3...`) over Pin 1 (`5V`), Pin 11 (`GND`), Pin 13 (`TX → GPIO44`), and Pin 14 (`RX → GPIO43`).

**Aggregate across 23/23 runs (`session_325..347`):** **`60,475 B` received, `0` UART drops, `0` parser errors, max `rx_queue_peak = 325 B`**. Every run used canonical launch names (`SDRSpec`, `SDRPwr`, `SDRIQ`, `Beacon`, `APScan`, `Packet`) and saved raw artifacts under gitignored `tmp/flipper_s3_live_2026-12-25/`.

### E03 + E22 — SDR cycles (3× each, 100% pass)

| Action | Sessions | `rx_bytes` | `uart_dropped` | `parser_errors` | Verified result |
| --- | --- | ---: | ---: | ---: | --- |
| `SDRPwr` (3×10 s + xseq) | `325`, `331`, `332`, `341` | `207` each | `0` | `0` | `FGCAP API:2`, `FGSDR CONFIG`, `POWER MEAN:36/45/48/42 PEAK:110/119/127/136`, `FGRADIO DONE STATUS:OK` |
| `SDRSpec` (3×10 s + xseq + 30 s) | `326`, `333`, `334`, `340`, `345`, `346` | `2,432–2,436` | `0` | `0` | 4× 256-bin `FGSDR SPECTRUM` frames/run; contiguous **`SEQ:0..19`** across `333..346` (zero S3 reboots) |
| `SDRIQ` (3×10 s + xseq) | `327`, `335`, `336`, `342` | `4,333` each | `0` | `0` | **4/4 raw binary IQ `4,096/4,096 B` CRC32 OK** (`1e2f72dc`, `82ff0f8c`, `7ffba0f2`, `b27540c7`; `134 µs`), zero CRLF mangling |

### Passive Wi-Fi on the SAME S3 image (no reboot)

| Action | Session | `rx_bytes` | `uart_dropped` | `parser_errors` | Verified telemetry parsed |
| --- | --- | ---: | ---: | ---: | --- |
| `Beacon` (bootstrap) | `328` | `3,672` | `0` | `0` | `47` `beacon` + `47` `scan_ap` |
| `APScan` | `329`, `344` | `3,608`, `3,322` | `0` | `0` | `46`/`42` `beacon` + `46`/`42` `scan_ap` |
| `Packet` (bootstrap) | `330` | `3,362` | `0` | `0` | `43` `beacon` + `43` `scan_ap` |
| `Beacon` (`--channel 6`, 10 s) | `337` | `3,549` | `0` | `0` | `70` `beacon` |
| `Packet` (`--channel 6`, 10 s) | `338` | `674` | `0` | `0` | `5` `packet_summary` (`MGMT:40→206`, `DATA:2→18`, `UNIQUE_TX:11→13`, `UNIQUE_RX:3→8`, `RSSI:-65/-66`) |

### Cross-service no-reboot sequence (`session_339..345`) & 30 s soaks (`session_346..347`)

- 7-step alternating sequence (`Beacon(ch6) → SDRSpec → SDRPwr → SDRIQ → Beacon(ch6) → APScan → SDRSpec`, 8 s each): **7/7 PASS**, `uart_dropped=0`, `parser_errors=0`, `SEQ:8..11` → `SEQ:12..15` contiguous across Wi-Fi/APScan/SDR transitions, `SDRIQ` CRC32 `b27540c7` OK.
- **30 s `SDRSpec` soak (`session_346`):** `rx=2,436`, `drop=0`, `perr=0`, `qpk=178`, `SEQ:16..19` (4 frames; honest caveat: current Flipper `sdr_worker` runs a single 1000 ms `fgsdr spectrum 1000` shot per launch then idles until operator stop).
- **30 s `Beacon` (`--channel 6`) soak (`session_347`):** `rx=3,867`, `drop=0`, `perr=0`, `qpk=145`, `76` beacons parsed cleanly.

### E20 — Direct PC `COM9` vs Flipper `COM5` comparison (115200 baud)

| Metric | Direct PC `COM9` | Flipper `COM5` → GPIO43/44 |
| --- | --- | --- |
| `FGSDR SNAPSHOT 2048` `capture_us` | `134 µs` | `134 µs` (4/4 runs) |
| `FGSDR SNAPSHOT 2048` payload / CRC32 | `4,096/4,096 B`, OK (`8c2e3b2a`) | `4,096/4,096 B`, **4/4 OK** |
| `FGSDR POWER` (`MEAN`/`PEAK`, uncalibrated) | `36` / `144` | `36–48` / `110–136` |
| `FGSDR SPECTRUM` frames per 1000 ms shot | 3 frames (600 ms shot) | 4 frames (1000 ms shot), `SEQ:0..19` contiguous |
| `FGPKT_SUM` parsing | `MGMT:55→113`, `DATA:6→9` | `MGMT:40→206`, `DATA:2→18` (`5/5` parsed) |
| Transport integrity | 0 errors | **`60,475 B`, `0` drops, `0` parser errors, max `qpk=325 B`** |

## Caveats & restore note

- All RF metrics (RSSI, `POWER MEAN/PEAK`, FFT codes) are **uncalibrated, relative, descriptive values** — not dBm.
- Flipper's `sdr_worker` currently runs one 1000 ms `SDRSpec`/`SDRPwr` shot per launch (so a 30 s wait tests idle cleanup stability, not continuous 30 s spectrum streaming).
- `SDRSpec` `session_326` logged `SEQ:3..6` before `session_333` started `SEQ:0..19` (a single power cycle occurred between `session_332` and `session_333`, then zero S3 resets across 14 consecutive sessions `333..346`).
- `unified_r2.bin` (`337f06f3...`) remains flashed on S3. To restore standalone ESP-SDR anytime, use Option A (`esptool --flash-size 2MB`, offsets `0x0`/`0x8000`/`0x10000`) or Option B (Flipper `ESP Flasher` with `/ext/apps_data/esp_flasher/flippergotchi_s3_espsdr/`, SHA-256 `D0B40288...`).
