<#
.SYNOPSIS
  Prepare a development checkout of SecureC Exam on Windows.

.DESCRIPTION
  Creates the Python virtual environment in .venv, installs the backend, worker
  and test dependencies, installs the JavaScript workspace, and downloads the
  Electron runtime. Everything is installed inside the repository; nothing is
  installed system-wide.

  Requirements: Python 3.12 or later and Node.js 22 or later on PATH.

.EXAMPLE
  pwsh scripts/setup/setup-dev.ps1
#>
$ErrorActionPreference = 'Stop'
$repo = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Set-Location $repo

Write-Host 'Creating the Python environment (.venv)'
if (-not (Test-Path '.venv')) { python -m venv .venv }
$python = Join-Path $repo '.venv\Scripts\python.exe'
& $python -m pip install --disable-pip-version-check --quiet -r services/backend/requirements-dev.txt
& $python -m pip install --disable-pip-version-check --quiet -r services/execution-worker/requirements.txt

# A C compiler for the development runner. ziglang is a self-contained compiler
# distributed as a Python package; it is used only when gcc or clang is absent.
if (-not (Get-Command gcc -ErrorAction SilentlyContinue) -and -not (Get-Command clang -ErrorAction SilentlyContinue)) {
  Write-Host 'No gcc or clang found: installing the ziglang compiler into .venv for the development runner'
  & $python -m pip install --disable-pip-version-check --quiet ziglang==0.17.1
}

Write-Host 'Installing the JavaScript workspace'
$env:PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = '1'
npm install --no-audit --no-fund
if (-not (Test-Path 'node_modules\electron\dist')) {
  Write-Host 'Downloading the Electron runtime'
  node node_modules\electron\install.js
}

Write-Host ''
Write-Host 'Done. Next: pwsh scripts/setup/start-dev.ps1'
