# Windows launcher: one double-click (Start-Amber.cmd) starts the dashboard, map, MCP server and chat.
# Its data lives in runtime\demo (git-ignored), apart from backend\var that development and tests use, and it is kept
# between runs: the demo is seeded only the first time. Pass -Reset to start the demo again from scratch.
param([switch]$Reset, [int]$Port = 8000)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$data = Join-Path $root 'runtime\demo'
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host 'uv is not installed. Install it from https://docs.astral.sh/uv/ and run this again.' -ForegroundColor Red
    Read-Host 'Press Enter to close'; exit 1
}
$env:AMBER_VAR_DIR = Join-Path $data 'var'
$env:SITEMAP_RUNTIME = Join-Path $data 'map'
# Captures always replay the recorded model answers (offline, free). Ask Amber uses OpenAI when OPENAI_API_KEY is set,
# otherwise Ollama (llama3.2:3b) if it is running, otherwise it shows the records without a model.
if (-not $env:AMBER_LLM_MODE) { $env:AMBER_LLM_MODE = 'replay' }
Set-Location $root
if ($Reset -and (Test-Path $data)) { Remove-Item -Recurse -Force $data }
if (-not (Test-Path (Join-Path $env:AMBER_VAR_DIR 'app.db'))) {
    Write-Host 'First run: loading the demo site (a minute or two)...'
    uv run --directory backend amber-site seed --captures --scenes
    if ($LASTEXITCODE -ne 0) { Read-Host 'Seeding failed (see above). Press Enter to close'; exit 1 }
}
Start-Job -ScriptBlock { param($u) Start-Sleep 6; Start-Process $u } -ArgumentList "http://127.0.0.1:$Port/" | Out-Null
Write-Host "Dashboard: http://127.0.0.1:$Port/   (Ctrl+C to stop)"
uv run --directory backend amber-site serve --port $Port
