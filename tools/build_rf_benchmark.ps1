# Build the shared passive Wi-Fi RF benchmark firmware for ESP32-S2 and ESP32-S3.
# Uses the installed Arduino ESP32 core 2.0.11 via arduino-cli. Build only;
# flashing requires explicit user approval (AGENTS.md).
param(
    [ValidateSet("s2", "s3", "both")]
    [string]$Target = "both",
    [string]$ArduinoCli = "C:\fg\arduino-cli.exe",
    [string]$ConfigFile = "C:\fg\arduino-cli-local.yaml",
    [string]$Libraries = "C:\fg\arduino-user\libraries"
)

$ErrorActionPreference = "Stop"
$sketch = Join-Path (Split-Path $PSScriptRoot -Parent) "firmware\esp32_firmware\rf_benchmark"
if (-not (Test-Path "$sketch\rf_benchmark.ino")) { throw "sketch missing: $sketch" }
if (-not (Test-Path $ArduinoCli)) { throw "arduino-cli missing: $ArduinoCli" }
if (-not (Test-Path $ConfigFile)) { throw "arduino-cli config missing: $ConfigFile" }

$profiles = @{
    s2 = @{
        Fqbn  = "esp32:esp32:esp32s2:CDCOnBoot=cdc,UploadMode=cdc,FlashSize=4M,PartitionScheme=min_spiffs"
        Build = "C:\fg\b_rf_bench_s2"
    }
    s3 = @{
        Fqbn  = "esp32:esp32:esp32s3:CDCOnBoot=cdc,USBMode=hwcdc,UploadMode=default,FlashSize=4M,PartitionScheme=min_spiffs"
        Build = "C:\fg\b_rf_bench_s3"
    }
}

$targets = if ($Target -eq "both") { @("s2", "s3") } else { @($Target) }
foreach ($name in $targets) {
    $profile = $profiles[$name]
    $args = @(
        "compile", "--config-file", $ConfigFile,
        "--libraries", $Libraries,
        "--fqbn", $profile.Fqbn,
        "--build-path", $profile.Build,
        "--warnings", "all",
        $sketch
    )
    & $ArduinoCli @args
    if ($LASTEXITCODE -ne 0) { throw "rf_benchmark $name build failed (exit $LASTEXITCODE)" }
    Write-Host "Build OK: $name -> $($profile.Build) (flash only on explicit user request)"
}
