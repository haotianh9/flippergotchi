# ESP32 Marauder Upstream Notes

The working ESP32 firmware repo is a real local Marauder clone at
`esp32_firmware/ESP32Marauder` (a gitignored external dependency). The sketch we build lives at
`esp32_firmware/ESP32Marauder/esp32_marauder`.

Keep `vendor/ESP32Marauder` clean as the pinned upstream reference submodule.

**Fresh clones:** the working fork is gitignored and must be initialised at a
pinned commit before building a flasher bundle. See [DEPENDENCIES.md](DEPENDENCIES.md)
and `tools/init_esp32_firmware.ps1`.

## Upstream Base

- Upstream repo: `https://github.com/justcallmekoko/ESP32Marauder`
- Fork repo: `https://github.com/haotianh9/ESP32Marauder`
- Pinned reference commit: `e9fc000cb4029ea6b8a94c1447824c5bb6359a7f`

## Current Remotes

- `origin`: `https://github.com/haotianh9/ESP32Marauder.git`
- `upstream`: `https://github.com/justcallmekoko/ESP32Marauder.git`

`master` tracks `origin/master`. The working customization branch is `flippergotchi-csi`.

## Day-To-Day Workflow

1. Work inside `esp32_firmware/ESP32Marauder` on branch `flippergotchi-csi`.
2. Build and flash from `esp32_firmware/ESP32Marauder/esp32_marauder`.
   - For Flipper runtime, use `CDCOnBoot=default,UploadMode=cdc` so Marauder stays on the
     GPIO UART pins but still flashes over native USB.
   - For direct-PC debugging, use `CDCOnBoot=cdc,UploadMode=cdc`.
3. Use `vendor/ESP32Marauder` as the clean pinned reference when you want a stable in-repo comparison.

## Useful Diff Commands

Compare the owned sketch tree against the pinned upstream reference:

```powershell
git diff --no-index -- vendor/ESP32Marauder/esp32_marauder esp32_firmware/ESP32Marauder/esp32_marauder
```

Review the firmware-repo delta from the checked-out Marauder base:

```powershell
git -C esp32_firmware/ESP32Marauder diff -- esp32_marauder
```

Inspect remotes and branch state:

```powershell
git -C esp32_firmware/ESP32Marauder remote -v
git -C esp32_firmware/ESP32Marauder status
```

## Rebase Procedure

1. In `esp32_firmware/ESP32Marauder`, fetch upstream Marauder history:

```powershell
git -C esp32_firmware/ESP32Marauder fetch upstream
```

2. Rebase or merge `flippergotchi-csi` onto the new upstream commit.
3. Diff against `vendor/ESP32Marauder` if you also advance the pinned reference in the parent repo.
4. Rebuild and re-test passive CSI, router CSI, USB CDC, and the Flipper UART workflow.
5. Do not validate the Flipper app against a USB-debug build. A `CDCOnBoot=cdc` image will
   speak over USB CDC and can appear silent on the Flipper GPIO UART path.

This clone is already wired for fork-based work:

```powershell
git -C esp32_firmware/ESP32Marauder fetch upstream
git -C esp32_firmware/ESP32Marauder fetch origin
```

## Preparing An Upstream PR

1. Commit the working tree inside `esp32_firmware/ESP32Marauder`.
2. Push that branch to your fork.
3. Diff the owned tree against the clean upstream reference.
4. Split the changes into small reviewable topics:
   - CSI command surface
   - CSI helper/runtime
   - USB-safe CSI output buffering
   - router auto-connect/reconnect behavior
5. Drop FlipperGotchi-specific docs or helper scripts that do not belong upstream.
