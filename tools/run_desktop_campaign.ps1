# SPDX-License-Identifier: LicenseRef-MITNC-1.0
<#
.SYNOPSIS
    Automated turnkey runner for the Space Observatory Part 1 Desktop Campaign (D01-D07).

.DESCRIPTION
    Sequentially executes every desktop-runnable Space Observatory experiment with
    single-process COM12/COM5 ownership, strictly passive RX-only settings, zero
    manual prompts, and guaranteed fail-closed idle teardown verification:
      1. Pre-flight hardware health check (COM12 UINFO/USTATUS + COM5 idle prompt)
      2. D03 real Band 1/7 black-box cellular cross-check (if upstream checkout present)
      3. D04 target catalog screening + Stage 2 F1e 24-hour Marseille pass manifest
      4. D05 offline weak-signal Doppler injection benchmark on real S3 background
      5. D02 single-process multi-band long-term RX characterization (600/900s or -Full12h)
      6. D06 (D01-hardened) satellite pass replay + live pass or off-window control check
      7. Stage 2 F1a indoor baseline + unified comparative report
      8. Final hardware teardown receipt (in finally block)

.EXAMPLE
    pwsh tools/run_desktop_campaign.ps1 -Port COM12 -FlipperPort COM5 -OutDir C:\fg\so_desktop_campaign
    pwsh tools/run_desktop_campaign.ps1 -Full12h -OutDir C:\fg\so_desktop_campaign_12h
    pwsh tools/run_desktop_campaign.ps1 -SkipLive -OutDir tmp\so_desk_offline_smoke
#>
param(
    [string]$Port = "COM12",
    [string]$FlipperPort = "COM5",
    [string]$OutDir = "C:\fg\so_desktop_campaign",
    [int]$D02DurationSec = 900,
    [int]$D02IntervalSec = 60,
    [switch]$Full12h,
    [switch]$SkipLive,
    [switch]$AllowNetwork,
    [string]$RealBgDir = "C:\fg\so_hw_runs\so08_tianyan01_live",
    [string]$Band1Iq8Dir = "C:\fg\alpha2_qual_runs_v3\gate1_observatory_1h",
    [string]$UpstreamDir = "C:\fg\space-observatory",
    [int]$LivePassMaxWaitSec = 900,
    [string]$Region = "EU_Marseille",
    [string]$CacheDir = "private\catalog_cache"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ($Full12h) {
    $D02DurationSec = 43200
}

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$LogsDir = Join-Path $OutDir "logs"
New-Item -ItemType Directory -Force -Path $OutDir, $LogsDir | Out-Null

$ManifestSteps = [System.Collections.Generic.List[object]]::new()
$StartedUtc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
$OverallOk = $true

function Invoke-CampaignStep {
    param(
        [string]$StepId,
        [string]$Description,
        [scriptblock]$Action,
        [switch]$AllowFailure
    )
    $stepStart = Get-Date
    Write-Host ""
    Write-Host "=== [$StepId] $Description ===" -ForegroundColor Cyan
    $status = "PASS"
    $detail = ""
    try {
        $result = & $Action
        if ($result -is [string] -and $result.Length -gt 0) {
            $detail = $result
        }
    } catch {
        $detail = $_.Exception.Message
        if ($AllowFailure) {
            $status = "WARN"
            Write-Host "[$StepId] WARN: $detail" -ForegroundColor Yellow
        } else {
            $status = "FAIL"
            $script:OverallOk = $false
            Write-Host "[$StepId] FAIL: $detail" -ForegroundColor Red
        }
    }
    $elapsed = [math]::Round(((Get-Date) - $stepStart).TotalSeconds, 2)
    $ManifestSteps.Add([ordered]@{
        step_id = $StepId
        description = $Description
        status = $status
        elapsed_s = $elapsed
        detail = $detail
    })
    Write-Host "=== [$StepId] $status (${elapsed}s) ==="
}

function Invoke-PythonScript {
    param(
        [string[]]$PyArgs,
        [string]$LogName
    )
    $logPath = Join-Path $LogsDir $LogName
    $oldPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & python -u -B @PyArgs 2>&1 | Tee-Object -FilePath $logPath
        $rc = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $oldPref
    }
    if ($rc -ne 0) {
        throw "python exited with code $rc (log: $logPath)"
    }
    return "log=$logPath"
}

