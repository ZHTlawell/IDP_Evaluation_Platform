$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$folders = @(
'frontend/src/components/ImageViewer','frontend/src/components/BillTabs','frontend/src/components/FieldEditor','frontend/src/components/TableEditor','frontend/src/components/StatusTag','frontend/src/components/TaskProgress',
'frontend/src/views/dashboard','frontend/src/views/recognition','frontend/src/views/annotation','frontend/src/views/evaluation','frontend/src/views/reports','frontend/src/views/exceptions','frontend/src/views/settings',
'backend/app/api/v1','backend/app/core','backend/app/models','backend/app/schemas','backend/app/repositories','backend/app/integrations/idp',
'backend/app/modules/data_source','backend/app/modules/recognition','backend/app/modules/bill','backend/app/modules/annotation','backend/app/modules/evaluation','backend/app/modules/report','backend/app/modules/exception',
'backend/app/workers','backend/app/templates/reports','backend/migrations/versions','config','workspace/database','workspace/staging','workspace/datasets','workspace/reports','workspace/logs','workspace/recovery','tests/unit','tests/integration','tests/api','tests/e2e','tests/fixtures','scripts'
)
foreach ($folder in $folders) {
  $path = Join-Path $root $folder
  [System.IO.Directory]::CreateDirectory($path) | Out-Null
}
Write-Output ('CreatedOrVerified=' + $folders.Count)
