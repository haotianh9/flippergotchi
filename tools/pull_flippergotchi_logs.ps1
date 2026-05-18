param(
    [string]$Port = "auto",
    [string]$DestinationRoot = ".\experiments\flipper_sd",
    [switch]$Analyze,
    [switch]$Report,
    [switch]$CleanReportIntermediates
)

$ErrorActionPreference = "Stop"

$timestamp = Get-Date -Format "yyyy-MM-dd_HHmm"
$pullRoot = Join-Path $DestinationRoot ("pull_" + $timestamp)
$localAppDir = Join-Path $pullRoot "flippergotchi"

$ufbtPython = "C:\Users\<user>\.ufbt\toolchain\x86_64-windows\python\python.exe"
$storageScript = "C:\Users\<user>\.ufbt\current\scripts\storage.py"

New-Item -ItemType Directory -Force -Path $pullRoot | Out-Null

& $ufbtPython $storageScript -p $Port receive /ext/apps_data/flippergotchi $localAppDir

if($LASTEXITCODE -ne 0) {
    throw "Failed to pull FlipperGotchi logs from the device."
}

$summaryJson = Join-Path $pullRoot "analysis_summary.json"
$reportMd = Join-Path $pullRoot "long_run_report.md"
$windowsJsonl = Join-Path $pullRoot "analysis_windows.jsonl"
$longSummaryJson = Join-Path $pullRoot "long_run_summary.json"
$reportTex = Join-Path ".\\docs" "flippergotchi_report.tex"

if($Analyze -or $Report) {
    python .\tools\analyze_flippergotchi.py `
        $localAppDir `
        --json-out $summaryJson `
        --md-out $reportMd `
        --windows-out $windowsJsonl

    if($LASTEXITCODE -ne 0) {
        throw "Log pull worked, but analyzer failed."
    }

    Copy-Item $summaryJson $longSummaryJson -Force
}

if($Report) {
    python .\tools\write_flippergotchi_latex_report.py `
        $pullRoot `
        --full-summary $summaryJson `
        --long-summary $longSummaryJson `
        --out $reportTex

    if($LASTEXITCODE -ne 0) {
        throw "Analyzer worked, but report generation failed."
    }

    $pdflatex = Get-Command pdflatex -ErrorAction SilentlyContinue
    if($pdflatex) {
        & $pdflatex.Source -interaction=nonstopmode -halt-on-error -output-directory .\docs .\docs\flippergotchi_report.tex | Out-Null
        if($LASTEXITCODE -ne 0) {
            throw "Report .tex was generated, but pdflatex failed on pass 1."
        }

        & $pdflatex.Source -interaction=nonstopmode -halt-on-error -output-directory .\docs .\docs\flippergotchi_report.tex | Out-Null
        if($LASTEXITCODE -ne 0) {
            throw "Report .tex was generated, but pdflatex failed on pass 2."
        }
    }

    if($CleanReportIntermediates) {
        powershell -ExecutionPolicy Bypass -File .\tools\clean_flippergotchi_report.ps1

        if($LASTEXITCODE -ne 0) {
            throw "Report generation worked, but intermediate cleanup failed."
        }
    }
}

Write-Host "Pulled logs to $pullRoot"
