param([switch]$Install)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'refresh-path.ps1')
$missing=@()
$py=Get-Command py.exe -ErrorAction SilentlyContinue
if (-not $py) { $missing+='Python.Python.3.13' }
else {
    $v=$null
    try { $v=& $py.Source -3.13 --version 2>$null } catch {}
    if ($LASTEXITCODE -ne 0 -or ($v -join ' ') -notmatch '^Python 3\.13\.') { $missing+='Python.Python.3.13' }
}
$node=Get-Command node.exe -ErrorAction SilentlyContinue
if (-not $node) { $missing+='OpenJS.NodeJS.24' }
else {
    $v=& $node.Source --version
    if ($LASTEXITCODE -ne 0 -or $v -notmatch '^v24\.') { $missing+='OpenJS.NodeJS.24' }
}
if (-not $missing.Count) { Write-Host 'PREREQUISITES_OK: Python 3.13 and Node.js 24 present'; return }
if (-not $Install) {
    Write-Host ('Missing packages: ' + ($missing -join ', '))
    throw 'Installation is opt-in. Invoke -Install only after confirming company policy and licensing.'
}
$winget=Get-Command winget.exe -ErrorAction SilentlyContinue
if (-not $winget) { throw 'winget unavailable; install runtime tools manually according to IT policy.' }
foreach ($id in $missing) {
    Write-Host "Installing $id for the current Windows user"
    & $winget.Source install --id $id -e --scope user --accept-source-agreements --accept-package-agreements --disable-interactivity
    if ($LASTEXITCODE -ne 0) { throw "winget installation failed: $id; inspect the console output" }
}
. (Join-Path $PSScriptRoot 'refresh-path.ps1')
& (Join-Path $PSScriptRoot 'check-environment.ps1')
if ($LASTEXITCODE -ne 0) { throw 'Installed tools are not yet visible; restart terminal and retry check' }
Write-Host 'PREREQUISITES_INSTALLED'
