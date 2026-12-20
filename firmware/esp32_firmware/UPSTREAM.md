# ESP32 Marauder Upstream Notes

This is a **Marauder-specific** upstream workflow, not a procedure for the ESP-SDR/NoModem
submodules or a unified firmware. See [firmware dependencies](DEPENDENCIES.md) and
[the integration roadmap](../../docs/sdr_lte_integration_plan.md) for the other backends.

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
- Pinned reference commit: `d9197cf063cede379104ca8673c2d952d66575a3` (v1.21.0)

## Current Remotes

- `origin`: `https://github.com/haotianh9/ESP32Marauder.git`
- `upstream`: `https://github.com/justcallmekoko/ESP32Marauder.git`

`master` tracks `origin/master`. The previously deployed customization branch is
`flippergotchi-csi`. The current integration branch is
`flippergotchi-v121-features`, based on the preserved
`backup/flippergotchi-csi-20261123` snapshot; both branches are pushed to the
`haotianh9/ESP32Marauder` fork. Upstream features are ported into the integration
branch one at a time. `vendor/ESP32Marauder` is never edited: its pointer is updated
only from upstream, and it remains the clean comparison tree.

A direct three-way rebase of all local CSI changes onto v1.21.0 produced 27
conflicts in `WiFiScan.cpp`, `CommandLine.cpp`, `settings.cpp`, and the boot
wiring. That full rebase is intentionally deferred; do not recreate it by
overwriting the owned tree from the submodule.

## Day-To-Day Workflow

1. Work inside `esp32_firmware/ESP32Marauder` on branch `flippergotchi-v121-features`.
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
