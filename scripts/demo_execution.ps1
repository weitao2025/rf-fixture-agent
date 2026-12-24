[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [switch]$SkipDoctor
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONPATH = Join-Path $ProjectRoot "src"

$Project = "sample\gsm_harmonic_fixture\gsm_harmonic_fixture.eprj3"
$Plan = "runs\execution_plan.json"
$Instruction = "在主集端口右侧 4 mm 增加直径 2 mm 的耦合测试点，放到顶层；在 GSM_TX 和 VBAT 平行段之间增加宽度 3 mm 的 GND 隔离地铜皮，放到顶层，优先级 5；把 GSM_TX 顶层走线从 12 mil 加宽到 0.7 mm"

Write-Host "== RF Fixture Agent execution demo ==" -ForegroundColor Cyan

if (-not $SkipBuild) {
    Write-Host "`n[1/3] Build GSM harmonic fixture" -ForegroundColor Cyan
    python -X utf8 -m rf_fixture_agent --root . build-demo --overwrite
    if ($LASTEXITCODE -ne 0) { throw "build-demo failed" }
}

if (-not $SkipDoctor) {
    Write-Host "`n[2/3] EDA CLI doctor" -ForegroundColor Cyan
    python -X utf8 -m rf_fixture_agent --root . doctor
    if ($LASTEXITCODE -ne 0) { throw "lceda-pro doctor failed" }
}

Write-Host "`n[3/3] Intent -> apply (three actions, per-action readback)" -ForegroundColor Cyan
python -X utf8 -m rf_fixture_agent --root . intent `
    --project $Project `
    --instruction $Instruction `
    --output $Plan
if ($LASTEXITCODE -ne 0) { throw "intent failed" }

$output = python -X utf8 -m rf_fixture_agent --root . apply `
    --project $Project `
    --plan $Plan `
    --output-dir sample\out `
    --overwrite-output 2>&1
$output | Write-Host
if ($LASTEXITCODE -ne 0) { throw "apply failed" }

$result = ($output -join "`n") | ConvertFrom-Json
Write-Host "`nExecution status : $($result.status)" -ForegroundColor Green
Write-Host "Run directory   : $($result.run_dir)"
Write-Host "Output project  : $($result.output_project)"
Write-Host "Per-action      : $((($result.actions | ForEach-Object { $_.action_type + '=' + $_.status }) -join ', '))"
