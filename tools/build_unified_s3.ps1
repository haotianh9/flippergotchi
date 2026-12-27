# Build FlipperGotchi Radio OS unified ESP32-S3 firmware (ESP-IDF 6.1.1).
# Build only; flashing requires explicit operator approval and an idle COM port.
# Profiles (-Profile preferred):
#   public_unified : Primary RC1 candidate (public-IDF Wi-Fi + BLE GATT/Sec, boot DISARMED, no SDR TX)
#   rx_only        : Compile-time receive-only (0 TX symbols linked)
#   private_lab    : Bench profile (public-IDF + bounded SDR DAC TX, AUTO_ARM)
param(
    [string]$ProjectDir = "",
    [string]$BuildDir   = "",
    [string]$IdfDir     = "",
    [string]$ToolsPath  = "",
    [ValidateSet("", "public_unified", "rx_only", "private_lab")]
    [string]$Profile    = "",
    [switch]$Ble,
    [switch]$LabTx
)

$ErrorActionPreference = "Stop"
if (-not $ProjectDir) {
    $ProjectDir = Join-Path (Split-Path $PSScriptRoot -Parent) "firmware\esp32_firmware\unified"
}
if (-not $IdfDir) {
    if ($env:IDF_PATH) { $IdfDir = $env:IDF_PATH } else { $IdfDir = "C:\fg\esp-idf" }
}
if (-not $ToolsPath) {
    if ($env:IDF_TOOLS_PATH) { $ToolsPath = $env:IDF_TOOLS_PATH } else { $ToolsPath = "C:\fg\espressif" }
}
if (-not $BuildDir) {
    $BuildDir = Join-Path (Split-Path $IdfDir -Parent) "b_unified_s3"
}
if (-not (Test-Path "$ProjectDir\CMakeLists.txt")) { throw "unified project missing: $ProjectDir" }
if (-not (Test-Path "$IdfDir\export.bat"))          { throw "ESP-IDF 6.1.1 missing: $IdfDir" }

if ($Profile -eq "public_unified") {
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.public"
} elseif ($Profile -eq "rx_only") {
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.rx_only"
} elseif ($Profile -eq "private_lab") {
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.ble.lab"
} elseif ($Ble -and $LabTx) {
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.ble.lab"
} elseif ($Ble) {
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.ble"
} elseif ($LabTx) {
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.lab"
} else {
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.rx_only"
}

$env:IDF_TOOLS_PATH = $ToolsPath
$env:MSYSTEM = $null
$env:CCACHE_DISABLE = "1"

$sdkconfigOut = Join-Path $BuildDir "sdkconfig"
$buildCmd = "call `"$IdfDir\export.bat`" && cd /d `"$ProjectDir`" && " +
    "idf.py -B `"$BuildDir`" -DIDF_TARGET=esp32s3 -DSDKCONFIG=`"$sdkconfigOut`" -DSDKCONFIG_DEFAULTS=`"$defaults`" -DCCACHE_ENABLE=OFF build && " +
    "idf.py -B `"$BuildDir`" -DSDKCONFIG=`"$sdkconfigOut`" size"
cmd /c $buildCmd
if ($LASTEXITCODE -ne 0) { throw "unified_r2 build failed (exit $LASTEXITCODE)" }

$binPath = Join-Path $BuildDir "unified_r2.bin"
$mapPath = Join-Path $BuildDir "unified_r2.map"
if (-not (Test-Path $binPath)) { throw "missing output binary: $binPath" }

$binItem = Get-Item $binPath
$sha = (Get-FileHash -Algorithm SHA256 $binPath).Hash.ToLower()
Write-Host ""
Write-Host "=== unified_r2 Build Summary ($defaults) ==="
Write-Host "Binary : $binPath ($($binItem.Length) bytes)"
Write-Host "SHA-256: $sha"

if (Test-Path $mapPath) {
    $mapText = Get-Content $mapPath -Raw
    $limits = @{
        _iram_end = 0x403a0000L
        _data_end = 0x3fcb0000L
        _bss_end  = 0x3fcb0000L
    }
    foreach ($sym in @("_iram_end", "_data_end", "_bss_end")) {
        $m = [regex]::Match($mapText, "(?m)^\s*0x([0-9a-fA-F]+)\s+$sym\s*=")
        if (-not $m.Success) {
            $m = [regex]::Match($mapText, "(?m)^\s*0x([0-9a-fA-F]+)\s+PROVIDE\s*\(\s*$sym\b")
        }
        if ($m.Success) {
            $addr = [Convert]::ToInt64($m.Groups[1].Value, 16)
            $lim = $limits[$sym]
            $margin = $lim - $addr
            $status = if ($margin -ge 0) { "OK" } else { "OVERFLOW" }
            Write-Host ("{0,-10}: 0x{1:x8}  limit=0x{2:x8}  margin={3,8} B  [{4}]" -f $sym, $addr, $lim, $margin, $status)
        } else {
            Write-Host ("{0,-10}: (symbol not matched in map)" -f $sym)
        }
    }
}
Write-Host "Build OK: $BuildDir (flash only on explicit user approval)"
