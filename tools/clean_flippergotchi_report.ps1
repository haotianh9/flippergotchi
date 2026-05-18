param(
    [string]$ReportStem = ".\docs\flippergotchi_report",
    [switch]$ListOnly
)

$ErrorActionPreference = "Stop"

$suffixes = @(
    ".aux",
    ".bbl",
    ".blg",
    ".fdb_latexmk",
    ".fls",
    ".log",
    ".out",
    ".synctex.gz",
    ".toc"
)

$reportStemPath = [System.IO.Path]::GetFullPath($ReportStem)
$removed = @()
$present = @()

foreach($suffix in $suffixes) {
    $candidate = $reportStemPath + $suffix
    if(Test-Path -LiteralPath $candidate) {
        $present += $candidate
        if(-not $ListOnly) {
            Remove-Item -LiteralPath $candidate -Force
            $removed += $candidate
        }
    }
}

if($ListOnly) {
    if($present.Count -eq 0) {
        Write-Host "No report intermediates found for $reportStemPath"
    } else {
        Write-Host "Report intermediates for $reportStemPath"
        $present | ForEach-Object { Write-Host " - $_" }
    }
} else {
    if($removed.Count -eq 0) {
        Write-Host "No report intermediates removed for $reportStemPath"
    } else {
        Write-Host "Removed report intermediates for $reportStemPath"
        $removed | ForEach-Object { Write-Host " - $_" }
    }
}
