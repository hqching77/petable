<#
.SYNOPSIS
    Registers a Windows Scheduled Task that checks GitHub every N minutes
    and auto-updates + restarts petable when new commits are pushed.
#>
param(
    [int]$IntervalMinutes = 5
)

$ErrorActionPreference = 'Stop'
$ScriptPath = Join-Path $PSScriptRoot "auto_update.ps1"
$TaskName = "petable-auto-update"

$Action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$ScriptPath`""

$Trigger = New-ScheduledTaskTrigger `
    -Once `
    -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) `
    -RepetitionDuration (New-TimeSpan -Days 3650)

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Force | Out-Null

Write-Output "Registered scheduled task '$TaskName' (every $IntervalMinutes minutes)."
