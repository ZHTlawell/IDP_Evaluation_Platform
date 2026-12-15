function Assert-FreePort([int]$Port) {
    $listener=[System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback,$Port)
    try { $listener.Start() } catch { throw "Port $Port occupied; stop existing service first" }
    finally { $listener.Stop() }
}
function Wait-LocalHttp($Process,[string]$Url,[string]$Log) {
    for ($i=0;$i -lt 60;$i++) {
        $Process.Refresh()
        if ($Process.HasExited) { throw "Service exited: $Url. Logs: $Log" }
        try {
            $reply=Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 1
            if ($reply.StatusCode -eq 200) { return }
        } catch {}
        Start-Sleep -Milliseconds 300
    }
    throw "Service readiness timeout: $Url. Logs: $Log"
}
function Get-LiveFlag([string]$Python) {
    $v=& $Python -c "from app.core.settings import get_platform_config; print('true' if get_platform_config()['security']['idp_api_enabled'] is True else 'false')"
    if ($LASTEXITCODE -ne 0 -or $v -notin @('true','false')) { throw 'Failed to load validated API worker configuration' }
    return ($v -eq 'true')
}
function Wait-WorkerHeartbeat($Process,[string]$Kind,[string]$Root,[string]$Log) {
    $module=if ($Kind -eq 'live') { 'app.workers.live_runner' } else { 'app.workers.runner' }
    $directory=Join-Path $Root 'workspace\recovery'
    for ($i=0;$i -lt 60;$i++) {
        $Process.Refresh()
        if ($Process.HasExited) { throw "Worker launcher $Kind exited. Logs: $Log" }
        # Windows venv python.exe can spawn a second python.exe. Verify the actual worker,
        # not just the launcher PID, and reject unrelated/stale heartbeat files.
        $children=@(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
            ($_.ProcessId -eq $Process.Id -or $_.ParentProcessId -eq $Process.Id) -and
            $_.Name -in @('python.exe','pythonw.exe') -and
            $_.CommandLine -like "*$Root*" -and $_.CommandLine -like "*-m $module*"
        })
        foreach ($child in $children) {
            $marker=Join-Path $directory "heartbeat-$Kind-$($child.ProcessId).json"
            if (-not (Test-Path -LiteralPath $marker -PathType Leaf)) { continue }
            try {
                $file=Get-Item -LiteralPath $marker
                if ($file.LastWriteTimeUtc -lt $child.CreationDate.ToUniversalTime()) { continue }
                $beat=Get-Content -Raw -Encoding UTF8 -LiteralPath $marker | ConvertFrom-Json
                $age=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - [double]$beat.timestamp
                if ($beat.pid -eq $child.ProcessId -and $beat.role -eq $Kind -and
                    $age -ge -2 -and $age -lt 60) { return }
            } catch {}
        }
        Start-Sleep -Milliseconds 300
    }
    throw "Worker $Kind heartbeat missing or stale. Logs: $Log"
}
