# ESP-SDR ESP32-S2 build notes (Phase 1)

Companion plan: [`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md).
Baseline: [`baseline.md`](baseline.md). Started 2026-12-19, hardware not connected.

## IDF pin strategy

ESP-SDR's `firmware-targets.json` pins ESP-IDF master commit
`25fe69f946311abdaf9ad56591f25fedbc20ac98` (2026-07-11) for the `esp32s2`
profile. The local `C:/fg/esp-idf` is v6.1.1 (`051e4c4e`, release branch) —
the two have diverged (neither is an ancestor of the other), and NoModem
requires exactly v6.1.1. Therefore:

- `C:/fg/esp-idf` stays at v6.1.1 for NoModem reference work.
- A dedicated worktree `C:/fg/esp-idf-espsdr` is checked out at the pinned
  commit (shares the object store; no second full clone).
- Toolchain installs go to the shared `IDF_TOOLS_PATH=C:/fg/espressif`; the
  esp32s2 target tools were not installed before (only esp32s3).

## Commands (reproducible)

```bash
git -C C:/fg/esp-idf fetch origin 25fe69f946311abdaf9ad56591f25fedbc20ac98
git -C C:/fg/esp-idf worktree add C:/fg/esp-idf-espsdr 25fe69f946311abdaf9ad56591f25fedbc20ac98
git -C C:/fg/esp-idf-espsdr submodule update --init \
  components/esp_wifi/lib components/esp_phy/lib components/esp_coex/lib \
  components/bootloader/subproject/components/micro-ecc/micro-ecc \
  components/mbedtls/mbedtls components/lwip/lwip components/heap/tlsf
cmd /c "set IDF_TOOLS_PATH=C:\fg\espressif&& C:\fg\esp-idf-espsdr\install.bat esp32s2"
```

Build (script wraps export + idf.py):

```powershell
powershell -ExecutionPolicy Bypass -File tools/build_espsdr_s2.ps1
```

Equivalent manual build:

```bat
call C:\fg\esp-idf-espsdr\export.bat
cd /d C:\fg\esp-sdr
idf.py -B build-s2 -DIDF_TARGET=esp32s2 -DSDKCONFIG=build-s2/sdkconfig ^
  -DSDKCONFIG_DEFAULTS=sdkconfig.defaults.esp32s2 build
```

## Execution log

- 2026-12-19: pin fetched into `C:/fg/esp-idf` (recursive submodule fetch
  partially failed for `esp_wifi/lib`, `esp_phy/lib`, mbedtls, openthread,
  nimble, some BT libs — selective re-init in the worktree is the recovery).
- Worktree checkout interrupted once by a command timeout; stale `index.lock`
  removed, checkout completed clean (`git status` empty).
- Selective submodule init completed (17 min): esp_wifi/lib `77143eec`,
  esp_phy/lib `e294ff03`, esp_coex/lib `3c490f80`, micro-ecc `24c60e24` (v1.1),
  mbedtls `a2b32072` (4.1.0-22), lwip `c6f2f878`, heap/tlsf `2867f688`.
- `install.bat esp32s2` first attempt aborted: ESP-IDF .bat scripts refuse to
  run when `MSYSTEM` is set (Git Bash inheritance). Fixed by clearing
  `MSYSTEM` in the cmd invocation; `tools/build_espsdr_s2.ps1` does the same.
- Second install completed (14 min): pinned master is IDF **6.2-dev**
  (constraints v6.2); new python env `idf6.2_py3.13_env` and xtensa-esp-elf
  `esp-16.1.0_20260609` installed alongside the v6.1.1 env. NoModem's v6.1.1
  environment untouched.
- Build started via `tools/build_espsdr_s2.ps1` (log `C:/fg/espsdr_s2_build.log`).
- First build attempt reached compilation (35/1006) then failed: the
  `esp-idf-configdep` wrapper hit `touch_file ... Permission denied (13)` on
  shared `.cdep` paths under parallel ninja on Windows (e.g.
  `config/freertos/use/application/task/tag.cdep`). Workaround:
  `idf.py --no-configdep` (wrapper is a rebuild optimization, not required for
  correctness). Script updated; rebuild log `C:/fg/espsdr_s2_build2.log`.
  Note: `idf.py` also auto-initialized the remaining IDF submodules
  (openthread + nested mbedtls) during the first configure.

## Results

**2026-12-19: ESP-SDR `esp32s2` build SUCCEEDED offline** (rebuild with
`--no-configdep`, 17 min, 1002 ninja targets, exit 0). No hardware attached, no
flashing performed.

Artifacts in `C:/fg/esp-sdr/build-s2/` (target esp32s2, flash 4 MB, DIO, 80 MHz):

| File | Offset | Size (B) | SHA-256 |
| --- | --- | ---: | --- |
| bootloader/bootloader.bin | 0x1000 | 22,320 | `b6cf64fdace76b13f794872b55e64a4c19ea6af84598c44465e593617d4dc18b` |
| partition_table/partition-table.bin | 0x8000 | 3,072 | `7f00b6c042a89b15b0cac534f82ed988caf29278ff5700b0c511eb1b5bb7c820` |
| esp_sdr.bin | 0x10000 | 644,416 | `a10c479fb7c3c2ca76da029d5d4b05ccf80d083b041089424b8b1b3204eea5f3` |

Flash command (upstream-generated; **run only on explicit user request**, and
only after the manual `BOOT`/`RESET` recovery in `baseline.md`):

```bat
python -m esptool --chip esp32s2 -b 460800 --before default-reset --after hard-reset ^
  write-flash --flash-mode dio --flash-size 4MB --flash-freq 80m ^
  0x1000 build-s2\bootloader\bootloader.bin ^
  0x8000 build-s2\partition_table\partition-table.bin ^
  0x10000 build-s2\esp_sdr.bin
```

Phase 1 offline build gate: **met**. Remaining Phase 1 work is on-device
(IQ capture, known-channel spectrum, frequency sweep, repeated-capture
stability, gain sweep) and needs the board connected + recovered + flashing
approval. The Marauder restore path in `baseline.md` is the rollback.

## Vendor submodule migration (2026-12-19)

Upstreams moved to read-only pinned submodules: `vendor/esp-sdr` (`3ab3b65`,
+ `esp-dsp` `a53a075`) and `vendor/NoModem` (`c47d28d`). `tools/build_espsdr_s2.ps1`
now defaults to `vendor/esp-sdr`; the IDF worktree/toolchain stay in `C:/fg`.

**Rebuilt from `vendor/esp-sdr` — SUCCEEDED** (full clean build, 1006 targets,
exit 0, log `C:/fg/espsdr_s2_build_vendor.log`). Artifacts in
`vendor/esp-sdr/build-s2/`, same sizes as above (app 644,416 B). App SHA-256
`d402bb745df377da24d7db7eba0989857977693e1f1cdc6027a3e5f84fde1565` differs from the
`C:/fg` build **only because ESP-IDF embeds the build timestamp** in the app
descriptor. Verified via `esp_app_desc_t`: both show project `esp_sdr`, version
`3ab3b65`, IDF `25fe69f946`; only `time` differs (09:05:59 vs 02:02:50). Same
source/config → functionally identical firmware.

Flash bundle staging: `tools/package_espsdr_flash_bundle.py` (staging only, never
flashes) reads `flash_args` offsets and writes the esptool command + SHA-256 +
rollback pointer to ignored `tmp/esp_flasher/espsdr_s2/`. Verified against both
build paths.