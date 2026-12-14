param([int]$RetentionDays = 30)
$ErrorActionPreference = 'Stop'
if ($RetentionDays -lt 1) { throw 'RetentionDays must be positive' }
$root = Split-Path -Parent $PSScriptRoot
$logRoot = Join-Path $root 'workspace\logs'
if (-not (Test-Path -LiteralPath $logRoot)) { Write-Host 'No logs'; exit 0 }
$cutoff = (Get-Date).AddDays(-$RetentionDays)
$dirs = @(Get-ChildItem -LiteralPath $logRoot -Directory | Where-Object {
    $_.Name -match '^[0-9]{8}-[0-9]{6}-[0-9]{3}$' -and
    -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)
})
foreach ($dir in $dirs) {
    $files = @(Get-ChildItem -LiteralPath $dir.FullName -File -Filter '*.log' | Where-Object {
        -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)
    })
    $size = ($files | Measure-Object Length -Sum).Sum
    $recent = @($files | Where-Object { $_.LastWriteTime -ge $cutoff }).Count
    [pscustomobject]@{Directory=$dir.Name; MB=[math]::Round($size/1MB,2); ReviewForArchive=($dir.LastWriteTime -lt $cutoff -and $recent -eq 0)}
}
Write-Host 'Read-only inventory; no logs deleted.'
