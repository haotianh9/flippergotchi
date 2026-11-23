# ESP32 Firmware Dependency (pinned)

The Flipper app can be built from a fresh clone without the ESP32 tree, but the
ESP32 flasher bundle cannot: its working Marauder fork is intentionally
gitignored. This file records the exact dependency so a release is reproducible.

| Item | Value |
|---|---|
| Upstream reference | https://github.com/justcallmekoko/ESP32Marauder.git |
| Working fork | https://github.com/haotianh9/ESP32Marauder.git |
| Working branch | `flippergotchi-csi` |
| Pinned working commit | `fe356c4c6115899ed87237344189cdb742188dbc` |
| Local path (ignored) | `firmware/esp32_firmware/ESP32Marauder/` |
| Sketch | `esp32_firmware/ESP32Marauder/esp32_marauder` |
| Flipper-UART build flags | `CDCOnBoot=default`, `UploadMode=cdc`, `-DMARAUDER_FLIPPER -DMARAUDER_DEBUG_USB_BOOT` |

`vendor/ESP32Marauder` remains the clean pinned *upstream reference* submodule
(`d9197cf063cede379104ca8673c2d952d66575a3`, v1.21.0). It is not the code we
flash, and it is never edited directly. Upstream features are ported into the
owned `flippergotchi-v121-features` branch one at a time.

## Fresh-clone setup

```powershell
pwsh tools/init_esp32_firmware.ps1
```

The script clones the working fork, checks out the pinned commit, and verifies
HEAD. If the directory already exists it only verifies; it never discards local
work. To update the pin deliberately, commit a new hash here *and* in
`tools/package_esp_flasher_bundle.py`, then re-run the full Flipper-UART
validation before publishing a bundle.

## Build provenance

`tools/package_esp_flasher_bundle.py` writes `Pinned ESP32 fork commit`, the
actual worktree HEAD, the FlipperGotchi repo HEAD, and the `Firmware.bin`
SHA-256 into the bundle `README.txt`. It warns if the worktree is not at the
pinned commit. Treat a bundle without a matching provenance block as unverified.

Do not validate the Flipper app against a `CDCOnBoot=cdc` USB-debug image: it
speaks over USB CDC and can look silent on the Flipper GPIO UART path.
