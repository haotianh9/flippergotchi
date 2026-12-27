# Build FlipperGotchi Radio OS unified ESP32-S3 firmware (ESP-IDF v6.1.1).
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
    [switch]$LabTx,
    [switch]$Clean,
    [switch]$AllowUntrackedInputs,
    [switch]$CheckInputsOnly,
    [switch]$StrictSdkPin
)

$ErrorActionPreference = "Stop"

$PinnedIdfVersion = "v6.1.1"
$PinnedIdfCommit  = "051e4c4eb20346e043cdd47bc388fde75ff8af63"

$RepoRoot = Split-Path $PSScriptRoot -Parent
if (-not $ProjectDir) {
    $ProjectDir = Join-Path $RepoRoot "firmware\esp32_firmware\unified"
}
$ProjectDir = [System.IO.Path]::GetFullPath($ProjectDir)

if ($Profile -eq "public_unified") {
    $resolvedProfile = "public_unified"
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.public"
} elseif ($Profile -eq "rx_only") {
    $resolvedProfile = "rx_only"
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.rx_only"
} elseif ($Profile -eq "private_lab") {
    $resolvedProfile = "private_lab"
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.ble.lab"
} elseif ($Ble -and $LabTx) {
    $resolvedProfile = "private_lab"
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.ble.lab"
} elseif ($Ble) {
    $resolvedProfile = "ble_legacy"
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.ble"
} elseif ($LabTx) {
    $resolvedProfile = "lab_legacy"
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.lab"
} else {
    $resolvedProfile = "rx_only"
    $defaults = "sdkconfig.defaults;sdkconfig.defaults.rx_only"
}

if (-not $BuildDir) {
    if ($env:FG_BUILD_ROOT) {
        $BuildDir = Join-Path $env:FG_BUILD_ROOT "s3_$resolvedProfile"
    } else {
        $BuildDir = Join-Path (Join-Path $RepoRoot "build") "s3_$resolvedProfile"
    }
}
$BuildDir = [System.IO.Path]::GetFullPath($BuildDir)

# --- Pre-build required-input validation (fails fast before invoking ESP-IDF) ---
$baseDefaultsPath = Join-Path $ProjectDir "sdkconfig.defaults"
$partitionsName = "partitions.csv"
if (Test-Path $baseDefaultsPath) {
    $baseText = Get-Content $baseDefaultsPath -Raw
    $mPart = [regex]::Match($baseText, '(?m)^CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="([^"]+)"')
    if ($mPart.Success) {
        $partitionsName = $mPart.Groups[1].Value.Trim()
    }
}

$defaultFiles = @($defaults.Split(";") | Where-Object { $_ -and $_.Trim().Length -gt 0 })
$requiredInputs = New-Object System.Collections.Generic.List[string]
foreach ($req in @("CMakeLists.txt", "no_tx.cmake", $partitionsName) + $defaultFiles) {
    if (-not $requiredInputs.Contains($req)) {
        $requiredInputs.Add($req)
    }
}

$missingInputs = @()
$emptyInputs   = @()
foreach ($rel in $requiredInputs) {
    $full = Join-Path $ProjectDir $rel
    if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
        $missingInputs += $rel
    } elseif ((Get-Item -LiteralPath $full).Length -eq 0) {
        $emptyInputs += $rel
    }
}
if ($missingInputs.Count -gt 0) {
    throw "Pre-build input check FAILED in '$ProjectDir': missing required file(s): $($missingInputs -join ', '). Ensure partitions.csv and sdkconfig.defaults.* overlays are present."
}
if ($emptyInputs.Count -gt 0) {
    throw "Pre-build input check FAILED in '$ProjectDir': empty required file(s): $($emptyInputs -join ', ')."
}

# Verify required build inputs are tracked when inside a Git worktree (prevents .gitignore regressions).
$inGitWorktree = $false
try {
    $gitProbe = & git -C $RepoRoot rev-parse --is-inside-work-tree 2>$null
    if ($LASTEXITCODE -eq 0 -and ($gitProbe | Out-String).Trim() -eq "true") {
        $inGitWorktree = $true
    }
} catch {
    $inGitWorktree = $false
}

