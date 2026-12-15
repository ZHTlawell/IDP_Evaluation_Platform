param([switch]$CheckNetwork, [switch]$AllowMissing)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'refresh-path.ps1')
$missing=@()
$py=Get-Command py.exe -ErrorAction SilentlyContinue
if (-not $py) { $missing+='Python launcher (py.exe)' }
else {
    $version=$null
    try { $version= & $py.Source -3.13 --version 2>$null } catch {}
    if ($LASTEXITCODE -ne 0 -or ($version -join ' ') -notmatch '^Python 3\.13\.') { $missing+='Python 3.13' }
    else { Write-Host "PYTHON_OK $version" }
}
$node=Get-Command node.exe -ErrorAction SilentlyContinue
if (-not $node) { $missing+='Node.js 24' }
else {
    $v= & $node.Source --version
    if ($LASTEXITCODE -ne 0 -or $v -notmatch '^v24\.') { $missing+='Node.js 24' }
    else { Write-Host "NODE_OK $v" }
}
$npm=Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $npm) { $missing+='npm.cmd' }
else {
    $v= & $npm.Source --version
    if ($LASTEXITCODE -ne 0) { $missing+='npm.cmd' }
    else { Write-Host "NPM_OK $v" }
}
foreach ($f in @('backend/requirements.lock','frontend/package-lock.json')) {
    if (-not (Test-Path -LiteralPath (Join-Path $root $f) -PathType Leaf)) { throw "Missing dependency lock: $f" }
}
if ($CheckNetwork) {
    foreach ($hostName in @('pypi.org','files.pythonhosted.org','registry.npmjs.org')) {
        $ok=Test-NetConnection -ComputerName $hostName -Port 443 -InformationLevel Quiet
        Write-Host "$hostName TCP443=$ok"
    }
}
if ($missing.Count) {
    Write-Warning ("Missing tools: " + ($missing -join ', '))
    Write-Host 'Use scripts/install-prerequisites.ps1 -Install (user scope, with operator approval), or install them manually.'
    if (-not $AllowMissing) { throw 'ENVIRONMENT_CHECK_FAILED: missing runtime tools' }
    return
}
Write-Host 'ENVIRONMENT_CHECK_OK'
