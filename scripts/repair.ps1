param([switch]$Offline,[string]$Wheelhouse='', [string]$NpmCache='', [switch]$SkipBuild)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'service-lock.ps1')
$lock=Enter-ServiceLock $root
try {
    foreach ($name in @('prod-processes.json','dev-processes.json')) {
        if (Test-Path -LiteralPath (Join-Path $root "workspace\recovery\$name")) {
            throw "Service record exists ($name). Stop services and reconcile tasks before changing dependencies."
        }
    }
    $running=@(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -like "*$root*" -and
        $_.CommandLine -match 'app\.workers\.(live_runner|runner)|uvicorn.*app\.main:app'
    })
    if ($running.Count) { throw 'Project Python services are running; repair is blocked' }
    & (Join-Path $PSScriptRoot 'dependency-repair.ps1') -Offline:$Offline -Wheelhouse $Wheelhouse -NpmCache $NpmCache -SkipBuild:$SkipBuild
    if ($LASTEXITCODE -ne 0) { throw 'Dependency repair failed' }
    Write-Host 'REPAIR_OK: existing database and local config were not modified'
} finally { $lock.Dispose() }
