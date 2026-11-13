<#
CCTV NEXUS - nightly backup task (Windows Task Scheduler).

NOT installed automatically. Run it only after the owner approves turning the schedule on, from a
PowerShell started as administrator (Windows asks for confirmation):
    powershell -ExecutionPolicy Bypass -File deploy\windows\cctv-backup-task.ps1 -Install [-RunNow]
Remove it again:
    powershell -ExecutionPolicy Bypass -File deploy\windows\cctv-backup-task.ps1 -Remove

Every night at 03:00: backup_cli.py run (weekly full on BACKUP_FULL_WEEKDAY, otherwise incremental,
then the NAS copy; on full days a restore drill). Runs as SYSTEM, whether anyone is logged on or not,
also on battery. If the computer was off at 03:00 the task runs as soon as it is on again.
A failed run shows in the task's "Last Run Result", in the Application event log
(source "CCTV NEXUS Yedek") and in the application's Backup screen.
#>
param([switch]$Install, [switch]$Remove, [switch]$RunNow, [string]$At = "03:00", [string]$EnvFile = "")

$TaskName = "CCTV NEXUS Yedekleme"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $Repo "backend\.venv\Scripts\python.exe"
$Cli = Join-Path $Repo "backend\tools\backup_cli.py"

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    "Removed: $TaskName"
    return
}
if (-not $Install) {
    "Nothing done. Use -Install (after approval) or -Remove."
    return
}
$cliArgs = "`"$Cli`" run"
if ($EnvFile) { $cliArgs = "`"$Cli`" --env-file `"$EnvFile`" run" }
$action = New-ScheduledTaskAction -Execute $Python -Argument $cliArgs -WorkingDirectory (Join-Path $Repo "backend")
$trigger = New-ScheduledTaskTrigger -Daily -At $At
# Also on battery (laptops): Windows' default would silently skip the task when unplugged
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 6) -MultipleInstances IgnoreNew `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal | Out-Null
"Installed: $TaskName, every day at $At"
if ($RunNow) {
    # The first backup right away, as the task itself (SYSTEM): the same path the nightly run takes
    Start-ScheduledTask -TaskName $TaskName
    "Started once now; see the task's Last Run Result and backend/backup-sets/logs."
}
