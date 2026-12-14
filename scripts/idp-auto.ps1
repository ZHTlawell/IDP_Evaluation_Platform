param(
  [Parameter(Mandatory=$true)][string]$Source,
  [ValidateSet('TEST','SAAS')][string]$Environment = 'TEST',
  [string]$Scene = '',
  [ValidateRange(1,10)][int]$BatchSize = 5
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run scripts/setup.ps1 first' }
$env:PYTHONPATH = Join-Path $root 'backend'
$args = @('-m','app.workers.quick_start_cli','--source',$Source,'--env',$Environment,'--batch-size',"$BatchSize")
if ($Scene) { $args += @('--scene',$Scene) }
Push-Location $root
try {
    & $python @args
    if ($LASTEXITCODE -ne 0) { throw "Automatic recognition ended with code $LASTEXITCODE" }
} finally {
    Pop-Location
}
