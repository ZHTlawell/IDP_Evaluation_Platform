param([switch]$Offline,[string]$Wheelhouse='',[string]$NpmCache='', [switch]$InstallTools)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'refresh-path.ps1')
if ($Offline -and $InstallTools) { throw 'Offline tool installation is not supported; preinstall approved runtimes.' }
if ($InstallTools) { & (Join-Path $PSScriptRoot 'install-prerequisites.ps1') -Install }
& (Join-Path $PSScriptRoot 'check-environment.ps1')
$db=Join-Path $root 'workspace\database\platform.db'
if (Test-Path -LiteralPath $db) {
    throw 'Existing database: initial install refused. Stop services; use repair.bat for dependencies or update.bat for approved migrations.'
}
foreach ($name in @('prod-processes.json','dev-processes.json')) {
    if (Test-Path (Join-Path $root "workspace\recovery\$name")) { throw 'Service record exists; initial install refused' }
}
$config=Join-Path $root 'config\platform.yaml'
if (-not (Test-Path -LiteralPath $config)) {
    Copy-Item -LiteralPath (Join-Path $root 'config\platform.example.yaml') -Destination $config -ErrorAction Stop
}
& (Join-Path $PSScriptRoot 'dependency-repair.ps1') -Offline:$Offline -Wheelhouse $Wheelhouse -NpmCache $NpmCache
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
& (Join-Path $PSScriptRoot 'preflight.ps1') -Mode Production
$python=Join-Path $root '.venv\Scripts\python.exe'
Push-Location (Join-Path $root 'backend')
try {
    & $python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw 'Database initialization failed' }
} finally { Pop-Location }
Write-Host 'SETUP_OK: Python packages, npm packages, build and new SQLite initialized'
Write-Host 'Default local config disables customer X source and external IDP API; review only after authorization.'
