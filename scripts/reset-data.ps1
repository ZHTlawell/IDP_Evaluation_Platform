param([switch]$DryRun)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
if ($env:C_PLATFORM_WORKSPACE) { throw 'Workspace override is not allowed' }
foreach ($p in @($root,(Join-Path $root 'workspace'),(Join-Path $root 'workspace\recovery'))) {
    if ((Test-Path -LiteralPath $p) -and ((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Reparse point blocked' }
}
. (Join-Path $PSScriptRoot 'service-lock.ps1')
$lock=Enter-ServiceLock $root
try {
    foreach ($name in @('prod-processes.json','dev-processes.json')) {
        if (Test-Path -LiteralPath (Join-Path $root "workspace\recovery\$name")) { throw 'Stop and reconcile services first' }
    }
    $running=@(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -match 'app\.workers\.(live_runner|runner)|uvicorn.*app\.main:app'
    })
    if ($running.Count) { throw 'Python platform services are running' }
    Push-Location (Join-Path $root 'backend')
    try {
        $python=Join-Path $root '.venv\Scripts\python.exe'
        & $python -m app.core.reset_data
        if ($LASTEXITCODE -ne 0) { throw 'Reset preview failed' }
        if ($DryRun) { return }
        if ((Read-Host 'Archive ALL local business data? Type RESET to confirm') -cne 'RESET') { throw 'Reset cancelled' }
        & $python -m app.core.reset_data --apply
        if ($LASTEXITCODE -ne 0) { throw 'Reset failed; inspect recovery archive before restarting' }
    } finally { Pop-Location }
} finally { $lock.Dispose() }
