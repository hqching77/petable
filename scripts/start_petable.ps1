<#
.SYNOPSIS
    Starts (or restarts) the petable FastAPI server in the background on port 8000.
#>
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $Root "backend"
$Uvicorn = Join-Path $BackendDir ".venv\Scripts\uvicorn.exe"
$LogOut = Join-Path $PSScriptRoot "petable.out.log"
$LogErr = Join-Path $PSScriptRoot "petable.err.log"

if (-not (Test-Path $Uvicorn)) {
    throw "Uvicorn not found at $Uvicorn. Create backend\.venv and install requirements first."
}

# Stop existing process listening on TCP port 8000 (if any)
$conns = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($conns) {
    $pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique
    foreach ($p in $pids) {
        try {
            Stop-Process -Id $p -Force -ErrorAction SilentlyContinue
        } catch {}
    }
    Start-Sleep -Seconds 1
}

Start-Process `
    -FilePath $Uvicorn `
    -ArgumentList "main:app", "--host", "0.0.0.0", "--port", "8000" `
    -WorkingDirectory $BackendDir `
    -WindowStyle Hidden `
    -RedirectStandardOutput $LogOut `
    -RedirectStandardError $LogErr

Write-Output "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] petable started on http://0.0.0.0:8000"
