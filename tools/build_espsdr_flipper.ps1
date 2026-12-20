# Build the Phase 2 FlipperGotchi SDR bridge firmware for ESP32-S2.
#
# Source is a throwaway copy of the read-only vendor/esp-sdr submodule with the
# firmware/esp32_firmware/sdr_bridge overlay applied (fgcap/fgradio/fgsdr bridge;
# UART0 at 115200 for the Flipper link). All DSP stays on the ESP32; receive-only.
# The vendor submodule is never modified in place.
param(
    [string]$EspSdrDir = "",
    [string]$IdfDir    = "C:\fg\esp-idf-espsdr",
    [string]$ToolsPath = "C:\fg\espressif",
    [string]$WorkDir   = ""
)

$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot -Parent
if (-not $EspSdrDir) { $EspSdrDir = Join-Path $repo "vendor\esp-sdr" }
if (-not $WorkDir)   { $WorkDir   = Join-Path $repo "tmp\espsdr_flipper_build" }
if (-not (Test-Path "$EspSdrDir\CMakeLists.txt")) {
    throw "esp-sdr checkout missing: $EspSdrDir (run: git submodule update --init --recursive vendor/esp-sdr)"
}
if (-not (Test-Path "$IdfDir\export.bat")) { throw "pinned IDF worktree missing: $IdfDir" }

# Copy pristine upstream over the work dir (no recursive delete: the shell guard
# blocks it). -Force overwrites receiver.c with the pristine copy each run, then
# the overlay is re-applied idempotently.
New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
Copy-Item -Path (Join-Path $EspSdrDir '*') -Destination $WorkDir -Recurse -Force
& python (Join-Path $repo 'firmware\esp32_firmware\sdr_bridge\apply_overlay.py') $WorkDir
if ($LASTEXITCODE -ne 0) { throw "overlay apply failed" }

$env:IDF_TOOLS_PATH = $ToolsPath
# export.bat/install.bat refuse to run when MSYSTEM is set (Git Bash inheritance).
$env:MSYSTEM = $null
$buildCmd = "call `"$IdfDir\export.bat`" && cd /d `"$WorkDir`" && " +
    "idf.py --no-configdep -B build-flipper -DIDF_TARGET=esp32s2 -DSDKCONFIG=build-flipper/sdkconfig " +
    "-DSDKCONFIG_DEFAULTS=`"sdkconfig.defaults.esp32s2;sdkconfig.defaults.flipper`" build"
cmd /c $buildCmd
if ($LASTEXITCODE -ne 0) { throw "ESP-SDR flipper bridge build failed (exit $LASTEXITCODE)" }
Write-Host "Build OK: $WorkDir\build-flipper (flash only on explicit user request)"
