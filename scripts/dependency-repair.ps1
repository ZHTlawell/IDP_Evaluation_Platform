param([switch]$Offline,[string]$Wheelhouse='', [string]$NpmCache='', [switch]$SkipBuild)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'refresh-path.ps1')
& (Join-Path $PSScriptRoot 'check-environment.ps1')
$venv=Join-Path $root '.venv'
$python=Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    $launcher=(Get-Command py.exe -ErrorAction Stop).Source
    & $launcher -3.13 -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 venv creation failed' }
}
& $python -c "import sys; assert sys.version_info[:2] == (3,13), 'Python 3.13 required'"
if ($LASTEXITCODE -ne 0) { throw 'Existing virtual environment is not Python 3.13; do not overwrite it' }
$argsPip=@('-m','pip','install','-r',(Join-Path $root 'backend\requirements.lock'))
$argsNpm=@('ci','--no-audit','--no-fund')
if ($Offline) {
    if (-not $Wheelhouse -or -not (Test-Path -LiteralPath $Wheelhouse -PathType Container)) { throw 'Valid offline wheelhouse required' }
    if (-not $NpmCache -or -not (Test-Path -LiteralPath $NpmCache -PathType Container)) { throw 'Valid offline npm cache required' }
    $Wheelhouse=(Resolve-Path -LiteralPath $Wheelhouse).Path
    $NpmCache=(Resolve-Path -LiteralPath $NpmCache).Path
    $argsPip+=@('--no-index','--find-links',$Wheelhouse)
    $argsNpm+=@('--offline','--cache',$NpmCache)
}
& $python @argsPip
if ($LASTEXITCODE -ne 0) { throw 'Python locked dependency installation failed' }
& $python -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Python dependency consistency check failed' }
Push-Location (Join-Path $root 'frontend')
try {
    $npm=(Get-Command npm.cmd -ErrorAction Stop).Source
    & $npm @argsNpm
    if ($LASTEXITCODE -ne 0) { throw 'npm ci failed; package-lock.json remains unchanged' }
    if (-not $SkipBuild) {
        & $npm run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed' }
    }
} finally { Pop-Location }
Write-Host 'DEPENDENCIES_OK: Python lock, npm lock and frontend build verified'
