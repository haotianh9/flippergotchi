# FlipperGotchi — Quickstart

> **Release & `develop` status (2027-01-01):** Public [`v1.0.0-alpha.1`](https://github.com/haotianh9/flippergotchi/releases/tag/v1.0.0-alpha.1) (`635c5d65`, `master` `016a1a4` with printed and assembled [`hardware/s3_backpack/`](../hardware/s3_backpack/README.md)) ships M26-qualified `unified-rc1-2` + scoped `public_release` FAP. On `develop` (`66419b8`), Native USB (`303A:1001`) direct flashing, 16k IQ batch capture, 1-hour Observatory + UI soak, `2 × 60 min` endurance soaks with the `libpp.a` CSI RX-descriptor guard, and Space Observatory Phase 2 live diagnostics/BLE 1M raw-IQ decoding passed bench qualification. RC6/RC7 owner publication governance closed on `2027-01-01`; see the [release checklist](first_public_release.md) for remaining physical/field checks (`A1` CH343/4-wire reconnect, `A2` `3 × 30 min` portable Walk Surveys).

This guide covers hardware, wiring, firmware installation, passive observations, authorized Wi-Fi/BLE communication, session export, and offline analysis.

---

## 1. Supported Hardware and Host Requirements

| Component | RC1-1 Qualification Target | Notes / Limitations |
| --- | --- | --- |
| **Flipper Zero** | Official Flipper firmware matching pinned `f7` SDK `1.4.3` (FAP API `87.1`) | Working microSD card (FAT32/exFAT) and USB-C data cable required. Do **not** assume third-party firmware support. |
| **ESP32-S3 Board** | `ESP32-S3` QFN56 rev `v0.2`, `16 MB` QSPI/DIO flash, `8 MB` PSRAM, `UART0` on `GPIO43` (TX) / `GPIO44` (RX), CH343 USB-UART (`VID 1A86 / PID 55D3`), and Native USB-JTAG (`VID 303A / PID 1001`) | Uses a `4 MB` DIO (`80 MHz`) partition layout compatible with 4/8/16 MB modules. Optional 3D-printed and assembled clip-on enclosure for the `57 × 28 mm` short-form board is in [`hardware/s3_backpack/`](../hardware/s3_backpack/README.md). Other S3 boards/revisions are **not** assumed supported until independently qualified. |
| **Host Computer** | Python `3.11+` (stdlib-only for offline analysis; `pyserial` and `esptool` for flashing/live streaming) | Windows is the currently demonstrated host; Linux/macOS onboarding is pending independent qualification. |
| **Matched Software Pair** | `public_release` Flipper FAP (`flippergotchi.fap`) + Unified ESP32-S3 `public_unified` (or optional `rx_only`) firmware | Do **not** substitute `private_lab` bench images, historical `unified-r*` builds, S2/Marauder, or standalone ESP-SDR firmware. |

---

## 2. Wiring, Power Budget, and USB CDC Ports

### 2.1 Four-Wire GPIO UART Harness (3.3 V Logic)

Power off both devices before connecting wires. Confirm your board schematic and silkscreen pin labels first.

| Signal | Flipper Zero GPIO Pin | ESP32-S3 Pin | Electrical / Safety Rule |
| --- | --- | --- | --- |
| **Power Supply** | Pin `1` (`5V` OTG out) | Board `5V` / `VIN` (regulator input) | **Preferred:** powers S3 through its onboard 5 V → 3.3 V LDO. Verify your board accepts 5 V on `VIN`/`5V`. Never feed 5 V into `3V3` or any GPIO. |
| **Ground** | Pin `8`, `11`, or `18` (`GND`) | `GND` | Mandatory common ground reference. |
| **UART TX → RX** | Pin `13` (`TX` / USART TX, `3.3 V`) | `GPIO44` (`RXD0`, `3.3 V`) | 3.3 V logic only; `115200` baud, `8N1`, no flow control. |
| **UART RX ← TX** | Pin `14` (`RX` / USART RX, `3.3 V`) | `GPIO43` (`TXD0`, `3.3 V`) | 3.3 V logic only; `115200` baud, `8N1`, no flow control. |

**OTG Power Budget and Electrical Guardrails:**

- Flipper Zero Pin `1` (`5V` OTG boost) provides up to ~`1 A` nominal, while Pin `9` (`3V3`) has a much tighter current limit and can brown out during 2.4 GHz Wi-Fi/BLE RF peaks. Power the S3 devkit through its regulated `5V`/`VIN` input within Flipper's OTG budget (keep sustained load comfortably below `500 mA` and watch for `BROWNOUT` in `UINFO boot_reason`).
- **Never connect competing power supplies:** unplug the S3 board's USB cable whenever the S3 is wired to Flipper 5 V OTG.
- **Prevent CH343 UART0 contention:** the S3 board's CH343 USB-UART bridge (`VID 1A86 / PID 55D3`) shares `GPIO43/44` (`UART0`). Disconnect the S3 USB cable before running Flipper-to-S3 sessions or PC-via-Flipper updates.
- **Reset behavior on 4-wire harnesses:** toggling Flipper `power 5v 0/1` does not reliably cold-reset ESP32-S3 on a 4-wire harness because UART TX lines can partially back-power the rail. Use a physical `RST` tap or `esptool --after watchdog-reset` (Path C below).

### 2.2 Connection Diagrams (ASCII and Mermaid)

```text
Normal Operation / PC-via-Flipper Path (S3 USB UNPLUGGED):

  +-------------------+  USB-C (Dual CDC while FAP runs)   +------------------------+
  |   Host Computer   | <================================> |      Flipper Zero      |
  |  Control CDC (0)  |   MI_00: CLI / storage / loader    |  (VID 0483 / PID 5740) |
  |  Stream  CDC (1)  |   MI_02: NDJSON / fgc-v2 / bridge  |  microSD: /ext/apps... |
  +-------------------+                                    +--+----+----+----+------+
                                                              |    |    |    |
                                                        Pin 1 | 8  | 13 | 14 |
                                                         (5V) |(GND)|(TX)|(RX)|  3.3V UART0
                                                              |    |    |    |   115200 8N1
                                                              v    |    v    ^
                                                           +--+----+----+----+------+
                                                           | 5V   GND  RXD0 TXD0    |
                                                           |          (G44) (G43)   |
                                                           |    ESP32-S3 Board      |
                                                           |  (CH343 USB UNPLUGGED) |
                                                           +------------------------+

Direct USB Install / Recovery Path (DISCONNECTED FROM FLIPPER):

  +-------------------+  USB Data Cable (CH343 / USB-JTAG) +------------------------+
  |   Host Computer   | <================================> |    ESP32-S3 Board      |
  |     esptool /     |   0x0 bootloader, 0x8000 part.,    | (Flipper wires OFF;    |
  |    Web Flasher    |   0x10000 Firmware.bin (4MB DIO)   |  BOOT+RST for ROM DL)  |
  +-------------------+                                    +------------------------+
```

```mermaid
flowchart LR
  Host["Host PC (Python / esptool)"]
  CtrlCDC["Flipper Control CDC (MI_00 / ttyACM0)"]
  StreamCDC["Flipper Stream/Bridge CDC (MI_02 / ttyACM1)"]
  Flipper["Flipper Zero (VID 0483:5740 + microSD)"]
  S3["ESP32-S3 (GPIO44 RXD0 / GPIO43 TXD0)"]

  Host -->|"CLI, storage, loader"| CtrlCDC
  Host <-->|"NDJSON mirror, fgc-v2 export, bridge=1"| StreamCDC
  CtrlCDC <--> Flipper
  StreamCDC <--> Flipper
  Flipper -->|"Pin 1 (5V OTG) + Pin 8 (GND)"| S3
  Flipper -->|"Pin 13 TX -> GPIO44 RXD0 (3.3V, 115200)"| S3
  S3 -->|"GPIO43 TXD0 -> Pin 14 RX (3.3V, 115200)"| Flipper
```

### 2.3 USB CDC Control vs. Host-Stream Ports

Port names such as `COM5` / `COM6` (Windows) or `/dev/ttyACM0` / `/dev/ttyACM1` (Linux) are **examples only** — always inspect your OS device list.

| Interface | USB ID / Interface | When Present | Purpose |
| --- | --- | --- | --- |
| **Flipper Control / RPC CDC** | `VID 0483 / PID 5740` (`MI_00`) | Always when Flipper USB is connected | Flipper CLI, `loader open/close`, `storage` SD pulls, key injection |
| **Flipper Host-Stream / Bridge CDC** | `VID 0483 / PID 5740` (`MI_02`) | **Only while FlipperGotchi FAP is running** | Bounded live NDJSON mirror (`63 B` chunks, `30 ms` send cap), `fgc-file-v2` framed export, or transparent `bridge=1` S3 UART passthrough. Note: on Windows, opening/closing dual CDC briefly re-enumerates the control port. |
| **ESP32-S3 Direct USB** | CH343 `1A86:55D3` or S3 Native USB-JTAG `303A:1001` | Direct USB install / recovery (Flipper disconnected); on `develop` (`88de856`), Native USB `303A:1001` also supports direct IQ8 burst capture, Observatory sweeps, and endurance runs | Blank-board flashing (`esptool`), direct recovery/rollback, direct diagnostics, and (`develop`) host IQ/Observatory capture |

---

## 3. Installation, Update, and Rollback (Three Distinct Paths)

### 3.0 Pre-Flash Verification (Mandatory for All Paths)

Before flashing **anything**:

1. Obtain the matched candidate release files:
   - Flipper app: `flippergotchi-v1.0.0-alpha.1.fap` (`public_release` profile; renamed to `flippergotchi.fap` on the Flipper SD card)
   - ESP32-S3 bundle ZIP: `flippergotchi-s3-unified-v1.0.0-alpha.1.zip` (or optional compile-time `flippergotchi-s3-rx-only-v1.0.0-alpha.1.zip`), which unpacks into `<release-dir>` containing `bootloader.bin`, `partitions.bin`, `Firmware.bin`, `manifest.json`, `SHA256SUMS.txt`, `LICENSE`, and `THIRD_PARTY_NOTICES.md`
   - Integrity files: top-level `SHA256SUMS.txt`, `candidate_manifest.json`, `sbom_rc1.spdx.json`, and `THIRD_PARTY_NOTICES.md`
2. **Verify SHA-256 checksums before flashing** (run once in your downloads directory against top-level `SHA256SUMS.txt`, then unpack the S3 ZIP and run again inside `<release-dir>`):
   - **Linux / macOS:**
     ```sh
     cd <release-dir>
     sha256sum -c SHA256SUMS.txt
     ```
   - **Windows PowerShell:**
     ```powershell
     Set-Location <release-dir>
     Get-Content SHA256SUMS.txt | ForEach-Object {
         $expected, $file = $_ -split '\s+', 2
         $actual = (Get-FileHash -Algorithm SHA256 $file.Trim()).Hash.ToLower()
         if ($actual -ne $expected.ToLower()) { throw "SHA-256 MISMATCH for $file" }
         Write-Host "OK  $file"
     }
     ```
3. **Inspect `manifest.json` and `candidate_manifest.json`:** confirm:
   - In `<release-dir>/manifest.json`: `profile` is `"public_unified"` (or `"rx_only"` if you chose the receive-only build) — **never** `"private_lab"`.
   - `tx_flags.sdr_tx` is `false` and `tx_flags.auto_arm` is `false`.
   - `provenance.build_matches_packaging_head` is `true` (not a stale/mixed build).
   - `board_config.partitions_csv_sha256` and `board_config.partitions_bin_sha256` match the verified `4 MB` layout (`nvs` `0x9000` 24 KiB, `phy_init` `0xf000` 4 KiB, `factory` `0x10000` 4,032 KiB).
   - In top-level `candidate_manifest.json`: `provenance.all_artifacts_same_commit` is `true` and `flipper_fap[0].sha256` matches the `.fap` file you are installing (inside an individual S3 bundle's `manifest.json`, `flipper_fap` is `null` unless staged locally with `--fap`).
4. **Back up existing Flipper SD data** (`/ext/apps_data/flippergotchi/`) and keep a local copy of your last known-good firmware bundle for rollback (Path B).
5. **Install the matching Flipper `.fap`:** copy `flippergotchi-v1.0.0-alpha.1.fap` (renamed to `flippergotchi.fap`) to `/ext/apps/GPIO/flippergotchi.fap` on the Flipper microSD card (via qFlipper or Flipper CLI storage upload). **Installing the `.fap` does NOT flash ESP32-S3 firmware.**

---

### Path A — Blank-Board First Install (Direct USB)

> **Installation tests:** The [RC5 host rehearsal](../experiments/sdr_integration/rc5_onboarding_rehearsal_2026-12-28.md) verified the partition table, image headers, checksums, FAP metadata, and example reproduction. For `v1.0.0-alpha.1`, demonstrated install/recovery used Path C (4-wire Flipper dual-CDC bridge). On `develop` (`88de856`), direct Native USB (`303A:1001`) `esptool` flashing and `rx_only`/rollback cycles passed `3/3` hash verification on an already-provisioned S3 board ([2026-12-31 report](../experiments/sdr_integration/alpha2_candidate_endurance_observatory_qual_2026-12-31.md)). Independent blank-board installation is unverified.

Use Path A for a brand-new or factory-blank ESP32-S3 board.

1. **Disconnect the ESP32-S3 completely from Flipper Zero** (remove all 4 GPIO wires).
2. Connect the ESP32-S3 directly to your computer with a USB data cable and locate its serial port (`<S3_USB_PORT>`, e.g., `COM9` or `/dev/ttyUSB0`).
3. Verify the exact three binary offsets from `manifest.json`:

   | Flash Offset | File | Role |
   | --- | --- | --- |
   | `0x0` | `bootloader.bin` | ESP32-S3 second-stage bootloader (NOTE: `0x0` on S3, **not** `0x1000`) |
   | `0x8000` | `partitions.bin` | Validated 4 MB partition table (`nvs` `0x9000` 24 KiB, `phy_init` `0xf000` 4 KiB, `factory` `0x10000` 4,032 KiB) |
   | `0x10000` | `Firmware.bin` | Unified S3 Radio OS application (`public_unified` or `rx_only`) |

4. **Option A1 — Flash with `esptool` (recommended):**
   If the board does not auto-enter ROM download mode, hold **`BOOT` (`GPIO0`)**, tap **`RST`**, and release **`BOOT`** before running:
   ```sh
   python -m esptool --chip esp32s3 -p <S3_USB_PORT> -b 460800 \
     --before default-reset --after hard-reset \
     write-flash --flash-mode dio --flash-freq 80m --flash-size 4MB \
     0x0 <release-dir>/bootloader.bin \
     0x8000 <release-dir>/partitions.bin \
     0x10000 <release-dir>/Firmware.bin
   ```
   *(If flashing fails at `460800`, retry with `-b 115200`.)*
5. **Option A2 — Browser Web Flasher (Chromium-based browser):**
   Verify `SHA256SUMS.txt` locally first, then open a WebSerial ESP32-S3 flasher (such as Espressif ESP Launchpad / ESP Web Tools) and add the exact three files at `0x0` (`bootloader.bin`), `0x8000` (`partitions.bin`), and `0x10000` (`Firmware.bin`) with `DIO` / `80 MHz` / `4 MB` settings.
6. **Unplug the direct S3 USB cable** after flashing completes, then wire the 4-wire Flipper harness (§2.1) and proceed to §4 (Verify Runtime Identity).

---

### Path B — Direct USB Recovery and Rollback to Known-Good Image

Use Path B whenever an update fails, the S3 stops responding over UART, brownout/panic resets loop, or you want to revert to a previously archived known-good release. **Never depend on an in-app `UBOOTLOADER` command to recover a blank or corrupted board.**

1. **Disconnect all 4 wires** between Flipper Zero and ESP32-S3.
2. Connect the ESP32-S3 directly to your computer via USB data cable.
3. Force ROM download mode manually: **hold `BOOT` (`GPIO0`) → tap `RST` → release `BOOT`**.
4. Verify `SHA256SUMS.txt` on your archived known-good rollback directory (`<known-good-dir>`).
5. *(Optional, if NVS or flash state is corrupted)* Erase flash cleanly:
   ```sh
   python -m esptool --chip esp32s3 -p <S3_USB_PORT> -b 115200 erase-flash
   ```
6. Re-flash all three known-good binaries at `0x0`, `0x8000`, and `0x10000` at conservative `115200` baud:
   ```sh
   python -m esptool --chip esp32s3 -p <S3_USB_PORT> -b 115200 \
     --before default-reset --after hard-reset \
     write-flash --flash-mode dio --flash-freq 80m --flash-size 4MB \
     0x0 <known-good-dir>/bootloader.bin \
     0x8000 <known-good-dir>/partitions.bin \
     0x10000 <known-good-dir>/Firmware.bin
   ```
7. Restore the matching known-good `flippergotchi.fap` to `/ext/apps/GPIO/flippergotchi.fap` on Flipper SD.
8. Unplug S3 USB, reconnect the 4-wire harness, and verify `UINFO`, `FGCAP`, and `UTX_STATUS` (§4.1) match the known-good `manifest.json`.

---

### Path C — PC-via-Flipper Update (Compatible Running S3 Image Only)

> **Verification Status:**
> - **4-wire PC-via-Flipper dual-CDC bridge (`--method bridge`):** **PROVEN** on a compatible already-running Unified S3 image (`0x0`/`0x8000`/`0x10000` verified at `230400` baud in `59.10 s`, using `watchdog-reset` to clear sticky `RTC_CNTL_FORCE_DOWNLOAD_BOOT`).
> - **Blank-board installation:** not independently verified; optional existing-board direct USB check — do **not** use Path C on a blank or non-responsive board; use Path A or Path B.
> - **Untethered on-device `ESP Flasher` (`--method esp-flasher`):** **Experimental / partial** (`esp_flasher.fap` drops 5 V OTG on exit, which can leave a 4-wire S3 silent until a physical `RST` tap). 

Prerequisites: Flipper Zero running matching `flippergotchi.fap`, S3 already running a compatible Unified S3 image on the 4-wire harness, and **S3 CH343 USB cable UNPLUGGED** (`flash_s3_via_flipper.py` refuses automatically if CH343 `1A86:55D3` is present).

1. Dry-run first to inspect exact commands without touching serial ports:
   ```sh
   python tools/flash_s3_via_flipper.py --dry-run --method bridge --mode full --baud 230400 --bundle-dir <release-dir>
   ```
2. Run the explicit operator-approved bridge update:
   ```sh
   python tools/flash_s3_via_flipper.py --port <FLIPPER_CTRL_PORT> --method bridge --mode full --baud 230400 --bundle-dir <release-dir>
   ```
   The tool opens `flippergotchi.fap` with `bridge=1,baud=115200`, sends `stopscan` + `UBOOTLOADER confirm=1`, flashes `0x0`/`0x8000`/`0x10000` with `esptool --after no-reset`, clears sticky download-boot bit `0x6000812C` with `--after watchdog-reset`, and verifies `UINFO` + `fgcap` on the bridge port. See [current_hardware_development_guide.md](current_hardware_development_guide.md#flipper-mediated-esp32-s3-unified-update-guide-unified-r8-3) for low-level troubleshooting.

---

## 4. First-Use Walkthrough

Use **owned or controlled radio test sources only**. Open **Apps → GPIO → FlipperGotchi** on Flipper Zero.

![FlipperGotchi v1.0 outer mode menu showing passive modes](assets/screenshots/01_outer_menu.png)
*Live Flipper Zero capture (`public_release` FAP, `128×64`): outer mode menu showing passive modes (`Auto`, `Walk`, `SDR`, `Discovery`, `CSI`).*

![FlipperGotchi v1.0 outer mode menu scrolled to standard lab modes](assets/screenshots/02_lab_tx_outer.png)
*Live Flipper Zero capture (`public_release` FAP, `128×64`): outer mode menu scrolled to `Connect`, `Lab TX`, `WiFi Lab`, `BLE Lab`, and `Utility`. Legacy intrusive modes (`Active (Dev)`, `Protocol Lab`) are compiled out of `public_release`.*

### 4.1 Verify Runtime Identity Against `manifest.json`

Before taking measurements, verify the running S3 firmware matches your checked `manifest.json` and `SHA256SUMS.txt` (via Flipper UI capability/status view or over direct/bridge `115200`-baud UART):

- **`fgcap`** → expected response on Unified S3 (`fw=unified-rc1-2`):
  - `public_unified`:
    ```text
    FGCAP API:2 CHIP:ESP32S3 PROFILE:public_unified SDR:1 BLE:1 LTE_RX:0 LAB_TX:1 TX_ARMED:0 GATT:1 WIFI_AP:1 ESPNOW:1 SDR_TX:0 FLAGS:CSI,SDR,BLE,WIFI_TX,BLE_ADV,BLE_GATT,WIFI_AP,ESPNOW
    ```
  - `rx_only` (optional compile-time receive-only build):
    ```text
    FGCAP API:2 CHIP:ESP32S3 PROFILE:rx_only SDR:1 BLE:1 LTE_RX:0 LAB_TX:0 TX_ARMED:0 GATT:0 WIFI_AP:0 ESPNOW:0 SDR_TX:0 FLAGS:CSI,SDR,BLE
    ```
  *(Note: `LTE_RX:0` explicitly means **no full cellular modem/attach stack**; clean-room passive LTE/NR sync & MIB selftests are separate offline/research tools.)*
- **`UINFO`** → confirm `fw=unified-rc1-2`, `target=esp32s3`, `profile=public_unified` (`rx_only=0 lab_tx=1 sdr_tx=0 auto_tx=0 ble=1 gatt=1 wifi_ap=1 espnow=1`) OR `profile=rx_only` (`rx_only=1 lab_tx=0 sdr_tx=0 auto_tx=0`), and normal `boot_reason=POWERON` / `SW` / `WDT` (not `BROWNOUT` or `PANIC`).
- **`UTX_STATUS`** → confirm **`armed=0`**, **`auto_arm=0`**, `scope=none`, `remaining_ms=0`, and `rf_owner=IDLE` (passive/disarmed at boot).
- **`UTX_POWER`** → confirm conservative default nominal caps (`wifi_req_qdbm=8` / `2.0 dBm`, range `8..34`; `ble_req_dbm=-9` / `-9 dBm`, range `-12..0`; `sdr_calibrated=0`).
- **Verify SDR TX exclusion:** `USDR_TX` on both `public_unified` and `rx_only` must fail closed with `ok=0 step=build_disabled stop_reason=build_disabled err=262`.

If the reported profile is `private_lab`, unknown, or mismatches `manifest.json`, **stop immediately** and reflash via Path B.

![Lab TX Status action selector in FlipperGotchi](assets/screenshots/03_lab_tx_labstat.png)
*Live Flipper Zero capture (`public_release` FAP, `128×64`): selecting `Lab TX → Lab TX Status` (`labtx LabStat util/low`, `tx:N`) to inspect backend identity and TX policy without arming.*

![Live Lab TX Status readout showing public_unified DISARMED and uncalibrated caps](assets/screenshots/04_labstat_live.png)
*Live Flipper Zero capture (`public_release` FAP + `public_unified` ESP32-S3, `128×64`): `LabStat` confirming `DISARMED (OK close)`, `public_unified DIS 0s`, default nominal caps `W:2.00dBm` / `B:-9dBm`, uncalibrated readback flag `cal:0`, and `sc:none`.*

### 4.2 Run Your First Passive Measurements (Zero TX)

Passive observation requires **no TX authorization** and works identically on `public_unified` (while disarmed) and `rx_only`. The unified runtime arbitrates one exclusive shared 2.4 GHz RF path — stop each action cleanly before starting the next.

On Flipper Zero (`Up/Down` selects outer mode, `OK` enters mode, `Left/Right` selects action, hold `OK` for parameters, `OK` starts, `OK`/`Back` stops):

1. **Wi-Fi Passive Observation:**
   - Open **`Discovery → Beacon Sniffer`** (`Beacon`) or **`Discovery → AP Scan`** (`APScan`). Confirm beacons from your controlled lab AP appear with RSSI and channel counts; stop with **Back/OK**.
   - Open **`CSI → CSI Passive Sum`** (`CSIPSum`) on your controlled channel to record summary CSI amplitude mean/std (`CSI_SUM`).
2. **BLE Passive Observer:**
   - Open **`SDR → BLE Observer`** (`BLEObs`, `ble -start [ms]`) near your own reference BLE beacon. Confirm summary advertisement count (`BLE_SUM ADV:... UNIQ:...`).
3. **SDR Passive Spectrum / Power (Uncalibrated Relative RX):**
   - Open **`SDR → SDR Spectrum`** (`SDRSpec`, `fgsdr spectrum`) or **`SDR → SDR Power`** (`SDRPwr`, `fgsdr power`) tuned to a controlled 2.4 GHz test source.
   - **Important:** SDR RX reports **uncalibrated relative power codes (`UNIT:CODE`)** for frequency/relative-response sanity checks only — it is **not** a calibrated RF power meter or spectrum analyzer. Treat raw IQ snapshots (**`SDR → SDR IQ Snapshot`**, `SDRIQ`) as sensitive data; use controlled signals only.
   - *(Note: `SDR → LTE Cell Scan` / `5G NR Cell Scan` / `R9 Cross-Radio` and `Auto` / `Walk` are strictly passive; zero TX can occur from these menus in the `public_release` FAP.)*

> **Screenshot note (passive running trace):** The outer passive menu is shown above in `01_outer_menu.png`. Live running screenshots of `APScan` / `Beacon` / `BLEObs` are omitted here when ambient third-party SSIDs or beacons appear on screen; all six passive actions (`APScan`, `CSIPSum`, `BLEObs`, `SDRSpec`, `SDRPwr`, `R9Sched`) were verified live on `public_release` FAP + `public_unified` S3 with zero UART drops and zero parse errors (see [RC1-1 live qualification report](../experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md)).

### 4.3 Explicitly Authorized Low-Power Standard Wi-Fi / BLE Lab Communication

**Minimum alpha scope:** M26 passive observations, Wi-Fi active discovery (`ActScan`/`DirScan`), Wi-Fi STA owned-link exchange (`LabSTA`), BLE advertising (`BLEAdv`), and encrypted BLE GATT server (`GattSrv`) are the qualified `public_release` FAP targets, subject to rights clearance. Wi-Fi SoftAP (`LabAP`), BLE GATT client (`GattCli`), and ESP-NOW (`LabESPNow`) are deferred to the `dev` FAP profile (`FLIPPERGOTCHI_PROFILE_DEV=1`) and excluded fail-closed from the `public_release` FAP. No additional equipment or independent calibrated power measurement is a project gate.

> **Important:** Standard laboratory TX is **disarmed by default** at every boot, reset, app exit, and stop. It is available **only** on `public_unified` (never on `rx_only`, which fails closed and reports unsupported). Arming a lab session is an operational safety interlock — **not** regulatory approval or RF calibration proof. Operate only against your own test AP / BLE peer and verify local spectrum rules first.

In the `public_release` Flipper FAP (`FLIPPERGOTCHI_PUBLIC_RELEASE=1`), both legacy intrusive workflows (`Active (Dev)`, `Protocol Lab`, `Deauth`, `EAPLab`, `EAPMan`, `PLab`, and `SDRTx`) and deferred multi-peer actions (`LabAP`, `GattCli`, `LabESPNow`, plus standalone `wifi_ap` and `espnow` arm scopes) are compiled out of menus, registry (`36` qualified actions), CLI launch tokens, worker dispatch, UART TX dispatch, and `auto_policy`. Qualified standard low-power lab operations live under **`Lab TX`**, **`WiFi Lab`**, and **`BLE Lab`**:

1. **Confirm backend & power policy first (`Lab TX → Lab TX Status`, `LabStat`):**
   - Open **`Lab TX → Lab TX Status`** (or query UART `fgcap`, `UTX_STATUS`, and `UTX_POWER`).
   - Verify low-power defaults are active (`wifi_req_qdbm=8` / nominal `2.0 dBm`, cap `34`; `ble_req_dbm=-9` / nominal `-9 dBm`, range `-12..0`; `sdr_calibrated=0` — driver readback only until externally calibrated with RF instrumentation). Any power-configuration or cap-verification failure aborts the operation fail-closed (`stop_reason=tx_power_fault`).
   - On `rx_only` (`PROFILE:rx_only LAB_TX:0`) or an unknown/wrong backend, the Flipper `public_release` FAP fails closed, displays the explicit denial reason, and refuses to transmit.
2. **Explicitly arm a single narrow scope for a bounded lease (`Lab TX → Lab TX Arm`, `LabArm`):**
   - Select one of the five admitted `public_release` scopes and lease duration via Hold-`OK` in **`Lab TX → Lab TX Arm`** (or direct UART):
     ```text
     UTX_ARM confirm=1 scope=<wifi_scan|wifi_sta|ble_adv|ble_gatt|std_all> ms=<1000-60000>
     ```
     *(Standalone `wifi_ap` and `espnow` arm scopes are deferred to the `dev` FAP profile.)*
   - Every long-running TX task re-checks authorization, lease expiry, and cancellation continuously throughout its lifetime — not only on entry. Passive modes (`Auto`, `Walk`, `Discovery`, `SDR`, selftests) never arm or transmit in the public release.
3. **Run one bounded standard communication test with your owned peer:**
   - **Wi-Fi Active Discovery (`WiFi Lab → Active Scan` [`ActScan`] or `Directed Active Scan` [`DirScan`], `scope=wifi_scan`):** `UWIFI_ACTIVE [channel=<0-14>]` (or `fgscan -type active`) with pre-emission TX power applied and readback-verified.
   - **Wi-Fi Owned STA Link Exchange (`WiFi Lab → WiFi Lab STA` [`LabSTA`], `scope=wifi_sta`):**
     ```text
     UWIFI_JOIN ssid=<owned-ssid> pass=<passphrase> ms=15000 peer_ip=<peer-ipv4> port=3333 count=3 proto=udp
     ```
     Joins your owned test AP, acquires DHCP (`ip_acquired=1`), runs bounded `FGECHO`/`FGACK` CRC32-verified echo packets on UDP or TCP, reports `rx_pkts`/`tx_pkts`/`rx_bytes`/`tx_bytes`/`integrity_ok`, and cleanly disconnects.
   - **BLE Low-Power Advertising (`BLE Lab → BLE Lab Adv` [`BLEAdv`], `scope=ble_adv`):** `UBLE_ADV ms=<100-5000>` emits a bounded low-power lab advertisement (`ble_pwr_dbm=-9`) and stops cleanly.
   - **BLE Authenticated GATT Server (`BLE Lab → BLE GATT Server` [`GattSrv`], `scope=ble_gatt`):**
     - Peripheral (advertised name `FG-GATT-LAB`, service `f9a00001-4647-4c41-4200-000000000001`, ECHO `...0002` R/W/N, STATUS `...0003` R):
       ```text
       UBLE_GATT_SRV ms=15000 auth=mitm
       ```
       Enforces 128-bit AES-CCM encryption at the ATT layer; `auth=mitm` (default) displays an ephemeral 6-digit PIN on Flipper (`UBLE_GATT_PASSKEY pin=<6digits>`) and rejects unauthenticated/unpaired access (`unauth_rejects` incremented); `auth=enc` supports LE Secure Connections encrypted pairing for headless peers. Verifies `FGECHO`/`FGACK` CRC32 integrity over Write/Notify/Read.
   - **Deferred to `dev` FAP (`FLIPPERGOTCHI_PROFILE_DEV=1`) — excluded fail-closed from `public_release` FAP:**
     - **Wi-Fi Closed Lab SoftAP (`LabAP` / `UWIFI_AP`):** deferred (host test setup has one active Wi-Fi adapter, no secondary peer).
     - **BLE GATT Client (`GattCli` / `UBLE_GATT_CLI`):** deferred (Win11 unpackaged WinRT `GattServiceProvider` rejects unbonded `ENCRYPTION_REQUIRED` pairing with `auth_reject`).
     - **ESP-NOW (`LabESPNow` / `UESPNOW`):** deferred (no second compatible ESP32-S3 peer).
   - All TX commands end with explicit shutdown telemetry: `guard_ok=<0|1> step=<str> stop_reason=<str> rf_owner=IDLE tx_armed=<0|1> err=<i32>`.

![WiFi Lab Active Scan menu in FlipperGotchi](assets/screenshots/05_wifi_lab_menu.png)
*Live Flipper Zero capture (`public_release` FAP, `128×64`): `WiFi Lab → Active Scan` (`wlab ActScan actv/low ch:6`, `tx:Y`), gated by explicit `Lab TX` arming.*

![BLE Lab Advertising menu in FlipperGotchi](assets/screenshots/07_ble_lab_menu.png)
*Live Flipper Zero capture (`public_release` FAP, `128×64`): `BLE Lab → BLE Advertising` (`blab BLEAdv actv/low ch:6`, `tx:Y`).*

![BLE Lab GATT Server menu in FlipperGotchi](assets/screenshots/08_ble_lab_gattsrv.png)
*Live Flipper Zero capture (`public_release` FAP, `128×64`): `BLE Lab → BLE GATT Server` (`blab GattSrv actv/low ch:6`, `tx:Y`).*

> **Screenshots (`LabSTA` & `rx_only` denial views):**
> - The `Lab TX → Lab TX Status` selector and live disarmed/power-policy readout are shown in §4.1 (`03_lab_tx_labstat.png`, `04_labstat_live.png`).
> - An active `WiFi Lab → WiFi Lab STA` (`LabSTA`) screenshot was **deliberately omitted for privacy** because the live capture displayed a private local test-profile SSID and was deleted without entering Git (the screenshot was excluded from the documentation).
> - Dedicated sanitized captures of an active connected GATT/SoftAP exchange readout and the fail-closed `rx_only` / unknown-backend denial screen remain pending live capture.

<a name="44-stop-and-verify-rf-shutdown"></a>

### 4.4 Stop and Verify Reported Idle/Disarmed State

1. Press **OK** or **Back** on Flipper Zero while any action is running (sends `STOP` and restores idle state), or run **`Lab TX → Lab TX Disarm`** (`LabDisarm`), or send `STOP`, `stopscan`, `fgradio stop`, or `UTX_DISARM` on UART — verify the recorded cancellation and idle/disarmed result. This is runtime evidence, not an independent physical RF silence measurement.
2. Confirm on-screen / UART state:
   - The cancelled TX task emits its final summary line with `stop_reason=cancelled` (or `disarmed`), `rf_owner=IDLE`, and `tx_armed=0`.
   - `UTX_STATUS` reports **`armed=0`**, `scope=none`, `remaining_ms=0`, and `rf_owner=IDLE`.
   - `USTATUS` confirms `tx_armed=0` and idle RF owner.
   - In the saved `modules/module_N.jsonl`, confirm `radio_state` records exist for **`event=stop-command`** and **`event=worker-idle`** (with `disconnect_command=stopscan` or `wifi -disconnect`) and no unexpected RF telemetry continues afterward. See [radio_state_restore_acceptance.md](radio_state_restore_acceptance.md).
3. If an unexpected exit or power loss occurs, the next app launch issues a `startup-recovery` `stopscan` before writing new telemetry.

> **Screenshot note (RF shutdown):** The live disarmed readout (`DISARMED (OK close)`, `public_unified DIS 0s`, `sc:none`) is shown in §4.1 (`04_labstat_live.png`). A dedicated post-stop session-saved summary screenshot is pending sanitized live capture; mid-operation `STOP` cancellation and fail-closed `UTX_DISARM` on `app_free()` exit were verified live on hardware ([RC1-1 live qualification report](../experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md)).

### 4.5 Export a Bounded Session and Run Offline Analysis

1. **Locate SD session files on Flipper Zero:**
   - `/ext/apps_data/flippergotchi/logs/session_N.log` (raw UART log; passwords redacted)
   - `/ext/apps_data/flippergotchi/telemetry/session_N.jsonl` (structured events)
   - `/ext/apps_data/flippergotchi/windows/windows_N.jsonl` (dwell window summaries)
   - `/ext/apps_data/flippergotchi/modules/module_N.jsonl` (action lifecycle, `outcome` health counters, and `radio_state` cleanup)
2. **Pull or stream bounded sessions:**
   - Copy `/ext/apps_data/flippergotchi/` via qFlipper, Flipper `storage receive`, or `tools/pull_flippergotchi_logs.ps1` (keep SD originals until local SHA-256 / completeness checks pass).
   - For live NDJSON mirroring while the app runs, listen on the **Host-Stream CDC** (`MI_02`, **not** the Control CDC):
     ```sh
     python tools/listen_flippergotchi_stream.py --port <FLIPPER_STREAM_PORT> --out tmp_live/stream.ndjson --tee
     ```
   - Bounded raw-frame retention on the Flipper path is capped at `32,768 B` (`raw_frame_truncated=true` when reached) due to the `115200`-baud UART ceiling (~`11.5 KB/s`). See [current_hardware_bandwidth_constraints.md](current_hardware_bandwidth_constraints.md).
3. **Run offline analysis on your session:**
   ```sh
   python analysis/analyze_flippergotchi.py <path-to-exported-session> \
     --json-out <out-dir>/summary.json \
     --md-out <out-dir>/report.md
   ```
   Check `malformed_jsonl_lines == 0`, `action_outcomes` (`valid` vs `empty` vs `fault`), and `uart_dropped == 0` / `parser_errors == 0` in `module_N.jsonl`.

> **Screenshot note (bounded session export):** A sanitized on-device capture of the Logs / session export screen is pending. Offline analysis reproduction can be verified immediately with zero hardware using the included synthetic dataset in §4.6.

### 4.6 Reproduce the Included Example Dataset (Zero Hardware Required)

A 100% synthetic, privacy-cleared controlled-source session is included in [`examples/rc1_sample_session/`](../examples/rc1_sample_session/README.md) (using only locally-administered documentation MACs `02:00:00:00:00:01..03` and synthetic SSID `FG-LAB-EXAMPLE`).

From a clean checkout of the repository (Python 3 standard library only):

```sh
python analysis/analyze_flippergotchi.py examples/rc1_sample_session \
  --json-out tmp_rc1_repro/summary.json \
  --md-out tmp_rc1_repro/report.md
```

Compare `tmp_rc1_repro/report.md` against `examples/rc1_sample_session/expected_report.md` and `tmp_rc1_repro/summary.json` against `examples/rc1_sample_session/expected_summary.json` (if you unpacked `flippergotchi-example-v1.0.0-alpha.1.zip` outside the repository, pass the unpacked `rc1_sample_session` directory path instead of `examples/rc1_sample_session` to reproduce `expected_report.md` verbatim and `expected_summary.json` identically after path normalization), or verify exact reproduction, SHA-256 manifest integrity, and zero privacy leaks automatically:

```sh
python -m unittest tests/test_rc1_example_repro.py -v
```

You can also verify the minimal CI evidence fixture:

```sh
python tools/verify_evidence_manifest.py tests/fixtures/minimal_run/run_info.json
```

---

<a name="5-safety-profile-scope-and-honest-limitations"></a>

## 5. Safety and Profile Scope

### 5.1 Operating Contexts and Build Profiles

| Context / Profile | Default RF State | Standard Wi-Fi/BLE Lab TX | Experimental SDR TX | Public Release Status |
| --- | --- | --- | --- | --- |
| **`public_unified` (default boot)** | Passive / `DISARMED` (`auto_tx=0`) | Blocked until explicitly armed | **Compiled out** (`sdr_tx=0`) | Primary public alpha candidate |
| **`public_unified` (authorized lab session)** | Operator-armed, narrow scope, bounded lease | Allowed within verified low-power cap; auto-disarms on stop/expiry/fault | **Compiled out** (`sdr_tx=0`) | Primary public alpha candidate |
| **`rx_only` (optional build)** | Strictly passive | **Compiled out** (`0` TX symbols) | **Compiled out** (`0` TX symbols) | Optional compile-time RX build |
| **`private_lab` (bench only)** | Bench development (`auto_tx=1`) | Bench only | Experimental contained DAC TX | **WARNING: NOT a public release — do NOT distribute or substitute** |

> **Warning — Do Not Use Private Bench Images as Public Releases:** Never flash or redistribute a `private_lab` image, historical `unified-r*` image, or `dev` FAP as a public release. Always verify `profile`, `tx_flags`, and `SHA256SUMS.txt` against `manifest.json`.

<a name="52-honest-current-limitations"></a>

### 5.2 Measurement and hardware limits

- **RF measurement:** SDR RX reports relative power codes (`UNIT:CODE`). `UTX_POWER` reports nominal driver settings (`sdr_calibrated=0`).
- **LTE/NR research:** The sync and PBCH/MIB decoders pass synthetic-vector tests. Live cell acquisition remains open (`FGCAP LTE_RX:0`).
- **Scheduler research:** RR, EDF, UCB and Walk Survey are experimental features. Multi-site comparisons remain open.
- **Radio and transport:** The ESP32-S3 time-shares one 2.4 GHz RF front end. The Flipper UART runs at `115200` baud with a `32,768 B` raw-frame cap.
- **Hardware:** ESP32-S3 supports 2.4 GHz Wi-Fi and Bluetooth LE.
- **Legacy intrusive workflows excluded:** Deauth, handshake/PMKID capture, beacon/probe spam, arbitrary raw 802.11 injection, and uncontrolled SDR TX are excluded from the public release FAP and `public_unified` / `rx_only` artifacts.
- **Privacy responsibility:** Do not publish raw captures, IQ snapshots, or third-party identifiers; see [evidence_policy.md](evidence_policy.md) and [publication_privacy.md](publication_privacy.md).

---

## 6. Troubleshooting

| Symptom | First Check / Recovery Action |
| --- | --- |
| **No ESP32-S3 response on Flipper** | Confirm `public_unified` / `rx_only` S3 image is flashed, verify TX=13→GPIO44 and RX=14←GPIO43, verify common `GND` and `5V` OTG supply, and **unplug the S3 CH343 USB cable** (UART0 contention). |
| **FAP fails to open / API mismatch** | Check Flipper firmware version matches the release FAP SDK/API (`f7` SDK `1.4.3`, API `87.1`). Do not assume third-party firmware compatibility. |
| **Lab action shows unsupported / rejected** | Check `UINFO` / `FGCAP` (`rx_only` fails closed on TX), confirm `UTX_STATUS` is armed for the matching scope, and verify the action is admitted in the `public_release` FAP. Never bypass safety guards. |
| **Brownout or unexpected S3 resets** | Check `UINFO boot_reason`. Power S3 via its regulated `5V`/`VIN` pin from Flipper Pin `1` (not Pin `9` `3V3`), shorten jumper wires, and verify no competing USB supply is connected. |
| **Host stream port missing or drops on Windows** | Confirm you opened the secondary `MI_02` CDC port (not `MI_00` control) *after* launching FlipperGotchi. Re-open control port after `loader close` if Windows re-enumerated CDC. |
| **Truncated logs or UART drops** | Check `uart_dropped` / `parser_errors` in `modules/module_N.jsonl`, confirm Flipper SD free space, and stay within bounded summary/dwell actions (`115200` baud ceiling). |
| **SDR amplitude disagrees with RF instrument** | Expected: alpha SDR RX is uncalibrated relative power (`UNIT:CODE`); check center frequency, rate, and gain settings. |
| **Firmware update fails or board stuck in download mode** | Stop immediately; disconnect S3 from Flipper and use **Path B (Direct USB Recovery & Rollback)** with `BOOT`+`RST` and `-b 115200`. |

---

## 7. Next Steps and Related Docs

- **Qualification evidence:** [M26 `v1.0.0-alpha.1` qualification report](../experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md), [`v1.0.0-alpha.2` `develop` endurance & Observatory report](../experiments/sdr_integration/alpha2_candidate_endurance_observatory_qual_2026-12-31.md), [Sprint 3B Native USB report](../experiments/sdr_integration/sprint3_native_usb_s3_qual_2026-12-29.md), [RC5 clean-host onboarding rehearsal](../experiments/sdr_integration/rc5_onboarding_rehearsal_2026-12-28.md), [RC1-1 live qualification report](../experiments/sdr_integration/rc1_1_live_qualification_2026-12-27.md)
- **Developer, enclosure & roadmap:** [Unified S3 README](../firmware/esp32_firmware/unified/README.md), [Flipper app README](../firmware/flipper_app/README.md), [3D-printed S3 enclosure](../hardware/s3_backpack/README.md), [Hardware development guide](current_hardware_development_guide.md), [Architecture](flippergotchi_architecture.md), [Post-release & Space Observatory plan](sdr_lte_integration_plan.md#9-post-release-development-plan)
- **Safety & release contracts:** [First public release gates](first_public_release.md), [Low-power TX contract](low_power_radio_tx.md), [Radio state restore acceptance](radio_state_restore_acceptance.md)
- **Contributing, security, and licensing:** [CONTRIBUTING.md](../CONTRIBUTING.md), [SECURITY.md](../SECURITY.md), [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md), [LICENSE](../LICENSE)
