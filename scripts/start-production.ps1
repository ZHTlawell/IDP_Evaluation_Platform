# Local-only packaged application. Run setup and frontend build first.
param([ValidateRange(1025,65535)][int]$Port=8000)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'refresh-path.ps1')
. (Join-Path $PSScriptRoot 'startup-checks.ps1')
. (Join-Path $PSScriptRoot 'service-lock.ps1')
$serviceLock = $null
$serviceLock = Enter-ServiceLock $root
try {
    if (Test-Path -LiteralPath (Join-Path $root 'workspace\recovery\reset.pending')) { throw 'Interrupted reset: reconcile recovery archive before starting' }
& (Join-Path $PSScriptRoot 'preflight.ps1') -Mode Production
$python = Join-Path $root '.venv\Scripts\python.exe'
$backend = Join-Path $root 'backend'
$log = Join-Path $root 'workspace\logs'
$pidFile = Join-Path $root 'workspace\recovery\prod-processes.json'
if (Test-Path $pidFile) { throw 'Production process record exists; stop it first with scripts/stop.ps1 -Production' }
$existing = @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
    $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -like "*$root*" -and
    $_.CommandLine -match 'app\.workers\.(live_runner|runner)|uvicorn.*app\.main:app'
})
if ($existing.Count -gt 0) { throw 'Existing project Python services detected; reconcile before starting' }
$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
try { $listener.Start() } catch { throw 'Local port 8000 is occupied; aborting production launch' }
finally { $listener.Stop() }
New-Item -ItemType Directory -Path $log -Force | Out-Null
New-Item -ItemType Directory -Path (Split-Path -Parent $pidFile) -Force | Out-Null
$created = @()
$roles = @{}
$runStamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$log = Join-Path $log $runStamp
New-Item -ItemType Directory -Path $log -Force | Out-Null
try {
    $api = Start-Process -FilePath $python -ArgumentList @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port',"$Port",'--no-access-log') -WorkingDirectory $backend -RedirectStandardOutput (Join-Path $log 'prod-api.stdout.log') -RedirectStandardError (Join-Path $log 'prod-api.stderr.log') -PassThru
    $created += $api
    $roles[$api.Id] = 'API'
    $ready = $false
    for ($i=0; $i -lt 50; $i++) {
        $api.Refresh()
        if ($api.HasExited) { throw 'API exited during startup' }
        try {
            $reply = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/v1/health" -TimeoutSec 1 -UseBasicParsing
            if ($reply.StatusCode -eq 200) { $ready = $true; break }
        } catch {}
        Start-Sleep -Milliseconds 300
    }
    if (-not $ready) { throw 'API readiness check failed' }
    $worker = Start-Process -FilePath $python -ArgumentList @('-m','app.workers.runner') -WorkingDirectory $backend -RedirectStandardOutput (Join-Path $log 'prod-worker.stdout.log') -RedirectStandardError (Join-Path $log 'prod-worker.stderr.log') -PassThru
    $created += $worker
    $roles[$worker.Id] = 'Worker'
    $liveFlag = Get-LiveFlag $python
    if ($liveFlag) {
        $live = Start-Process -FilePath $python -ArgumentList @('-m','app.workers.live_runner') -WorkingDirectory $backend -RedirectStandardOutput (Join-Path $log 'prod-live.stdout.log') -RedirectStandardError (Join-Path $log 'prod-live.stderr.log') -PassThru
        $created += $live
        $roles[$live.Id] = 'LIVE Worker'
    }
    Wait-WorkerHeartbeat $worker 'worker' $root $log
    if ($liveFlag) { Wait-WorkerHeartbeat $live 'live' $root $log }
    foreach ($proc in $created) { $proc.Refresh(); if ($proc.HasExited) { throw "Startup process exited: $($roles[$proc.Id])" } }
    $spa = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/recognition" -TimeoutSec 3 -UseBasicParsing
    if ($spa.StatusCode -ne 200 -or $spa.Content -notmatch '<html') { throw "Production SPA readiness failed; logs: $log" }
    $created | ForEach-Object { @{role=$roles[$_.Id];pid=$_.Id;port=$Port;log_dir=$log;started_at=$_.StartTime.ToUniversalTime().ToString('o')} } | ConvertTo-Json -Depth 3 | Set-Content -Path $pidFile -Encoding UTF8
    Write-Host "Logs: $log"
    Write-Host "Local app: http://127.0.0.1:$Port"
    Write-Host "Live scheduler enabled: $liveFlag (tasks require explicit creation/start)."
} catch {
    foreach ($proc in $created) { try { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue } catch {} }
    throw
}
} finally { if ($serviceLock) { $serviceLock.Dispose() } }
