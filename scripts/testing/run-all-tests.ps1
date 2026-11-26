<#
.SYNOPSIS
  Run every automated test suite, one after another, and print a summary.

.DESCRIPTION
  Suites:
    backend        services/backend (pytest; SQLite unless SECUREC_TEST_DATABASE_URL is set)
    worker         services/execution-worker (pytest; real compiles need a C compiler)
    integration    tests/integration (backend and worker together)
    shared         packages/shared-validation (vitest)
    desktop-unit   apps/student-desktop (vitest)
    admin-unit     apps/admin-web (vitest)
    desktop-e2e    apps/student-desktop (Playwright with Electron; hidden window)
    admin-e2e      apps/admin-web (Playwright with headless Chromium; starts its own server)
    mutation       tests/security/mutation_check.py (removes guards and expects tests to fail;
                   edits backend source files in place for a few seconds each and restores them)
    deployment-static  tests/deployment (reads the Compose, nginx and Docker files; runs nothing)
    pilot-data     scripts/pilot/verify_pilot_data.py (pilot papers and rosters; compiles the
                   reference solutions with the development compiler)
    production     tests/production (real server processes on PostgreSQL; only when
                   SECUREC_TEST_DATABASE_URL names a PostgreSQL test database, which is EMPTIED)
    production-mutation  tests/production/mutation_check.py (same condition)

  With SECUREC_TEST_DATABASE_URL set, the backend suite runs on that PostgreSQL
  database too; without it, on SQLite. Run it both ways before a release:

    pwsh scripts/setup/dev-postgres.ps1 -Action start
    $env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url)

  Suites run sequentially on purpose: the end-to-end suites start a server, a
  worker and the application.

.PARAMETER Skip
  Suite names to leave out, for example -Skip desktop-e2e

.EXAMPLE
  pwsh scripts/testing/run-all-tests.ps1 -Skip desktop-e2e
#>
param([string[]]$Skip = @())

$repo = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$python = Join-Path $repo '.venv\Scripts\python.exe'
$results = [ordered]@{}

function Invoke-Suite([string]$Name, [string]$Directory, [scriptblock]$Command) {
  if ($Skip -contains $Name) { $results[$Name] = 'skipped'; return }
  Write-Host "`n===== $Name =====" -ForegroundColor Cyan
  Push-Location (Join-Path $repo $Directory)
  try {
    & $Command
    $results[$Name] = if ($LASTEXITCODE -eq 0) { 'passed' } else { "FAILED (exit $LASTEXITCODE)" }
  } finally { Pop-Location }
}

Invoke-Suite 'backend' 'services\backend' { & $python -m pytest -p no:cacheprovider }
Invoke-Suite 'worker' 'services\execution-worker' { & $python -m pytest -p no:cacheprovider }
Invoke-Suite 'integration' '.' { & $python -m pytest tests/integration --rootdir tests/integration -p no:cacheprovider }
Invoke-Suite 'shared' 'packages\shared-validation' { npx vitest run }
Invoke-Suite 'desktop-unit' 'apps\student-desktop' { npx tsc --noEmit -p tsconfig.json; if ($LASTEXITCODE -eq 0) { npx vitest run } }
Invoke-Suite 'admin-unit' 'apps\admin-web' { npx tsc --noEmit -p tsconfig.json; if ($LASTEXITCODE -eq 0) { npx vitest run } }
Invoke-Suite 'desktop-e2e' 'apps\student-desktop' { npm run build; if ($LASTEXITCODE -eq 0) { npx playwright test } }
Invoke-Suite 'admin-e2e' 'apps\admin-web' { npx playwright test }
Invoke-Suite 'mutation' '.' { & $python tests/security/mutation_check.py }
Invoke-Suite 'deployment-static' '.' {
  # The shell-syntax checks need sh and bash. Git for Windows has both, but not on PowerShell's PATH.
  $git = Get-Command git -ErrorAction SilentlyContinue
  $saved = $env:PATH
  if ($git -and -not (Get-Command bash -ErrorAction SilentlyContinue)) {
    $root = Split-Path (Split-Path $git.Source)
    foreach ($folder in 'bin', 'usr\bin') { if (Test-Path (Join-Path $root $folder)) { $env:PATH += ';' + (Join-Path $root $folder) } }
  }
  try { & $python -m pytest tests/deployment -p no:cacheprovider -q -rs } finally { $env:PATH = $saved }
}
Invoke-Suite 'pilot-data' '.' { & $python scripts/pilot/verify_pilot_data.py }

# Real server processes on PostgreSQL. These empty the database named and restart
# the local PostgreSQL instance, so they run last and only when asked for by
# pointing SECUREC_TEST_DATABASE_URL at a PostgreSQL test database.
if ("$env:SECUREC_TEST_DATABASE_URL" -like 'postgresql*') {
  Invoke-Suite 'production' '.' { & $python -m pytest tests/production --rootdir tests/production -p no:cacheprovider -q -rs }
  Invoke-Suite 'production-mutation' '.' { & $python tests/production/mutation_check.py }
} else {
  $results['production'] = 'not run (set SECUREC_TEST_DATABASE_URL to a PostgreSQL test database)'
  $results['production-mutation'] = 'not run (same)'
}

Write-Host "`n===== summary =====" -ForegroundColor Cyan
$results.GetEnumerator() | ForEach-Object { '{0,-14} {1}' -f $_.Key, $_.Value }
if ($results.Values -match 'FAILED') { exit 1 }
