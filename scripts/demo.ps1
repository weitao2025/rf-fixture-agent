[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [switch]$SkipDoctor,
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONPATH = Join-Path $ProjectRoot "src"

Write-Host "== RF Fixture Agent demo ==" -ForegroundColor Cyan
Write-Host "Project: $ProjectRoot"

if (-not $SkipTests) {
    Write-Host "`n[1/4] Unit tests" -ForegroundColor Cyan
    python -X utf8 -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "pytest failed" }
}

if (-not $SkipDoctor) {
    Write-Host "`n[2/4] EDA CLI doctor" -ForegroundColor Cyan
    python -X utf8 -m rf_fixture_agent --root . doctor
    if ($LASTEXITCODE -ne 0) { throw "lceda-pro doctor failed" }
}

if (-not $SkipBuild) {
    Write-Host "`n[3/4] Build GSM harmonic fixture" -ForegroundColor Cyan
    python -X utf8 -m rf_fixture_agent --root . build-demo --overwrite
    if ($LASTEXITCODE -ne 0) { throw "build-demo failed" }
}

Write-Host "`n[4/4] Four-step revision demo" -ForegroundColor Cyan
$output = python -X utf8 -m rf_fixture_agent --root . demo --keep 2>&1
$output | Write-Host
if ($LASTEXITCODE -ne 0) { throw "demo failed" }

try {
    $result = ($output -join "`n") | ConvertFrom-Json
    Write-Host "`nDemo status : $($result.status)" -ForegroundColor Green
    Write-Host "Final project: $($result.final_project)"
    if ($result.steps) {
        $last = $result.steps[-1].result
        Write-Host "Final report : $($last.report_path)"
    }
}
catch {
    Write-Host "Demo output is JSON above; use report_path from the last step." -ForegroundColor Yellow
}