if ($inGitWorktree -and -not $AllowUntrackedInputs) {
    $untrackedInputs = @()
    $repoPrefix = ($RepoRoot.TrimEnd('\', '/') + [System.IO.Path]::DirectorySeparatorChar)
    foreach ($rel in $requiredInputs) {
        $full = [System.IO.Path]::GetFullPath((Join-Path $ProjectDir $rel))
        if ($full.StartsWith($repoPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
            $repoRel = $full.Substring($repoPrefix.Length).Replace('\', '/')
            & git -C $RepoRoot ls-files --error-unmatch -- $repoRel 1>$null 2>$null
            if ($LASTEXITCODE -ne 0) {
                $untrackedInputs += $repoRel
            }
        }
    }
    if ($untrackedInputs.Count -gt 0) {
        throw "Pre-build input check FAILED: required build input(s) are NOT tracked in Git (check .gitignore): $($untrackedInputs -join ', '). Pass -AllowUntrackedInputs only for local scratch builds."
    }
}

if ($CheckInputsOnly) {
    Write-Host "Pre-build input check OK ($resolvedProfile): $($requiredInputs -join ', ')"
    exit 0
}

# --- Resolve ESP-IDF toolchain without mandatory local workstation paths ---
if (-not $IdfDir) {
    if ($env:IDF_PATH) {
        $IdfDir = $env:IDF_PATH
    } elseif (Test-Path "C:\fg\esp-idf\export.bat") {
        $IdfDir = "C:\fg\esp-idf"
    } elseif (Test-Path "C:\Espressif\frameworks\esp-idf-v6.1.1\export.bat") {
        $IdfDir = "C:\Espressif\frameworks\esp-idf-v6.1.1"
    }
}
if (-not $ToolsPath) {
    if ($env:IDF_TOOLS_PATH) {
        $ToolsPath = $env:IDF_TOOLS_PATH
    } elseif (Test-Path "C:\fg\espressif") {
        $ToolsPath = "C:\fg\espressif"
    } elseif (Test-Path "C:\Espressif") {
        $ToolsPath = "C:\Espressif"
    }
}
if (-not $IdfDir -or -not (Test-Path (Join-Path $IdfDir "export.bat"))) {
    throw "ESP-IDF $PinnedIdfVersion (commit $PinnedIdfCommit) not found. Set IDF_PATH or pass -IdfDir."
}

$idfVersionActual = $PinnedIdfVersion
$idfCommitActual  = "unknown"
try {
    $vOut = & git -C $IdfDir describe --tags --always 2>$null
    if ($LASTEXITCODE -eq 0 -and $vOut) { $idfVersionActual = ($vOut | Out-String).Trim() }
    $cOut = & git -C $IdfDir rev-parse HEAD 2>$null
    if ($LASTEXITCODE -eq 0 -and $cOut) { $idfCommitActual = ($cOut | Out-String).Trim() }
} catch {}

if ($idfCommitActual -ne "unknown" -and $idfCommitActual -ne $PinnedIdfCommit) {
    $msg = "ESP-IDF commit mismatch: found $idfVersionActual ($idfCommitActual), pinned RC2 commit is $PinnedIdfVersion ($PinnedIdfCommit)."
    if ($StrictSdkPin) { throw $msg } else { Write-Warning $msg }
}

# --- Mixed-profile build directory guard ---
$sdkconfigOut = Join-Path $BuildDir "sdkconfig"
$provPath     = Join-Path $BuildDir "build_provenance.json"
if ($Clean) {
    foreach ($stale in @($sdkconfigOut, $provPath, (Join-Path $BuildDir "config\sdkconfig.json"))) {
        if (Test-Path -LiteralPath $stale) { Remove-Item -LiteralPath $stale -Force }
    }
} elseif (Test-Path -LiteralPath $provPath) {
    try {
        $prevProv = Get-Content -LiteralPath $provPath -Raw | ConvertFrom-Json
        if ($prevProv.detected_profile -and $prevProv.detected_profile -ne $resolvedProfile) {
            throw "Mixed-profile build dir '$BuildDir': existing build_provenance.json is '$($prevProv.detected_profile)', requested '$resolvedProfile'. Use a profile-specific -BuildDir or pass -Clean."
        }
    } catch {
        if ($_.Exception.Message -like "Mixed-profile build dir*") { throw }
    }
}

if ($ToolsPath) {
    $env:IDF_TOOLS_PATH = $ToolsPath
}
$env:MSYSTEM = $null
$env:CCACHE_DISABLE = "1"

$buildCmd = "call `"$IdfDir\export.bat`" && cd /d `"$ProjectDir`" && " +
    "idf.py -B `"$BuildDir`" -DIDF_TARGET=esp32s3 -DSDKCONFIG=`"$sdkconfigOut`" -DSDKCONFIG_DEFAULTS=`"$defaults`" -DCCACHE_ENABLE=OFF build && " +
    "idf.py -B `"$BuildDir`" -DSDKCONFIG=`"$sdkconfigOut`" size"
cmd /c $buildCmd
if ($LASTEXITCODE -ne 0) { throw "unified_r2 build failed (exit $LASTEXITCODE)" }

$binPath = Join-Path $BuildDir "unified_r2.bin"
$mapPath = Join-Path $BuildDir "unified_r2.map"
if (-not (Test-Path $binPath)) { throw "missing output binary: $binPath" }

# --- Record immutable build-time provenance metadata ---
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd -and $ToolsPath) {
    $idfPy = Get-ChildItem -Path (Join-Path $ToolsPath "python_env") -Filter "python.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($idfPy) { $pyCmd = $idfPy.FullName }
}
$packager = Join-Path $PSScriptRoot "package_rc1_release.py"
if ($pyCmd -and (Test-Path $packager)) {
    $pyExe = if ($pyCmd -is [string]) { $pyCmd } else { $pyCmd.Source }
    & $pyExe -B $packager `
        --write-build-provenance `
        --build-dir $BuildDir `
        --project-dir $ProjectDir `
        --repo-root $RepoRoot `
        --profile $resolvedProfile `
        --defaults $defaults `
        --idf-version $idfVersionActual `
        --idf-commit $idfCommitActual
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to write build_provenance.json (exit $LASTEXITCODE)"
    }
}

$binItem = Get-Item $binPath
$sha = (Get-FileHash -Algorithm SHA256 $binPath).Hash.ToLower()
Write-Host ""
Write-Host "=== unified_r2 Build Summary ($resolvedProfile | $defaults) ==="
Write-Host "Binary : $binPath ($($binItem.Length) bytes)"
Write-Host "SHA-256: $sha"
Write-Host "IDF    : $idfVersionActual ($idfCommitActual)"
if (Test-Path $provPath) {
    Write-Host "Prov   : $provPath"
}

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
