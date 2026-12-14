param([switch]$Production)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'service-lock.ps1')
$serviceLock = $null
if ($Production) { $serviceLock = Enter-ServiceLock $root }
try {
$pidName = if ($Production) { 'prod-processes.json' } else { 'dev-processes.json' }
$pidFile = Join-Path $root ("workspace\recovery\" + $pidName)
if (-not (Test-Path $pidFile)) { Write-Host "No tracked processes."; exit 0 }
$records = Get-Content -Raw -Encoding UTF8 $pidFile | ConvertFrom-Json
if ($Production) {
    foreach ($record in $records) {
        $candidate = Get-Process -Id ([int]$record.pid) -ErrorAction SilentlyContinue
        if (-not $candidate) { throw "Missing tracked PID $($record.pid); manual reconciliation required" }
        $expected = [datetime]::Parse([string]$record.started_at).ToUniversalTime()
        if ([math]::Abs(($candidate.StartTime.ToUniversalTime() - $expected).TotalSeconds) -gt 5) { throw "PID identity mismatch; manual reconciliation required" }
    }
}
foreach ($record in $records) {
    $processId = [int]$record.pid
    $process = Get-Process -Id $processId -ErrorAction SilentlyContinue
    if (-not $process) { if ($Production) { throw "Missing tracked PID $processId; manual reconciliation required" }; continue }
    $actual = $process.StartTime.ToUniversalTime()
    $expected = [datetime]::Parse([string]$record.started_at).ToUniversalTime()
    if ([math]::Abs(($actual - $expected).TotalSeconds) -gt 5) {
        if ($Production) { throw "PID $processId identity mismatch; manual reconciliation required" }
        Write-Warning "PID $processId was reused, skipping."
        continue
    }
    & taskkill.exe /PID $processId /T /F | Out-Null
    if ($LASTEXITCODE -ne 0 -and (Get-Process -Id $processId -ErrorAction SilentlyContinue)) { throw "Stop failed for PID $processId; process record retained" }
}
Remove-Item -LiteralPath $pidFile
Write-Host "Tracked C platform processes stopped."
} finally { if ($serviceLock) { $serviceLock.Dispose() } }
