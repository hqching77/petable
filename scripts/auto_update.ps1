<#
.SYNOPSIS
    Fetches from GitHub (origin). If new commits exist, pulls, rebuilds frontend/deps as needed,
    and restarts petable automatically.
#>
param(
    [switch]$LogUpToDate
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$LogFile = Join-Path $PSScriptRoot "auto_update.log"

function Log([string]$msg) {
    $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $msg"
    Add-Content -Path $LogFile -Value $line
    Write-Output $line
}

Set-Location $Root

if (-not (Test-Path (Join-Path $Root ".git"))) {
    Log "Not a git repository yet; skipping."
    exit 0
}

$remote = git remote 2>$null
if (-not $remote) {
    Log "No git remote configured; skipping."
    exit 0
}

# Fetch latest from origin
git fetch origin --prune 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Log "git fetch failed (exit $LASTEXITCODE)."
    exit $LASTEXITCODE
}

$branch = (git rev-parse --abbrev-ref HEAD).Trim()
$localHash = (git rev-parse HEAD).Trim()
$remoteHash = (git rev-parse "origin/$branch" 2>$null).Trim()

if (-not $remoteHash) {
    Log "Remote branch origin/$branch not found; skipping."
    exit 0
}

if ($localHash -eq $remoteHash) {
    if ($LogUpToDate) {
        Log "Already up to date on origin/${branch} ($($localHash.Substring(0,7)))."
    }
    exit 0
}

Log "Update detected on origin/${branch}: $($localHash.Substring(0,7)) -> $($remoteHash.Substring(0,7))"
$changed = @(git diff --name-only "$localHash..$remoteHash")

git pull --ff-only origin $branch 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "git pull --ff-only failed; manual intervention needed."
    exit $LASTEXITCODE
}

# Update Python dependencies if requirements.txt changed
if ($changed | Where-Object { $_ -like "backend/requirements.txt" }) {
    Log "Updating Python dependencies..."
    & (Join-Path $Root "backend\.venv\Scripts\python.exe") -m pip install -r (Join-Path $Root "backend\requirements.txt") 2>&1 | Out-Null
}

# Rebuild frontend if anything under frontend/ changed
if ($changed | Where-Object { $_ -like "frontend/*" }) {
    Push-Location (Join-Path $Root "frontend")
    try {
        if ($changed | Where-Object { $_ -match "^frontend/package(-lock)?\.json$" }) {
            Log "Installing frontend npm packages..."
            npm install 2>&1 | Out-Null
        }
        Log "Rebuilding frontend/dist..."
        npm run build 2>&1 | Out-Null
    } finally {
        Pop-Location
    }
}

# Restart petable server
Log "Restarting petable server..."
& (Join-Path $PSScriptRoot "start_petable.ps1") 2>&1 | ForEach-Object { Log $_ }
Log "Auto-update complete."
