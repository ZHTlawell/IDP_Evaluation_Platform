$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$original = Join-Path $PSScriptRoot 'stop.ps1'
$tokens = $null
$parseErrors = $null
[System.Management.Automation.Language.Parser]::ParseFile($original,[ref]$tokens,[ref]$parseErrors) | Out-Null
if ($parseErrors.Count -gt 0) { throw "SYNTAX_FAILED: $($parseErrors -join '; ')" }
Write-Host 'SYNTAX_OK'

# Use a temporary copy of stop.ps1 with its own service-lock and isolated
# recovery directory. Never touch real processes or recovery records.
$tmp = Join-Path $env:TEMP ('idp-stop-smoke-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path (Join-Path $tmp 'scripts') -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $tmp 'workspace\recovery') -Force | Out-Null
Copy-Item $original (Join-Path $tmp 'scripts\stop.ps1')
Copy-Item (Join-Path $PSScriptRoot 'service-lock.ps1') (Join-Path $tmp 'scripts\service-lock.ps1')
$pidFile = Join-Path $tmp 'workspace\recovery\prod-processes.json'
try {
    $fake = @(
        @{pid=2147483646;started_at='2026-12-15T00:00:00Z';role='API'},
        @{pid=2147483645;started_at='2026-12-15T00:00:00Z';role='Worker'}
    )
    ConvertTo-Json -InputObject $fake -Depth 4 | Set-Content -Path $pidFile -Encoding UTF8
    & (Join-Path $tmp 'scripts\stop.ps1') -Production
    if (Test-Path $pidFile) { throw 'STALE_RECORD_FAILED' }
    Write-Host 'STALE_RECORD_OK'
    & (Join-Path $tmp 'scripts\stop.ps1') -Production
    Write-Host 'REPEAT_STOP_OK'
    $self = Get-Process -Id $PID
    $mismatch = @(
        @{pid=$PID;started_at='2000-01-01T00:00:00Z';role='Other'},
        @{pid=2147483646;started_at='2026-12-15T00:00:00Z';role='Missing'}
    )
    ConvertTo-Json -InputObject $mismatch -Depth 4 | Set-Content -Path $pidFile -Encoding UTF8
    $caught = $false
    try { & (Join-Path $tmp 'scripts\stop.ps1') -Production } catch { $caught = $true }
    if (-not $caught) { throw 'REUSED_PID_SHOULD_FAIL' }
    $remains = @(Get-Content -Raw $pidFile | ConvertFrom-Json)
    if ($remains.Count -ne 1 -or [int]$remains[0].pid -ne $PID) { throw 'REUSED_PID_RECORD_FAILED' }
    if (-not (Get-Process -Id $PID -ErrorAction SilentlyContinue)) { throw 'REUSED_PID_KILLED' }
    Write-Host 'REUSED_PID_SAFE_OK'

    # Start a disposable process unrelated to the project, and verify a
    # mixture of missing and live records stops the live one safely.
    $disposable = Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-Command','Start-Sleep -Seconds 120') -PassThru -WindowStyle Hidden
    try {
        Start-Sleep -Milliseconds 250
        $disposable.Refresh()
        if ($disposable.HasExited) { throw 'DISPOSABLE_PROCESS_NOT_RUNNING' }
        $mixed = @(
            @{pid=2147483646;started_at='2026-12-15T00:00:00Z';role='Missing'},
            @{pid=$disposable.Id;started_at=$disposable.StartTime.ToUniversalTime().ToString('o');role='Disposable'}
        )
        ConvertTo-Json -InputObject $mixed -Depth 4 | Set-Content -Path $pidFile -Encoding UTF8
        & (Join-Path $tmp 'scripts\stop.ps1') -Production
        Start-Sleep -Milliseconds 150
        if (Get-Process -Id $disposable.Id -ErrorAction SilentlyContinue) { throw 'MIXED_STOP_PROCESS_LEFT_RUNNING' }
        if (Test-Path $pidFile) { throw 'MIXED_STOP_RECORD_LEFT_BEHIND' }
        Write-Host 'PARTIAL_EXIT_STOP_OK'
    } finally {
        $disposable.Refresh()
        if (-not $disposable.HasExited) { Stop-Process -Id $disposable.Id -Force -ErrorAction SilentlyContinue }
    }

    # Inject a taskkill failure only in the isolated test copy. The real stop
    # script and actual running project services must remain untouched.
    $testCopy = Join-Path $tmp 'scripts\stop.ps1'
    $originalContent = Get-Content -Raw -Encoding UTF8 $original
    $patchedContent = $originalContent.Replace('& taskkill.exe /PID $processId /T /F 2>$null | Out-Null', '$global:LASTEXITCODE = 5; $null | Out-Null')
    if ($patchedContent -eq $originalContent) { throw 'FAILURE_INJECTION_NOT_APPLIED' }
    [System.IO.File]::WriteAllText($testCopy,$patchedContent,[System.Text.UTF8Encoding]::new($false))
    $protected = Get-Process -Id $PID
    $record = @(@{pid=$PID;started_at=$protected.StartTime.ToUniversalTime().ToString('o');role='Protected'})
    ConvertTo-Json -InputObject $record -Depth 4 | Set-Content -Path $pidFile -Encoding UTF8
    $caughtStopFailure = $false
    try { & $testCopy -Production } catch { $caughtStopFailure = $true }
    if (-not $caughtStopFailure) { throw 'STOP_FAILURE_NOT_REPORTED' }
    if (-not (Test-Path $pidFile)) { throw 'STOP_FAILURE_RECORD_REMOVED' }
    $remaining = @(Get-Content -Raw $pidFile | ConvertFrom-Json)
    if ($remaining.Count -ne 1 -or [int]$remaining[0].pid -ne $PID) { throw 'STOP_FAILURE_RECORD_INVALID' }
    Write-Host 'STOP_FAILURE_RECORD_RETAINED_OK'
} finally {
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
