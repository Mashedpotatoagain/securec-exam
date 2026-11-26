<#
.SYNOPSIS
  Start a local demonstration: backend with demonstration data, and one
  development worker.

.DESCRIPTION
  Starts two processes in new windows:
    - the backend on http://127.0.0.1:8000 (SQLite, demonstration mode);
    - an execution worker using the DEVELOPMENT RUNNER, which has NO ISOLATION.
      It runs C programs as your own user. Use it only with code you trust.

  Then start the clients yourself, each in its own terminal:
    npm run dev -w @securec/admin-web          (portal on http://localhost:5173)
    npm run build -w @securec/student-desktop
    npm run start -w @securec/student-desktop  (set $env:SECUREC_SERVER_URL first)

  Demonstration sign-ins are printed by the seeding step.

.PARAMETER Reset
  Wipe the local demonstration database first.

.EXAMPLE
  pwsh scripts/setup/start-dev.ps1 -Reset
#>
param([switch]$Reset)

$ErrorActionPreference = 'Stop'
$repo = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$python = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Run scripts/setup/setup-dev.ps1 first.' }

$env:SECUREC_ENV = 'development'
$env:SECUREC_DEMO_MODE = '1'
$env:SECUREC_AUTO_CREATE_SCHEMA = '1'
$env:SECUREC_ALLOWED_EMAIL_DOMAINS = ''
$env:SECUREC_DATABASE_URL = 'sqlite:///./.data/securec-dev.sqlite3'

Push-Location (Join-Path $repo 'services\backend')
try {
  if ($Reset) { & $python -m app.cli reset-demo --yes } else { & $python -m app.cli seed-demo }
} finally { Pop-Location }

Write-Host 'Starting the backend on http://127.0.0.1:8000'
Start-Process -FilePath $python -WorkingDirectory (Join-Path $repo 'services\backend') `
  -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000'

$env:SECUREC_SANDBOX = 'dev-unsafe'
$env:SECUREC_ALLOW_UNSAFE_DEV_RUNNER = '1'
$env:SECUREC_INTERNAL_API_URL = 'http://127.0.0.1:8000'
Write-Host 'Starting a development worker (NO ISOLATION: trusted code only)'
Start-Process -FilePath $python -WorkingDirectory (Join-Path $repo 'services\execution-worker') -ArgumentList '-m', 'worker'

Write-Host ''
Write-Host 'API documentation: http://127.0.0.1:8000/api/v1/docs'
Write-Host 'Portal:   npm run dev -w @securec/admin-web'
Write-Host 'Desktop:  $env:SECUREC_SERVER_URL = "http://127.0.0.1:8000"; npm run build -w @securec/student-desktop; npm run start -w @securec/student-desktop'
Write-Host 'Stop the two windows that opened to shut the demonstration down.'
