<#
.SYNOPSIS
  Run the production load experiments (E1 to E8, two sign-in bursts and one
  interruption) one after another against PostgreSQL.

.DESCRIPTION
  Each experiment starts the backend in the production layout (N API processes,
  one scheduler, one worker listener) on the database named, EMPTIES THAT
  DATABASE, drives simulated students through a whole examination and writes
  tests/load/results/load-<label>-<time>.json. Execution workers are simulated.

    E1  1 process    50 students        E5  2 processes  300 students
    E2  1 process   100 students        E6  4 processes  300 students
    E3  1 process   200 students        E7  4 processes  500 students
    E4  2 processes 200 students        E8  4 processes  500 students, all submitting at the same instant
    B1  1 process   200 students signing in within 10 s
    B2  4 processes 500 students signing in within 15 s
    I1  4 processes 300 students, one API process killed for 20 s during the examination
    S1  6 processes 500 students        S2  8 processes 500 students
    S3  8 processes 500 students, all submitting at the same instant
    S4  8 processes 500 students signing in within 15 s
    S5  8 processes 500 students, one API process killed for 20 s

  Pass -RedisUrl to run with a real Redis server (required for the result to
  describe the production configuration: without it each dashboard sees only
  what its own API process handled, and rate limits are per process).

.EXAMPLE
  pwsh tests/load/run_experiments.ps1 -DatabaseUrl (pwsh scripts/setup/dev-postgres.ps1 -Action url -Database securec_load)
#>
param(
  [Parameter(Mandatory)][string]$DatabaseUrl,
  [string]$RedisUrl = '',
  [int]$Steady = 120,
  [string[]]$Only = @()
)

$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$python = Join-Path $repo '.venv\Scripts\python.exe'
$experiments = @(
  @{ Label = 'E1'; Processes = 1; Students = 50;  Extra = @() },
  @{ Label = 'E2'; Processes = 1; Students = 100; Extra = @() },
  @{ Label = 'E3'; Processes = 1; Students = 200; Extra = @() },
  @{ Label = 'E4'; Processes = 2; Students = 200; Extra = @() },
  @{ Label = 'E5'; Processes = 2; Students = 300; Extra = @() },
  @{ Label = 'E6'; Processes = 4; Students = 300; Extra = @() },
  @{ Label = 'E7'; Processes = 4; Students = 500; Extra = @() },
  @{ Label = 'E8'; Processes = 4; Students = 500; Extra = @('--submit-window', '0') },
  @{ Label = 'B1'; Processes = 1; Students = 200; Extra = @('--ramp', '10') },
  @{ Label = 'B2'; Processes = 4; Students = 500; Extra = @('--ramp', '15') },
  @{ Label = 'I1'; Processes = 4; Students = 300; Extra = @('--interrupt', 'api-1:40:20') },
  # Added after E7 and E8 showed that four processes do not carry 500 students on the
  # measured hardware: the same load on more processes.
  @{ Label = 'S1'; Processes = 6; Students = 500; Extra = @() },
  @{ Label = 'S2'; Processes = 8; Students = 500; Extra = @() },
  @{ Label = 'S3'; Processes = 8; Students = 500; Extra = @('--submit-window', '0') },
  @{ Label = 'S4'; Processes = 8; Students = 500; Extra = @('--ramp', '15') },
  @{ Label = 'S5'; Processes = 8; Students = 500; Extra = @('--interrupt', 'api-1:40:20') }
)

Push-Location $repo
try {
  foreach ($experiment in $experiments) {
    if ($Only.Count -and $Only -notcontains $experiment.Label) { continue }
    $arguments = @(
      'tests/load/loadtest.py', '--database-url', $DatabaseUrl, '--label', $experiment.Label,
      '--api-processes', $experiment.Processes, '--students', $experiment.Students,
      '--steady', $Steady, '--workers', 8, '--invigilators', 5
    ) + $experiment.Extra
    if ($RedisUrl) { $arguments += @('--redis-url', $RedisUrl) }
    Write-Host ("`n##### {0}  {1}" -f $experiment.Label, (Get-Date -Format o))
    & $python @arguments
  }
} finally { Pop-Location }
