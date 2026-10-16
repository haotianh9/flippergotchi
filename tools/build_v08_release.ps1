[CmdletBinding()]
param(
    [string]$ArduinoCli = "C:\fg\arduino-cli.exe",
    [string]$ArduinoCliConfig = "C:\fg\arduino-cli-local.yaml",
    [string]$UserLibraries = "C:\fg\arduino-user\libraries",
    [string]$SoftwareSerialLibrary = "C:\fg\arduino-user\libraries\EspSoftwareSerial",
    [string]$BuildPath = "C:\fg\b_flipper_uart_dbg",
    [string]$BundleOut = "release\esp_flasher\flippergotchi_v0_8",
    [string]$Fqbn = "esp32:esp32:esp32s2:PartitionScheme=min_spiffs,FlashSize=4M,PSRAM=enabled,CDCOnBoot=default,UploadMode=cdc"
)

$ErrorActionPreference = "Stop"

Push-Location "$PSScriptRoot\..\firmware\flipper_app"
try {
    ufbt
}
finally {
    Pop-Location
}

if (-not (Test-Path $ArduinoCli)) {
    throw "arduino-cli not found at $ArduinoCli"
}
if (-not (Test-Path $ArduinoCliConfig)) {
    throw "arduino-cli config not found at $ArduinoCliConfig"
}
if (-not (Test-Path $UserLibraries)) {
    throw "Arduino user libraries dir not found at $UserLibraries"
}
if (-not (Test-Path $SoftwareSerialLibrary)) {
    throw "EspSoftwareSerial library dir not found at $SoftwareSerialLibrary"
}

$compileArgs = @(
    "compile",
    "--config-file", $ArduinoCliConfig,
    "--libraries", $UserLibraries,
    "--library", $SoftwareSerialLibrary,
    "--fqbn", $Fqbn,
    "-e",
    "--build-property", 'compiler.cpp.extra_flags=-DMARAUDER_FLIPPER -DMARAUDER_DEBUG_USB_BOOT',
    "--build-path", $BuildPath,
    "firmware\esp32_firmware\ESP32Marauder\esp32_marauder"
)

& $ArduinoCli @compileArgs
if ($LASTEXITCODE -ne 0) {
    throw "ESP32 build failed"
}

python "$PSScriptRoot\package_esp_flasher_bundle.py" --build-dir $BuildPath --out-dir $BundleOut
if ($LASTEXITCODE -ne 0) {
    throw "ESP flasher bundle packaging failed"
}

Write-Host "v0.7 build artifacts ready:"
Write-Host "  FAP: firmware\flipper_app\dist\flippergotchi.fap"
Write-Host "  Bundle: $BundleOut"
