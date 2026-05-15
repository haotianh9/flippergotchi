param(
    [string]$Port = "auto",
    [switch]$ListFirst
)

$ErrorActionPreference = "Stop"

$ufbtPython = "C:\Users\<user>\.ufbt\toolchain\x86_64-windows\python\python.exe"
$storageScript = "C:\Users\<user>\.ufbt\current\scripts\storage.py"
$remotePath = "/ext/apps_data/flippergotchi"

if($ListFirst) {
    & $ufbtPython $storageScript -p $Port list $remotePath
    if($LASTEXITCODE -ne 0) {
        throw "Failed to list FlipperGotchi logs on the device."
    }
}

& $ufbtPython $storageScript -p $Port remove $remotePath

if($LASTEXITCODE -ne 0) {
    throw "Failed to remove FlipperGotchi logs on the device."
}

Write-Host "Removed $remotePath from the Flipper device"
