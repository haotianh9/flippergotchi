# Reproducible ESP32 working-fork setup for FlipperGotchi.
# Safe to re-run: if the directory already exists it only verifies HEAD.
param(
    [string] $ForkUrl = "https://github.com/haotianh9/ESP32Marauder.git",
    [string] $PinnedCommit = "fe356c4c6115899ed87237344189cdb742188dbc",
    [string] $Branch = "flippergotchi-csi"
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$target = Join-Path $repoRoot "firmware/esp32_firmware/ESP32Marauder"

if (-not (Test-Path (Join-Path $target ".git"))) {
    if (Test-Path $target) {
        throw "Target $target exists but is not a git checkout; move it aside first."
    }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
    git clone --branch $Branch $ForkUrl $target
    if ($LASTEXITCODE -ne 0) { throw "Clone failed" }
}

$head = (git -C $target rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0) { throw "Cannot read ESP32 worktree HEAD" }
if ($head -ne $PinnedCommit) {
    Write-Warning "ESP32 worktree HEAD $head differs from pinned $PinnedCommit."
    Write-Warning "Build provenance will be marked unverified. To pin explicitly:"
    Write-Warning "  git -C `"$target`" checkout $PinnedCommit"
}

$sketch = Join-Path $target "esp32_marauder/esp32_marauder.ino"
if (-not (Test-Path $sketch)) { throw "Expected sketch missing: $sketch" }

Write-Host "ESP32 dependency ready at $target"
Write-Host "HEAD: $head"
Write-Host "Next: see firmware/esp32_firmware/DEPENDENCIES.md for build flags and bundle provenance."
