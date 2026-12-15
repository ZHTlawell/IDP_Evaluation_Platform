# Creates a fully isolated fixture installation beneath workspace/test_runs.
# No actual IDP traffic, customer X access, or original database mutations.
param([switch]$SkipInstall,[switch]$SkipSetup,[string]$Reuse='')
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$target=if ($Reuse) { (Resolve-Path -LiteralPath $Reuse).Path } else { Join-Path $root ('workspace\test_runs\deploy-verify-' + (Get-Date -Format 'yyyyMMdd-HHmmss')) }
$log=Join-Path $target 'verification.log'
New-Item -ItemType Directory -Path $target -Force | Out-Null
if (-not $Reuse) {
foreach ($part in @('backend','frontend','config','scripts')) {
    New-Item -ItemType Directory -Path (Join-Path $target $part) -Force | Out-Null
}
Copy-Item -LiteralPath (Join-Path $root 'backend\app') -Destination (Join-Path $target 'backend\app') -Recurse
Copy-Item -LiteralPath (Join-Path $root 'backend\migrations') -Destination (Join-Path $target 'backend\migrations') -Recurse
foreach ($name in @('alembic.ini','requirements.lock')) {
    Copy-Item -LiteralPath (Join-Path $root "backend\$name") -Destination (Join-Path $target 'backend')
}
Copy-Item -LiteralPath (Join-Path $root 'frontend\src') -Destination (Join-Path $target 'frontend\src') -Recurse
foreach ($name in @('index.html','package.json','package-lock.json','vite.config.ts','tsconfig.json')) {
    Copy-Item -LiteralPath (Join-Path $root "frontend\$name") -Destination (Join-Path $target 'frontend')
}
Copy-Item -LiteralPath (Join-Path $root 'config\platform.example.yaml') -Destination (Join-Path $target 'config')
Get-ChildItem (Join-Path $root 'scripts') -Filter '*.ps1' | Where-Object {$_.Name -ne 'verify-deployment-isolated.ps1'} | Copy-Item -Destination (Join-Path $target 'scripts')
}
if ($Reuse) {
    if (-not [IO.Path]::GetFullPath($target).StartsWith([IO.Path]::GetFullPath((Join-Path $root 'workspace\test_runs')) + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw 'Reuse must be inside workspace/test_runs' }
    Get-ChildItem (Join-Path $root 'scripts') -Filter '*.ps1' | Where-Object {$_.Name -ne 'verify-deployment-isolated.ps1'} | Copy-Item -Destination (Join-Path $target 'scripts') -Force
}
Write-Host "FIXTURE_ROOT=$target"
if ($SkipInstall) { Write-Host 'FIXTURE_COPY_OK'; return }
try {
    if (-not $SkipSetup) {
        Start-Transcript -Path $log -Append | Out-Null
        try { & (Join-Path $target 'scripts\setup.ps1') }
        finally { Stop-Transcript | Out-Null }
    }
    if (-not (Test-Path (Join-Path $target 'workspace\database\platform.db'))) { throw 'Database missing after isolated setup' }
    if (-not (Test-Path (Join-Path $target 'frontend\dist\index.html'))) { throw 'Frontend build missing after setup' }
    Write-Host 'ISOLATED_SETUP_OK'
    $reinstallRejected=$false
    try { & (Join-Path $target 'scripts\setup.ps1') } catch { $reinstallRejected=$true }
    if (-not $reinstallRejected) { throw 'Second initial install should refuse existing database' }
    Write-Host 'ISOLATED_REINSTALL_GUARD_OK'
    & (Join-Path $target 'scripts\start.ps1') -ApiPort 18177 -VitePort 15177
    if (-not (Test-Path (Join-Path $target 'workspace\recovery\dev-processes.json'))) { throw 'Development process record missing' }
    $dev=(Invoke-WebRequest -Uri 'http://127.0.0.1:15177/' -UseBasicParsing -TimeoutSec 3).StatusCode
    $api=(Invoke-WebRequest -Uri 'http://127.0.0.1:18177/api/v1/health' -UseBasicParsing -TimeoutSec 3).StatusCode
    if ($dev -ne 200 -or $api -ne 200) { throw 'Dev readiness check failed' }
    Write-Host 'ISOLATED_DEV_START_OK'
    $repairRejected=$false
    try { & (Join-Path $target 'scripts\repair.ps1') -SkipBuild } catch { $repairRejected=$true }
    if (-not $repairRejected) { throw 'Repair should reject running services' }
    Write-Host 'ISOLATED_REPAIR_GUARD_OK'
    & (Join-Path $target 'scripts\stop.ps1')
    Write-Host 'ISOLATED_DEV_STOP_OK'
    & (Join-Path $target 'scripts\start-production.ps1') -Port 18177
    & (Join-Path $target 'scripts\health-check.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'Production health check failed' }
    Write-Host 'ISOLATED_PROD_START_HEALTH_OK'
    & (Join-Path $target 'scripts\stop.ps1') -Production
    Write-Host 'ISOLATED_PROD_STOP_OK'
    $updateRejected=$false
    try { & (Join-Path $target 'scripts\update.ps1') -DryRun } catch { $updateRejected=$true }
    if (-not $updateRejected) { throw 'Update should reject untrusted/non-clean test repository' }
    Write-Host 'ISOLATED_UPDATE_GUARD_OK'
    & (Join-Path $target 'scripts\backup.ps1')
    Write-Host 'ISOLATED_BACKUP_OK'
    Write-Host 'ISOLATED_DEPLOYMENT_OK'
} finally {
    # Only stop services tracked in THIS disposable fixture. Never touch the
    # development project's or a customer's process records.
    foreach ($name in @('dev-processes.json','prod-processes.json')) {
        $record=Join-Path $target "workspace\recovery\$name"
        if (Test-Path -LiteralPath $record) {
            try { & (Join-Path $target 'scripts\stop.ps1') -Production:($name -eq 'prod-processes.json') }
            catch { Write-Warning "Fixture service needs manual inspection: $record" }
        }
    }
    Write-Host "FIXTURE_PRESERVED=$target"
}
