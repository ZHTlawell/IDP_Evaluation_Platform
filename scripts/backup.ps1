param([string]$Verify = '', [string]$RestoreTo = '')
# Offline closed-workspace backup; stop API/worker before invoking.
$ErrorActionPreference = "Stop"
if ($RestoreTo -and -not $Verify) { throw '-RestoreTo requires -Verify' }
if ($Verify -and -not (Test-Path -LiteralPath $Verify -PathType Container)) {
    throw 'Snapshot folder does not exist'
}
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Run scripts/setup.ps1 first" }
Push-Location (Join-Path $root "backend")
try {
    $arguments = @('-m', 'app.core.backup')
    if ($Verify) {
        $arguments += @('--verify', $Verify)
        if ($RestoreTo) { $arguments += @('--restore-to', $RestoreTo) }
    } else {
        $pidFile = Join-Path $root 'workspace\recovery\prod-processes.json'
        $devFile = Join-Path $root 'workspace\recovery\dev-processes.json'
        foreach ($recordFile in @($pidFile, $devFile)) {
            if (Test-Path -LiteralPath $recordFile) {
                throw "Stop C API/worker first: process record exists at $recordFile"
            }
        }
    }
    & $python @arguments
    if ($LASTEXITCODE -ne 0) { throw "Workspace snapshot operation failed" }
} finally { Pop-Location }
