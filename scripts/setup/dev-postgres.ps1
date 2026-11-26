<#
.SYNOPSIS
  Run a private PostgreSQL for development and tests, without installing it.

.DESCRIPTION
  Uses the portable PostgreSQL binaries (the "zip archive" distribution from
  EnterpriseDB). Nothing is installed: the server runs as your own user from
  .tools\pgsql with its data in .tools\pgdata, listens on 127.0.0.1 only, and
  is removed by deleting those two folders.

  -Action setup    download (if needed), unpack, create the cluster and the databases
  -Action start    start the server
  -Action stop     stop the server
  -Action url      print the URL to use for tests

  A password is generated on setup and stored in .tools\pg-password.txt
  (the folder is ignored by git).

  After "setup" and "start", run the backend suite against PostgreSQL with:
    $env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url)
    cd services/backend; ..\..\.venv\Scripts\python.exe -m pytest

.EXAMPLE
  pwsh scripts/setup/dev-postgres.ps1 -Action setup
#>
param(
  [ValidateSet('setup', 'start', 'stop', 'url')][string]$Action = 'start',
  [string]$Version = '18.1-1',
  [int]$Port = 54329
)

$ErrorActionPreference = 'Stop'
$repo = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$tools = Join-Path $repo '.tools'
$bin = Join-Path $tools 'pgsql\bin'
$data = Join-Path $tools 'pgdata'
$passwordFile = Join-Path $tools 'pg-password.txt'
$archive = Join-Path $tools '_dl\pg.zip'

function Get-Url {
  $password = (Get-Content $passwordFile -Raw).Trim()
  "postgresql+psycopg://securec:$password@127.0.0.1:$Port/securec_test"
}

switch ($Action) {
  'setup' {
    New-Item -ItemType Directory -Force (Split-Path $archive) | Out-Null
    if (-not (Test-Path $archive)) {
      $url = "https://get.enterprisedb.com/postgresql/postgresql-$Version-windows-x64-binaries.zip"
      Write-Host "Downloading $url"
      Invoke-WebRequest -Uri $url -OutFile $archive
    }
    if (-not (Test-Path $bin)) {
      Write-Host 'Unpacking (server programs only)'
      Add-Type -AssemblyName System.IO.Compression.FileSystem
      $zip = [System.IO.Compression.ZipFile]::OpenRead($archive)
      try {
        foreach ($entry in $zip.Entries) {
          if ($entry.FullName -notmatch '^pgsql/(bin|lib|share)/' -or $entry.FullName.EndsWith('/')) { continue }
          $target = Join-Path $tools ($entry.FullName -replace '/', '\')
          New-Item -ItemType Directory -Force (Split-Path $target) | Out-Null
          [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target, $true)
        }
      } finally { $zip.Dispose() }
    }
    if (-not (Test-Path $data)) {
      $bytes = New-Object byte[] 24
      [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
      $password = [Convert]::ToBase64String($bytes) -replace '[^A-Za-z0-9]', 'x'
      Set-Content -Path $passwordFile -Value $password -NoNewline
      & (Join-Path $bin 'initdb.exe') -D $data -U securec --auth=scram-sha-256 --pwfile=$passwordFile --encoding=UTF8 --locale=C | Out-Null
      Add-Content -Path (Join-Path $data 'postgresql.conf') -Value "`nlisten_addresses = '127.0.0.1'`nport = $Port`n"
      & (Join-Path $bin 'pg_ctl.exe') -D $data -l (Join-Path $tools 'pg.log') -w start | Out-Null
      $env:PGPASSWORD = $password
      foreach ($name in 'securec_test', 'securec_dev') {
        & (Join-Path $bin 'createdb.exe') -h 127.0.0.1 -p $Port -U securec $name
      }
      Write-Host "PostgreSQL $Version is running on 127.0.0.1:$Port with databases securec_test and securec_dev."
    } else {
      Write-Host 'The data directory already exists. Use -Action start.'
    }
  }
  'start' { & (Join-Path $bin 'pg_ctl.exe') -D $data -l (Join-Path $tools 'pg.log') -w start }
  'stop' { & (Join-Path $bin 'pg_ctl.exe') -D $data -m fast -w stop }
  'url' { Get-Url }
}
