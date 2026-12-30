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
git fetch --quiet origin --prune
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

$deployedFile = Join-Path $PSScriptRoot "deployed_revision.log"
$deployedHash = Get-Content -LiteralPath $deployedFile -ErrorAction SilentlyContinue | Select-Object -First 1
if ($localHash -eq $remoteHash -and $deployedHash -eq $localHash) {
    if ($LogUpToDate) {
        Log "Already up to date on origin/${branch} ($($localHash.Substring(0,7)))."
    }
    exit 0
}

if ($localHash -ne $remoteHash) {
    Log "Update detected on origin/${branch}: $($localHash.Substring(0,7)) -> $($remoteHash.Substring(0,7))"
    # Fetch already resolved the desired revision. Avoid a second network request
    # and Windows PowerShell treating Git's progress on stderr as a fatal error.
    git merge --quiet --ff-only $remoteHash
    if ($LASTEXITCODE -ne 0) {
        Log "Fast-forward failed; manual intervention needed."
        exit $LASTEXITCODE
    }
} else {
    Log "Files are current but deployment is incomplete; retrying startup."
}

$changed = @()
if ($deployedHash -match '^[0-9a-f]{40}$') {
    $changed = @(git diff --name-only "$deployedHash..$remoteHash")
} elseif ($localHash -ne $remoteHash) {
    $changed = @(git diff --name-only "$localHash..$remoteHash")
}

# Update Python dependencies if requirements.txt changed
if ($changed | Where-Object { $_ -like "backend/requirements.txt" }) {
    Log "Updating Python dependencies..."
    & (Join-Path $Root "backend\.venv\Scripts\python.exe") -m pip install -r (Join-Path $Root "backend\requirements.txt") 2>&1 | Out-Null
}

# Rebuild frontend if anything under frontend/ changed
if (($changed | Where-Object { $_ -like "frontend/*" }) -and
    -not ($changed | Where-Object { $_ -like "frontend/dist/assets/*.js" })) {
    Push-Location (Join-Path $Root "frontend")
    try {
        if ($changed | Where-Object { $_ -match "^frontend/package(-lock)?\.json$" }) {
            Log "Installing frontend npm packages..."
            npm install 2>&1 | Out-Null
        }
        Log "Rebuilding frontend/dist..."
        npm run build | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Frontend build failed." }
    } finally {
        Pop-Location
    }
}

# Restart petable server
Log "Restarting petable server..."
& (Join-Path $PSScriptRoot "start_petable.ps1") | ForEach-Object { Log $_ }
for ($i = 0; $i -lt 15; $i++) {
    Start-Sleep -Seconds 1
    try {
        $server = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/system/update/status' -TimeoutSec 3
        if ($server.running_commit -eq $remoteHash) {
            Set-Content -LiteralPath $deployedFile -Value $remoteHash -Encoding ascii
            Log "Verified running revision $($remoteHash.Substring(0,7))."
            break
        }
    } catch { continue }
}
if ($server.running_commit -ne $remoteHash) { throw "Server did not load the expected revision." }
Log "Auto-update complete."
