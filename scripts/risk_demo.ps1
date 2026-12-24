[CmdletBinding()]
param(
    [string]$Project = "sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3",
    [switch]$SkipDoctor
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONPATH = Join-Path $ProjectRoot "src"

Write-Host "== RF risk assessment demo ==" -ForegroundColor Cyan

if (-not $SkipDoctor) {
    python -X utf8 -m rf_fixture_agent --root . doctor
    if ($LASTEXITCODE -ne 0) { throw "lceda-pro doctor failed" }
}

$jsonPath = "runs\risk_demo.json"
$htmlPath = "runs\risk_demo.html"
python -X utf8 -m rf_fixture_agent --root . risk `
    --project $Project `
    --output $jsonPath `
    --html $htmlPath `
    --no-llm
if ($LASTEXITCODE -ne 0) { throw "risk assessment failed" }

@'
import json
import sys

payload = json.load(open("runs/risk_demo.json", encoding="utf-8"))
required = ("coordinates", "severity", "reason", "recommendation")
assert payload["summary"]["rule_count"] == 11
assert payload["summary"]["core_rules_executed"] is True
assert payload["risk_list"], "risk_list is empty"
for item in payload["risk_list"]:
    assert all(key in item for key in required), item
print("risk_list:", len(payload["risk_list"]))
print("highest_severity:", payload["summary"]["highest_severity"])
print("core_rules_executed:", payload["summary"]["core_rules_executed"])
'@ | python -X utf8 -
if ($LASTEXITCODE -ne 0) { throw "risk output validation failed" }

Write-Host "`nJSON: $jsonPath" -ForegroundColor Green
Write-Host "HTML: $htmlPath" -ForegroundColor Green
