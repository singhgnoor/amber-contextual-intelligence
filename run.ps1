# run.ps1: starts everything for Site Memory for Amber from the repo root, in one window.
#
#   .\run.ps1                  stop anything left over, seed the demo the first time, start the dashboard, API, MCP
#                              server and 3D Ideal map, run Site Foresight, open the dashboard and open Blender
#   .\run.ps1 -Reset           start the demo data again from scratch
#   .\run.ps1 -NoBlender       don't open Blender windows
#   .\run.ps1 -Stop            only stop what an earlier run left running
#
# Data lives in runtime\demo (git-ignored), apart from backend\var that development and tests use. Captures replay the
# recorded model answers (offline, free) unless AMBER_LLM_MODE is already set. Ctrl+C stops everything this started.
param(
    [switch]$Reset,
    [switch]$Stop,
    [switch]$NoBlender,
    [switch]$NoBrowser,
    [string[]]$BlenderProjects = @('alpha-l3', 'test-dc'),
    [int]$Port = 8000,
    [int]$MapPort = 8001
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$data = Join-Path $root 'runtime\demo'

function Stop-Tree([int]$ProcessId) {
    # cmd does the redirect: in PowerShell 5.1 taskkill's stderr ("not found", a child already gone) would be fatal.
    if (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue) { cmd /c "taskkill /PID $ProcessId /T /F >nul 2>&1" }
}

function Stop-Leftovers {
    # Whatever listens on our ports, then any amber-site / sitemap / Blender process started from this repo.
    $pids = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
        Where-Object { $_.LocalPort -in $Port, $MapPort } | ForEach-Object OwningProcess)
    $repo = [regex]::Escape($root)
    $pids += Get-CimInstance Win32_Process | Where-Object {
        ($_.Name -match '^(uv|amber-site|sitemap|python)\.exe$' -and $_.CommandLine -match 'amber-site|sitemap' -and
            ($_.CommandLine -match $repo -or $_.CommandLine -match '--directory backend')) -or
        ($_.Name -eq 'blender.exe' -and $_.CommandLine -match 'build_map\.py')
    } | ForEach-Object ProcessId
    $pids = $pids | Where-Object { $_ -and $_ -ne $PID } | Sort-Object -Unique
    foreach ($p in $pids) { Stop-Tree $p }
    if ($pids) { Write-Host "Stopped $(@($pids).Count) process(es) left over from an earlier run."; Start-Sleep 1 }
}

function Wait-Url([string]$Url, [int]$Seconds) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) {
        try { Invoke-WebRequest $Url -UseBasicParsing -TimeoutSec 5 | Out-Null; return $true } catch { Start-Sleep 2 }
    }
    return $false
}

Stop-Leftovers
if ($Stop) { exit 0 }

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host 'uv is not installed. Install it from https://docs.astral.sh/uv/ and run this again.' -ForegroundColor Red
    exit 1
}
$env:AMBER_VAR_DIR = Join-Path $data 'var'
$env:SITEMAP_RUNTIME = Join-Path $data 'map'
$env:SITEMAP_PORT = "$MapPort"
$env:PYTHONIOENCODING = 'utf-8'
if (-not $env:AMBER_LLM_MODE) { $env:AMBER_LLM_MODE = 'replay' }
Set-Location $root

if ($Reset -and (Test-Path $data)) { Remove-Item -Recurse -Force $data }
if (-not (Test-Path (Join-Path $env:AMBER_VAR_DIR 'app.db'))) {
    Write-Host 'Loading the demo site (first run: a minute or two)...'
    uv run --directory backend amber-site seed --captures --scenes
    if ($LASTEXITCODE -ne 0) { Write-Host 'Seeding failed (see above).' -ForegroundColor Red; exit 1 }
}
if (-not (Test-Path (Join-Path $env:AMBER_VAR_DIR 'foresight'))) {
    Write-Host 'Running Site Foresight (offline)...'
    uv run --directory backend site-foresight run
    if ($LASTEXITCODE -ne 0) { Write-Host 'Site Foresight failed; the rest still starts.' -ForegroundColor Yellow }
}

# serve starts the dashboard, REST API, MCP server and the 3D map (a second process on $MapPort, proxied at /map/).
$server = Start-Process uv -ArgumentList 'run', '--directory', 'backend', 'amber-site', 'serve', '--port', "$Port" `
    -NoNewWindow -PassThru
try {
    $base = "http://127.0.0.1:$Port"
    if (-not (Wait-Url "$base/api/health" 300)) { throw "The server did not answer on $base." }
    if (-not $NoBrowser) { Start-Process "$base/" }

    if (-not $NoBlender) {
        if (Wait-Url "http://127.0.0.1:$MapPort/api/projects/$($BlenderProjects[0])/ideal" 300) {
            foreach ($p in $BlenderProjects) {
                try {
                    Invoke-RestMethod "$base/api/centre/blender/open" -Method Post -ContentType 'application/json' `
                        -Body (@{ project = $p } | ConvertTo-Json) -TimeoutSec 120 | Out-Null
                    Write-Host "Blender: opened $p."
                } catch {
                    $why = if ($_.ErrorDetails.Message) { $_.ErrorDetails.Message } else { $_.Exception.Message }
                    Write-Host "Blender: could not open ${p}: $why" -ForegroundColor Yellow
                }
            }
        } else { Write-Host 'Blender: the 3D map did not start, so Blender was not opened.' -ForegroundColor Yellow }
    }

    Write-Host ''
    Write-Host "Dashboard   $base/"
    Write-Host "Ideal map   $base/map/"
    Write-Host "Room brief  $base/room/304     Foresight  $base/foresight/room/204"
    Write-Host "MCP         $base/mcp          API docs   $base/docs"
    Write-Host 'Ctrl+C stops everything.'
    $server.WaitForExit()
} finally {
    Stop-Tree $server.Id
    Stop-Leftovers
}
