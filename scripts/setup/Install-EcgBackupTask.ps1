# Install once as the Windows user who owns .runtime/staging and its DPAPI keys.
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference = 'Stop'
$name = 'ECG Research - Daily staging backup'
$who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$runner = (Resolve-Path (Join-Path $EcgRoot 'scripts\backup\Invoke-EcgBackup.ps1')).Path
if (-not (Test-Path -LiteralPath (Join-Path $EcgRoot '.runtime/staging/backup-url.dpapi'))) {
    throw 'Provision the staging backup reader first.'
}
. (Join-Path $EcgRoot 'scripts\internal\PrivateTasks.ps1')
$action = New-ScheduledTaskAction -Execute (Get-EcgTaskShell) -WorkingDirectory $EcgRoot -Argument ('-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -File "' + $runner + '"')
$principal = New-ScheduledTaskPrincipal -UserId $who -LogonType Interactive -RunLevel Limited
$daily = New-ScheduledTaskTrigger -Daily -At '02:00'
$login = New-ScheduledTaskTrigger -AtLogOn -User $who
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 15)
Register-ScheduledTask -TaskName $name -Action $action -Trigger @($daily,$login) -Settings $settings -Principal $principal -Description 'ECG staging only. Encrypted backup with PostgreSQL 17 recovery drill. Logs and archive on D.' | Select-Object TaskName,State
Start-ScheduledTask -TaskName $name
