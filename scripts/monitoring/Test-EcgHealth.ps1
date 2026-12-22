# Private staging only. Run under the same Windows user as the web app.
[CmdletBinding()]
param([switch]$Install,[switch]$EnableRecovery,[switch]$DisableRecovery,[switch]$CheckOnly,[switch]$ShowAlerts,
      [ValidateSet(2,4)][int]$TaskLimitMinutes)
$EcgRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference='Stop'
if ($PSBoundParameters.Keys.Where({$_ -in 'Install','EnableRecovery','DisableRecovery','CheckOnly','ShowAlerts','TaskLimitMinutes'}).Count -gt 1) {
    throw 'Choose only one health action.'
}
if ($EcgRoot -notlike 'D:\*') {throw 'Run this check from D.'}
foreach ($item in '.', '.runtime','.runtime/tmp','.venv-local','.runtime/python') {
    if ((Get-Item -LiteralPath (Join-Path $EcgRoot $item)).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Unexpected project storage redirect'}
}
$name='ECG Research - Private staging health'
$who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$folder=Join-Path $EcgRoot '.runtime/staging'
$dsn=Join-Path $folder 'web-url.dpapi'
foreach ($item in $folder,$dsn,(Join-Path $folder 'backups')) {
    if ((Get-Item -LiteralPath $item).Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Unexpected staging path'}
    if ((Get-Acl -LiteralPath $item).Access | Where-Object {$_.IdentityReference.Value -ne $who}) {throw 'Staging must be private'}
}
if ($TaskLimitMinutes) {
    # Preserve the verified action, principal, triggers and every other setting.
    . (Join-Path $EcgRoot 'scripts\internal\PrivateTasks.ps1')
    $shell=Get-EcgTaskShell
    $spec=Get-EcgTaskSpecs | Where-Object role -eq health
    $task=Get-ScheduledTask -TaskName $name -TaskPath '\'
    Assert-EcgTask $task $spec $shell
    $settings=$task.Settings
    if ($task.State -ne 'Ready' -or $settings.ExecutionTimeLimit -notin 'PT2M','PT4M') {
        throw 'Expected an idle health task with a known time limit.'
    }
    $limit="PT$($TaskLimitMinutes)M"
    if ($settings.ExecutionTimeLimit -ne $limit) {
        $settings.ExecutionTimeLimit=$limit
        $null=Set-ScheduledTask -TaskName $name -TaskPath '\' -Settings $settings
    }
    $task=Get-ScheduledTask -TaskName $name -TaskPath '\'
    Assert-EcgTask $task $spec $shell
    if ($task.Settings.ExecutionTimeLimit -ne $limit) {throw 'Task limit verification failed.'}
    Write-Output "Verified private monitoring limit $limit and five-minute schedule."
    return
}
if ($Install) {
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {throw 'Health task already installed'}
    . (Join-Path $EcgRoot 'scripts\internal\PrivateTasks.ps1')
    $action=New-ScheduledTaskAction -WorkingDirectory $EcgRoot -Execute (Get-EcgTaskShell) -Argument ('-NoLogo -NonInteractive -NoProfile -WindowStyle Hidden -File "'+$PSCommandPath+'"')
    $principal=New-ScheduledTaskPrincipal -UserId $who -LogonType Interactive -RunLevel Limited
    $timer=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
    $settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 4) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $name -Principal $principal -Trigger $timer -Settings $settings -Action $action -Description 'Check private staging services and backups. No external notification.' | Select-Object TaskName,State
    Start-ScheduledTask -TaskName $name
    return
}
function Invoke-EcgMonitor([bool]$Recover,$Poll) {
    $null=Get-EcgWaitMs $Poll 112000 112000
    $start=[Diagnostics.ProcessStartInfo]::new()
    $start.UseShellExecute=$false
    $start.RedirectStandardInput=$true
    $start.FileName=Join-Path $EcgRoot '.venv-local/Scripts/python.exe'
    $start.WorkingDirectory=$EcgRoot
    foreach ($key in @($start.Environment.Keys)) {
        if ($key -match '^(ECG_|SUPABASE_|GOOGLE_|GEMINI_|PG|PYTHON)') {[void]$start.Environment.Remove($key)}
    }
    $start.Environment['TMPDIR']=$start.Environment['TMP']=$start.Environment['TEMP']=Join-Path $EcgRoot '.runtime/tmp'
    $start.Environment['PYTHONNOUSERSITE']='1'
    $start.Environment['ECG_DB_SCHEMA']='ecg_staging'
    $start.Environment['ECG_EVENT_DIR']=$folder
    $start.Environment['PYTHONDONTWRITEBYTECODE']='1'
    foreach ($arg in '-m','api.monitor','--private-services','--port','8091','--backups',(Join-Path $folder 'backups')) {$start.ArgumentList.Add($arg)}
    $started=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $secret=Get-Content -LiteralPath $dsn | ConvertTo-SecureString
    try {
        $start.Environment['ECG_SUPABASE_DB_URL']=[pscredential]::new('staging',$secret).GetNetworkCredential().Password
        $child=[Diagnostics.Process]::Start($start)
    } finally {
        $secret.Dispose()
        [void]$start.Environment.Remove('ECG_SUPABASE_DB_URL')
    }
    try {
        # Load Python's database and TLS dependencies while Windows verifies service ownership.
        # api.monitor waits for the service report on stdin before making checks.
        $services=Get-EcgPrivateServices $Recover $Poll
        Set-EcgPollStage $Poll monitor
        $deadline=[Math]::Min($Poll.deadlines.monitor,[int]($Poll.offset+$Poll.clock.ElapsedMilliseconds+40000))
        Wait-EcgProbeProcess $Poll $child 40000 $deadline ($services|ConvertTo-Json -Depth 5 -Compress)
        $report=Get-Content -LiteralPath (Join-Path $folder 'health.json') -Raw | ConvertFrom-Json
        if ($report.at -lt $started) {throw 'No fresh health report.'}
        if ($child.ExitCode -ne [int]($report.alerts.Count -gt 0)) {throw 'Invalid health process status.'}
        return $report
    } finally {try {Stop-EcgProbeProcess $child} finally {$child.Dispose()}}
}

. (Join-Path $EcgRoot 'scripts\internal\PrivateServices.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateAlerts.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateContinuity.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateMonitor.ps1')
. (Join-Path $EcgRoot 'scripts\internal\PrivateColdStart.ps1')
$alerts=Join-Path $folder 'alerts.json'
if ($ShowAlerts) {
    Show-EcgAlerts $alerts
    Show-EcgContinuity $folder (Get-EcgBootContext) ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds())
    $cold=@(Read-EcgTimings (Join-Path $folder 'docker-startup.json'))[-1]
    if ($cold) {
        Write-Output "Last Docker startup · $($cold.result), $($cold.elapsedMs) ms, last stage $($cold.stage)"
        if ($cold.timeout) {Write-Warning "Docker startup timed out during $($cold.timeout)"}
    }
    $file=Join-Path $folder 'monitor-timing.json'
    if (Test-Path -LiteralPath $file) {
        $entry=@(Read-EcgTimings $file)[-1]
        Write-Output "Last monitor run · $($entry.result), $($entry.elapsedMs) ms, last stage $($entry.stage)"
        if ($entry.timeout) {Write-Warning "Timed out during $($entry.timeout)"}
        if ($entry.dashboardFailure) {Write-Warning "Dashboard check failed during $($entry.dashboardFailure)"}
    }
    return
}
$marker=Join-Path $folder 'recovery.enabled'
$lockPath=Join-Path $folder 'health.lock'
foreach ($file in $lockPath,$marker,(Join-Path $folder 'health.json')) {
    if ((Test-Path -LiteralPath $file) -and ((Get-Item -LiteralPath $file).Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Invalid health file'}
}
$lock=[IO.File]::Open($lockPath,'OpenOrCreate','ReadWrite','None')
$poll=$null
$outcome='failed'
try {
    if ($DisableRecovery) {
        if (Test-Path -LiteralPath $marker) {Remove-Item -LiteralPath $marker}
        Write-Output 'Automatic recovery disabled. Scheduled monitoring continues.'
        return
    }
    if ($EnableRecovery -and !(Test-Path -LiteralPath $marker)) {
        [void](New-Item -Path $marker -ItemType File)
    }
    $scheduled=(!$PSBoundParameters.Count)
    $startup=if ($scheduled) {[Math]::Max(0,([DateTime]::Now-[Diagnostics.Process]::GetCurrentProcess().StartTime).TotalMilliseconds)} else {0}
    $poll=New-EcgPoll $folder $scheduled $startup
    Set-EcgPollStage $poll launch
    if (Test-EcgSuspendedPoll $poll) {$outcome='suspended'; return}
    $recover=(!$CheckOnly -and (Test-Path -LiteralPath $marker -PathType Leaf))
    try {
        $report=Invoke-EcgMonitor $recover $poll
        $codes=@($report.alerts)
    } catch {
        # A failed sample cannot establish that previously open incidents cleared.
        $previous=Read-EcgAlerts $alerts
        $report=@{at=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()}
        $codes=@($previous.active)+@('monitor')
    }
    if ($report.https.state -eq 'healthy') {
        Set-EcgPollStage $poll dashboard
        try {& (Join-Path $EcgRoot 'scripts\deployment\Invoke-EcgDocker.ps1') -Action HttpsReport -Poll $poll}
        catch {$codes+='dashboard'}
    }
    if (Test-EcgSuspendedPoll $poll) {$outcome='suspended'; return}
    if ($poll.entry.timeout -and 'monitor' -notin $codes) {$codes+='monitor'}
    Set-EcgPollStage $poll alerts
    $state=Update-EcgAlerts $alerts $report.at $codes -DeferDelivery
    if ($scheduled) {
        Set-EcgPollStage $poll journal
        try {Record-EcgTaskObservation $folder $report $codes $poll}
        catch {
            $codes+='monitor'
            $state=Update-EcgAlerts $alerts $report.at $codes -DeferDelivery
        }
    }
    if ($state.pending) {
        Set-EcgPollStage $poll notification
        Send-EcgPendingAlert $alerts $state $poll
    }
    if ($codes.Count) {
        $outcome='alert'
        throw 'Health check needs attention. Inspect private alerts and monitor timing.'
    }
    $outcome='healthy'
} finally {
    try {if ($poll) {Set-EcgPollStage $poll done $outcome}} finally {$lock.Dispose()}
    if ($poll.entry.taskStart -and (Test-Path -LiteralPath (Join-Path $folder 'windows-boot-watch.json'))) {
        try {
            . (Join-Path $EcgRoot 'scripts\internal\PrivateBootCheck.ps1')
            Start-EcgBootCheckIfArmed $folder $poll
        } catch {Write-Warning 'The separate Windows restart check could not start.'}
    }
}
