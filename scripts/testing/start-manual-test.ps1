<#
.SYNOPSIS
  Start what a hands-on trial of the student application needs on this machine:
  the server with the demonstration examination, one development worker, and the
  staff portal.

.DESCRIPTION
  Opens three windows:
    - the server on http://127.0.0.1:8000 (SQLite, demonstration mode), on its own
      database file services\backend\.data\securec-manual.sqlite3, so the
      development database is not touched;
    - an execution worker using the DEVELOPMENT RUNNER, which has NO ISOLATION: it
      compiles and runs C programs as your own user. Type only your own programs;
    - the staff portal on http://127.0.0.1:5173.

  Nothing is installed and nothing outside the repository is changed. Close the
  three windows to stop everything.

  Then start the student application yourself (see docs/MANUAL_PLATFORM_TESTS.md,
  sections 3.5 to 3.7, and the summary this script prints).

.PARAMETER Reset
  Delete everything in the manual-test database and create the demonstration
  examination afresh. Needed after an examination has ended, and before a second
  sitting. Close the server window first.

.EXAMPLE
  pwsh scripts/testing/start-manual-test.ps1 -Reset
#>
param([switch]$Reset)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$python = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Run scripts/setup/setup-dev.ps1 first.' }

foreach ($port in 8000, 5173) {
  if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
    throw "Something is already listening on port $port. Close the earlier windows of this script (or whatever uses the port) and run it again."
  }
}

$env:SECUREC_ENV = 'development'
$env:SECUREC_DEMO_MODE = '1'
$env:SECUREC_AUTO_CREATE_SCHEMA = '1'
$env:SECUREC_ALLOWED_EMAIL_DOMAINS = ''
$env:SECUREC_DATABASE_URL = 'sqlite:///./.data/securec-manual.sqlite3'

$backend = Join-Path $repo 'services\backend'
New-Item -ItemType Directory -Force (Join-Path $backend '.data') | Out-Null
Push-Location $backend
try {
  if ($Reset) { & $python -m app.cli reset-demo --yes } else { & $python -m app.cli seed-demo }
  if ($LASTEXITCODE -ne 0) {
    throw 'Preparing the demonstration data failed; see the message above. If the application has been updated since this database was created, run this script again with -Reset.'
  }
} finally { Pop-Location }

Write-Host ''
Write-Host 'Starting the server on http://127.0.0.1:8000 (window 1)'
Start-Process -FilePath $python -WorkingDirectory $backend `
  -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000'

$env:SECUREC_SANDBOX = 'dev-unsafe'
$env:SECUREC_ALLOW_UNSAFE_DEV_RUNNER = '1'
$env:SECUREC_INTERNAL_API_URL = 'http://127.0.0.1:8000'
Write-Host 'Starting a development worker (window 2). NO ISOLATION: your own test programs only'
Start-Process -FilePath $python -WorkingDirectory (Join-Path $repo 'services\execution-worker') -ArgumentList '-m', 'worker'

Write-Host 'Starting the staff portal on http://127.0.0.1:5173 (window 3)'
# The shell this script was started from may not have Node.js on its PATH (a terminal opened
# before Node.js was installed, for instance), and the new window inherits that PATH.
$npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
if (-not $npm) {
  $npm = @("$env:ProgramFiles\nodejs\npm.cmd", "$env:LOCALAPPDATA\Programs\nodejs\npm.cmd") | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $npm) { throw 'Node.js (npm) was not found. Install Node.js 24, open a new terminal and run this script again; the server and worker windows that opened can stay.' }
$env:Path = "$(Split-Path $npm);$env:Path"
Start-Process -FilePath 'pwsh' -WorkingDirectory $repo -ArgumentList '-NoExit', '-Command', "& '$npm' run dev -w @securec/admin-web"

$client = Join-Path $repo 'apps\student-desktop\release\win-unpacked\SecureC Exam.exe'
Write-Host ''
Write-Host 'Staff portal     http://127.0.0.1:5173/signin'
Write-Host '  instructor     instructor@college.edu   / Demo-Password-2026!   (Setup tab: Start)'
Write-Host '  invigilator    invigilator1@college.edu / Demo-Password-2026!   (Monitor tab; use a private window)'
Write-Host ''
Write-Host 'Student application, without installing it:'
Write-Host "  & `"$client`""
Write-Host '  Examination server   http://127.0.0.1:8000'
Write-Host '  Student              CS001, examination credential DEMO-CS001 (CS001 to CS020 exist)'
Write-Host '  Access code          DEMO26'
Write-Host ''
Write-Host 'Once the instructor starts the examination, the student window goes full screen and stays'
Write-Host 'on top of every other window. To leave it: Submit, or Emergency exit and then Leave now.'
Write-Host 'If it ever fails to let go: press Win+R, type the next line and press Enter (the dialog'
Write-Host 'may be hidden behind the window; it still receives what you type):'
Write-Host '  taskkill /IM "SecureC Exam.exe" /F /T'
Write-Host ''
Write-Host 'Close the three windows that opened to stop everything.'
