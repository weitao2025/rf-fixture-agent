[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$SkipDoctor,
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONPATH = Join-Path $ProjectRoot "src"

Write-Host "== Four-layer FCT RF probe fixture demo ==" -ForegroundColor Cyan
Write-Host "Project: $ProjectRoot"

if (-not $SkipTests) {
    Write-Host "`n[1/3] Unit tests" -ForegroundColor Cyan
    python -X utf8 -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "pytest failed" }
}

if (-not $SkipDoctor) {
    Write-Host "`n[2/3] EDA CLI doctor" -ForegroundColor Cyan
    python -X utf8 -m rf_fixture_agent --root . doctor
    if ($LASTEXITCODE -ne 0) { throw "lceda-pro doctor failed" }
}

if (-not $SkipBuild) {
    Write-Host "`n[3/3] Build four-layer sample" -ForegroundColor Cyan
    python -X utf8 -m rf_fixture_agent --root . build-fct-demo --output sample --overwrite
    if ($LASTEXITCODE -ne 0) { throw "build-fct-demo failed" }
}

Write-Host "`nCombined revision" -ForegroundColor Cyan
$output = python -X utf8 -m rf_fixture_agent --root . demo-fct --keep 2>&1
$output | Write-Host
if ($LASTEXITCODE -ne 0) { throw "demo-fct failed" }

try {
    $result = ($output -join "`n") | ConvertFrom-Json
    Write-Host "`nDemo status : $($result.status)" -ForegroundColor Green
    Write-Host "Report      : $($result.result.report_path)"
    Write-Host "Project     : $($result.result.modified_project)"
}
catch {
    Write-Host "Demo output is JSON above; use report_path from the result." -ForegroundColor Yellow
}
