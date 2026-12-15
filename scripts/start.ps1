param([ValidateRange(1025,65535)][int]$ApiPort=8000,[ValidateRange(1025,65535)][int]$VitePort=5173)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'refresh-path.ps1')
. (Join-Path $PSScriptRoot 'startup-checks.ps1')
. (Join-Path $PSScriptRoot 'service-lock.ps1')
$lock = Enter-ServiceLock $root
$created = @()
try {
    if (Test-Path -LiteralPath (Join-Path $root 'workspace\recovery\reset.pending')) { throw 'Interrupted reset: reconcile recovery archive before starting' }
    & (Join-Path $PSScriptRoot 'preflight.ps1') -Mode Development
    $python = Join-Path $root '.venv\Scripts\python.exe'
    $frontend = Join-Path $root 'frontend'
    $backend = Join-Path $root 'backend'
    $node = (Get-Command node.exe -ErrorAction Stop).Source
    $version = & $node --version
    if ($LASTEXITCODE -ne 0 -or $version -notmatch '^v24\.') { throw 'Node.js 24 required' }
    $vite = Join-Path $frontend 'node_modules\vite\bin\vite.js'
    if (-not (Test-Path -LiteralPath $vite)) { throw 'Vite missing: run install or dependency repair' }
    $pids = Join-Path $root 'workspace\recovery\dev-processes.json'
    foreach ($name in @('dev-processes.json','prod-processes.json')) {
        if (Test-Path (Join-Path $root "workspace\recovery\$name")) { throw 'Existing service record: stop or reconcile first' }
    }
    $existing = @(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -like "*$root*" -and
        $_.CommandLine -match 'app\.workers\.(live_runner|runner)|uvicorn.*app\.main:app'
    })
    if ($existing.Count) { throw 'Existing project Python services detected' }
    if ($ApiPort -eq $VitePort) { throw 'API and frontend ports must differ' }
    Assert-FreePort $ApiPort
    Assert-FreePort $VitePort
    if ($ApiPort -ne 8000) { $env:C_PLATFORM_E2E_PROXY = "http://127.0.0.1:$ApiPort" }
    $log = Join-Path $root ('workspace\logs\dev-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
    New-Item -ItemType Directory -Path $log -Force | Out-Null
    $api = Start-Process -FilePath $python -ArgumentList @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port',"$ApiPort",'--no-access-log') -WorkingDirectory $backend -RedirectStandardOutput (Join-Path $log 'api.stdout.log') -RedirectStandardError (Join-Path $log 'api.stderr.log') -PassThru
    $created += $api
    Wait-LocalHttp $api "http://127.0.0.1:$ApiPort/api/v1/health" $log
    $front = Start-Process -FilePath $node -ArgumentList @(('"' + $vite + '"'),'--host','127.0.0.1','--port',"$VitePort",'--strictPort') -WorkingDirectory $frontend -RedirectStandardOutput (Join-Path $log 'vite.stdout.log') -RedirectStandardError (Join-Path $log 'vite.stderr.log') -PassThru
    $created += $front
    Wait-LocalHttp $front "http://127.0.0.1:$VitePort/" $log
    $worker = Start-Process -FilePath $python -ArgumentList @('-m','app.workers.runner') -WorkingDirectory $backend -RedirectStandardOutput (Join-Path $log 'worker.stdout.log') -RedirectStandardError (Join-Path $log 'worker.stderr.log') -PassThru
    $created += $worker
    $liveFlag = Get-LiveFlag $python
    if ($liveFlag) {
        $live = Start-Process -FilePath $python -ArgumentList @('-m','app.workers.live_runner') -WorkingDirectory $backend -RedirectStandardOutput (Join-Path $log 'live.stdout.log') -RedirectStandardError (Join-Path $log 'live.stderr.log') -PassThru
        $created += $live
    }
    Wait-WorkerHeartbeat $worker 'worker' $root $log
    if ($liveFlag) { Wait-WorkerHeartbeat $live 'live' $root $log }
    foreach ($proc in $created) { $proc.Refresh(); if ($proc.HasExited) { throw "Startup process exited: $($proc.Id). Logs: $log" } }
    @($created | ForEach-Object { @{pid=$_.Id;started_at=$_.StartTime.ToUniversalTime().ToString('o');log_dir=$log} }) | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 $pids
    Write-Host "START_OK: http://127.0.0.1:$VitePort ; API http://127.0.0.1:$ApiPort ; Logs: $log"
} catch {
    foreach ($proc in $created) { try { $proc.Refresh(); if (-not $proc.HasExited) { & taskkill.exe /PID $proc.Id /T /F | Out-Null } } catch {} }
    throw
} finally { $lock.Dispose() }
