$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $root 'workspace\recovery\prod-processes.json'
if (-not (Test-Path -LiteralPath $pidFile)) { Write-Host 'No tracked production processes'; exit 1 }
$parsed = Get-Content -Raw -Encoding UTF8 $pidFile | ConvertFrom-Json
$records = @($parsed)
$healthy = $records.Count -ge 2
$processes = @(Get-CimInstance Win32_Process -ErrorAction Stop)
foreach ($record in $records) {
    $proc = Get-Process -Id ([int]$record.pid) -ErrorAction SilentlyContinue
    $ok = $false
    if ($proc) {
        $expected = [datetime]::Parse([string]$record.started_at).ToUniversalTime()
        $ok = [math]::Abs(($proc.StartTime.ToUniversalTime() - $expected).TotalSeconds) -le 5
    }
    $role = if ($record.role) { $record.role } else { 'Legacy process' }
    Write-Host "$role PID=$($record.pid) alive=$ok"
    if (-not $ok) { $healthy = $false }
    if ($ok -and $role -in @('Worker','LIVE Worker')) {
        $kind = if ($role -eq 'Worker') { 'worker' } else { 'live' }
        $module = if ($kind -eq 'live') { 'app.workers.live_runner' } else { 'app.workers.runner' }
        $candidates = @($processes | Where-Object {
            ($_.ProcessId -eq $record.pid -or $_.ParentProcessId -eq $record.pid) -and
            $_.Name -in @('python.exe','pythonw.exe') -and $_.CommandLine -like "*$root*" -and
            $_.CommandLine -like "*-m $module*"
        })
        $markers = @($candidates | ForEach-Object {
            $candidate = $_
            $path = Join-Path (Split-Path -Parent $pidFile) "heartbeat-$kind-$($candidate.ProcessId).json"
            if (Test-Path -LiteralPath $path -PathType Leaf) {
                $item = Get-Item -LiteralPath $path
                if ($item.LastWriteTimeUtc -ge $candidate.CreationDate.ToUniversalTime()) {
                    [pscustomobject]@{Path=$path; PID=$candidate.ProcessId; Updated=$item.LastWriteTimeUtc}
                }
            }
        } | Sort-Object Updated -Descending)
        $marker = if ($markers.Count) { $markers[0].Path } else { $null }
        try {
            if (-not $marker) { throw "No matching heartbeat" }
            $beat = Get-Content -Raw -Encoding UTF8 -LiteralPath $marker | ConvertFrom-Json
            $age = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - [double]$beat.timestamp
            $limit = if ($kind -eq 'live') { 300 } else { 60 }
            $fresh = $beat.pid -eq $markers[0].PID -and $beat.role -eq $kind -and $age -ge -2 -and $age -le $limit
            Write-Host "$role progress=$($beat.state) age=$([math]::Round($age))s fresh=$fresh"
            if (-not $fresh) { $healthy = $false }
        } catch { Write-Warning "$role heartbeat missing or unreadable"; $healthy = $false }
    } elseif ($role -eq 'Legacy process') { $healthy = $false }
}
try {
    $port = if ($records.Count -and $records[0].port) { [int]$records[0].port } else { 8000 }
    $reply = Invoke-WebRequest -Uri "http://127.0.0.1:$port/api/v1/health" -TimeoutSec 3 -UseBasicParsing
    if ($reply.StatusCode -ne 200) { $healthy = $false }
    Write-Host "API HTTP=$($reply.StatusCode)"
} catch { Write-Warning 'API health endpoint unavailable'; $healthy = $false }
if (-not $healthy) { exit 1 }
Write-Host 'PROCESS_HEALTH_OK (scheduler progress within threshold)'
exit 0