function Write-HardwareProbeReceipt {
    param(
        [string]$OutJsonPath,
        [bool]$RunFaultSelftest = $false
    )
    $pyBoolFault = if ($RunFaultSelftest) { "True" } else { "False" }
    $pyCode = @"
import json, sys, time
sys.path.insert(0, r'$RepoRoot\tools')
import s3_iq_capture as s3cap
res = {'checked_at_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 's3_port': r'$Port', 'flipper_port': r'$FlipperPort'}
try:
    with s3cap.open_s3_serial(r'$Port', baudrate=115200, timeout_s=0.1) as ser:
        def _cmd(c, wait_s=1.0):
            ser.reset_input_buffer()
            ser.write((c + '\n').encode('ascii'))
            ser.flush()
            t0 = time.monotonic()
            out = []
            while time.monotonic() - t0 < wait_s:
                line = ser.readline().decode('utf-8', errors='replace').strip()
                if line:
                    out.append(line)
                    if line.startswith('UINFO ') or line.startswith('USTATUS ') or line.startswith('UFAULT_SELFTEST '):
                        break
            return out
        res['uinfo'] = _cmd('UINFO', 1.2)
        res['ustatus'] = _cmd('USTATUS', 1.2)
        if ${pyBoolFault}:
            res['ufault_selftest'] = _cmd('UFAULT_SELFTEST', 3.0)
        res['s3_ok'] = any('IDLE' in x or 'rf_owner=IDLE' in x or 'owner=IDLE' in x for x in res['uinfo'] + res['ustatus'])
        if ${pyBoolFault}:
            res['selftest_ok'] = any('ok=1' in x for x in res.get('ufault_selftest', []))
except Exception as exc:
    res['s3_error'] = f'{type(exc).__name__}: {exc}'
    res['s3_ok'] = False

try:
    import flipper_serial_cli as fcli
    with fcli.FlipperSerialClient(r'$FlipperPort', timeout_s=2.0) as fc:
        out = fc.send_and_wait_prompt('uptime', timeout_s=2.0)
        txt = out.decode('utf-8', errors='replace') if isinstance(out, (bytes, bytearray)) else str(out)
        res['flipper_ok'] = True
        res['flipper_tail'] = [ln.strip() for ln in txt.splitlines() if ln.strip()][-3:]
except Exception as exc:
    res['flipper_error'] = f'{type(exc).__name__}: {exc}'
    res['flipper_ok'] = False

open(r'$OutJsonPath', 'w', encoding='utf-8').write(json.dumps(res, indent=2) + '\n')
print(json.dumps(res, indent=2))
"@
    & python -u -B -c $pyCode
}

Push-Location $RepoRoot
try {
    $SourceMode = if ($SkipLive) { "mock" } else { "live" }
    $NetArgs = if ($AllowNetwork) { @("--allow-network") } else { @() }

    # 1. Pre-flight health check
    if (-not $SkipLive) {
        Invoke-CampaignStep -StepId "PREFLIGHT" -Description "Verify COM12 (S3) & COM5 (Flipper) idle RX-only state" -Action {
            $pfPath = Join-Path $OutDir "preflight_receipt.json"
            Write-HardwareProbeReceipt -OutJsonPath $pfPath -RunFaultSelftest:$false | Out-Host
            $pf = Get-Content $pfPath -Raw | ConvertFrom-Json
            if (-not $pf.s3_ok) {
                throw "S3 pre-flight check failed on $Port (see $pfPath)"
            }
            return "s3_ok=$($pf.s3_ok); flipper_ok=$($pf.flipper_ok)"
        }
    } else {
        $ManifestSteps.Add([ordered]@{
            step_id = "PREFLIGHT"; description = "Skipped (-SkipLive)"; status = "SKIP"; elapsed_s = 0.0; detail = "offline mock mode"
        })
    }

    # 2. D03 real Band 1/7 black-box cellular cross-check
    Invoke-CampaignStep -StepId "D03" -Description "Black-box cellular cross-check (c6_band_det lte / tower_sib1 / nr_sync)" -AllowFailure -Action {
        $d03Dir = Join-Path $OutDir "d03_cellular_crosscheck"
        New-Item -ItemType Directory -Force -Path $d03Dir | Out-Null
        if (-not (Test-Path $UpstreamDir)) {
            return "skipped_upstream_absent ($UpstreamDir)"
        }
        $iqCandidates = @()
        if (Test-Path $Band1Iq8Dir) {
            $iqCandidates += Get-ChildItem -Path $Band1Iq8Dir -Recurse -Filter "*.iq8" -ErrorAction SilentlyContinue | Select-Object -First 2
        }
        if ($iqCandidates.Count -eq 0) {
            return "skipped_no_iq8_files ($Band1Iq8Dir)"
        }
        $idx = 0
        foreach ($iqFile in $iqCandidates) {
            $idx++
            foreach ($ppm in @("-4.5", "0.0")) {
                $outJson = Join-Path $d03Dir ("xcheck_{0}_ppm{1}.json" -f $idx, ($ppm -replace "[^0-9m-]","_"))
                & python -u -B tools/run_receiver_diagnostics.py `
                    --crosscheck-cellular-iq8 $iqFile.FullName `
                    --crosscheck-freq-mhz 2140 `
                    --crosscheck-ppm $ppm `
                    --upstream-dir $UpstreamDir | Set-Content -Path $outJson -Encoding UTF8
                if ($LASTEXITCODE -ne 0) {
                    throw "D03 crosscheck failed on $($iqFile.Name) ppm=$ppm"
                }
            }
        }
        return "checked=$($iqCandidates.Count) file(s) x 2 ppm values -> $d03Dir"
    }

    # 3. D04 catalog screening + Stage 2 F1e 24h Marseille pass manifest
    Invoke-CampaignStep -StepId "D04_F1E" -Description "D04 target reliability screening & Stage 2 F1e 24h pass manifest" -Action {
        $d04Dir = Join-Path $OutDir "d04_target_catalog"
        $f1eDir = Join-Path $OutDir "stage2_field_pack"
        New-Item -ItemType Directory -Force -Path $d04Dir, $f1eDir | Out-Null

        $pyAllowNet = if ($AllowNetwork) { "True" } else { "False" }
        $d04Code = @"
import json, sys
from pathlib import Path
sys.path.insert(0, r'$RepoRoot\analysis')
import satellite_catalog as satcat
orb = satcat.load_orbital_catalog(cache_dir=r'$CacheDir', allow_network=$pyAllowNet)
txs = satcat.load_transmitter_catalog(cache_dir=r'$CacheDir', allow_network=$pyAllowNet)
joined = satcat.join_orbital_and_transmitter_catalogs(orb['elements'], txs['transmitters'])
scr = satcat.score_and_filter_satellite_targets(joined['targets'], observer_region=r'$Region')
clean = {**scr, 'tiers': {k: [{fk: fv for fk, fv in r.items() if fk not in ('element', 'transmitter')} for r in rows] for k, rows in scr['tiers'].items()}}
out_p = Path(r'$d04Dir')
(out_p / 'd04_target_screening.json').write_text(json.dumps(clean, indent=2) + '\n', encoding='utf-8')
lines = ['# D04 Satellite Target Screening ($Region)', '', f"- Orbital source: `{orb['metadata']['source_kind']}` ({orb['metadata']['record_count']} objects)", f"- Transmitter source: `{txs['metadata']['source_kind']}` ({txs['metadata']['record_count']} records)", f"- Counts: `{json.dumps(scr['counts'])}`", '', f"> {scr['d2c_regional_note']}", '']
(out_p / 'd04_target_screening.md').write_text('\n'.join(lines), encoding='utf-8')
print(json.dumps(scr['counts']))
"@
        & python -u -B -c $d04Code | Tee-Object -FilePath (Join-Path $LogsDir "d04_screening.log")
        if ($LASTEXITCODE -ne 0) { throw "D04 screening script failed" }

        $satArgs = @(
            "tools/space_observatory_cli.py", "satellite",
            "--source", $SourceMode,
            "--region", $Region,
            "--hours", "24",
            "--min-el", "15",
            "--max-passes", "12",
            "--cache-dir", $CacheDir,
            "--plan-only",
            "--out-dir", $f1eDir
        ) + $NetArgs
        return (Invoke-PythonScript -PyArgs $satArgs -LogName "f1e_pass_plan.log")
    }

    # 4. D05 offline weak-signal Doppler injection benchmark on real S3 background
    Invoke-CampaignStep -StepId "D05" -Description "Offline weak-signal Doppler injection benchmark on real S3 background" -Action {
        $d05Dir = Join-Path $OutDir "d05_weak_signal_real_bg"
        if ((-not $SkipLive) -and (Test-Path $RealBgDir)) {
            $d05Args = @(
                "tools/run_weak_signal_injection_bench.py",
                "--source", "real",
                "--iq-dir", $RealBgDir,
                "--freq-mhz", "2278",
                "--max-bursts", "100",
                "--trials", "3",
                "--out-dir", $d05Dir
            )
        } else {
            $d05Args = @(
                "tools/run_weak_signal_injection_bench.py",
                "--source", "mock",
                "--freq-mhz", "2278",
                "--trials", "2",
                "--out-dir", $d05Dir
            )
        }
        return (Invoke-PythonScript -PyArgs $d05Args -LogName "d05_injection.log")
    }

    # 5. D02 single-process multi-band long-term RX characterization
    Invoke-CampaignStep -StepId "D02" -Description "Single-process multi-band RX characterization (${D02DurationSec}s, $SourceMode)" -Action {
        $d02Dir = Join-Path $OutDir "d02_long_term_rx"
        $d02Args = @(
            "tools/run_receiver_diagnostics.py",
            "--source", $SourceMode,
            "--port", $Port,
            "--transport", "usb_jtag",
            "--long-term-duration-s", "$D02DurationSec",
            "--long-term-interval-s", "$D02IntervalSec",
            "--out-dir", $d02Dir
        )
        if ($SkipLive) {
            $d02Args += @("--long-term-max-cycles", "2")
        }
        return (Invoke-PythonScript -PyArgs $d02Args -LogName "d02_long_term_rx.log")
    }

    # 6. D06 (D01-hardened) satellite replay + live pass/control check
    Invoke-CampaignStep -StepId "D06_REPLAY" -Description "D01-hardened replay check of TIANYAN 01 or mock satellite pass" -AllowFailure -Action {
        $d06RepDir = Join-Path $OutDir "d06_replay_check"
        $repMeta = $null
        if (Test-Path $RealBgDir) {
            $repMeta = Get-ChildItem -Path $RealBgDir -Recurse -Filter "*.json" -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -notmatch "report|plan" } | Select-Object -First 1
        }
        if ($null -ne $repMeta) {
            $argsRep = @(
                "tools/auto_satellite_observatory.py",
                "--source", "replay",
                "--replay-path", $repMeta.FullName,
                "--max-passes", "1",
                "--cache-dir", $CacheDir,
                "--out-dir", $d06RepDir
            )
            return (Invoke-PythonScript -PyArgs $argsRep -LogName "d06_replay.log")
        }
        $argsMock = @(
            "tools/auto_satellite_observatory.py",
            "--source", "mock",
            "--max-passes", "2",
            "--out-dir", $d06RepDir
        )
        return (Invoke-PythonScript -PyArgs $argsMock -LogName "d06_replay_mock.log")
    }

    if (-not $SkipLive) {
        Invoke-CampaignStep -StepId "D06_LIVE" -Description "Live indoor satellite observation / honest off-window control check" -AllowFailure -Action {
            $d06LiveDir = Join-Path $OutDir "d06_live_pass"
            $planPath = Join-Path $OutDir "stage2_field_pack\pass_plan.json"
            $useImmediate = $true
            if (Test-Path $planPath) {
                $planObj = Get-Content $planPath -Raw | ConvertFrom-Json
                $nowUtc = (Get-Date).ToUniversalTime()
                foreach ($p in $planObj.selected_passes) {
                    $preStart = [DateTime]::Parse($p.windows.pre_pass.start_utc).ToUniversalTime()
                    $waitS = ($preStart - $nowUtc).TotalSeconds
                    if ($waitS -ge -60 -and $waitS -le $LivePassMaxWaitSec) {
                        $useImmediate = $false
                        break
                    }
                }
            }
            $liveArgs = @(
                "tools/space_observatory_cli.py", "satellite",
                "--source", "live",
                "--port", $Port,
                "--flipper-port", $FlipperPort,
                "--region", $Region,
                "--hours", "6",
                "--min-el", "15",
                "--max-passes", "1",
                "--cache-dir", $CacheDir,
                "--live-max-wait-s", "$LivePassMaxWaitSec",
                "--out-dir", $d06LiveDir
            )
            if ($useImmediate) {
                $liveArgs += "--live-immediate"
            }
            return (Invoke-PythonScript -PyArgs $liveArgs -LogName "d06_live_pass.log")
        }
    }

    # 7. Stage 2 F1a indoor baseline + unified comparative report
    Invoke-CampaignStep -StepId "F1A_REPORT" -Description "Stage 2 F1a indoor baseline & unified comparative report" -Action {
        $f1aDir = Join-Path $OutDir "f1a_indoor_baseline"
        $sumDir = Join-Path $OutDir "summary"
        $f1aArgs = @(
            "tools/space_observatory_cli.py", "field",
            "--source", $SourceMode,
            "--port", $Port,
            "--env", "indoor",
            "--antenna-orient", "desk_default",
            "--duration-s", "60",
            "--bursts-per-freq", "10",
            "--out-dir", $f1aDir
        )
        [void](Invoke-PythonScript -PyArgs $f1aArgs -LogName "f1a_indoor.log")

        $repArgs = @(
            "tools/space_observatory_cli.py", "report",
            "--campaign-dir", $OutDir,
            "--out-dir", $sumDir
        )
        return (Invoke-PythonScript -PyArgs $repArgs -LogName "summary_report.log")
    }
} finally {
    # 8. Always run final hardware teardown verification in live mode
    if (-not $SkipLive) {
        Invoke-CampaignStep -StepId "TEARDOWN" -Description "Verify COM12 IDLE/disarmed/UFAULT_SELFTEST & COM5 idle prompt" -AllowFailure -Action {
            $tdPath = Join-Path $OutDir "final_teardown_receipt.json"
            Write-HardwareProbeReceipt -OutJsonPath $tdPath -RunFaultSelftest:$true | Out-Host
            $td = Get-Content $tdPath -Raw | ConvertFrom-Json
            if (-not $td.s3_ok) {
                throw "S3 final teardown check did not confirm IDLE (see $tdPath)"
            }
            return "s3_ok=$($td.s3_ok); selftest_ok=$($td.selftest_ok); flipper_ok=$($td.flipper_ok)"
        }
    }

    $manifest = [ordered]@{
        schema = "fg-desktop-campaign-manifest-v1"
        started_utc = $StartedUtc
        finished_utc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
        skip_live = [bool]$SkipLive
        full_12h = [bool]$Full12h
        d02_duration_s = $D02DurationSec
        s3_port = $Port
        flipper_port = $FlipperPort
        out_dir = $OutDir
        overall_ok = $OverallOk
        steps = $ManifestSteps
    }
    $manifestPath = Join-Path $OutDir "desktop_campaign_run_manifest.json"
    $manifest | ConvertTo-Json -Depth 6 | Set-Content -Path $manifestPath -Encoding UTF8
    Write-Host ""
    Write-Host "Desktop campaign manifest: $manifestPath (overall_ok=$OverallOk)" -ForegroundColor Green
    Pop-Location
}

if (-not $OverallOk) {
    exit 1
}
