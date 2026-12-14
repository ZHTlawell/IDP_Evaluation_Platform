function Enter-ServiceLock {
    param([string]$Root)
    $directory = Join-Path $Root 'workspace\recovery'
    New-Item -ItemType Directory -Path $directory -Force | Out-Null
    try {
        return [System.IO.File]::Open((Join-Path $directory 'production.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    } catch { throw 'Production service management is busy or lock is inaccessible' }
}
