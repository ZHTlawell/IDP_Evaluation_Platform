param(
    [switch]$Packaged,
    [string]$Spec = ''
)
# Isolated C-platform E2E. No customer/API access; never uses the real workspace DB.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$mode = if ($Packaged) { 'Production' } else { 'Development' }
& (Join-Path $PSScriptRoot 'preflight.ps1') -Mode $mode
$runId = 'phase8-' + (Get-Date -Format 'yyyyMMddTHHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8)
$workspace = Join-Path $root ('workspace\test_runs\' + $runId)
$log = Join-Path $workspace 'logs'
New-Item -ItemType Directory -Path $log -Force | Out-Null
$env:C_PLATFORM_WORKSPACE = $workspace
$env:C_PLATFORM_E2E_PROXY = 'http://127.0.0.1:18000'
$env:C_PLATFORM_VITE_PORT = '15173'
$env:C_PLATFORM_E2E_BASE_URL = if ($Packaged) { 'http://127.0.0.1:18000' } else { 'http://127.0.0.1:15173' }
$env:PYTHONPATH = $backend
$created = @()
try {
    $ports = if ($Packaged) { @(18000) } else { @(18000,15173) }
    foreach ($port in $ports) {
        $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $port)
        try { $listener.Start() } catch { throw "Local test port $port is in use; aborting isolated test" }
        finally { $listener.Stop() }
    }
    Push-Location $backend
    try {
        & $python -m alembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw 'Isolated database migration failed' }
    } finally { Pop-Location }
    $api = Start-Process -FilePath $python -ArgumentList @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port','18000') -WorkingDirectory $backend -RedirectStandardOutput (Join-Path $log 'api.stdout.log') -RedirectStandardError (Join-Path $log 'api.stderr.log') -PassThru
    $created += $api
    $ready = $false
    for ($i=0; $i -lt 50; $i++) {
        try {
            $response = Invoke-WebRequest -Uri 'http://127.0.0.1:18000/api/v1/health' -TimeoutSec 1 -UseBasicParsing
            if ($response.StatusCode -eq 200) { $ready = $true; break }
        } catch {}
        Start-Sleep -Milliseconds 300
    }
    if (-not $ready) { throw 'Isolated local API failed to start' }
    $worker = Start-Process -FilePath $python -ArgumentList @('-m','app.workers.runner') -WorkingDirectory $backend -RedirectStandardOutput (Join-Path $log 'worker.stdout.log') -RedirectStandardError (Join-Path $log 'worker.stderr.log') -PassThru
    $created += $worker
    if (-not $Packaged) {
        $node = (Get-Command node.exe -ErrorAction Stop).Source
        $viteJs = Join-Path $frontend 'node_modules\vite\bin\vite.js'
        $front = Start-Process -FilePath $node -ArgumentList @($viteJs,'--host','127.0.0.1','--port','15173','--strictPort') -WorkingDirectory $frontend -RedirectStandardOutput (Join-Path $log 'vite.stdout.log') -RedirectStandardError (Join-Path $log 'vite.stderr.log') -PassThru
        $created += $front
        $ready = $false
        for ($i=0; $i -lt 50; $i++) {
            $client = [System.Net.Sockets.TcpClient]::new()
            try {
                $client.Connect('127.0.0.1',15173)
                $ready = $true
                break
            } catch { Start-Sleep -Milliseconds 300 }
            finally { $client.Dispose() }
        }
        if (-not $ready) { throw 'Isolated Vite TCP port failed to start' }
        Start-Sleep -Milliseconds 500
    } else {
        foreach ($route in @('/datasets','/recognition','/annotation','/evaluation','/reports','/quality','/exceptions','/settings')) {
            $reply = Invoke-WebRequest -Uri ('http://127.0.0.1:18000' + $route) -TimeoutSec 5 -UseBasicParsing
            if ($reply.StatusCode -ne 200 -or $reply.Content -notmatch '<html') {
                throw "Packaged SPA route refresh failed: $route"
            }
        }
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:18000/api/v1/health' -TimeoutSec 5
        Write-Host "PACKAGED_ROUTES_OK: 8 SPA routes + health"
    }
    Push-Location $frontend
    try {
        $argsForTests = @('playwright','test','--timeout=90000')
        if ($Spec) { $argsForTests += $Spec }
        & npx.cmd @argsForTests
        if ($LASTEXITCODE -ne 0) { throw "Isolated Playwright regression failed: exit $LASTEXITCODE" }
    } finally { Pop-Location }
    Write-Host "ISOLATED_E2E_OK: $workspace"
} finally {
    foreach ($proc in $created) {
        try {
            $active = Get-Process -Id $proc.Id -ErrorAction SilentlyContinue
            if ($active -and [math]::Abs(($active.StartTime.ToUniversalTime() - $proc.StartTime.ToUniversalTime()).TotalSeconds) -lt 5) {
                & taskkill.exe /PID $proc.Id /T /F 2>$null | Out-Null
            }
        } catch {}
    }
    Write-Host "Isolated logs and database preserved locally: $workspace"
}
