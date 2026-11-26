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

Write-Host "`n===== summary =====" -ForegroundColor Cyan
$results.GetEnumerator() | ForEach-Object { '{0,-14} {1}' -f $_.Key, $_.Value }
if ($results.Values -match 'FAILED') { exit 1 }
