# scripts/setup/pre-setup.ps1
# Verifies prerequisites, unblocks repo scripts, and configures Electron download mirrors.

$ErrorActionPreference = "Stop"

Write-Host "=== SecureC Exam: Pre-Setup Dependency Check (Windows) ===" -ForegroundColor Cyan

# 1. Unblock all PowerShell scripts in the repo to prevent security prompts
Write-Host "`n[1/5] Unblocking repository PowerShell scripts..." -ForegroundColor Yellow
Get-ChildItem -Path $PSScriptRoot\..\.. -Recurse -Filter "*.ps1" | Unblock-File
Write-Host "  OK: Scripts unblocked." -ForegroundColor Green

# 2. Check Git
Write-Host "`n[2/5] Checking Git..." -ForegroundColor Yellow
if (Get-Command git -ErrorAction SilentlyContinue) {
    Write-Host "  OK: $(git --version)" -ForegroundColor Green
} else {
    Write-Host "  MISSING: Git is not installed. Install via: winget install Git.Git" -ForegroundColor Red
    exit 1
}

# 3. Check Python (Requires 3.12+)
Write-Host "`n[3/5] Checking Python (3.12+ required)..." -ForegroundColor Yellow
if (Get-Command python -ErrorAction SilentlyContinue) {
    $pyVer = python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    $pyMajor, $pyMinor = $pyVer.Split('.')
    if ([int]$pyMajor -gt 3 -or ([int]$pyMajor -eq 3 -and [int]$pyMinor -ge 12)) {
        Write-Host "  OK: Python $pyVer detected." -ForegroundColor Green
    } else {
        Write-Host "  ERROR: Python $pyVer found, but 3.12+ is required." -ForegroundColor Red
        Write-Host "  Install via: winget install Python.Python.3.12" -ForegroundColor Cyan
        exit 1
    }
} else {
    Write-Host "  MISSING: Python not found in PATH. Install Python 3.12+ and check 'Add to PATH'." -ForegroundColor Red
    exit 1
}

# 4. Check Node.js (Requires 22+)
Write-Host "`n[4/5] Checking Node.js (v22+ required)..." -ForegroundColor Yellow
if (Get-Command node -ErrorAction SilentlyContinue) {
    $nodeRaw = (node -v).TrimStart('v')
    $nodeMajor = [int]($nodeRaw.Split('.')[0])
    if ($nodeMajor -ge 22) {
        Write-Host "  OK: Node.js v$nodeRaw detected." -ForegroundColor Green
        if ($nodeMajor -gt 24) {
            Write-Host "  NOTE: You are on Node v$nodeRaw. Minor peer-dependency warnings (EBADENGINE) can be safely ignored." -ForegroundColor DarkGray
        }
    } else {
        Write-Host "  ERROR: Node.js v$nodeRaw found, but v22+ is required." -ForegroundColor Red
        Write-Host "  Install via: winget install OpenJS.NodeJS.LTS" -ForegroundColor Cyan
        exit 1
    }
} else {
    Write-Host "  MISSING: Node.js not found. Install v22+ via: winget install OpenJS.NodeJS.LTS" -ForegroundColor Red
    exit 1
}

# 5. Test GitHub Release connectivity for Electron binary & configure fallback mirror
Write-Host "`n[5/5] Testing Electron download connectivity..." -ForegroundColor Yellow
try {
    $response = Invoke-WebRequest -Uri "https://github.com/electron/electron/releases" -Method Head -TimeoutSec 8 -UseBasicParsing
    Write-Host "  OK: Direct connection to GitHub Releases works." -ForegroundColor Green
} catch {
    Write-Host "  WARN: Direct connection to GitHub Releases is slow or blocked." -ForegroundColor DarkYellow
    Write-Host "  Setting ELECTRON_MIRROR fallback for this session and user environment..." -ForegroundColor Cyan
    $mirrorUrl = "https://npmmirror.com/mirrors/electron/"
    $env:ELECTRON_MIRROR = $mirrorUrl
    [Environment]::SetEnvironmentVariable("ELECTRON_MIRROR", $mirrorUrl, "User")
    Write-Host "  OK: ELECTRON_MIRROR set to $mirrorUrl" -ForegroundColor Green
}

Write-Host "`n=== All pre-setup checks passed! ===" -ForegroundColor Green
Write-Host "Next step: Run 'pwsh scripts/setup/setup-dev.ps1'" -ForegroundColor Cyan