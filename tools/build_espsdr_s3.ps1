# Build the standalone ESP-SDR firmware for ESP32-S3 (RF characterization campaign E04).
# Source is the read-only vendor/esp-sdr submodule (pinned; update by moving the
# pin, never by editing in place). Uses the ESP-IDF worktree pinned by
# ESPARGOS/esp-sdr (commit 25fe69f946311abdaf9ad56591f25fedbc20ac98) so the
# NoModem v6.1.1 environment at C:\fg\esp-idf stays untouched.
#
# Prerequisites (one-time):
#   git submodule update --init --recursive vendor/esp-sdr
#   git -C C:\fg\esp-idf worktree add C:\fg\esp-idf-espsdr 25fe69f946...
#   git -C C:\fg\esp-idf-espsdr submodule update --init components/esp_wifi/lib `
#       components/esp_phy/lib components/esp_coex/lib `
#       components/bootloader/subproject/components/micro-ecc/micro-ecc `
#       components/mbedtls/mbedtls components/lwip/lwip components/heap/tlsf
#   cmd /c "set IDF_TOOLS_PATH=C:\fg\espressif&& C:\fg\esp-idf-espsdr\install.bat esp32s3"
#
# This script only BUILDS. Flashing requires explicit user approval (AGENTS.md).
# --no-configdep avoids the Windows esp-idf-configdep EACCES race seen on S2.
# S3 standalone output is an independent baseline, not the unified Radio OS image.
param(
    [string]$EspSdrDir = "",
    [string]$IdfDir    = "C:\fg\esp-idf-espsdr",
    [string]$ToolsPath = "C:\fg\espressif"
)

$ErrorActionPreference = "Stop"
if (-not $EspSdrDir) {
    $EspSdrDir = Join-Path (Split-Path $PSScriptRoot -Parent) "vendor\esp-sdr"
}
if (-not (Test-Path "$EspSdrDir\CMakeLists.txt")) { throw "esp-sdr checkout missing: $EspSdrDir (run: git submodule update --init --recursive vendor/esp-sdr)" }
if (-not (Test-Path "$IdfDir\export.bat"))       { throw "pinned IDF worktree missing: $IdfDir" }

$env:IDF_TOOLS_PATH = $ToolsPath
# export.bat/install.bat refuse to run when MSYSTEM is set (Git Bash inheritance).
$env:MSYSTEM = $null
$buildCmd = "call `"$IdfDir\export.bat`" && cd /d `"$EspSdrDir`" && " +
    "idf.py --no-configdep -B build-s3 -DIDF_TARGET=esp32s3 -DSDKCONFIG=build-s3/sdkconfig " +
    "-DSDKCONFIG_DEFAULTS=sdkconfig.defaults.esp32s3 build"
cmd /c $buildCmd
if ($LASTEXITCODE -ne 0) { throw "ESP-SDR esp32s3 build failed (exit $LASTEXITCODE)" }
Write-Host "Build OK: $EspSdrDir\build-s3 (flash only on explicit user request)"
