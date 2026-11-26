<#
.SYNOPSIS
  Run a private PostgreSQL for development and tests, without installing it.

.DESCRIPTION
  Uses the portable PostgreSQL binaries (the "zip archive" distribution that
  postgresql.org links to, built by EnterpriseDB). Nothing is installed: no
  Windows service, no registry entry, no PATH change. The server runs as your
  own user from .tools\pgsql with its data in .tools\pgdata, listens on
  127.0.0.1 only on a non-default port, and stops when you log off. Removing it
  is: -Action stop, then delete .tools\pgsql and .tools\pgdata.

  -Action setup    verify the archive (download it if absent), unpack the server
                   programs, create the cluster and the databases, start it
  -Action start    start the server (does nothing if it is already running)
  -Action stop     stop the server
  -Action status   say whether it is running, and which version
  -Action url      print the SQLAlchemy URL (-Database securec_test by default)

  A password is generated on setup and stored in .tools\pg-password.txt
  (the folder is ignored by git).

  After "setup", run the backend suite against PostgreSQL with:
    $env:SECUREC_TEST_DATABASE_URL = (pwsh scripts/setup/dev-postgres.ps1 -Action url)
    cd services/backend; ..\..\.venv\Scripts\python.exe -m pytest -p no:cacheprovider

.NOTES
  The archive is checked against a SHA-256 recorded here when the file was
  first verified (see docs/POSTGRESQL_VALIDATION.md). EnterpriseDB does not
  publish checksums for the zip archives, so this pins the file to the one that
  was examined; it is not a publisher's signature.

.EXAMPLE
  pwsh scripts/setup/dev-postgres.ps1 -Action setup
