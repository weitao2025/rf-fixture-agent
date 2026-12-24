[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONPATH = Join-Path $ProjectRoot "src"

Write-Host "== RF fixture agent self-check ==" -ForegroundColor Cyan

Write-Host "`n[1/2] A/B/C virtual board cases" -ForegroundColor Cyan
python -X utf8 -m pytest -q tests\test_self_check_cases.py
if ($LASTEXITCODE -ne 0) { throw "self-check virtual cases failed" }

Write-Host "`n[2/2] Full unit test suite" -ForegroundColor Cyan
python -X utf8 -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "full test suite failed" }

Write-Host "`nSelf-check finished: virtual cases and full suite passed." -ForegroundColor Green
