param([switch]$DryRun,[switch]$Offline,[string]$Wheelhouse='',[string]$NpmCache='', [switch]$NoFetch)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'refresh-path.ps1')
. (Join-Path $PSScriptRoot 'service-lock.ps1')
$lock=Enter-ServiceLock $root
try {
    $git=(Get-Command git.exe -ErrorAction Stop).Source
    $db=Join-Path $root 'workspace\database\platform.db'
    if (-not (Test-Path -LiteralPath $db)) { throw 'No existing database. Use install.bat for fresh installation.' }
    foreach ($name in @('dev-processes.json','prod-processes.json')) {
        if (Test-Path -LiteralPath (Join-Path $root "workspace\recovery\$name")) { throw "Stop and reconcile services before update ($name)" }
    }
    $running=@(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -like "*$root*" -and
        $_.CommandLine -match 'app\.workers\.(live_runner|runner)|uvicorn.*app\.main:app'
    })
    if ($running.Count) { throw 'Untracked project service detected; update blocked' }
    Push-Location $root
    try {
        $dirty=@(& $git status --porcelain --untracked-files=normal)
        if ($LASTEXITCODE -ne 0) { throw 'Git status failed' }
        if ($dirty.Count) { throw 'Uncommitted files detected. Preserve local changes and resolve before update.' }
        $branch=(& $git branch --show-current).Trim()
        if ($branch -ne 'main') { throw 'Update only supports tracked main branch' }
        $remote=(& $git remote get-url origin).Trim()
        if ($LASTEXITCODE -ne 0 -or $remote -notmatch '^https://github\.com/[^/]+/IDP_Evaluation_Platform\.git$') {
            throw 'Origin repository does not match expected C platform repository'
        }
        $old=(& $git rev-parse HEAD).Trim()
        if ($LASTEXITCODE -ne 0) { throw 'Cannot determine current revision' }
        Write-Host "UPDATE_PRECHECK_OK old=$old branch=$branch"
        if ($DryRun) { Write-Host 'UPDATE_DRY_RUN_OK: no backup, downloads, dependency changes or migrations'; return }
        if ($Offline -and -not $NoFetch) { throw 'Offline update requires -NoFetch with a pre-fetched local origin/main' }
        if (-not $NoFetch) {
            & $git fetch --prune origin main
            if ($LASTEXITCODE -ne 0) { throw 'Git fetch failed; repository unchanged' }
        }
        $target=(& $git rev-parse 'refs/remotes/origin/main').Trim()
        if ($LASTEXITCODE -ne 0) { throw 'origin/main not found' }
        & $git merge-base --is-ancestor $old $target
        if ($LASTEXITCODE -ne 0) { throw 'Update not fast-forward; manual review required' }
        if ($target -eq $old) {
            Write-Host 'Code already current; dependency repair and database health will still be checked.'
        }
        Write-Host 'Backing up local workspace before any code, dependency or database changes'
        & (Join-Path $PSScriptRoot 'backup.ps1')
        if ($LASTEXITCODE -ne 0) { throw 'Backup failed, update cancelled' }
        if ($target -ne $old) {
            & $git merge --ff-only $target
            if ($LASTEXITCODE -ne 0) { throw 'Fast-forward failed; inspect git state' }
        }
        & (Join-Path $PSScriptRoot 'dependency-repair.ps1') -Offline:$Offline -Wheelhouse $Wheelhouse -NpmCache $NpmCache
        if ($LASTEXITCODE -ne 0) { throw 'Dependencies failed after code update; restore previous version manually using backup procedures' }
        & (Join-Path $PSScriptRoot 'preflight.ps1') -Mode Production
        $python=Join-Path $root '.venv\Scripts\python.exe'
        Push-Location (Join-Path $root 'backend')
        try {
            & $python -m alembic upgrade head
            if ($LASTEXITCODE -ne 0) { throw 'Database migration failed; stop, inspect backup and reconcile before retrying' }
        } finally { Pop-Location }
        Write-Host "UPDATE_OK old=$old current=$((& $git rev-parse HEAD).Trim()); start services after reviewing local config"
    } finally { Pop-Location }
} finally { $lock.Dispose() }
