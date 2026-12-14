param([switch]$CheckNetwork)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
& py -3.13 --version
if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 required' }
$v = & node.exe --version
if ($LASTEXITCODE -ne 0 -or $v -notmatch '^v24\.') { throw 'Node.js 24 required' }
Write-Host $v
& npm.cmd --version
if ($LASTEXITCODE -ne 0) { throw 'npm unavailable' }
foreach ($f in @('backend/requirements.lock','frontend/package-lock.json')) {
    if (-not (Test-Path -LiteralPath (Join-Path $root $f))) { throw "Missing $f" }
}
if ($CheckNetwork) {
    foreach ($hostName in @('pypi.org','files.pythonhosted.org','registry.npmjs.org')) {
        $ok = Test-NetConnection -ComputerName $hostName -Port 443 -InformationLevel Quiet
        Write-Host "$hostName TCP443=$ok"
    }
}
Write-Host 'ENVIRONMENT_CHECK_OK (network results are informational)'
