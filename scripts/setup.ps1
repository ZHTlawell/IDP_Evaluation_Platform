param([switch]$Offline, [string]$Wheelhouse = '', [string]$NpmCache = '')
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
# Initial installation only; upgrades require a separate stopped-service workflow.
& (Join-Path $PSScriptRoot 'check-environment.ps1')
if (Test-Path (Join-Path $root 'workspace\database\platform.db')) { throw 'Existing database detected. Initial install refused; use the upgrade workflow after backup.' }
$config = Join-Path $root "config\platform.yaml"
$template = Join-Path $root "config\platform.example.yaml"
if (-not (Test-Path $config)) {
    Copy-Item -LiteralPath $template -Destination $config -ErrorAction Stop
}
$venv = Join-Path $root ".venv"
$python = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $python)) {
    & py -3.13 -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Python virtual environment creation failed" }
}
& $python -c "import sys; assert sys.version_info[:2] == (3,13), 'Python 3.13 required'"
if ($LASTEXITCODE -ne 0) { throw "Python 3.13 required" }
$nodeVersion = & node.exe --version
if ($LASTEXITCODE -ne 0 -or $nodeVersion -notmatch '^v24\.') { throw "Node.js 24 required" }
$requirements = Join-Path $root "backend\requirements.lock"
if (-not (Test-Path $requirements)) { throw "Missing requirements.lock" }
$pipArgs = @('-m','pip','install','-r',$requirements)
if ($Offline) {
    if (-not $Wheelhouse -or -not (Test-Path -LiteralPath $Wheelhouse -PathType Container)) { throw "Offline wheelhouse required" }
    if (-not $NpmCache -or -not (Test-Path -LiteralPath $NpmCache -PathType Container)) { throw "Offline npm cache required" }
    $Wheelhouse = (Resolve-Path -LiteralPath $Wheelhouse).Path
    $NpmCache = (Resolve-Path -LiteralPath $NpmCache).Path
    $pipArgs += @('--no-index','--find-links',$Wheelhouse)
}
& $python @pipArgs
if ($LASTEXITCODE -ne 0) { throw "Python dependencies failed" }
Push-Location (Join-Path $root "frontend")
try {
    if (-not (Test-Path "package-lock.json")) { throw "Missing package-lock.json" }
    $npmArgs = @('ci','--no-audit','--no-fund')
    if ($Offline) { $npmArgs += @('--offline','--cache',$NpmCache) }
    & npm.cmd @npmArgs
    if ($LASTEXITCODE -ne 0) { throw "npm dependency installation failed" }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
} finally { Pop-Location }
& $python -m pip check
if ($LASTEXITCODE -ne 0) { throw "Python dependency consistency check failed" }
& (Join-Path $PSScriptRoot 'preflight.ps1') -Mode Production
Push-Location (Join-Path $root "backend")
try {
    & $python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "Database migration failed" }
} finally { Pop-Location }
Write-Host "SETUP_OK — Python venv, npm packages, frontend build, SQLite migration complete."
Write-Host "Review local config/platform.yaml before enabling external operations."
