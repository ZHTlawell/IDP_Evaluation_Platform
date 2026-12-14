$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$frontend = Join-Path $root "frontend"
$backend = Join-Path $root "backend"
$log = Join-Path $root "workspace\logs"
$pids = Join-Path $root "workspace\recovery\dev-processes.json"
& (Join-Path $PSScriptRoot "preflight.ps1") -Mode Development
if (-not (Test-Path $python)) { throw "Run scripts/setup.ps1 first" }
if (-not (Test-Path (Join-Path $frontend "node_modules"))) { throw "Run scripts/setup.ps1 first (node_modules missing)" }
if (Test-Path $pids) { throw "Tracked development processes exist. Run scripts/stop.ps1 first." }
New-Item -ItemType Directory -Force -Path $log | Out-Null
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $pids) | Out-Null
$created = @()
try {
    $api = Start-Process -FilePath $python -ArgumentList @("-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8000") -WorkingDirectory $backend -RedirectStandardOutput (Join-Path $log "api.stdout.log") -RedirectStandardError (Join-Path $log "api.stderr.log") -PassThru
    $created += $api
    $worker = Start-Process -FilePath $python -ArgumentList @("-m","app.workers.runner") -WorkingDirectory $backend -RedirectStandardOutput (Join-Path $log "worker.stdout.log") -RedirectStandardError (Join-Path $log "worker.stderr.log") -PassThru
    $created += $worker
    $liveFlag = Select-String -Path (Join-Path $root 'config\platform.yaml') -Pattern '^  idp_api_enabled: true\s*$' -Quiet
    if ($liveFlag) {
        $live = Start-Process -FilePath $python -ArgumentList @('-m','app.workers.live_runner') -WorkingDirectory $backend -RedirectStandardOutput (Join-Path $log 'live-worker.stdout.log') -RedirectStandardError (Join-Path $log 'live-worker.stderr.log') -PassThru
        $created += $live
    }
    $front = Start-Process -FilePath $env:ComSpec -ArgumentList @("/c","npm.cmd run dev -- --host 127.0.0.1 --port 5173") -WorkingDirectory $frontend -RedirectStandardOutput (Join-Path $log "vite.stdout.log") -RedirectStandardError (Join-Path $log "vite.stderr.log") -PassThru
    $created += $front
    $metadata = @($created | ForEach-Object { @{ pid = $_.Id; started_at = $_.StartTime.ToUniversalTime().ToString("o") } })
    $metadata | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 $pids
    Write-Host "Front end: http://127.0.0.1:5173"
    Write-Host "FastAPI docs: http://127.0.0.1:8000/docs"
    Write-Host "Mock Worker started; live scheduler: $liveFlag (tasks require explicit creation/start)."
} catch {
    foreach ($proc in $created) { try { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue } catch {} }
    throw
}
