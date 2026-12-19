# Build the standalone ESP-SDR firmware for ESP32-S2 (Phase 1, receive-only).
# Uses the ESP-IDF worktree pinned by ESPARGOS/esp-sdr firmware-targets.json
# (commit 25fe69f946311abdaf9ad56591f25fedbc20ac98) so the NoModem v6.1.1
# environment at C:\fg\esp-idf stays untouched.
#
# Prerequisites (one-time):
#   git -C C:\fg\esp-idf fetch origin 25fe69f946311abdaf9ad56591f25fedbc20ac98
#   git -C C:\fg\esp-idf worktree add C:\fg\esp-idf-espsdr 25fe69f946...
#   git -C C:\fg\esp-idf-espsdr submodule update --init components/esp_wifi/lib `
#       components/esp_phy/lib components/esp_coex/lib `
#       components/bootloader/subproject/components/micro-ecc/micro-ecc `
#       components/mbedtls/mbedtls components/lwip/lwip components/heap/tlsf
#   cmd /c "set IDF_TOOLS_PATH=C:\fg\espressif&& C:\fg\esp-idf-espsdr\install.bat esp32s2"
#
# This script only BUILDS. Flashing requires explicit user approval (AGENTS.md).
# --no-configdep: the esp-idf-configdep wrapper hit Windows EACCES races in
# touch_file under parallel ninja (2026-12-19); disabling it keeps the build
# reproducible without that optimization.
param(
    [string]$EspSdrDir = "C:\fg\esp-sdr",
    [string]$IdfDir    = "C:\fg\esp-idf-espsdr",
    [string]$ToolsPath = "C:\fg\espressif"
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path "$EspSdrDir\CMakeLists.txt")) { throw "esp-sdr checkout missing: $EspSdrDir" }
if (-not (Test-Path "$IdfDir\export.bat"))       { throw "pinned IDF worktree missing: $IdfDir" }

$env:IDF_TOOLS_PATH = $ToolsPath
# export.bat/install.bat refuse to run when MSYSTEM is set (Git Bash inheritance).
$env:MSYSTEM = $null
$buildCmd = "call `"$IdfDir\export.bat`" && cd /d `"$EspSdrDir`" && " +
    "idf.py --no-configdep -B build-s2 -DIDF_TARGET=esp32s2 -DSDKCONFIG=build-s2/sdkconfig " +
    "-DSDKCONFIG_DEFAULTS=sdkconfig.defaults.esp32s2 build"
cmd /c $buildCmd
if ($LASTEXITCODE -ne 0) { throw "ESP-SDR esp32s2 build failed (exit $LASTEXITCODE)" }
Write-Host "Build OK: $EspSdrDir\build-s2 (flash only on explicit user request)"