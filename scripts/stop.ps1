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
# Classify every recorded PID before stopping anything. A reused PID must
# never be terminated; missing PIDs are harmless stale records.
$pending = @()
$reused = @()
foreach ($record in @($records)) {
    $processId = [int]$record.pid
    $process = Get-Process -Id $processId -ErrorAction SilentlyContinue
    if (-not $process) {
        Write-Host "Tracked PID $processId already exited; removing stale record."
        continue
    }
    try {
        $actual = $process.StartTime.ToUniversalTime()
        $expected = [datetime]::Parse([string]$record.started_at).ToUniversalTime()
        if ([math]::Abs(($actual - $expected).TotalSeconds) -gt 5) {
            Write-Warning "PID $processId identity mismatch; will not terminate unrelated process."
            $reused += $record
            continue
        }
    } catch {
        Write-Warning "Cannot verify identity of PID $processId; record retained."
        $reused += $record
        continue
    }
    $pending += $record
}

$failed = @()
foreach ($record in $pending) {
    $processId = [int]$record.pid
    try {
        # Recheck immediately before termination to avoid killing a reused PID.
        $process = Get-Process -Id $processId -ErrorAction SilentlyContinue
        if (-not $process) { continue }
        $expected = [datetime]::Parse([string]$record.started_at).ToUniversalTime()
        if ([math]::Abs(($process.StartTime.ToUniversalTime() - $expected).TotalSeconds) -gt 5) {
            Write-Warning "PID $processId identity changed before stop; skipping."
            $reused += $record
            continue
        }
        & taskkill.exe /PID $processId /T /F 2>$null | Out-Null
        $exitCode = $LASTEXITCODE
        # taskkill may return before Windows finishes reaping the process.
        # Give it a bounded grace period, then compare the original identity.
        $stillRunning = $null
        for ($attempt = 0; $attempt -lt 20; $attempt++) {
            $stillRunning = Get-Process -Id $processId -ErrorAction SilentlyContinue
            if (-not $stillRunning) { break }
            try {
                if ([math]::Abs(($stillRunning.StartTime.ToUniversalTime() - $expected).TotalSeconds) -gt 5) {
                    $stillRunning = $null
                    break
                }
            } catch { break }
            Start-Sleep -Milliseconds 100
        }
        if ($stillRunning) {
            $failed += $record
            Write-Warning "Stop failed for PID $processId (exit code $exitCode); record retained."
        } else {
            Write-Host "Tracked PID $processId stopped."
        }
    } catch {
        $failed += $record
        Write-Warning "Could not stop PID $processId; record retained: $($_.Exception.Message)"
    }
}

$remaining = @($reused) + @($failed)
if ($remaining.Count -gt 0) {
    # Retain only entries that require further investigation or retry.
    ConvertTo-Json -InputObject @($remaining) -Depth 6 |
        Set-Content -LiteralPath $pidFile -Encoding UTF8
    throw "$($remaining.Count) tracked process record(s) require manual reconciliation or retry."
}
Remove-Item -LiteralPath $pidFile -ErrorAction Stop
Write-Host "Tracked C platform processes stopped; stale records cleared."
} finally { if ($serviceLock) { $serviceLock.Dispose() } }
