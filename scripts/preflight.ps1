param(
    [ValidateSet('Development','Production')][string]$Mode = 'Development'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Python .venv missing: run scripts/setup.ps1' }
$frontend = Join-Path $root 'frontend'
if ($Mode -eq 'Development' -and -not (Test-Path (Join-Path $frontend 'node_modules'))) {
    throw 'Frontend node_modules missing: run scripts/setup.ps1'
}
if ($Mode -eq 'Production' -and -not (Test-Path (Join-Path $frontend 'dist\index.html'))) {
    throw 'Frontend build missing: run npm.cmd run build under frontend'
}
$env:PYTHONPATH = Join-Path $root 'backend'
$check = "from app.core.settings import get_platform_config; from zoneinfo import ZoneInfo; c=get_platform_config(); s=c['security']; assert isinstance(s.get('customer_source_enabled'), bool), 'Customer source flag must be boolean'; assert not s['customer_source_enabled'] or (s.get('access_cutoff') == '21:00:00' and isinstance(s.get('customer_timezone'), str) and ZoneInfo(s['customer_timezone'])), 'Authorized customer source requires valid timezone and 21:00 cutoff'; print('CONFIG_POLICY_OK live_api=' + str(s.get('idp_api_enabled') is True) + ' customer_source=' + str(s['customer_source_enabled']))"
& $python -c $check
if ($LASTEXITCODE -ne 0) { throw 'Configuration unsafe or invalid' }
Write-Host "PREFLIGHT_OK ($Mode): local environment security configuration verified."
