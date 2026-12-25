# Flipper Zero + ESP32-S3 unified bring-up & staging (2026-12-25)

Companion to [`r2_unified_flipper_2026-12-25.md`](r2_unified_flipper_2026-12-25.md) and
[`r2_unified_2026-12-25.md`](r2_unified_2026-12-25.md). Documents Flipper Zero (`COM5`)
deployment of the rebuilt unified-`FGCAP` `flippergotchi.fap`, SD staging of both ESP32-S3
ESP Flasher bundles, Windows PnP diagnosis, and the non-destructive `COM5`/`COM6` health probe.
No blind flashing was attempted because the ESP32-S3 is not currently attached to PC USB.

All raw probe logs stay under gitignored `tmp/flipper_s3_probe_2026-12-25/`. No Wi-Fi
passphrases, SSIDs, MACs, or raw IQ/PCAP payloads are committed.

## Windows PnP / COM port diagnosis

Scanned via `Win32_PnPEntity` and `pyserial.tools.list_ports`:

| Device | Port | VID:PID | Status |
| --- | --- | --- | --- |
| Flipper Zero (`<redacted-device>`) | `COM5` | `0483:5740` | `OK` (`ConfigManagerErrorCode=0`) |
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

## Next step to flash S3 Unified and run E03/E20/E22

Since S3 is currently **not visible on PC USB**, choose either safe path below (do **not** run blind unverified flashing):

### Option A — Flash from PC over CH343 USB (recommended for fast verification)
1. Ensure Flipper **Pin 1 (`3.3V`) is disconnected** if powering S3 from PC USB (keep `TX/RX/GND` or disconnect UART header during flash).
2. Plug the S3 CH343 USB port into the PC so `VID_1A86:PID_55D3` re-enumerates (e.g. `COM9`).
3. Flash `flippergotchi_s3_unified` (`--flash-mode dio --flash-freq 80m --flash-size 4MB`, offsets `0x0`, `0x8000`, `0x10000`), verify `UINFO` and `fgcap` at 115200 baud, then close the PC COM port.
4. Reconnect Flipper UART0 (`GPIO43/44` + `GND`) and run the end-to-end Flipper tests (`SDRSpectrum`, `SDRPower`, `SDRSnap`, `Beacon`, `APScan`, `Packet`, and Wi-Fi → SDR → Wi-Fi with zero reboot).

### Option B — Flash directly via Flipper `ESP Flasher` (no PC USB on S3)
1. Unplug S3 from PC USB so it is powered cleanly by Flipper (or a single supply sharing `GND`).
2. Hold **`BOOT`**, press **`RESET`**, release **`BOOT`** to enter S3 ROM download mode.
3. Open **GPIO → ESP Flasher** on Flipper and flash from `/ext/apps_data/esp_flasher/flippergotchi_s3_unified/`:
   - `bootloader.bin` → `0x0`
   - `partitions.bin` → `0x8000`
   - `Firmware.bin` → `0x10000`
4. Press **`RESET`**, launch **GPIO → FlipperGotchi**, and confirm `FGCAP API:2 CHIP:ESP32S3 SDR:1 LTE_RX:0 FLAGS:CSI,SDR`.

### Restore standalone ESP-SDR anytime
Repeat Option A (`--flash-size 2MB`, offsets `0x0`, `0x8000`, `0x10000`) or Option B using `/ext/apps_data/esp_flasher/flippergotchi_s3_espsdr/` (app SHA-256 `D0B40288...`, `S3SDR 6 burst 16380`).