#>
param(
  [ValidateSet('setup', 'start', 'stop', 'status', 'url')][string]$Action = 'start',
  [string]$Version = '18.1-1',
  [int]$Port = 54329,
  [string]$Database = 'securec_test'
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$tools = Join-Path $repo '.tools'
$bin = Join-Path $tools 'pgsql\bin'
$data = Join-Path $tools 'pgdata'
$passwordFile = Join-Path $tools 'pg-password.txt'
$archive = Join-Path $tools '_dl\pg.zip'
$log = Join-Path $tools 'pg-server-log.txt'

# SHA-256 of each archive this script has been used with.
$knownArchives = @{
  '18.1-1' = 'B2A7302ECB78088209EDD96A936EC360FC12C58EC27DC8CC4E8CE5AEFB9F8D3B'
}

function Get-Url {
  $password = (Get-Content $passwordFile -Raw).Trim()
  "postgresql+psycopg://securec:$password@127.0.0.1:$Port/$Database"
}

function Invoke-PgCtl([string[]]$Arguments, [int]$TimeoutSeconds = 120) {
  # pg_ctl is started in its own hidden console and only pg_ctl itself is
  # waited for. Run through a pipeline (or with Start-Process -Wait) the call
  # never returns on Windows: the server process inherits the pipe and keeps
  # it open for as long as it runs.
  $process = Start-Process -FilePath (Join-Path $bin 'pg_ctl.exe') -ArgumentList $Arguments -WindowStyle Hidden -PassThru
  if (-not $process.WaitForExit($TimeoutSeconds * 1000)) { throw "pg_ctl $($Arguments[-1]) did not finish in $TimeoutSeconds seconds" }
  return $process.ExitCode
}

function Test-Running {
  if (-not (Test-Path (Join-Path $data 'PG_VERSION'))) { return $false }
  return ((Invoke-PgCtl @('-D', "`"$data`"", 'status')) -eq 0)
}

function Start-Server {
  if (Test-Running) { Write-Host 'Already running.'; return }
  $code = Invoke-PgCtl @('-D', "`"$data`"", '-l', "`"$log`"", '-w', 'start')
  if ($code -ne 0) { throw "The server did not start (pg_ctl exit $code). See $log" }
  Write-Host "PostgreSQL is running on 127.0.0.1:$Port"
}

switch ($Action) {
  'setup' {
    New-Item -ItemType Directory -Force (Split-Path $archive) | Out-Null
    if (-not (Test-Path $archive)) {
      $url = "https://get.enterprisedb.com/postgresql/postgresql-$Version-windows-x64-binaries.zip"
      Write-Host "Downloading $url"
      Invoke-WebRequest -Uri $url -OutFile $archive
    }
    $actual = (Get-FileHash $archive -Algorithm SHA256).Hash
    $expected = $knownArchives[$Version]
    if (-not $expected) {
      throw "No recorded SHA-256 for version $Version. Verify the archive yourself, then add '$Version' = '$actual' to `$knownArchives in this script."
    }
    if ($actual -ne $expected) {
      throw "The archive's SHA-256 is $actual, expected $expected. Refusing to unpack it. Delete $archive to download it again."
    }
    Write-Host "Archive verified (SHA-256 $actual)"

    if (-not (Test-Path $bin)) {
      Write-Host 'Unpacking the server programs (bin, lib, share only)'
      Add-Type -AssemblyName System.IO.Compression.FileSystem
      $root = [IO.Path]::GetFullPath((Join-Path $tools 'pgsql')) + [IO.Path]::DirectorySeparatorChar
      $zip = [System.IO.Compression.ZipFile]::OpenRead($archive)
      try {
        foreach ($entry in $zip.Entries) {
          if ($entry.FullName -notmatch '^pgsql/(bin|lib|share)/' -or $entry.FullName.EndsWith('/')) { continue }
          $target = [IO.Path]::GetFullPath((Join-Path $tools ($entry.FullName -replace '/', '\')))
          # Never write outside .tools\pgsql, whatever the archive says.
          if (-not $target.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) {
            throw "Archive entry '$($entry.FullName)' would be written outside $root"
          }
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
      if ($LASTEXITCODE -ne 0) { throw 'initdb failed' }
      # Loopback only, a non-default port, and room for several backend
      # processes each holding a connection pool (see .env.example).
      Add-Content -Path (Join-Path $data 'postgresql.conf') -Value "`nlisten_addresses = '127.0.0.1'`nport = $Port`nmax_connections = 300`n"
    } else {
      Write-Host 'The data directory already exists; keeping it.'
    }

    Start-Server
    # Create whichever databases are missing, so that setup can be run again.
    $env:PGPASSWORD = (Get-Content $passwordFile -Raw).Trim()
    $existing = & (Join-Path $bin 'psql.exe') -h 127.0.0.1 -p $Port -U securec -d postgres -At -c 'select datname from pg_database'
    if ($LASTEXITCODE -ne 0) { throw 'Could not list the databases' }
    foreach ($name in 'securec_test', 'securec_dev', 'securec_load') {
      if ($existing -contains $name) { continue }
      & (Join-Path $bin 'createdb.exe') -h 127.0.0.1 -p $Port -U securec $name
      if ($LASTEXITCODE -ne 0) { throw "Could not create database $name" }
      Write-Host "Created database $name"
    }
    Write-Host "Databases securec_test, securec_dev and securec_load are ready."
  }
  'start' { Start-Server }
  'stop' {
    if (-not (Test-Running)) { Write-Host 'Not running.'; break }
    $code = Invoke-PgCtl @('-D', "`"$data`"", '-m', 'fast', '-w', 'stop')
    if ($code -ne 0) { throw "pg_ctl stop exit $code" }
    Write-Host 'Stopped.'
  }
  'status' {
    if (-not (Test-Path $bin)) { Write-Host 'Not set up: .tools\pgsql does not exist.'; break }
    & (Join-Path $bin 'postgres.exe') --version
    if (Test-Running) { Write-Host "Running on 127.0.0.1:$Port" } else { Write-Host 'Not running.' }
  }
  'url' { Get-Url }
}
